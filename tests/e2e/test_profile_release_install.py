"""E2E tests for installing the Claude Code release of a profile that runs its own release.

A configuration with ``claude-code-binary: profile`` gives its isolated
profile the release ``claude-code-version`` names (``latest`` the release the
channel's ``latest`` pointer names). Step 1 installs that release into
``<profile>/bin/claude[.exe]`` through the installer's target mode, with an
environment of its own that names the directory and the release; the
machine's own binary in ``~/.local/bin`` stays as it was, while the installer
still prepares the machine. Step 2 installs no IDE extension, the manifest
records the release the profile runs, and launch.sh starts that file. Every
run goes through main() in an isolated home, against a FakeReleaseChannel the
setup and the confined installer child read.
"""

from __future__ import annotations

import os
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any
from typing import cast

import pytest

from scripts import setup_environment
from tests.e2e.installer_child_support import INSTALL_DIR_VARIABLE
from tests.e2e.installer_child_support import INSTALL_METHOD_VARIABLE
from tests.e2e.installer_child_support import SHELL_PATH_FILES
from tests.e2e.installer_child_support import VERSION_VARIABLE
from tests.e2e.profile_release_support import BINARY_NAME
from tests.e2e.profile_release_support import INSTALL
from tests.e2e.profile_release_support import MACHINE_ROW
from tests.e2e.profile_release_support import expected_record
from tests.e2e.profile_release_support import installer_starts
from tests.e2e.profile_release_support import installer_steps
from tests.e2e.profile_release_support import launcher_errors
from tests.e2e.profile_release_support import output
from tests.e2e.profile_release_support import profile_config
from tests.e2e.profile_release_support import release_binary
from tests.e2e.profile_support import read_manifest
from tests.e2e.profile_support import run_main
from tests.e2e.profile_support import write_config
from tests.e2e.release_channel_support import FakeReleaseChannel
from tests.e2e.release_channel_support import StubReleases
from tests.e2e.validators import validate_manifest

WINDOWS = sys.platform == 'win32'
IDE_ROW = f'IDE extension {setup_environment.IDE_EXTENSION_ID}'
STEP_2_SKIPPED = 'Step 2: Skipping IDE extensions (this profile runs its own Claude Code release)'
MISSING = 'Claude Code for profile "own" is missing or does not run'
THIS_COMMAND = 'install it by running this command again without --skip-install'
SKIP_INSTALL_VARIABLE = 'CLAUDE_CODE_TOOLBOX_SKIP_INSTALL'


@pytest.fixture
def configs(tmp_path: Path) -> Path:
    """A directory for the configurations of a test, outside the isolated home."""
    directory = tmp_path / 'configs'
    directory.mkdir()
    return directory


@pytest.fixture
def ide_installs(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Detect one VS Code family IDE and record every IDE extension install Step 2 starts."""
    installs: list[str] = []

    def _install(version: str) -> bool:
        installs.append(version)
        return True

    monkeypatch.setattr(setup_environment, '_detect_vscode_family_ides', lambda: [('code', '/opt/code/bin/code')])
    monkeypatch.setattr(setup_environment, 'install_ide_extensions', _install)
    return installs


def _spy(monkeypatch: pytest.MonkeyPatch, calls: list[str], name: str) -> None:
    """Record every call of a setup function by name, then run it."""
    real = cast(Callable[..., object], getattr(setup_environment, name))

    def _recorded(*args: object, **kwargs: object) -> object:
        calls.append(name)
        return real(*args, **kwargs)

    monkeypatch.setattr(setup_environment, name, _recorded)


def _assert_installed(claude_dir: Path, cfg: Path, stub_releases: StubReleases, *, version: str = '2.1.900') -> None:
    """Assert that the profile own runs the release from cfg, recorded in a manifest of that configuration."""
    binary = release_binary(claude_dir)
    assert binary.read_bytes() == stub_releases.payload(version)
    manifest = read_manifest(claude_dir / 'own')
    assert manifest['claude_code_binary'] == expected_record(version, version, binary, 'own')
    assert manifest['config_source'] == str(cfg)
    assert launcher_errors(claude_dir / 'own', binary) == []


@pytest.mark.usefixtures('e2e_isolated_home')
class TestInstall:
    """Step 1 installs the profile's release into its own bin directory, and launch.sh starts it."""

    def test_exact_release_lands_in_the_profile_its_manifest_and_its_launcher(
        self, e2e_isolated_home: dict[str, Path], setup_release_channel: FakeReleaseChannel,
        stub_releases: StubReleases, installer_record: Path, configs: Path, monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        """The release is downloaded once into <profile>/bin, recorded in the manifest and started by launch.sh."""
        setup_release_channel.add_release('2.1.900', stub_releases.payload('2.1.900'))
        config = profile_config('2.1.900')
        cfg = write_config(configs, 'own.yaml', config)
        monkeypatch.delenv(INSTALL_DIR_VARIABLE, raising=False)
        monkeypatch.delenv(VERSION_VARIABLE, raising=False)
        # What the setup process itself carries once Step 1 has run
        after_step_1: list[dict[str, str | None]] = []
        real_launcher = cast(Callable[..., object], setup_environment.create_launcher_script)

        def _launcher(*args: object, **kwargs: object) -> object:
            after_step_1.append({name: os.environ.get(name) for name in (INSTALL_DIR_VARIABLE, VERSION_VARIABLE)})
            return real_launcher(*args, **kwargs)

        monkeypatch.setattr(setup_environment, 'create_launcher_script', _launcher)

        assert run_main([str(cfg), *INSTALL]) == 0

        profile_dir = e2e_isolated_home['claude_dir'] / 'own'
        binary = release_binary(e2e_isolated_home['claude_dir'])
        assert binary.read_bytes() == stub_releases.payload('2.1.900')
        assert setup_release_channel.binary_downloads() == ['2.1.900']
        [received] = installer_starts(installer_record)
        assert received[INSTALL_DIR_VARIABLE] == str(binary.parent)
        assert received[VERSION_VARIABLE] == '2.1.900'
        assert after_step_1 == [{INSTALL_DIR_VARIABLE: None, VERSION_VARIABLE: None}]
        manifest = read_manifest(profile_dir)
        assert manifest['claude_code_version'] is None
        assert manifest['claude_code_binary'] == expected_record('2.1.900', '2.1.900', binary, 'own')
        assert validate_manifest(profile_dir / 'manifest.json', config) == []
        assert launcher_errors(profile_dir, binary) == []
        printed = output(capsys)
        assert f'Claude Code installation: Completed (Claude Code 2.1.900 for this profile only: {binary})' in printed

    @pytest.mark.parametrize('version', ['latest', None], ids=['latest', 'absent'])
    def test_latest_installs_the_release_the_pointer_names(
        self, e2e_isolated_home: dict[str, Path], setup_release_channel: FakeReleaseChannel,
        stub_releases: StubReleases, configs: Path, version: str | None,
    ) -> None:
        """latest, named or by absence, installs the pointer's release and records the request as latest."""
        setup_release_channel.add_release('2.1.900', stub_releases.payload('2.1.900'))
        setup_release_channel.latest = '2.1.900'
        cfg = write_config(configs, 'own.yaml', profile_config(version))

        assert run_main([str(cfg), *INSTALL]) == 0

        binary = release_binary(e2e_isolated_home['claude_dir'])
        assert binary.read_bytes() == stub_releases.payload('2.1.900')
        manifest = read_manifest(e2e_isolated_home['claude_dir'] / 'own')
        assert manifest['claude_code_binary'] == expected_record('2.1.900', 'latest', binary, 'own')

    def test_install_method_of_the_shell_does_not_reach_the_installer(
        self, e2e_isolated_home: dict[str, Path], setup_release_channel: FakeReleaseChannel,
        stub_releases: StubReleases, installer_record: Path, configs: Path, monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """An exported npm install method chooses how the machine binary installs, so this run drops it."""
        setup_release_channel.add_release('2.1.900', stub_releases.payload('2.1.900'))
        monkeypatch.setenv(INSTALL_METHOD_VARIABLE, 'npm')
        cfg = write_config(configs, 'own.yaml', profile_config('2.1.900'))

        assert run_main([str(cfg), *INSTALL]) == 0

        [received] = installer_starts(installer_record)
        assert INSTALL_METHOD_VARIABLE not in received
        assert release_binary(e2e_isolated_home['claude_dir']).read_bytes() == stub_releases.payload('2.1.900')


@pytest.mark.usefixtures('e2e_isolated_home')
class TestMachineRunChildEnvironment:
    """A run of the machine's binary hands the installer the directory variable of no profile."""

    @pytest.mark.parametrize(
        ('pin', 'ambient_version', 'expected_version'),
        [('2.1.80', '2.1.70', '2.1.80'), (None, '2.1.70', '2.1.70')],
        ids=['pinned', 'unpinned'],
    )
    def test_directory_variable_of_the_shell_is_removed(
        self, tmp_path: Path, installer_record: Path, configs: Path, monkeypatch: pytest.MonkeyPatch,
        ide_installs: list[str], pin: str | None, ambient_version: str, expected_version: str,
    ) -> None:
        """A leftover CLAUDE_CODE_TOOLBOX_INSTALL_DIR never redirects the machine install; the rest passes."""
        stray = tmp_path / 'stray-release-dir'
        monkeypatch.setenv(INSTALL_DIR_VARIABLE, str(stray))
        monkeypatch.setenv(VERSION_VARIABLE, ambient_version)
        monkeypatch.setenv(INSTALL_METHOD_VARIABLE, 'native')
        config: dict[str, Any] = {'name': 'Machine', 'command-names': ['mach']}
        if pin is not None:
            config['claude-code-version'] = pin
        cfg = write_config(configs, 'mach.yaml', config)

        assert run_main([str(cfg), *INSTALL]) == 0

        [received] = installer_starts(installer_record)
        assert INSTALL_DIR_VARIABLE not in received
        assert received[VERSION_VARIABLE] == expected_version
        assert received[INSTALL_METHOD_VARIABLE] == 'native'
        assert 'ensure_claude' in installer_steps(installer_record)
        assert not stray.exists()
        assert ide_installs == ([pin] if pin is not None else [])


@pytest.mark.usefixtures('e2e_isolated_home')
class TestMachineBinaryUntouched:
    """A profile that runs its own release leaves the machine's binary alone; the installer still prepares the machine."""

    def test_machine_binary_stays_and_the_summary_names_only_the_preparation(
        self, e2e_isolated_home: dict[str, Path], setup_release_channel: FakeReleaseChannel,
        stub_releases: StubReleases, installer_record: Path, configs: Path, monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        """No machine install, kept version, pin or installMethod: the summary names the preparation alone."""
        home = e2e_isolated_home['home']
        machine = stub_releases.write(e2e_isolated_home['local_bin'] / BINARY_NAME, '2.1.500')
        machine_before = (machine.read_bytes(), machine.stat().st_mtime_ns)
        setup_release_channel.add_release('2.1.900', stub_releases.payload('2.1.900'))
        calls: list[str] = []
        for name in ('_decide_claude_install', '_installed_claude_version', 'pin_effect_line'):
            _spy(monkeypatch, calls, name)
        cfg = write_config(configs, 'own.yaml', profile_config('2.1.900'))

        assert run_main([str(cfg), *INSTALL]) == 0

        assert (machine.read_bytes(), machine.stat().st_mtime_ns) == machine_before
        assert calls == []
        printed = output(capsys)
        assert MACHINE_ROW in printed
        assert 'Claude Code installer: ' in printed
        assert 'Claude Code binary: install' not in printed
        assert 'Claude Code binary: keep' not in printed
        assert 'Claude Code version pin' not in printed
        assert f'{home / ".claude.json"}: installMethod' not in printed
        assert IDE_ROW not in printed
        steps = installer_steps(installer_record)
        assert 'ensure_claude' not in steps
        if WINDOWS:
            assert steps == ['ensure_git_bash_windows', 'configure_powershell_policy', 'ensure_local_bin_in_path_windows']
        else:
            assert steps == []
            profiles = [home / name for name in SHELL_PATH_FILES if (home / name).is_file()]
            assert any('.local/bin' in path.read_text(encoding='utf-8') for path in profiles), profiles
        base_global = home / '.claude.json'
        assert not base_global.exists() or 'installMethod' not in base_global.read_text(encoding='utf-8')


@pytest.mark.usefixtures('e2e_isolated_home')
class TestIdeExtension:
    """Step 2 installs no IDE extension for a profile that runs its own release."""

    def test_pinned_own_release_skips_the_ide_extension(
        self, setup_release_channel: FakeReleaseChannel, stub_releases: StubReleases, configs: Path,
        ide_installs: list[str], capsys: pytest.CaptureFixture[str],
    ) -> None:
        """A pinned profile release skips Step 2 with its reason; a machine pin on the same machine installs it."""
        setup_release_channel.add_release('2.1.900', stub_releases.payload('2.1.900'))
        own = write_config(configs, 'own.yaml', profile_config('2.1.900'))

        assert run_main([str(own), *INSTALL]) == 0

        printed = output(capsys)
        assert STEP_2_SKIPPED in printed
        assert IDE_ROW not in printed
        assert ide_installs == []

        machine = write_config(configs, 'mach.yaml', {
            'name': 'Machine', 'command-names': ['mach'], 'claude-code-version': '2.1.900',
        })
        assert run_main([str(machine), *INSTALL]) == 0
        assert IDE_ROW in output(capsys)
        assert ide_installs == ['2.1.900']


@pytest.mark.usefixtures('e2e_isolated_home')
class TestRerun:
    """A re-run downloads only a release the profile does not hold yet."""

    def test_same_release_is_not_downloaded_again(
        self, e2e_isolated_home: dict[str, Path], setup_release_channel: FakeReleaseChannel,
        stub_releases: StubReleases, installer_record: Path, configs: Path, capsys: pytest.CaptureFixture[str],
    ) -> None:
        """The second run finds the release installed: the installer runs again and downloads nothing."""
        setup_release_channel.add_release('2.1.900', stub_releases.payload('2.1.900'))
        cfg = write_config(configs, 'own.yaml', profile_config('2.1.900'))
        assert run_main([str(cfg), *INSTALL]) == 0
        capsys.readouterr()

        assert run_main([str(cfg), *INSTALL]) == 0

        binary = release_binary(e2e_isolated_home['claude_dir'])
        assert setup_release_channel.binary_downloads() == ['2.1.900']
        assert len(installer_starts(installer_record)) == 2
        assert 'Claude Code: 2.1.900 for this profile only (claude-code-binary: profile; installed)' in output(capsys)
        assert binary.read_bytes() == stub_releases.payload('2.1.900')

    def test_moved_latest_replaces_the_release(
        self, e2e_isolated_home: dict[str, Path], setup_release_channel: FakeReleaseChannel,
        stub_releases: StubReleases, configs: Path,
    ) -> None:
        """A latest pointer moved between two runs replaces the profile's release with the new one."""
        for version in ('2.1.900', '2.1.901'):
            setup_release_channel.add_release(version, stub_releases.payload(version))
        setup_release_channel.latest = '2.1.900'
        cfg = write_config(configs, 'own.yaml', profile_config('latest'))
        assert run_main([str(cfg), *INSTALL]) == 0
        setup_release_channel.latest = '2.1.901'

        assert run_main([str(cfg), *INSTALL]) == 0

        binary = release_binary(e2e_isolated_home['claude_dir'])
        assert setup_release_channel.binary_downloads() == ['2.1.900', '2.1.901']
        assert binary.read_bytes() == stub_releases.payload('2.1.901')
        manifest = read_manifest(e2e_isolated_home['claude_dir'] / 'own')
        assert manifest['claude_code_binary'] == expected_record('2.1.901', 'latest', binary, 'own')


@pytest.mark.usefixtures('e2e_isolated_home')
class TestSkipInstall:
    """--skip-install downloads nothing and checks the file the profile runs."""

    def test_present_release_is_checked_and_recorded(
        self, e2e_isolated_home: dict[str, Path], setup_release_channel: FakeReleaseChannel,
        stub_releases: StubReleases, installer_record: Path, configs: Path, capsys: pytest.CaptureFixture[str],
    ) -> None:
        """The profile's file reports its release, which the manifest records and launch.sh starts."""
        binary = stub_releases.write(release_binary(e2e_isolated_home['claude_dir']), '2.1.900')
        cfg = write_config(configs, 'own.yaml', profile_config('latest'))

        assert run_main([str(cfg), '--skip-install', *INSTALL]) == 0

        assert setup_release_channel.requests == []
        assert installer_starts(installer_record) == []
        profile_dir = e2e_isolated_home['claude_dir'] / 'own'
        assert read_manifest(profile_dir)['claude_code_binary'] == expected_record('2.1.900', 'latest', binary, 'own')
        assert launcher_errors(profile_dir, binary) == []
        assert f'Profile "own" runs Claude Code 2.1.900 from {binary}' in output(capsys)

    def test_first_install_names_this_command_which_installs_the_release(
        self, e2e_isolated_home: dict[str, Path], setup_release_channel: FakeReleaseChannel,
        stub_releases: StubReleases, installer_record: Path, configs: Path, capsys: pytest.CaptureFixture[str],
    ) -> None:
        """A first install stops at Step 1 with no manifest, so the remedy is this command without the flag."""
        setup_release_channel.add_release('2.1.900', stub_releases.payload('2.1.900'))
        cfg = write_config(configs, 'own.yaml', profile_config('2.1.900'))

        assert run_main([str(cfg), '--skip-install', *INSTALL]) == 1

        printed = output(capsys)
        assert f'{MISSING} ({release_binary(e2e_isolated_home["claude_dir"])}); {THIS_COMMAND}' in printed
        assert '--profile own' not in printed
        assert 'after clearing' not in printed
        assert setup_release_channel.requests == []
        assert installer_starts(installer_record) == []
        assert not (e2e_isolated_home['claude_dir'] / 'own' / 'launch.sh').exists()
        assert not (e2e_isolated_home['claude_dir'] / 'own' / 'manifest.json').exists()

        assert run_main([str(cfg), *INSTALL]) == 0

        _assert_installed(e2e_isolated_home['claude_dir'], cfg, stub_releases)

    def test_profile_installed_from_this_configuration_names_its_profile_run(
        self, e2e_isolated_home: dict[str, Path], setup_release_channel: FakeReleaseChannel,
        stub_releases: StubReleases, configs: Path, capsys: pytest.CaptureFixture[str],
    ) -> None:
        """A manifest that records this configuration makes --profile NAME the run that installs the release again."""
        setup_release_channel.add_release('2.1.900', stub_releases.payload('2.1.900'))
        cfg = write_config(configs, 'own.yaml', profile_config('2.1.900'))
        assert run_main([str(cfg), *INSTALL]) == 0
        binary = release_binary(e2e_isolated_home['claude_dir'])
        binary.unlink()
        capsys.readouterr()

        assert run_main([str(cfg), '--skip-install', *INSTALL]) == 1

        printed = output(capsys)
        assert f'{MISSING} ({binary}); install it by running the setup with --profile own and without --skip-install' in (
            printed
        )
        assert 'after clearing' not in printed

        assert run_main(['--profile', 'own', *INSTALL]) == 0

        _assert_installed(e2e_isolated_home['claude_dir'], cfg, stub_releases)

    def test_configuration_switch_names_this_command_not_the_previous_configuration(
        self, e2e_isolated_home: dict[str, Path], setup_release_channel: FakeReleaseChannel,
        stub_releases: StubReleases, configs: Path, capsys: pytest.CaptureFixture[str],
    ) -> None:
        """--profile NAME would re-run the configuration the manifest records, so a switch names this command."""
        setup_release_channel.add_release('2.1.900', stub_releases.payload('2.1.900'))
        setup_release_channel.add_release('2.1.901', stub_releases.payload('2.1.901'))
        previous = write_config(configs, 'own.yaml', profile_config('2.1.900'))
        assert run_main([str(previous), *INSTALL]) == 0
        release_binary(e2e_isolated_home['claude_dir']).unlink()
        cfg = write_config(configs, 'own-next.yaml', profile_config('2.1.901'))
        capsys.readouterr()

        assert run_main([str(cfg), '--switch-config', '--skip-install', *INSTALL]) == 1

        printed = output(capsys)
        assert THIS_COMMAND in printed
        assert '--profile own' not in printed
        assert 'after clearing' not in printed

        assert run_main([str(cfg), '--switch-config', *INSTALL]) == 0

        _assert_installed(e2e_isolated_home['claude_dir'], cfg, stub_releases, version='2.1.901')

    def test_variable_that_skips_the_install_is_named_with_its_clearing(
        self, e2e_isolated_home: dict[str, Path], setup_release_channel: FakeReleaseChannel,
        stub_releases: StubReleases, configs: Path, monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        """CLAUDE_CODE_TOOLBOX_SKIP_INSTALL=1 skips the install of every later run until it is cleared."""
        setup_release_channel.add_release('2.1.900', stub_releases.payload('2.1.900'))
        cfg = write_config(configs, 'own.yaml', profile_config('2.1.900'))
        monkeypatch.setenv(SKIP_INSTALL_VARIABLE, '1')

        assert run_main([str(cfg), *INSTALL]) == 1

        assert (
            f'{THIS_COMMAND}, after clearing {SKIP_INSTALL_VARIABLE} (unset {SKIP_INSTALL_VARIABLE}, '
            f'or Remove-Item Env:{SKIP_INSTALL_VARIABLE} in PowerShell)'
        ) in output(capsys)

        monkeypatch.delenv(SKIP_INSTALL_VARIABLE)
        assert run_main([str(cfg), *INSTALL]) == 0

        _assert_installed(e2e_isolated_home['claude_dir'], cfg, stub_releases)
