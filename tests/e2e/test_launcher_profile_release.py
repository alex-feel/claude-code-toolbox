"""E2E tests for the launchers of a profile that runs its own Claude Code release.

Such a profile's launch.sh starts the release at its path, before any guard:
it stops with the remedy when the file is missing, puts the file's directory
first on PATH (on Windows also on ORIGINAL_PATH, from which a Git Bash login
shell rebuilds PATH) so a claude that a hook or the session's Bash tool
starts is the same release, and exports DISABLE_AUTOUPDATER, DISABLE_UPDATES
and CLAUDE_CODE_IDE_SKIP_AUTO_INSTALL, so no start -- a session, a
subcommand, or a command Claude Code dispatches only from the start of its
command line, such as ``--update`` -- can update or replace the release.

The release here is a stub release (a native executable on Windows) written
at the rendered path; it records each run with its whole environment. A
decoy ``claude`` first on the caller's PATH records every call, so a start or
version probe that names claude instead of the profile's file shows up. Every
generated entry point runs under its real interpreter.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from scripts import setup_environment
from scripts.setup_environment import CLAUDE_FIRST_ARGUMENT_COMMANDS
from scripts.setup_environment import ProfileBinary
from scripts.setup_environment import create_launcher_script
from scripts.setup_environment import generate_env_loader_files
from scripts.setup_environment import partition_os_env_variables
from scripts.setup_environment import register_global_command
from tests.e2e.expected.launchers import GOLDEN_COMMAND
from tests.e2e.expected.launchers_profile_release import profile_release_rendering
from tests.e2e.launcher_support import LAUNCHER_VARIANTS
from tests.e2e.launcher_support import LOADER_MARKS_VARIABLE
from tests.e2e.launcher_support import PATH_CONVERSION_VARIABLES
from tests.e2e.launcher_support import SESSION_BASH_VARIABLE
from tests.e2e.launcher_support import WINDOWS_GIT_BASH
from tests.e2e.launcher_support import cmd_command
from tests.e2e.launcher_support import expected_bytes
from tests.e2e.launcher_support import expected_spelling
from tests.e2e.launcher_support import find_bash
from tests.e2e.launcher_support import find_powershell
from tests.e2e.launcher_support import powershell_command
from tests.e2e.launcher_support import require_empty_array_expansion
from tests.e2e.launcher_support import same_path
from tests.e2e.launcher_support import seed_profile
from tests.e2e.launcher_support import write_marking_loaders
from tests.e2e.release_channel_support import STUB_HOLD_VARIABLE
from tests.e2e.release_channel_support import STUB_RECORD_VARIABLE
from tests.e2e.release_channel_support import StubReleases
from tests.e2e.release_channel_support import StubRun
from tests.e2e.release_channel_support import read_stub_runs
from tests.e2e.shells import LOGIN_SHELL_INHERITED_PATH
from tests.e2e.validators import validate_launcher_profile_spelling
from tests.e2e.validators import validate_launcher_script

COMMAND = 'rel-cmd'
ALIAS = 'rel-alias'
SOURCE = 'rel-source'
RELEASE = '2.1.900'
PROBE_ARG = '--probe-arg'
IS_WINDOWS = sys.platform == 'win32'

# What every start of the profile's release must find in its environment.
UPDATE_CONTROLS = {'DISABLE_AUTOUPDATER': '1', 'DISABLE_UPDATES': '1', 'CLAUDE_CODE_IDE_SKIP_AUTO_INSTALL': '1'}
UPDATE_CONTROLS_EXPORT = 'export DISABLE_AUTOUPDATER=1 DISABLE_UPDATES=1 CLAUDE_CODE_IDE_SKIP_AUTO_INSTALL=1'

# The variable no launcher exports: under the update controls Claude Code
# leaves plugins un-updated unless this is set, and the profile keeps that rule.
PLUGIN_UPDATE_VARIABLE = 'FORCE_AUTOUPDATE_PLUGINS'

# One argument list per command Claude Code dispatches only from the start of
# its command line.
FIRST_ARGUMENT_FORMS = [
    *(pytest.param([name, 'zzz-none'], id=name) for name in CLAUDE_FIRST_ARGUMENT_COMMANDS.names),
    pytest.param(['plugin', 'test'], id='plugin-test'),
    pytest.param(['daemon', 'status'], id='daemon'),
    pytest.param(['--dangerously-skip-permissions', 'daemon', 'start'], id='daemon-after-flags'),
    pytest.param(['--update'], id='update-flag'),
    pytest.param(['--upgrade'], id='upgrade-flag'),
]

# The renderings each host runs under its own bash: the Windows launch.sh
# under Git Bash on Windows and under bash elsewhere, where the CI legs check
# its text too; the Linux and macOS launch.sh where it is used.
HOST_SYSTEMS = ['Windows'] if IS_WINDOWS else ['Windows', 'Linux']

# Profile directories outside the default layout: (id, anchor, parts below it).
RELOCATED_LAYOUTS = [
    pytest.param('home', ('profiles', 'rel work'), id='below-home-spaced'),
    pytest.param('tmp', ('elsewhere', 'rel-cmd'), id='outside-home'),
    pytest.param('tmp', ('My Profiles (rel)', 'rel-cmd'), id='outside-home-spaced'),
]


def _binary_name(system: str) -> str:
    """Return the file name of a release on the platform a launch.sh is rendered for."""
    return 'claude.exe' if system == 'Windows' else 'claude'


def _render_for(system: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """Make create_launcher_script() render for ``system`` on this host."""
    monkeypatch.setattr(setup_environment.platform, 'system', lambda: system)


def _decoy_dir(paths: dict[str, Path]) -> Path:
    return paths['home'].parent / 'decoy-bin'


def _decoy_record(paths: dict[str, Path]) -> Path:
    return paths['home'].parent / 'decoy-calls.txt'


def _stub_record(paths: dict[str, Path]) -> Path:
    return paths['home'].parent / 'stub-runs.jsonl'


def _install(
    paths: dict[str, Path],
    stub_releases: StubReleases,
    *,
    system: str,
    prompt: str | None,
    mode: str = 'replace',
    profile_dir: Path | None = None,
    binary: Path | None = None,
    owner: str = COMMAND,
    register: bool = False,
) -> tuple[Path, Path, Path]:
    """Install a profile whose launch.sh starts a stub release by its path.

    Args:
        paths: The e2e_isolated_home paths.
        stub_releases: The stub release builder.
        system: The platform the launchers are rendered for.
        prompt: The system prompt file name, or None.
        mode: The command-defaults mode.
        profile_dir: The profile directory; ~/.claude/COMMAND when omitted.
        binary: The release file; <profile>/bin/claude[.exe] when omitted.
        owner: The profile that installs the release file.
        register: Whether to register the global command and its alias.

    Returns:
        The profile directory, the main launcher and the release file.
    """
    profile_dir = profile_dir or paths['claude_dir'] / COMMAND
    binary = binary or profile_dir / 'bin' / _binary_name(system)
    seed_profile(profile_dir, prompt)
    write_marking_loaders(profile_dir)
    stub_releases.write(binary, RELEASE)
    result = create_launcher_script(
        profile_dir, COMMAND, prompt, mode, has_profile_mcp_servers=True,
        claude_binary=ProfileBinary(path=binary, owner=owner),
    )
    assert result is not None
    main_launcher, launch_sh = result
    if register:
        assert register_global_command(main_launcher, COMMAND, [ALIAS], launch_script_path=launch_sh)
    return profile_dir, main_launcher, binary


@pytest.fixture
def decoy(e2e_isolated_home: dict[str, Path]) -> Path:
    """Put a ``claude`` that records every call first on each launch's PATH.

    It records ``--version`` too, so a version probe that names claude
    instead of the profile's file shows up as well as a start.

    Returns:
        The file the decoy appends one line per call to.
    """
    directory = _decoy_dir(e2e_isolated_home)
    record = _decoy_record(e2e_isolated_home)
    directory.mkdir(parents=True, exist_ok=True)
    decoy = directory / 'claude'
    target = record.as_posix().replace("'", "'\\''")
    decoy.write_text(
        '#!/bin/sh\n'
        f"printf '%s|%s\\n' \"${{DISABLE_UPDATES-unset}}\" \"$*\" >> '{target}'\n"
        "if [ \"${1-}\" = --version ]; then echo '2.1.0 (Claude Code)'; fi\n",
        encoding='utf-8',
        newline='\n',
    )
    decoy.chmod(0o755)
    return record


def _decoy_calls(record: Path) -> list[str]:
    """Return the decoy's recorded calls (``<DISABLE_UPDATES>|<arguments>``), oldest first."""
    return record.read_text(encoding='utf-8').splitlines() if record.is_file() else []


def _run(
    command: list[str] | str,
    paths: dict[str, Path],
    *,
    extra_env: dict[str, str] | None = None,
    cwd: Path | None = None,
) -> subprocess.CompletedProcess[str]:
    """Run a generated script with the decoy first on PATH and the stub record set.

    The script starts without the update controls, the plugin-update switch,
    the variables that switch Git Bash argument conversion off and the PATH
    an outer Git Bash login shell recorded, so what the release receives
    comes from the launcher alone. The stub and decoy records are cleared
    first.

    Args:
        command: The command line; a string is handed to the OS verbatim.
        paths: The e2e_isolated_home paths.
        extra_env: Variables the script inherits on top of that environment.
        cwd: The working directory; the test's own when omitted.

    Returns:
        The completed process.
    """
    _stub_record(paths).unlink(missing_ok=True)
    _decoy_record(paths).unlink(missing_ok=True)
    dropped = {
        'CLAUDE_CONFIG_DIR', LOADER_MARKS_VARIABLE, SESSION_BASH_VARIABLE, LOGIN_SHELL_INHERITED_PATH,
        STUB_HOLD_VARIABLE, PLUGIN_UPDATE_VARIABLE, *PATH_CONVERSION_VARIABLES, *UPDATE_CONTROLS,
    }
    env = {key: value for key, value in os.environ.items() if key.upper() not in dropped}
    env['HOME'] = str(paths['home'])
    env['USERPROFILE'] = str(paths['home'])
    env['PATH'] = os.pathsep.join([str(_decoy_dir(paths)), env.get('PATH', ''), str(paths['local_bin'])])
    env[STUB_RECORD_VARIABLE] = str(_stub_record(paths))
    env.update(extra_env or {})
    return subprocess.run(
        command, capture_output=True, text=True, encoding='utf-8', errors='replace', check=False, timeout=120,
        env=env, cwd=cwd,
    )


def _launch(
    command: list[str] | str,
    paths: dict[str, Path],
    *,
    extra_env: dict[str, str] | None = None,
    cwd: Path | None = None,
) -> list[StubRun]:
    """Run a generated script that must succeed without claude from PATH; return the release runs.

    Args:
        command: The command line; a string is handed to the OS verbatim.
        paths: The e2e_isolated_home paths.
        extra_env: Variables the script inherits on top of the launch environment.
        cwd: The working directory; the test's own when omitted.

    Returns:
        The stub release runs of this launch, oldest first.
    """
    completed = _run(command, paths, extra_env=extra_env, cwd=cwd)
    output = f'stdout: {completed.stdout}\nstderr: {completed.stderr}'
    assert completed.returncode == 0, f'{command} failed with {completed.returncode}:\n{output}'
    assert _decoy_calls(_decoy_record(paths)) == [], f'{command} ran claude from PATH:\n{output}'
    runs = read_stub_runs(_stub_record(paths))
    assert runs, f'{command} never started the release:\n{output}'
    return runs


def _assert_runs_with_the_controls(run: StubRun, binary: Path, profile_dir: Path) -> None:
    """Assert that one run started the profile's release with its directory first on PATH and the controls."""
    assert same_path(run.executable, binary), run.executable
    assert same_path(run.env['CLAUDE_CONFIG_DIR'], profile_dir), run.env.get('CLAUDE_CONFIG_DIR')
    controls = {name: run.env.get(name) for name in UPDATE_CONTROLS}
    assert controls == UPDATE_CONTROLS, controls
    assert same_path(run.env['PATH'].split(os.pathsep)[0], binary.parent), run.env['PATH']
    assert run.env.get(LOADER_MARKS_VARIABLE) == 'sh;', run.env.get(LOADER_MARKS_VARIABLE)
    assert PLUGIN_UPDATE_VARIABLE not in run.env


def _assert_session_start(runs: list[StubRun], binary: Path, profile_dir: Path, prompt: str | None) -> None:
    """Assert a launch probed the release's version when it needs it, then started it with the profile's options.

    Args:
        runs: The release runs of the launch.
        binary: The release file.
        profile_dir: The profile directory.
        prompt: The system prompt file name, or None; a launcher with a
            prompt reads the release's version first.
    """
    probes = [run.argv for run in runs[:-1]]
    assert probes == ([] if prompt is None else [['--version']]), [run.argv for run in runs]
    start = runs[-1]
    for run in runs:
        _assert_runs_with_the_controls(run, binary, profile_dir)
    assert start.argv[-1] == PROBE_ARG, start.argv
    assert same_path(start.argv[start.argv.index('--settings') + 1], profile_dir / 'config.json'), start.argv


def _windows_entry_points(
    profile_dir: Path, start_ps1: Path, local_bin: Path, args: list[str],
) -> list[tuple[str, list[str] | str]]:
    """Return every Windows entry point of the profile, each started with args."""
    bash = find_bash()
    powershell = find_powershell()
    assert bash is not None
    assert powershell is not None
    entry_points: list[tuple[str, list[str] | str]] = [
        ('launch.sh', [bash, str(profile_dir / 'launch.sh'), *args]),
        ('start.cmd', cmd_command(profile_dir / 'start.cmd', *args)),
        ('start.ps1', powershell_command(powershell, start_ps1, *args)),
    ]
    for name in (COMMAND, ALIAS):
        entry_points.extend([
            (f'{name}.cmd', cmd_command(local_bin / f'{name}.cmd', *args)),
            (f'{name}.ps1', powershell_command(powershell, local_bin / f'{name}.ps1', *args)),
            (name, [bash, str(local_bin / name), *args]),
        ])
    return entry_points


def _entry_points(
    paths: dict[str, Path], profile_dir: Path, main_launcher: Path, args: list[str],
) -> list[tuple[str, list[str] | str]]:
    """Return every entry point this platform registers for the profile, each started with args."""
    if IS_WINDOWS:
        if not WINDOWS_GIT_BASH.exists() or find_powershell() is None or find_bash() is None:
            pytest.skip('Git Bash at its standard location and PowerShell are required')
        return _windows_entry_points(profile_dir, main_launcher, paths['local_bin'], args)
    bash = find_bash()
    if bash is None:
        pytest.skip('bash unavailable')
    local_bin = paths['local_bin']
    return [
        ('launch.sh', [bash, str(profile_dir / 'launch.sh'), *args]),
        (COMMAND, [str(local_bin / COMMAND), *args]),
        (ALIAS, [str(local_bin / ALIAS), *args]),
    ]


def _host_bash(system: str) -> str:
    """Return the bash that runs a launch.sh rendered for ``system`` on this host, or skip.

    Returns:
        The bash executable.
    """
    bash = find_bash()
    if bash is None:
        pytest.skip('bash unavailable')
    if system == 'Windows':
        require_empty_array_expansion(bash)
    return bash


def _path_entries(value: str) -> list[str]:
    """Split a PATH-like value as a native program or a POSIX shell spells it.

    A Windows program can receive a list Git Bash converted (``C:\\a;C:\\b``)
    or one it passed unchanged (``/c/a:/usr/bin``); the second has its
    ``/c/`` prefixes turned back into drive letters.

    Returns:
        The entries, in order.
    """
    if IS_WINDOWS and (';' in value or re.match(r'^[A-Za-z]:[\\/]', value)):
        return value.split(';')
    entries = value.split(':')
    if IS_WINDOWS:
        entries = [re.sub(r'^/([A-Za-z])/', r'\1:/', entry) for entry in entries]
    return entries


class TestEveryEntryPoint:
    """Every entry point of the profile starts its release with the profile's options and the controls."""

    @pytest.mark.parametrize(('variant', 'prompt', 'mode'), LAUNCHER_VARIANTS)
    def test_every_entry_point_starts_the_profile_release(
        self,
        e2e_isolated_home: dict[str, Path],
        stub_releases: StubReleases,
        decoy: Path,
        variant: str,
        prompt: str | None,
        mode: str,
    ) -> None:
        del variant, decoy
        system = 'Windows' if IS_WINDOWS else 'Linux'
        profile_dir, main_launcher, binary = _install(
            e2e_isolated_home, stub_releases, system=system, prompt=prompt, mode=mode, register=True,
        )

        for label, command in _entry_points(e2e_isolated_home, profile_dir, main_launcher, [PROBE_ARG]):
            try:
                _assert_session_start(_launch(command, e2e_isolated_home), binary, profile_dir, prompt)
            except AssertionError as error:
                raise AssertionError(f'{label}: {error}') from error

    @pytest.mark.parametrize('system', HOST_SYSTEMS)
    @pytest.mark.parametrize('args', FIRST_ARGUMENT_FORMS)
    def test_first_argument_commands_start_the_profile_release_with_the_controls(
        self,
        e2e_isolated_home: dict[str, Path],
        stub_releases: StubReleases,
        decoy: Path,
        monkeypatch: pytest.MonkeyPatch,
        system: str,
        args: list[str],
    ) -> None:
        """``--update``, ``daemon`` and their kin run the profile's release, alone and under the controls."""
        del decoy
        bash = _host_bash(system)
        _render_for(system, monkeypatch)
        profile_dir, _, binary = _install(e2e_isolated_home, stub_releases, system=system, prompt='rel-prompt.md')

        runs = _launch([bash, str(profile_dir / 'launch.sh'), *args], e2e_isolated_home)

        assert [run.argv for run in runs] == [args]
        _assert_runs_with_the_controls(runs[0], binary, profile_dir)


class TestMissingRelease:
    """A launcher whose release file is missing stops with the remedy and starts nothing."""

    @pytest.mark.parametrize('system', HOST_SYSTEMS)
    @pytest.mark.parametrize('args', [[], ['--update'], ['mcp', 'list']], ids=['no-arguments', 'update-flag', 'subcommand'])
    def test_missing_release_stops_with_the_remedy(
        self,
        e2e_isolated_home: dict[str, Path],
        stub_releases: StubReleases,
        decoy: Path,
        monkeypatch: pytest.MonkeyPatch,
        system: str,
        args: list[str],
    ) -> None:
        bash = _host_bash(system)
        _render_for(system, monkeypatch)
        profile_dir, _, binary = _install(e2e_isolated_home, stub_releases, system=system, prompt='rel-prompt.md')
        binary.unlink()

        completed = _run([bash, str(profile_dir / 'launch.sh'), *args], e2e_isolated_home)

        assert completed.returncode == 1, completed
        assert (
            f'Claude Code for profile {COMMAND} is missing; run the setup with --profile {COMMAND}'
            in completed.stderr
        ), completed
        assert read_stub_runs(_stub_record(e2e_isolated_home)) == []
        assert _decoy_calls(decoy) == []

    @pytest.mark.parametrize('system', HOST_SYSTEMS)
    def test_release_of_the_source_profile_names_the_source_in_the_remedy(
        self,
        e2e_isolated_home: dict[str, Path],
        stub_releases: StubReleases,
        decoy: Path,
        monkeypatch: pytest.MonkeyPatch,
        system: str,
    ) -> None:
        """A profile that runs its source's release starts that file, and a missing one names the source."""
        bash = _host_bash(system)
        _render_for(system, monkeypatch)
        source_binary = e2e_isolated_home['claude_dir'] / SOURCE / 'bin' / _binary_name(system)
        profile_dir, _, _ = _install(
            e2e_isolated_home, stub_releases, system=system, prompt=None, binary=source_binary, owner=SOURCE,
        )
        launch_sh = profile_dir / 'launch.sh'

        runs = _launch([bash, str(launch_sh), PROBE_ARG], e2e_isolated_home)
        _assert_session_start(runs, source_binary, profile_dir, None)
        spelling = expected_spelling(profile_dir, e2e_isolated_home['home'])
        source_spelling = expected_spelling(source_binary.parent, e2e_isolated_home['home'])
        errors = validate_launcher_profile_spelling(
            profile_dir, posix_dir=spelling.posix_dir, cmd_dir=spelling.cmd_dir,
            powershell_parent=spelling.powershell_parent, windows_launchers=False,
            binary_dir=source_spelling.posix_dir,
        )
        errors += validate_launcher_script(
            launch_sh, COMMAND, 'win32' if system == 'Windows' else 'linux',
            binary=f'{source_spelling.posix_dir}/{source_binary.name}',
        )
        assert not errors, '\n'.join(errors)

        source_binary.unlink()
        completed = _run([bash, str(launch_sh), PROBE_ARG], e2e_isolated_home)
        assert completed.returncode == 1, completed
        assert (
            f'Claude Code for profile {SOURCE} is missing; run the setup with --profile {SOURCE}' in completed.stderr
        ), completed
        assert read_stub_runs(_stub_record(e2e_isolated_home)) == []
        assert _decoy_calls(decoy) == []


class TestPathPrepend:
    """The release's directory reaches PATH, and on Windows ORIGINAL_PATH, in a spelling PATH can hold."""

    def test_original_path_gets_the_release_directory_first_when_the_caller_set_it(
        self,
        e2e_isolated_home: dict[str, Path],
        stub_releases: StubReleases,
        decoy: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        del decoy
        bash = _host_bash('Windows')
        _render_for('Windows', monkeypatch)
        profile_dir, _, binary = _install(e2e_isolated_home, stub_releases, system='Windows', prompt=None)

        runs = _launch(
            [bash, str(profile_dir / 'launch.sh'), PROBE_ARG], e2e_isolated_home,
            extra_env={LOGIN_SHELL_INHERITED_PATH: '/usr/bin:/bin'},
        )

        start = runs[-1]
        entries = _path_entries(start.env[LOGIN_SHELL_INHERITED_PATH])
        assert same_path(entries[0], binary.parent), start.env[LOGIN_SHELL_INHERITED_PATH]
        assert len(entries) == 3, start.env[LOGIN_SHELL_INHERITED_PATH]

    def test_unset_original_path_stays_unset(
        self,
        e2e_isolated_home: dict[str, Path],
        stub_releases: StubReleases,
        decoy: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Under set -u a launch without ORIGINAL_PATH still starts, with the directory first on PATH."""
        del decoy
        bash = _host_bash('Windows')
        _render_for('Windows', monkeypatch)
        profile_dir, _, binary = _install(e2e_isolated_home, stub_releases, system='Windows', prompt=None)

        runs = _launch([bash, str(profile_dir / 'launch.sh'), PROBE_ARG], e2e_isolated_home)

        _assert_runs_with_the_controls(runs[-1], binary, profile_dir)
        assert LOGIN_SHELL_INHERITED_PATH not in runs[-1].env

    @pytest.mark.parametrize(('anchor', 'parts'), RELOCATED_LAYOUTS)
    def test_relocated_profile_puts_its_release_directory_first_and_keeps_path_whole(
        self,
        e2e_isolated_home: dict[str, Path],
        stub_releases: StubReleases,
        decoy: Path,
        anchor: str,
        parts: tuple[str, ...],
    ) -> None:
        """A profile outside the home keeps PATH intact: its directory first, the caller's entries after it."""
        del decoy
        system = 'Windows' if IS_WINDOWS else 'Linux'
        bash = _host_bash(system)
        base = e2e_isolated_home['home'] if anchor == 'home' else e2e_isolated_home['home'].parent
        profile_dir = base.joinpath(*parts)
        _, _, binary = _install(e2e_isolated_home, stub_releases, system=system, prompt=None, profile_dir=profile_dir)

        runs = _launch([bash, str(profile_dir / 'launch.sh'), PROBE_ARG], e2e_isolated_home)

        _assert_session_start(runs, binary, profile_dir, None)
        entries = runs[-1].env['PATH'].split(os.pathsep)
        assert any(same_path(entry, _decoy_dir(e2e_isolated_home)) for entry in entries[1:]), runs[-1].env['PATH']


class TestMachineBinary:
    """A profile that runs the machine's Claude Code, started from a terminal, starts claude from PATH and sets no control.

    The restore of the controls an outer own-release session recorded is held
    by tests/e2e/test_launcher_machine_binary_path.py and
    tests/test_setup_environment_launcher_machine_binary.py.
    """

    @pytest.mark.parametrize('system', HOST_SYSTEMS)
    @pytest.mark.parametrize(('variant', 'prompt', 'mode'), LAUNCHER_VARIANTS)
    def test_machine_profile_starts_claude_from_path_without_the_controls(
        self,
        e2e_isolated_home: dict[str, Path],
        decoy: Path,
        monkeypatch: pytest.MonkeyPatch,
        system: str,
        variant: str,
        prompt: str | None,
        mode: str,
    ) -> None:
        del variant
        bash = _host_bash(system)
        _render_for(system, monkeypatch)
        profile_dir = e2e_isolated_home['claude_dir'] / COMMAND
        seed_profile(profile_dir, prompt)
        result = create_launcher_script(profile_dir, COMMAND, prompt, mode, has_profile_mcp_servers=True)
        assert result is not None

        completed = _run([bash, str(result[1]), PROBE_ARG], e2e_isolated_home)

        assert completed.returncode == 0, completed
        calls = _decoy_calls(decoy)
        assert calls[:-1] == ([] if prompt is None else ['unset|--version']), calls
        assert calls[-1].startswith('unset|'), calls
        assert calls[-1].endswith(f' {PROBE_ARG}'), calls
        assert read_stub_runs(_stub_record(e2e_isolated_home)) == []


class TestRenderings:
    """The launch.sh of a profile in its default directory matches the pinned rendering byte for byte."""

    @pytest.mark.parametrize(('system', 'platform_key'), [('Windows', 'windows'), ('Linux', 'unix'), ('Darwin', 'unix')])
    @pytest.mark.parametrize(('variant', 'prompt', 'mode'), LAUNCHER_VARIANTS)
    def test_default_layout_matches_the_pinned_rendering(
        self,
        e2e_isolated_home: dict[str, Path],
        monkeypatch: pytest.MonkeyPatch,
        system: str,
        platform_key: str,
        variant: str,
        prompt: str | None,
        mode: str,
    ) -> None:
        _render_for(system, monkeypatch)
        profile_dir = e2e_isolated_home['claude_dir'] / GOLDEN_COMMAND
        binary = ProfileBinary(path=profile_dir / 'bin' / _binary_name(system), owner=GOLDEN_COMMAND)

        result = create_launcher_script(
            profile_dir, GOLDEN_COMMAND, prompt, mode, has_profile_mcp_servers=True, claude_binary=binary,
        )

        assert result is not None
        expected = profile_release_rendering(f'{platform_key}/launch.sh/{variant}')
        actual = (profile_dir / 'launch.sh').read_bytes()
        assert actual == expected_bytes(expected, lf_pinned=system == 'Windows'), actual.decode('utf-8', 'replace')
        errors = validate_launcher_script(
            profile_dir / 'launch.sh', GOLDEN_COMMAND, 'win32' if system == 'Windows' else 'linux',
            binary=f'$HOME/.claude/{GOLDEN_COMMAND}/bin/{_binary_name(system)}',
        )
        assert not errors, '\n'.join(errors)

    @pytest.mark.parametrize('system', ['Windows', 'Linux'])
    @pytest.mark.parametrize(('variant', 'prompt', 'mode'), LAUNCHER_VARIANTS)
    @pytest.mark.parametrize('own_release', [True, False], ids=['own-release', 'machine-binary'])
    def test_no_launcher_exports_the_plugin_update_switch(
        self,
        e2e_isolated_home: dict[str, Path],
        monkeypatch: pytest.MonkeyPatch,
        system: str,
        variant: str,
        prompt: str | None,
        mode: str,
        own_release: bool,
    ) -> None:
        """No rendering, own release or machine binary, carries FORCE_AUTOUPDATE_PLUGINS; the controls are there."""
        del variant
        _render_for(system, monkeypatch)
        profile_dir = e2e_isolated_home['claude_dir'] / COMMAND
        binary = ProfileBinary(path=profile_dir / 'bin' / _binary_name(system), owner=COMMAND) if own_release else None

        result = create_launcher_script(profile_dir, COMMAND, prompt, mode, has_profile_mcp_servers=True, claude_binary=binary)

        assert result is not None
        generated = [path for path in profile_dir.iterdir() if path.is_file()]
        assert {path.name for path in generated} >= {'launch.sh'}
        for path in generated:
            assert PLUGIN_UPDATE_VARIABLE not in path.read_text(encoding='utf-8'), path
        launch_sh = (profile_dir / 'launch.sh').read_text(encoding='utf-8')
        if own_release:
            assert launch_sh.count(UPDATE_CONTROLS_EXPORT) == 1
        else:
            assert 'CLAUDE_BIN=claude\n' in launch_sh
            assert UPDATE_CONTROLS_EXPORT not in launch_sh


class TestEnvLoaders:
    """The env loaders a person sources by hand never carry the update controls."""

    def test_loaders_of_an_isolated_profile_carry_no_update_control(self, e2e_isolated_home: dict[str, Path]) -> None:
        profile_dir = e2e_isolated_home['claude_dir'] / COMMAND
        resolved: dict[str, str | None] = {**UPDATE_CONTROLS, 'REL_PROBE_VARIABLE': 'kept', 'REL_DROPPED': None}
        _, loader_variables = partition_os_env_variables(resolved, isolated=True)

        written = generate_env_loader_files(loader_variables, [COMMAND], profile_dir)

        assert 'env.sh' in {path.name for path in written.values()}, written
        for path in written.values():
            content = path.read_text(encoding='utf-8')
            assert 'REL_PROBE_VARIABLE' in content, path
            for name in UPDATE_CONTROLS:
                assert name not in content, f'{path} carries {name}'
