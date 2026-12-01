"""E2E tests for what a run of the machine's binary reads from profiles that run a release of their own.

A profile with ``claude-code-binary: profile`` runs its own release, so the
machine's binary serves only the other profiles. A run
of the machine's binary names those profiles, and only those, in its
pin-effect line and its machine-wide binary rows, and its pin scan never
counts a profile that runs its own release. A manifest whose
``claude_code_binary`` record has a shape the setup does not write cannot
say which binary its profile runs: it counts as a manifest that cannot be
read, so the machine-global controls stay in place and the profile is named
among the ones the machine's binary serves. The pin scan reads no profile
the same command rewrites to the run's configuration either: a source's
content dependents, which its Step 24 refreshes, and the stale source a
dependent run refreshes first; the stale-controls listing leaves out the
ones that settle their own files that way. Every run goes through main()
in an isolated home.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest

from tests.e2e.profile_release_support import INSTALL
from tests.e2e.profile_release_support import profile_config
from tests.e2e.profile_release_support import release_binary
from tests.e2e.profile_support import run_main
from tests.e2e.profile_support import write_child_runner
from tests.e2e.profile_support import write_config
from tests.e2e.release_channel_support import StubReleases

PIN = '2.1.80'
_ANSI = re.compile(r'\x1b\[[0-9;]*m')
UNREADABLE = (
    'An installed profile manifest could not be read, so a version pin on another profile cannot be ruled out; '
    'auto-update and IDE extension controls are left in place.'
)


@pytest.fixture
def configs(tmp_path: Path) -> Path:
    """A directory for the configurations of a test, outside the isolated home."""
    directory = tmp_path / 'configs'
    directory.mkdir()
    return directory


def _install_own(claude_dir: Path, stub_releases: StubReleases, configs: Path, name: str = 'own') -> None:
    """Install the profile ``name`` running its own release 2.1.900, from a file already in place."""
    stub_releases.write(release_binary(claude_dir, name), '2.1.900')
    cfg = write_config(configs, f'{name}.yaml', profile_config('2.1.900', name=name))
    assert run_main([str(cfg), '--skip-install', *INSTALL]) == 0


def _install_machine(configs: Path, name: str) -> None:
    """Install the profile ``name`` running the machine's binary, unpinned."""
    cfg = write_config(configs, f'{name}.yaml', {'name': name, 'command-names': [name]})
    assert run_main([str(cfg), '--skip-install', *INSTALL]) == 0


def _machine_run(configs: Path, name: str, *, pin: str | None, extra: list[str] | None = None) -> int:
    """Preview a run of the profile ``name`` on the machine's binary, pinned to ``pin`` or not."""
    config: dict[str, Any] = {'name': name, 'command-names': [name]}
    if pin is not None:
        config['claude-code-version'] = pin
    cfg = write_config(configs, f'{name}.yaml', config)
    return run_main([str(cfg), '--dry-run', *(extra or [])])


def output(capsys: pytest.CaptureFixture[str]) -> str:
    """Return everything the run printed, color codes stripped and Windows line endings normalized."""
    captured = capsys.readouterr()
    return _ANSI.sub('', captured.out + captured.err).replace('\r\n', '\n')


def _set_record(claude_dir: Path, name: str, record: object) -> None:
    path = claude_dir / name / 'manifest.json'
    manifest: dict[str, Any] = json.loads(path.read_text(encoding='utf-8'))
    manifest['claude_code_binary'] = record
    path.write_text(json.dumps(manifest, indent=2), encoding='utf-8')


@pytest.mark.usefixtures('e2e_isolated_home')
class TestPinScan:
    """The machine's binary serves the profiles that run no release of their own, and only those."""

    def test_pinned_machine_run_names_only_the_profiles_of_the_machine_binary(
        self, e2e_isolated_home: dict[str, Path], stub_releases: StubReleases, configs: Path,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        """A profile running its own release is named neither by the pin nor by the binary row."""
        _install_own(e2e_isolated_home['claude_dir'], stub_releases, configs)
        _install_machine(configs, 'mach')
        capsys.readouterr()

        assert _machine_run(configs, 'pinned', pin=PIN) == 0

        printed = output(capsys)
        assert f'[machine-wide] Claude Code binary: install or upgrade to {PIN} (machine binary; used by mach, pinned)' in (
            printed
        )
        assert (
            f'[machine-wide] Claude Code version pin {PIN}: holds the binary at {PIN} for the other installed '
            'profile(s) mach'
        ) in printed

    def test_pin_beside_only_own_release_profiles_holds_the_binary_of_this_profile_alone(
        self, e2e_isolated_home: dict[str, Path], stub_releases: StubReleases, configs: Path,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        """With every other profile on a release of its own, the pin affects no other installed profile."""
        _install_own(e2e_isolated_home['claude_dir'], stub_releases, configs)
        capsys.readouterr()

        assert _machine_run(configs, 'pinned', pin=PIN) == 0

        printed = output(capsys)
        assert f'[machine-wide] Claude Code binary: install or upgrade to {PIN} (machine binary; used by pinned)' in (
            printed
        )
        assert (
            f'[machine-wide] Claude Code version pin {PIN}: holds the machine binary, which no other installed '
            'profile runs'
        ) in printed

    def test_unpinned_run_beside_an_own_release_profile_removes_the_controls(
        self, e2e_isolated_home: dict[str, Path], stub_releases: StubReleases, configs: Path,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        """A profile on its own release holds no machine pin, so an unpinned run may remove the controls."""
        _install_own(e2e_isolated_home['claude_dir'], stub_releases, configs)
        capsys.readouterr()

        assert _machine_run(configs, 'mach', pin=None, extra=['--skip-install']) == 0

        printed = output(capsys)
        assert 'pins a Claude Code version' not in printed
        assert UNREADABLE not in printed
        assert '[machine-wide] OS environment: delete DISABLE_UPDATES' in printed

    def test_source_switched_to_the_machine_binary_names_its_dependent(
        self, e2e_isolated_home: dict[str, Path], stub_releases: StubReleases, configs: Path,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        """A source that moves from its own release to the machine's binary in place takes its dependent along.

        The dependent still records the source's release, yet it takes the
        source's configuration in the source's Step 24, so the pin and the
        binary row of the source's run name it.
        """
        claude_dir = e2e_isolated_home['claude_dir']
        stub_releases.write(release_binary(claude_dir, 'src'), '2.1.900')
        own = {'name': 'Shared', 'claude-code-binary': 'profile', 'claude-code-version': '2.1.900'}
        cfg = write_config(configs, 'shared.yaml', own)
        assert run_main([str(cfg), '--command-names', 'src', '--skip-install', *INSTALL]) == 0
        assert run_main(
            [str(cfg), '--command-names', 'dep', '--link-dirs', 'all', '--link-from', 'src', *INSTALL],
        ) == 0
        assert json.loads((claude_dir / 'dep' / 'manifest.json').read_text(encoding='utf-8'))['claude_code_binary']
        write_config(configs, 'shared.yaml', {'name': 'Shared', 'claude-code-binary': 'machine', 'claude-code-version': PIN})
        capsys.readouterr()

        assert run_main([str(cfg), '--command-names', 'src', '--dry-run']) == 0

        printed = output(capsys)
        assert f'[machine-wide] Claude Code binary: install or upgrade to {PIN} (machine binary; used by dep, src)' in (
            printed
        )
        assert 'for the other installed profile(s) dep' in printed

    @pytest.mark.parametrize(
        'new_config',
        [
            {'name': 'Shared', 'claude-code-binary': 'profile', 'claude-code-version': '2.1.900'},
            {'name': 'Shared'},
        ],
        ids=['to-own-release', 'pin-dropped'],
    )
    def test_source_leaving_its_pin_does_not_count_the_pin_its_dependent_records(
        self, e2e_isolated_home: dict[str, Path], stub_releases: StubReleases, configs: Path,
        capsys: pytest.CaptureFixture[str], new_config: dict[str, Any],
    ) -> None:
        """A dependent's recorded pin is the source's old one, which the source's Step 24 replaces.

        The source pinned the machine's binary and its dependent recorded the
        same pin. Once the source runs its own release or drops the pin, its
        Step 24 gives the dependent the new configuration, so no profile pins
        the machine's binary any longer: the source's own run names each
        deletion of the OS-level controls before consent and says nothing
        about a pin held elsewhere. The dependent's own files are its own
        run's to settle, so the source's run lists no stale control in them.
        """
        claude_dir = e2e_isolated_home['claude_dir']
        cfg = write_config(configs, 'shared.yaml', {'name': 'Shared', 'claude-code-version': PIN})
        assert run_main([str(cfg), '--command-names', 'src', '--skip-install', *INSTALL]) == 0
        assert run_main(
            [str(cfg), '--command-names', 'dep', '--link-dirs', 'all', '--link-from', 'src', *INSTALL],
        ) == 0
        assert json.loads((claude_dir / 'dep' / 'manifest.json').read_text(encoding='utf-8'))['claude_code_version'] == PIN
        stub_releases.write(release_binary(claude_dir, 'src'), '2.1.900')
        write_config(configs, 'shared.yaml', new_config)
        capsys.readouterr()

        assert run_main([str(cfg), '--command-names', 'src', '--skip-install', '--dry-run']) == 0

        printed = output(capsys)
        assert '[machine-wide] OS environment: delete DISABLE_UPDATES' in printed
        assert '[machine-wide] OS environment: delete DISABLE_AUTOUPDATER' in printed
        assert 'pins a Claude Code version' not in printed
        assert 'auto-update and IDE extension controls are left in place' not in printed
        assert json.loads((claude_dir / 'dep' / '.claude.json').read_text(encoding='utf-8'))['autoUpdates'] is False
        assert 'Stale update controls in other profiles' not in printed
        assert 're-run with --profile dep' not in printed

    def test_source_dropping_its_pin_moves_the_machine_binary_to_the_latest_release(
        self, configs: Path, capsys: pytest.CaptureFixture[str],
    ) -> None:
        """With no pin left after its Step 24, a source that drops its pin installs or upgrades the latest release.

        The pin its dependent still records is the one the source's run
        replaces, so it neither keeps the installed binary at that version nor
        names the dependent as the reason.
        """
        cfg = write_config(configs, 'shared.yaml', {'name': 'Shared', 'claude-code-version': PIN})
        assert run_main([str(cfg), '--command-names', 'src', '--skip-install', *INSTALL]) == 0
        assert run_main(
            [str(cfg), '--command-names', 'dep', '--link-dirs', 'all', '--link-from', 'src', *INSTALL],
        ) == 0
        write_config(configs, 'shared.yaml', {'name': 'Shared'})
        capsys.readouterr()

        assert run_main([str(cfg), '--command-names', 'src', '--dry-run']) == 0

        printed = output(capsys)
        assert '[machine-wide] Claude Code binary: install or upgrade to latest' in printed
        assert 'keep the installed version' not in printed
        assert 'pins a Claude Code version' not in printed

    def test_dependent_refreshing_a_stale_source_lists_only_the_copies_that_stay(
        self, e2e_isolated_home: dict[str, Path], configs: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        """The source a dependent run refreshes first settles its own copies; the other dependent keeps its own.

        Every profile recorded the old pin. The dependent's run refreshes the
        source first, whose run reads neither dependent's pin and removes its
        own copies, while the other dependent, which the source's run
        refreshes too, still reads this dependent's old pin and keeps its
        copies. The summary before consent lists exactly the copies that stay.
        """
        claude_dir = e2e_isolated_home['claude_dir']
        runner = str(write_child_runner(tmp_path, monkeypatch))
        cfg = write_config(configs, 'shared.yaml', {'name': 'Shared', 'claude-code-version': PIN})
        assert run_main([str(cfg), '--command-names', 'src', '--skip-install', *INSTALL], argv0=runner) == 0
        for name in ('dep1', 'dep2'):
            assert run_main(
                [str(cfg), '--command-names', name, '--link-dirs', 'all', '--link-from', 'src', *INSTALL], argv0=runner,
            ) == 0
        write_config(configs, 'shared.yaml', {'name': 'Shared'})
        capsys.readouterr()

        assert run_main([str(cfg), '--command-names', 'dep1', '--skip-install', '--dry-run'], argv0=runner) == 0

        printed = output(capsys)
        assert 're-run with --profile dep2' in printed
        assert 're-run with --profile src' not in printed

        assert run_main([str(cfg), '--command-names', 'dep1', '--skip-install', *INSTALL], argv0=runner) == 0

        def claude_json(name: str) -> dict[str, Any]:
            return json.loads((claude_dir / name / '.claude.json').read_text(encoding='utf-8'))

        assert 'autoUpdates' not in claude_json('src')
        assert 'autoUpdates' not in claude_json('dep1')
        assert claude_json('dep2')['autoUpdates'] is False

    @pytest.mark.parametrize(
        'record',
        [{'version': '2.1.900'}, 'own', ['2.1.900']],
        ids=['missing-fields', 'text', 'list'],
    )
    def test_record_in_another_shape_counts_as_an_unreadable_manifest(
        self, e2e_isolated_home: dict[str, Path], stub_releases: StubReleases, configs: Path,
        capsys: pytest.CaptureFixture[str], record: object,
    ) -> None:
        """The scan fails closed: the controls stay, the info line says why, and the profile counts as the machine's."""
        claude_dir = e2e_isolated_home['claude_dir']
        _install_own(claude_dir, stub_releases, configs)
        _set_record(claude_dir, 'own', record)
        capsys.readouterr()

        assert _machine_run(configs, 'mach', pin=None, extra=['--skip-install']) == 0

        printed = output(capsys)
        assert UNREADABLE in printed
        assert '[machine-wide] OS environment: delete DISABLE_UPDATES' not in printed

        assert _machine_run(configs, 'pinned', pin=PIN) == 0

        printed = output(capsys)
        assert '(machine binary; used by own, pinned)' in printed
        assert 'for the other installed profile(s) own' in printed
