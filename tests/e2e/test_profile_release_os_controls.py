"""E2E tests for what a profile that runs its own Claude Code release does with the machine's update controls.

Toward the machine such a run behaves as an unpinned run of the machine's
binary: it sets no control in the OS environment, and while no profile that
runs the machine's binary pins a version it deletes ``DISABLE_AUTOUPDATER``,
``DISABLE_UPDATES`` and ``CLAUDE_CODE_IDE_SKIP_AUTO_INSTALL`` there --
whoever set them, each deletion named among the machine-wide writes before
consent -- unless the configuration declares the variable in
``os-env-variables``. A machine-binary profile that pins a version, or a
manifest that cannot be read, keeps them. The run's own ``.claude.json``
and ``config.json`` hold its release, so Step 16 sweeps none of its files,
``settings.json`` included, while
the stale copies other profiles of the machine's binary hold are listed;
a run of the machine's binary never lists the copies of a profile that runs
its own release. Every run goes through main() in an isolated home; the
tests that read the OS environment write it for real (the isolated home's
shell files on Linux and macOS, the fake user environment on Windows).
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from scripts import setup_environment
from tests.e2e.profile_release_controls_support import CONTROL_VALUES
from tests.e2e.profile_release_controls_support import CONTROLS
from tests.e2e.profile_release_controls_support import MACHINE_PIN
from tests.e2e.profile_release_controls_support import controls_written
from tests.e2e.profile_release_controls_support import deletion_rows
from tests.e2e.profile_release_controls_support import install_machine
from tests.e2e.profile_release_controls_support import install_own
from tests.e2e.profile_release_controls_support import printed
from tests.e2e.profile_release_controls_support import read_json
from tests.e2e.profile_release_support import INSTALL
from tests.e2e.profile_release_support import profile_config
from tests.e2e.profile_release_support import release_binary
from tests.e2e.profile_support import run_main
from tests.e2e.profile_support import write_config
from tests.e2e.release_channel_support import StubReleases
from tests.e2e.user_environment_fake import FakeUserEnvironment

UNREADABLE = (
    'An installed profile manifest could not be read, so a version pin on another profile cannot be ruled out; '
    'auto-update and IDE extension controls are left in place.'
)
STALE_HEADING = 'Stale update controls in other profiles (not edited by this run):'


@pytest.fixture
def configs(tmp_path: Path) -> Path:
    """A directory for the configurations of a test, outside the isolated home."""
    directory = tmp_path / 'configs'
    directory.mkdir()
    return directory


def _os_values(name: str) -> tuple[str, ...]:
    """Read the values a variable holds where Step 7 writes it, in the isolated home."""
    return setup_environment.read_os_env_variable(name)


def _set_by_hand(home: Path, name: str, value: str, fake: FakeUserEnvironment | None) -> Path | None:
    """Set a variable the way a user does by hand.

    On Linux and macOS that is an export line of the user's own in a shell
    file Step 7 writes, outside the toolbox's marker block; on Windows it is
    the user environment, which the fake stands in for.

    Returns:
        The shell file holding the line, or None on Windows.
    """
    if fake is not None:
        fake.write(name, value)
        return None
    shell_file = home / '.bashrc'
    assert shell_file in setup_environment.get_all_shell_config_files()
    shell_file.write_text(f'# set by hand\nexport {name}={value}\n', encoding='utf-8')
    return shell_file


def _stale_block(output: str) -> str:
    assert STALE_HEADING in output, output
    return output.split(STALE_HEADING)[1].split('\n\n')[0]


def _seed_settings_controls(profile_dir: Path) -> Path:
    """Put the environment controls into a profile's settings.json, as an earlier pinned run or a user leaves them."""
    profile_dir.mkdir(parents=True, exist_ok=True)
    path = profile_dir / 'settings.json'
    path.write_text(json.dumps({'env': dict(CONTROL_VALUES)}), encoding='utf-8')
    return path


@pytest.mark.usefixtures('e2e_isolated_home')
class TestOsLevelControls:
    """An own-release run sets no OS control and deletes them while no machine-binary profile pins."""

    def test_conversion_from_a_machine_pin_deletes_the_os_controls(
        self, e2e_isolated_home: dict[str, Path], stub_releases: StubReleases, configs: Path,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        """A pinned profile switched to its own release names each deletion before consent and then deletes it."""
        claude_dir = e2e_isolated_home['claude_dir']
        assert install_machine(configs, 'conv', pin=MACHINE_PIN, real_os_env=True) == 0
        assert {name: _os_values(name) for name in CONTROLS} == dict.fromkeys(CONTROLS, ('1',))
        stub_releases.write(release_binary(claude_dir, 'conv'), '2.1.900')
        cfg = write_config(configs, 'conv.yaml', profile_config('2.1.900', name='conv'))
        capsys.readouterr()

        assert run_main([str(cfg), '--skip-install', '--dry-run'], real_os_env=True) == 0
        assert deletion_rows(printed(capsys)) == list(CONTROLS)
        assert {name: _os_values(name) for name in CONTROLS} == dict.fromkeys(CONTROLS, ('1',))

        assert run_main([str(cfg), '--skip-install', *INSTALL], real_os_env=True) == 0
        assert {name: _os_values(name) for name in CONTROLS} == dict.fromkeys(CONTROLS, ())

    def test_a_machine_binary_pin_keeps_them_and_the_run_sets_none(
        self, e2e_isolated_home: dict[str, Path], stub_releases: StubReleases, configs: Path,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        """Beside a pinned profile of the machine's binary, the own-release run neither sets nor deletes a control."""
        machine_writes: list[dict[str, str | None]] = []
        assert install_machine(configs, 'mach', pin=MACHINE_PIN, os_env_writes=machine_writes) == 0
        assert controls_written(machine_writes) == CONTROL_VALUES
        capsys.readouterr()
        own_writes: list[dict[str, str | None]] = []

        assert install_own(e2e_isolated_home['claude_dir'], stub_releases, configs, os_env_writes=own_writes) == 0

        assert controls_written(own_writes) == {}
        output = printed(capsys)
        assert "Another installed profile pins a Claude Code version ('mach')" in output
        assert deletion_rows(output) == []

    def test_an_unreadable_manifest_keeps_them(
        self, e2e_isolated_home: dict[str, Path], stub_releases: StubReleases, configs: Path,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        """The scan fails closed: a manifest that cannot be read keeps the controls the first run deleted."""
        claude_dir = e2e_isolated_home['claude_dir']
        first: list[dict[str, str | None]] = []
        assert install_own(claude_dir, stub_releases, configs, os_env_writes=first) == 0
        assert controls_written(first) == dict.fromkeys(CONTROLS)
        (claude_dir / 'broken').mkdir()
        (claude_dir / 'broken' / 'manifest.json').write_text('{not json', encoding='utf-8')
        capsys.readouterr()
        second: list[dict[str, str | None]] = []

        assert install_own(claude_dir, stub_releases, configs, os_env_writes=second) == 0

        assert controls_written(second) == {}
        assert UNREADABLE in printed(capsys)

    def test_a_declaration_in_os_env_variables_keeps_its_variable(
        self, e2e_isolated_home: dict[str, Path], stub_releases: StubReleases, configs: Path,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        """A control the configuration declares in os-env-variables is written as declared; the others are deleted."""
        writes: list[dict[str, str | None]] = []

        assert install_own(
            e2e_isolated_home['claude_dir'], stub_releases, configs, os_env_writes=writes,
            extra={'os-env-variables': {'DISABLE_UPDATES': '1'}},
        ) == 0

        assert controls_written(writes) == {
            'DISABLE_AUTOUPDATER': None, 'DISABLE_UPDATES': '1', 'CLAUDE_CODE_IDE_SKIP_AUTO_INSTALL': None,
        }
        output = printed(capsys)
        assert '[machine-wide] OS environment: DISABLE_UPDATES="1"' in output
        assert deletion_rows(output) == ['DISABLE_AUTOUPDATER', 'CLAUDE_CODE_IDE_SKIP_AUTO_INSTALL']

    def test_hand_set_value_deleted_and_named(
        self, e2e_isolated_home: dict[str, Path], stub_releases: StubReleases, configs: Path,
        fake_user_environment: FakeUserEnvironment | None, capsys: pytest.CaptureFixture[str],
    ) -> None:
        """A DISABLE_UPDATES set by hand, with nothing on the machine pinning, is named and deleted."""
        shell_file = _set_by_hand(e2e_isolated_home['home'], 'DISABLE_UPDATES', '1', fake_user_environment)
        if shell_file is None:
            assert _os_values('DISABLE_UPDATES') == ('1',)
        else:
            assert 'export DISABLE_UPDATES=1' in shell_file.read_text(encoding='utf-8')

        assert install_own(e2e_isolated_home['claude_dir'], stub_releases, configs, real_os_env=True) == 0

        assert 'DISABLE_UPDATES' in deletion_rows(printed(capsys))
        if shell_file is None:
            assert _os_values('DISABLE_UPDATES') == ()
        else:
            text = shell_file.read_text(encoding='utf-8')
            assert 'DISABLE_UPDATES' not in text
            assert '# set by hand' in text


@pytest.mark.usefixtures('e2e_isolated_home')
class TestStaleControlsElsewhere:
    """Step 16 never sweeps an own-release profile's files, and no run lists them as stale."""

    def test_machine_run_lists_the_machine_copies_and_never_the_own_release_ones(
        self, e2e_isolated_home: dict[str, Path], stub_releases: StubReleases, configs: Path,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        """An unpinned machine run lists the base profile's copy and leaves out the own-release profile's files."""
        claude_dir = e2e_isolated_home['claude_dir']
        assert install_own(claude_dir, stub_releases, configs) == 0
        _seed_settings_controls(claude_dir / 'own')
        _seed_settings_controls(claude_dir)
        capsys.readouterr()

        assert install_machine(configs, 'mach', args=('--dry-run',)) == 0

        block = _stale_block(printed(capsys))
        assert f'base: {claude_dir / "settings.json"}' in block
        assert 'own:' not in block

    def test_dependent_of_an_own_release_source_is_never_listed(
        self, e2e_isolated_home: dict[str, Path], stub_releases: StubReleases, configs: Path,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        """A profile running its source's own release keeps its controls legitimately, so it is not stale either."""
        claude_dir = e2e_isolated_home['claude_dir']
        stub_releases.write(release_binary(claude_dir, 'src'), '2.1.900')
        cfg = write_config(configs, 'shared.yaml', {
            'name': 'Own Release', 'claude-code-binary': 'profile', 'claude-code-version': '2.1.900',
        })
        assert run_main([str(cfg), '--command-names', 'src', '--skip-install', *INSTALL]) == 0
        assert run_main(
            [str(cfg), '--command-names', 'dep', '--link-dirs', 'all', '--link-from', 'src', *INSTALL],
        ) == 0
        _seed_settings_controls(claude_dir)
        capsys.readouterr()

        assert install_machine(configs, 'mach', args=('--dry-run',)) == 0

        block = _stale_block(printed(capsys))
        assert 'base:' in block
        assert 'src:' not in block
        assert 'dep:' not in block

    @pytest.mark.parametrize('version', ['2.1.900', None], ids=['exact', 'latest'])
    def test_own_release_run_keeps_its_own_files_and_lists_the_others(
        self, e2e_isolated_home: dict[str, Path], stub_releases: StubReleases, configs: Path,
        capsys: pytest.CaptureFixture[str], version: str | None,
    ) -> None:
        """On a machine nothing pins, the run sweeps none of its own controls and lists the base profile's copy."""
        claude_dir = e2e_isolated_home['claude_dir']
        own_settings = _seed_settings_controls(claude_dir / 'own')
        _seed_settings_controls(claude_dir)

        assert install_own(claude_dir, stub_releases, configs, version=version) == 0

        assert read_json(own_settings)['env'] == CONTROL_VALUES
        assert read_json(claude_dir / 'own' / '.claude.json')['autoUpdates'] is False
        assert f'base: {claude_dir / "settings.json"}' in _stale_block(printed(capsys))

    def test_control_an_unpinned_machine_run_sweeps_its_own_files(
        self, e2e_isolated_home: dict[str, Path], configs: Path,
    ) -> None:
        """The sweep the own-release run skips does run for a profile of the machine's binary on the same machine."""
        mach_settings = _seed_settings_controls(e2e_isolated_home['claude_dir'] / 'mach')

        assert install_machine(configs, 'mach') == 0

        assert 'env' not in read_json(mach_settings)
