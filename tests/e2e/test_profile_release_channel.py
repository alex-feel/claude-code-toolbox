"""E2E tests for a profile's own Claude Code release the release channel cannot answer for.

A release channel that cannot be read (anything but an answer that the
release or its build does not exist) is no reason to stop a profile that
holds a working release before the summary: the run plans the download with
an unknown size and goes on, and Step 1 either installs the release or keeps
the working one, failing the run. A release the channel answers does not
exist, or has no build for this machine, is refused before the summary, and
so is any release the channel cannot be asked about while the profile holds
none. Every run goes through main() in an isolated home against
FakeReleaseChannels the setup and the installer child read.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest

from scripts import setup_environment
from tests.e2e.fixtures.installer_child import RELEASE_URL_VARIABLE
from tests.e2e.profile_release_support import BINARY_NAME
from tests.e2e.profile_release_support import INSTALL
from tests.e2e.profile_release_support import launcher_errors
from tests.e2e.profile_release_support import output
from tests.e2e.profile_release_support import profile_config
from tests.e2e.profile_release_support import release_binary
from tests.e2e.profile_support import home_state
from tests.e2e.profile_support import run_main
from tests.e2e.profile_support import write_config
from tests.e2e.release_channel_support import FakeReleaseChannel
from tests.e2e.release_channel_support import StubReleases

DRY = ['--dry-run']
NOT_INSTALLED = 'Claude Code release 2.1.901 for this profile could not be installed'
UNKNOWN_SIZE_ROW = (
    'Claude Code: 2.1.901 for this profile only (claude-code-binary: profile; download of unknown size; '
    'the release channel could not be read) -> {binary}'
)


@pytest.fixture
def configs(tmp_path: Path) -> Path:
    """A directory for the configurations of a test, outside the isolated home."""
    directory = tmp_path / 'configs'
    directory.mkdir()
    return directory


@pytest.fixture
def unreadable_channel(monkeypatch: pytest.MonkeyPatch) -> Iterator[FakeReleaseChannel]:
    """A release channel that answers every request with HTTP 503, read by the setup before its summary."""
    channel = FakeReleaseChannel().start()
    channel.unavailable = True
    monkeypatch.setattr(setup_environment, 'CLAUDE_RELEASES_BASE_URL', channel.url)
    try:
        yield channel
    finally:
        channel.stop()


@pytest.mark.usefixtures('e2e_isolated_home')
class TestUnreadableChannel:
    """A channel that cannot be read stops no profile that holds a working release before the summary."""

    def test_step_1_installs_what_the_summary_could_not_size(
        self, e2e_isolated_home: dict[str, Path], setup_release_channel: FakeReleaseChannel,
        unreadable_channel: FakeReleaseChannel, stub_releases: StubReleases, configs: Path,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        """The setup plans a download of unknown size; the installer reads the channel and installs the release."""
        binary = stub_releases.write(release_binary(e2e_isolated_home['claude_dir']), '2.1.900')
        setup_release_channel.add_release('2.1.901', stub_releases.payload('2.1.901'))
        cfg = write_config(configs, 'own.yaml', profile_config('2.1.901'))

        assert run_main([str(cfg), *INSTALL]) == 0

        printed = output(capsys)
        assert UNKNOWN_SIZE_ROW.format(binary=binary) in printed
        assert 'Claude Code 2.1.901 could not be read from the release channel' in printed
        assert [request.path for request in unreadable_channel.requests] == ['/2.1.901/manifest.json']
        assert setup_release_channel.binary_downloads() == ['2.1.901']
        assert binary.read_bytes() == stub_releases.payload('2.1.901')

    @pytest.mark.parametrize('dry_run', [True, False], ids=['dry-run', 'run'])
    def test_channel_nobody_can_read_keeps_the_working_release(
        self, e2e_isolated_home: dict[str, Path], unreadable_channel: FakeReleaseChannel,
        stub_releases: StubReleases, configs: Path, monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str], dry_run: bool,
    ) -> None:
        """The dry run shows the plan and exits 0; the run fails Step 1, continues on 2.1.900 and exits 1."""
        monkeypatch.setenv(RELEASE_URL_VARIABLE, unreadable_channel.url)
        binary = stub_releases.write(release_binary(e2e_isolated_home['claude_dir']), '2.1.900')
        cfg = write_config(configs, 'own.yaml', profile_config('2.1.901'))

        assert run_main([str(cfg), *(DRY if dry_run else INSTALL)]) == (0 if dry_run else 1)

        printed = output(capsys)
        assert UNKNOWN_SIZE_ROW.format(binary=binary) in printed
        assert binary.read_bytes() == stub_releases.payload('2.1.900')
        if not dry_run:
            assert NOT_INSTALLED in printed
            assert 'retry with --profile own' in printed
            assert launcher_errors(e2e_isolated_home['claude_dir'] / 'own', binary) == []

    @pytest.mark.parametrize('mode', [DRY, INSTALL], ids=['dry-run', 'run'])
    def test_channel_nobody_can_read_stops_a_profile_without_a_release(
        self, e2e_isolated_home: dict[str, Path], unreadable_channel: FakeReleaseChannel, configs: Path,
        monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], mode: list[str],
    ) -> None:
        """With no release to fall back on, an unreadable channel stops the run before the summary."""
        monkeypatch.setenv(RELEASE_URL_VARIABLE, unreadable_channel.url)
        cfg = write_config(configs, 'own.yaml', profile_config('2.1.901'))
        before = home_state(e2e_isolated_home['home'])

        assert run_main([str(cfg), *mode]) == 1

        printed = output(capsys)
        assert 'Claude Code 2.1.901 could not be read from the release channel' in printed
        assert 'Installation Summary' not in printed
        assert home_state(e2e_isolated_home['home']) == before

    @pytest.mark.usefixtures('setup_release_channel')
    @pytest.mark.parametrize('mode', [DRY, INSTALL], ids=['dry-run', 'run'])
    def test_release_the_channel_does_not_hold_is_refused_beside_a_working_release(
        self, e2e_isolated_home: dict[str, Path], stub_releases: StubReleases, configs: Path,
        capsys: pytest.CaptureFixture[str], mode: list[str],
    ) -> None:
        """A release the channel answers 404 for is a configuration error, refused before the summary."""
        stub_releases.write(release_binary(e2e_isolated_home['claude_dir']), '2.1.900')
        cfg = write_config(configs, 'own.yaml', profile_config('2.1.901'))
        before = home_state(e2e_isolated_home['home'])

        assert run_main([str(cfg), *mode]) == 1

        printed = output(capsys)
        assert 'Claude Code 2.1.901 is not in the release channel' in printed
        assert 'Installation Summary' not in printed
        assert home_state(e2e_isolated_home['home']) == before

    def test_release_without_a_build_for_this_machine_is_refused_beside_a_working_release(
        self, e2e_isolated_home: dict[str, Path], setup_release_channel: FakeReleaseChannel,
        stub_releases: StubReleases, configs: Path, monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        """A release whose manifest lists no build for this machine is refused before the summary."""
        stub_releases.write(release_binary(e2e_isolated_home['claude_dir']), '2.1.900')
        setup_release_channel.add_release('2.1.901', stub_releases.payload('2.1.901'))
        monkeypatch.setattr(setup_environment, '_get_gcs_platform_path', lambda: ('nowhere-x64', BINARY_NAME))
        cfg = write_config(configs, 'own.yaml', profile_config('2.1.901'))

        assert run_main([str(cfg), *DRY]) == 1

        printed = output(capsys)
        assert 'Claude Code 2.1.901 has no build for nowhere-x64' in printed
        assert 'Installation Summary' not in printed
