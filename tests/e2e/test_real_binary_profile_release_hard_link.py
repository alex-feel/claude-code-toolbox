"""Real-binary E2E tests of two full profiles that share one Claude Code release through a hard link.

main() runs twice in a child interpreter (tests/e2e/fixtures/setup_child.py)
in one isolated home, for two isolated profiles of a configuration with
``claude-code-binary: profile`` and a real release other than the machine's
(the session's second_release, served from a local FakeReleaseChannel). The
first run downloads the release into the first profile's bin directory; the
second finds it there, verifies it against the release manifest and links
it, so the channel serves one download and both names share one file.

While a session runs from the first profile's name, held mid-turn by the
fake Messages API, the setup's link primitive replaces the second name with
another file, links the running file to it again, and the second name is
then deleted: on Windows these act on a name of a running executable that is
not its last one, which the system allows, and the session still runs its
Bash tool call and its Stop hook and finishes. A control session from the
same name, held and released with nothing done in between, tells a failure
of those steps apart from a session that could not run its tool at all.

Skipped when the binary is absent; CLAUDE_CODE_TOOLBOX_REQUIRE_REAL_BINARY=1
(set in CI) turns absence into a failure instead of a silent skip.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import pytest
import yaml

from scripts import setup_environment
from tests.e2e import linked_entries_support as support
from tests.e2e import tool_session_support as sessions
from tests.e2e.fake_anthropic_api import FakeAnthropicServer
from tests.e2e.fixtures.installer_child import RECORD_VARIABLE as INSTALLER_RECORD_VARIABLE
from tests.e2e.fixtures.installer_child import RELEASE_URL_VARIABLE
from tests.e2e.release_channel_support import FakeReleaseChannel
from tests.e2e.release_channel_support import RealRelease
from tests.e2e.release_channel_support import binary_name

_REQUIRE_REAL_BINARY = os.environ.get('CLAUDE_CODE_TOOLBOX_REQUIRE_REAL_BINARY') == '1'
_REPO_ROOT = Path(__file__).resolve().parents[2]
_SETUP_CHILD = _REPO_ROOT / 'tests' / 'e2e' / 'fixtures' / 'setup_child.py'
# Seconds a setup run may take: Step 1 copies or links, hashes and probes a whole release
_SETUP_TIMEOUT = 900
_PROMPT = 'Run the probe.'
_TOOL_SENTINEL = 'ZQX-TOOL-HARDLINK-81c4e2'
FIRST = 'e2e-first'
SECOND = 'e2e-second'

pytestmark = [
    pytest.mark.real_binary,
    pytest.mark.skipif(
        support.CLAUDE_CMD is None and not _REQUIRE_REAL_BINARY,
        reason='claude binary not available',
    ),
    # The first test of a session also downloads the second release
    pytest.mark.timeout(900),
]


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open('rb') as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


@dataclass(frozen=True)
class LinkedProfiles:
    """Two profiles installed by main() on the second release, and the files the tests use."""

    root: Path
    home: Path
    release: RealRelease
    release_sha256: str
    downloads: list[str]
    other_file: Path

    @property
    def first(self) -> Path:
        """The first profile's release file."""
        return self.home / '.claude' / FIRST / 'bin' / binary_name()

    @property
    def second(self) -> Path:
        """The second profile's release file."""
        return self.home / '.claude' / SECOND / 'bin' / binary_name()


def _run_setup(root: Path, home: Path, config: Path, channel: FakeReleaseChannel, profile: str) -> None:
    env = support.isolated_home_env(home)
    env.update({
        'PYTHONPATH': str(_REPO_ROOT),
        RELEASE_URL_VARIABLE: channel.url,
        INSTALLER_RECORD_VARIABLE: str(root / f'installer-record-{profile}.jsonl'),
    })
    if sys.platform != 'win32':
        env.setdefault('SHELL', '/bin/bash')
    completed = subprocess.run(
        [sys.executable, str(_SETUP_CHILD), str(config), '--command-names', profile, '--yes', '--no-admin'],
        cwd=home, env=env, capture_output=True, encoding='utf-8', errors='replace', check=False,
        timeout=_SETUP_TIMEOUT,
    )
    assert completed.returncode == 0, (completed.stdout + completed.stderr)[-6000:]


@pytest.fixture(scope='module')
def linked(tmp_path_factory: pytest.TempPathFactory, second_release: RealRelease) -> Iterator[LinkedProfiles]:
    """Install two full profiles on the second release, the second linking the first's file."""
    assert support.CLAUDE_CMD is not None
    root, cleanup = support.workspace_root(tmp_path_factory.mktemp('profile-release-hard-link'))
    channel = FakeReleaseChannel().start()
    try:
        channel.add_release(second_release.version, second_release.binary)
        home = root / 'home'
        home.mkdir()
        config = root / 'own.yaml'
        config.write_text(yaml.safe_dump({
            'name': 'Own Release',
            'claude-code-binary': 'profile',
            'claude-code-version': second_release.version,
        }, sort_keys=False), encoding='utf-8')
        _run_setup(root, home, config, channel, FIRST)
        _run_setup(root, home, config, channel, SECOND)
        # Another file on the same volume as the profiles, for the replace
        other = root / 'other' / binary_name()
        other.parent.mkdir()
        shutil.copy2(Path(support.CLAUDE_CMD).resolve(), other)
        yield LinkedProfiles(
            root=root, home=home, release=second_release, release_sha256=_sha256(second_release.binary),
            downloads=channel.binary_downloads(), other_file=other,
        )
    finally:
        channel.stop()
        cleanup()


@dataclass
class Session:
    """A session of the first profile's release file, with its markers."""

    linked: LinkedProfiles
    tool_marker: Path
    hook_marker: Path

    def start(self, server: FakeAnthropicServer) -> sessions.ToolSession:
        root = self.linked.root
        config_dir = root / 'session-home' / '.claude'
        project_dir = root / 'session-project'
        if not config_dir.exists():
            config_dir.mkdir(parents=True)
            project_dir.mkdir()
            support.seed_global_config(config_dir, project_dir)
        settings = root / 'session-settings.json'
        settings.write_text(
            json.dumps({'hooks': sessions.marker_hooks(root, self.hook_marker, ['Stop'])}), encoding='utf-8',
        )
        env = support.claude_child_env(config_dir=config_dir, home=root / 'session-home', api_url=server.url)
        argv = [str(self.linked.first), *sessions.tool_session_args(_PROMPT, '--settings', str(settings))]
        return sessions.ToolSession(argv, env=env, cwd=project_dir, server=server, output_dir=root / 'session-output')

    def tool_command(self) -> str:
        return f'echo {_TOOL_SENTINEL} > "{self.tool_marker.as_posix()}" && echo {_TOOL_SENTINEL}'


def _session(linked: LinkedProfiles, name: str) -> Session:
    markers = linked.root / name
    markers.mkdir()
    return Session(linked, markers / 'tool-ran.txt', markers / 'hook-events.jsonl')


def _assert_tool_ran_and_turn_completed(
    session: Session, server: FakeAnthropicServer, run: support.ClaudeRun, note: str = '',
) -> None:
    message = f'{run.describe()}\n{note}'
    assert run.returncode == 0, message
    assert run.result is not None, message
    assert len(run.bodies) == sessions.TOOL_SESSION_TURNS, message
    assert sessions.denied_tools(run) == [], message
    assert session.tool_marker.read_text(encoding='utf-8').strip() == _TOOL_SENTINEL, message
    results = server.tool_results()
    assert len(results) == 1, results
    assert results[0].strip() == _TOOL_SENTINEL, results
    assert sessions.hook_events(session.hook_marker) == ['Stop'], message


def _old_files(directory: Path) -> list[str]:
    return sorted(path.name for path in directory.glob(f'{binary_name()}.old*'))


def test_second_profile_links_the_release_of_the_first(linked: LinkedProfiles) -> None:
    """One download, one file: both profiles' names share it, and it holds the served release."""
    assert linked.downloads == [linked.release.version], 'the second profile downloaded nothing'
    assert os.path.samefile(linked.first, linked.second)
    assert linked.first.stat().st_nlink == 2
    assert setup_environment.release_file_identity(linked.first) == setup_environment.release_file_identity(
        linked.second,
    )
    assert _sha256(linked.first) == linked.release_sha256


def test_control_session_runs_its_tool_from_the_linked_file(linked: LinkedProfiles) -> None:
    """Held and released with nothing done in between, the first profile's file runs the tool and the hook."""
    session = _session(linked, 'control')
    server = FakeAnthropicServer(bash_command=session.tool_command(), hold=True).start()
    try:
        with session.start(server) as running:
            running.wait_for_held_answer()
            assert running.running()
            server.release()
            run = running.wait()
    finally:
        server.stop()

    _assert_tool_ran_and_turn_completed(session, server, run)


def test_other_names_of_a_running_release_are_replaced_linked_and_deleted(linked: LinkedProfiles) -> None:
    """While a session runs from the first name, the second name is replaced, linked again and deleted."""
    session = _session(linked, 'under-change')
    second_bin = linked.second.parent
    server = FakeAnthropicServer(bash_command=session.tool_command(), hold=True).start()
    try:
        with session.start(server) as running:
            running.wait_for_held_answer()

            setup_environment.link_release_file(linked.other_file, linked.second)
            replaced = (os.path.samefile(linked.other_file, linked.second), linked.first.stat().st_nlink)
            old_after_replace = _old_files(second_bin)

            setup_environment.link_release_file(linked.first, linked.second)
            relinked = (os.path.samefile(linked.first, linked.second), linked.first.stat().st_nlink)
            old_after_link = _old_files(second_bin)

            linked.second.unlink()
            after_delete = linked.first.stat().st_nlink

            assert running.running(), 'the session ended while the other names of its file changed'
            server.release()
            run = running.wait()
    finally:
        server.stop()

    _assert_tool_ran_and_turn_completed(session, server, run, note='the other names changed while the answer was held')
    assert replaced == (True, 1), 'the second name now names the other file, and the running file has one name left'
    assert relinked == (True, 2), 'the running file was linked to the second name again'
    assert after_delete == 1
    # No name was moved aside: the system replaced the names of the running file directly
    assert old_after_replace == []
    assert old_after_link == []
    assert _sha256(linked.first) == linked.release_sha256
