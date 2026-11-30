"""Tests of the stub releases and the fake release channel, independent of the Claude Code binary.

The channel is read with the installer's own manifest reader and integrity
check, so its layout is the one the installer expects of the release
bucket; the stubs are probed with the installer's own version probe.
"""

from __future__ import annotations

import hashlib
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from scripts import install_claude
from tests.e2e import release_channel_support as releases
from tests.e2e.release_channel_support import ChannelRequest
from tests.e2e.release_channel_support import FakeReleaseChannel
from tests.e2e.release_channel_support import StubReleases

_PAYLOAD = b'release-binary-' * 100


def _get(url: str, method: str = 'GET') -> tuple[int, bytes]:
    request = urllib.request.Request(url, method=method)
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as error:
        return error.code, b''


def test_pointers_name_versions_and_are_missing_when_unset(release_channel: FakeReleaseChannel) -> None:
    """latest and stable return the version text the bucket returns, with no newline, and 404 while unset."""
    assert _get(f'{release_channel.url}/latest')[0] == 404
    release_channel.latest = '2.1.901'
    release_channel.stable = '2.1.900'

    assert _get(f'{release_channel.url}/latest') == (200, b'2.1.901')
    assert _get(f'{release_channel.url}/stable') == (200, b'2.1.900')


def test_manifest_reads_with_the_installer(release_channel: FakeReleaseChannel) -> None:
    """The installer's manifest reader finds the release's sha256 and size for this platform."""
    release_channel.add_release('2.1.900', _PAYLOAD)

    entry = install_claude._fetch_gcs_manifest_entry(release_channel.url, '2.1.900', release_channel.platform_path)

    assert entry == (hashlib.sha256(_PAYLOAD).hexdigest(), len(_PAYLOAD))


def _download(channel: FakeReleaseChannel, version: str, target: Path) -> int:
    status, data = _get(f'{channel.url}/{version}/{channel.platform_path}/{channel.binary_name}')
    assert status == 200
    target.write_bytes(data)
    return len(data)


def test_download_verifies_with_the_installer(release_channel: FakeReleaseChannel, tmp_path: Path) -> None:
    """A served binary passes the installer's integrity check against the served manifest."""
    release_channel.add_release('2.1.900', _PAYLOAD)
    target = tmp_path / 'download'
    size = _download(release_channel, '2.1.900', target)

    assert target.read_bytes() == _PAYLOAD
    assert install_claude._verify_gcs_download_integrity(
        target, size, release_channel.url, '2.1.900', release_channel.platform_path,
    )


def test_advertised_bytes_fail_the_installer_check(release_channel: FakeReleaseChannel, tmp_path: Path) -> None:
    """A manifest describing other bytes makes the served binary fail the installer's integrity check."""
    release_channel.add_release('2.1.900', _PAYLOAD, advertised=_PAYLOAD + b'x')
    target = tmp_path / 'download'
    size = _download(release_channel, '2.1.900', target)

    assert not install_claude._verify_gcs_download_integrity(
        target, size, release_channel.url, '2.1.900', release_channel.platform_path,
    )


def test_release_file_is_served_from_disk(release_channel: FakeReleaseChannel, tmp_path: Path) -> None:
    """A release added as a file is served byte for byte, with the file's digest and size in the manifest."""
    source = tmp_path / 'claude-release'
    source.write_bytes(_PAYLOAD * 3)
    release_channel.add_release('2.1.902', source)

    assert _download(release_channel, '2.1.902', tmp_path / 'download') == len(_PAYLOAD) * 3
    assert (tmp_path / 'download').read_bytes() == source.read_bytes()
    platform_entry = release_channel.manifest('2.1.902')['platforms'][release_channel.platform_path]
    assert platform_entry['checksum'] == hashlib.sha256(source.read_bytes()).hexdigest()
    assert platform_entry['size'] == len(_PAYLOAD) * 3


def test_requests_are_recorded_and_only_binary_gets_count_as_downloads(release_channel: FakeReleaseChannel) -> None:
    """Every request is recorded; binary_downloads() counts the GET requests of a release binary only."""
    release_channel.add_release('2.1.900', _PAYLOAD)
    binary_path = f'/2.1.900/{release_channel.platform_path}/{release_channel.binary_name}'

    for path, method in (('/latest', 'GET'), ('/2.1.900/manifest.json', 'GET'), (binary_path, 'HEAD'), (binary_path, 'GET')):
        _get(f'{release_channel.url}{path}', method)

    assert release_channel.requests == [
        ChannelRequest('GET', '/latest'),
        ChannelRequest('GET', '/2.1.900/manifest.json'),
        ChannelRequest('HEAD', binary_path),
        ChannelRequest('GET', binary_path),
    ]
    assert release_channel.binary_downloads() == ['2.1.900']


def test_unknown_releases_and_platforms_are_missing(release_channel: FakeReleaseChannel) -> None:
    """A version never added and another platform's binary are 404."""
    release_channel.add_release('2.1.900', _PAYLOAD)

    assert _get(f'{release_channel.url}/2.1.999/manifest.json')[0] == 404
    assert _get(f'{release_channel.url}/2.1.900/other-platform/{release_channel.binary_name}')[0] == 404


def test_stub_versions_differ_and_pass_the_installer_size_floor(stub_releases: StubReleases) -> None:
    """Two versions never share their bytes, and a stub is larger than the installer's 1000-byte floor."""
    first = stub_releases.payload('2.1.900')
    second = stub_releases.payload('2.1.901')

    assert first != second
    assert min(len(first), len(second)) > 1000


def test_stub_reports_its_version_to_the_installer_probe(stub_releases: StubReleases, tmp_path: Path) -> None:
    """The installer's version probe reads the stub's version, as it reads a real release's."""
    stub = stub_releases.write(tmp_path / 'bin' / releases.binary_name(), '2.1.900')

    assert install_claude._probe_claude_version(str(stub)) == ('2.1.900', False)


def _run_env(record: Path, **extra: str) -> dict[str, str]:
    return {**os.environ, releases.STUB_RECORD_VARIABLE: str(record), **extra}


def test_stub_records_each_run(stub_releases: StubReleases, tmp_path: Path) -> None:
    """A run appends its version, path, arguments, directory and environment; without the variable nothing is written."""
    stub = stub_releases.write(tmp_path / 'bin' / releases.binary_name(), '2.1.900')
    record = tmp_path / 'record.jsonl'
    work = tmp_path / 'work'
    work.mkdir()

    subprocess.run([str(stub), '-p', 'two words'], env=_run_env(record, STUB_PROBE='seen'), cwd=work, check=True, timeout=60)
    subprocess.run([str(stub), '--version'], cwd=work, check=True, timeout=60, capture_output=True)

    runs = releases.read_stub_runs(record)
    assert len(runs) == 1
    assert runs[0].version == '2.1.900'
    assert Path(runs[0].executable).resolve() == stub.resolve()
    assert runs[0].argv == ['-p', 'two words']
    assert Path(runs[0].cwd).resolve() == work.resolve()
    assert runs[0].env['STUB_PROBE'] == 'seen'


def test_held_stub_runs_until_its_file_appears(stub_releases: StubReleases, tmp_path: Path) -> None:
    """A held run stays alive after recording itself and exits 0 once the hold file exists."""
    stub = stub_releases.write(tmp_path / 'bin' / releases.binary_name(), '2.1.900')
    record = tmp_path / 'record.jsonl'
    hold = tmp_path / 'release-hold'
    process = subprocess.Popen([str(stub), 'session'], env=_run_env(record, **{releases.STUB_HOLD_VARIABLE: str(hold)}))
    try:
        deadline = time.monotonic() + 30
        while not releases.read_stub_runs(record) and time.monotonic() < deadline:
            time.sleep(0.1)
        time.sleep(0.5)
        assert process.poll() is None

        hold.touch()

        assert process.wait(30) == 0
    finally:
        if process.poll() is None:
            process.kill()
            process.wait(30)


@pytest.mark.skipif(sys.platform != 'win32', reason='only a native executable stub is the image of its process')
def test_running_stub_locks_its_file_until_renamed_aside(stub_releases: StubReleases, tmp_path: Path) -> None:
    """While a stub runs, its file cannot be replaced or deleted, but can be renamed aside, as a running claude.exe."""
    stub = stub_releases.write(tmp_path / 'bin' / releases.binary_name(), '2.1.900')
    replacement = stub_releases.write(tmp_path / 'replacement.exe', '2.1.901')
    record = tmp_path / 'record.jsonl'
    hold = tmp_path / 'release-hold'
    process = subprocess.Popen([str(stub), 'session'], env=_run_env(record, **{releases.STUB_HOLD_VARIABLE: str(hold)}))
    try:
        deadline = time.monotonic() + 30
        while not releases.read_stub_runs(record) and time.monotonic() < deadline:
            time.sleep(0.1)
        with pytest.raises(PermissionError):
            os.replace(replacement, stub)
        with pytest.raises(PermissionError):
            stub.unlink()

        stub.rename(stub.with_name(f'{stub.name}.old'))
        os.replace(replacement, stub)

        assert install_claude._probe_claude_version(str(stub)) == ('2.1.901', False)
    finally:
        hold.touch()
        process.wait(30)


@pytest.mark.parametrize(
    ('installed', 'stable', 'expected'),
    [
        pytest.param('2.1.332', '2.1.318', '2.1.318', id='stable-first'),
        pytest.param('2.1.326', '2.1.326', releases.SECOND_RELEASE_CANDIDATES[0], id='stable-is-installed'),
        pytest.param(releases.SECOND_RELEASE_CANDIDATES[0], None, releases.SECOND_RELEASE_CANDIDATES[1], id='no-stable'),
    ],
)
def test_pick_second_release_differs_from_the_installed_one(installed: str, stable: str | None, expected: str) -> None:
    """The stable pointer is tried first; the first candidate other than the installed release wins."""
    assert releases.pick_second_release(installed, stable) == expected
