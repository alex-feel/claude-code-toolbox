"""Unit tests for telling the profiles of the machine's Claude Code binary from the profiles that run their own.

A manifest whose claude_code_binary field holds a readable record belongs
to a profile that runs a release of its own: the pin scan never counts it
as a machine pin, and the rows and the pin-effect line of a run of the
machine's binary do not name it. A record of another shape says nothing
about which binary the profile runs, so the scan reads the manifest as one
it cannot read, and the naming counts the profile among the machine
binary's.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from scripts import setup_environment
from scripts.setup_environment import InstalledProfile

_REAL_INSTALLED_PROFILES = setup_environment.installed_profiles


def _record(owner: str, path: Path) -> dict[str, str]:
    return {'version': '2.1.900', 'requested': '2.1.900', 'path': str(path), 'owner': owner, 'identity': 'id'}


def _write_manifest(home: Path, name: str, **fields: Any) -> Path:
    directory = home / '.claude' / name
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / 'manifest.json'
    path.write_text(json.dumps({'name': name, **fields}), encoding='utf-8')
    return path


class TestReadProfilePin:
    """One manifest's answer to the machine pin question reads which binary its profile runs."""

    def test_profile_running_its_own_release_holds_no_machine_pin(self, tmp_path: Path) -> None:
        path = _write_manifest(
            tmp_path, 'own', claude_code_version='2.1.80', claude_code_binary=_record('own', tmp_path / 'claude'),
        )

        pin = setup_environment._read_profile_pin(path)

        assert pin is not None
        assert pin.name == 'own'
        assert pin.pinned is False
        assert pin.undetermined is False
        assert pin.version is None

    @pytest.mark.parametrize('record', [{'version': '2.1.900'}, 'own', ['2.1.900'], 7], ids=['fields', 'text', 'list', 'int'])
    def test_record_of_another_shape_leaves_the_pin_undetermined(self, tmp_path: Path, record: object) -> None:
        path = _write_manifest(tmp_path, 'own', claude_code_version=None, claude_code_binary=record)

        assert setup_environment._read_profile_pin(path) == setup_environment._UNDETERMINED_PIN

    @pytest.mark.parametrize('fields', [{}, {'claude_code_binary': None}], ids=['absent', 'null'])
    def test_machine_profile_reads_its_pin(self, tmp_path: Path, fields: dict[str, Any]) -> None:
        path = _write_manifest(tmp_path, 'mach', claude_code_version='2.1.80', **fields)

        pin = setup_environment._read_profile_pin(path)

        assert pin is not None
        assert pin.pinned is True
        assert pin.version == '2.1.80'

    def test_scan_counts_only_machine_pins(self, tmp_path: Path) -> None:
        _write_manifest(tmp_path, 'mach', claude_code_version='2.1.80')
        _write_manifest(
            tmp_path, 'own', claude_code_version='2.1.70', claude_code_binary=_record('own', tmp_path / 'claude'),
        )

        scan = setup_environment._other_profile_pins(tmp_path, 'this')

        assert scan == (['mach'], False, ['2.1.80'])


def _profile(home: Path, name: str, manifest: dict[str, Any] | None) -> InstalledProfile:
    directory = home / '.claude' / name
    return InstalledProfile(name, directory, directory / 'manifest.json', manifest)


class TestMachineBinaryProfiles:
    """The profiles the machine's binary serves: every installed profile without a readable own-release record."""

    def test_profiles_with_their_own_release_are_left_out(self, tmp_path: Path) -> None:
        profiles = [
            _profile(tmp_path, 'base', {'name': None}),
            _profile(tmp_path, 'dep', {'name': 'dep', 'claude_code_binary': _record('own', tmp_path / 'claude')}),
            _profile(tmp_path, 'mach', {'name': 'mach', 'claude_code_binary': None}),
            _profile(tmp_path, 'own', {'name': 'own', 'claude_code_binary': _record('own', tmp_path / 'claude')}),
            _profile(tmp_path, 'this', {'name': 'this'}),
        ]

        assert setup_environment.machine_binary_profiles(profiles, this_profile='this') == ['base', 'mach']

    def test_unreadable_manifests_and_records_count_as_the_machine_binary(self, tmp_path: Path) -> None:
        profiles = [
            _profile(tmp_path, 'broken', None),
            _profile(tmp_path, 'odd', {'name': 'odd', 'claude_code_binary': {'version': '2.1.900'}}),
        ]

        assert setup_environment.machine_binary_profiles(profiles, this_profile='this') == ['broken', 'odd']

    def test_profiles_this_run_rewrites_count_as_the_machine_binary(self, tmp_path: Path) -> None:
        """The source a run refreshes first and the dependents it covers take this run's configuration."""
        profiles = [
            _profile(tmp_path, 'src', {'name': 'src', 'claude_code_binary': _record('src', tmp_path / 'claude')}),
            _profile(tmp_path, 'own', {'name': 'own', 'claude_code_binary': _record('own', tmp_path / 'claude')}),
        ]

        assert setup_environment.machine_binary_profiles(profiles, this_profile='this', pending=['SRC']) == ['src']

    def test_users_put_the_base_profile_first(self) -> None:
        assert setup_environment.format_machine_binary_users('team', ['zeta', 'base', 'alpha']) == 'base, alpha, team, zeta'


class TestNaming:
    """The pin-effect line and the binary rows name the profiles of the machine's binary."""

    def test_pin_with_no_other_profile_of_the_machine_binary(self) -> None:
        assert setup_environment.pin_effect_line('2.1.80', None, []) == (
            'Claude Code version pin 2.1.80: holds the machine binary, which no other installed profile runs'
        )

    @pytest.mark.parametrize(
        ('keep', 'row'),
        [
            (False, 'Claude Code binary: install or upgrade to 2.1.80 (machine binary; used by base, team-1)'),
            (True, 'Claude Code binary: keep the installed version 2.1.80 (machine binary; used by base, team-1)'),
        ],
        ids=['install', 'keep'],
    )
    def test_binary_row_names_the_profiles_it_serves(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, keep: bool, row: str,
    ) -> None:
        monkeypatch.setattr(setup_environment, 'get_real_user_home', lambda: tmp_path)

        writes = setup_environment.collect_machine_wide_writes(
            profile_dir=tmp_path / '.claude' / 'team-1', command_names=['team-1'], skip_install=False,
            install_version='2.1.80', keep_installed=keep, pinned_version=None, ide_clis=[], os_level_env={},
            mcp_servers=[], files_to_download=[], has_dependency_commands=False,
            machine_binary_users='base, team-1',
        )

        assert writes[0] == row

    def test_run_names_the_installed_profiles_without_their_own_release(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        monkeypatch.setattr(setup_environment, 'installed_profiles', _REAL_INSTALLED_PROFILES)
        _write_manifest(tmp_path, 'mach')
        _write_manifest(tmp_path, 'own', claude_code_binary=_record('own', tmp_path / 'claude'))

        profiles = setup_environment.installed_profiles(tmp_path)

        assert setup_environment.machine_binary_profiles(profiles, this_profile='team') == ['mach']
