"""E2E tests of the process that stands in for a session running a release file.

The in-use tests of a profile's release file (tests/e2e/test_executable_in_use.py,
tests/e2e/test_profile_release_lifecycle.py) rest on a process that runs
from the file for the whole ``running()`` block. These tests show that the
stand-in, started from a file named like a release, keeps running inside the
block, and that a stand-in that ends at once, or inside the block, fails the
test with its exit code instead of letting the test read a setup run that
saw no running process as a verdict on the setup.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from tests.e2e.release_channel_support import StubReleases
from tests.e2e.release_channel_support import binary_name
from tests.e2e.release_process_support import make_native
from tests.e2e.release_process_support import running

VERSION = '2.1.900'

# Seconds the stand-in must keep running inside the block
STAY_SECONDS = 2


def _release_file(tmp_path: Path, stub_releases: StubReleases) -> Path:
    """Write a native executable named like a release file, the way the in-use tests do."""
    path = stub_releases.write(tmp_path / 'profile' / 'bin' / binary_name(), VERSION)
    make_native(path)
    return path


def test_stand_in_runs_until_the_block_ends(tmp_path: Path, stub_releases: StubReleases) -> None:
    """A process started from a file named like a release keeps running inside the block and ends with it."""
    path = _release_file(tmp_path, stub_releases)

    with running(path, tmp_path) as process, pytest.raises(subprocess.TimeoutExpired):
        process.wait(timeout=STAY_SECONDS)

    assert process.returncode is not None, 'the block ends the process it started'


def _end_inside_the_block(path: Path, tmp_path: Path) -> None:
    """Run a block whose stand-in ends before the block does."""
    with running(path, tmp_path) as process:
        process.kill()
        process.wait()


def test_block_fails_when_the_stand_in_ended_before_it(tmp_path: Path, stub_releases: StubReleases) -> None:
    """A stand-in that is gone when the block ends fails the test and names its exit code."""
    path = _release_file(tmp_path, stub_releases)

    with pytest.raises(pytest.fail.Exception, match=r'ended with exit code -?\d+ before the block ended'):
        _end_inside_the_block(path, tmp_path)


@pytest.mark.skipif(sys.platform == 'win32', reason='a held stub release on Windows runs until its block releases it')
def test_stand_in_that_ends_at_once_fails_before_the_block_runs(tmp_path: Path, stub_releases: StubReleases) -> None:
    """A release file whose process ends at once fails the test before the block's body runs."""
    path = stub_releases.write(tmp_path / 'profile' / 'bin' / binary_name(), VERSION)
    program = shutil.which('true')
    assert program is not None, 'the true program is not on PATH'
    shutil.copyfile(program, path)
    path.chmod(0o755)
    body_ran = []

    with (
        pytest.raises(pytest.fail.Exception, match=r'ended with exit code \d+ before the block ended'),
        running(path, tmp_path),
    ):
        body_ran.append(True)

    assert not body_ran, 'the block body ran beside a process that had already ended'
