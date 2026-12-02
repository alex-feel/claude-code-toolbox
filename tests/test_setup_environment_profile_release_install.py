"""Unit tests for Step 1 of a profile that runs its own Claude Code release, and the record its manifest keeps.

Step 1 runs the installer with an environment of its own: a profile's own
release sets the target directory and the release and drops the install
method, a run of the machine's binary drops the target directory, and the
setup process itself keeps neither. A profile that owns its release installs
it, keeps the release it runs when the install fails, or checks it under
--skip-install; a profile that links its content runs the release its
source's manifest records. The manifest records what the profile runs as a
claude_code_binary record, which the readers here accept only in its exact
shape.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock
from unittest.mock import patch

import pytest

from scripts import setup_environment
from scripts.setup_environment import LinkSource
from scripts.setup_environment import ProfileReleaseError
from scripts.setup_environment import ProfileReleasePlan
from scripts.setup_environment import ProfileReleaseRecord
from tests.e2e.validators import validate_manifest

# tests/conftest.py replaces these for every unit test; the tests of them
# call the implementations captured at import time
write_manifest = setup_environment.write_manifest

INSTALL_DIR = 'CLAUDE_CODE_TOOLBOX_INSTALL_DIR'
VERSION = 'CLAUDE_CODE_TOOLBOX_VERSION'
METHOD = 'CLAUDE_CODE_TOOLBOX_INSTALL_METHOD'


def _record(path: Path, *, owner: str = 'own', version: str = '2.1.900', requested: str = '2.1.900') -> dict[str, str]:
    return {'version': version, 'requested': requested, 'path': str(path), 'owner': owner, 'identity': 'f' * 64}


class TestInstallerEnvironment:
    """The installer child gets the variables of its own request, whatever the shell exported."""

    def test_profile_release_names_the_directory_and_the_release(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
    ) -> None:
        monkeypatch.setenv(METHOD, 'npm')
        monkeypatch.setenv(VERSION, '2.1.70')

        env = setup_environment.installer_environment('2.1.900', install_dir=tmp_path / 'bin')

        assert env[INSTALL_DIR] == str(tmp_path / 'bin')
        assert env[VERSION] == '2.1.900'
        assert METHOD not in env
        assert os.environ[METHOD] == 'npm', 'the setup process keeps its own environment'

    @pytest.mark.parametrize(
        ('version', 'expected'), [('2.1.80', '2.1.80'), (None, '2.1.70')], ids=['pinned', 'unpinned'],
    )
    def test_machine_binary_drops_only_the_directory(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, version: str | None, expected: str,
    ) -> None:
        monkeypatch.setenv(INSTALL_DIR, str(tmp_path / 'stray'))
        monkeypatch.setenv(VERSION, '2.1.70')
        monkeypatch.setenv(METHOD, 'native')

        env = setup_environment.installer_environment(version)

        assert INSTALL_DIR not in env
        assert env[VERSION] == expected
        assert env[METHOD] == 'native'
        assert os.environ[INSTALL_DIR] == str(tmp_path / 'stray')

    def test_carries_the_rest_of_the_environment(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv('CCT_UNIT_MARKER', 'kept')

        assert setup_environment.installer_environment(None)['CCT_UNIT_MARKER'] == 'kept'


class TestInstallClaudeTargetMode:
    """install_claude() hands the installer its environment and leaves the setup process's own alone."""

    def test_profile_release_runs_the_installer_with_the_target(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str],
    ) -> None:
        monkeypatch.delenv(VERSION, raising=False)
        monkeypatch.delenv(INSTALL_DIR, raising=False)
        run = MagicMock(return_value=subprocess.CompletedProcess([], 0, '', ''))
        monkeypatch.setattr(setup_environment, 'run_command', run)
        monkeypatch.setattr(setup_environment, 'installer_command', lambda: ['python', 'install_claude.py'])

        assert setup_environment.install_claude('2.1.900', install_dir=tmp_path / 'bin') is True

        command, kwargs = run.call_args[0][0], run.call_args[1]
        assert command == ['python', 'install_claude.py']
        assert kwargs['env'][INSTALL_DIR] == str(tmp_path / 'bin')
        assert kwargs['env'][VERSION] == '2.1.900'
        assert VERSION not in os.environ
        assert INSTALL_DIR not in os.environ
        assert f'Installing Claude Code 2.1.900 into {tmp_path / "bin"}...' in capsys.readouterr().out

    def test_failed_profile_release_names_no_skip_install(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str],
    ) -> None:
        monkeypatch.setattr(
            setup_environment, 'run_command', MagicMock(return_value=subprocess.CompletedProcess([], 1, '', '')),
        )
        monkeypatch.setattr(setup_environment, 'installer_command', lambda: ['python', 'install_claude.py'])

        assert setup_environment.install_claude('2.1.900', install_dir=tmp_path / 'bin') is False

        printed = capsys.readouterr()
        assert '--skip-install' not in printed.out + printed.err

    @pytest.mark.parametrize('system', ['Linux', 'Darwin', 'Windows'])
    def test_bootstrap_installer_gets_the_same_environment(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, system: str,
    ) -> None:
        run = MagicMock(return_value=subprocess.CompletedProcess([], 0, '', ''))
        monkeypatch.setattr(setup_environment, 'run_command', run)
        monkeypatch.setattr(setup_environment, 'installer_command', lambda: None)
        with (
            patch('platform.system', return_value=system),
            patch.object(setup_environment, 'urlopen', return_value=MagicMock(read=lambda: b'# PowerShell script')),
        ):
            assert setup_environment.install_claude('2.1.900', install_dir=tmp_path / 'bin') is True

        assert run.call_args[1]['env'][INSTALL_DIR] == str(tmp_path / 'bin')


class TestProfileReleaseRecord:
    """A manifest records its profile's release in one exact shape; anything else cannot be read."""

    def test_absent_and_null_mean_the_machine_binary(self) -> None:
        assert setup_environment.profile_release_record({}) is None
        assert setup_environment.profile_release_record({'claude_code_binary': None}) is None
        assert setup_environment.profile_release_record(None) is None

    @pytest.mark.parametrize('requested', ['2.1.900', 'latest'])
    def test_record_round_trips(self, tmp_path: Path, requested: str) -> None:
        record = _record(tmp_path / 'bin' / 'claude', requested=requested)

        read = setup_environment.profile_release_record({'claude_code_binary': record})

        assert read == ProfileReleaseRecord('2.1.900', requested, tmp_path / 'bin' / 'claude', 'own', 'f' * 64)
        assert read is not None
        assert read.manifest_record() == record

    @pytest.mark.parametrize('change', [
        {'version': 5}, {'version': '2.1'}, {'requested': 'stable'}, {'path': 'bin/claude'}, {'path': ''},
        {'owner': ''}, {'identity': None}, {'extra': 'x'},
    ], ids=['version-number', 'version-shape', 'requested', 'relative-path', 'empty-path', 'owner', 'identity', 'extra'])
    def test_other_shapes_cannot_be_read(self, tmp_path: Path, change: dict[str, Any]) -> None:
        record: dict[str, Any] = {**_record(tmp_path / 'claude'), **change}

        with pytest.raises(ValueError, match='claude_code_binary'):
            setup_environment.profile_release_record({'claude_code_binary': record})

    @pytest.mark.parametrize('value', ['claude', ['claude'], 5], ids=['text', 'list', 'number'])
    def test_non_objects_cannot_be_read(self, value: object) -> None:
        with pytest.raises(ValueError, match='claude_code_binary'):
            setup_environment.profile_release_record({'claude_code_binary': value})


def _plan(binary: Path, *, version: str = '2.1.901', installed: str | None = '2.1.900') -> ProfileReleasePlan:
    return ProfileReleasePlan(binary, version, latest=False, installed=installed, download=None)


class TestInstallProfileRelease:
    """Step 1 of a profile that owns its release installs it, or keeps the release it runs."""

    def test_installed_release_is_recorded(self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
        binary = tmp_path / 'bin' / 'claude'
        calls: list[tuple[str | None, Path | None]] = []

        def _install(version: str | None = None, *, keep_installed: bool = False, install_dir: Path | None = None) -> bool:
            del keep_installed
            calls.append((version, install_dir))
            binary.parent.mkdir()
            binary.write_bytes(b'release')
            return True

        monkeypatch.setattr(setup_environment, 'install_claude', _install)

        record, failure = setup_environment.install_profile_release(_plan(binary), profile_name='own', requested='latest')

        assert calls == [('2.1.901', binary.parent)]
        assert failure is None
        assert record == ProfileReleaseRecord(
            '2.1.901', 'latest', binary, 'own', setup_environment.release_file_identity(binary) or '',
        )

    @pytest.mark.parametrize(('version', 'expected'), [
        ('2.1.901',
         'Claude Code release 2.1.901 for this profile could not be installed; profile "own" keeps running 2.1.900'),
        ('2.1.900', 'The Claude Code installer failed for profile "own", which keeps running 2.1.900'),
    ], ids=['new-release', 'held-release'])
    def test_failed_install_keeps_the_working_release(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, version: str, expected: str,
    ) -> None:
        binary = tmp_path / 'claude'
        binary.write_bytes(b'old release')
        monkeypatch.setattr(setup_environment, 'install_claude', lambda *_a, **_k: False)
        monkeypatch.setattr(setup_environment, 'probe_profile_release', lambda _binary: '2.1.900')

        record, failure = setup_environment.install_profile_release(
            _plan(binary, version=version), profile_name='own', requested=version,
        )

        assert failure == expected
        assert record.version == '2.1.900'
        assert record.requested == version

    def test_failed_first_install_raises(self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
        monkeypatch.setattr(setup_environment, 'install_claude', lambda *_a, **_k: False)
        monkeypatch.setattr(setup_environment, 'probe_profile_release', lambda _binary: None)

        with pytest.raises(ProfileReleaseError, match='Claude Code 2.1.901 could not be installed for profile "own"'):
            setup_environment.install_profile_release(
                _plan(tmp_path / 'claude', installed=None), profile_name='own', requested='2.1.901',
            )


class TestCheckProfileRelease:
    """--skip-install checks the file a profile that owns its release runs."""

    def test_working_release_is_recorded(self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
        binary = tmp_path / 'claude'
        binary.write_bytes(b'release')
        monkeypatch.setattr(setup_environment, 'probe_profile_release', lambda _binary: '2.1.900')

        record = setup_environment.check_profile_release(
            binary, profile_name='own', requested='latest', install_remedy='running this command again',
        )

        assert (record.version, record.requested, record.path, record.owner) == ('2.1.900', 'latest', binary, 'own')

    def test_missing_release_raises_with_the_run_that_installs_it(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
    ) -> None:
        monkeypatch.setattr(setup_environment, 'probe_profile_release', lambda _binary: None)

        with pytest.raises(ProfileReleaseError) as caught:
            setup_environment.check_profile_release(
                tmp_path / 'claude', profile_name='own', requested='latest',
                install_remedy='running this command again without --skip-install',
            )

        assert str(caught.value) == (
            f'Claude Code for profile "own" is missing or does not run ({tmp_path / "claude"}); install it by '
            'running this command again without --skip-install'
        )


class TestReleaseInstallRemedy:
    """The run a --skip-install run names to install a missing release follows how it was started."""

    def test_profile_installed_from_this_configuration_is_run_by_name(self) -> None:
        remedy = setup_environment.release_install_remedy(
            'own', installed_from_this_configuration=True, skip_install_variable=None,
        )

        assert remedy == 'running the setup with --profile own and without --skip-install'

    def test_first_install_or_switch_runs_this_command_again(self) -> None:
        """--profile finds no manifest on a first install and re-runs the previous configuration after a switch."""
        remedy = setup_environment.release_install_remedy(
            'own', installed_from_this_configuration=False, skip_install_variable=None,
        )

        assert remedy == 'running this command again without --skip-install'
        assert '--profile' not in remedy

    @pytest.mark.parametrize('installed', [True, False], ids=['by-name', 'this-command'])
    def test_variable_that_turned_skip_install_on_is_named_with_its_clearing(self, installed: bool) -> None:
        remedy = setup_environment.release_install_remedy(
            'own', installed_from_this_configuration=installed,
            skip_install_variable='CLAUDE_CODE_TOOLBOX_SKIP_INSTALL',
        )

        assert remedy.endswith(
            'without --skip-install, after clearing CLAUDE_CODE_TOOLBOX_SKIP_INSTALL (unset '
            'CLAUDE_CODE_TOOLBOX_SKIP_INSTALL, or Remove-Item Env:CLAUDE_CODE_TOOLBOX_SKIP_INSTALL in PowerShell)',
        )


class TestSourceRelease:
    """A profile that links its content runs the release its source's manifest records."""

    def test_source_record_is_read(self, tmp_path: Path) -> None:
        binary = tmp_path / 'src' / 'bin' / 'claude'
        source = LinkSource('src', tmp_path / 'src', {'claude_code_binary': _record(binary, owner='src')})

        record = setup_environment.source_release_record(source, profile_name='dep')

        assert (record.path, record.owner) == (binary, 'src')

    @pytest.mark.parametrize(('manifest', 'reason'), [
        ({'claude_code_binary': None}, 'records no Claude Code release of its own'),
        (None, 'records no Claude Code release of its own'),
        ({'claude_code_binary': {'version': 5}}, 'in a form this setup cannot read'),
    ], ids=['null', 'no-manifest', 'malformed'])
    def test_unusable_record_names_the_source_run(self, tmp_path: Path, manifest: dict[str, Any] | None, reason: str) -> None:
        source = LinkSource('src', tmp_path / 'src', manifest)

        with pytest.raises(ProfileReleaseError) as caught:
            setup_environment.source_release_record(source, profile_name='dep')

        assert reason in str(caught.value)
        assert 'Profile "dep" runs the Claude Code release of profile "src"' in str(caught.value)
        assert '--profile src' in str(caught.value)

    def test_missing_source_file_names_the_source_run(self, tmp_path: Path) -> None:
        binary = tmp_path / 'src' / 'bin' / 'claude'

        with pytest.raises(ProfileReleaseError) as caught:
            setup_environment.release_record_of('2.1.900', '2.1.900', binary, 'src')

        assert str(caught.value) == f'Claude Code for profile "src" is missing ({binary}); run the setup with --profile src'

    def test_missing_source_file_names_the_clearing_of_the_skip_install_variable(self, tmp_path: Path) -> None:
        """The source's run installs its release only once the variable that skips the install is cleared."""
        binary = tmp_path / 'src' / 'bin' / 'claude'

        with pytest.raises(ProfileReleaseError) as caught:
            setup_environment.release_record_of(
                '2.1.900', '2.1.900', binary, 'src', skip_install_variable='CLAUDE_CODE_TOOLBOX_SKIP_INSTALL',
            )

        assert str(caught.value) == (
            f'Claude Code for profile "src" is missing ({binary}); run the setup with --profile src, after clearing '
            'CLAUDE_CODE_TOOLBOX_SKIP_INSTALL (unset CLAUDE_CODE_TOOLBOX_SKIP_INSTALL, '
            'or Remove-Item Env:CLAUDE_CODE_TOOLBOX_SKIP_INSTALL in PowerShell)'
        )


class TestRows:
    """The summary row of a dependent and the completion line of every profile that runs its own release."""

    def test_source_release_row(self, tmp_path: Path) -> None:
        record = ProfileReleaseRecord('2.1.900', 'latest', tmp_path / 'claude', 'src', 'f')

        assert setup_environment.source_release_line('src', record, tmp_path / 'default') == (
            f'Claude Code: 2.1.900, the release of profile "src" (claude-code-binary: profile) -> {tmp_path / "claude"}'
        )
        assert setup_environment.source_release_line('src', None, tmp_path / 'default') == (
            'Claude Code: the release of profile "src" once its refresh has run (claude-code-binary: profile) -> '
            f'{tmp_path / "default"}'
        )

    @pytest.mark.parametrize(('owner', 'skipped', 'status'), [
        ('own', False, 'Completed (Claude Code 2.1.900 for this profile only: {path})'),
        ('own', True, 'Skipped (this profile runs Claude Code 2.1.900: {path})'),
        ('src', False, 'Not needed (this profile runs Claude Code 2.1.900 of profile "src": {path})'),
    ], ids=['installed', 'skip-install', 'dependent'])
    def test_completion_status(self, tmp_path: Path, owner: str, skipped: bool, status: str) -> None:
        record = ProfileReleaseRecord('2.1.900', '2.1.900', tmp_path / 'claude', owner, 'f')

        assert setup_environment.profile_release_status(record, profile_name='own', skipped=skipped) == (
            status.format(path=tmp_path / 'claude')
        )


class TestMachineWideRows:
    """A profile release run names the installer's machine preparation and no machine binary."""

    def test_installer_preparation_row(self, tmp_path: Path) -> None:
        writes = setup_environment.collect_machine_wide_writes(
            profile_dir=tmp_path / 'own', command_names=['own'], skip_install=True, install_version=None,
            keep_installed=False, pinned_version=None, ide_clis=[], os_level_env={}, mcp_servers=[],
            files_to_download=[], has_dependency_commands=False, machine_binary_users='own', installer_preparation=True,
        )

        [row] = [write for write in writes if write.startswith('Claude Code installer: ')]
        assert "the machine's Claude Code binary is left unchanged" in row
        if sys.platform == 'win32':
            assert 'Git for Windows, the PowerShell execution policy' in row
        assert not any(write.startswith('Claude Code binary: ') for write in writes)


class TestManifestRecord:
    """write_manifest() writes the record, and the E2E validator checks it against the configuration."""

    @staticmethod
    def _write(directory: Path, record: dict[str, str] | None) -> Path:
        assert write_manifest(
            directory, 'own', None, str(directory / 'own.yaml'), 'local', None, ['own'], None,
            resolved_config={'name': 'own'}, claude_code_binary=record,
        )
        return directory / 'manifest.json'

    def test_record_is_written_and_validated(self, tmp_path: Path) -> None:
        record = _record(tmp_path / 'own' / 'bin' / 'claude')

        path = self._write(tmp_path, record)

        assert json.loads(path.read_text(encoding='utf-8'))['claude_code_binary'] == record
        config = {'command-names': ['own'], 'claude-code-binary': 'profile', 'claude-code-version': '2.1.900'}
        assert validate_manifest(path, config) == []

    def test_machine_binary_writes_null(self, tmp_path: Path) -> None:
        path = self._write(tmp_path, None)

        assert json.loads(path.read_text(encoding='utf-8'))['claude_code_binary'] is None
        assert validate_manifest(path, {'command-names': ['own']}) == []

    @pytest.mark.parametrize(('config', 'record', 'message'), [
        ({'command-names': ['own'], 'claude-code-binary': 'profile'}, None, 'claude_code_binary'),
        ({'command-names': ['own']}, 'record', 'claude_code_binary'),
        ({'command-names': ['own'], 'claude-code-binary': 'profile', 'claude-code-version': '2.1.901'}, 'record',
         'requested'),
    ], ids=['profile-without-record', 'machine-with-record', 'other-request'])
    def test_validator_rejects_a_record_that_does_not_fit(
        self, tmp_path: Path, config: dict[str, Any], record: str | None, message: str,
    ) -> None:
        path = self._write(tmp_path, _record(tmp_path / 'claude') if record else None)

        errors = validate_manifest(path, config)

        assert any(message in error for error in errors), errors
