"""E2E tests for the Claude Code release file a profile no longer runs, a leftover of its earlier runs.

A profile that ran a release of its own (``claude-code-binary: profile``)
kept it at ``<profile>/bin/claude[.exe]``. Once its configuration runs the
machine binary, or another configuration takes the profile over, nothing
runs that file any more: every run lists it with the other leftovers, and a
run given ``--remove-leftovers`` (or an accepted ``--switch-config``) removes
it in Step 23 with the copies a replace moved aside beside it and the bin
directory it leaves empty. The file stays while a running process executes
it or a copy moved aside from it, and while another profile's manifest
records it, as a profile that links content from this one does until its
refresh. Every run goes through main() in an isolated home.

A stub release on Windows is a native executable, so a process started from
it is what the setup's process listing finds. Elsewhere a stub release is a
shell script that hands over to the test interpreter, which leaves no
process running from the file itself; the tests that need one copy a
native program over the profile's file (tests/e2e/release_process_support.py)
and record that file's identity in the manifest, as the setup records the
release it installed. Two full profiles on one release share it through a
hard link, and a session started from one profile's name holds that name
only.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from scripts import setup_environment
from tests.e2e.profile_release_support import INSTALL
from tests.e2e.profile_release_support import output
from tests.e2e.profile_release_support import profile_config
from tests.e2e.profile_release_support import release_binary
from tests.e2e.profile_support import read_manifest
from tests.e2e.profile_support import run_main
from tests.e2e.profile_support import write_child_runner
from tests.e2e.profile_support import write_config
from tests.e2e.release_channel_support import FakeReleaseChannel
from tests.e2e.release_channel_support import StubReleases
from tests.e2e.release_process_support import make_native
from tests.e2e.release_process_support import running
from tests.e2e.validators import validate_manifest

VERSION = '2.1.900'
SKIP = ['--skip-install', *INSTALL]
FLAG = '--remove-leftovers'
HEADING = 'Leftovers of earlier runs (this configuration no longer installs them):'
IN_USE = 'in use by a running session'
UNTIL_REFRESHED = 'until that profile is refreshed; a later run with --remove-leftovers removes it'


@pytest.fixture
def configs(tmp_path: Path) -> Path:
    """A directory for the configurations of a test, outside the isolated home."""
    directory = tmp_path / 'configs'
    directory.mkdir()
    return directory


def _machine_config(name: str = 'own') -> dict[str, Any]:
    """The configuration of the profile ``name`` once it runs the machine binary."""
    return {'name': 'Own Release', 'command-names': [name], 'claude-code-binary': 'machine'}


def _install_own(claude_dir: Path, stub_releases: StubReleases, configs: Path, name: str = 'own') -> tuple[Path, Path]:
    """Install the profile ``name`` on its own release 2.1.900 and return its configuration and release file."""
    binary = stub_releases.write(release_binary(claude_dir, name), VERSION)
    cfg = write_config(configs, f'{name}.yaml', profile_config(VERSION, name=name))
    assert run_main([str(cfg), *SKIP]) == 0
    return cfg, binary


def _label(binary: Path) -> str:
    return f'Claude Code release {VERSION}: {binary}'


def _row(marker: str, binary: Path) -> str:
    return f'  [{marker}] {_label(binary)}'


def _block(printed: str) -> list[str]:
    """The rows and notes of the installation summary's leftovers block."""
    assert HEADING in printed, printed
    return printed.split(HEADING)[1].split('\n', 1)[1].split('\n\n')[0].strip('\n').split('\n')


def _text(captured: tuple[str, str]) -> str:
    """Everything a run and the runs it started printed (capfd's out and err), with Windows line endings normalized."""
    out, err = captured
    return (out + err).replace('\r\n', '\n')


def _record(binary: Path) -> dict[str, str]:
    """The leftovers item the manifest records for the release file."""
    identity = setup_environment.release_file_identity(binary)
    assert identity is not None, f'{binary} does not exist'
    return {'kind': 'claude-code-binary', 'path': str(binary), 'version': VERSION, 'identity': identity}


def _set_release_identity(profile_dir: Path, binary: Path) -> None:
    """Record the release file's identity in the profile's manifest, as the setup records a release it installed."""
    path = profile_dir / 'manifest.json'
    manifest: dict[str, Any] = json.loads(path.read_text(encoding='utf-8'))
    manifest['claude_code_binary']['identity'] = setup_environment.release_file_identity(binary)
    path.write_text(json.dumps(manifest, indent=2), encoding='utf-8')


@pytest.mark.usefixtures('e2e_isolated_home')
class TestBinaryLeftover:
    """The release file a converted profile no longer runs is listed, carried and removed on request."""

    def test_conversion_lists_the_release_and_keeps_it(
        self, e2e_isolated_home: dict[str, Path], stub_releases: StubReleases, configs: Path,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        """A profile that turns to the machine binary lists its release file and leaves it in place."""
        claude_dir = e2e_isolated_home['claude_dir']
        cfg, binary = _install_own(claude_dir, stub_releases, configs)
        write_config(configs, cfg.name, _machine_config())
        capsys.readouterr()

        assert run_main(['--profile', 'own', *SKIP, '--dry-run']) == 0
        dry = _block(output(capsys))
        assert run_main(['--profile', 'own', *SKIP]) == 0

        printed = output(capsys)
        expected = [_row('leftover', binary), '  They stay in place.', f'  {setup_environment.LEFTOVERS_FLAG_FOOTER}']
        assert _block(printed) == expected
        assert dry == expected, '--dry-run lists the same leftover'
        assert '   * Leftovers left in place (1; --remove-leftovers removes them):' in printed
        assert f'       - {_label(binary)}' in printed
        assert binary.is_file()
        manifest = read_manifest(claude_dir / 'own')
        assert manifest['claude_code_binary'] is None
        assert manifest['leftovers']['items'] == [_record(binary)]
        assert not validate_manifest(claude_dir / 'own' / 'manifest.json', _machine_config())

        assert run_main(['--profile', 'own', *SKIP]) == 0

        assert _block(output(capsys)) == expected, 'the carried release is listed again'
        assert read_manifest(claude_dir / 'own')['leftovers']['items'] == [_record(binary)]

    @pytest.mark.parametrize('other_file', [False, True], ids=['empty-bin', 'bin-with-another-file'])
    def test_remove_leftovers_removes_the_release_its_moved_aside_copies_and_the_emptied_bin(
        self, e2e_isolated_home: dict[str, Path], stub_releases: StubReleases, configs: Path,
        capsys: pytest.CaptureFixture[str], other_file: bool,
    ) -> None:
        """The flag removes the file and the copies a replace left beside it; a bin holding more stays."""
        claude_dir = e2e_isolated_home['claude_dir']
        cfg, binary = _install_own(claude_dir, stub_releases, configs)
        moved_aside = [binary.with_name(f'{binary.name}.old'), binary.with_name(f'{binary.name}.old.1')]
        for path in moved_aside:
            path.write_bytes(b'a release a replace moved aside')
        notes = binary.with_name('notes.txt')
        if other_file:
            notes.write_text('mine\n', encoding='utf-8')
        write_config(configs, cfg.name, _machine_config())
        capsys.readouterr()

        assert run_main(['--profile', 'own', *SKIP, FLAG]) == 0

        printed = output(capsys)
        assert _block(printed) == [
            _row('remove', binary),
            '  Step 23 removes each item marked [remove] only while it still holds what the setup wrote.',
        ]
        assert '   * Leftovers removed (1):' in printed
        assert not binary.exists()
        assert [path for path in moved_aside if path.exists()] == []
        if other_file:
            assert sorted(path.name for path in binary.parent.iterdir()) == ['notes.txt']
        else:
            assert not binary.parent.exists(), 'the emptied bin directory is removed'
        leftovers = read_manifest(claude_dir / 'own')['leftovers']
        assert leftovers['removed'] == [_label(binary)]
        assert leftovers['items'] == []

    def test_accepted_switch_removes_the_release(
        self, e2e_isolated_home: dict[str, Path], stub_releases: StubReleases, configs: Path,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        """Another configuration taking the profile over to the machine binary removes the release with the switch."""
        claude_dir = e2e_isolated_home['claude_dir']
        _cfg, binary = _install_own(claude_dir, stub_releases, configs)
        other = write_config(configs, 'machine.yaml', _machine_config())
        capsys.readouterr()

        assert run_main([str(other), *SKIP, '--dry-run', '--switch-config']) == 0
        assert _row('would be removed in Step 23', binary) in output(capsys)
        assert binary.is_file()

        assert run_main([str(other), *SKIP, '--switch-config']) == 0

        printed = output(capsys)
        assert 'The previous configuration leaves behind:' in printed
        assert f'  {_row("remove", binary)}' in printed
        assert not binary.exists()
        assert not binary.parent.exists()

    def test_profile_that_turns_to_its_source_release_removes_its_own(
        self, e2e_isolated_home: dict[str, Path], stub_releases: StubReleases, configs: Path,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        """A full profile that starts linking content from a source runs the source's release: its own file goes."""
        claude_dir = e2e_isolated_home['claude_dir']
        source = stub_releases.write(release_binary(claude_dir, 'src'), VERSION)
        own = stub_releases.write(release_binary(claude_dir, 'own'), VERSION)
        cfg = write_config(configs, 'own.yaml', profile_config(VERSION, name=None))
        for name in ('src', 'own'):
            assert run_main([str(cfg), '--command-names', name, *SKIP]) == 0
        capsys.readouterr()

        assert run_main([str(cfg), '--command-names', 'own', '--link-dirs', 'all', '--link-from', 'src', *SKIP, FLAG]) == 0

        assert _row('remove', own) in _block(output(capsys))
        assert not own.parent.exists()
        assert source.is_file()
        assert read_manifest(claude_dir / 'own')['claude_code_binary']['path'] == str(source)

    def test_running_the_release_again_takes_it_back(
        self, e2e_isolated_home: dict[str, Path], stub_releases: StubReleases, configs: Path,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        """A configuration that runs the profile's own release again installs the same file: it is no leftover."""
        claude_dir = e2e_isolated_home['claude_dir']
        cfg, binary = _install_own(claude_dir, stub_releases, configs)
        write_config(configs, cfg.name, _machine_config())
        assert run_main(['--profile', 'own', *SKIP]) == 0
        assert read_manifest(claude_dir / 'own')['leftovers']['items'] == [_record(binary)]
        write_config(configs, cfg.name, profile_config(VERSION, name='own'))
        capsys.readouterr()

        assert run_main(['--profile', 'own', *SKIP, FLAG]) == 0

        printed = output(capsys)
        assert HEADING not in printed
        assert binary.is_file()
        manifest = read_manifest(claude_dir / 'own')
        assert manifest['leftovers']['items'] == []
        assert manifest['claude_code_binary']['path'] == str(binary)

    def test_scheduled_run_lists_the_release_and_keeps_it(
        self, e2e_isolated_home: dict[str, Path], stub_releases: StubReleases, configs: Path, tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """A scheduled run only lists leftovers, the release file included, whatever its environment sets."""
        claude_dir = e2e_isolated_home['claude_dir']
        binary = stub_releases.write(release_binary(claude_dir, 'own'), VERSION)
        job = {'auto-update': {'time': '03:30'}}
        cfg = write_config(configs, 'own.yaml', profile_config(VERSION, name='own', **job))
        assert run_main([str(cfg), *SKIP]) == 0
        write_config(configs, cfg.name, {**_machine_config(), **job})
        monkeypatch.setenv('CLAUDE_CODE_TOOLBOX_REMOVE_LEFTOVERS', '1')
        runner = write_child_runner(tmp_path, monkeypatch)

        child = subprocess.run(
            [sys.executable, str(runner), '--profile', 'own', *SKIP, '--scheduled-run'],
            capture_output=True, text=True, check=False, env=dict(os.environ),
        )

        assert child.returncode == 0, child.stdout + child.stderr
        assert binary.is_file()
        assert read_manifest(claude_dir / 'own')['leftovers']['items'] == [_record(binary)]


@pytest.mark.usefixtures('e2e_isolated_home')
class TestInUse:
    """A release file a running process executes stays until the process ends."""

    def test_running_session_keeps_the_release_until_it_ends(
        self, e2e_isolated_home: dict[str, Path], stub_releases: StubReleases, configs: Path, tmp_path: Path,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        """The flagged run keeps the file a process runs from, exits 0, and the next flagged run removes it."""
        claude_dir = e2e_isolated_home['claude_dir']
        cfg, binary = _install_own(claude_dir, stub_releases, configs)
        make_native(binary)
        _set_release_identity(claude_dir / 'own', binary)
        write_config(configs, cfg.name, _machine_config())
        capsys.readouterr()

        with running(binary, tmp_path):
            assert run_main(['--profile', 'own', *SKIP, FLAG]) == 0
            printed = output(capsys)

        assert _row(f'kept: {IN_USE}', binary) in _block(printed)
        assert binary.is_file()
        leftovers = read_manifest(claude_dir / 'own')['leftovers']
        assert leftovers['items'] == [_record(binary)]
        assert leftovers['kept'] == [{'label': _label(binary), 'reason': f'kept: {IN_USE}'}]
        assert leftovers['failed'] == []

        assert run_main(['--profile', 'own', *SKIP, FLAG]) == 0

        assert _row('remove', binary) in _block(output(capsys))
        assert not binary.exists()

    def test_process_listing_that_fails_keeps_the_release(
        self, e2e_isolated_home: dict[str, Path], stub_releases: StubReleases, configs: Path,
        monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
    ) -> None:
        """When the running processes cannot be listed, nothing tells the file is free: it stays."""
        claude_dir = e2e_isolated_home['claude_dir']
        cfg, binary = _install_own(claude_dir, stub_releases, configs)
        write_config(configs, cfg.name, _machine_config())
        monkeypatch.setattr(setup_environment, 'executable_in_use', lambda _path: None, raising=False)
        capsys.readouterr()

        assert run_main(['--profile', 'own', *SKIP, FLAG]) == 0

        assert _row('cannot check: the running processes cannot be listed', binary) in _block(output(capsys))
        assert binary.is_file()

    @pytest.mark.skipif(sys.platform != 'win32', reason='only Windows moves a replaced running release aside')
    def test_session_of_a_replaced_release_keeps_the_release_until_it_ends(
        self, e2e_isolated_home: dict[str, Path], setup_release_channel: FakeReleaseChannel,
        stub_releases: StubReleases, configs: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str],
    ) -> None:
        """A session of the release a newer one replaced runs from the copy moved aside: the release stays with it."""
        claude_dir = e2e_isolated_home['claude_dir']
        for version in (VERSION, '2.1.901'):
            setup_release_channel.add_release(version, stub_releases.payload(version))
        cfg = write_config(configs, 'own.yaml', profile_config(VERSION, name='own'))
        assert run_main([str(cfg), *INSTALL]) == 0
        binary = release_binary(claude_dir, 'own')

        with running(binary, tmp_path):
            write_config(configs, cfg.name, profile_config('2.1.901', name='own'))
            assert run_main(['--profile', 'own', *INSTALL]) == 0
            assert sorted(binary.parent.glob(f'{binary.name}.old*')), 'the replace moved the running release aside'
            write_config(configs, cfg.name, _machine_config())
            capsys.readouterr()
            assert run_main(['--profile', 'own', *SKIP, FLAG]) == 0
            kept = _block(output(capsys))

        assert f'  [kept: {IN_USE}] Claude Code release 2.1.901: {binary}' in kept
        assert binary.is_file()

        assert run_main(['--profile', 'own', *SKIP, FLAG]) == 0

        assert not binary.parent.exists(), 'the release, the copy moved aside and the bin directory are gone'


@pytest.mark.usefixtures('e2e_isolated_home')
class TestHeldByDependent:
    """A source keeps its release while a profile that links content from it still runs it."""

    def test_source_keeps_its_release_until_its_dependent_is_refreshed(
        self, e2e_isolated_home: dict[str, Path], stub_releases: StubReleases, configs: Path, tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str],
    ) -> None:
        """The first flagged run keeps the file the dependent records; after Step 24 refreshed it, the next removes it."""
        claude_dir = e2e_isolated_home['claude_dir']
        cfg, binary = _install_own(claude_dir, stub_releases, configs, name='src')
        dependent = [str(cfg), '--command-names', 'dep', '--link-dirs', 'all', '--link-from', 'src', *SKIP]
        assert run_main(dependent) == 0
        assert read_manifest(claude_dir / 'dep')['claude_code_binary']['path'] == str(binary)
        write_config(configs, cfg.name, _machine_config('src'))
        runner = write_child_runner(tmp_path, monkeypatch)
        capfd.readouterr()

        assert run_main(['--profile', 'src', *SKIP, FLAG], argv0=str(runner)) == 0

        text = _text(capfd.readouterr())
        kept = f'kept: still run by profile dep {UNTIL_REFRESHED}'
        assert _row(kept, binary) in _block(text)
        assert f'   * Leftovers left in place (1):\n       - {_label(binary)} ({kept})\n' in text, (
            'the completion summary names the remedy beside the dependent that holds the release'
        )
        assert {'label': _label(binary), 'reason': kept} in read_manifest(claude_dir / 'src')['leftovers']['kept']
        assert binary.is_file()
        assert read_manifest(claude_dir / 'dep')['claude_code_binary'] is None, 'Step 24 refreshed the dependent'

        assert run_main(['--profile', 'src', *SKIP, FLAG], argv0=str(runner)) == 0

        assert _row('remove', binary) in _block(_text(capfd.readouterr()))
        assert not binary.exists()


@pytest.mark.usefixtures('e2e_isolated_home')
class TestHardLinkedLeftover:
    """Removing one profile's name of a release two profiles share leaves the other profile its file."""

    def test_removing_one_name_leaves_the_other_profile_its_file_record_and_identity(
        self, e2e_isolated_home: dict[str, Path], setup_release_channel: FakeReleaseChannel,
        stub_releases: StubReleases, configs: Path, capsys: pytest.CaptureFixture[str],
    ) -> None:
        """The second profile's name goes; the first keeps its file and identity, so its own removal still matches."""
        claude_dir = e2e_isolated_home['claude_dir']
        setup_release_channel.add_release(VERSION, stub_releases.payload(VERSION))
        cfg = write_config(configs, 'own.yaml', profile_config(VERSION, name=None))
        for name in ('first', 'second'):
            assert run_main([str(cfg), '--command-names', name, *INSTALL]) == 0
        first, second = release_binary(claude_dir, 'first'), release_binary(claude_dir, 'second')
        assert os.path.samefile(first, second)
        recorded = read_manifest(claude_dir / 'first')['claude_code_binary']
        write_config(configs, cfg.name, {'name': 'Own Release', 'claude-code-binary': 'machine'})

        assert run_main(['--profile', 'second', *SKIP, FLAG]) == 0

        assert not second.parent.exists()
        assert first.read_bytes() == stub_releases.payload(VERSION)
        assert first.stat().st_nlink == 1
        assert read_manifest(claude_dir / 'first')['claude_code_binary'] == recorded
        assert setup_environment.release_file_identity(first) == recorded['identity']
        capsys.readouterr()

        assert run_main(['--profile', 'first', *SKIP, FLAG]) == 0

        assert _row('remove', first) in _block(output(capsys)), 'the first profile still finds its release unchanged'
        assert not first.exists()

    def test_session_of_the_other_profile_leaves_the_name_it_did_not_start_from_removable(
        self, e2e_isolated_home: dict[str, Path], setup_release_channel: FakeReleaseChannel,
        stub_releases: StubReleases, configs: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str],
    ) -> None:
        """A session started from the first profile's name runs that name only: the second profile's name goes."""
        claude_dir = e2e_isolated_home['claude_dir']
        setup_release_channel.add_release(VERSION, stub_releases.payload(VERSION))
        cfg = write_config(configs, 'own.yaml', profile_config(VERSION, name=None))
        for name in ('first', 'second'):
            assert run_main([str(cfg), '--command-names', name, *INSTALL]) == 0
        first, second = release_binary(claude_dir, 'first'), release_binary(claude_dir, 'second')
        make_native(first)
        assert os.path.samefile(first, second), 'the profiles share one release file'
        for name, binary in (('first', first), ('second', second)):
            _set_release_identity(claude_dir / name, binary)
        write_config(configs, cfg.name, {'name': 'Own Release', 'claude-code-binary': 'machine'})
        capsys.readouterr()

        with running(first, tmp_path):
            assert setup_environment.executable_in_use(first) is True, 'the listing finds the session'
            assert run_main(['--profile', 'second', *SKIP, FLAG]) == 0
            printed = output(capsys)
            assert first.is_file()

        assert _block(printed) == [
            _row('remove', second),
            '  Step 23 removes each item marked [remove] only while it still holds what the setup wrote.',
        ]
        assert not second.parent.exists()
        assert first.stat().st_nlink == 1
        assert read_manifest(claude_dir / 'second')['leftovers']['removed'] == [_label(second)]
