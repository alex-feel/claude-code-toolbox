"""Stub Claude Code releases and a local release channel, for E2E tests.

The tests install Claude Code releases the way the setup does -- from the
release bucket, verified against the release manifest -- without the
network and without real binaries:

- StubReleases builds a small executable per version that stands in for
  that release: ``--version`` prints ``<version> (Claude Code)``; every run
  appends a record of its arguments and environment to the file
  STUB_RECORD_VARIABLE names; a run that is not ``--version`` waits while
  STUB_HOLD_VARIABLE names a file that does not exist yet, so a test can keep
  a process running from the file. On Windows the stub is a native launcher
  executable (a console script uv installs from a wheel), so a running stub
  locks its file the way a running claude.exe does; elsewhere it is a shell
  script, which is not the process image once it has started its
  interpreter.
- FakeReleaseChannel serves the bucket's layout from 127.0.0.1: the
  ``latest`` and ``stable`` pointers, ``{version}/manifest.json`` and
  ``{version}/{platform}/{binary}``, from stub releases or from release
  files on disk, and records every request; an unavailable channel answers
  every request with HTTP 503.
- install_second_release() installs a real release other than the
  machine's -- the bucket's ``stable`` pointer first, else the first of
  SECOND_RELEASE_CANDIDATES that differs -- through the installer's target
  mode against the release bucket, for the real-binary tests that run two
  releases.
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import subprocess
import sys
import threading
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler
from http.server import ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.request import urlopen

from scripts import install_claude
from tests.e2e.console_script_support import ConsoleScriptEnvironment
from tests.e2e.console_script_support import build_wheel
from tests.e2e.installer_child_support import INSTALL_DIR_VARIABLE
from tests.e2e.installer_child_support import VERSION_VARIABLE
from tests.e2e.installer_child_support import InstallerSandbox

# File a stub release appends one JSON record per run to
STUB_RECORD_VARIABLE = 'CCT_STUB_RECORD'
# File whose appearance ends a held stub run
STUB_HOLD_VARIABLE = 'CCT_STUB_HOLD'
# Seconds a held stub waits for its file before it exits anyway
STUB_HOLD_LIMIT_SECONDS = 600

# The installer rejects a downloaded release under 1000 bytes and the native
# path lookup ignores a binary of 1000 bytes or less, so a stub script is
# padded well past that
_STUB_SCRIPT_MIN_BYTES = 4096

# Releases at or above 2.1.118, the first release that honors
# DISABLE_UPDATES, that the release bucket holds, newest first
SECOND_RELEASE_CANDIDATES: tuple[str, ...] = ('2.1.332', '2.1.326', '2.1.322', '2.1.318')

_CHUNK_BYTES = 1024 * 1024

# The program of one stub release; {version} is filled in per release. As a
# console script it runs through main(), which finds its own path in
# argv[0]; as a module run by the stub shell script it gets that path as its
# first argument.
_STUB_PROGRAM = '''\
import json
import os
import sys
import time

VERSION = {version!r}
RECORD_VARIABLE = {record!r}
HOLD_VARIABLE = {hold!r}
HOLD_LIMIT_SECONDS = {hold_limit!r}


def run(executable: str, args: list[str]) -> int:
    record = os.environ.get(RECORD_VARIABLE)
    if record:
        entry = {{
            'version': VERSION, 'executable': executable, 'argv': args,
            'cwd': os.getcwd(), 'env': dict(os.environ),
        }}
        with open(record, 'a', encoding='utf-8') as handle:
            handle.write(json.dumps(entry) + '\\n')
    if args[:1] == ['--version']:
        print(f'{{VERSION}} (Claude Code)')
        return 0
    hold = os.environ.get(HOLD_VARIABLE)
    if hold:
        deadline = time.monotonic() + HOLD_LIMIT_SECONDS
        while not os.path.exists(hold) and time.monotonic() < deadline:
            time.sleep(0.1)
    return 0


def main() -> int:
    executable = sys.argv[0]
    if not executable.lower().endswith('.exe'):
        executable += '.exe'
    return run(executable, sys.argv[1:])


if __name__ == '__main__':
    sys.exit(run(sys.argv[1], sys.argv[2:]))
'''


def _platform() -> tuple[str, str]:
    """Return the release platform key and binary name the installer uses on this machine."""
    platform_info = install_claude._get_gcs_platform_path()
    assert platform_info is not None, 'the release bucket has no binary for this machine'
    return platform_info


def binary_name() -> str:
    """Return the file name of a Claude Code release binary on this machine (claude.exe or claude)."""
    return _platform()[1]


def _version_token(version: str) -> str:
    """Return a version spelled with word characters only, for module names."""
    return ''.join(character if character.isalnum() else '_' for character in version)


def _sh_single_quoted(value: str) -> str:
    """Quote a value for a POSIX shell so it stays one literal word."""
    return "'" + value.replace("'", "'\\''") + "'"


@dataclass(frozen=True)
class StubRun:
    """One run of a stub release, as it recorded itself.

    Attributes:
        version: The release the stub stands in for.
        executable: The path the stub was started from.
        argv: The arguments it received.
        cwd: Its working directory.
        env: Its whole environment.
    """

    version: str
    executable: str
    argv: list[str]
    cwd: str
    env: dict[str, str]


def read_stub_runs(record_file: Path) -> list[StubRun]:
    """Return the runs a stub release recorded, oldest first.

    Args:
        record_file: The file STUB_RECORD_VARIABLE named.

    Returns:
        The runs; empty when no stub ran with that record file.
    """
    if not record_file.is_file():
        return []
    return [StubRun(**json.loads(line)) for line in record_file.read_text(encoding='utf-8').splitlines() if line]


class StubReleases:
    """Build stub releases on demand, one per version, and cache their bytes."""

    def __init__(self, directory: Path, uv: str | None) -> None:
        """Create the builder.

        Args:
            directory: An empty directory the builder owns for the rest of
                the session; the stubs run from programs kept there.
            uv: The uv executable, resolved while PATH still names it;
                needed on Windows, where the stub is a uv console script.
        """
        self._directory = directory
        self._uv = uv
        self._payloads: dict[str, bytes] = {}
        self._environment: ConsoleScriptEnvironment | None = None
        self._lock = threading.Lock()
        directory.mkdir(parents=True, exist_ok=True)

    def payload(self, version: str) -> bytes:
        """Return the bytes of the stub release of ``version``.

        Args:
            version: A release version, such as ``2.1.900``.

        Returns:
            A native executable on Windows, a shell script elsewhere; two
            versions never share their bytes.
        """
        with self._lock:
            if version not in self._payloads:
                self._payloads[version] = self._build(version)
            return self._payloads[version]

    def write(self, path: Path, version: str) -> Path:
        """Write the stub release of ``version`` to ``path``, executable.

        Args:
            path: The file to create or replace.
            version: A release version.

        Returns:
            ``path``.
        """
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(self.payload(version))
        path.chmod(0o755)
        return path

    def _program_source(self, version: str) -> str:
        return _STUB_PROGRAM.format(
            version=version, record=STUB_RECORD_VARIABLE, hold=STUB_HOLD_VARIABLE, hold_limit=STUB_HOLD_LIMIT_SECONDS,
        )

    def _build(self, version: str) -> bytes:
        module = f'cct_stub_claude_{_version_token(version)}'
        if sys.platform == 'win32':
            return self._build_executable(version, module)
        program = self._directory / f'{module}.py'
        program.write_text(self._program_source(version), encoding='utf-8')
        command = (
            f'exec {_sh_single_quoted(Path(sys.executable).as_posix())} '
            f'{_sh_single_quoted(program.as_posix())} "$0" "$@"\n'
        )
        header = f'#!/bin/sh\n# Stub Claude Code release {version}, built for E2E tests\n'
        padding_lines = (_STUB_SCRIPT_MIN_BYTES - len(header) - len(command)) // 80 + 1
        padding = ('#' * 79 + '\n') * padding_lines
        return (header + padding + command).encode('utf-8')

    def _build_executable(self, version: str, module: str) -> bytes:
        if self._environment is None:
            assert self._uv is not None, 'building a Windows stub release needs uv'
            self._environment = ConsoleScriptEnvironment(self._directory / 'environment', self._uv)
        wheels = self._directory / 'wheels'
        wheels.mkdir(exist_ok=True)
        program = module.replace('_', '-')
        wheel = build_wheel(wheels, module, {f'{module}.py': self._program_source(version)}, {program: f'{module}:main'})
        self._environment.install(wheel)
        return self._environment.executable(program).read_bytes()


@dataclass(frozen=True)
class ChannelRequest:
    """One request the fake release channel received."""

    method: str
    path: str


@dataclass(frozen=True)
class _Release:
    payload: bytes | Path
    sha256: str
    size: int


def _digest(payload: bytes | Path) -> tuple[str, int]:
    """Return the sha256 hex digest and the size of bytes or of a file, reading a file in chunks."""
    if isinstance(payload, bytes):
        return hashlib.sha256(payload).hexdigest(), len(payload)
    sha256 = hashlib.sha256()
    with payload.open('rb') as handle:
        for chunk in iter(lambda: handle.read(_CHUNK_BYTES), b''):
            sha256.update(chunk)
    return sha256.hexdigest(), payload.stat().st_size


class _ChannelHandler(BaseHTTPRequestHandler):
    def __init__(self, *args: Any, channel: FakeReleaseChannel, **kwargs: Any) -> None:
        self.channel = channel
        super().__init__(*args, **kwargs)

    def do_GET(self) -> None:
        self._serve(send_body=True)

    def do_HEAD(self) -> None:
        self._serve(send_body=False)

    def log_message(self, format: str, *args: Any) -> None:
        del format, args

    def _serve(self, *, send_body: bool) -> None:
        self.channel.requests.append(ChannelRequest(self.command, self.path))
        if self.channel.unavailable:
            self._send(503, 'text/plain', b'service unavailable', send_body=send_body)
            return
        found = self.channel.resolve(self.path.split('?', 1)[0])
        if found is None:
            self._send(404, 'text/plain', b'not found', send_body=send_body)
            return
        content_type, payload = found
        if isinstance(payload, bytes):
            self._send(200, content_type, payload, send_body=send_body)
            return
        self.send_response(200)
        self.send_header('Content-Type', content_type)
        self.send_header('Content-Length', str(payload.stat().st_size))
        self.end_headers()
        if send_body:
            with payload.open('rb') as handle:
                shutil.copyfileobj(handle, self.wfile, _CHUNK_BYTES)

    def _send(self, status: int, content_type: str, data: bytes, *, send_body: bool) -> None:
        self.send_response(status)
        self.send_header('Content-Type', content_type)
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        if send_body:
            self.wfile.write(data)


class FakeReleaseChannel:
    """Serve Claude Code releases in the release bucket's layout and record every request.

    Attributes:
        latest: The version the ``latest`` pointer names, or None for a 404.
        stable: The version the ``stable`` pointer names, or None for a 404.
        unavailable: Whether every request is answered with HTTP 503, as
            a channel that cannot be read answers.
        requests: Every request received, in order.
    """

    def __init__(self) -> None:
        """Create the channel for this machine's platform; start() begins serving."""
        self.platform_path, self.binary_name = _platform()
        self.latest: str | None = None
        self.stable: str | None = None
        self.unavailable = False
        self.requests: list[ChannelRequest] = []
        self._releases: dict[str, _Release] = {}

        def handler(*args: Any) -> _ChannelHandler:
            return _ChannelHandler(*args, channel=self)

        self._server = ThreadingHTTPServer(('127.0.0.1', 0), handler)
        self._server.daemon_threads = True
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)

    @property
    def url(self) -> str:
        """The base URL, standing in for the bucket's release directory."""
        return f'http://127.0.0.1:{self._server.server_address[1]}'

    def start(self) -> FakeReleaseChannel:
        self._thread.start()
        return self

    def stop(self) -> None:
        self._server.shutdown()
        self._server.server_close()

    def add_release(self, version: str, payload: bytes | Path, *, advertised: bytes | None = None) -> None:
        """Serve a release under ``version``, with a manifest describing it.

        Args:
            version: The release version.
            payload: The binary's bytes, or a file on disk served in chunks.
            advertised: Bytes the manifest describes instead of the payload,
                so the served binary fails verification.
        """
        sha256, size = _digest(payload if advertised is None else advertised)
        self._releases[version] = _Release(payload=payload, sha256=sha256, size=size)

    def manifest(self, version: str) -> dict[str, Any]:
        """Return the manifest the channel serves for ``version``.

        Args:
            version: A release added with add_release().

        Returns:
            The manifest object, shaped like the bucket's for this platform.
        """
        release = self._releases[version]
        return {
            'version': version,
            'platforms': {
                self.platform_path: {'binary': self.binary_name, 'checksum': release.sha256, 'size': release.size},
            },
        }

    def binary_downloads(self) -> list[str]:
        """Return the version of every release binary requested with GET, in order."""
        downloads: list[str] = []
        for request in self.requests:
            parts = request.path.split('?', 1)[0].strip('/').split('/')
            if request.method == 'GET' and parts[1:] == [self.platform_path, self.binary_name]:
                downloads.append(parts[0])
        return downloads

    def resolve(self, path: str) -> tuple[str, bytes | Path] | None:
        """Return the content type and body that answer a request path, or None for a 404.

        Args:
            path: The request path, without a query.

        Returns:
            The content type and the bytes or file to send.
        """
        parts = path.strip('/').split('/')
        pointers = {'latest': self.latest, 'stable': self.stable}
        if len(parts) == 1 and parts[0] in pointers:
            pointer = pointers[parts[0]]
            return None if pointer is None else ('text/plain', pointer.encode('ascii'))
        release = self._releases.get(parts[0])
        if release is None:
            return None
        if parts[1:] == ['manifest.json']:
            return 'application/json', json.dumps(self.manifest(parts[0]), indent=2).encode('utf-8')
        if parts[1:] == [self.platform_path, self.binary_name]:
            return 'application/octet-stream', release.payload
        return None


def pick_second_release(installed: str, stable: str | None) -> str:
    """Choose a real release other than the installed one, for tests that run two releases.

    Args:
        installed: The version of the Claude Code binary on the machine.
        stable: The version the bucket's ``stable`` pointer names, tried
            first; None when the pointer could not be read.

    Returns:
        The first of ``stable`` and SECOND_RELEASE_CANDIDATES that differs
        from ``installed``.
    """
    candidates = (stable, *SECOND_RELEASE_CANDIDATES) if stable else SECOND_RELEASE_CANDIDATES
    return next(candidate for candidate in candidates if candidate != installed)


def read_stable_pointer() -> str | None:
    """Return the version the release bucket's ``stable`` pointer names, or None when it cannot be read."""
    try:
        with urlopen(f'{install_claude.CLAUDE_RELEASES_BASE_URL}/stable', timeout=30) as response:
            pointer = response.read().decode('ascii').strip()
    except (OSError, UnicodeDecodeError):
        return None
    return pointer or None


def reported_version(binary: Path) -> str:
    """Return the version a Claude Code binary reports for ``--version``.

    Args:
        binary: The executable to run.

    Returns:
        The ``X.Y.Z`` version in its output.
    """
    result = subprocess.run([str(binary), '--version'], capture_output=True, text=True, timeout=120, check=False)
    assert result.returncode == 0, f'{binary} --version failed: {result.stderr}'
    match = re.search(r'\d+\.\d+\.\d+', result.stdout)
    assert match is not None, f'{binary} --version printed no version: {result.stdout!r}'
    return match.group(0)


@dataclass(frozen=True)
class RealRelease:
    """A real Claude Code release installed for the tests.

    Attributes:
        version: Its version.
        binary: Its executable, which no test may change.
    """

    version: str
    binary: Path


def install_second_release(directory: Path, machine_binary: Path) -> RealRelease:
    """Install a real release other than the machine's, through target mode against the release bucket.

    The installer runs as a child process in an isolated home inside
    ``directory`` and downloads the release into a directory of its own
    there, verified against the bucket's manifest.

    Args:
        directory: An empty directory that keeps the release for the rest
            of the session.
        machine_binary: The Claude Code binary on the machine, whose version
            the release must differ from.

    Returns:
        The installed release.
    """
    version = pick_second_release(reported_version(machine_binary), read_stable_pointer())
    target = directory / version
    run = InstallerSandbox(directory / 'installer').run(
        {INSTALL_DIR_VARIABLE: str(target), VERSION_VARIABLE: version},
    )
    assert run.returncode == 0, run.describe()
    return RealRelease(version=version, binary=target / binary_name())
