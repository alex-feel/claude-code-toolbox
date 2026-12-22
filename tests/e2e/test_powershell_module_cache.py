"""The module cache of a PowerShell a test starts stays out of the checkout.

Windows PowerShell writes its module analysis cache below its working
directory when the home it runs under holds no local application data
folder, as the redirected home of a test does. The session fixture
``_keep_powershell_module_cache_in_temp`` of tests/conftest.py names the
cache file through PSModuleAnalysisCachePath instead. These tests show that
every test runs with the variable set and that Windows PowerShell follows it.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from tests.conftest import POWERSHELL_MODULE_CACHE_VARIABLE

# Looking up a command no module exports makes PowerShell analyze the installed
# modules, which is what it caches. It writes the cache some seconds later, so
# the session stays until the file the variable names exists, for a minute at most.
_LOOK_UP_THEN_WAIT_FOR_THE_CACHE = (
    'Get-Command no-such-command-e2e -ErrorAction SilentlyContinue | Out-Null; '
    '$deadline = (Get-Date).AddSeconds(60); '
    f'while (-not (Test-Path -LiteralPath $env:{POWERSHELL_MODULE_CACHE_VARIABLE}) -and (Get-Date) -lt $deadline) '
    '{ Start-Sleep -Milliseconds 250 }'
)


def test_every_test_runs_with_the_cache_file_in_the_session_temporary_directory(
    tmp_path_factory: pytest.TempPathFactory,
) -> None:
    """The process environment names a cache file below the session's temporary directory."""
    cache = Path(os.environ[POWERSHELL_MODULE_CACHE_VARIABLE])

    assert cache.name == 'ModuleAnalysisCache'
    assert cache.is_relative_to(tmp_path_factory.getbasetemp())


@pytest.mark.skipif(sys.platform != 'win32', reason='Windows PowerShell resolves its cache folder from USERPROFILE')
def test_windows_powershell_under_a_redirected_home_writes_its_cache_where_the_variable_says(tmp_path: Path) -> None:
    """A session under a home without application data writes the named file and nothing into its working directory."""
    powershell = shutil.which('powershell')
    if powershell is None:
        pytest.skip('Windows PowerShell is not installed')
    home = tmp_path / 'home'
    home.mkdir()
    working_directory = tmp_path / 'work'
    working_directory.mkdir()
    cache = tmp_path / 'cache' / 'ModuleAnalysisCache'
    env = {**os.environ, 'USERPROFILE': str(home), POWERSHELL_MODULE_CACHE_VARIABLE: str(cache)}

    completed = subprocess.run(
        [powershell, '-NoProfile', '-NonInteractive', '-Command', _LOOK_UP_THEN_WAIT_FOR_THE_CACHE],
        env=env, cwd=working_directory, capture_output=True, text=True, timeout=100, check=False,
    )

    assert completed.returncode == 0, f'PowerShell failed:\nstdout: {completed.stdout}\nstderr: {completed.stderr}'
    assert cache.is_file(), 'PowerShell wrote no module cache at the path the variable names'
    left_behind = sorted(path.relative_to(working_directory).as_posix() for path in working_directory.rglob('*'))
    assert not left_behind, f'PowerShell wrote into its working directory: {left_behind}'
