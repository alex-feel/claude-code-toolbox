"""Unit tests for reusing a release another full profile holds through a hard link, and for the release identity.

A release file's identity is its device, file ID, size and modification
time, which a hard link made or removed elsewhere leaves as it is. A run
that installs a release another full profile already holds finds that
profile's file through the installed manifests, verifies its bytes against
the release channel's manifest, and Step 1 links it into the profile's bin
directory before the installer runs, falling back to the download when the
link cannot be made.
"""

from __future__ import annotations

import hashlib
import json
import os
import sys
from pathlib import Path
from typing import Any

import pytest

from scripts import setup_environment
from scripts.setup_environment import ProfileRelease
from scripts.setup_environment import ProfileReleasePlan
from scripts.setup_environment import ReleaseLink

PAYLOAD = b'release 2.1.900 bytes'
VERSION = '2.1.900'
# tests/conftest.py replaces the profile listing for every unit test, because
# it reads the real ~/.claude; these tests list profiles under tmp_path
_REAL_INSTALLED_PROFILES = setup_environment.installed_profiles


@pytest.fixture(autouse=True)
def _list_profiles_for_real(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(setup_environment, 'installed_profiles', _REAL_INSTALLED_PROFILES)


def _release(payload: bytes = PAYLOAD, version: str = VERSION) -> ProfileRelease:
    return ProfileRelease(version, len(payload), hashlib.sha256(payload).hexdigest())


def _install_profile(
    home: Path, name: str, *, payload: bytes | None = PAYLOAD, version: str = VERSION, owner: str | None = None,
    record: object = None,
) -> Path:
    """Write the manifest of an isolated profile that runs its own release, and its release file."""
    directory = home / '.claude' / name
    binary = directory / 'bin' / 'claude'
    binary.parent.mkdir(parents=True)
    if payload is not None:
        binary.write_bytes(payload)
    if record is None:
        record = {
            'version': version, 'requested': version, 'path': str(binary), 'owner': owner or name, 'identity': 'id',
        }
    manifest = {'name': name, 'claude_code_version': None, 'claude_code_binary': record}
    (directory / 'manifest.json').write_text(json.dumps(manifest), encoding='utf-8')
    return binary


def _linux_shaped(status: os.stat_result, *, ctime_ns: int) -> os.stat_result:
    """Return the stat result a Linux file system reports: no birth time, the given change time."""
    return os.stat_result(tuple(status)[:10], {'st_mtime_ns': status.st_mtime_ns, 'st_ctime_ns': ctime_ns})


class TestReleaseFileIdentity:
    """A release file keeps its identity while hard links to it come and go."""

    def test_change_time_does_not_count(self, tmp_path: Path) -> None:
        """Where no birth time exists, a link that moves the change time leaves the release identity alone."""
        path = tmp_path / 'claude'
        path.write_bytes(PAYLOAD)
        status = os.lstat(path)
        before = _linux_shaped(status, ctime_ns=1_000)
        after = _linux_shaped(status, ctime_ns=2_000)

        assert setup_environment._stat_identity(before) != setup_environment._stat_identity(after)
        assert setup_environment._release_stat_identity(before) == setup_environment._release_stat_identity(after)

    @pytest.mark.parametrize('field', ['st_ino', 'st_size', 'st_mtime_ns'])
    def test_another_file_has_another_identity(self, tmp_path: Path, field: str) -> None:
        """A replaced file (new file ID), a resized one or one written again (new modification time) differs."""
        path = tmp_path / 'claude'
        path.write_bytes(PAYLOAD)
        status = _linux_shaped(os.lstat(path), ctime_ns=1_000)
        values = list(status)
        names = {'st_ino': 1, 'st_size': 6}
        extra = {'st_mtime_ns': status.st_mtime_ns, 'st_ctime_ns': 1_000}
        if field in names:
            values[names[field]] += 1
        else:
            extra['st_mtime_ns'] += 1
        other = os.stat_result(tuple(values), extra)

        assert setup_environment._release_stat_identity(status) != setup_environment._release_stat_identity(other)

    def test_both_names_of_a_linked_file_share_the_identity_the_first_had(self, tmp_path: Path) -> None:
        first = tmp_path / 'first'
        first.write_bytes(PAYLOAD)
        before = setup_environment.release_file_identity(first)
        os.link(first, tmp_path / 'second')

        assert setup_environment.release_file_identity(first) == before
        assert setup_environment.release_file_identity(tmp_path / 'second') == before

    def test_missing_file_has_none(self, tmp_path: Path) -> None:
        assert setup_environment.release_file_identity(tmp_path / 'absent') is None


class TestFindReleaseToLink:
    """The candidates are the files of other full profiles whose bytes are the release's."""

    def test_full_profile_on_the_release_is_found(self, tmp_path: Path) -> None:
        binary = _install_profile(tmp_path, 'first')

        link = setup_environment.find_release_to_link(_release(), home_dir=tmp_path, profile_name='second')

        assert link == ReleaseLink('first', binary, setup_environment.release_file_identity(binary) or '')

    def test_first_candidate_in_profile_order_wins(self, tmp_path: Path) -> None:
        _install_profile(tmp_path, 'zeta')
        binary = _install_profile(tmp_path, 'beta')

        link = setup_environment.find_release_to_link(_release(), home_dir=tmp_path, profile_name='second')

        assert link is not None
        assert link.profile == 'beta'
        assert link.path == binary

    @pytest.mark.parametrize(
        ('kwargs', 'reason'),
        [
            ({'version': '2.1.901'}, 'another release'),
            ({'payload': PAYLOAD + b'+'}, 'another size'),
            ({'payload': PAYLOAD[:-1] + b'X'}, 'other bytes of the same size'),
            ({'payload': None}, 'no file'),
            ({'owner': 'source'}, 'a record of a source file'),
            ({'record': {'version': VERSION}}, 'a record in another shape'),
        ],
        ids=['version', 'size', 'sha256', 'missing', 'dependent', 'malformed'],
    )
    def test_profile_that_is_no_candidate_is_skipped(self, tmp_path: Path, kwargs: dict[str, Any], reason: str) -> None:
        _install_profile(tmp_path, 'first', **kwargs)

        assert setup_environment.find_release_to_link(_release(), home_dir=tmp_path, profile_name='second') is None, (
            reason
        )

    def test_unreadable_manifest_and_machine_profiles_are_skipped(self, tmp_path: Path) -> None:
        broken = tmp_path / '.claude' / 'broken'
        broken.mkdir(parents=True)
        (broken / 'manifest.json').write_text('{not json', encoding='utf-8')
        machine = tmp_path / '.claude' / 'machine'
        machine.mkdir()
        (machine / 'manifest.json').write_text(json.dumps({'name': 'machine', 'claude_code_binary': None}), encoding='utf-8')

        assert setup_environment.find_release_to_link(_release(), home_dir=tmp_path, profile_name='second') is None

    def test_own_profile_is_no_candidate(self, tmp_path: Path) -> None:
        _install_profile(tmp_path, 'own')

        assert setup_environment.find_release_to_link(_release(), home_dir=tmp_path, profile_name='own') is None


class TestLinkReleaseFile:
    """The link lands under a staged name first and then takes the release file's name."""

    def test_link_creates_the_bin_directory(self, tmp_path: Path) -> None:
        source = tmp_path / 'source'
        source.write_bytes(PAYLOAD)
        target = tmp_path / 'profile' / 'bin' / 'claude'

        setup_environment.link_release_file(source, target)

        assert os.path.samefile(source, target)
        assert sorted(path.name for path in target.parent.iterdir()) == ['claude']

    def test_link_replaces_an_older_release(self, tmp_path: Path) -> None:
        source = tmp_path / 'source'
        source.write_bytes(PAYLOAD)
        target = tmp_path / 'bin' / 'claude'
        target.parent.mkdir()
        target.write_bytes(b'older release')

        setup_environment.link_release_file(source, target)

        assert os.path.samefile(source, target)
        assert sorted(path.name for path in target.parent.iterdir()) == ['claude']

    def test_refused_link_raises_and_leaves_the_target(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        source = tmp_path / 'source'
        source.write_bytes(PAYLOAD)
        target = tmp_path / 'bin' / 'claude'
        target.parent.mkdir()
        target.write_bytes(b'older release')

        def _refuse(*_paths: object) -> None:
            raise OSError(18, 'Invalid cross-device link')

        monkeypatch.setattr(setup_environment.os, 'link', _refuse)

        with pytest.raises(OSError, match='cross-device'):
            setup_environment.link_release_file(source, target)

        assert target.read_bytes() == b'older release'
        assert sorted(path.name for path in target.parent.iterdir()) == ['claude']

    def test_failed_replace_removes_the_staged_name(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        source = tmp_path / 'source'
        source.write_bytes(PAYLOAD)
        target = tmp_path / 'bin' / 'claude'

        def _fail(*_paths: object) -> None:
            raise OSError(5, 'replace failed')

        monkeypatch.setattr(setup_environment.os, 'replace', _fail)

        with pytest.raises(OSError, match='replace failed'):
            setup_environment.link_release_file(source, target)

        assert list(target.parent.iterdir()) == []
        assert source.stat().st_nlink == 1

    def test_running_file_is_renamed_aside_on_windows(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """Windows refuses to replace a file a process runs from; the file moves aside and the link takes the name."""
        source = tmp_path / 'source'
        source.write_bytes(PAYLOAD)
        target = tmp_path / 'bin' / 'claude.exe'
        target.parent.mkdir()
        target.write_bytes(b'running release')
        real_replace = os.replace
        refusals: list[str] = []

        def _replace(src: str | Path, dst: str | Path) -> None:
            if Path(dst) == target and target.exists() and target.read_bytes() == b'running release':
                refusals.append(Path(src).name)
                raise PermissionError(13, 'The process cannot access the file')
            real_replace(src, dst)

        monkeypatch.setattr(setup_environment.os, 'replace', _replace)
        monkeypatch.setattr(setup_environment.sys, 'platform', 'win32')

        setup_environment.link_release_file(source, target)

        assert len(refusals) == 1
        assert os.path.samefile(source, target)
        assert (target.parent / 'claude.exe.old').read_bytes() == b'running release'

    @pytest.mark.skipif(sys.platform == 'win32', reason='the rename-aside branch is the Windows one')
    def test_permission_refusal_elsewhere_is_raised(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        source = tmp_path / 'source'
        source.write_bytes(PAYLOAD)
        target = tmp_path / 'bin' / 'claude'

        def _refuse(*_paths: object) -> None:
            raise PermissionError(13, 'Permission denied')

        monkeypatch.setattr(setup_environment.os, 'replace', _refuse)

        with pytest.raises(PermissionError):
            setup_environment.link_release_file(source, target)

        assert list(target.parent.iterdir()) == []


def _plan(binary: Path, link: ReleaseLink | None) -> ProfileReleasePlan:
    return ProfileReleasePlan(binary, VERSION, latest=False, installed=None, download=_release(), link=link)


class TestStepOneLinks:
    """Step 1 links the planned release before the installer runs, and downloads when the link fails."""

    def test_summary_names_the_profile_the_release_is_linked_from(self, tmp_path: Path) -> None:
        source = _install_profile(tmp_path, 'first')
        binary = tmp_path / 'own' / 'bin' / 'claude'
        link = ReleaseLink('first', source, 'id')

        assert _plan(binary, link).summary_line() == (
            f'Claude Code: {VERSION} for this profile only (claude-code-binary: profile; hard link from profile '
            f'"first") -> {binary}'
        )

    def test_linked_release_is_in_place_when_the_installer_runs(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        source = _install_profile(tmp_path, 'first')
        binary = tmp_path / 'own' / 'bin' / 'claude'
        seen: list[bool] = []

        def _install(*_args: object, **_kwargs: object) -> bool:
            seen.append(binary.is_file() and os.path.samefile(source, binary))
            return True

        monkeypatch.setattr(setup_environment, 'install_claude', _install)
        link = ReleaseLink('first', source, setup_environment.release_file_identity(source) or '')

        record, failure = setup_environment.install_profile_release(
            _plan(binary, link), profile_name='own', requested=VERSION,
        )

        assert seen == [True]
        assert failure is None
        assert record.identity == setup_environment.release_file_identity(source)

    @pytest.mark.parametrize('cause', ['refused', 'changed'])
    def test_link_that_cannot_be_made_leaves_the_download_to_the_installer(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], cause: str,
    ) -> None:
        source = _install_profile(tmp_path, 'first')
        binary = tmp_path / 'own' / 'bin' / 'claude'
        identity = setup_environment.release_file_identity(source) or ''
        if cause == 'refused':
            def _refuse(*_paths: object) -> None:
                raise OSError(18, 'Invalid cross-device link')

            monkeypatch.setattr(setup_environment.os, 'link', _refuse)
        else:
            identity = 'changed since the summary'
        seen: list[bool] = []

        def _install(*_args: object, **_kwargs: object) -> bool:
            seen.append(binary.exists())
            binary.parent.mkdir(parents=True, exist_ok=True)
            binary.write_bytes(PAYLOAD)
            return True

        monkeypatch.setattr(setup_environment, 'install_claude', _install)

        _record, failure = setup_environment.install_profile_release(
            _plan(binary, ReleaseLink('first', source, identity)), profile_name='own', requested=VERSION,
        )

        assert seen == [False]
        assert failure is None
        assert not os.path.samefile(source, binary)
        assert 'downloading it instead' in capsys.readouterr().out

    def test_installer_failure_after_the_link_keeps_the_linked_release(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """The profile holds the planned release through the link, so only the installer is named as failing."""
        source = _install_profile(tmp_path, 'first')
        binary = tmp_path / 'own' / 'bin' / 'claude'
        monkeypatch.setattr(setup_environment, 'install_claude', lambda *_a, **_k: False)
        monkeypatch.setattr(setup_environment, 'probe_profile_release', lambda _binary: VERSION)
        link = ReleaseLink('first', source, setup_environment.release_file_identity(source) or '')

        record, failure = setup_environment.install_profile_release(
            _plan(binary, link), profile_name='own', requested=VERSION,
        )

        assert failure == f'The Claude Code installer failed for profile "own", which keeps running {VERSION}'
        assert record.version == VERSION
