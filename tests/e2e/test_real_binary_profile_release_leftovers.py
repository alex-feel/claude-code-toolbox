"""Real-binary E2E tests of removing the release file of a profile while a session runs from it.

main() runs in a child interpreter (tests/e2e/fixtures/setup_child.py) in an
isolated home and installs an isolated profile with ``claude-code-binary:
profile`` on a real release other than the machine's (the session's
second_release, served from a local FakeReleaseChannel). Its configuration
then turns to the machine binary, so the profile's release file is a
leftover of its earlier runs.

While a session runs from that file, held mid-turn by the fake Messages API,
a run given ``--remove-leftovers`` keeps the file with ``kept: in use by a
running session``: the setup's process listing (/proc on Linux, the path
each process was started from on macOS, Win32_Process on Windows) finds
the session. The session then runs
its Bash tool call and its Stop hook and finishes, and the next flagged run
removes the file and the bin directory it leaves empty. A control session
from the same file, held and released with nothing done in between, tells a
failure of those steps apart from a session that could not run its tool at
all.

Skipped when the binary is absent; CLAUDE_CODE_TOOLBOX_REQUIRE_REAL_BINARY=1
(set in CI) turns absence into a failure instead of a silent skip.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import pytest
import yaml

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
# Seconds a setup run may take: Step 1 downloads, hashes and probes a whole release
_SETUP_TIMEOUT = 900
_PROMPT = 'Run the probe.'
_TOOL_SENTINEL = 'ZQX-TOOL-LEFTOVER-5d2a71'
PROFILE = 'e2e-own'
FLAGGED = ['--profile', PROFILE, '--remove-leftovers', '--skip-install', '--yes', '--no-admin']

pytestmark = [
    pytest.mark.real_binary,
    pytest.mark.skipif(
        support.CLAUDE_CMD is None and not _REQUIRE_REAL_BINARY,
        reason='claude binary not available',
    ),
    # The first test of a session also downloads the second release
    pytest.mark.timeout(900),
]


@dataclass(frozen=True)
class OwnProfile:
    """A profile main() installed on the second release, with what the tests run against it."""

    root: Path
    home: Path
    config: Path
    channel: FakeReleaseChannel
    release: RealRelease

    @property
    def release_file(self) -> Path:
        """The profile's release file."""
        return self.home / '.claude' / PROFILE / 'bin' / binary_name()

    def setup(self, *args: str) -> subprocess.CompletedProcess[str]:
        """Run main() in a child interpreter in the isolated home with ``args``."""
        env = support.isolated_home_env(self.home)
        env.update({
            'PYTHONPATH': str(_REPO_ROOT),
            RELEASE_URL_VARIABLE: self.channel.url,
            INSTALLER_RECORD_VARIABLE: str(self.root / 'installer-record.jsonl'),
        })
        if sys.platform != 'win32':
            env.setdefault('SHELL', '/bin/bash')
        return subprocess.run(
            [sys.executable, str(_SETUP_CHILD), *args],
            cwd=self.home, env=env, capture_output=True, encoding='utf-8', errors='replace', check=False,
            timeout=_SETUP_TIMEOUT,
        )


def _printed(completed: subprocess.CompletedProcess[str]) -> str:
    return (completed.stdout + completed.stderr).replace('\r\n', '\n')


@pytest.fixture(scope='module')
def own(tmp_path_factory: pytest.TempPathFactory, second_release: RealRelease) -> Iterator[OwnProfile]:
    """Install the profile on the second release through main()."""
    assert support.CLAUDE_CMD is not None
    root, cleanup = support.workspace_root(tmp_path_factory.mktemp('profile-release-leftovers'))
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
        profile = OwnProfile(root=root, home=home, config=config, channel=channel, release=second_release)
        completed = profile.setup(str(config), '--command-names', PROFILE, '--yes', '--no-admin')
        assert completed.returncode == 0, _printed(completed)[-6000:]
        yield profile
    finally:
        channel.stop()
        cleanup()


@dataclass
class Session:
    """A session of the profile's release file, with its markers."""

    own: OwnProfile
    tool_marker: Path
    hook_marker: Path

    def start(self, server: FakeAnthropicServer) -> sessions.ToolSession:
        root = self.own.root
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
        argv = [str(self.own.release_file), *sessions.tool_session_args(_PROMPT, '--settings', str(settings))]
        return sessions.ToolSession(argv, env=env, cwd=project_dir, server=server, output_dir=root / 'session-output')

    def tool_command(self) -> str:
        return f'echo {_TOOL_SENTINEL} > "{self.tool_marker.as_posix()}" && echo {_TOOL_SENTINEL}'


def _session(own: OwnProfile, name: str) -> Session:
    markers = own.root / name
    markers.mkdir()
    return Session(own, markers / 'tool-ran.txt', markers / 'hook-events.jsonl')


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


def test_control_session_runs_its_tool_from_the_release_file(own: OwnProfile) -> None:
    """Held and released with nothing done in between, the profile's release file runs the tool and the hook."""
    session = _session(own, 'control')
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


def test_release_a_session_runs_stays_until_the_session_ends(own: OwnProfile) -> None:
    """The flagged run keeps the file the held session runs; the session finishes; the next flagged run removes it."""
    release_file = own.release_file
    own.config.write_text(yaml.safe_dump({'name': 'Own Release'}, sort_keys=False), encoding='utf-8')
    kept_row = f'[kept: in use by a running session] Claude Code release {own.release.version}: {release_file}'
    session = _session(own, 'under-removal')
    server = FakeAnthropicServer(bash_command=session.tool_command(), hold=True).start()
    try:
        with session.start(server) as running:
            running.wait_for_held_answer()

            kept = own.setup(*FLAGGED)
            present_while_held = release_file.is_file()

            assert running.running(), 'the session ended while the setup ran'
            server.release()
            run = running.wait()
    finally:
        server.stop()

    _assert_tool_ran_and_turn_completed(session, server, run, note='a flagged run ran while the answer was held')
    assert kept.returncode == 0, _printed(kept)[-6000:]
    assert kept_row in _printed(kept), _printed(kept)[-6000:]
    assert present_while_held

    removed = own.setup(*FLAGGED)

    assert removed.returncode == 0, _printed(removed)[-6000:]
    assert f'[remove] Claude Code release {own.release.version}: {release_file}' in _printed(removed)
    assert not release_file.exists()
    assert not release_file.parent.exists()
