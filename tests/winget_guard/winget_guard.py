"""Keep a test process, and every Python process it starts, from running winget.

winget writes the registration of each package it installs into the real
user registry, which no redirected home of a test covers, so a test that
reaches winget leaves a registration behind after its temporary home is gone.

Every process the subprocess module starts goes through
``subprocess.Popen._execute_child`` (STARTER), and both scripts start their
commands through that module. guard_process_starts() returns a replacement for it that calls an
``on_attempt`` callback, before anything starts, for a command whose program
is winget or that hands a shell a command line running winget, and that
starts every other command with this directory first on PYTHONPATH and
RECORD_VARIABLE naming the record file. A Python child therefore imports the
sitecustomize module beside this one at startup, which installs the same
replacement with record_and_refuse() as its callback: an attempt in a child is
written to the record file, which the test reads at teardown, and refused
with RealWingetRefused, which no ``except Exception`` catches.

This module uses only the standard library, because a child interpreter
imports it before anything else is importable.
"""

from __future__ import annotations

import json
import os
import re
import shlex
import subprocess
from collections.abc import Callable
from collections.abc import Mapping
from collections.abc import Sequence
from pathlib import Path
from typing import Any
from typing import NoReturn

RECORD_VARIABLE = 'CCT_TEST_WINGET_RECORD'
GUARD_DIRECTORY = Path(__file__).resolve().parent
STARTER = '_execute_child'

_EXECUTABLE_SUFFIXES = ('.exe', '.cmd', '.bat', '.com')
_SHELLS = frozenset({'bash', 'sh', 'dash', 'zsh', 'fish', 'cmd', 'powershell', 'pwsh'})
_WINGET = r'winget(?:\.(?:exe|cmd|bat|com))?'
# winget in the position of a command: at the start of the text or after a
# command separator, optionally behind the PowerShell call operator, by bare
# name or as the last component of a path, quoted or not. A word that only
# mentions winget, such as an argument of Write-Output, is not a command.
_COMMAND_POSITION = re.compile(
    r'(?:^|[;&|({\n])\s*(?:&\s*)?'
    rf'''(?:(?P<quote>["'])(?:[^"']*[\\/])?{_WINGET}(?P=quote)'''
    rf'''|(?:[^\s"';&|(){{}}]*[\\/])?{_WINGET}(?=$|[\s;&|)}}]))''',
    re.IGNORECASE,
)

ExecuteChild = Callable[..., Any]


class RealWingetRefused(BaseException):
    """Raised in a child process in place of starting winget.

    It derives from BaseException so that the code under test, which catches
    Exception or OSError around the commands it runs, cannot treat the
    refusal as an ordinary failed command.
    """


def _text(value: object) -> str:
    if isinstance(value, (bytes, os.PathLike)):
        return os.fsdecode(value)
    return str(value)


def _program_name(program: str) -> str:
    name = re.split(r'[\\/]', program.strip().strip('"\''))[-1].lower()
    for suffix in _EXECUTABLE_SUFFIXES:
        if name.endswith(suffix):
            return name[: -len(suffix)]
    return name


def _words_run_winget(words: Sequence[str]) -> bool:
    if not words:
        return False
    name = _program_name(words[0])
    if name == 'winget':
        return True
    if name in _SHELLS:
        return any(_COMMAND_POSITION.search(word) for word in words[1:])
    return False


def runs_winget(args: object, executable: object = None) -> bool:
    """Tell whether a command, as Popen receives it, would run winget.

    Args:
        args: The ``args`` Popen received: a sequence of words or one string.
        executable: The ``executable`` Popen received, or None.

    Returns:
        True when the program is winget, or the program is a shell whose
        command line runs winget; a string command (``shell=True``) also
        counts when it runs winget itself.
    """
    if executable is not None and _program_name(_text(executable)) == 'winget':
        return True
    if isinstance(args, (str, bytes, os.PathLike)):
        text = _text(args)
        if _COMMAND_POSITION.search(text):
            return True
        try:
            words = [word.strip('"\'') for word in shlex.split(text, posix=False)]
        except ValueError:
            return False
        return _words_run_winget(words)
    if isinstance(args, Sequence):
        return _words_run_winget([_text(word) for word in args])
    return False


def describe(args: object) -> str:
    """Render a command as Popen received it, for a failure message."""
    if isinstance(args, (str, bytes, os.PathLike)):
        return _text(args)
    if isinstance(args, Sequence):
        return ' '.join(_text(word) for word in args)
    return repr(args)


def guarded_environment(env: object, record: Path) -> dict[Any, Any]:
    """Return the environment of a child: this directory first on PYTHONPATH, the record file named.

    Args:
        env: The ``env`` Popen received, or None for the inherited environment.
        record: The record file a child writes its winget attempts to.

    Returns:
        A copy of the environment the child would get, with the guard added.
    """
    child: dict[Any, Any] = dict(env) if isinstance(env, Mapping) else dict(os.environ)
    existing = child.get('PYTHONPATH', '')
    entries = [entry for entry in existing.split(os.pathsep) if entry]
    if not entries or entries[0] != str(GUARD_DIRECTORY):
        entries.insert(0, str(GUARD_DIRECTORY))
    child['PYTHONPATH'] = os.pathsep.join(entries)
    child[RECORD_VARIABLE] = str(record)
    return child


def guard_process_starts(on_attempt: Callable[[str], None], record: Path) -> ExecuteChild:
    """Return a replacement for subprocess.Popen._execute_child that guards every process start.

    Args:
        on_attempt: Called with the command before a winget start; it must
            raise, so that nothing starts.
        record: The record file every child is told to write its attempts to.

    Returns:
        The replacement, which wraps the current ``_execute_child``.
    """
    original: ExecuteChild = getattr(subprocess.Popen, STARTER)

    def _execute_child(self: subprocess.Popen[Any], args: object, executable: object, *rest: object) -> object:
        if runs_winget(args, executable):
            on_attempt(describe(args))
        # Popen passes preexec_fn, close_fds, pass_fds and cwd ahead of env
        before_env, env, after_env = rest[:4], rest[4], rest[5:]
        return original(self, args, executable, *before_env, guarded_environment(env, record), *after_env)

    return _execute_child


def record_and_refuse(record: Path) -> Callable[[str], NoReturn]:
    """Return the child's callback: write the attempt to the record file, then refuse it."""

    def _refuse(command: str) -> NoReturn:
        with record.open('a', encoding='utf-8') as handle:
            handle.write(json.dumps({'pid': os.getpid(), 'command': command}) + '\n')
        raise RealWingetRefused(f'a test process tried to run winget: {command}')

    return _refuse


def read_attempts(record: Path) -> list[str]:
    """Read the commands children recorded.

    The file is read line by line through the built-in open(), because a test
    may still have pathlib.Path methods such as exists() replaced when its
    teardown reads the record.

    Returns:
        The recorded commands, oldest first; none when the file does not exist.
    """
    try:
        with open(record, encoding='utf-8') as handle:
            lines = list(handle)
    except FileNotFoundError:
        return []
    return [json.loads(line)['command'] for line in lines if line.strip()]


def install_from_environment() -> None:
    """Guard this interpreter when the process that started it named a record file."""
    record = os.environ.get(RECORD_VARIABLE)
    if not record:
        return
    path = Path(record)
    setattr(subprocess.Popen, STARTER, guard_process_starts(record_and_refuse(path), path))
