"""E2E tests for a profile's own Claude Code release that cannot be installed.

A profile that already runs a release keeps running it when the release its
configuration asks for cannot be installed: Step 1 fails, the run goes on
with the working release, names the failure and the ``--profile NAME``
retry in its errors block, and exits 1. A first install that fails stops the
run as Step 1 always does. Every run goes through main() in an isolated home
against a FakeReleaseChannel the setup and the installer child read; the
channel's manifest describes other bytes than it serves, so the download
fails verification against the manifest.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.e2e.profile_release_support import INSTALL
from tests.e2e.profile_release_support import expected_record
from tests.e2e.profile_release_support import launcher_errors
from tests.e2e.profile_release_support import output
from tests.e2e.profile_release_support import profile_config
from tests.e2e.profile_release_support import release_binary
from tests.e2e.profile_support import read_manifest
from tests.e2e.profile_support import run_main
from tests.e2e.profile_support import write_config
from tests.e2e.release_channel_support import FakeReleaseChannel
from tests.e2e.release_channel_support import StubReleases

NOT_INSTALLED = 'Claude Code release 2.1.901 for this profile could not be installed'


@pytest.fixture
def configs(tmp_path: Path) -> Path:
    """A directory for the configurations of a test, outside the isolated home."""
    directory = tmp_path / 'configs'
    directory.mkdir()
    return directory


def _install_first(
    claude_dir: Path, channel: FakeReleaseChannel, stub_releases: StubReleases, configs: Path,
) -> Path:
    """Install release 2.1.900 into the profile own through a run, as an earlier install did."""
    channel.add_release('2.1.900', stub_releases.payload('2.1.900'))
    cfg = write_config(configs, 'own.yaml', profile_config('2.1.900'))
    assert run_main([str(cfg), *INSTALL]) == 0
    return release_binary(claude_dir)


@pytest.mark.usefixtures('e2e_isolated_home')
class TestFailedDownload:
    """A failed download keeps the working release and fails the run; a failed first install stops it."""

    def test_failed_download_beside_a_working_release_continues_on_it(
        self, e2e_isolated_home: dict[str, Path], setup_release_channel: FakeReleaseChannel,
        stub_releases: StubReleases, configs: Path, capsys: pytest.CaptureFixture[str],
    ) -> None:
        """The run finishes on the release the profile holds, lists the failure with its retry and exits 1."""
        claude_dir = e2e_isolated_home['claude_dir']
        binary = _install_first(claude_dir, setup_release_channel, stub_releases, configs)
        capsys.readouterr()
        # The manifest describes other bytes of another length, so the
        # download fails the size check of its verification
        setup_release_channel.add_release('2.1.901', stub_releases.payload('2.1.901'), advertised=b'other bytes')
        cfg = write_config(configs, 'own.yaml', profile_config('2.1.901'))

        assert run_main([str(cfg), *INSTALL]) == 1

        printed = output(capsys)
        assert 'Setup Completed with Errors' in printed
        assert 'The Claude Code installer of this profile failed:' in printed
        assert NOT_INSTALLED in printed
        assert 'retry with --profile own' in printed
        assert binary.read_bytes() == stub_releases.payload('2.1.900')
        profile_dir = claude_dir / 'own'
        assert read_manifest(profile_dir)['claude_code_binary'] == expected_record('2.1.900', '2.1.901', binary, 'own')
        assert launcher_errors(profile_dir, binary) == []

    def test_failed_first_install_stops_the_run(
        self, e2e_isolated_home: dict[str, Path], setup_release_channel: FakeReleaseChannel,
        stub_releases: StubReleases, configs: Path, capsys: pytest.CaptureFixture[str],
    ) -> None:
        """With no release to keep the run stops at Step 1: no launcher and no manifest are written."""
        setup_release_channel.add_release('2.1.900', stub_releases.payload('2.1.900'), advertised=b'other bytes')
        cfg = write_config(configs, 'own.yaml', profile_config('2.1.900'))

        assert run_main([str(cfg), *INSTALL]) == 1

        printed = output(capsys)
        assert 'Setup failed' in printed
        assert 'Claude Code 2.1.900 could not be installed for profile "own"' in printed
        profile_dir = e2e_isolated_home['claude_dir'] / 'own'
        assert not (profile_dir / 'launch.sh').exists()
        assert not (profile_dir / 'manifest.json').exists()
        assert not release_binary(e2e_isolated_home['claude_dir']).exists()
