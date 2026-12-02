"""E2E tests for reusing a release another full profile already holds, through a hard link.

A profile that runs its own Claude Code release keeps it at
``<profile>/bin/claude[.exe]``. When another full profile on the machine
already runs the release a run is to install, and that profile's file holds
exactly the bytes the release channel's manifest describes (size and
sha256), Step 1 links that file into the profile's bin directory instead of
downloading it again: both names then share one file, and the installer's
own probe finds the release and downloads nothing. A record a profile holds
for its source's file is never a candidate, a file whose bytes differ from
the release is not linked, and a link the file system refuses falls back to
the download. Every run goes through main() in an isolated home, against a
FakeReleaseChannel the setup and the confined installer child read.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from scripts import setup_environment
from tests.e2e.profile_release_support import INSTALL
from tests.e2e.profile_release_support import expected_record
from tests.e2e.profile_release_support import installer_starts
from tests.e2e.profile_release_support import output
from tests.e2e.profile_release_support import profile_config
from tests.e2e.profile_release_support import release_binary
from tests.e2e.profile_support import read_manifest
from tests.e2e.profile_support import run_main
from tests.e2e.profile_support import write_config
from tests.e2e.release_channel_support import FakeReleaseChannel
from tests.e2e.release_channel_support import StubReleases

VERSION = '2.1.900'


@pytest.fixture
def configs(tmp_path: Path) -> Path:
    """A directory for the configurations of a test, outside the isolated home."""
    directory = tmp_path / 'configs'
    directory.mkdir()
    return directory


def _full_profile(configs: Path, name: str) -> list[str]:
    """Return the arguments that install the full profile ``name`` on release 2.1.900."""
    cfg = write_config(configs, 'own.yaml', profile_config(VERSION, name=None))
    return [str(cfg), '--command-names', name, *INSTALL]


def _row(binary: Path, source: str) -> str:
    """Return the summary row of a release that Step 1 links from profile ``source``."""
    return (
        f'Claude Code: {VERSION} for this profile only (claude-code-binary: profile; hard link from profile '
        f'"{source}") -> {binary}'
    )


def _shares_one_file(first: Path, second: Path) -> bool:
    return os.path.samefile(first, second)


@pytest.mark.usefixtures('e2e_isolated_home')
class TestHardLinkReuse:
    """A second full profile on a release the first already holds links the first's file."""

    def test_second_profile_links_the_release_of_the_first(
        self, e2e_isolated_home: dict[str, Path], setup_release_channel: FakeReleaseChannel,
        stub_releases: StubReleases, installer_record: Path, configs: Path, capsys: pytest.CaptureFixture[str],
    ) -> None:
        """One download serves both profiles: the second's name is a hard link to the first's file."""
        claude_dir = e2e_isolated_home['claude_dir']
        setup_release_channel.add_release(VERSION, stub_releases.payload(VERSION))
        assert run_main(_full_profile(configs, 'first')) == 0
        capsys.readouterr()

        assert run_main(_full_profile(configs, 'second')) == 0

        first, second = release_binary(claude_dir, 'first'), release_binary(claude_dir, 'second')
        printed = output(capsys)
        assert _row(second, 'first') in printed
        assert setup_release_channel.binary_downloads() == [VERSION], 'the second profile downloaded nothing'
        assert _shares_one_file(first, second)
        assert second.stat().st_nlink == 2
        assert setup_environment.release_file_identity(first) == setup_environment.release_file_identity(second)
        assert second.read_bytes() == stub_releases.payload(VERSION)
        assert len(installer_starts(installer_record)) == 2, 'the installer still prepares the machine'
        assert read_manifest(claude_dir / 'second')['claude_code_binary'] == expected_record(
            VERSION, VERSION, second, 'second',
        )
        assert read_manifest(claude_dir / 'first')['claude_code_binary'] == expected_record(
            VERSION, VERSION, first, 'first',
        ), "the link leaves the first profile's recorded identity true"

    def test_moving_one_profile_to_another_release_leaves_the_other_one_on_its_own(
        self, e2e_isolated_home: dict[str, Path], setup_release_channel: FakeReleaseChannel,
        stub_releases: StubReleases, configs: Path,
    ) -> None:
        """The next release replaces the second profile's name, never the file the first profile still runs."""
        claude_dir = e2e_isolated_home['claude_dir']
        for version in (VERSION, '2.1.901'):
            setup_release_channel.add_release(version, stub_releases.payload(version))
        setup_release_channel.latest = VERSION
        cfg = write_config(configs, 'own.yaml', profile_config('latest', name=None))
        assert run_main([str(cfg), '--command-names', 'first', *INSTALL]) == 0
        assert run_main([str(cfg), '--command-names', 'second', *INSTALL]) == 0
        first, second = release_binary(claude_dir, 'first'), release_binary(claude_dir, 'second')
        assert _shares_one_file(first, second)
        setup_release_channel.latest = '2.1.901'

        assert run_main([str(cfg), '--command-names', 'second', *INSTALL]) == 0

        assert second.read_bytes() == stub_releases.payload('2.1.901')
        assert first.read_bytes() == stub_releases.payload(VERSION)
        assert first.stat().st_nlink == 1
        assert read_manifest(claude_dir / 'first')['claude_code_binary'] == expected_record(
            VERSION, 'latest', first, 'first',
        ), "dropping the second name leaves the first profile's recorded identity true"
        assert setup_release_channel.binary_downloads() == [VERSION, '2.1.901']

    def test_refused_link_falls_back_to_a_download(
        self, e2e_isolated_home: dict[str, Path], setup_release_channel: FakeReleaseChannel,
        stub_releases: StubReleases, configs: Path, monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        """A file system that refuses the link (another volume, no hard links) gets the release downloaded."""
        claude_dir = e2e_isolated_home['claude_dir']
        setup_release_channel.add_release(VERSION, stub_releases.payload(VERSION))
        assert run_main(_full_profile(configs, 'first')) == 0
        capsys.readouterr()

        def _refuse(*_paths: object) -> None:
            raise OSError(18, 'Invalid cross-device link')

        monkeypatch.setattr(os, 'link', _refuse)

        assert run_main(_full_profile(configs, 'second')) == 0

        first, second = release_binary(claude_dir, 'first'), release_binary(claude_dir, 'second')
        printed = output(capsys)
        assert _row(second, 'first') in printed
        assert 'downloading it instead' in printed
        assert setup_release_channel.binary_downloads() == [VERSION, VERSION]
        assert not _shares_one_file(first, second)
        assert first.stat().st_nlink == 1
        assert second.read_bytes() == stub_releases.payload(VERSION)
        assert sorted(path.name for path in second.parent.iterdir()) == [second.name], 'no staged name is left'

    def test_file_whose_bytes_differ_from_the_release_is_not_linked(
        self, e2e_isolated_home: dict[str, Path], setup_release_channel: FakeReleaseChannel,
        stub_releases: StubReleases, configs: Path, capsys: pytest.CaptureFixture[str],
    ) -> None:
        """A candidate of the right size but other bytes than the manifest's sha256 is downloaded over."""
        claude_dir = e2e_isolated_home['claude_dir']
        payload = stub_releases.payload(VERSION)
        setup_release_channel.add_release(VERSION, payload)
        assert run_main(_full_profile(configs, 'first')) == 0
        first = release_binary(claude_dir, 'first')
        changed = bytearray(first.read_bytes())
        changed[-1] ^= 0xFF
        first.write_bytes(bytes(changed))
        capsys.readouterr()

        assert run_main(_full_profile(configs, 'second')) == 0

        second = release_binary(claude_dir, 'second')
        printed = output(capsys)
        assert 'hard link from profile' not in printed
        assert (
            f'Claude Code: {VERSION} for this profile only (claude-code-binary: profile; download '
            f'{setup_environment.format_release_size(len(payload))}) -> {second}'
        ) in printed
        assert setup_release_channel.binary_downloads() == [VERSION, VERSION]
        assert not _shares_one_file(first, second)
        assert second.read_bytes() == payload

    def test_record_of_a_source_file_is_never_a_candidate(
        self, e2e_isolated_home: dict[str, Path], setup_release_channel: FakeReleaseChannel,
        stub_releases: StubReleases, configs: Path, capsys: pytest.CaptureFixture[str],
    ) -> None:
        """A dependent records its source's file; the link names the profile that owns it, never the dependent."""
        claude_dir = e2e_isolated_home['claude_dir']
        setup_release_channel.add_release(VERSION, stub_releases.payload(VERSION))
        source_args = _full_profile(configs, 'zeta')
        assert run_main(source_args) == 0
        dependent = [source_args[0], '--command-names', 'alpha', '--link-dirs', 'all', '--link-from', 'zeta', *INSTALL]
        assert run_main(dependent) == 0
        assert read_manifest(claude_dir / 'alpha')['claude_code_binary']['owner'] == 'zeta'
        capsys.readouterr()

        assert run_main(_full_profile(configs, 'mid')) == 0

        printed = output(capsys)
        mid = release_binary(claude_dir, 'mid')
        assert _row(mid, 'zeta') in printed
        assert 'hard link from profile "alpha"' not in printed
        assert _shares_one_file(release_binary(claude_dir, 'zeta'), mid)
        assert setup_release_channel.binary_downloads() == [VERSION]
