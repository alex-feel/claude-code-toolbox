"""E2E tests for the update controls a profile that runs its own Claude Code release writes into its own files.

A profile with ``claude-code-binary: profile`` holds its release with its own
files only: its ``.claude.json`` gets ``autoUpdates`` and
``autoInstallIdeExtension`` false and ``installMethod`` native (the machine's
recorded installMethod is not copied, because the profile does not run the
machine's binary), and the ``env`` block of its ``config.json`` gets
``DISABLE_AUTOUPDATER``, ``DISABLE_UPDATES`` and
``CLAUDE_CODE_IDE_SKIP_AUTO_INSTALL``, for an exact release and for
``latest`` alike. Nothing of it goes to the OS environment, and the setup
process does not export the IDE control into its own environment. A value
the configuration declares is kept with a warning (WARN-but-Respect); a
null environment control is left out of config.json while the launcher's
export of it stands. The summary names what was added, the launcher's
export, and that plugins do not update automatically in the profile's
sessions together with the variable that turns them on. A profile that
links its content from such a source gets the same controls in its own
files. Every run goes through main() in an isolated home.
"""

from __future__ import annotations

import os
from collections.abc import Callable
from pathlib import Path
from typing import cast

import pytest

from scripts import setup_environment
from tests.e2e.leftovers_support import HEADING as LEFTOVERS_HEADING
from tests.e2e.profile_release_controls_support import CONTROL_VALUES
from tests.e2e.profile_release_controls_support import EXPORT_ROW
from tests.e2e.profile_release_controls_support import MACHINE_PIN
from tests.e2e.profile_release_controls_support import PLUGIN_VARIABLE
from tests.e2e.profile_release_controls_support import PROFILE_CLAUDE_JSON
from tests.e2e.profile_release_controls_support import config_env
from tests.e2e.profile_release_controls_support import controls_written
from tests.e2e.profile_release_controls_support import install_machine
from tests.e2e.profile_release_controls_support import install_own
from tests.e2e.profile_release_controls_support import printed
from tests.e2e.profile_release_controls_support import read_json
from tests.e2e.profile_release_support import INSTALL
from tests.e2e.profile_release_support import release_binary
from tests.e2e.profile_support import run_main
from tests.e2e.profile_support import write_config
from tests.e2e.release_channel_support import StubReleases

PLUGIN_ROW = "Plugins: no automatic updates in this profile's sessions"
IDE_KEY = setup_environment.IDE_SKIP_AUTO_INSTALL_KEY


@pytest.fixture
def configs(tmp_path: Path) -> Path:
    """A directory for the configurations of a test, outside the isolated home."""
    directory = tmp_path / 'configs'
    directory.mkdir()
    (directory / 'agents').mkdir()
    (directory / 'agents' / 'extra.md').write_text('# extra agent\n', encoding='utf-8')
    return directory


@pytest.fixture
def base_install_method(e2e_isolated_home: dict[str, Path]) -> Path:
    """The base ~/.claude.json, holding the installMethod the machine binary's installer recorded."""
    path = e2e_isolated_home['home'] / '.claude.json'
    path.write_text('{"installMethod": "global"}', encoding='utf-8')
    return path


@pytest.mark.usefixtures('e2e_isolated_home')
class TestProfileFiles:
    """An own-release run writes the controls into the profile's .claude.json and config.json, and only there."""

    @pytest.mark.parametrize('version', ['2.1.900', None], ids=['exact', 'latest'])
    def test_controls_land_in_the_profile_files_and_nowhere_else(
        self, e2e_isolated_home: dict[str, Path], stub_releases: StubReleases, configs: Path,
        base_install_method: Path, capsys: pytest.CaptureFixture[str], version: str | None,
    ) -> None:
        """Exact release or latest: the profile's two files hold the controls, the OS gets none, the base file stays."""
        base_before = base_install_method.read_bytes()
        writes: list[dict[str, str | None]] = []

        assert install_own(e2e_isolated_home['claude_dir'], stub_releases, configs, version=version,
                           os_env_writes=writes) == 0

        profile_dir = e2e_isolated_home['claude_dir'] / 'own'
        claude_json = read_json(profile_dir / '.claude.json')
        assert {key: claude_json.get(key) for key in PROFILE_CLAUDE_JSON} == PROFILE_CLAUDE_JSON
        assert {key: config_env(profile_dir).get(key) for key in CONTROL_VALUES} == CONTROL_VALUES
        assert base_install_method.read_bytes() == base_before
        assert all(value is None for value in controls_written(writes).values()), controls_written(writes)
        output = printed(capsys)
        assert '[auto] global-config.installMethod: native' in output
        assert '[auto] global-config.autoUpdates: false' in output
        assert '[auto] user-settings.env.DISABLE_UPDATES: "1"' in output
        assert EXPORT_ROW in output
        assert 'os-env-variables.DISABLE_UPDATES' not in output
        # The configuration declares nothing, so no value is respected over the run's own
        assert 'Respecting user value' not in output

    @pytest.mark.usefixtures('base_install_method')
    def test_control_a_machine_pin_sets_the_os_controls_and_copies_the_install_method(
        self, e2e_isolated_home: dict[str, Path], configs: Path, capsys: pytest.CaptureFixture[str],
    ) -> None:
        """A pin of the machine's binary sets the OS controls and copies the base installMethod, as it always did."""
        writes: list[dict[str, str | None]] = []

        assert install_machine(configs, 'mach', pin=MACHINE_PIN, os_env_writes=writes) == 0

        claude_json = read_json(e2e_isolated_home['claude_dir'] / 'mach' / '.claude.json')
        assert claude_json['installMethod'] == 'global'
        assert controls_written(writes) == CONTROL_VALUES
        output = printed(capsys)
        assert EXPORT_ROW not in output
        assert '[auto] os-env-variables.DISABLE_UPDATES: "1"' in output

    def test_rerun_lists_none_of_the_controls_as_a_leftover(
        self, e2e_isolated_home: dict[str, Path], stub_releases: StubReleases, configs: Path,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        """The controls are the configuration's every run, so a re-run lists the dropped agent and no control."""
        claude_dir = e2e_isolated_home['claude_dir']
        assert install_own(claude_dir, stub_releases, configs, extra={'agents': ['agents/extra.md']}) == 0
        capsys.readouterr()

        assert install_own(claude_dir, stub_releases, configs, args=('--dry-run',)) == 0

        output = printed(capsys)
        block = output.split(LEFTOVERS_HEADING)[1].split('\n\n')[0]
        assert 'extra.md' in block
        for word in (*CONTROL_VALUES, 'autoUpdates', 'autoInstallIdeExtension', 'installMethod', 'config.json'):
            assert word not in block, block

    def test_dependent_of_an_own_release_source_gets_the_controls_in_its_own_files(
        self, e2e_isolated_home: dict[str, Path], stub_releases: StubReleases, configs: Path,
    ) -> None:
        """A profile that links its content from an own-release source holds the release with its own files too."""
        claude_dir = e2e_isolated_home['claude_dir']
        stub_releases.write(release_binary(claude_dir, 'src'), '2.1.900')
        cfg = write_config(configs, 'shared.yaml', {
            'name': 'Own Release', 'claude-code-binary': 'profile', 'claude-code-version': '2.1.900',
        })
        assert run_main([str(cfg), '--command-names', 'src', '--skip-install', *INSTALL]) == 0
        writes: list[dict[str, str | None]] = []

        assert run_main(
            [str(cfg), '--command-names', 'dep', '--link-dirs', 'all', '--link-from', 'src', *INSTALL],
            os_env_writes=writes,
        ) == 0

        dep_dir = claude_dir / 'dep'
        claude_json = read_json(dep_dir / '.claude.json')
        assert {key: claude_json.get(key) for key in PROFILE_CLAUDE_JSON} == PROFILE_CLAUDE_JSON
        assert {key: config_env(dep_dir).get(key) for key in CONTROL_VALUES} == CONTROL_VALUES
        assert all(value is None for value in controls_written(writes).values()), controls_written(writes)


@pytest.mark.usefixtures('e2e_isolated_home')
class TestWarnButRespect:
    """A value the configuration declares wins with a warning; a null control leaves config.json, the export stays."""

    def test_declared_values_are_kept_with_a_warning(
        self, e2e_isolated_home: dict[str, Path], stub_releases: StubReleases, configs: Path,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        """A falsy IDE control, autoUpdates true and another installMethod are written as declared, each warned."""
        assert install_own(
            e2e_isolated_home['claude_dir'], stub_releases, configs,
            extra={
                'user-settings': {'env': {IDE_KEY: '0'}},
                'global-config': {'autoUpdates': True, 'installMethod': 'npm'},
            },
        ) == 0

        profile_dir = e2e_isolated_home['claude_dir'] / 'own'
        assert config_env(profile_dir)[IDE_KEY] == '0'
        claude_json = read_json(profile_dir / '.claude.json')
        assert claude_json['autoUpdates'] is True
        assert claude_json['installMethod'] == 'npm'
        assert claude_json['autoInstallIdeExtension'] is False
        output = printed(capsys)
        for where in (f'user-settings.env.{IDE_KEY}', 'global-config.autoUpdates', 'global-config.installMethod'):
            assert f'User set {where} to' in output, where
        assert output.count('Respecting user value') >= 3

    def test_null_control_leaves_config_json_and_the_launcher_export_stands(
        self, e2e_isolated_home: dict[str, Path], stub_releases: StubReleases, configs: Path,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        """A null DISABLE_UPDATES is dropped from config.json, the warning says so, and launch.sh still exports it."""
        assert install_own(
            e2e_isolated_home['claude_dir'], stub_releases, configs,
            extra={'user-settings': {'env': {'DISABLE_UPDATES': None}}},
        ) == 0

        profile_dir = e2e_isolated_home['claude_dir'] / 'own'
        env = config_env(profile_dir)
        assert 'DISABLE_UPDATES' not in env
        assert env['DISABLE_AUTOUPDATER'] == '1'
        assert 'DISABLE_UPDATES=1' in (profile_dir / 'launch.sh').read_text(encoding='utf-8')
        output = printed(capsys)
        assert 'User set user-settings.env.DISABLE_UPDATES to null' in output
        assert 'launcher still exports DISABLE_UPDATES=1' in output


@pytest.mark.usefixtures('e2e_isolated_home')
class TestPluginNote:
    """The summary says plugins do not update in the profile's sessions and names the variable that turns them on."""

    def test_own_release_summary_names_the_plugin_variable(
        self, e2e_isolated_home: dict[str, Path], stub_releases: StubReleases, configs: Path,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        """An own-release run prints the plugin row with FORCE_AUTOUPDATE_PLUGINS; a machine pin prints neither."""
        assert install_own(e2e_isolated_home['claude_dir'], stub_releases, configs, args=('--dry-run',)) == 0
        output = printed(capsys)
        [row] = [line for line in output.splitlines() if PLUGIN_ROW in line]
        assert PLUGIN_VARIABLE in row
        assert 'os-env-variables' in row

        assert install_machine(configs, 'mach', pin=MACHINE_PIN, args=('--dry-run',)) == 0
        output = printed(capsys)
        assert PLUGIN_ROW not in output
        assert PLUGIN_VARIABLE not in output

    def test_no_plugin_row_when_the_configuration_declares_the_variable(
        self, e2e_isolated_home: dict[str, Path], stub_releases: StubReleases, configs: Path,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        """A configuration that sets FORCE_AUTOUPDATE_PLUGINS itself gets no row telling it to."""
        assert install_own(
            e2e_isolated_home['claude_dir'], stub_releases, configs, args=('--dry-run',),
            extra={'os-env-variables': {PLUGIN_VARIABLE: '1'}},
        ) == 0

        assert PLUGIN_ROW not in printed(capsys)


@pytest.mark.usefixtures('e2e_isolated_home')
class TestSetupProcessEnvironment:
    """An own-release run keeps the IDE control out of the setup's own environment; a machine pin exports it."""

    @pytest.mark.parametrize(('own', 'expected'), [(True, None), (False, '1')], ids=['own-release', 'machine-pin'])
    def test_ide_control_in_the_setup_process(
        self, e2e_isolated_home: dict[str, Path], stub_releases: StubReleases, configs: Path,
        monkeypatch: pytest.MonkeyPatch, own: bool, expected: str | None,
    ) -> None:
        """What the setup process carries once its steps run: nothing for an own release, the control for a pin."""
        monkeypatch.delenv(IDE_KEY, raising=False)
        seen: list[str | None] = []
        real_launcher = cast(Callable[..., object], setup_environment.create_launcher_script)

        def _launcher(*args: object, **kwargs: object) -> object:
            seen.append(os.environ.get(IDE_KEY))
            return real_launcher(*args, **kwargs)

        monkeypatch.setattr(setup_environment, 'create_launcher_script', _launcher)

        if own:
            assert install_own(e2e_isolated_home['claude_dir'], stub_releases, configs) == 0
        else:
            assert install_machine(configs, 'mach', pin=MACHINE_PIN) == 0

        assert seen == [expected]
