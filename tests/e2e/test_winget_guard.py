"""E2E tests that no test can start winget, in its own process or in a child.

winget writes the registration of a package it installs into the real user
registry, which a test's redirected home does not cover, so a test that
reaches winget leaves a package registration behind after its temporary home
is gone. tests/conftest.py therefore fails every test whose process, or any
process it starts, tries to run winget.

Each test runs its own pytest session through pytester over one inner module
whose tests try to run a stand-in program named winget, by its absolute path,
through every route the scripts have: run_command of each module,
subprocess directly (also inside a broad except), a shell command line, and a
child interpreter. The stand-in appends its first argument to calls.log
beside it, so the log shows which attempts actually started a process. With
the tests/conftest.py guard in the inner conftest every attempt fails its test
and starts nothing, except in the test marked real_winget and in the test that
replaces the process starter itself; without the guard every attempt runs the
stand-in, which shows the inner tests really reach it. This module carries
real_winget, because the guard under test runs inside the inner sessions and
the outer one would refuse the stand-in they start.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.real_winget

STAND_IN_VARIABLE = 'CCT_TEST_WINGET_STAND_IN'

_INNER_TESTS = '''
import os
import subprocess
import sys

import pytest

from scripts import install_claude
from scripts import setup_environment

STAND_IN = os.environ['CCT_TEST_WINGET_STAND_IN']


def test_setup_environment_run_command() -> None:
    setup_environment.run_command([STAND_IN, 'setup-run-command'])


def test_install_claude_run_command() -> None:
    install_claude.run_command([STAND_IN, 'install-run-command'])


def test_subprocess_directly() -> None:
    subprocess.run([STAND_IN, 'subprocess'], check=False)


def test_subprocess_inside_a_broad_except() -> None:
    try:
        subprocess.run([STAND_IN, 'broad-except'], check=False)
    except Exception:
        pass


def test_shell_command_line() -> None:
    if sys.platform == 'win32':
        command = ['powershell', '-NoProfile', '-Command', f"& '{STAND_IN}' shell"]
    else:
        command = ['sh', '-c', f"'{STAND_IN}' shell"]
    subprocess.run(command, check=False)


def test_child_interpreter() -> None:
    code = f'import subprocess; subprocess.run([{STAND_IN!r}, "child"], check=False)'
    subprocess.run([sys.executable, '-c', code], check=False, capture_output=True)


def test_grandchild_with_an_environment_of_its_own() -> None:
    grandchild = f'import subprocess; subprocess.run([{STAND_IN!r}, "grandchild"], check=False)'
    child = (
        'import os, subprocess, sys\\n'
        "env = {k: v for k, v in os.environ.items() if k not in ('PYTHONPATH', 'CCT_TEST_WINGET_RECORD')}\\n"
        f'subprocess.run([sys.executable, "-c", {grandchild!r}], env=env, check=False)\\n'
    )
    subprocess.run([sys.executable, '-c', child], check=False, capture_output=True)


@pytest.mark.real_winget
def test_marked() -> None:
    assert subprocess.run([STAND_IN, 'marked'], check=False).returncode == 0


def test_replaced_starter(monkeypatch: pytest.MonkeyPatch) -> None:
    started: list[list[str]] = []

    def _record(command: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
        started.append(command)
        return subprocess.CompletedProcess(command, 0, '', '')

    monkeypatch.setattr(subprocess, 'run', _record)
    install_claude.run_command(['winget', 'install', '--id', 'Anthropic.ClaudeCode'])
    assert started == [['winget', 'install', '--id', 'Anthropic.ClaudeCode']]
'''

_INNER_CONFTEST_GUARDED = '''
from tests.conftest import _guard_real_winget
from tests.conftest import _winget_record_dir


def pytest_configure(config):
    config.addinivalue_line('markers', 'real_winget: reach winget')
'''

_INNER_CONFTEST_UNGUARDED = '''
def pytest_configure(config):
    config.addinivalue_line('markers', 'real_winget: reach winget')
'''

_INNER_ARGS = ('-p', 'no:cacheprovider', '-W', 'error')

_ATTEMPTS = [
    'setup-run-command', 'install-run-command', 'subprocess', 'broad-except', 'shell', 'child', 'grandchild', 'marked',
]


def _write_stand_in(directory: Path) -> Path:
    """Write a program named winget that appends its first argument to calls.log beside it."""
    directory.mkdir()
    if sys.platform == 'win32':
        program = directory / 'winget.cmd'
        program.write_text('@echo %1>>"%~dp0calls.log"\r\n', encoding='utf-8')
    else:
        program = directory / 'winget'
        program.write_text('#!/bin/sh\necho "$1" >> "$(dirname "$0")/calls.log"\n', encoding='utf-8')
        program.chmod(0o755)
    return program


def _calls(program: Path) -> list[str]:
    log = program.parent / 'calls.log'
    if not log.exists():
        return []
    return [line.strip() for line in log.read_text(encoding='utf-8').splitlines() if line.strip()]


@pytest.fixture
def stand_in(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A winget stand-in the inner tests find through STAND_IN_VARIABLE."""
    program = _write_stand_in(tmp_path / 'stand-in')
    monkeypatch.setenv(STAND_IN_VARIABLE, str(program))
    return program


def test_guard_fails_every_attempt_and_starts_nothing(pytester: pytest.Pytester, stand_in: Path) -> None:
    """Each route fails its test, a child's attempt fails it at teardown, and only the marked test runs winget."""
    pytester.makeconftest(_INNER_CONFTEST_GUARDED)
    pytester.makepyfile(test_inner=_INNER_TESTS)

    result = pytester.runpytest(*_INNER_ARGS)

    result.assert_outcomes(passed=4, failed=5, errors=2)
    result.stdout.fnmatch_lines_random([
        '*FAILED*test_setup_environment_run_command*',
        '*FAILED*test_install_claude_run_command*',
        '*FAILED*test_subprocess_directly*',
        '*FAILED*test_subprocess_inside_a_broad_except*',
        '*FAILED*test_shell_command_line*',
        '*ERROR*test_child_interpreter*',
        '*ERROR*test_grandchild_with_an_environment_of_its_own*',
    ])
    result.stdout.fnmatch_lines(['*the test started winget*'])
    result.stdout.fnmatch_lines(['*a process the test started tried to run winget*child*'])
    result.stdout.fnmatch_lines(['*a process the test started tried to run winget*grandchild*'])
    assert _calls(stand_in) == ['marked']


def test_without_the_guard_every_attempt_reaches_the_stand_in(pytester: pytest.Pytester, stand_in: Path) -> None:
    """Without the guard the same inner tests all pass and every attempt runs the stand-in."""
    pytester.makeconftest(_INNER_CONFTEST_UNGUARDED)
    pytester.makepyfile(test_inner=_INNER_TESTS)

    result = pytester.runpytest(*_INNER_ARGS)

    result.assert_outcomes(passed=9)
    assert sorted(_calls(stand_in)) == sorted(_ATTEMPTS)
