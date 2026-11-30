"""Real-binary E2E tests of the installer's target mode.

Target mode installs one Claude Code release into one directory. A profile
that runs its own release keeps it there and gets a new release by the same
replacement while its sessions may be running from the file, so these tests
run the real binary and real releases:

- a session started from the directory's binary, held mid-turn by the fake
  Messages API while target mode installs a second release into the same
  directory, still runs its Bash tool call and its Stop hook and finishes;
  the directory then holds the second release, and on Windows the replaced
  binary, renamed aside while the session ran, is deleted by the next
  target-mode run once nothing runs from it;
- a control session from the same kind of directory, held and released with
  nothing installed in between, shows the tool and the hook running, so a
  failure of the replacement test is told apart from a session that could
  not run its tool at all;
- target mode, which runs the installed release's ``--version``, writes
  nothing in the home and its per-user directories except the ~/.local/bin
  PATH step's shell files on Linux and macOS.

The second release is a real release other than the machine's (the
session's second_release fixture downloads it once through target mode
against the release bucket); every install here serves it from a local
FakeReleaseChannel. Skipped when the binary is absent;
CLAUDE_CODE_TOOLBOX_REQUIRE_REAL_BINARY=1 (set in CI) turns absence into a
failure instead of a silent skip.
"""

from __future__ import annotations

import json
import os
import shutil
import sys
import time
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import pytest

from tests.e2e import linked_entries_support as support
from tests.e2e import tool_session_support as sessions
from tests.e2e.fake_anthropic_api import FakeAnthropicServer
from tests.e2e.installer_child_support import INSTALL_DIR_VARIABLE
from tests.e2e.installer_child_support import SHELL_PATH_FILES
from tests.e2e.installer_child_support import VERSION_VARIABLE
from tests.e2e.installer_child_support import InstallerSandbox
from tests.e2e.installer_child_support import changed_paths
from tests.e2e.installer_child_support import tree_snapshot
from tests.e2e.release_channel_support import FakeReleaseChannel
from tests.e2e.release_channel_support import RealRelease
from tests.e2e.release_channel_support import binary_name
from tests.e2e.release_channel_support import reported_version

_REQUIRE_REAL_BINARY = os.environ.get('CLAUDE_CODE_TOOLBOX_REQUIRE_REAL_BINARY') == '1'
_PROMPT = 'Run the probe.'
_TOOL_SENTINEL = 'ZQX-TOOL-REPLACE-5d2e7a'
WINDOWS = sys.platform == 'win32'

pytestmark = [
    pytest.mark.real_binary,
    pytest.mark.skipif(
        support.CLAUDE_CMD is None and not _REQUIRE_REAL_BINARY,
        reason='claude binary not available',
    ),
    # The first test of a session also downloads the second release
    pytest.mark.timeout(900),
]


@dataclass
class ReleaseWorkspace:
    """A directory holding a copy of the machine's release, an isolated home, and the session's markers."""

    root: Path
    bin_dir: Path
    home: Path
    config_dir: Path
    project_dir: Path
    settings: Path
    tool_marker: Path
    hook_marker: Path

    @property
    def binary(self) -> Path:
        """The directory's Claude Code binary."""
        return self.bin_dir / binary_name()

    def tool_command(self) -> str:
        """The Bash command of the tool call: it writes the tool marker and prints the sentinel."""
        return f'echo {_TOOL_SENTINEL} > "{self.tool_marker.as_posix()}" && echo {_TOOL_SENTINEL}'

    def start(self, server: FakeAnthropicServer) -> sessions.ToolSession:
        """Start a session of the directory's binary with the Stop hook settings.

        Args:
            server: The fake API server the session talks to.

        Returns:
            The running session.
        """
        env = support.claude_child_env(config_dir=self.config_dir, home=self.home, api_url=server.url)
        argv = [str(self.binary), *sessions.tool_session_args(_PROMPT, '--settings', str(self.settings))]
        return sessions.ToolSession(argv, env=env, cwd=self.project_dir, server=server, output_dir=self.root / 'output')


@pytest.fixture
def workspace(tmp_path: Path) -> Iterator[ReleaseWorkspace]:
    """Provide a directory with a copy of the machine's release and a home seeded to start without prompts."""
    assert support.CLAUDE_CMD is not None
    root, cleanup = support.workspace_root(tmp_path)
    try:
        bin_dir = root / 'bin'
        bin_dir.mkdir()
        # The machine's claude may be a symlink into a versions directory;
        # the copy is of the file it resolves to
        shutil.copy2(Path(support.CLAUDE_CMD).resolve(), bin_dir / binary_name())
        home = root / 'home'
        config_dir = home / '.claude'
        config_dir.mkdir(parents=True)
        project_dir = root / 'project'
        project_dir.mkdir()
        support.seed_global_config(config_dir, project_dir)
        hook_marker = root / 'hook-events.jsonl'
        settings = root / 'settings.json'
        settings.write_text(
            json.dumps({'hooks': sessions.marker_hooks(root, hook_marker, ['Stop'])}), encoding='utf-8',
        )
        yield ReleaseWorkspace(
            root=root, bin_dir=bin_dir, home=home, config_dir=config_dir, project_dir=project_dir,
            settings=settings, tool_marker=root / 'tool-ran.txt', hook_marker=hook_marker,
        )
    finally:
        cleanup()


@pytest.fixture
def channel(second_release: RealRelease) -> Iterator[FakeReleaseChannel]:
    """Serve the second release from 127.0.0.1 under its real version."""
    release_channel = FakeReleaseChannel().start()
    release_channel.add_release(second_release.version, second_release.binary)
    try:
        yield release_channel
    finally:
        release_channel.stop()


def _assert_tool_ran_and_turn_completed(
    workspace: ReleaseWorkspace, server: FakeAnthropicServer, run: support.ClaudeRun, note: str = '',
) -> None:
    message = f'{run.describe()}\n{note}'
    assert run.returncode == 0, message
    assert run.result is not None, message
    assert len(run.bodies) == sessions.TOOL_SESSION_TURNS, message
    assert sessions.denied_tools(run) == [], message
    assert workspace.tool_marker.read_text(encoding='utf-8').strip() == _TOOL_SENTINEL, message
    results = server.tool_results()
    assert len(results) == 1, results
    assert results[0].strip() == _TOOL_SENTINEL, results
    assert sessions.hook_events(workspace.hook_marker) == ['Stop'], message


def _old_files(directory: Path) -> list[str]:
    return sorted(path.name for path in directory.glob(f'{binary_name()}.old*'))


def test_control_session_runs_its_tool_from_the_directory(workspace: ReleaseWorkspace) -> None:
    """Held and released with nothing installed in between, the directory's binary runs the tool and the hook."""
    server = FakeAnthropicServer(bash_command=workspace.tool_command(), hold=True).start()
    try:
        with workspace.start(server) as session:
            session.wait_for_held_answer()
            assert session.running()
            server.release()
            run = session.wait()
    finally:
        server.stop()

    _assert_tool_ran_and_turn_completed(workspace, server, run)


def test_session_survives_replace(
    workspace: ReleaseWorkspace, channel: FakeReleaseChannel, second_release: RealRelease,
) -> None:
    """A session keeps running its turn while target mode replaces the binary it runs from."""
    installer = InstallerSandbox(workspace.root / 'installer')
    server = FakeAnthropicServer(bash_command=workspace.tool_command(), hold=True).start()
    try:
        with workspace.start(server) as session:
            session.wait_for_held_answer()
            held_at = time.monotonic()
            install = installer.run(
                {INSTALL_DIR_VARIABLE: str(workspace.bin_dir), VERSION_VARIABLE: second_release.version},
                release_url=channel.url,
            )
            held_seconds = round(time.monotonic() - held_at, 1)
            old_during_session = _old_files(workspace.bin_dir)
            assert install.returncode == 0, install.describe()
            assert session.running(), f'the session ended while the release was replaced\n{install.describe()}'
            server.release()
            run = session.wait()
    finally:
        server.stop()

    _assert_tool_ran_and_turn_completed(
        workspace, server, run, note=f'the answer was held {held_seconds} s while the release was replaced',
    )
    assert reported_version(workspace.binary) == second_release.version
    if WINDOWS:
        # The running binary could only be renamed aside; once the session
        # ended, the next run deletes it and downloads nothing
        assert old_during_session == [f'{binary_name()}.old'], old_during_session
        sweep = installer.run(
            {INSTALL_DIR_VARIABLE: str(workspace.bin_dir), VERSION_VARIABLE: second_release.version},
            release_url=channel.url,
        )
        assert sweep.returncode == 0, sweep.describe()
    else:
        assert old_during_session == []
    assert sorted(path.name for path in workspace.bin_dir.iterdir()) == [binary_name()]
    assert channel.binary_downloads() == [second_release.version]


def test_target_mode_writes_only_its_directory(
    tmp_path: Path, channel: FakeReleaseChannel, second_release: RealRelease,
) -> None:
    """Installing and probing a real release changes nothing in the home but the PATH step's shell files."""
    sandbox = InstallerSandbox(tmp_path / 'sandbox')
    target_dir = tmp_path / 'profile' / 'bin'
    home_before = tree_snapshot(sandbox.home)
    temp_before = tree_snapshot(sandbox.temp)

    run = sandbox.run(
        {INSTALL_DIR_VARIABLE: str(target_dir), VERSION_VARIABLE: second_release.version}, release_url=channel.url,
    )

    assert run.returncode == 0, run.describe()
    assert sorted(path.name for path in target_dir.iterdir()) == [binary_name()]
    assert reported_version(target_dir / binary_name()) == second_release.version
    # What the release's own --version left in the temporary directory, which
    # is outside the home, is not judged; it is named when the home check fails
    temp_changes = sorted(changed_paths(temp_before, tree_snapshot(sandbox.temp)))
    changes = changed_paths(home_before, tree_snapshot(sandbox.home))
    allowed = set() if WINDOWS else {'.local', '.local/bin'} | SHELL_PATH_FILES
    assert changes <= allowed, f'home: {sorted(changes - allowed)}; temporary directory: {temp_changes}'
    assert not (sandbox.home / '.local' / 'bin' / binary_name()).exists()
    assert not (sandbox.home / '.claude.json').exists()
    assert not (sandbox.home / '.claude').exists()
