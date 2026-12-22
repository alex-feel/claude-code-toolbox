"""Tests of which commands the winget guard of tests/conftest.py treats as running winget.

The commands are the shapes the scripts hand subprocess: the winget lists of
install_claude.py and the Node.js helpers, the resolved path setup_environment's
run_command starts, a Step 6 dependency through PowerShell or bash, and the
dependency commands the E2E tests use that only mention winget.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from tests.winget_guard import winget_guard


@pytest.mark.parametrize(
    ('args', 'executable'),
    [
        (['winget', 'install', '--id', 'Anthropic.ClaudeCode', '-e', '--version', '2.1.0'], None),
        (['winget', 'upgrade', '--id', 'OpenJS.NodeJS.LTS', '-e'], None),
        ([r'C:\Users\me\AppData\Local\Microsoft\WindowsApps\winget.exe', 'install', '--id', 'Git.Git'], None),
        (['/usr/local/bin/WinGet', '--info'], None),
        ([Path('C:/tools/winget.cmd'), 'install'], None),
        (['anything', 'install'], r'C:\tools\winget.exe'),
        (['powershell', '-NoProfile', '-Command', 'winget install E2E.MachineTool --scope machine'], None),
        (['powershell', '-NoProfile', '-Command', 'Write-Output ok; winget install X'], None),
        (['pwsh', '-Command', "& 'C:\\Program Files\\x\\winget.exe' install X"], None),
        (['bash', '-c', 'set -e && winget install X'], None),
        (['cmd', '/c', 'winget', 'install', 'X'], None),
        ('winget install --id Git.Git', None),
        ('powershell -Command "winget install X"', None),
        (b'winget --version', None),
    ],
)
def test_commands_that_run_winget(args: object, executable: object) -> None:
    """A command whose program is winget, or a shell command line running it, is refused."""
    assert winget_guard.runs_winget(args, executable)


@pytest.mark.parametrize(
    'args',
    [
        ['powershell', '-NoProfile', '-Command', 'Write-Output "winget install --scope machine --log x\\winget.log"'],
        ['powershell', '-Command', r'Get-ChildItem $env:LOCALAPPDATA\Microsoft\WinGet\Links\claude.exe'],
        [r'C:\Users\me\AppData\Local\Microsoft\WinGet\Links\claude.exe', '--version'],
        ['python', '-c', 'import subprocess; subprocess.run(["winget", "install"])'],
        ['npm', 'install', '-g', 'winget-tools'],
        ['bash', '-c', 'echo winget'],
        'echo winget',
        [],
    ],
)
def test_commands_that_only_mention_winget(args: object) -> None:
    """A command that names winget only as data, or a program like winget, starts as before."""
    assert not winget_guard.runs_winget(args)


def test_child_environment_puts_the_guard_first_and_names_the_record(tmp_path: Path) -> None:
    """A child gets the guard directory ahead of the PYTHONPATH it was given, and the record file."""
    record = tmp_path / 'record.jsonl'
    env = {'PYTHONPATH': 'repo-root', 'KEEP': '1'}

    child = winget_guard.guarded_environment(env, record)

    assert child['PYTHONPATH'].split(os.pathsep) == [str(winget_guard.GUARD_DIRECTORY), 'repo-root']
    assert child[winget_guard.RECORD_VARIABLE] == str(record)
    assert child['KEEP'] == '1'
    assert env == {'PYTHONPATH': 'repo-root', 'KEEP': '1'}
    assert winget_guard.guarded_environment(child, record)['PYTHONPATH'] == child['PYTHONPATH']


def test_child_refusal_is_recorded_and_escapes_a_broad_except(tmp_path: Path) -> None:
    """The child callback writes the command to the record and raises past ``except Exception``."""
    record = tmp_path / 'record.jsonl'
    refuse = winget_guard.record_and_refuse(record)

    def _run_like_the_scripts() -> None:
        try:
            refuse('winget install X')
        except Exception:
            pytest.fail('the refusal was caught as an ordinary exception')

    with pytest.raises(winget_guard.RealWingetRefused):
        _run_like_the_scripts()

    assert winget_guard.read_attempts(record) == ['winget install X']
    assert winget_guard.read_attempts(tmp_path / 'absent.jsonl') == []


def test_record_is_read_while_the_test_still_replaces_path_methods(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A test that makes every Path exist, as some installer tests do, leaves the teardown read of an absent record empty."""
    monkeypatch.setattr(Path, 'exists', lambda _self, *_args, **_kwargs: True)

    assert winget_guard.read_attempts(tmp_path / 'absent.jsonl') == []
