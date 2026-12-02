"""E2E tests for the Claude Code release a profile that links its source's content runs.

A profile that links content from a source, every content entry or only
some, applies the source's configuration, so a source with
``claude-code-binary: profile`` makes its dependent run a release of its own
too: the source's file, in every kind of run, ``--run-all-commands`` and
``--skip-install`` included. The dependent asks the release channel nothing
and installs nothing into a bin directory of its own; its launcher starts
the source's file and names the source in the remedy for a missing file;
its manifest records the source's release with the source as its owner, and
its controls lines name that release as the source's. A source whose file
is missing, or whose manifest records no release in the shape the setup
reads, stops the run with the source's ``--profile`` command, after the
clearing of CLAUDE_CODE_TOOLBOX_SKIP_INSTALL for a missing file while that
variable is set. Every run goes through main() in
an isolated home. The ``--run-all-commands`` entry of ``setup --help``, in
the script and through ``cc-toolbox``, states that exception.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from tests.e2e.profile_release_support import CLEARING
from tests.e2e.profile_release_support import INSTALL
from tests.e2e.profile_release_support import MACHINE_ROW
from tests.e2e.profile_release_support import SKIP_INSTALL_VARIABLE
from tests.e2e.profile_release_support import expected_record
from tests.e2e.profile_release_support import installer_starts
from tests.e2e.profile_release_support import launcher_errors
from tests.e2e.profile_release_support import output
from tests.e2e.profile_release_support import profile_config
from tests.e2e.profile_release_support import release_binary
from tests.e2e.profile_support import REPO_ROOT
from tests.e2e.profile_support import read_manifest
from tests.e2e.profile_support import run_main
from tests.e2e.profile_support import write_config
from tests.e2e.release_channel_support import FakeReleaseChannel
from tests.e2e.release_channel_support import StubReleases

DEPENDENT = ['--command-names', 'dep', '--link-dirs', 'all', '--link-from', 'src']
SOURCE_REMEDY = 'Claude Code for profile src is missing; run the setup with --profile src'


@pytest.fixture
def configs(tmp_path: Path) -> Path:
    """A directory for the configurations of a test, outside the isolated home."""
    directory = tmp_path / 'configs'
    directory.mkdir()
    return directory


def _install_source(
    claude_dir: Path, stub_releases: StubReleases, configs: Path, **extra: Any,
) -> tuple[Path, Path]:
    """Install the source profile src on release 2.1.900 and return its configuration and its release file.

    Args:
        claude_dir: The isolated home's ~/.claude.
        stub_releases: Writes the release file in place.
        configs: The directory of the test's configurations.
        **extra: Further top-level keys of the shared configuration.

    Returns:
        The configuration and the source's release file.
    """
    binary = stub_releases.write(release_binary(claude_dir, 'src'), '2.1.900')
    cfg = write_config(configs, 'own.yaml', profile_config('2.1.900', name=None, **extra))
    assert run_main([str(cfg), '--command-names', 'src', '--skip-install', *INSTALL]) == 0
    return cfg, binary


def _set_source_record(claude_dir: Path, record: object) -> None:
    """Replace the claude_code_binary record of the source's manifest."""
    path = claude_dir / 'src' / 'manifest.json'
    manifest: dict[str, Any] = json.loads(path.read_text(encoding='utf-8'))
    manifest['claude_code_binary'] = record
    path.write_text(json.dumps(manifest, indent=2), encoding='utf-8')


@pytest.mark.usefixtures('e2e_isolated_home')
class TestDependent:
    """A dependent of a source that runs its own release runs the source's file and installs nothing."""

    @pytest.mark.parametrize(
        'mode', [[], ['--run-all-commands'], ['--skip-install']], ids=['plain', 'run-all-commands', 'skip-install'],
    )
    def test_dependent_runs_the_source_release(
        self, e2e_isolated_home: dict[str, Path], setup_release_channel: FakeReleaseChannel,
        stub_releases: StubReleases, installer_record: Path, configs: Path, capsys: pytest.CaptureFixture[str],
        mode: list[str],
    ) -> None:
        """The launcher starts the source's file, the manifest records it with the source as owner, nothing installs."""
        claude_dir = e2e_isolated_home['claude_dir']
        cfg, binary = _install_source(claude_dir, stub_releases, configs)
        capsys.readouterr()

        assert run_main([str(cfg), *DEPENDENT, *mode, *INSTALL]) == 0

        dep_dir = claude_dir / 'dep'
        assert launcher_errors(dep_dir, binary) == []
        assert SOURCE_REMEDY in (dep_dir / 'launch.sh').read_text(encoding='utf-8')
        manifest = read_manifest(dep_dir)
        assert manifest['claude_code_version'] is None
        assert manifest['claude_code_binary'] == expected_record('2.1.900', '2.1.900', binary, 'src')
        assert setup_release_channel.requests == []
        assert installer_starts(installer_record) == []
        assert not (dep_dir / 'bin').exists()
        printed = output(capsys)
        assert f'Claude Code: 2.1.900, the release of profile "src" (claude-code-binary: profile) -> {binary}' in printed
        assert MACHINE_ROW in printed
        assert 'Step 2: Skipping IDE extensions (this profile runs the Claude Code release of profile "src")' in printed

    @pytest.mark.parametrize('entry', ['skills', 'agents'])
    def test_partial_content_dependent_runs_the_source_release(
        self, e2e_isolated_home: dict[str, Path], setup_release_channel: FakeReleaseChannel,
        stub_releases: StubReleases, installer_record: Path, configs: Path, capsys: pytest.CaptureFixture[str],
        entry: str,
    ) -> None:
        """A profile that links one content entry is a dependent too: it runs the source's file and installs nothing."""
        claude_dir = e2e_isolated_home['claude_dir']
        cfg, binary = _install_source(claude_dir, stub_releases, configs)
        capsys.readouterr()

        assert run_main([str(cfg), '--command-names', 'dep', '--link-dirs', entry, '--link-from', 'src', *INSTALL]) == 0

        dep_dir = claude_dir / 'dep'
        assert launcher_errors(dep_dir, binary) == []
        assert SOURCE_REMEDY in (dep_dir / 'launch.sh').read_text(encoding='utf-8')
        manifest = read_manifest(dep_dir)
        assert manifest['link']['dirs'] == [entry]
        assert manifest['claude_code_version'] is None
        assert manifest['claude_code_binary'] == expected_record('2.1.900', '2.1.900', binary, 'src')
        assert setup_release_channel.requests == []
        assert installer_starts(installer_record) == []
        assert not (dep_dir / 'bin').exists()
        printed = output(capsys)
        assert f'Claude Code: 2.1.900, the release of profile "src" (claude-code-binary: profile) -> {binary}' in printed

    def test_controls_lines_name_the_source_release(
        self, e2e_isolated_home: dict[str, Path], stub_releases: StubReleases, configs: Path,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        """Step 16 and the warning about a declared control name the release the dependent runs: its source's."""
        claude_dir = e2e_isolated_home['claude_dir']
        cfg, _binary = _install_source(claude_dir, stub_releases, configs, **{'global-config': {'autoUpdates': True}})
        printed = output(capsys)
        assert 'This profile runs its own Claude Code release, so its own files keep their update controls' in printed
        assert 'this profile runs its own Claude Code release, held with False' in printed

        assert run_main([str(cfg), *DEPENDENT, *INSTALL]) == 0

        printed = output(capsys)
        assert (
            'This profile runs the Claude Code release of profile "src", so its own files keep their update controls'
        ) in printed
        assert (
            'User set global-config.autoUpdates to True (this profile runs the Claude Code release of profile '
            '"src", held with False). Respecting user value.'
        ) in printed
        assert 'its own Claude Code release' not in printed

    def test_profile_rerun_keeps_running_the_source_release(
        self, e2e_isolated_home: dict[str, Path], stub_releases: StubReleases, installer_record: Path,
        configs: Path,
    ) -> None:
        """A --profile run of the dependent resolves the same file from the source's manifest."""
        claude_dir = e2e_isolated_home['claude_dir']
        cfg, binary = _install_source(claude_dir, stub_releases, configs)
        assert run_main([str(cfg), *DEPENDENT, *INSTALL]) == 0

        assert run_main(['--profile', 'dep', *INSTALL]) == 0

        dep_dir = claude_dir / 'dep'
        assert launcher_errors(dep_dir, binary) == []
        assert read_manifest(dep_dir)['claude_code_binary'] == expected_record('2.1.900', '2.1.900', binary, 'src')
        assert installer_starts(installer_record) == []

    def test_missing_source_file_stops_the_run_with_the_source_command(
        self, e2e_isolated_home: dict[str, Path], stub_releases: StubReleases, configs: Path,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        """Without the source's file the dependent has no release to run, and its run names the source's run."""
        claude_dir = e2e_isolated_home['claude_dir']
        cfg, binary = _install_source(claude_dir, stub_releases, configs)
        binary.unlink()
        capsys.readouterr()

        assert run_main([str(cfg), *DEPENDENT, *INSTALL]) == 1

        printed = output(capsys)
        assert 'Claude Code for profile "src" is missing' in printed
        assert '--profile src' in printed
        assert 'after clearing' not in printed
        assert not (claude_dir / 'dep' / 'launch.sh').exists()

    def test_missing_source_file_under_the_skip_install_variable_names_its_clearing(
        self, e2e_isolated_home: dict[str, Path], setup_release_channel: FakeReleaseChannel,
        stub_releases: StubReleases, configs: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
    ) -> None:
        """The source's command comes after clearing the variable, and following it installs the release the dependent runs."""
        claude_dir = e2e_isolated_home['claude_dir']
        setup_release_channel.add_release('2.1.900', stub_releases.payload('2.1.900'))
        cfg, binary = _install_source(claude_dir, stub_releases, configs)
        binary.unlink()
        monkeypatch.setenv(SKIP_INSTALL_VARIABLE, '1')
        capsys.readouterr()

        assert run_main([str(cfg), *DEPENDENT, *INSTALL]) == 1

        assert (
            f'Claude Code for profile "src" is missing ({binary}); run the setup with --profile src{CLEARING}\n'
        ) in output(capsys)
        assert not binary.exists()

        monkeypatch.delenv(SKIP_INSTALL_VARIABLE)
        assert run_main(['--profile', 'src', *INSTALL]) == 0
        assert run_main([str(cfg), *DEPENDENT, *INSTALL]) == 0

        assert binary.read_bytes() == stub_releases.payload('2.1.900')
        dep_dir = claude_dir / 'dep'
        assert launcher_errors(dep_dir, binary) == []
        assert read_manifest(dep_dir)['claude_code_binary'] == expected_record('2.1.900', '2.1.900', binary, 'src')

    @pytest.mark.parametrize(
        'record', [None, {'version': 5}, 'claude'], ids=['no-record', 'wrong-fields', 'not-an-object'],
    )
    def test_source_without_a_readable_record_stops_the_run_before_the_summary(
        self, e2e_isolated_home: dict[str, Path], stub_releases: StubReleases, configs: Path,
        capsys: pytest.CaptureFixture[str], record: object,
    ) -> None:
        """A source manifest that records no release the setup can read leaves nothing to run: exit 1, source named."""
        claude_dir = e2e_isolated_home['claude_dir']
        cfg, _binary = _install_source(claude_dir, stub_releases, configs)
        _set_source_record(claude_dir, record)
        capsys.readouterr()

        assert run_main([str(cfg), *DEPENDENT, *INSTALL]) == 1

        printed = output(capsys)
        assert '--profile src' in printed
        assert 'Installation Summary' not in printed
        assert not (claude_dir / 'dep' / 'manifest.json').exists()


def _help_entry(help_text: str, flag: str) -> str:
    """Return what --help prints for one flag, its wrapped lines joined into one.

    Args:
        help_text: The output of ``setup --help``.
        flag: The flag whose entry to return.

    Returns:
        The flag's entry, whitespace collapsed; empty when --help lists no such flag.
    """
    lines = help_text.splitlines()
    start = next((i for i, line in enumerate(lines) if line.strip().startswith(flag)), None)
    if start is None:
        return ''
    entry = [lines[start]]
    for line in lines[start + 1:]:
        if not line.strip() or line.lstrip().startswith('-'):
            break
        entry.append(line)
    return ' '.join(' '.join(entry).split())


class TestHelp:
    """The --run-all-commands help states what the flag does for a dependent of a source with a release of its own."""

    @pytest.mark.parametrize(
        'command',
        [
            pytest.param([sys.executable, '-m', 'scripts.cli', 'setup', '--help'], id='cc-toolbox'),
            pytest.param([sys.executable, str(REPO_ROOT / 'scripts' / 'setup_environment.py'), '--help'], id='script'),
        ],
    )
    def test_run_all_commands_help_names_the_source_release(self, command: list[str]) -> None:
        """The help promises Node.js and the commands, and Claude Code and the IDE extension only for the machine binary."""
        result = subprocess.run(command, cwd=REPO_ROOT, capture_output=True, text=True, timeout=120, check=False)

        assert result.returncode == 0, result.stderr
        entry = _help_entry(result.stdout, '--run-all-commands')
        assert entry.startswith('--run-all-commands'), result.stdout
        assert 'Node.js' in entry
        assert 'every dependency command' in entry
        assert 'IDE extension' in entry
        assert 'claude-code-binary: profile' in entry
        assert "keeps running the source's release file and installs neither" in entry
