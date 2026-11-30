"""Unit tests for resolving the Claude Code release of a profile that runs its own release.

A run in ``claude-code-binary: profile`` mode reads the release channel once,
before the installation summary: the ``latest`` pointer when the
configuration asks for the latest release, and the manifest entry of the
release for this machine's platform when Step 1 downloads it. It probes the
release the profile already holds first, so a release that is already there
costs no request. The tests hand the readers a fake channel and the planner a
fake probe, so nothing reaches the network or runs a binary.
"""

from __future__ import annotations

import email.message
import io
import json
import subprocess
import urllib.error
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from scripts import setup_environment
from scripts.setup_environment import InstallationPlan
from scripts.setup_environment import ProfileRelease
from scripts.setup_environment import ProfileReleaseError
from scripts.setup_environment import ProfileReleasePlan
from scripts.setup_environment import ReleaseChannelError

# tests/conftest.py replaces the readers and the probe for every unit test;
# these tests exercise the implementations captured at import time
read_latest_release = setup_environment.read_latest_release
read_release_manifest = setup_environment.read_release_manifest
probe_profile_release = setup_environment.probe_profile_release

BINARY = Path('profile') / 'bin' / 'claude'


class FakeChannel:
    """A release channel answering from a dict of paths, recording every request."""

    def __init__(self, answers: dict[str, bytes | ReleaseChannelError]) -> None:
        self.answers = answers
        self.requests: list[str] = []

    def __call__(self, path: str) -> bytes:
        self.requests.append(path)
        answer = self.answers.get(path, ReleaseChannelError(f'{path}: HTTP 404', missing=True))
        if isinstance(answer, ReleaseChannelError):
            raise answer
        return answer


def _manifest(version: str, platforms: dict[str, Any]) -> bytes:
    return json.dumps({'version': version, 'platforms': platforms}).encode('utf-8')


def _entry(size: int = 400_000_000, checksum: str = 'a' * 64) -> dict[str, Any]:
    return {'binary': 'claude', 'checksum': checksum, 'size': size}


class TestReadLatestRelease:
    """The latest pointer names a release X.Y.Z, as plain text."""

    @pytest.mark.parametrize('text', [b'2.1.332', b'2.1.332\n', b'  2.1.332  '])
    def test_pointer_text(self, text: bytes) -> None:
        channel = FakeChannel({'latest': text})

        assert read_latest_release(channel) == '2.1.332'
        assert channel.requests == ['latest']

    @pytest.mark.parametrize('text', [b'', b'stable', b'2.1', b'<html>', b'\xff\xfe'])
    def test_pointer_without_a_release(self, text: bytes) -> None:
        with pytest.raises(ReleaseChannelError, match='latest pointer'):
            read_latest_release(FakeChannel({'latest': text}))

    def test_unreadable_pointer(self) -> None:
        with pytest.raises(ReleaseChannelError, match='timed out'):
            read_latest_release(FakeChannel({'latest': ReleaseChannelError('latest: timed out')}))


class TestReadReleaseManifest:
    """The manifest gives the size and checksum of the release for this machine's platform."""

    @pytest.mark.parametrize(
        'platform_path',
        ['win32-x64', 'win32-arm64', 'darwin-arm64', 'darwin-x64', 'linux-x64', 'linux-arm64', 'linux-x64-musl'],
    )
    def test_entry_of_each_platform(self, platform_path: str) -> None:
        platforms = {key: _entry(size=index, checksum=f'{index:064x}') for index, key in enumerate([
            'win32-x64', 'win32-arm64', 'darwin-arm64', 'darwin-x64', 'linux-x64', 'linux-arm64', 'linux-x64-musl',
        ])}
        channel = FakeChannel({'2.1.332/manifest.json': _manifest('2.1.332', platforms)})

        release = read_release_manifest('2.1.332', platform_path, channel)

        expected = platforms[platform_path]
        assert release == ProfileRelease('2.1.332', expected['size'], expected['checksum'])
        assert channel.requests == ['2.1.332/manifest.json']

    def test_release_not_in_the_channel(self) -> None:
        with pytest.raises(ReleaseChannelError) as caught:
            read_release_manifest('2.1.320', 'win32-x64', FakeChannel({}))

        assert caught.value.missing

    def test_platform_without_a_build(self) -> None:
        channel = FakeChannel({'2.1.332/manifest.json': _manifest('2.1.332', {'linux-x64': _entry()})})

        with pytest.raises(ReleaseChannelError, match='no build for win32-arm64') as caught:
            read_release_manifest('2.1.332', 'win32-arm64', channel)

        assert caught.value.missing

    @pytest.mark.parametrize('body', [
        b'not json', b'[]', b'{"platforms": []}', json.dumps({'platforms': {'win32-x64': {'size': 'big'}}}).encode(),
        json.dumps({'platforms': {'win32-x64': {'checksum': 'a'}}}).encode(),
    ], ids=['not-json', 'list', 'platforms-list', 'size-text', 'no-size'])
    def test_malformed_manifest(self, body: bytes) -> None:
        with pytest.raises(ReleaseChannelError) as caught:
            read_release_manifest('2.1.332', 'win32-x64', FakeChannel({'2.1.332/manifest.json': body}))

        assert not caught.value.missing


class TestReleaseChannelFetcher:
    """The fetcher reads one path below the release bucket through the certificate fallback opener."""

    @staticmethod
    def _install(monkeypatch: pytest.MonkeyPatch, answer: Callable[[str], object]) -> list[str]:
        urls: list[str] = []

        def _fake_urlopen(request: object, *, timeout: float | None, context: object) -> object:
            del context
            assert timeout == setup_environment.RELEASE_CHANNEL_TIMEOUT_SECONDS
            assert isinstance(request, str)
            urls.append(request)
            return answer(request)

        monkeypatch.setattr(setup_environment, 'CLAUDE_RELEASES_BASE_URL', 'http://releases.test/claude')
        monkeypatch.setattr(setup_environment, '_urlopen', _fake_urlopen)
        return urls

    def test_reads_the_path_below_the_bucket(self, monkeypatch: pytest.MonkeyPatch) -> None:
        urls = self._install(monkeypatch, lambda _url: io.BytesIO(b'2.1.332'))

        fetch = setup_environment.release_channel_fetcher(setup_environment.CertificateFallbackOpener())

        assert fetch('latest') == b'2.1.332'
        assert urls == ['http://releases.test/claude/latest']

    @pytest.mark.parametrize(('code', 'missing'), [(404, True), (403, False), (500, False)])
    def test_http_error(self, monkeypatch: pytest.MonkeyPatch, code: int, missing: bool) -> None:
        def _fail(url: str) -> object:
            raise urllib.error.HTTPError(url, code, 'error', email.message.Message(), None)

        self._install(monkeypatch, _fail)
        fetch = setup_environment.release_channel_fetcher(setup_environment.CertificateFallbackOpener())

        with pytest.raises(ReleaseChannelError, match=f'HTTP {code}') as caught:
            fetch('2.1.320/manifest.json')

        assert caught.value.missing is missing

    @pytest.mark.parametrize('failure', [
        urllib.error.URLError('connection refused'), TimeoutError('timed out'), ConnectionResetError('reset'),
    ])
    def test_network_failure(self, monkeypatch: pytest.MonkeyPatch, failure: Exception) -> None:
        def _fail(_url: str) -> object:
            raise failure

        self._install(monkeypatch, _fail)
        fetch = setup_environment.release_channel_fetcher(setup_environment.CertificateFallbackOpener())

        with pytest.raises(ReleaseChannelError) as caught:
            fetch('latest')

        assert not caught.value.missing
        assert 'http://releases.test/claude/latest' in str(caught.value)


class TestProbeProfileRelease:
    """The probe reports the release a profile's binary prints for --version, writing nothing."""

    @staticmethod
    def _binary(tmp_path: Path) -> Path:
        binary = tmp_path / 'bin' / 'claude'
        binary.parent.mkdir()
        binary.write_bytes(b'stub')
        return binary

    def test_missing_binary_runs_nothing(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        def _never(*_args: object, **_kwargs: object) -> None:
            pytest.fail('the probe ran a binary that does not exist')

        monkeypatch.setattr(setup_environment.subprocess, 'run', _never)

        assert probe_profile_release(tmp_path / 'bin' / 'claude') is None

    def test_reported_release(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        binary = self._binary(tmp_path)
        calls: list[tuple[list[str], dict[str, Any]]] = []

        def _run(command: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
            calls.append((command, kwargs))
            return subprocess.CompletedProcess(command, 0, '2.1.332 (Claude Code)\n', '')

        monkeypatch.setattr(setup_environment.subprocess, 'run', _run)

        assert probe_profile_release(binary) == '2.1.332'
        assert calls[0][0] == [str(binary), '--version']
        assert calls[0][1]['timeout'] == 30

    @pytest.mark.parametrize('outcome', [
        subprocess.CompletedProcess([], 1, '2.1.332 (Claude Code)', ''),
        subprocess.CompletedProcess([], 0, 'no version here', ''),
        OSError('exec format error'),
        subprocess.TimeoutExpired(['claude'], 30),
    ], ids=['failure', 'no-version', 'not-executable', 'timeout'])
    def test_not_a_working_release(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, outcome: object) -> None:
        binary = self._binary(tmp_path)

        def _run(_command: list[str], **_kwargs: Any) -> object:
            if isinstance(outcome, BaseException):
                raise outcome
            return outcome

        monkeypatch.setattr(setup_environment.subprocess, 'run', _run)

        assert probe_profile_release(binary) is None


@pytest.fixture
def real_readers(monkeypatch: pytest.MonkeyPatch) -> None:
    """Put the real channel readers back, so the planner reads the fake channel a test hands it."""
    monkeypatch.setattr(setup_environment, 'read_latest_release', read_latest_release)
    monkeypatch.setattr(setup_environment, 'read_release_manifest', read_release_manifest)


def _plan(
    monkeypatch: pytest.MonkeyPatch, requested: str | None, channel: FakeChannel, installed: str | None,
) -> ProfileReleasePlan:
    monkeypatch.setattr(setup_environment, 'probe_profile_release', lambda _binary: installed)
    return setup_environment.plan_profile_release(
        requested, BINARY, profile_name='own', platform_path='win32-x64', fetch=channel,
    )


@pytest.mark.usefixtures('real_readers')
class TestPlanProfileRelease:
    """The planner asks the channel only what the run needs and keeps a release it cannot replace."""

    MANIFEST = {'2.1.901/manifest.json': _manifest('2.1.901', {'win32-x64': _entry(size=5_000_000)})}

    def test_exact_release_to_download(self, monkeypatch: pytest.MonkeyPatch) -> None:
        channel = FakeChannel(dict(self.MANIFEST))

        plan = _plan(monkeypatch, '2.1.901', channel, installed='2.1.900')

        assert plan == ProfileReleasePlan(
            BINARY, '2.1.901', latest=False, installed='2.1.900',
            download=ProfileRelease('2.1.901', 5_000_000, 'a' * 64),
        )
        assert channel.requests == ['2.1.901/manifest.json']

    def test_exact_release_already_installed_asks_nothing(self, monkeypatch: pytest.MonkeyPatch) -> None:
        channel = FakeChannel({})

        plan = _plan(monkeypatch, '2.1.901', channel, installed='2.1.901')

        assert plan == ProfileReleasePlan(BINARY, '2.1.901', latest=False, installed='2.1.901', download=None)
        assert channel.requests == []

    def test_latest_to_download(self, monkeypatch: pytest.MonkeyPatch) -> None:
        channel = FakeChannel({'latest': b'2.1.901', **self.MANIFEST})

        plan = _plan(monkeypatch, None, channel, installed=None)

        assert plan.version == '2.1.901'
        assert plan.latest
        assert plan.download == ProfileRelease('2.1.901', 5_000_000, 'a' * 64)
        assert channel.requests == ['latest', '2.1.901/manifest.json']

    def test_latest_already_installed_reads_only_the_pointer(self, monkeypatch: pytest.MonkeyPatch) -> None:
        channel = FakeChannel({'latest': b'2.1.901'})

        plan = _plan(monkeypatch, None, channel, installed='2.1.901')

        assert plan == ProfileReleasePlan(BINARY, '2.1.901', latest=True, installed='2.1.901', download=None)
        assert channel.requests == ['latest']

    @pytest.mark.parametrize('answers', [
        {'latest': ReleaseChannelError('latest: timed out')},
        {'latest': b'2.1.901', '2.1.901/manifest.json': ReleaseChannelError('manifest: timed out')},
    ], ids=['pointer', 'manifest'])
    def test_latest_unreadable_keeps_the_installed_release(
        self, monkeypatch: pytest.MonkeyPatch, answers: dict[str, bytes | ReleaseChannelError],
    ) -> None:
        plan = _plan(monkeypatch, None, FakeChannel(answers), installed='2.1.900')

        assert plan.version == '2.1.900'
        assert plan.download is None
        assert plan.warning is not None
        assert 'The latest Claude Code release could not be read' in plan.warning
        assert 'profile "own" keeps its installed release 2.1.900' in plan.warning

    def test_latest_unreadable_without_a_release_is_refused(self, monkeypatch: pytest.MonkeyPatch) -> None:
        with pytest.raises(ProfileReleaseError, match='profile "own" has no release installed to keep'):
            _plan(monkeypatch, None, FakeChannel({'latest': ReleaseChannelError('latest: timed out')}), installed=None)

    @pytest.mark.parametrize('installed', [None, '2.1.900'])
    def test_exact_release_not_in_the_channel_is_refused(
        self, monkeypatch: pytest.MonkeyPatch, installed: str | None,
    ) -> None:
        with pytest.raises(ProfileReleaseError, match='Claude Code 2.1.320 is not in the release channel'):
            _plan(monkeypatch, '2.1.320', FakeChannel({}), installed=installed)

    def test_exact_release_unreadable_without_a_release_is_refused(self, monkeypatch: pytest.MonkeyPatch) -> None:
        channel = FakeChannel({'2.1.901/manifest.json': ReleaseChannelError('manifest: timed out')})

        with pytest.raises(ProfileReleaseError, match='Claude Code 2.1.901 could not be read from the release channel'):
            _plan(monkeypatch, '2.1.901', channel, installed=None)

    def test_exact_release_unreadable_beside_a_working_release_is_downloaded_unsized(
        self, monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        channel = FakeChannel({'2.1.901/manifest.json': ReleaseChannelError('manifest: timed out')})

        plan = _plan(monkeypatch, '2.1.901', channel, installed='2.1.900')

        assert plan.version == '2.1.901'
        assert plan.installs
        assert plan.download is None
        assert plan.warning is not None
        assert 'Claude Code 2.1.901 could not be read from the release channel (manifest: timed out)' in plan.warning
        assert 'profile "own" keeps its installed release 2.1.900 when the download fails' in plan.warning


class TestSummaryLine:
    """The summary row names the release, why it is that release, and what Step 1 does with it."""

    @pytest.mark.parametrize(('plan', 'details'), [
        (ProfileReleasePlan(BINARY, '2.1.901', latest=False, installed=None,
                            download=ProfileRelease('2.1.901', 403_083_424, 'a')), 'download 403.1 MB'),
        (ProfileReleasePlan(BINARY, '2.1.901', latest=True, installed='2.1.900',
                            download=ProfileRelease('2.1.901', 2_500_000, 'a')),
         'latest resolves to 2.1.901; download 2.5 MB'),
        (ProfileReleasePlan(BINARY, '2.1.901', latest=False, installed='2.1.901', download=None), 'installed'),
        (ProfileReleasePlan(BINARY, '2.1.901', latest=True, installed='2.1.901', download=None),
         'latest resolves to 2.1.901; installed'),
        (ProfileReleasePlan(BINARY, '2.1.900', latest=True, installed='2.1.900', download=None, warning='w'),
         'installed; latest could not be read'),
        (ProfileReleasePlan(BINARY, '2.1.901', latest=False, installed='2.1.900', download=None, warning='w'),
         'download of unknown size; the release channel could not be read'),
    ], ids=['exact', 'latest', 'exact-installed', 'latest-installed', 'kept', 'unsized'])
    def test_row(self, plan: ProfileReleasePlan, details: str) -> None:
        assert plan.summary_line() == (
            f'Claude Code: {plan.version} for this profile only (claude-code-binary: profile; {details}) -> {BINARY}'
        )


@pytest.mark.parametrize(('size', 'text'), [
    (0, '0 bytes'), (999, '999 bytes'), (1_000, '1.0 kB'), (47_104, '47.1 kB'),
    (2_500_000, '2.5 MB'), (403_083_424, '403.1 MB'), (1_200_000_000, '1.2 GB'),
])
def test_format_release_size(size: int, text: str) -> None:
    assert setup_environment.format_release_size(size) == text


def _summary(plan: InstallationPlan) -> str:
    output = io.StringIO()
    setup_environment.display_installation_summary(plan, output=output)
    return output.getvalue()


def _installation_plan(**fields: Any) -> InstallationPlan:
    return InstallationPlan(
        config_name='Own', config_source='own.yaml', config_source_type='local', config_version=None,
        command_names=['own'], **fields,
    )


class TestInstallationSummary:
    """A run whose profile runs its own release names that release and leaves the machine binary out."""

    def test_rows_of_a_profile_release(self) -> None:
        release = ProfileReleasePlan(
            BINARY, '2.1.901', latest=False, installed=None, download=ProfileRelease('2.1.901', 2_500_000, 'a'),
        )

        summary = _summary(_installation_plan(profile_release=release, runs_own_release=True))

        assert f'  * {release.summary_line()}\n' in summary
        assert '  * Machine Claude Code binary: left unchanged\n' in summary
        assert 'Claude Code: install' not in summary

    def test_kept_release_warns(self) -> None:
        release = ProfileReleasePlan(
            BINARY, '2.1.900', latest=True, installed='2.1.900', download=None, warning='the pointer timed out',
        )

        summary = _summary(_installation_plan(profile_release=release, runs_own_release=True))

        assert 'Warning: the pointer timed out' in summary

    def test_skip_install_names_no_release(self) -> None:
        summary = _summary(_installation_plan(skip_install=True, runs_own_release=True))

        assert '  * Claude Code: skip (--skip-install)\n' in summary
        assert '  * Machine Claude Code binary: left unchanged\n' in summary

    def test_machine_binary_run_is_unchanged(self) -> None:
        summary = _summary(_installation_plan(claude_code_version='2.1.900'))

        assert '  * Claude Code: install (version: 2.1.900)\n' in summary
        assert 'Machine Claude Code binary' not in summary
        assert 'for this profile only' not in summary


class TestSnapshotKeepsTheKey:
    """The key reaches a dependent through the source's resolved-config.yaml."""

    def test_snapshot_keeps_the_key(self) -> None:
        snapshot = setup_environment.resolved_config_snapshot({
            'name': 'Own', 'command-names': ['own'], 'claude-code-binary': 'profile', 'claude-code-version': 'latest',
        })

        assert snapshot['claude-code-binary'] == 'profile'
        assert 'command-names' not in snapshot

    def test_key_is_replaced_whole_by_inheritance(self) -> None:
        assert 'claude-code-binary' not in setup_environment.MERGEABLE_CONFIG_KEYS
        assert 'claude-code-binary' not in setup_environment.PROFILE_IDENTITY_CONFIG_KEYS
