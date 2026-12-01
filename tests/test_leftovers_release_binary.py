"""Unit tests for the Claude Code release file a profile no longer runs, a leftover kind of its own.

The leftover comes from the previous manifest's claude_code_binary record
when the profile itself installed the file (its owner) and this run does not
run the same file as its own. Its live check reads the file's identity
(release_file_identity()), never a digest of its bytes, the other installed
manifests that record the file, and the process listing for the file and the
copies a replace moved aside beside it. The process listing itself is
tested with every system call replaced: the autouse guard of
tests/conftest.py fails a unit test that reaches the real one, so these
tests call the reference captured at import time.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from scripts import setup_environment
from scripts.setup_environment import LeftoverEntry
from scripts.setup_environment import LeftoverItem
from scripts.setup_environment import LeftoverReadError
from scripts.setup_environment import LiveLeftoverState
from scripts.setup_environment import PlannedRecords

_REAL_EXECUTABLE_IN_USE = setup_environment.executable_in_use
_REAL_INSTALLED_PROFILES = setup_environment.installed_profiles
KIND = 'claude-code-binary'
VERSION = '2.1.900'
BINARY = 'claude.exe' if sys.platform == 'win32' else 'claude'


def _release(profile_dir: Path, content: bytes = b'release') -> Path:
    path = profile_dir / 'bin' / BINARY
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    return path


def _item(path: Path) -> LeftoverItem:
    identity = setup_environment.release_file_identity(path)
    assert identity is not None
    return LeftoverItem.claude_code_release(str(path), VERSION, identity)


def _live(
    *, holders: list[str] | None = None, in_use: dict[Path, bool | None] | None = None,
    holders_error: str | None = None,
) -> LiveLeftoverState:
    def _holders(_path: str) -> list[str]:
        if holders_error is not None:
            raise LeftoverReadError(holders_error)
        return holders or []

    return LiveLeftoverState(
        file_digest=lambda _path: None,
        under_link=lambda _relative: False,
        destination_holders=lambda _dest: [],
        release_identity=setup_environment.release_file_identity,
        release_holders=_holders,
        executable_in_use=lambda path: (in_use or {}).get(path, False),
    )


def _manifest(name: str, record: object) -> dict[str, Any]:
    return {'name': name, 'claude_code_binary': record, 'leftovers': {'items': []}}


def _record(path: Path, owner: str) -> dict[str, str]:
    identity = setup_environment.release_file_identity(path)
    assert identity is not None
    return {'version': VERSION, 'requested': VERSION, 'path': str(path), 'owner': owner, 'identity': identity}


class TestItem:
    """The leftover item of a release file: its record, its identity, its label."""

    def test_record_round_trip(self, tmp_path: Path) -> None:
        item = _item(_release(tmp_path / 'p'))

        record = item.to_record()

        assert record == {'kind': KIND, 'path': item.path, 'version': VERSION, 'identity': item.sha256}
        assert LeftoverItem.from_record(record, claude_dir=tmp_path / '.claude') == item

    @pytest.mark.parametrize(
        'change',
        [
            {'path': 'bin/claude'},
            {'path': str(Path('/somewhere/else/claude').resolve())},
            {'path': str(Path('/somewhere/bin/tool').resolve())},
            {'version': 'latest'},
            {'version': 7},
            {'identity': ''},
            {'identity': None},
        ],
        ids=['relative', 'not-in-bin', 'other-name', 'no-release', 'not-text', 'empty-identity', 'no-identity'],
    )
    def test_record_of_another_shape_is_refused(self, tmp_path: Path, change: dict[str, object]) -> None:
        record = {**_item(_release(tmp_path / 'p')).to_record(), **change}

        assert LeftoverItem.from_record(record, claude_dir=tmp_path / '.claude') is None

    def test_label_names_the_release_and_the_file(self, tmp_path: Path) -> None:
        path = _release(tmp_path / 'p')
        item = _item(path)

        assert item.label() == f'Claude Code release {VERSION}: {path}'
        assert item.display(tmp_path / 'p') == item.label()
        assert item.location(tmp_path / 'p') == path

    def test_key_folds_the_spelling_of_the_path(self, tmp_path: Path) -> None:
        path = _release(tmp_path / 'p')
        item = _item(path)
        other = LeftoverItem.claude_code_release(str(path).upper(), VERSION, 'x')

        assert item.key() == (KIND, setup_environment._destination_key(str(path)))
        assert other.key() == item.key()


class TestCandidates:
    """Which previous release file a re-run compares with what the configuration runs now."""

    def test_release_the_profile_installed_is_a_candidate(self, tmp_path: Path) -> None:
        path = _release(tmp_path / 'own')

        items = setup_environment._recorded_leftover_candidates(_manifest('own', _record(path, 'own')), tmp_path)

        assert items == [_item(path)]

    def test_release_of_a_source_is_never_one(self, tmp_path: Path) -> None:
        path = _release(tmp_path / 'src')

        assert setup_environment._recorded_leftover_candidates(_manifest('dep', _record(path, 'src')), tmp_path) == []

    @pytest.mark.parametrize('record', [None, {'version': VERSION}, 'claude'], ids=['none', 'fields', 'not-object'])
    def test_no_record_or_one_of_another_shape_gives_none(self, tmp_path: Path, record: object) -> None:
        assert setup_environment._recorded_leftover_candidates(_manifest('own', record), tmp_path) == []

    def test_run_that_runs_the_same_file_as_its_own_lists_nothing(self, tmp_path: Path) -> None:
        profile_dir = tmp_path / 'own'
        path = _release(profile_dir)
        planned = PlannedRecords(release_files=frozenset({str(path)}))

        report = setup_environment.compute_profile_leftovers(
            _manifest('own', _record(path, 'own')), profile_dir,
            profile_name='own', planned=planned, live=_live(), claude_dir=tmp_path / '.claude',
        )

        assert report.entries == ()

    def test_planned_records_name_the_release_file_a_run_owns(self, tmp_path: Path) -> None:
        path = tmp_path / 'own' / 'bin' / BINARY

        planned = setup_environment.planned_records({}, tmp_path / 'own', claude_dir=tmp_path, release_binary=path)

        assert planned.release_files == frozenset({str(path)})
        assert planned.writes(LeftoverItem.claude_code_release(str(path), VERSION, 'x'))
        assert not setup_environment.planned_records({}, tmp_path / 'own', claude_dir=tmp_path).release_files


class TestLiveState:
    """What a re-run finds at a release file."""

    def test_unchanged_free_file_is_removable(self, tmp_path: Path) -> None:
        path = _release(tmp_path / 'p')

        assert setup_environment._leftover_entry(_item(path), tmp_path / 'p', _live()).state == 'removable'

    def test_missing_file_is_gone(self, tmp_path: Path) -> None:
        path = _release(tmp_path / 'p')
        item = _item(path)
        path.unlink()

        assert setup_environment._leftover_entry(item, tmp_path / 'p', _live()).state == 'gone'

    def test_file_written_again_is_changed(self, tmp_path: Path) -> None:
        path = _release(tmp_path / 'p')
        item = _item(path)
        path.write_bytes(b'another release, longer')

        assert setup_environment._leftover_entry(item, tmp_path / 'p', _live()).state == 'changed'

    def test_file_another_profile_records_is_held(self, tmp_path: Path) -> None:
        path = _release(tmp_path / 'p')

        entry = setup_environment._leftover_entry(_item(path), tmp_path / 'p', _live(holders=['dep']))

        assert (entry.state, entry.detail) == ('held', 'still run by profile dep')

    def test_unreadable_manifest_elsewhere_cannot_be_checked(self, tmp_path: Path) -> None:
        path = _release(tmp_path / 'p')

        entry = setup_environment._leftover_entry(
            _item(path), tmp_path / 'p', _live(holders_error='the manifest of profile x cannot be read'),
        )

        assert (entry.state, entry.detail) == ('unreadable', 'the manifest of profile x cannot be read')

    def test_file_a_process_runs_is_held(self, tmp_path: Path) -> None:
        path = _release(tmp_path / 'p')

        entry = setup_environment._leftover_entry(_item(path), tmp_path / 'p', _live(in_use={path: True}))

        assert (entry.state, entry.detail) == ('held', 'in use by a running session')

    def test_copy_moved_aside_a_process_runs_holds_the_release(self, tmp_path: Path) -> None:
        path = _release(tmp_path / 'p')
        moved = path.with_name(f'{path.name}.old.2')
        moved.write_bytes(b'an older release')

        entry = setup_environment._leftover_entry(_item(path), tmp_path / 'p', _live(in_use={moved: True}))

        assert (entry.state, entry.detail) == ('held', 'in use by a running session')

    def test_listing_that_fails_cannot_be_checked(self, tmp_path: Path) -> None:
        path = _release(tmp_path / 'p')

        entry = setup_environment._leftover_entry(_item(path), tmp_path / 'p', _live(in_use={path: None}))

        assert (entry.state, entry.detail) == ('unreadable', 'the running processes cannot be listed')

    def test_moved_aside_copies_are_the_files_a_replace_leaves(self, tmp_path: Path) -> None:
        path = _release(tmp_path / 'p')
        for name in (f'{path.name}.old', f'{path.name}.old.1', f'{path.name}.older', 'notes.txt'):
            (path.parent / name).write_bytes(b'x')

        assert setup_environment._release_files_moved_aside(path) == [
            path.with_name(f'{path.name}.old'), path.with_name(f'{path.name}.old.1'),
        ]


class TestRecordedElsewhere:
    """The other installed profiles whose manifests record a release file."""

    @pytest.fixture(autouse=True)
    def _real_installed_profiles(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(setup_environment, 'installed_profiles', _REAL_INSTALLED_PROFILES)

    def _install(self, claude_dir: Path, name: str, manifest: object) -> None:
        directory = claude_dir / name
        directory.mkdir(parents=True, exist_ok=True)
        (directory / 'manifest.json').write_text(json.dumps(manifest), encoding='utf-8')

    def test_dependent_that_runs_the_file_holds_it(self, tmp_path: Path) -> None:
        claude_dir = tmp_path / '.claude'
        path = _release(claude_dir / 'src')
        self._install(claude_dir, 'src', _manifest('src', _record(path, 'src')))
        self._install(claude_dir, 'dep', _manifest('dep', _record(path, 'src')))
        self._install(claude_dir, 'other', _manifest('other', None))

        holders = setup_environment._release_files_recorded_elsewhere(tmp_path, claude_dir / 'src')

        assert holders == {setup_environment._destination_key(str(path)): ['dep']}

    @pytest.mark.parametrize('manifest', [['not', 'an', 'object'], _manifest('x', {'version': VERSION})])
    def test_manifest_it_cannot_read_stops_the_check(self, tmp_path: Path, manifest: object) -> None:
        claude_dir = tmp_path / '.claude'
        self._install(claude_dir, 'x', manifest)

        with pytest.raises(LeftoverReadError, match='profile x'):
            setup_environment._release_files_recorded_elsewhere(tmp_path, claude_dir / 'src')


class TestRemoval:
    """Step 23 removes the copies moved aside, then the file, then the bin directory it leaves empty."""

    def _entry(self, path: Path) -> LeftoverEntry:
        return LeftoverEntry(_item(path), 'removable')

    def test_file_copies_and_emptied_bin_go(self, tmp_path: Path) -> None:
        path = _release(tmp_path / 'p')
        path.with_name(f'{path.name}.old').write_bytes(b'x')

        assert setup_environment._remove_leftover(self._entry(path), tmp_path / 'p') is None

        assert not path.parent.exists()

    def test_bin_holding_another_file_stays(self, tmp_path: Path) -> None:
        path = _release(tmp_path / 'p')
        (path.parent / 'notes.txt').write_text('mine', encoding='utf-8')

        assert setup_environment._remove_leftover(self._entry(path), tmp_path / 'p') is None

        assert sorted(child.name for child in path.parent.iterdir()) == ['notes.txt']

    def test_copy_that_cannot_be_removed_keeps_the_release(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        path = _release(tmp_path / 'p')
        moved = path.with_name(f'{path.name}.old')
        moved.write_bytes(b'x')
        real_unlink = Path.unlink

        def _unlink(self: Path, missing_ok: bool = False) -> None:
            if self == moved:
                raise PermissionError(13, 'Access is denied')
            real_unlink(self, missing_ok=missing_ok)

        monkeypatch.setattr(Path, 'unlink', _unlink)

        assert setup_environment._remove_leftover(self._entry(path), tmp_path / 'p') == 'Access is denied'

        assert path.is_file(), 'the release stays recorded, so the next flagged run tries again'

    def test_flagged_step_removes_the_release_and_keeps_one_in_use(self, tmp_path: Path) -> None:
        free, busy = _release(tmp_path / 'p'), _release(tmp_path / 'q')
        report = setup_environment.LeftoverReport(
            profile_name='p', profile_dir=tmp_path / 'p',
            entries=(LeftoverEntry(_item(free), 'removable'), LeftoverEntry(_item(busy), 'removable')),
            untracked_note=False,
        )
        manifest = tmp_path / 'p' / 'manifest.json'
        manifest.write_text('{}', encoding='utf-8')

        removal = setup_environment.run_leftovers_step(
            report, remove=True, download_failed=False, written=PlannedRecords(), live=_live(in_use={busy: True}),
            profile_dir=tmp_path / 'p', claude_dir=tmp_path / '.claude', manifest_path=manifest, run_at='now',
            claude=setup_environment.setup_claude_executable(None),
        )

        assert removal is not None
        assert [(o.entry.item.path, o.result, o.detail) for o in removal.outcomes] == [
            (str(free), 'removed', ''), (str(busy), 'kept', 'in use by a running session'),
        ]
        assert not free.exists()
        assert busy.is_file()


class TestProcessListing:
    """executable_in_use() reads the running processes of each system."""

    def _bytes(self, returncode: int, stdout: bytes = b'') -> subprocess.CompletedProcess[bytes]:
        return subprocess.CompletedProcess([], returncode, stdout, b'')

    def _text(self, returncode: int, stdout: str, stderr: str) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess([], returncode, stdout, stderr)

    def test_linux_reads_the_file_each_process_runs(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        path = tmp_path / 'bin' / 'claude'
        links = {'/proc/1/exe': '/usr/bin/init', '/proc/42/exe': str(path), '/proc/7/exe': f'{path} (deleted)'}

        def _readlink(link: str) -> str:
            if link not in links:
                raise PermissionError(13, 'Permission denied')
            return links[link]

        monkeypatch.setattr(setup_environment.sys, 'platform', 'linux')
        monkeypatch.setattr(setup_environment.os, 'listdir', lambda _path: ['1', '7', '9', 'self', '42'])
        monkeypatch.setattr(setup_environment.os, 'readlink', _readlink)
        monkeypatch.setattr(setup_environment.os.path, 'realpath', lambda value: str(value))

        assert _REAL_EXECUTABLE_IN_USE(path) is True
        del links['/proc/42/exe']
        assert _REAL_EXECUTABLE_IN_USE(path) is False, 'a replaced file is not the one the process runs'

    def test_linux_without_proc_cannot_tell(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        def _refuse(_path: str) -> list[str]:
            raise FileNotFoundError(2, 'No such file or directory')

        monkeypatch.setattr(setup_environment.sys, 'platform', 'linux')
        monkeypatch.setattr(setup_environment.os, 'listdir', _refuse)

        assert _REAL_EXECUTABLE_IN_USE(tmp_path / 'claude') is None

    def test_windows_compares_the_paths_the_processes_run_from(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        path = tmp_path / 'bin' / 'claude.exe'
        paths = [r'C:\Windows\explorer.exe', str(path).upper()]
        out = '\r\n'.join(value.encode('utf-8').hex().upper() for value in paths)
        calls: list[list[str]] = []

        def _run(argv: list[str], **_kwargs: object) -> subprocess.CompletedProcess[bytes]:
            calls.append(argv)
            return self._bytes(0, out.encode('ascii'))

        monkeypatch.setattr(setup_environment.sys, 'platform', 'win32')
        monkeypatch.setattr(setup_environment.subprocess, 'run', _run)
        monkeypatch.setattr(setup_environment.os.path, 'realpath', lambda value: str(value))

        assert _REAL_EXECUTABLE_IN_USE(path) is True
        assert calls[0][0] == 'powershell'
        assert _REAL_EXECUTABLE_IN_USE(tmp_path / 'bin' / 'other.exe') is False

    @pytest.mark.parametrize(
        'failure', [OSError(2, 'not found'), subprocess.TimeoutExpired('powershell', 60), 1],
        ids=['no-powershell', 'timeout', 'exit-code'],
    )
    def test_windows_listing_that_fails_cannot_tell(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, failure: BaseException | int,
    ) -> None:
        def _run(_argv: list[str], **_kwargs: object) -> subprocess.CompletedProcess[bytes]:
            if isinstance(failure, BaseException):
                raise failure
            return self._bytes(failure)

        monkeypatch.setattr(setup_environment.sys, 'platform', 'win32')
        monkeypatch.setattr(setup_environment.subprocess, 'run', _run)

        assert _REAL_EXECUTABLE_IN_USE(tmp_path / 'claude.exe') is None

    @pytest.mark.parametrize(
        ('completed', 'expected'),
        [((0, '4242\n', ''), True), ((1, '', ''), False), ((1, '', 'lsof: status error'), None), ((2, '', ''), None)],
        ids=['listed', 'not-open', 'error', 'other-exit-code'],
    )
    def test_macos_asks_lsof(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
        completed: tuple[int, str, str], expected: bool | None,
    ) -> None:
        calls: list[list[str]] = []

        def _run(argv: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
            calls.append(argv)
            return self._text(*completed)

        monkeypatch.setattr(setup_environment.sys, 'platform', 'darwin')
        monkeypatch.setattr(setup_environment.subprocess, 'run', _run)

        assert _REAL_EXECUTABLE_IN_USE(tmp_path / 'claude') is expected
        assert calls == [['lsof', '-t', '--', str(tmp_path / 'claude')]]

    def test_macos_without_lsof_cannot_tell(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        def _run(_argv: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
            raise FileNotFoundError(2, 'No such file or directory')

        monkeypatch.setattr(setup_environment.sys, 'platform', 'darwin')
        monkeypatch.setattr(setup_environment.subprocess, 'run', _run)

        assert _REAL_EXECUTABLE_IN_USE(tmp_path / 'claude') is None

    def test_other_system_cannot_tell(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(setup_environment.sys, 'platform', 'freebsd14')

        assert _REAL_EXECUTABLE_IN_USE(tmp_path / 'claude') is None

    def test_unit_tests_never_reach_the_real_listing(self, tmp_path: Path) -> None:
        with pytest.raises(pytest.fail.Exception, match='process listing'):
            setup_environment.executable_in_use(tmp_path / 'claude')
