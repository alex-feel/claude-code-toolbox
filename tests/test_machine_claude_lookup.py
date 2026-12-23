"""Unit tests: a lookup of the machine's claude never takes a profile's own release.

find_command('claude'), identical in both standalone scripts, searches PATH
without every directory whose claude the manifest in the profile directory
above records as that profile's own Claude Code release, so a setup or an
installer started in a session of such a profile, whose launcher put the
release first on PATH, never takes it for the machine's binary. Any other
file named claude is found where it stands, and every other command is
searched exactly as before.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from types import ModuleType
from typing import Any
from unittest.mock import patch

import pytest

from scripts import install_claude
from scripts import setup_environment

MODULES = [pytest.param(install_claude, id='install_claude'), pytest.param(setup_environment, id='setup_environment')]
BINARY = 'claude.exe' if sys.platform == 'win32' else 'claude'


def _executable(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b'#!/bin/sh\n' + b'#' * 2048 + b'\n')
    path.chmod(0o755)
    return path


def _profile_release(profile_dir: Path, record: dict[str, Any] | None = None, *, manifest: str | None = None) -> Path:
    """Write a profile's own release and the manifest beside it; the record names the release unless given."""
    binary = _executable(profile_dir / 'bin' / BINARY)
    if manifest is None:
        recorded = {'version': '2.1.900', 'requested': 'latest', 'path': str(binary), 'owner': profile_dir.name,
                    'identity': 'x'} if record is None else record
        manifest = json.dumps({'name': profile_dir.name, 'claude_code_binary': recorded})
    (profile_dir / 'manifest.json').write_text(manifest, encoding='utf-8')
    return binary


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A home without a native binary in ~/.local/bin, for both scripts."""
    directory = tmp_path / 'home'
    directory.mkdir()
    for module in (install_claude, setup_environment):
        monkeypatch.setattr(module, 'get_real_user_home', lambda: directory)
    return directory


def _set_path(monkeypatch: pytest.MonkeyPatch, *directories: Path) -> None:
    monkeypatch.setenv('PATH', os.pathsep.join(str(directory) for directory in directories))


def _same(found: str | None, expected: Path) -> bool:
    return found is not None and os.path.samefile(found, expected)


@pytest.mark.usefixtures('home')
@pytest.mark.parametrize('module', MODULES)
class TestFindCommand:
    """find_command('claude') looks past a profile's own release and finds any other claude where it stands."""

    def test_a_profile_release_first_on_path_is_skipped(
        self, module: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        release = _profile_release(tmp_path / 'claude-profiles' / 'work')
        machine = _executable(tmp_path / 'machine' / BINARY)
        _set_path(monkeypatch, release.parent, machine.parent)

        assert _same(module.find_command('claude'), machine)

    def test_a_dependent_session_skips_the_source_release(
        self, module: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """A profile that links its content puts its source's bin on PATH; the source's manifest records it."""
        source_release = _profile_release(tmp_path / 'profiles' / 'source')
        dependent = tmp_path / 'profiles' / 'dependent'
        dependent.mkdir()
        (dependent / 'manifest.json').write_text(json.dumps({'claude_code_binary': {
            'version': '2.1.900', 'requested': 'latest', 'path': str(source_release), 'owner': 'source', 'identity': 'x',
        }}), encoding='utf-8')
        machine = _executable(tmp_path / 'machine' / BINARY)
        monkeypatch.setenv('CLAUDE_CONFIG_DIR', str(dependent))
        _set_path(monkeypatch, source_release.parent, machine.parent)

        assert _same(module.find_command('claude'), machine)

    def test_a_copy_outside_every_profile_is_taken(
        self, module: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        copy = _executable(tmp_path / 'tools' / 'bin' / BINARY)
        machine = _executable(tmp_path / 'machine' / BINARY)
        _set_path(monkeypatch, copy.parent, machine.parent)

        assert _same(module.find_command('claude'), copy)

    @pytest.mark.parametrize(
        ('record', 'manifest'),
        [
            pytest.param(None, '{not json', id='unreadable-manifest'),
            pytest.param(None, '[]', id='manifest-not-an-object'),
            pytest.param(None, json.dumps({'claude_code_binary': None}), id='machine-binary-profile'),
            pytest.param(None, json.dumps({'claude_code_binary': 'bin/claude'}), id='record-not-an-object'),
            pytest.param(None, json.dumps({'claude_code_binary': {'path': ''}}), id='record-without-path'),
            pytest.param({'path': '/elsewhere/bin/claude'}, None, id='record-names-another-file'),
        ],
    )
    def test_a_file_the_manifest_does_not_record_is_taken(
        self, module: ModuleType, record: dict[str, Any] | None, manifest: str | None, tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        release = _profile_release(tmp_path / 'profiles' / 'own', record, manifest=manifest)
        machine = _executable(tmp_path / 'machine' / BINARY)
        _set_path(monkeypatch, release.parent, machine.parent)

        assert _same(module.find_command('claude'), release)

    def test_a_hard_link_of_the_release_elsewhere_is_taken(
        self, module: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Only the directory the manifest stands above is left out, not every name of the same file."""
        release = _profile_release(tmp_path / 'profiles' / 'own')
        linked = tmp_path / 'tools' / BINARY
        linked.parent.mkdir()
        os.link(release, linked)
        _set_path(monkeypatch, linked.parent, release.parent)

        assert _same(module.find_command('claude'), linked)

    def test_the_native_binary_wins_over_path(
        self, module: ModuleType, home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        native = _executable(home / '.local' / 'bin' / BINARY)
        release = _profile_release(tmp_path / 'profiles' / 'own')
        _set_path(monkeypatch, release.parent)

        assert _same(module.find_command('claude'), native)


@pytest.mark.usefixtures('home')
@pytest.mark.parametrize('module', MODULES)
class TestWhichCalls:
    """PATH is handed to shutil.which only when a profile's release directory was left out of it."""

    def test_other_commands_search_path_as_it_is(
        self, module: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        release = _profile_release(tmp_path / 'profiles' / 'own')
        _set_path(monkeypatch, release.parent)
        calls: list[tuple[tuple[Any, ...], dict[str, Any]]] = []

        def _which(*args: Any, **kwargs: Any) -> str:
            calls.append((args, kwargs))
            return str(tmp_path / 'node.exe')

        with patch.object(module.shutil, 'which', _which):
            module.find_command('node')

        assert calls == [(('node',), {})]

    def test_claude_without_a_profile_release_searches_path_as_it_is(
        self, module: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        machine = _executable(tmp_path / 'machine' / BINARY)
        _set_path(monkeypatch, machine.parent)
        calls: list[tuple[tuple[Any, ...], dict[str, Any]]] = []

        def _which(*args: Any, **kwargs: Any) -> str:
            calls.append((args, kwargs))
            return str(machine)

        with patch.object(module.shutil, 'which', _which):
            module.find_command('claude')

        assert calls[0] == (('claude',), {})

    def test_the_windows_wrapper_is_searched_without_the_release_directory(
        self, module: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """An extensionless shim found past the release directory gives way to its wrapper there, never the release."""
        release = _profile_release(tmp_path / 'profiles' / 'own')
        (release.parent / 'claude.exe').write_bytes(b'MZ' + b'0' * 2048)
        other = tmp_path / 'npm'
        _set_path(monkeypatch, release.parent, other)
        reduced = str(other)
        calls: list[tuple[str, str | None]] = []

        def _which(name: str, path: str | None = None) -> str | None:
            calls.append((name, path))
            if path is None:
                return str(release.parent / 'claude.exe')
            return {'claude': str(other / 'claude'), 'claude.cmd': str(other / 'claude.cmd')}.get(name)

        with patch.object(module.sys, 'platform', 'win32'), patch.object(module.shutil, 'which', _which):
            found = module.find_command('claude')

        assert found == str(other / 'claude.cmd')
        assert all(path == reduced for _name, path in calls), calls
