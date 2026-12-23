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
content dependents, which its Step 24 refreshes, the stale source a
dependent run refreshes first, and, in the run of each dependent a source's
Step 24 or --profile all starts, every other dependent the command
reinstalls from the same configuration, the one whose run started a stale
source's refresh included; the stale-controls listing leaves out the ones
that settle their own files that way, while a pin of a profile outside the
command still keeps the controls. A run of the machine's binary names those
profiles in its pin-effect line whatever release they record now, because
they run that binary once the command reinstalls them. Every run goes through main() in an
isolated home, the child runs through a runner of the test interpreter.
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
# What a pin writes into the .claude.json of every profile that runs the machine's binary
PINNED_CONTROLS = {'autoUpdates': False, 'autoInstallIdeExtension': False}
DEPENDENTS = ('dep1', 'dep2', 'dep3')
PROFILES = ('src', *DEPENDENTS)
# A pin named in the info line of a run that keeps the controls for it
_PINNED_ELSEWHERE = re.compile(r'Another installed profile pins a Claude Code version \(([^)]*)\)')
# The other profiles the pin line of a run names, the ones the pin holds or moves the machine's binary for
_PIN_HOLDS_FOR = re.compile(
    rf'Claude Code version pin {re.escape(PIN)}: .* for the other installed profile\(s\) (\S.*?)\s*$', re.MULTILINE,
)
# The commands that reinstall the source and every dependent from one configuration, besides the
# dependent run that refreshes its stale source first: a run of the source, whose Step 24 refreshes
# the dependents, and --profile all
ONE_COMMAND = {
    'source-run': ['--command-names', 'src', '--skip-install', *INSTALL],
    'profile-all': ['--profile', 'all', '--skip-install', *INSTALL],
}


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


def _shared(configs: Path) -> str:
    """Return the path of the configuration the source and its dependents install."""
    return str(configs / 'shared.yaml')


def _install_shared_with_dependents(configs: Path, runner: str) -> None:
    """Install the source ``src`` pinned to PIN and the DEPENDENTS linking all of it."""
    cfg = write_config(configs, 'shared.yaml', {'name': 'Shared', 'claude-code-version': PIN})
    assert run_main([str(cfg), '--command-names', 'src', '--skip-install', *INSTALL], argv0=runner) == 0
    for name in DEPENDENTS:
        assert run_main(
            [str(cfg), '--command-names', name, '--link-dirs', 'all', '--link-from', 'src', *INSTALL], argv0=runner,
        ) == 0


def _one_command(configs: Path, entry: str) -> list[str]:
    """Return the arguments of the ONE_COMMAND entry ``entry``, the configuration first where it takes one."""
    arguments = ONE_COMMAND[entry]
    return arguments if entry == 'profile-all' else [_shared(configs), *arguments]


def _pins_named(printed: str) -> list[str]:
    """Return the profiles each info line about a pin held elsewhere names, one string per line."""
    return _PINNED_ELSEWHERE.findall(printed)


def _controls(claude_dir: Path, name: str) -> dict[str, object]:
    """Return the update and IDE extension controls the .claude.json of the profile ``name`` holds."""
    data: dict[str, object] = json.loads((claude_dir / name / '.claude.json').read_text(encoding='utf-8'))
    return {key: data[key] for key in PINNED_CONTROLS if key in data}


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

    @pytest.mark.parametrize(
        ('new_config', 'remaining'),
        [
            ({'name': 'Shared'}, {}),
            ({'name': 'Shared', 'claude-code-binary': 'profile', 'claude-code-version': '2.1.900'}, PINNED_CONTROLS),
        ],
        ids=['pin-dropped', 'to-own-release'],
    )
    def test_dependent_refreshing_a_stale_source_leaves_no_stale_controls(
        self, e2e_isolated_home: dict[str, Path], stub_releases: StubReleases, configs: Path, tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str], new_config: dict[str, Any],
        remaining: dict[str, object],
    ) -> None:
        """The dependent run that refreshes its stale source settles the controls of the source and every other dependent.

        Every profile recorded the old pin. The dependent's run refreshes the
        source first, whose run reads no dependent's pin and removes its own
        copies; the source's Step 24 hands each other dependent the names of
        the dependent that installs itself afterwards and of the other
        dependents it refreshes, so none of those runs reads an old pin of
        the command either, whichever runs first, and each removes its own
        copies too. The summary before consent names the deletions of the
        OS-level controls and lists no stale copy, and no run of the command,
        the child runs included, names a profile to re-run for one. A
        configuration that moves to a release of its own leaves each profile
        the controls of that release alone.
        """
        claude_dir = e2e_isolated_home['claude_dir']
        runner = str(write_child_runner(tmp_path, monkeypatch))
        _install_shared_with_dependents(configs, runner)
        for name in PROFILES:
            assert _controls(claude_dir, name) == PINNED_CONTROLS, name
        stub_releases.write(release_binary(claude_dir, 'src'), '2.1.900')
        write_config(configs, 'shared.yaml', new_config)
        capfd.readouterr()

        assert run_main([_shared(configs), '--command-names', 'dep1', '--skip-install', '--dry-run'], argv0=runner) == 0

        printed = output(capfd)
        assert '[machine-wide] OS environment: delete DISABLE_UPDATES' in printed
        assert '[machine-wide] OS environment: delete DISABLE_AUTOUPDATER' in printed
        assert 'Stale update controls in other profiles' not in printed
        assert 're-run with --profile' not in printed

        assert run_main([_shared(configs), '--command-names', 'dep1', '--skip-install', *INSTALL], argv0=runner) == 0

        printed = output(capfd)
        for name in ('dep2', 'dep3'):
            assert f'=== Dependent profile {name} ===' in printed
        assert 'pins a Claude Code version' not in printed
        assert 're-run with --profile' not in printed
        for name in PROFILES:
            assert _controls(claude_dir, name) == remaining, name

    @pytest.mark.parametrize(
        ('new_config', 'other_pin'),
        [
            ({'name': 'Shared', 'claude-code-version': PIN, 'user-settings': {'alwaysThinkingEnabled': True}}, False),
            ({'name': 'Shared'}, True),
        ],
        ids=['configuration-still-pins', 'unrelated-profile-pins'],
    )
    def test_dependent_refreshing_a_stale_source_keeps_the_controls_a_pin_still_needs(
        self, e2e_isolated_home: dict[str, Path], configs: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
        capfd: pytest.CaptureFixture[str], new_config: dict[str, Any], other_pin: bool,
    ) -> None:
        """Only the profiles the command reinstalls are left out; every other pin keeps the controls.

        When the refreshed configuration still pins, every profile keeps its
        copies. When it drops the pin while a profile outside the command
        pins the machine's binary, every run of the command still finds that
        pin, keeps its copies and names that profile alone.
        """
        claude_dir = e2e_isolated_home['claude_dir']
        runner = str(write_child_runner(tmp_path, monkeypatch))
        if other_pin:
            other = write_config(
                configs, 'other.yaml', {'name': 'Other', 'command-names': ['other'], 'claude-code-version': PIN},
            )
            assert run_main([str(other), '--skip-install', *INSTALL], argv0=runner) == 0
        _install_shared_with_dependents(configs, runner)
        write_config(configs, 'shared.yaml', new_config)
        capfd.readouterr()

        assert run_main([_shared(configs), '--command-names', 'dep1', '--skip-install', *INSTALL], argv0=runner) == 0

        printed = output(capfd)
        for name in ('dep2', 'dep3'):
            assert f'=== Dependent profile {name} ===' in printed
        for name in PROFILES:
            assert _controls(claude_dir, name) == PINNED_CONTROLS, name
        if other_pin:
            assert _pins_named(printed), printed
            assert set(_pins_named(printed)) == {"'other'"}

    @pytest.mark.parametrize('entry', list(ONE_COMMAND))
    def test_one_command_leaves_no_stale_controls_in_any_dependent(
        self, e2e_isolated_home: dict[str, Path], configs: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
        capfd: pytest.CaptureFixture[str], entry: str,
    ) -> None:
        """A source run and --profile all reinstall every dependent without reading a dependent's outgoing pin.

        Every profile recorded the old pin, which the configuration drops. The
        source's run leaves its dependents' pins out; each dependent's run,
        started by the source's Step 24 or by --profile all, is told the
        names of the other dependents the command reinstalls from the same
        configuration, so it reads none of their old pins, whichever of them
        has run yet, and removes its own copies. No run names a pin held
        elsewhere or a profile to re-run, and no profile keeps a control.
        """
        claude_dir = e2e_isolated_home['claude_dir']
        runner = str(write_child_runner(tmp_path, monkeypatch))
        _install_shared_with_dependents(configs, runner)
        for name in PROFILES:
            assert _controls(claude_dir, name) == PINNED_CONTROLS, name
        write_config(configs, 'shared.yaml', {'name': 'Shared'})
        capfd.readouterr()

        assert run_main(_one_command(configs, entry), argv0=runner) == 0

        printed = output(capfd)
        header = '=== Profile {} ===' if entry == 'profile-all' else '=== Dependent profile {} ==='
        for name in DEPENDENTS:
            assert header.format(name) in printed, name
        assert 'pins a Claude Code version' not in printed
        assert 'Stale update controls in other profiles' not in printed
        assert 're-run with --profile' not in printed
        for name in PROFILES:
            assert _controls(claude_dir, name) == {}, name

    @pytest.mark.parametrize('entry', list(ONE_COMMAND))
    def test_a_pin_outside_the_command_keeps_the_controls_in_every_profile(
        self, e2e_isolated_home: dict[str, Path], configs: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
        capfd: pytest.CaptureFixture[str], entry: str,
    ) -> None:
        """A full profile with a pin of its own keeps counting for every run of the command.

        The configuration of the source and its dependents drops the pin,
        while an unrelated full profile pins the machine's binary: every run
        of the command keeps its copies of the controls and names that
        profile, and no other, as the reason.
        """
        claude_dir = e2e_isolated_home['claude_dir']
        runner = str(write_child_runner(tmp_path, monkeypatch))
        other = write_config(configs, 'other.yaml', {'name': 'Other', 'command-names': ['other'], 'claude-code-version': PIN})
        assert run_main([str(other), '--skip-install', *INSTALL], argv0=runner) == 0
        _install_shared_with_dependents(configs, runner)
        write_config(configs, 'shared.yaml', {'name': 'Shared'})
        capfd.readouterr()

        assert run_main(_one_command(configs, entry), argv0=runner) == 0

        printed = output(capfd)
        header = '=== Profile {} ===' if entry == 'profile-all' else '=== Dependent profile {} ==='
        for name in DEPENDENTS:
            assert header.format(name) in printed, name
        assert _pins_named(printed), printed
        assert set(_pins_named(printed)) == {"'other'"}
        for name in (*PROFILES, 'other'):
            assert _controls(claude_dir, name) == PINNED_CONTROLS, name

    @pytest.mark.parametrize('entry', [*ONE_COMMAND, 'stale-refresh'])
    def test_every_run_of_one_command_names_each_other_profile_its_pin_holds_the_binary_for(
        self, e2e_isolated_home: dict[str, Path], stub_releases: StubReleases, configs: Path, tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str], entry: str,
    ) -> None:
        """A source that moves from its own release to a machine pin takes every dependent along, in every run.

        Each dependent still records the source's release when the command
        starts, yet the command reinstalls it from the source's configuration,
        after which it runs the machine's binary. So the pin line of every run
        of the command -- the source's, and the run of each dependent that a
        source's Step 24 or --profile all starts or that refreshes its stale
        source first -- names every other profile of the command, the
        dependents reinstalled after it included.
        """
        claude_dir = e2e_isolated_home['claude_dir']
        runner = str(write_child_runner(tmp_path, monkeypatch))
        stub_releases.write(release_binary(claude_dir, 'src'), '2.1.900')
        own = {'name': 'Shared', 'claude-code-binary': 'profile', 'claude-code-version': '2.1.900'}
        cfg = write_config(configs, 'shared.yaml', own)
        assert run_main([str(cfg), '--command-names', 'src', '--skip-install', *INSTALL], argv0=runner) == 0
        for name in DEPENDENTS:
            assert run_main(
                [str(cfg), '--command-names', name, '--link-dirs', 'all', '--link-from', 'src', *INSTALL], argv0=runner,
            ) == 0
        write_config(configs, 'shared.yaml', {'name': 'Shared', 'claude-code-binary': 'machine', 'claude-code-version': PIN})
        capfd.readouterr()
        arguments = (
            [str(cfg), '--command-names', 'dep1', '--skip-install', *INSTALL] if entry == 'stale-refresh'
            else _one_command(configs, entry)
        )

        assert run_main(arguments, argv0=runner) == 0

        named = sorted(tuple(sorted(match.split(', '))) for match in _PIN_HOLDS_FOR.findall(output(capfd)))
        assert named == sorted(tuple(sorted(set(PROFILES) - {name})) for name in PROFILES)

    def test_source_refreshed_for_a_profile_that_starts_linking_it_does_not_read_its_old_pin(
        self, e2e_isolated_home: dict[str, Path], configs: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
        capfd: pytest.CaptureFixture[str],
    ) -> None:
        """The source a full profile's run refreshes before that profile links its content leaves its pin out.

        The full profile records the old pin and no link yet, so it is not
        among the source's dependents; the source's run is still started for
        it and removes its own copies, and the command lists no stale copy.
        """
        claude_dir = e2e_isolated_home['claude_dir']
        runner = str(write_child_runner(tmp_path, monkeypatch))
        cfg = write_config(configs, 'shared.yaml', {'name': 'Shared', 'claude-code-version': PIN})
        for name in ('src', 'dep1'):
            assert run_main([str(cfg), '--command-names', name, '--skip-install', *INSTALL], argv0=runner) == 0
            assert _controls(claude_dir, name) == PINNED_CONTROLS, name
        write_config(configs, 'shared.yaml', {'name': 'Shared'})
        capfd.readouterr()

        assert run_main(
            [str(cfg), '--command-names', 'dep1', '--link-dirs', 'all', '--link-from', 'src', '--skip-install', *INSTALL],
            argv0=runner,
        ) == 0

        printed = output(capfd)
        assert 'Profile "src" is stale' in printed
        assert 'pins a Claude Code version' not in printed
        assert 're-run with --profile' not in printed
        for name in ('src', 'dep1'):
            assert _controls(claude_dir, name) == {}, name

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
