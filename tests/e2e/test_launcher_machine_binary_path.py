"""E2E tests for a machine-binary profile started from a session of a profile that runs its own release.

The launcher of a profile with a release of its own puts the release's
directory first on PATH (on Windows also on ORIGINAL_PATH), so a claude its
session's hooks and Bash tool start is that release, and lists the directory
in CLAUDE_CODE_TOOLBOX_PROFILE_RELEASE_DIRS. The launcher of a profile that
runs the machine's binary, started from such a session, leaves every listed
directory out of PATH and ORIGINAL_PATH before it looks claude up, so it
starts the machine's binary and its own session finds no release of another
profile on PATH. A directory a user put on PATH stays. The own-release
launcher also exports the update controls; the outermost one first records
the values its caller had in CLAUDE_CODE_TOOLBOX_CALLER_<NAME>, and the
machine-binary launcher gives the controls those values back, so its
session has Claude Code's updates as the terminal that started the outer
session had them.

Each test runs the own-release profile's launcher for real: its stub release
(a native executable on Windows) records the environment its session would
hand a child, and the machine-binary profile's entry points start from that
environment, as the session's Bash tool would start them. The machine's
binary is a stub release of another version in a directory first on the
caller's PATH.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from scripts.setup_environment import ProfileBinary
from scripts.setup_environment import create_launcher_script
from scripts.setup_environment import register_global_command
from tests.e2e.launcher_support import LAUNCHER_VARIANTS
from tests.e2e.launcher_support import PATH_CONVERSION_VARIABLES
from tests.e2e.launcher_support import WINDOWS_GIT_BASH
from tests.e2e.launcher_support import cmd_command
from tests.e2e.launcher_support import find_bash
from tests.e2e.launcher_support import find_powershell
from tests.e2e.launcher_support import powershell_command
from tests.e2e.launcher_support import seed_profile
from tests.e2e.release_channel_support import STUB_HOLD_VARIABLE
from tests.e2e.release_channel_support import STUB_RECORD_VARIABLE
from tests.e2e.release_channel_support import StubReleases
from tests.e2e.release_channel_support import StubRun
from tests.e2e.release_channel_support import binary_name
from tests.e2e.release_channel_support import read_stub_runs
from tests.e2e.shells import LOGIN_SHELL_INHERITED_PATH

IS_WINDOWS = sys.platform == 'win32'
OWN = 'own'
NESTED = 'own-two'
MACHINE = 'mach'
MACHINE_ALIAS = 'mach-alias'
OWN_RELEASE = '2.1.900'
NESTED_RELEASE = '2.1.901'
MACHINE_RELEASE = '2.1.800'
PROBE_ARG = '--probe-arg'

# The variable an own-release launcher lists its release's directory in
RELEASE_DIRS_VARIABLE = 'CLAUDE_CODE_TOOLBOX_PROFILE_RELEASE_DIRS'
UPDATE_CONTROLS = ('DISABLE_AUTOUPDATER', 'DISABLE_UPDATES', 'CLAUDE_CODE_IDE_SKIP_AUTO_INSTALL')
# The variables in which the outermost own-release launcher records its caller's controls
CALLER_RECORD_PREFIX = 'CLAUDE_CODE_TOOLBOX_CALLER_'


def _machine_dir(paths: dict[str, Path]) -> Path:
    """The directory of the machine's binary, first on the caller's PATH."""
    return paths['home'].parent / 'machine-bin'


def _release_dir(paths: dict[str, Path], name: str) -> Path:
    return paths['claude_dir'] / name / 'bin'


def _require_shells() -> str:
    """Return the bash that runs the launchers, or skip when this host lacks the shells the tests start."""
    bash = find_bash()
    if bash is None:
        pytest.skip('bash unavailable')
    if IS_WINDOWS and (not WINDOWS_GIT_BASH.exists() or find_powershell() is None):
        pytest.skip('Git Bash at its standard location and PowerShell are required')
    return bash


def _install_own(paths: dict[str, Path], stub_releases: StubReleases, name: str, release: str) -> Path:
    """Install a profile whose launcher starts its own stub release; return its directory."""
    profile_dir = paths['claude_dir'] / name
    seed_profile(profile_dir, None)
    binary = stub_releases.write(_release_dir(paths, name) / binary_name(), release)
    result = create_launcher_script(
        profile_dir, name, None, 'replace', has_profile_mcp_servers=True,
        claude_binary=ProfileBinary(path=binary, owner=name),
    )
    assert result is not None
    return profile_dir


def _install_machine(paths: dict[str, Path], stub_releases: StubReleases, prompt: str | None, mode: str) -> Path:
    """Install a machine-binary profile with its global commands, and the machine's binary; return its directory."""
    stub_releases.write(_machine_dir(paths) / binary_name(), MACHINE_RELEASE)
    profile_dir = paths['claude_dir'] / MACHINE
    seed_profile(profile_dir, prompt)
    result = create_launcher_script(profile_dir, MACHINE, prompt, mode, has_profile_mcp_servers=True)
    assert result is not None
    main_launcher, launch_sh = result
    assert register_global_command(main_launcher, MACHINE, [MACHINE_ALIAS], launch_script_path=launch_sh)
    return profile_dir


def _caller_env(paths: dict[str, Path], controls: dict[str, str] | None = None) -> dict[str, str]:
    """The environment of a terminal with the machine's binary first on PATH and no profile session around it.

    Args:
        paths: The isolated home.
        controls: The update controls the terminal holds, such as the ones a
            machine pin sets in the OS environment; none when omitted.

    Returns:
        The environment.
    """
    dropped = {
        'CLAUDE_CONFIG_DIR', LOGIN_SHELL_INHERITED_PATH, STUB_HOLD_VARIABLE, RELEASE_DIRS_VARIABLE,
        *PATH_CONVERSION_VARIABLES, *UPDATE_CONTROLS,
    }
    env = {
        key: value for key, value in os.environ.items()
        if key.upper() not in dropped and not key.upper().startswith(CALLER_RECORD_PREFIX)
    }
    env.update(controls or {})
    env['HOME'] = str(paths['home'])
    env['USERPROFILE'] = str(paths['home'])
    env['PATH'] = os.pathsep.join([str(_machine_dir(paths)), env.get('PATH', ''), str(paths['local_bin'])])
    return env


def _start(command: list[str] | str, env: dict[str, str], record: Path) -> list[StubRun]:
    """Run an entry point that must succeed; return the stub release runs it caused, oldest first."""
    record.unlink(missing_ok=True)
    completed = subprocess.run(
        command, env={**env, STUB_RECORD_VARIABLE: str(record)}, capture_output=True, text=True,
        encoding='utf-8', errors='replace', check=False, timeout=120,
    )
    output = f'stdout: {completed.stdout}\nstderr: {completed.stderr}'
    assert completed.returncode == 0, f'{command} failed with {completed.returncode}:\n{output}'
    runs = read_stub_runs(record)
    assert runs, f'{command} started no Claude Code:\n{output}'
    return runs


def _own_entry_point(bash: str, profile_dir: Path) -> list[str] | str:
    """How a person starts an own-release profile: start.cmd (a Git Bash login shell) on Windows, launch.sh elsewhere."""
    if IS_WINDOWS:
        return cmd_command(profile_dir / 'start.cmd', PROBE_ARG)
    return [bash, str(profile_dir / 'launch.sh'), PROBE_ARG]


def _session_env(bash: str, profile_dir: Path, env: dict[str, str], record: Path, release: str) -> dict[str, str]:
    """Start an own-release profile and return the environment its session hands the processes it starts."""
    runs = _start(_own_entry_point(bash, profile_dir), env, record)
    assert [run.version for run in runs] == [release], [(run.version, run.executable) for run in runs]
    return dict(runs[-1].env)


def _machine_entry_points(bash: str, paths: dict[str, Path], profile_dir: Path) -> list[tuple[str, list[str] | str]]:
    """Every entry point this platform registers for the machine-binary profile, each started with PROBE_ARG."""
    local_bin = paths['local_bin']
    entry_points: list[tuple[str, list[str] | str]] = [('launch.sh', [bash, str(profile_dir / 'launch.sh'), PROBE_ARG])]
    if not IS_WINDOWS:
        return [*entry_points, *((name, [str(local_bin / name), PROBE_ARG]) for name in (MACHINE, MACHINE_ALIAS))]
    powershell = find_powershell()
    assert powershell is not None
    entry_points += [
        ('start.cmd', cmd_command(profile_dir / 'start.cmd', PROBE_ARG)),
        ('start.ps1', powershell_command(powershell, profile_dir / 'start.ps1', PROBE_ARG)),
    ]
    for name in (MACHINE, MACHINE_ALIAS):
        entry_points += [
            (f'{name}.cmd', cmd_command(local_bin / f'{name}.cmd', PROBE_ARG)),
            (f'{name}.ps1', powershell_command(powershell, local_bin / f'{name}.ps1', PROBE_ARG)),
            (name, [bash, str(local_bin / name), PROBE_ARG]),
        ]
    return entry_points


def _entries(value: str) -> list[str]:
    """Split a PATH-like value the way the stub received it: ``C:\\a;C:\\b`` on Windows, ``/a:/b`` elsewhere."""
    if IS_WINDOWS and (';' in value or re.match(r'^[A-Za-z]:[\\/]', value)):
        return value.split(';')
    entries = value.split(':')
    if IS_WINDOWS:
        entries = [re.sub(r'^/([A-Za-z])/', r'\1:/', entry) for entry in entries]
    return entries


def _count(entries: list[str], directory: Path) -> int:
    """How many entries name ``directory``."""
    target = directory.resolve()
    return sum(1 for entry in entries if entry and Path(entry).resolve() == target)


def _assert_machine_session(
    runs: list[StubRun], paths: dict[str, Path], release_dirs: list[Path], controls: dict[str, str] | None = None,
) -> None:
    """Assert that every run is the machine's binary, finds no listed release directory and has the caller's controls.

    Args:
        runs: The runs a machine-binary entry point caused.
        paths: The isolated home.
        release_dirs: The release directories the sessions around it listed.
        controls: The update controls of the terminal that started the
            outermost session; none when omitted.
    """
    for run in runs:
        held = {name: run.env[name] for name in UPDATE_CONTROLS if name in run.env}
        assert held == (controls or {}), f'update controls {held}'
        records = sorted(name for name in run.env if name.upper().startswith(CALLER_RECORD_PREFIX))
        assert records == [], records
        assert run.version == MACHINE_RELEASE, (run.version, run.executable)
        path = _entries(run.env['PATH'])
        assert _count(path, _machine_dir(paths)) == 1, run.env['PATH']
        for directory in release_dirs:
            assert _count(path, directory) == 0, f'{directory} on PATH: {run.env["PATH"]}'
        if IS_WINDOWS:
            original = _entries(run.env[LOGIN_SHELL_INHERITED_PATH])
            assert _count(original, _machine_dir(paths)) == 1, run.env[LOGIN_SHELL_INHERITED_PATH]
            for directory in release_dirs:
                assert _count(original, directory) == 0, f'{directory} on ORIGINAL_PATH: {original}'
        assert RELEASE_DIRS_VARIABLE not in run.env, run.env[RELEASE_DIRS_VARIABLE]


@pytest.mark.usefixtures('e2e_isolated_home')
class TestFromOwnReleaseSession:
    """A machine-binary profile started inside an own-release profile's session runs the machine's binary."""

    @pytest.mark.parametrize(('variant', 'prompt', 'mode'), LAUNCHER_VARIANTS)
    def test_every_entry_point_starts_the_machine_binary_without_the_release_directory(
        self, e2e_isolated_home: dict[str, Path], stub_releases: StubReleases, tmp_path: Path,
        variant: str, prompt: str | None, mode: str,
    ) -> None:
        del variant
        bash = _require_shells()
        own_dir = _install_own(e2e_isolated_home, stub_releases, OWN, OWN_RELEASE)
        machine_dir = _install_machine(e2e_isolated_home, stub_releases, prompt, mode)
        session = _session_env(bash, own_dir, _caller_env(e2e_isolated_home), tmp_path / 'own.jsonl', OWN_RELEASE)
        assert _count(_entries(session['PATH']), _release_dir(e2e_isolated_home, OWN)) == 1, session['PATH']

        for label, command in _machine_entry_points(bash, e2e_isolated_home, machine_dir):
            runs = _start(command, session, tmp_path / 'machine.jsonl')
            try:
                assert runs[-1].argv[-1] == PROBE_ARG, runs[-1].argv
                _assert_machine_session(runs, e2e_isolated_home, [_release_dir(e2e_isolated_home, OWN)])
            except AssertionError as error:
                raise AssertionError(f'{label}: {error}') from error

    def test_nested_own_release_sessions_leave_both_directories_out(
        self, e2e_isolated_home: dict[str, Path], stub_releases: StubReleases, tmp_path: Path,
    ) -> None:
        """A machine profile started two own-release sessions deep drops the directory of each."""
        bash = _require_shells()
        own_dir = _install_own(e2e_isolated_home, stub_releases, OWN, OWN_RELEASE)
        nested_dir = _install_own(e2e_isolated_home, stub_releases, NESTED, NESTED_RELEASE)
        machine_dir = _install_machine(e2e_isolated_home, stub_releases, None, 'replace')
        outer = _session_env(bash, own_dir, _caller_env(e2e_isolated_home), tmp_path / 'own.jsonl', OWN_RELEASE)
        inner = _session_env(bash, nested_dir, outer, tmp_path / 'nested.jsonl', NESTED_RELEASE)
        release_dirs = [_release_dir(e2e_isolated_home, OWN), _release_dir(e2e_isolated_home, NESTED)]
        assert [_count(_entries(inner['PATH']), directory) for directory in release_dirs] == [1, 1], inner['PATH']

        for label, command in _machine_entry_points(bash, e2e_isolated_home, machine_dir):
            try:
                _assert_machine_session(
                    _start(command, inner, tmp_path / 'machine.jsonl'), e2e_isolated_home, release_dirs,
                )
            except AssertionError as error:
                raise AssertionError(f'{label}: {error}') from error

    def test_controls_the_terminal_held_come_back(
        self, e2e_isolated_home: dict[str, Path], stub_releases: StubReleases, tmp_path: Path,
    ) -> None:
        """Controls the terminal held, such as a machine pin's, reach the machine session with their own values."""
        bash = _require_shells()
        own_dir = _install_own(e2e_isolated_home, stub_releases, OWN, OWN_RELEASE)
        machine_dir = _install_machine(e2e_isolated_home, stub_releases, None, 'replace')
        held = {'DISABLE_UPDATES': '1', 'DISABLE_AUTOUPDATER': 'true'}
        session = _session_env(
            bash, own_dir, _caller_env(e2e_isolated_home, held), tmp_path / 'own.jsonl', OWN_RELEASE,
        )
        assert {name: session.get(name) for name in UPDATE_CONTROLS} == dict.fromkeys(UPDATE_CONTROLS, '1')

        for label, command in _machine_entry_points(bash, e2e_isolated_home, machine_dir):
            try:
                _assert_machine_session(
                    _start(command, session, tmp_path / 'machine.jsonl'), e2e_isolated_home,
                    [_release_dir(e2e_isolated_home, OWN)], held,
                )
            except AssertionError as error:
                raise AssertionError(f'{label}: {error}') from error

    def test_update_request_runs_with_the_callers_controls(
        self, e2e_isolated_home: dict[str, Path], stub_releases: StubReleases, tmp_path: Path,
    ) -> None:
        """``--update`` alone, which starts the machine's binary without the profile's options, has updates on again."""
        bash = _require_shells()
        own_dir = _install_own(e2e_isolated_home, stub_releases, OWN, OWN_RELEASE)
        machine_dir = _install_machine(e2e_isolated_home, stub_releases, None, 'replace')
        session = _session_env(bash, own_dir, _caller_env(e2e_isolated_home), tmp_path / 'own.jsonl', OWN_RELEASE)

        runs = _start([bash, str(machine_dir / 'launch.sh'), '--update'], session, tmp_path / 'machine.jsonl')

        assert runs[-1].argv[-1:] == ['--update'], runs[-1].argv
        _assert_machine_session(runs, e2e_isolated_home, [_release_dir(e2e_isolated_home, OWN)])

    def test_directory_the_user_put_on_path_stays(
        self, e2e_isolated_home: dict[str, Path], stub_releases: StubReleases, tmp_path: Path,
    ) -> None:
        """The launcher drops what the own-release launcher put first on PATH; the user's own entry of it stays."""
        bash = _require_shells()
        own_dir = _install_own(e2e_isolated_home, stub_releases, OWN, OWN_RELEASE)
        machine_dir = _install_machine(e2e_isolated_home, stub_releases, None, 'replace')
        caller = _caller_env(e2e_isolated_home)
        release_dir = _release_dir(e2e_isolated_home, OWN)
        first, rest = caller['PATH'].split(os.pathsep, 1)
        caller['PATH'] = os.pathsep.join([first, str(release_dir), rest])
        session = _session_env(bash, own_dir, caller, tmp_path / 'own.jsonl', OWN_RELEASE)
        assert _count(_entries(session['PATH']), release_dir) == 2, session['PATH']

        runs = _start([bash, str(machine_dir / 'launch.sh'), PROBE_ARG], session, tmp_path / 'machine.jsonl')

        assert [run.version for run in runs] == [MACHINE_RELEASE]
        path = _entries(runs[-1].env['PATH'])
        assert _count(path, release_dir) == 1, runs[-1].env['PATH']
        assert _count(path, _machine_dir(e2e_isolated_home)) == 1, runs[-1].env['PATH']


@pytest.mark.usefixtures('e2e_isolated_home')
class TestWithoutOwnReleaseSession:
    """Without an own-release launcher around it, the machine-binary launcher leaves PATH as it found it."""

    def test_terminal_start_keeps_every_path_entry(
        self, e2e_isolated_home: dict[str, Path], stub_releases: StubReleases, tmp_path: Path,
    ) -> None:
        bash = _require_shells()
        machine_dir = _install_machine(e2e_isolated_home, stub_releases, None, 'replace')
        caller = _caller_env(e2e_isolated_home)

        runs = _start([bash, str(machine_dir / 'launch.sh'), PROBE_ARG], caller, tmp_path / 'machine.jsonl')

        assert [run.version for run in runs] == [MACHINE_RELEASE]
        received = [entry for entry in _entries(runs[-1].env['PATH']) if entry]
        expected = iter(Path(entry).resolve() for entry in caller['PATH'].split(os.pathsep) if entry)
        wanted = next(expected, None)
        for entry in received:
            if wanted is not None and Path(entry).resolve() == wanted:
                wanted = next(expected, None)
        assert wanted is None, f'{wanted} of the caller PATH is missing or out of order in {runs[-1].env["PATH"]}'

    def test_session_without_the_list_keeps_the_release_directory(
        self, e2e_isolated_home: dict[str, Path], stub_releases: StubReleases, tmp_path: Path,
    ) -> None:
        """Only the list an own-release launcher exports drops a directory: without it the release stays first."""
        bash = _require_shells()
        own_dir = _install_own(e2e_isolated_home, stub_releases, OWN, OWN_RELEASE)
        machine_dir = _install_machine(e2e_isolated_home, stub_releases, None, 'replace')
        session = _session_env(bash, own_dir, _caller_env(e2e_isolated_home), tmp_path / 'own.jsonl', OWN_RELEASE)
        assert RELEASE_DIRS_VARIABLE in session
        del session[RELEASE_DIRS_VARIABLE]

        runs = _start([bash, str(machine_dir / 'launch.sh'), PROBE_ARG], session, tmp_path / 'machine.jsonl')

        assert [run.version for run in runs] == [OWN_RELEASE]
        assert _count(_entries(runs[-1].env['PATH']), _release_dir(e2e_isolated_home, OWN)) == 1
