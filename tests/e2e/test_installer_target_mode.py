"""E2E tests for the installer's target mode: one release into one directory.

With CLAUDE_CODE_TOOLBOX_INSTALL_DIR set, the installer installs the exact
release CLAUDE_CODE_TOOLBOX_VERSION names into that directory and nowhere
else: it downloads the release binary, verifies it against the release
manifest, replaces the directory's binary in place (on Windows a running
binary is renamed aside first) and checks that the new binary reports the
requested version. It still prepares the machine as the regular install
does -- the root guard, Git Bash and the PowerShell execution policy on
Windows, ~/.local/bin on PATH -- but never installs into ~/.local/bin,
never uses npm, winget or the official installer, and never records an
installation method.

Each test runs the installer as a child process in an isolated home
(tests/e2e/installer_child_support.py) against a local release channel
serving stub releases (tests/e2e/release_channel_support.py); the child
records the machine-wide Windows steps instead of running them.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from tests.e2e.bootstrap_wrapper_support import UNIX_WRAPPER_VARIABLES
from tests.e2e.bootstrap_wrapper_support import UNIX_WRAPPERS
from tests.e2e.bootstrap_wrapper_support import WINDOWS_INSTALL_WRAPPER
from tests.e2e.bootstrap_wrapper_support import run_unix_wrapper
from tests.e2e.bootstrap_wrapper_support import run_windows_wrapper
from tests.e2e.bootstrap_wrapper_support import unix_install_wrapper
from tests.e2e.installer_child_support import INSTALL_DIR_VARIABLE
from tests.e2e.installer_child_support import INSTALL_METHOD_VARIABLE
from tests.e2e.installer_child_support import REPO_ROOT
from tests.e2e.installer_child_support import SHELL_PATH_FILES
from tests.e2e.installer_child_support import VERSION_VARIABLE
from tests.e2e.installer_child_support import InstallerRun
from tests.e2e.installer_child_support import InstallerSandbox
from tests.e2e.installer_child_support import changed_paths
from tests.e2e.installer_child_support import tree_snapshot
from tests.e2e.release_channel_support import STUB_HOLD_VARIABLE
from tests.e2e.release_channel_support import STUB_RECORD_VARIABLE
from tests.e2e.release_channel_support import FakeReleaseChannel
from tests.e2e.release_channel_support import StubReleases
from tests.e2e.release_channel_support import binary_name
from tests.e2e.release_channel_support import read_stub_runs

pytestmark = pytest.mark.timeout(300)

RELEASE = '2.1.900'
NEXT_RELEASE = '2.1.901'
WINDOWS = sys.platform == 'win32'
# The machine-wide Windows steps of a target-mode run, in order
WINDOWS_PREPARATION = ['ensure_git_bash_windows', 'configure_powershell_policy', 'ensure_local_bin_in_path_windows']
# Recorded calls that install Claude Code outside the target directory
MACHINE_INSTALL_STEP = 'ensure_claude'
_PROCESS_WAIT_SECONDS = 60.0


@pytest.fixture
def sandbox(tmp_path: Path) -> InstallerSandbox:
    """Provide an isolated home and record file for installer children."""
    return InstallerSandbox(tmp_path / 'sandbox')


@pytest.fixture
def target_dir(sandbox: InstallerSandbox) -> Path:
    """The directory target mode installs into; it does not exist before the first run."""
    return sandbox.root / 'profile' / 'bin'


def _install(sandbox: InstallerSandbox, channel: FakeReleaseChannel, directory: Path, version: str) -> InstallerRun:
    return sandbox.run({INSTALL_DIR_VARIABLE: str(directory), VERSION_VARIABLE: version}, release_url=channel.url)


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _identity(path: Path) -> tuple[int, int]:
    stat = path.stat()
    return stat.st_dev, stat.st_ino


def _reported_version(binary: Path) -> str:
    result = subprocess.run([str(binary), '--version'], capture_output=True, text=True, timeout=60, check=False)
    assert result.returncode == 0, result.stderr
    return result.stdout.strip()


def _assert_no_machine_install(run: InstallerRun) -> None:
    assert MACHINE_INSTALL_STEP not in run.steps(), run.describe()


def _assert_windows_preparation(run: InstallerRun) -> None:
    """The Git Bash, PowerShell-policy and PATH steps ran, in that order, on Windows; none is recorded elsewhere."""
    preparation = [step for step in run.steps() if step in WINDOWS_PREPARATION]
    assert preparation == (WINDOWS_PREPARATION if WINDOWS else []), run.describe()


class TestInstallIntoDirectory:
    """The release lands in the directory, verified and executable, and nothing lands elsewhere."""

    def test_installs_the_release_into_the_directory_only(
        self, sandbox: InstallerSandbox, target_dir: Path, release_channel: FakeReleaseChannel,
        stub_releases: StubReleases,
    ) -> None:
        release_channel.add_release(RELEASE, stub_releases.payload(RELEASE))
        home_before = tree_snapshot(sandbox.home)

        run = _install(sandbox, release_channel, target_dir, RELEASE)

        assert run.returncode == 0, run.describe()
        binary = target_dir / binary_name()
        manifest_entry = release_channel.manifest(RELEASE)['platforms'][release_channel.platform_path]
        assert _sha256(binary) == manifest_entry['checksum']
        assert sorted(path.name for path in target_dir.iterdir()) == [binary_name()]
        if not WINDOWS:
            assert os.access(binary, os.X_OK)
        assert _reported_version(binary) == f'{RELEASE} (Claude Code)'
        assert release_channel.binary_downloads() == [RELEASE]
        assert str(target_dir) in run.output, run.describe()
        _assert_no_machine_install(run)
        _assert_windows_preparation(run)
        changes = changed_paths(home_before, tree_snapshot(sandbox.home))
        if WINDOWS:
            # The user PATH entry is the one machine-wide write, and the runner records it
            assert changes == set(), changes
        else:
            assert changes <= {'.local', '.local/bin'} | SHELL_PATH_FILES, changes
            assert changes & SHELL_PATH_FILES, changes
        assert not (sandbox.home / '.local' / 'bin' / binary_name()).exists()
        assert not (sandbox.home / '.claude.json').exists()


@pytest.mark.parametrize(
    ('variables', 'named'),
    [
        pytest.param({VERSION_VARIABLE: 'latest'}, VERSION_VARIABLE, id='latest'),
        pytest.param({VERSION_VARIABLE: 'stable'}, VERSION_VARIABLE, id='stable'),
        pytest.param({VERSION_VARIABLE: ''}, VERSION_VARIABLE, id='empty-version'),
        pytest.param({}, VERSION_VARIABLE, id='missing-version'),
        pytest.param({VERSION_VARIABLE: '2.1'}, VERSION_VARIABLE, id='two-components'),
        pytest.param({VERSION_VARIABLE: 'v2.1.900'}, VERSION_VARIABLE, id='prefixed'),
        pytest.param({VERSION_VARIABLE: RELEASE, INSTALL_METHOD_VARIABLE: 'npm'}, INSTALL_METHOD_VARIABLE, id='npm'),
    ],
)
class TestRefusals:
    """A request target mode cannot honor exits 1 before any request or change."""

    def test_refused_before_anything_happens(
        self, variables: dict[str, str], named: str, sandbox: InstallerSandbox, target_dir: Path,
        release_channel: FakeReleaseChannel, stub_releases: StubReleases,
    ) -> None:
        release_channel.add_release(RELEASE, stub_releases.payload(RELEASE))
        home_before = tree_snapshot(sandbox.home)

        run = sandbox.run({INSTALL_DIR_VARIABLE: str(target_dir), **variables}, release_url=release_channel.url)

        assert run.returncode == 1, run.describe()
        assert named in run.output, run.describe()
        assert INSTALL_DIR_VARIABLE in run.output, run.describe()
        assert release_channel.requests == []
        assert run.steps() == [], run.describe()
        assert not target_dir.exists()
        assert changed_paths(home_before, tree_snapshot(sandbox.home)) == set()


class TestSkipPresentRelease:
    """A directory that already holds the release is left as it is, and the machine is still prepared."""

    def test_second_run_downloads_nothing(
        self, sandbox: InstallerSandbox, target_dir: Path, release_channel: FakeReleaseChannel,
        stub_releases: StubReleases,
    ) -> None:
        release_channel.add_release(RELEASE, stub_releases.payload(RELEASE))
        first = _install(sandbox, release_channel, target_dir, RELEASE)
        assert first.returncode == 0, first.describe()
        binary = target_dir / binary_name()
        identity = _identity(binary)
        requests = len(release_channel.requests)
        # The second run prepares the machine again: what the first run wrote is gone
        shutil.rmtree(sandbox.home / '.local', ignore_errors=True)
        for name in SHELL_PATH_FILES:
            (sandbox.home / name).unlink(missing_ok=True)

        second = _install(sandbox, release_channel, target_dir, RELEASE)

        assert second.returncode == 0, second.describe()
        assert len(release_channel.requests) == requests, release_channel.requests
        assert _identity(binary) == identity
        _assert_no_machine_install(second)
        _assert_windows_preparation(second)
        if not WINDOWS:
            assert any((sandbox.home / name).is_file() for name in SHELL_PATH_FILES)
            assert (sandbox.home / '.local' / 'bin').is_dir()


def _start_held_stub(binary: Path, record: Path, hold: Path) -> subprocess.Popen[bytes]:
    """Start the stub release at ``binary`` and wait until it runs, held until ``hold`` exists."""
    env = {**os.environ, STUB_RECORD_VARIABLE: str(record), STUB_HOLD_VARIABLE: str(hold)}
    process = subprocess.Popen([str(binary), 'session'], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    deadline = time.monotonic() + _PROCESS_WAIT_SECONDS
    while not read_stub_runs(record):
        assert process.poll() is None, 'the stub release exited before it was held'
        assert time.monotonic() < deadline, 'the stub release did not start'
        time.sleep(0.1)
    return process


@pytest.fixture
def held_process_cleanup() -> Iterator[list[subprocess.Popen[bytes]]]:
    """Kill every stub process a test leaves running."""
    processes: list[subprocess.Popen[bytes]] = []
    yield processes
    for process in processes:
        if process.poll() is None:
            process.kill()
            process.wait(_PROCESS_WAIT_SECONDS)


class TestReplaceInPlace:
    """A new release replaces the directory's binary as a new file under the same name."""

    def test_new_release_replaces_the_file(
        self, sandbox: InstallerSandbox, target_dir: Path, release_channel: FakeReleaseChannel,
        stub_releases: StubReleases,
    ) -> None:
        release_channel.add_release(RELEASE, stub_releases.payload(RELEASE))
        release_channel.add_release(NEXT_RELEASE, stub_releases.payload(NEXT_RELEASE))
        assert _install(sandbox, release_channel, target_dir, RELEASE).returncode == 0
        binary = target_dir / binary_name()
        identity = _identity(binary)

        run = _install(sandbox, release_channel, target_dir, NEXT_RELEASE)

        assert run.returncode == 0, run.describe()
        assert binary.read_bytes() == stub_releases.payload(NEXT_RELEASE)
        assert _identity(binary) != identity
        assert sorted(path.name for path in target_dir.iterdir()) == [binary_name()]
        assert _reported_version(binary) == f'{NEXT_RELEASE} (Claude Code)'

    def test_running_release_is_replaced_and_keeps_running(
        self, sandbox: InstallerSandbox, target_dir: Path, release_channel: FakeReleaseChannel,
        stub_releases: StubReleases, held_process_cleanup: list[subprocess.Popen[bytes]],
    ) -> None:
        release_channel.add_release(RELEASE, stub_releases.payload(RELEASE))
        release_channel.add_release(NEXT_RELEASE, stub_releases.payload(NEXT_RELEASE))
        assert _install(sandbox, release_channel, target_dir, RELEASE).returncode == 0
        binary = target_dir / binary_name()
        identity = _identity(binary)
        hold = sandbox.root / 'release-hold'
        process = _start_held_stub(binary, sandbox.root / 'stub-runs.jsonl', hold)
        held_process_cleanup.append(process)

        run = _install(sandbox, release_channel, target_dir, NEXT_RELEASE)

        assert run.returncode == 0, run.describe()
        assert binary.read_bytes() == stub_releases.payload(NEXT_RELEASE)
        assert process.poll() is None
        if WINDOWS:
            # Windows refuses to replace a running executable, so it moved aside under its old identity
            moved = target_dir / f'{binary_name()}.old'
            assert moved.is_file(), sorted(path.name for path in target_dir.iterdir())
            assert _identity(moved) == identity
            assert moved.read_bytes() == stub_releases.payload(RELEASE)
        else:
            assert sorted(path.name for path in target_dir.iterdir()) == [binary_name()]
        hold.touch()
        assert process.wait(_PROCESS_WAIT_SECONDS) == 0


@pytest.mark.skipif(not WINDOWS, reason='only Windows leaves the replaced running binary beside the new one')
class TestOldFileSweep:
    """Each run deletes the replaced binaries nothing runs from any more and keeps the one still running."""

    def test_old_files_go_once_nothing_runs_from_them(
        self, sandbox: InstallerSandbox, target_dir: Path, release_channel: FakeReleaseChannel,
        stub_releases: StubReleases, held_process_cleanup: list[subprocess.Popen[bytes]],
    ) -> None:
        release_channel.add_release(RELEASE, stub_releases.payload(RELEASE))
        release_channel.add_release(NEXT_RELEASE, stub_releases.payload(NEXT_RELEASE))
        assert _install(sandbox, release_channel, target_dir, RELEASE).returncode == 0
        binary = target_dir / binary_name()
        hold = sandbox.root / 'release-hold'
        process = _start_held_stub(binary, sandbox.root / 'stub-runs.jsonl', hold)
        held_process_cleanup.append(process)
        assert _install(sandbox, release_channel, target_dir, NEXT_RELEASE).returncode == 0
        moved = target_dir / f'{binary_name()}.old'
        stray = target_dir / f'{binary_name()}.old.3'
        stray.write_bytes(b'a binary an earlier replacement left')

        while_running = _install(sandbox, release_channel, target_dir, NEXT_RELEASE)

        assert while_running.returncode == 0, while_running.describe()
        assert moved.is_file()
        assert not stray.exists()
        hold.touch()
        assert process.wait(_PROCESS_WAIT_SECONDS) == 0

        after_exit = _install(sandbox, release_channel, target_dir, NEXT_RELEASE)

        assert after_exit.returncode == 0, after_exit.describe()
        assert sorted(path.name for path in target_dir.iterdir()) == [binary_name()]
        assert release_channel.binary_downloads() == [RELEASE, NEXT_RELEASE]


class TestFailedDownload:
    """A release that fails verification changes nothing in the directory."""

    def test_checksum_mismatch_keeps_the_previous_release(
        self, sandbox: InstallerSandbox, target_dir: Path, release_channel: FakeReleaseChannel,
        stub_releases: StubReleases,
    ) -> None:
        release_channel.add_release(RELEASE, stub_releases.payload(RELEASE))
        served = stub_releases.payload(NEXT_RELEASE)
        # Same size, one bit different: only the checksum can tell them apart
        release_channel.add_release(NEXT_RELEASE, served, advertised=served[:-1] + bytes([served[-1] ^ 1]))
        assert _install(sandbox, release_channel, target_dir, RELEASE).returncode == 0
        binary = target_dir / binary_name()
        identity = _identity(binary)

        run = _install(sandbox, release_channel, target_dir, NEXT_RELEASE)

        assert run.returncode == 1, run.describe()
        assert 'sha256 mismatch' in run.output, run.describe()
        assert binary.read_bytes() == stub_releases.payload(RELEASE)
        assert _identity(binary) == identity
        assert sorted(path.name for path in target_dir.iterdir()) == [binary_name()]

    def test_missing_release_installs_nothing(
        self, sandbox: InstallerSandbox, target_dir: Path, release_channel: FakeReleaseChannel,
    ) -> None:
        run = _install(sandbox, release_channel, target_dir, RELEASE)

        assert run.returncode == 1, run.describe()
        assert not (target_dir / binary_name()).exists()
        _assert_no_machine_install(run)


# Stand-in for uv in the bootstrap wrappers: record the toolbox variables
# and the arguments of each call, then succeed
UV_ENVIRONMENT_RECORDER = '''\
"""Stand-in for uv: record each call with the toolbox variables it received."""
import json
import os
import sys

variables = {name: value for name, value in os.environ.items() if name.startswith('CLAUDE_CODE_TOOLBOX_')}
with open(os.environ['E2E_UV_CALLS'], 'a', encoding='utf-8') as calls:
    calls.write(json.dumps({'args': sys.argv[1:], 'variables': variables}) + '\\n')
sys.exit(0)
'''
UNIX_UV_SHIM = '''\
#!/usr/bin/env bash
exec "$E2E_PYTHON" "$E2E_UV_RECORDER" "$@"
'''
WINDOWS_UV_SHIM = '@"%E2E_PYTHON%" "%E2E_UV_RECORDER%" %*\r\n'


def _recorder_variables(tmp_path: Path) -> dict[str, str]:
    recorder = tmp_path / 'uv_recorder.py'
    recorder.write_text(UV_ENVIRONMENT_RECORDER, encoding='utf-8')
    return {'E2E_PYTHON': sys.executable, 'E2E_UV_RECORDER': str(recorder), 'E2E_UV_CALLS': str(tmp_path / 'uv-calls.jsonl')}


def _uv_run_calls(tmp_path: Path) -> list[dict[str, Any]]:
    lines = (tmp_path / 'uv-calls.jsonl').read_text(encoding='utf-8').splitlines()
    return [call for call in map(json.loads, lines) if call['args'][:1] == ['run']]


class TestEntryPaths:
    """Every entry path of the installer offers target mode with the same variables."""

    def test_cc_toolbox_install(
        self, sandbox: InstallerSandbox, target_dir: Path, release_channel: FakeReleaseChannel,
        stub_releases: StubReleases,
    ) -> None:
        release_channel.add_release(RELEASE, stub_releases.payload(RELEASE))

        run = sandbox.run(
            {INSTALL_DIR_VARIABLE: str(target_dir), VERSION_VARIABLE: RELEASE},
            release_url=release_channel.url, via_cli=True,
        )

        assert run.returncode == 0, run.describe()
        assert (target_dir / binary_name()).read_bytes() == stub_releases.payload(RELEASE)
        _assert_no_machine_install(run)

    @pytest.mark.parametrize(
        'command',
        [
            pytest.param([sys.executable, '-m', 'scripts.cli', 'install', '--help'], id='cc-toolbox'),
            pytest.param([sys.executable, str(REPO_ROOT / 'scripts' / 'install_claude.py'), '--help'], id='script'),
        ],
    )
    def test_help_names_the_variable(self, command: list[str]) -> None:
        result = subprocess.run(command, cwd=REPO_ROOT, capture_output=True, text=True, timeout=60, check=False)

        assert result.returncode == 0, result.stderr
        assert INSTALL_DIR_VARIABLE in result.stdout

    @pytest.mark.parametrize(
        'command',
        [
            pytest.param([sys.executable, '-m', 'scripts.cli', 'install', '--help'], id='cc-toolbox'),
            pytest.param([sys.executable, str(REPO_ROOT / 'scripts' / 'install_claude.py'), '--help'], id='script'),
        ],
    )
    def test_help_describes_what_target_mode_changes(self, command: list[str]) -> None:
        """The help names the machine preparation target mode keeps and what it leaves out."""
        result = subprocess.run(command, cwd=REPO_ROOT, capture_output=True, text=True, timeout=60, check=False)

        assert result.returncode == 0, result.stderr
        text = ' '.join(result.stdout.split())
        assert 'Git Bash and the PowerShell execution policy on Windows, ~/.local/bin on PATH' in text
        assert 'needs no Node.js or npm' in text
        assert 'never into ~/.local/bin' in text
        assert 'refuses latest and CLAUDE_CODE_TOOLBOX_INSTALL_METHOD=npm' in text

    @pytest.mark.parametrize('platform_dir', UNIX_WRAPPERS)
    def test_unix_wrapper_passes_the_variables(self, platform_dir: str, tmp_path: Path) -> None:
        variables = {INSTALL_DIR_VARIABLE: str(tmp_path / 'bisect' / 'bin'), VERSION_VARIABLE: RELEASE}

        result = run_unix_wrapper(
            tmp_path, unix_install_wrapper(platform_dir), [], {**_recorder_variables(tmp_path), **variables},
            uv_stand_in=UNIX_UV_SHIM,
        )

        assert result.returncode == 0, result.stdout + result.stderr
        calls = _uv_run_calls(tmp_path)
        assert [Path(str(call['args'][-1])).name for call in calls] == ['install_claude.py']
        assert calls[0]['variables'] == {**UNIX_WRAPPER_VARIABLES, **variables}

    @pytest.mark.skipif(not WINDOWS, reason='the PowerShell wrapper runs only on Windows')
    @pytest.mark.parametrize('one_liner', [False, True], ids=['script', 'iex'])
    def test_windows_wrapper_passes_the_variables(self, one_liner: bool, tmp_path: Path) -> None:
        variables = {INSTALL_DIR_VARIABLE: str(tmp_path / 'bisect' / 'bin'), VERSION_VARIABLE: RELEASE}

        result = run_windows_wrapper(
            tmp_path, WINDOWS_INSTALL_WRAPPER, [], {**_recorder_variables(tmp_path), **variables},
            shell='powershell', uv_stand_in=WINDOWS_UV_SHIM, one_liner=one_liner,
        )

        assert result.returncode == 0, result.stdout + result.stderr
        calls = _uv_run_calls(tmp_path)
        assert [Path(str(call['args'][-1])).name for call in calls] == ['install_claude.py']
        assert calls[0]['variables'] == variables
