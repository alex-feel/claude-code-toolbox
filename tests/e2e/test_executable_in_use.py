"""E2E tests of the process listing that tells whether a profile's release file still runs.

executable_in_use() reads the running processes of the machine the suite
runs on: /proc on Linux, the path each process was started from on macOS,
Win32_Process on Windows. Each test starts a native process from a file of
its own (tests/e2e/release_process_support.py) and asks about that file, a
copy of it or a hard link of it while the process runs and after it ended.
"""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

import pytest

from scripts import setup_environment
from tests.e2e.release_channel_support import StubReleases
from tests.e2e.release_channel_support import binary_name
from tests.e2e.release_process_support import make_native
from tests.e2e.release_process_support import running

VERSION = '2.1.900'


def _release_file(directory: Path, stub_releases: StubReleases) -> Path:
    """Write a native executable named like a release file into ``directory``."""
    path = stub_releases.write(directory / binary_name(), VERSION)
    make_native(path)
    return path


def test_file_a_process_runs_from_is_in_use_until_the_process_ends(
    tmp_path: Path, stub_releases: StubReleases,
) -> None:
    """While a process runs from the file the listing finds it; once the process ended it does not."""
    path = _release_file(tmp_path / 'profile' / 'bin', stub_releases)

    with running(path, tmp_path):
        during = setup_environment.executable_in_use(path)

    assert during is True
    assert setup_environment.executable_in_use(path) is False


def test_file_no_process_runs_from_is_not_in_use(tmp_path: Path, stub_releases: StubReleases) -> None:
    """A copy of a running file is another file: a process running the original does not run the copy."""
    path = _release_file(tmp_path / 'first' / 'bin', stub_releases)
    copy = tmp_path / 'second' / 'bin' / path.name
    copy.parent.mkdir(parents=True)
    shutil.copy2(path, copy)

    with running(path, tmp_path):
        assert setup_environment.executable_in_use(copy) is False


def test_hard_link_no_process_started_from_is_not_in_use(tmp_path: Path, stub_releases: StubReleases) -> None:
    """A hard link of a running file is another name of it: a process started through one name does not run the other."""
    path = _release_file(tmp_path / 'first' / 'bin', stub_releases)
    link = tmp_path / 'second' / 'bin' / path.name
    link.parent.mkdir(parents=True)
    os.link(path, link)
    assert os.path.samefile(path, link)

    with running(path, tmp_path):
        assert setup_environment.executable_in_use(path) is True
        assert setup_environment.executable_in_use(link) is False


@pytest.mark.skipif(sys.platform != 'win32', reason='only Windows gives a path a second, short spelling')
def test_short_and_long_spellings_name_one_file(tmp_path: Path, stub_releases: StubReleases) -> None:
    """A process started through the 8.3 short spelling runs the file its long spelling names, and the reverse."""
    path = _release_file(tmp_path / 'long profile name' / 'bin', stub_releases)
    short = setup_environment._windows_short_path(path)
    if short is None or str(short).casefold() == str(path).casefold():
        pytest.skip('the volume of the temporary directory makes no 8.3 short names')

    with running(short, tmp_path):
        assert setup_environment.executable_in_use(path) is True
    with running(path, tmp_path):
        assert setup_environment.executable_in_use(short) is True
