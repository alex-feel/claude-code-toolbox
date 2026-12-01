"""Processes started from a release file, for the E2E tests of the check that a release file still runs.

The setup lists the running processes to tell whether a profile's release
file is still executed before it removes it. A stub release on Windows is a
native executable (tests/e2e/release_channel_support.py), so a process
started from it is what that listing finds; it waits while the file
STUB_HOLD_VARIABLE names is missing. Elsewhere a stub release is a shell
script that hands over to the test interpreter, which leaves no process
running from the file itself, so a native program copied to the file stands
in for it there: ``perl`` on Linux, ``sleep`` elsewhere. Linux's ``sleep``
can be a multi-call coreutils build that picks the utility it runs from the
name of the file it runs from, so a copy named like a release runs nothing
(``coreutils: unknown program 'claude'``), while ``perl`` runs whatever its
file is called. A stand-in that ends within its first second, or before its
block did, fails the test, because a setup run inside the block then saw no
process running from the file, which says nothing about the setup.
"""

from __future__ import annotations

import contextlib
import os
import secrets
import shutil
import subprocess
import sys
from collections.abc import Generator
from pathlib import Path

import pytest

from tests.e2e.release_channel_support import STUB_HOLD_VARIABLE

# Seconds a process started from a release file may take to end once released
PROCESS_END_SECONDS = 30

# Seconds a stand-in must keep running before its block starts
START_SECONDS = 1


def _stand_in() -> tuple[str, list[str]]:
    """Name the program a POSIX stand-in copies and the arguments that keep it running.

    Returns:
        The program's name and its arguments: perl on Linux, sleep elsewhere.
    """
    if sys.platform.startswith('linux'):
        return 'perl', ['-e', 'sleep 600']
    return 'sleep', ['600']


def make_native(path: Path) -> None:
    """Make ``path`` a native executable a process can run from, except on Windows.

    Args:
        path: A stub release file; on Windows it already is a native
            executable and stays as it is.
    """
    if sys.platform == 'win32':
        return
    name, _ = _stand_in()
    program = shutil.which(name)
    assert program is not None, f'the {name} program is not on PATH'
    shutil.copyfile(program, path)
    path.chmod(0o755)


@contextlib.contextmanager
def running(executable: Path, tmp_path: Path) -> Generator[subprocess.Popen[bytes]]:
    """Run a process from ``executable`` until the block ends.

    Args:
        executable: A held stub release on Windows, the copy make_native()
            makes elsewhere.
        tmp_path: A directory for the file that releases a held stub and for
            the process's standard error.

    Yields:
        The process once it has run for START_SECONDS, ended and waited for
        when the block ends; a process that ends sooner fails the test
        before the block runs.
    """
    token = secrets.token_hex(8)
    errors = tmp_path / f'stand-in-{executable.name}-{token}.err'
    if sys.platform == 'win32':
        release = tmp_path / f'release-{executable.name}-{token}'
        argv = [str(executable), 'session']
        env = {**os.environ, STUB_HOLD_VARIABLE: str(release)}
    else:
        release = None
        argv, env = [str(executable), *_stand_in()[1]], dict(os.environ)
    with errors.open('wb') as stderr:
        process = subprocess.Popen(
            argv, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=stderr,
        )
    try:
        with contextlib.suppress(subprocess.TimeoutExpired):
            process.wait(timeout=START_SECONDS)
        if process.returncode is None:
            yield process
    finally:
        ended = process.poll()
        if release is not None:
            release.write_text('', encoding='utf-8')
        else:
            process.terminate()
        try:
            process.wait(timeout=PROCESS_END_SECONDS)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=PROCESS_END_SECONDS)
        if ended is not None:
            pytest.fail(
                f'the process standing in for a session of {executable} ended with exit code {ended} before the '
                f'block ended, so nothing inside the block ran beside a running session; its standard error: '
                f'{errors.read_text(encoding="utf-8", errors="replace").strip() or "(empty)"}',
            )
