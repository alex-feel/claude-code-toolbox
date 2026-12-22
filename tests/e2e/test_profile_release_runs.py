"""E2E tests for every kind of run of profiles that run their own Claude Code release.

A profile with ``claude-code-binary: profile`` resolves and installs its
release in each kind of run the toolbox starts: its own install, the Step 24
refresh its source's run starts for a profile that links its content, a
``--profile all`` child, and the scheduled run of its daily update job. A
profile that links every content entry from such a source runs the source's
file in all of them, so its manifest follows the source's release while its
launcher keeps naming the source's file; it leaves no machine binary, pin or
IDE extension to the source, because neither run touches them. Every run goes
through main() in an isolated home, against a FakeReleaseChannel the setup
and its confined installer children read; the child runs go through the
runner of tests/e2e/profile_support.py, which replaces only the machine-wide
writers.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from scripts import setup_environment
from scripts.setup_environment import SchedulerPlatform
from tests.e2e.fake_scheduler import FakeScheduler
from tests.e2e.fixtures.setup_child import ELEVATION_MARKER
from tests.e2e.fixtures.setup_child import SIMULATE_NON_ADMIN_VARIABLE
from tests.e2e.installer_child_support import INSTALL_DIR_VARIABLE
from tests.e2e.installer_child_support import VERSION_VARIABLE
from tests.e2e.profile_release_support import BINARY_NAME
from tests.e2e.profile_release_support import CLEARING
from tests.e2e.profile_release_support import INSTALL
from tests.e2e.profile_release_support import SKIP_INSTALL_VARIABLE
from tests.e2e.profile_release_support import expected_record
from tests.e2e.profile_release_support import installer_starts
from tests.e2e.profile_release_support import launcher_errors
from tests.e2e.profile_release_support import profile_config
from tests.e2e.profile_release_support import release_binary
from tests.e2e.profile_support import NO_MACHINE_CLAUDE_VARIABLE
from tests.e2e.profile_support import read_manifest
from tests.e2e.profile_support import run_main
from tests.e2e.profile_support import write_child_runner
from tests.e2e.profile_support import write_config
from tests.e2e.release_channel_support import FakeReleaseChannel
from tests.e2e.release_channel_support import StubReleases
from tests.e2e.user_environment_fake import FakeUserEnvironment

# A dependency command the source's run executes for every profile that
# links its content; its text names no config home, so a dependent that
# links every content entry leaves it to the source
SHARED_COMMAND = 'echo shared-tool'
CONTROLS = (*(key for key, _ in setup_environment.AUTO_UPDATE_ENV_CONTROLS), setup_environment.IDE_SKIP_AUTO_INSTALL_KEY)
LEFT_TO_SOURCE = 'Left to source profile "zsrc"'
_ANSI = re.compile(r'\x1b\[[0-9;]*m')


@pytest.fixture
def configs(tmp_path: Path) -> Path:
    """A directory for the configurations of a test, outside the isolated home."""
    directory = tmp_path / 'configs'
    directory.mkdir()
    return directory


def _text(captured: tuple[str, str]) -> str:
    """Everything a run and the runs it started printed (capfd's out and err), without color codes or Windows line endings."""
    out, err = captured
    return _ANSI.sub('', out + err).replace('\r\n', '\n')


def _source_config(version: str) -> dict[str, Any]:
    """The configuration of the source zsrc: its own release, and a command it runs for its dependents too."""
    return profile_config(version, name=None, dependencies={'common': [SHARED_COMMAND]})


def _install_source_and_dependent(configs: Path, version: str) -> Path:
    """Install zsrc on its own release and adep linking every content entry from it; return the configuration."""
    cfg = write_config(configs, 'team.yaml', _source_config(version))
    assert run_main([str(cfg), '--command-names', 'zsrc', *INSTALL]) == 0
    dependent = [str(cfg), '--command-names', 'adep', '--link-dirs', 'all', '--link-from', 'zsrc', *INSTALL]
    assert run_main(dependent) == 0
    return cfg


def _left_to_source_rows(printed: str) -> list[str]:
    """The rows of the summary block that names the work a dependent leaves to zsrc."""
    heading = f'{LEFT_TO_SOURCE} (its run does this work for the machine;'
    assert heading in printed, printed
    block = printed.split(heading)[1].split('\n', 1)[1].split('\n\n')[0]
    return [line.split('[from source zsrc]', 1)[1].strip() for line in block.split('\n') if '[from source zsrc]' in line]


def _completion_rows(printed: str) -> list[str]:
    """The rows the completion summary lists as left to zsrc."""
    heading = f'{LEFT_TO_SOURCE} (pass --run-all-commands to run them in this profile):'
    assert heading in printed, printed
    rows: list[str] = []
    for line in printed.split(heading)[1].split('\n')[1:]:
        if not line.startswith('       - '):
            break
        rows.append(line.removeprefix('       - '))
    return rows


def _os_controls() -> dict[str, tuple[str, ...]]:
    """The values each update control holds where Step 7 writes the OS environment, in the isolated home."""
    return {name: setup_environment.read_os_env_variable(name) for name in CONTROLS}


def _set_controls_by_hand(home: Path, fake: FakeUserEnvironment | None) -> None:
    """Set the three update controls where Step 7 writes OS variables.

    That is the toolbox's marker block of the shell files on Linux and
    macOS, and the user environment, which the fake stands in for, on
    Windows.
    """
    for name in CONTROLS:
        if fake is not None:
            fake.write(name, '1')
            continue
        shell_file = home / '.bashrc'
        shell_file.touch()
        assert setup_environment.add_export_to_file(shell_file, name, '1')


@pytest.mark.usefixtures('e2e_isolated_home')
class TestDependentRefresh:
    """The Step 24 refresh keeps a dependent on its source's file at the source's release."""

    def test_dependent_follows_the_source_to_its_new_release(
        self, e2e_isolated_home: dict[str, Path], setup_release_channel: FakeReleaseChannel,
        stub_releases: StubReleases, installer_record: Path, configs: Path, tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str],
    ) -> None:
        """The source moves to another release; its Step 24 child records it for the dependent, which installs nothing."""
        claude_dir = e2e_isolated_home['claude_dir']
        for version in ('2.1.900', '2.1.901'):
            setup_release_channel.add_release(version, stub_releases.payload(version))
        cfg = _install_source_and_dependent(configs, '2.1.900')
        binary = release_binary(claude_dir, 'zsrc')
        write_config(configs, cfg.name, _source_config('2.1.901'))
        runner = write_child_runner(tmp_path, monkeypatch)
        starts_before = len(installer_starts(installer_record))
        capfd.readouterr()

        assert run_main(['--profile', 'zsrc', *INSTALL], argv0=str(runner)) == 0

        printed = _text(capfd.readouterr())
        assert '=== Dependent profile adep ===' in printed
        assert binary.read_bytes() == stub_releases.payload('2.1.901')
        dep_dir = claude_dir / 'adep'
        manifest = read_manifest(dep_dir)
        assert manifest['claude_code_version'] is None
        assert manifest['claude_code_binary'] == expected_record('2.1.901', '2.1.901', binary, 'zsrc')
        assert launcher_errors(dep_dir, binary) == []
        assert not (dep_dir / 'bin').exists()
        [source_start] = installer_starts(installer_record)[starts_before:]
        assert source_start[INSTALL_DIR_VARIABLE] == str(binary.parent)
        assert source_start[VERSION_VARIABLE] == '2.1.901'

    def test_dependent_leaves_its_source_no_machine_binary_and_no_ide_extension(
        self, setup_release_channel: FakeReleaseChannel, stub_releases: StubReleases, configs: Path,
        capfd: pytest.CaptureFixture[str],
    ) -> None:
        """The work left to the source names the shared command and nothing a release of its own makes moot."""
        setup_release_channel.add_release('2.1.900', stub_releases.payload('2.1.900'))
        _install_source_and_dependent(configs, '2.1.900')
        capfd.readouterr()

        assert run_main(['--profile', 'adep', *INSTALL]) == 0

        printed = _text(capfd.readouterr())
        assert _left_to_source_rows(printed) == [SHARED_COMMAND]
        assert _completion_rows(printed) == [SHARED_COMMAND]
        assert 'Claude Code install or upgrade' not in printed
        assert f'IDE extension {setup_environment.IDE_EXTENSION_ID}' not in printed

    def test_dependent_with_nothing_left_to_its_source_shows_no_such_block(
        self, setup_release_channel: FakeReleaseChannel, stub_releases: StubReleases, configs: Path,
        capfd: pytest.CaptureFixture[str],
    ) -> None:
        """With no shared command and no Node.js, the dependent leaves its source nothing and says nothing about it."""
        setup_release_channel.add_release('2.1.900', stub_releases.payload('2.1.900'))
        cfg = write_config(configs, 'team.yaml', profile_config('2.1.900', name=None))
        assert run_main([str(cfg), '--command-names', 'zsrc', *INSTALL]) == 0
        capfd.readouterr()

        dependent = [str(cfg), '--command-names', 'adep', '--link-dirs', 'all', '--link-from', 'zsrc', *INSTALL]
        assert run_main(dependent) == 0

        assert LEFT_TO_SOURCE not in _text(capfd.readouterr())

    def test_machine_runs_never_count_the_dependent_as_a_pin(
        self, setup_release_channel: FakeReleaseChannel, stub_releases: StubReleases, configs: Path,
        capfd: pytest.CaptureFixture[str],
    ) -> None:
        """A pinned machine run holds the machine binary for nobody else; an unpinned one deletes the OS controls."""
        setup_release_channel.add_release('2.1.900', stub_releases.payload('2.1.900'))
        _install_source_and_dependent(configs, '2.1.900')
        unpinned = write_config(configs, 'free.yaml', {'name': 'Free', 'command-names': ['free']})
        capfd.readouterr()

        assert run_main([str(unpinned), '--skip-install', '--dry-run']) == 0

        printed = _text(capfd.readouterr())
        assert 'pins a Claude Code version' not in printed
        assert 'could not be read' not in printed
        for name in CONTROLS:
            assert f'[machine-wide] OS environment: delete {name}' in printed

        pinned = write_config(configs, 'mach.yaml', {
            'name': 'Machine', 'command-names': ['mach'], 'claude-code-version': '2.1.80',
        })
        assert run_main([str(pinned), '--skip-install', *INSTALL]) == 0

        printed = _text(capfd.readouterr())
        assert 'Claude Code version pin 2.1.80: holds the machine binary, which no other installed profile runs' in printed


@pytest.mark.usefixtures('e2e_isolated_home')
class TestProfileAll:
    """--profile all resolves and installs each profile's own release, sources first, and leaves the machine alone."""

    def test_every_child_runs_the_claude_code_its_configuration_names(
        self, e2e_isolated_home: dict[str, Path], setup_release_channel: FakeReleaseChannel,
        stub_releases: StubReleases, installer_record: Path, configs: Path, tmp_path: Path,
        fake_user_environment: FakeUserEnvironment | None, monkeypatch: pytest.MonkeyPatch,
        capfd: pytest.CaptureFixture[str],
    ) -> None:
        """A latest profile moves, a pinned one stays, the dependent follows its source, the machine stays as it was."""
        home = e2e_isolated_home['home']
        claude_dir = e2e_isolated_home['claude_dir']
        for version in ('2.1.900', '2.1.901', '2.1.902'):
            setup_release_channel.add_release(version, stub_releases.payload(version))
        setup_release_channel.latest = '2.1.900'
        machine = stub_releases.write(e2e_isolated_home['local_bin'] / BINARY_NAME, '2.1.500')
        machine_before = (machine.read_bytes(), machine.stat().st_mtime_ns)
        mach = write_config(configs, 'amach.yaml', {'name': 'Machine', 'command-names': ['amach']})
        assert run_main([str(mach), '--skip-install', *INSTALL]) == 0
        pin = write_config(configs, 'pin.yaml', profile_config('2.1.901', name='pin'))
        assert run_main([str(pin), *INSTALL]) == 0
        _install_source_and_dependent(configs, 'latest')
        setup_release_channel.latest = '2.1.902'
        _set_controls_by_hand(home, fake_user_environment)
        assert _os_controls() == dict.fromkeys(CONTROLS, ('1',))
        runner = write_child_runner(tmp_path, monkeypatch)
        starts_before = len(installer_starts(installer_record))
        downloads_before = len(setup_release_channel.binary_downloads())
        capfd.readouterr()

        assert run_main(['--profile', 'all', '--yes', '--no-admin'], argv0=str(runner)) == 0

        printed = _text(capfd.readouterr())
        order = [printed.index(f'=== Profile {name} ===') for name in ('amach', 'pin', 'zsrc', 'adep')]
        assert order == sorted(order), 'every source runs before the profiles that link its content'
        source_binary = release_binary(claude_dir, 'zsrc')
        assert source_binary.read_bytes() == stub_releases.payload('2.1.902')
        assert release_binary(claude_dir, 'pin').read_bytes() == stub_releases.payload('2.1.901')
        assert setup_release_channel.binary_downloads()[downloads_before:] == ['2.1.902']
        assert read_manifest(claude_dir / 'zsrc')['claude_code_binary'] == expected_record(
            '2.1.902', 'latest', source_binary, 'zsrc',
        )
        assert read_manifest(claude_dir / 'adep')['claude_code_binary'] == expected_record(
            '2.1.902', 'latest', source_binary, 'zsrc',
        )
        starts = installer_starts(installer_record)[starts_before:]
        assert sorted(start.get(INSTALL_DIR_VARIABLE, '') for start in starts) == sorted([
            '', str(release_binary(claude_dir, 'pin').parent), str(source_binary.parent),
        ]), 'the machine profile installs the machine binary, each owner its own release, the dependent nothing'
        assert (machine.read_bytes(), machine.stat().st_mtime_ns) == machine_before
        assert _os_controls() == dict.fromkeys(CONTROLS, ()), (
            'with nothing pinning the machine binary every child deletes the controls and none sets them'
        )


@pytest.mark.usefixtures('e2e_isolated_home')
class TestSkipInstallVariableInChildRuns:
    """A child run that CLAUDE_CODE_TOOLBOX_SKIP_INSTALL put under --skip-install names clearing it, as its parent does."""

    def test_profile_all_child_names_the_clearing_and_the_run_after_it_installs_the_release(
        self, e2e_isolated_home: dict[str, Path], setup_release_channel: FakeReleaseChannel,
        stub_releases: StubReleases, configs: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
        capfd: pytest.CaptureFixture[str],
    ) -> None:
        """The child's remedy and the parent's retry both clear the variable, and the run they name installs."""
        claude_dir = e2e_isolated_home['claude_dir']
        setup_release_channel.add_release('2.1.900', stub_releases.payload('2.1.900'))
        cfg = write_config(configs, 'own.yaml', profile_config('2.1.900'))
        assert run_main([str(cfg), *INSTALL]) == 0
        binary = release_binary(claude_dir)
        binary.unlink()
        runner = write_child_runner(tmp_path, monkeypatch)
        monkeypatch.setenv(SKIP_INSTALL_VARIABLE, '1')
        capfd.readouterr()

        assert run_main(['--profile', 'all', '--yes', '--no-admin'], argv0=str(runner)) == 1

        printed = _text(capfd.readouterr())
        assert (
            f'Claude Code for profile "own" is missing or does not run ({binary}); install it by running the setup '
            f'with --profile own and without --skip-install{CLEARING}\n'
        ) in printed
        assert f'* own: failed (exit code 1); retry with --profile own{CLEARING}\n' in printed
        assert not binary.exists()

        monkeypatch.delenv(SKIP_INSTALL_VARIABLE)
        assert run_main(['--profile', 'own', *INSTALL]) == 0

        assert binary.read_bytes() == stub_releases.payload('2.1.900')
        assert read_manifest(claude_dir / 'own')['claude_code_binary'] == expected_record(
            '2.1.900', '2.1.900', binary, 'own',
        )
        assert launcher_errors(claude_dir / 'own', binary) == []

    def test_profile_all_retries_a_child_that_failed_for_another_reason_as_it_ran(
        self, e2e_isolated_home: dict[str, Path], setup_release_channel: FakeReleaseChannel,
        stub_releases: StubReleases, configs: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
        capfd: pytest.CaptureFixture[str],
    ) -> None:
        """A child whose release runs and whose dependency fails is retried with --skip-install and no clearing."""
        claude_dir = e2e_isolated_home['claude_dir']
        setup_release_channel.add_release('2.1.900', stub_releases.payload('2.1.900'))
        cfg = write_config(configs, 'own.yaml', profile_config('2.1.900'))
        assert run_main([str(cfg), *INSTALL]) == 0
        write_config(configs, 'own.yaml', profile_config('2.1.900', dependencies={'common': ['exit 7']}))
        binary = release_binary(claude_dir)
        identity = setup_environment.release_file_identity(binary)
        runner = write_child_runner(tmp_path, monkeypatch)
        monkeypatch.setenv(SKIP_INSTALL_VARIABLE, '1')
        capfd.readouterr()

        assert run_main(['--profile', 'all', '--yes', '--no-admin'], argv0=str(runner)) == 1

        printed = _text(capfd.readouterr())
        assert 'Failed to install dependency: exit 7' in printed
        assert '* own: failed (exit code 1); retry with --profile own --skip-install\n' in printed
        assert 'after clearing' not in printed
        assert setup_environment.release_file_identity(binary) == identity

    def test_source_refresh_names_the_clearing_and_the_runs_after_it_install_the_release(
        self, e2e_isolated_home: dict[str, Path], setup_release_channel: FakeReleaseChannel,
        stub_releases: StubReleases, configs: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
        capfd: pytest.CaptureFixture[str],
    ) -> None:
        """The stale source's run and the dependent run that started it both clear the variable before the retry."""
        claude_dir = e2e_isolated_home['claude_dir']
        setup_release_channel.add_release('2.1.900', stub_releases.payload('2.1.900'))
        cfg = _install_source_and_dependent(configs, '2.1.900')
        source_binary = release_binary(claude_dir, 'zsrc')
        source_binary.unlink()
        write_config(configs, 'team.yaml', {**_source_config('2.1.900'), 'user-settings': {'theme': 'light'}})
        dependent = [str(cfg), '--command-names', 'adep', *INSTALL]
        runner = write_child_runner(tmp_path, monkeypatch)
        monkeypatch.setenv(SKIP_INSTALL_VARIABLE, '1')
        capfd.readouterr()

        assert run_main(dependent, argv0=str(runner)) == 1

        printed = _text(capfd.readouterr())
        assert '=== Source profile zsrc ===' in printed
        assert (
            f'Claude Code for profile "zsrc" is missing or does not run ({source_binary}); install it by running the '
            f'setup with --profile zsrc and without --skip-install{CLEARING}\n'
        ) in printed
        assert f'Retry the source with --profile zsrc{CLEARING}, then run this command again.\n' in printed
        assert not source_binary.exists()

        monkeypatch.delenv(SKIP_INSTALL_VARIABLE)
        assert run_main(['--profile', 'zsrc', *INSTALL], argv0=str(runner)) == 0
        assert run_main(dependent, argv0=str(runner)) == 0

        assert source_binary.read_bytes() == stub_releases.payload('2.1.900')
        for name in ('zsrc', 'adep'):
            assert read_manifest(claude_dir / name)['claude_code_binary'] == expected_record(
                '2.1.900', '2.1.900', source_binary, 'zsrc',
            ), name
        assert launcher_errors(claude_dir / 'adep', source_binary) == []


@pytest.mark.usefixtures('e2e_isolated_home')
class TestProfileAllRetriesTheRunThatInstallsClaudeCode:
    """A --profile all --skip-install child that found its Claude Code missing is retried by the run that installs it."""

    def test_first_switch_to_a_profile_release_is_retried_without_skip_install(
        self, e2e_isolated_home: dict[str, Path], setup_release_channel: FakeReleaseChannel,
        stub_releases: StubReleases, configs: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
        capfd: pytest.CaptureFixture[str],
    ) -> None:
        """A profile installed on the machine binary whose configuration now names its own release: the retry installs it."""
        claude_dir = e2e_isolated_home['claude_dir']
        setup_release_channel.add_release('2.1.900', stub_releases.payload('2.1.900'))
        cfg = write_config(configs, 'own.yaml', {'name': 'Own Release', 'command-names': ['own']})
        assert run_main([str(cfg), '--skip-install', *INSTALL]) == 0
        assert read_manifest(claude_dir / 'own').get('claude_code_binary') is None
        write_config(configs, 'own.yaml', profile_config('2.1.900'))
        binary = release_binary(claude_dir)
        runner = write_child_runner(tmp_path, monkeypatch)
        capfd.readouterr()

        assert run_main(['--profile', 'all', '--skip-install', *INSTALL], argv0=str(runner)) == 1

        printed = _text(capfd.readouterr())
        assert (
            f'Claude Code for profile "own" is missing or does not run ({binary}); install it by running the setup '
            'with --profile own and without --skip-install\n'
        ) in printed
        assert '* own: failed (exit code 1); retry with --profile own\n' in printed

        assert run_main(['--profile', 'own', *INSTALL], argv0=str(runner)) == 0
        assert binary.read_bytes() == stub_releases.payload('2.1.900')

    def test_missing_machine_binary_is_retried_by_the_run_that_installs_it(
        self, configs: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str],
    ) -> None:
        """A machine-binary profile retries its own run, a dependent of a machine-binary source the source's run."""
        mach = write_config(configs, 'mach.yaml', {'name': 'Machine', 'command-names': ['amach']})
        assert run_main([str(mach), '--skip-install', *INSTALL]) == 0
        team = write_config(configs, 'team.yaml', {'name': 'Team', 'dependencies': {'common': [SHARED_COMMAND]}})
        assert run_main([str(team), '--command-names', 'zsrc', '--skip-install', *INSTALL]) == 0
        dependent = [str(team), '--command-names', 'zdep', '--link-dirs', 'all', '--link-from', 'zsrc']
        assert run_main([*dependent, '--skip-install', *INSTALL]) == 0
        runner = write_child_runner(tmp_path, monkeypatch)
        monkeypatch.setenv(NO_MACHINE_CLAUDE_VARIABLE, '1')
        capfd.readouterr()

        assert run_main(['--profile', 'all', '--skip-install', *INSTALL], argv0=str(runner)) == 1

        printed = _text(capfd.readouterr())
        assert printed.count('Claude Code is not available in PATH') == 3
        assert '* amach: failed (exit code 1); retry with --profile amach\n' in printed
        assert '* zsrc: failed (exit code 1); retry with --profile zsrc\n' in printed
        assert (
            '* zdep: failed (exit code 1); the Claude Code binary of this machine, which the run of its source "zsrc" '
            'installs, is missing or does not run: retry with --profile zsrc\n'
        ) in printed

        monkeypatch.delenv(NO_MACHINE_CLAUDE_VARIABLE)
        assert run_main(['--profile', 'all', '--skip-install', *INSTALL], argv0=str(runner)) == 0

    def test_run_all_commands_dependent_is_retried_by_its_own_run_with_the_flag(
        self, installer_record: Path, configs: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
        capfd: pytest.CaptureFixture[str],
    ) -> None:
        """With --run-all-commands a dependent installs Claude Code itself, so its retry keeps the flag that does it."""
        team = write_config(configs, 'team.yaml', {'name': 'Team', 'dependencies': {'common': [SHARED_COMMAND]}})
        assert run_main([str(team), '--command-names', 'zsrc', '--skip-install', *INSTALL]) == 0
        dependent = [str(team), '--command-names', 'zdep', '--link-dirs', 'all', '--link-from', 'zsrc']
        assert run_main([*dependent, '--skip-install', *INSTALL]) == 0
        runner = write_child_runner(tmp_path, monkeypatch)
        monkeypatch.setenv(NO_MACHINE_CLAUDE_VARIABLE, '1')
        capfd.readouterr()

        assert run_main(
            ['--profile', 'all', '--skip-install', '--run-all-commands', *INSTALL], argv0=str(runner),
        ) == 1

        printed = _text(capfd.readouterr())
        assert printed.count('Claude Code is not available in PATH') == 2
        assert '* zsrc: failed (exit code 1); retry with --profile zsrc --run-all-commands\n' in printed
        assert '* zdep: failed (exit code 1); retry with --profile zdep --run-all-commands\n' in printed

        # The dependent's retry as printed installs Claude Code in its own Step 1
        starts_before = len(installer_starts(installer_record))
        run_main(['--profile', 'zdep', '--run-all-commands', *INSTALL], claude_path=None)
        printed = _text(capfd.readouterr())
        assert 'Step 1: Installing Claude Code...' in printed
        [start] = installer_starts(installer_record)[starts_before:]
        assert INSTALL_DIR_VARIABLE not in start, 'the retry installs the machine binary'

        # Without the flag the same profile leaves Step 1 to its source and installs nothing
        assert run_main(['--profile', 'zdep', *INSTALL], claude_path=None) == 1
        printed = _text(capfd.readouterr())
        assert 'Step 1: Skipping Claude Code installation (left to source profile "zsrc")' in printed
        assert (
            'Re-run the source profile first (--profile zsrc), or pass --run-all-commands to install Claude Code '
            'from this profile'
        ) in printed
        assert 'Step 1: Installing Claude Code...' not in printed
        assert len(installer_starts(installer_record)) == starts_before + 1


def _platform(home: Path, fake: FakeScheduler) -> SchedulerPlatform:
    """The scheduler platform a run in the isolated home builds, with the fake runner."""
    name = fake.platform_name or sys.platform
    return SchedulerPlatform(
        name=name,
        home=home,
        state=setup_environment.toolbox_state_dir(name, home, dict(os.environ)),
        runner=fake,
        environ=dict(os.environ),
    )


@pytest.mark.usefixtures('e2e_isolated_home')
class TestScheduledRun:
    """The daily job of a profile on its own latest release moves it to the release the pointer names."""

    def test_scheduled_run_moves_the_latest_release(
        self, e2e_isolated_home: dict[str, Path], setup_release_channel: FakeReleaseChannel,
        stub_releases: StubReleases, configs: Path, fake_scheduler: FakeScheduler, tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Without administrator rights the job installs the moved release and leaves its own registration alone."""
        home = e2e_isolated_home['home']
        claude_dir = e2e_isolated_home['claude_dir']
        for version in ('2.1.900', '2.1.901'):
            setup_release_channel.add_release(version, stub_releases.payload(version))
        setup_release_channel.latest = '2.1.900'
        cfg = write_config(configs, 'own.yaml', profile_config('latest', name='own', **{'auto-update': {'time': '03:30'}}))
        assert run_main([str(cfg), *INSTALL]) == 0
        job = setup_environment.scheduled_update_job_name('own')
        platform_ = _platform(home, fake_scheduler)
        job_before = setup_environment.read_job_record(platform_, job)
        assert job_before is not None
        setup_release_channel.latest = '2.1.901'
        runner = write_child_runner(tmp_path, monkeypatch)
        environment = {**os.environ, SIMULATE_NON_ADMIN_VARIABLE: '1'}

        child = subprocess.run(
            [sys.executable, str(runner), '--profile', 'own', '--yes', '--no-admin', '--scheduled-run'],
            capture_output=True, text=True, check=False, env=environment,
        )

        assert child.returncode == 0, child.stdout + child.stderr
        binary = release_binary(claude_dir, 'own')
        assert binary.read_bytes() == stub_releases.payload('2.1.901')
        assert read_manifest(claude_dir / 'own')['claude_code_binary'] == expected_record(
            '2.1.901', 'latest', binary, 'own',
        )
        record = setup_environment.read_scheduled_run_record(platform_, job)
        assert record is not None
        assert (record['outcome'], record['exit_code']) == ('completed', 0)
        log = Path(record['log']).read_text(encoding='utf-8', errors='replace')
        assert ELEVATION_MARKER not in log + child.stdout
        assert 'latest resolves to 2.1.901' in log
        assert setup_environment.read_job_record(platform_, job) == job_before
        fake_scheduler.reload()
        assert len(fake_scheduler.creations()) == 1, 'the scheduled run leaves its own job as registered'
