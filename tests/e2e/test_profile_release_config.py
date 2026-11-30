"""E2E tests for the claude-code-binary key: its refusals, the release it resolves and its summary rows.

A configuration that declares ``claude-code-binary: profile`` gives the
isolated profile it installs a Claude Code release of its own, the release
``claude-code-version`` names (an exact X.Y.Z, or ``latest``, the release
bucket's ``latest`` pointer, which absence also means). Before any write the
run refuses a value other than ``machine`` or ``profile``, a base run, a
version of another shape, a release older than 2.1.118, and an update
control the configuration switches off in ``user-settings.env``. A run that
passes resolves the release against the release channel once, before the
summary, and probes the release the profile already holds. Every run goes
through main() in an isolated home, against a FakeReleaseChannel the setup
reads in place of the release bucket; the dry runs leave the home as it was.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import pytest
import yaml

from scripts import setup_environment
from tests.e2e.profile_support import home_state
from tests.e2e.profile_support import run_main
from tests.e2e.profile_support import write_config
from tests.e2e.release_channel_support import FakeReleaseChannel
from tests.e2e.release_channel_support import StubReleases

# A release payload whose size the summary names as 2.5 MB; a dry run never
# downloads it
RELEASE_BYTES = b'\0' * 2_500_000
RELEASE_SIZE = '2.5 MB'
BINARY_NAME = 'claude.exe' if sys.platform == 'win32' else 'claude'
DRY = ['--dry-run']
MACHINE_ROW = 'Machine Claude Code binary: left unchanged'


@pytest.fixture
def channel(release_channel: FakeReleaseChannel, monkeypatch: pytest.MonkeyPatch) -> FakeReleaseChannel:
    """The fake release channel, read by the setup in place of the release bucket."""
    monkeypatch.setattr(setup_environment, 'CLAUDE_RELEASES_BASE_URL', release_channel.url)
    return release_channel


@pytest.fixture
def configs(tmp_path: Path) -> Path:
    """A directory for the configurations of a test, outside the isolated home."""
    directory = tmp_path / 'configs'
    directory.mkdir()
    return directory


def _profile_config(version: object = '2.1.900', **extra: Any) -> dict[str, Any]:
    """A configuration of an isolated profile that runs its own release; None leaves the version out."""
    config: dict[str, Any] = {'name': 'Own Release', 'command-names': ['own'], 'claude-code-binary': 'profile'}
    if version is not None:
        config['claude-code-version'] = version
    config.update(extra)
    return config


def _binary(claude_dir: Path) -> Path:
    """The file the profile own runs its release from."""
    return claude_dir / 'own' / 'bin' / BINARY_NAME


def _row(version: str, details: str, binary: Path) -> str:
    """The summary row of a profile's own release."""
    return f'Claude Code: {version} for this profile only (claude-code-binary: profile; {details}) -> {binary}'


def _output(capsys: pytest.CaptureFixture[str]) -> str:
    """Everything the run printed, with Windows line endings normalized."""
    captured = capsys.readouterr()
    return (captured.out + captured.err).replace('\r\n', '\n')


def _requests(channel: FakeReleaseChannel) -> list[str]:
    """The paths the channel was asked for, in order."""
    return [request.path for request in channel.requests]


@pytest.fixture
def no_elevation(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Record whether a run reached the elevation gate."""
    reached: list[str] = []

    def _record(*_args: object, **_kwargs: object) -> None:
        reached.append('elevation gate')

    monkeypatch.setattr(setup_environment, 'request_admin_elevation_if_needed', _record)
    return reached


@pytest.mark.usefixtures('e2e_isolated_home')
class TestKey:
    """A profile-mode dry run names the profile's release; machine mode keeps today's summary."""

    def test_exact_release_is_named_with_its_download(
        self, e2e_isolated_home: dict[str, Path], channel: FakeReleaseChannel, configs: Path,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        """An exact release the profile does not hold yet is a download of its size into the profile."""
        channel.add_release('2.1.900', RELEASE_BYTES)
        cfg = write_config(configs, 'own.yaml', _profile_config('2.1.900'))
        home = e2e_isolated_home['home']
        before = home_state(home)

        assert run_main([str(cfg), *DRY]) == 0

        output = _output(capsys)
        assert _row('2.1.900', f'download {RELEASE_SIZE}', _binary(e2e_isolated_home['claude_dir'])) in output
        assert MACHINE_ROW in output
        assert _requests(channel) == ['/2.1.900/manifest.json'], 'an exact release reads no pointer'
        assert channel.binary_downloads() == []
        assert home_state(home) == before, 'a dry run wrote into the home'

    @pytest.mark.parametrize('version', ['latest', 'LATEST', None], ids=['latest', 'upper-case', 'absent'])
    def test_latest_is_the_pointer_release(
        self, e2e_isolated_home: dict[str, Path], channel: FakeReleaseChannel, configs: Path,
        capsys: pytest.CaptureFixture[str], version: str | None,
    ) -> None:
        """latest, in any letter case or by absence, is the release the latest pointer names."""
        channel.add_release('2.1.900', RELEASE_BYTES)
        channel.latest = '2.1.900'
        cfg = write_config(configs, 'own.yaml', _profile_config(version))

        assert run_main([str(cfg), *DRY]) == 0

        output = _output(capsys)
        binary = _binary(e2e_isolated_home['claude_dir'])
        assert _row('2.1.900', f'latest resolves to 2.1.900; download {RELEASE_SIZE}', binary) in output
        assert MACHINE_ROW in output
        assert _requests(channel) == ['/latest', '/2.1.900/manifest.json']

    def test_installed_release_needs_no_request(
        self, e2e_isolated_home: dict[str, Path], channel: FakeReleaseChannel, configs: Path,
        stub_releases: StubReleases, capsys: pytest.CaptureFixture[str],
    ) -> None:
        """The exact release the profile already holds is named as installed, and the channel is not asked."""
        binary = stub_releases.write(_binary(e2e_isolated_home['claude_dir']), '2.1.900')
        cfg = write_config(configs, 'own.yaml', _profile_config('2.1.900'))

        assert run_main([str(cfg), *DRY]) == 0

        assert _row('2.1.900', 'installed', binary) in _output(capsys)
        assert channel.requests == []

    def test_latest_at_the_installed_release_needs_no_manifest(
        self, e2e_isolated_home: dict[str, Path], channel: FakeReleaseChannel, configs: Path,
        stub_releases: StubReleases, capsys: pytest.CaptureFixture[str],
    ) -> None:
        """When the pointer names the release the profile holds, only the pointer is read."""
        binary = stub_releases.write(_binary(e2e_isolated_home['claude_dir']), '2.1.900')
        channel.latest = '2.1.900'
        cfg = write_config(configs, 'own.yaml', _profile_config('latest'))

        assert run_main([str(cfg), *DRY]) == 0

        assert _row('2.1.900', 'latest resolves to 2.1.900; installed', binary) in _output(capsys)
        assert _requests(channel) == ['/latest']

    @pytest.mark.parametrize('value', ['machine', None], ids=['machine', 'null'])
    def test_machine_mode_leaves_the_summary_unchanged(
        self, channel: FakeReleaseChannel, configs: Path, capsys: pytest.CaptureFixture[str], value: str | None,
    ) -> None:
        """A configuration that declares machine, or the key with no value, prints what one without the key prints."""
        config: dict[str, Any] = {'name': 'Pinned', 'command-names': ['pinned'], 'claude-code-version': '2.1.900'}
        cfg = write_config(configs, 'pinned.yaml', config)
        assert run_main([str(cfg), *DRY]) == 0
        without_key = _output(capsys)

        write_config(configs, 'pinned.yaml', {**config, 'claude-code-binary': value})
        assert run_main([str(cfg), *DRY]) == 0

        assert _output(capsys) == without_key
        assert 'for this profile only' not in without_key
        assert MACHINE_ROW not in without_key
        assert channel.requests == [], 'a machine-binary run asked the release channel'

    def test_snapshot_carries_the_key(self, e2e_isolated_home: dict[str, Path], configs: Path) -> None:
        """resolved-config.yaml keeps the key, so a profile that links content from this one runs in its mode."""
        cfg = write_config(configs, 'machine.yaml', {
            'name': 'Machine', 'command-names': ['mach'], 'claude-code-binary': 'machine',
        })

        assert run_main([str(cfg), '--skip-install', '--no-admin', '--yes']) == 0

        snapshot_file = e2e_isolated_home['claude_dir'] / 'mach' / setup_environment.RESOLVED_CONFIG_FILENAME
        snapshot = yaml.safe_load(snapshot_file.read_text(encoding='utf-8'))
        assert snapshot['claude-code-binary'] == 'machine'


@pytest.mark.usefixtures('e2e_isolated_home')
class TestRunsThatAskNothing:
    """Only a profile that owns its release and may download asks the release channel."""

    def test_skip_install(
        self, e2e_isolated_home: dict[str, Path], channel: FakeReleaseChannel, configs: Path,
        stub_releases: StubReleases, capsys: pytest.CaptureFixture[str],
    ) -> None:
        """--skip-install downloads nothing, so the run reads neither the pointer nor a manifest."""
        stub_releases.write(_binary(e2e_isolated_home['claude_dir']), '2.1.900')
        cfg = write_config(configs, 'own.yaml', _profile_config('latest'))

        assert run_main([str(cfg), '--skip-install', *DRY]) == 0

        assert 'Installation Summary' in _output(capsys)
        assert channel.requests == []

    def test_profile_that_links_content(
        self, e2e_isolated_home: dict[str, Path], channel: FakeReleaseChannel, configs: Path,
        stub_releases: StubReleases, capsys: pytest.CaptureFixture[str],
    ) -> None:
        """A profile that links content runs its source's release, so its run asks the channel nothing."""
        claude_dir = e2e_isolated_home['claude_dir']
        stub_releases.write(claude_dir / 'src' / 'bin' / BINARY_NAME, '2.1.900')
        config = _profile_config('latest')
        del config['command-names']
        cfg = write_config(configs, 'own.yaml', config)
        assert run_main([str(cfg), '--command-names', 'src', '--skip-install', '--no-admin', '--yes']) == 0
        capsys.readouterr()

        assert run_main([str(cfg), '--command-names', 'dep', '--link-dirs', 'all', '--link-from', 'src', *DRY]) == 0

        assert 'Installation Summary' in _output(capsys)
        assert channel.requests == []


@pytest.mark.usefixtures('e2e_isolated_home')
class TestLatestResolution:
    """latest is read once per run, before the summary, and a profile keeps its release when it cannot be read."""

    def test_pointer_is_read_once_per_run_and_followed(
        self, e2e_isolated_home: dict[str, Path], channel: FakeReleaseChannel, configs: Path,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        """Each run reads the pointer once; a pointer moved between two runs moves the planned release."""
        channel.add_release('2.1.900', RELEASE_BYTES)
        channel.add_release('2.1.901', RELEASE_BYTES)
        channel.latest = '2.1.900'
        cfg = write_config(configs, 'own.yaml', _profile_config('latest'))
        binary = _binary(e2e_isolated_home['claude_dir'])

        assert run_main([str(cfg), *DRY]) == 0
        first = _output(capsys)
        channel.latest = '2.1.901'
        assert run_main([str(cfg), *DRY]) == 0
        second = _output(capsys)

        assert _row('2.1.900', f'latest resolves to 2.1.900; download {RELEASE_SIZE}', binary) in first
        assert _row('2.1.901', f'latest resolves to 2.1.901; download {RELEASE_SIZE}', binary) in second
        assert _requests(channel) == [
            '/latest', '/2.1.900/manifest.json', '/latest', '/2.1.901/manifest.json',
        ]

    def test_unreadable_pointer_keeps_the_installed_release(
        self, e2e_isolated_home: dict[str, Path], channel: FakeReleaseChannel, configs: Path,
        stub_releases: StubReleases, capsys: pytest.CaptureFixture[str],
    ) -> None:
        """A pointer that cannot be read leaves the profile on its release with a warning, exit status unchanged."""
        binary = stub_releases.write(_binary(e2e_isolated_home['claude_dir']), '2.1.900')
        cfg = write_config(configs, 'own.yaml', _profile_config('latest'))

        assert run_main([str(cfg), *DRY]) == 0

        output = _output(capsys)
        assert _row('2.1.900', 'installed; latest could not be read', binary) in output
        assert 'The latest Claude Code release could not be read' in output
        assert 'keeps its installed release 2.1.900' in output
        assert _requests(channel) == ['/latest']

    @pytest.mark.parametrize('dry_run', [True, False], ids=['dry-run', 'run'])
    def test_unreadable_pointer_without_a_release_stops_before_the_summary(
        self, e2e_isolated_home: dict[str, Path], channel: FakeReleaseChannel, configs: Path,
        capsys: pytest.CaptureFixture[str], no_elevation: list[str], dry_run: bool,
    ) -> None:
        """With no release to keep, a pointer that cannot be read stops the run with the reason, writing nothing."""
        cfg = write_config(configs, 'own.yaml', _profile_config('latest'))
        home = e2e_isolated_home['home']
        before = home_state(home)

        assert run_main([str(cfg), *(DRY if dry_run else ['--yes'])]) == 1

        output = _output(capsys)
        assert 'The latest Claude Code release could not be read' in output
        assert 'profile "own" has no release installed to keep' in output
        assert 'Installation Summary' not in output
        assert no_elevation == []
        assert _requests(channel) == ['/latest']
        assert home_state(home) == before


@pytest.mark.usefixtures('e2e_isolated_home')
class TestRefusals:
    """A profile-mode configuration the run cannot honor is refused before any write and before the channel."""

    @staticmethod
    def _assert_refused(
        argv: list[str], *, home: Path, channel: FakeReleaseChannel, reached: list[str],
        capsys: pytest.CaptureFixture[str],
    ) -> str:
        before = home_state(home)
        assert run_main(argv) == 1
        output = _output(capsys)
        assert 'Installation Summary' not in output
        assert reached == [], 'the refused run reached the elevation gate'
        assert channel.requests == [], 'the refused run asked the release channel'
        assert home_state(home) == before, 'the refused run wrote into the home'
        return output

    @pytest.mark.parametrize('mode', [DRY, ['--yes']], ids=['dry-run', 'run'])
    def test_unknown_value(
        self, e2e_isolated_home: dict[str, Path], channel: FakeReleaseChannel, configs: Path,
        capsys: pytest.CaptureFixture[str], no_elevation: list[str], mode: list[str],
    ) -> None:
        """A value other than machine or profile is refused, not read as the machine binary."""
        cfg = write_config(configs, 'own.yaml', {**_profile_config(), 'claude-code-binary': 'Profile'})

        output = self._assert_refused(
            [str(cfg), *mode], home=e2e_isolated_home['home'], channel=channel, reached=no_elevation, capsys=capsys,
        )

        assert "claude-code-binary must be machine or profile, got 'Profile'" in output

    @pytest.mark.parametrize('mode', [DRY, ['--yes']], ids=['dry-run', 'run'])
    def test_machine_without_a_release_build(
        self, e2e_isolated_home: dict[str, Path], channel: FakeReleaseChannel, configs: Path,
        capsys: pytest.CaptureFixture[str], no_elevation: list[str], monkeypatch: pytest.MonkeyPatch,
        mode: list[str],
    ) -> None:
        """A machine whose architecture the release channel builds nothing for cannot hold a release of its own."""
        monkeypatch.setattr(setup_environment, '_get_gcs_platform_path', lambda: None)
        cfg = write_config(configs, 'own.yaml', _profile_config('2.1.900'))

        output = self._assert_refused(
            [str(cfg), *mode], home=e2e_isolated_home['home'], channel=channel, reached=no_elevation, capsys=capsys,
        )

        assert 'This machine has no Claude Code release build to install' in output
        assert 'claude-code-binary: machine' in output

    @pytest.mark.parametrize('mode', [DRY, ['--yes']], ids=['dry-run', 'run'])
    def test_base_run(
        self, e2e_isolated_home: dict[str, Path], channel: FakeReleaseChannel, configs: Path,
        capsys: pytest.CaptureFixture[str], no_elevation: list[str], mode: list[str],
    ) -> None:
        """The base profile has no launcher to start a release of its own, so a base run is refused."""
        config = _profile_config()
        del config['command-names']
        cfg = write_config(configs, 'base.yaml', config)

        output = self._assert_refused(
            [str(cfg), *mode], home=e2e_isolated_home['home'], channel=channel, reached=no_elevation, capsys=capsys,
        )

        assert 'claude-code-binary: profile needs an isolated profile' in output
        assert '--command-names' in output
        assert 'claude-code-binary: machine' in output

    @pytest.mark.parametrize('version', ['2.1.117', '2.0.200', '1.0.128'])
    @pytest.mark.parametrize('mode', [DRY, ['--yes']], ids=['dry-run', 'run'])
    def test_release_below_the_floor(
        self, e2e_isolated_home: dict[str, Path], channel: FakeReleaseChannel, configs: Path,
        capsys: pytest.CaptureFixture[str], no_elevation: list[str], mode: list[str], version: str,
    ) -> None:
        """A release older than 2.1.118 cannot keep itself from updating, so it is refused."""
        cfg = write_config(configs, 'own.yaml', _profile_config(version))

        output = self._assert_refused(
            [str(cfg), *mode], home=e2e_isolated_home['home'], channel=channel, reached=no_elevation, capsys=capsys,
        )

        assert f'claude-code-version {version} is older than 2.1.118' in output
        assert 'claude-code-binary: machine' in output

    @pytest.mark.parametrize('version', ['2.1.118', '3.0.0'])
    def test_release_at_or_above_the_floor_is_accepted(
        self, channel: FakeReleaseChannel, configs: Path, capsys: pytest.CaptureFixture[str], version: str,
    ) -> None:
        """2.1.118 and every later release pass the floor."""
        channel.add_release(version, RELEASE_BYTES)
        cfg = write_config(configs, 'own.yaml', _profile_config(version))

        assert run_main([str(cfg), *DRY]) == 0

        assert f'Claude Code: {version} for this profile only' in _output(capsys)

    @pytest.mark.parametrize('version', ['2.1', 'v2.1.332', '2.1.332-beta.1', 'stable', '2.1.332.1'])
    @pytest.mark.parametrize('mode', [DRY, ['--yes']], ids=['dry-run', 'run'])
    def test_version_of_another_shape(
        self, e2e_isolated_home: dict[str, Path], channel: FakeReleaseChannel, configs: Path,
        capsys: pytest.CaptureFixture[str], no_elevation: list[str], mode: list[str], version: str,
    ) -> None:
        """The channel names releases X.Y.Z, so any other version is refused before it is asked."""
        cfg = write_config(configs, 'own.yaml', _profile_config(version))

        output = self._assert_refused(
            [str(cfg), *mode], home=e2e_isolated_home['home'], channel=channel, reached=no_elevation, capsys=capsys,
        )

        assert f"claude-code-version '{version}' is not a release claude-code-binary: profile can install" in output
        assert 'use latest or an exact release X.Y.Z' in output

    @pytest.mark.parametrize(
        ('key', 'value'),
        [('DISABLE_UPDATES', '0'), ('DISABLE_AUTOUPDATER', 'false'), ('DISABLE_UPDATES', 'no')],
    )
    @pytest.mark.parametrize('mode', [DRY, ['--yes']], ids=['dry-run', 'run'])
    def test_update_control_switched_off(
        self, e2e_isolated_home: dict[str, Path], channel: FakeReleaseChannel, configs: Path,
        capsys: pytest.CaptureFixture[str], no_elevation: list[str], mode: list[str], key: str, value: str,
    ) -> None:
        """An update control switched off in user-settings.env would let the profile's release update itself."""
        cfg = write_config(configs, 'own.yaml', _profile_config(**{'user-settings': {'env': {key: value}}}))

        output = self._assert_refused(
            [str(cfg), *mode], home=e2e_isolated_home['home'], channel=channel, reached=no_elevation, capsys=capsys,
        )

        assert f"user-settings.env.{key} is '{value}', which switches the control off" in output
        assert 'remove the entry' in output
        assert 'claude-code-binary: machine' in output

    @pytest.mark.parametrize('value', ['1', 'true', None], ids=['one', 'true', 'null'])
    def test_update_control_left_on_is_accepted(
        self, channel: FakeReleaseChannel, configs: Path, capsys: pytest.CaptureFixture[str], value: str | None,
    ) -> None:
        """A control the configuration keeps on, or deletes, passes the refusal."""
        channel.add_release('2.1.900', RELEASE_BYTES)
        cfg = write_config(configs, 'own.yaml', _profile_config(**{
            'user-settings': {'env': {'DISABLE_UPDATES': value, 'DISABLE_AUTOUPDATER': value}},
        }))

        assert run_main([str(cfg), *DRY]) == 0

        assert 'Claude Code: 2.1.900 for this profile only' in _output(capsys)
