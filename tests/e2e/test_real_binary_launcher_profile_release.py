"""The real Claude Code started through the launch.sh of a profile that runs its own release.

The profile's release is a copy of the machine's binary at
``<profile>/bin/claude[.exe]``, and launch.sh is the one
create_launcher_script() writes for it, run in an isolated home against the
offline fake Messages API:

- ``update``, ``install``, ``--update`` and ``--upgrade`` through the
  launcher print Claude Code's refusal and leave every place Claude Code
  installs itself -- ``<home>/.local/bin``, its versions, staging and locks
  directories -- as it was, because the launcher exports the update
  controls; the control runs ``update`` on the same copy without the
  launcher and finds it installing into the isolated home, which shows that
  the check can see such a write;
- a ``UserPromptSubmit`` hook, the Bash tool and the ``Stop`` hook of a
  session started through the launcher (through ``bash --login`` on
  Windows, as the profile's CMD and PowerShell entry points start it) resolve
  ``claude`` to the profile's release, with another ``claude`` first on the
  caller's PATH; the control starts the same session through a launcher of a
  profile that runs the machine's binary and finds the same probe resolving
  the other ``claude``, which shows that the hooks and the tool ran and that
  the probe tells the two apart.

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
from unittest.mock import patch

import pytest

from scripts import install_claude
from scripts import setup_environment
from scripts.setup_environment import ProfileBinary
from tests.e2e import linked_entries_support as support
from tests.e2e import tool_session_support as sessions
from tests.e2e.fake_anthropic_api import FakeAnthropicServer
from tests.e2e.launcher_support import same_path
from tests.e2e.release_channel_support import binary_name

_REQUIRE_REAL_BINARY = os.environ.get('CLAUDE_CODE_TOOLBOX_REQUIRE_REAL_BINARY') == '1'
_PROFILE_NAME = 'e2e-release'
_PROMPT = 'Run the probe.'
_TOOL_SENTINEL = 'ZQX-NESTED-CLAUDE-5a71d3'
_DECOY_VERSION = '0.0.0 (decoy)'
# The commands that update or install Claude Code: two subcommands, and the
# two flags Claude Code dispatches as the update command when given alone.
_UPDATE_COMMANDS = [['update'], ['install'], ['--update'], ['--upgrade']]
# Where a session's hooks and its Bash tool record what claude resolves to.
_PROBE_LABELS = ('UserPromptSubmit', 'tool', 'Stop')
# Seconds the control's update may take: it can download a whole release.
_UPDATE_TIMEOUT_SECONDS = 600

pytestmark = [
    pytest.mark.real_binary,
    pytest.mark.skipif(
        support.CLAUDE_CMD is None and not _REQUIRE_REAL_BINARY,
        reason='claude binary not available',
    ),
]

# The probe a hook and the Bash tool source: it records the claude a command
# started from the session resolves, that claude's version, and the PATH and
# ORIGINAL_PATH it ran with, in a file named after PROBE_LABEL. Sourced
# rather than run, so it measures the shell Claude Code itself picked.
_PROBE_SOURCE = '''\
resolved="$(command -v claude 2>/dev/null || true)"
native="$(cygpath -m "$resolved" 2>/dev/null || printf '%s' "$resolved")"
version="$(claude --version 2>/dev/null | head -n 1)"
{{
  printf 'resolved=%s\\n' "$native"
  printf 'version=%s\\n' "$version"
  printf 'path=%s\\n' "$PATH"
  printf 'original_path=%s\\n' "${{ORIGINAL_PATH-<unset>}}"
}} > '{records}/'"$PROBE_LABEL"'.txt'
'''


@dataclass(frozen=True)
class Run:
    """One run of the launcher or of the copy, and what it produced."""

    argv: list[str]
    returncode: int
    stdout: str
    stderr: str

    @property
    def output(self) -> str:
        """Standard output and standard error together."""
        return self.stdout + self.stderr

    def describe(self) -> str:
        """Summarize the run for an assertion message."""
        return (
            f'argv={self.argv!r}\nreturncode={self.returncode}\n'
            f'stdout={self.stdout[-3000:]!r}\nstderr={self.stderr[-3000:]!r}'
        )


@dataclass
class ReleaseProfile:
    """A profile in an isolated home whose launch.sh starts its own copy of the release."""

    root: Path
    home: Path
    profile_dir: Path
    project_dir: Path
    binary: Path
    copy: Path

    def install_launcher(self, *, own_release: bool = True) -> Path:
        """Write launch.sh as an install writes it, spelled against the isolated home.

        Args:
            own_release: Whether the launcher starts the profile's release;
                otherwise it starts claude from PATH, as a profile that runs
                the machine's binary does.

        Returns:
            The launch.sh path.
        """
        claude_binary = ProfileBinary(path=self.binary, owner=_PROFILE_NAME) if own_release else None
        with patch.object(setup_environment, 'get_real_user_home', return_value=self.home):
            created = setup_environment.create_launcher_script(
                self.profile_dir, _PROFILE_NAME, None, 'replace', has_profile_mcp_servers=False,
                claude_binary=claude_binary,
            )
        assert created is not None
        return created[1]

    def env(self, api_url: str) -> dict[str, str]:
        """Return the environment of a launch: an isolated home without any update control.

        The per-user data and state directories lie inside the isolated
        home, so every place Claude Code installs itself does.

        Args:
            api_url: Base URL of the fake API server.

        Returns:
            The environment mapping for subprocess.
        """
        env = support.claude_child_env(config_dir=self.profile_dir, home=self.home, api_url=api_url)
        for name in setup_environment.MACHINE_WIDE_ENV_CONTROLS:
            env.pop(name, None)
        for name, relative in (('XDG_DATA_HOME', ('.local', 'share')), ('XDG_STATE_HOME', ('.local', 'state'))):
            directory = self.home.joinpath(*relative)
            directory.mkdir(parents=True, exist_ok=True)
            env[name] = str(directory)
        return env

    def install_locations(self) -> list[Path]:
        """Return every directory Claude Code installs itself into under this home."""
        return [
            self.home / '.local' / 'bin',
            self.home / '.local' / 'share' / 'claude',
            self.home / '.cache' / 'claude',
            self.home / '.local' / 'state' / 'claude',
        ]


def _bash() -> str:
    bash = setup_environment.find_bash_windows() if sys.platform == 'win32' else shutil.which('bash')
    assert bash is not None, 'bash is required to run the toolbox launcher'
    return bash


def _run(argv: list[str], *, env: dict[str, str], cwd: Path, timeout: float = 120) -> Run:
    completed = subprocess.run(
        argv, cwd=cwd, env=env, capture_output=True, encoding='utf-8', errors='replace', stdin=subprocess.DEVNULL,
        check=False, timeout=timeout,
    )
    return Run(argv=argv, returncode=completed.returncode, stdout=completed.stdout, stderr=completed.stderr)


def _snapshot(directories: list[Path]) -> dict[str, str]:
    """Fingerprint every entry below the directories: a file by its sha256, a directory by a marker.

    Args:
        directories: The directories to walk; an absent one contributes nothing.

    Returns:
        A mapping from each entry's path to its fingerprint.
    """
    entries: dict[str, str] = {}
    for directory in directories:
        if not directory.exists():
            continue
        entries[str(directory)] = 'directory'
        for path in sorted(directory.rglob('*')):
            if path.is_file():
                with path.open('rb') as handle:
                    entries[str(path)] = hashlib.file_digest(handle, 'sha256').hexdigest()
            else:
                entries[str(path)] = 'directory' if path.is_dir() else 'other'
    return entries


@pytest.fixture(scope='module')
def release_copy(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Path]:
    """Copy the machine's binary once for the module; each profile links or copies this file.

    Yields:
        The copy, removed when the module's tests are done.
    """
    assert support.CLAUDE_CMD is not None
    directory = tmp_path_factory.mktemp('release-copy')
    copy = directory / binary_name()
    shutil.copy2(support.CLAUDE_CMD.resolve(), copy)
    try:
        yield copy
    finally:
        shutil.rmtree(directory, ignore_errors=True)


@pytest.fixture
def profile(tmp_path: Path, release_copy: Path) -> Iterator[ReleaseProfile]:
    """Provide a profile in an isolated home with the release at <profile>/bin and a trusted project."""
    root, cleanup = support.workspace_root(tmp_path)
    try:
        home = root / 'home'
        profile_dir = home / '.claude' / _PROFILE_NAME
        binary = profile_dir / 'bin' / binary_name()
        binary.parent.mkdir(parents=True)
        try:
            os.link(release_copy, binary)
        except OSError:
            shutil.copy2(release_copy, binary)
        project_dir = root / 'project'
        project_dir.mkdir()
        (profile_dir / 'config.json').write_text('{}', encoding='utf-8')
        support.seed_global_config(profile_dir, project_dir)
        yield ReleaseProfile(
            root=root, home=home, profile_dir=profile_dir, project_dir=project_dir, binary=binary, copy=release_copy,
        )
    finally:
        cleanup()


@pytest.mark.timeout(300)
@pytest.mark.parametrize('args', _UPDATE_COMMANDS, ids=' '.join)
def test_update_commands_are_refused_through_the_launcher(profile: ReleaseProfile, args: list[str]) -> None:
    """Each update path prints Claude Code's refusal through the launcher and installs nothing anywhere."""
    launch_sh = profile.install_launcher()
    server = FakeAnthropicServer().start()
    try:
        before = _snapshot(profile.install_locations())
        binary_before = profile.binary.stat()

        run = _run([_bash(), launch_sh.as_posix(), *args], env=profile.env(server.url), cwd=profile.project_dir)
    finally:
        server.stop()

    assert run.returncode == 0, run.describe()
    assert install_claude.CLAUDE_UPDATES_DISABLED_MESSAGE in run.output, run.describe()
    assert _snapshot(profile.install_locations()) == before, run.describe()
    after = profile.binary.stat()
    assert (after.st_size, after.st_mtime_ns) == (binary_before.st_size, binary_before.st_mtime_ns)


@pytest.mark.timeout(_UPDATE_TIMEOUT_SECONDS + 300)
def test_update_without_the_launcher_installs_into_the_home(profile: ReleaseProfile) -> None:
    """Control: the same copy, started directly without the controls, installs itself into the isolated home.

    Observed on Windows; on another system an update that writes nothing is
    reported as a skip, and the refusal test keeps to its own assertions.
    """
    server = FakeAnthropicServer().start()
    try:
        before = _snapshot(profile.install_locations())

        run = _run(
            [str(profile.binary), 'update'], env=profile.env(server.url), cwd=profile.project_dir,
            timeout=_UPDATE_TIMEOUT_SECONDS,
        )
    finally:
        server.stop()

    installed = profile.home / '.local' / 'bin' / binary_name()
    if not installed.exists() and sys.platform != 'win32':
        pytest.skip(f'update without the controls installed nothing into the isolated home here:\n{run.describe()}')
    assert run.returncode == 0, run.describe()
    assert installed.exists(), run.describe()
    assert _snapshot(profile.install_locations()) != before, run.describe()


def _write_decoy(profile: ReleaseProfile) -> Path:
    """Write a ``claude`` that only prints a version no release has.

    Returns:
        The directory holding it.
    """
    decoy_dir = profile.root / 'decoy-bin'
    decoy_dir.mkdir()
    decoy = decoy_dir / 'claude'
    decoy.write_text(f"#!/bin/sh\necho '{_DECOY_VERSION}'\n", encoding='utf-8', newline='\n')
    decoy.chmod(0o755)
    return decoy_dir


def _probe_command(probe: Path, label: str) -> str:
    return f"PROBE_LABEL={label}; . '{probe.as_posix()}'"


def _start_session(profile: ReleaseProfile, *, own_release: bool, path_head: Path) -> dict[str, dict[str, str]]:
    """Run one tool turn through the profile's launcher with the probe in two hooks and in the tool.

    Args:
        profile: The profile.
        own_release: Whether the launcher starts the profile's release.
        path_head: The directory put first on the caller's PATH.

    Returns:
        The probe records by label, each with its resolved, version, path
        and original_path fields.
    """
    records_dir = profile.root / 'probe-records'
    records_dir.mkdir()
    probe = profile.root / 'nested_claude_probe.sh'
    probe.write_text(_PROBE_SOURCE.format(records=records_dir.as_posix()), encoding='utf-8', newline='\n')
    hooks = {
        event: [{'matcher': '', 'hooks': [{'type': 'command', 'command': _probe_command(probe, event)}]}]
        for event in ('UserPromptSubmit', 'Stop')
    }
    (profile.profile_dir / 'config.json').write_text(json.dumps({'hooks': hooks}), encoding='utf-8')
    launch_sh = profile.install_launcher(own_release=own_release)
    server = FakeAnthropicServer(bash_command=f'{_probe_command(probe, "tool")} && echo {_TOOL_SENTINEL}').start()
    try:
        env = profile.env(server.url)
        env['PATH'] = os.pathsep.join([str(path_head), env.get('PATH', '')])
        login = ['--login'] if sys.platform == 'win32' else []
        argv = [_bash(), *login, launch_sh.as_posix(), *sessions.tool_session_args(_PROMPT)]
        with sessions.ToolSession(
            argv, env=env, cwd=profile.project_dir, server=server, output_dir=profile.root / 'output',
        ) as session:
            run = session.wait()
    finally:
        server.stop()
    assert run.returncode == 0, run.describe()
    assert sessions.denied_tools(run) == [], run.describe()
    assert len(run.bodies) == sessions.TOOL_SESSION_TURNS, run.describe()
    records = {
        path.stem: dict(line.split('=', 1) for line in path.read_text(encoding='utf-8').splitlines() if '=' in line)
        for path in records_dir.glob('*.txt')
    }
    assert sorted(records) == sorted(_PROBE_LABELS), f'{records}\n{run.describe()}'
    return records


def _resolved_directory(record: dict[str, str]) -> str:
    """Return the directory of the claude a probe record resolved."""
    return str(Path(record['resolved']).parent)


@pytest.mark.timeout(300)
def test_hooks_and_the_bash_tool_resolve_claude_to_the_profile_release(profile: ReleaseProfile) -> None:
    """A claude that a hook or the Bash tool starts is the profile's release, with another claude first on PATH."""
    decoy_dir = _write_decoy(profile)
    version = subprocess.run(
        [str(profile.copy), '--version'], capture_output=True, text=True, check=True, timeout=60,
    ).stdout.splitlines()[0].strip()

    records = _start_session(profile, own_release=True, path_head=decoy_dir)

    for label in _PROBE_LABELS:
        record = records[label]
        assert same_path(_resolved_directory(record), profile.binary.parent), f'{label}: {record}'
        assert record['version'] == version, f'{label}: {record}'


@pytest.mark.timeout(300)
def test_control_machine_binary_launcher_resolves_the_other_claude(profile: ReleaseProfile) -> None:
    """Control: through a machine-binary launcher the same probe resolves the claude first on the caller's PATH."""
    records = _start_session(profile, own_release=False, path_head=profile.copy.parent)

    for label in _PROBE_LABELS:
        record = records[label]
        assert same_path(_resolved_directory(record), profile.copy.parent), f'{label}: {record}'
        assert not same_path(_resolved_directory(record), profile.binary.parent), f'{label}: {record}'
