"""Run the Claude Code installer as a child process in an isolated home, for E2E tests.

InstallerSandbox gives one test a home directory, a temporary directory
outside it and a record file, and runs tests/e2e/fixtures/installer_child.py
there: a separate interpreter whose home, per-user directories and XDG
directories all lie inside the sandbox home, with none of the shell's
CLAUDE_ variables, and whose machine-wide steps are recorded instead of run
(see that runner). tree_snapshot() and changed_paths() tell a test which
entries of the home a run created, removed or rewrote.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from tests.e2e.fixtures.installer_child import RECORD_VARIABLE
from tests.e2e.fixtures.installer_child import RELEASE_URL_VARIABLE
from tests.e2e.fixtures.installer_child import VIA_CLI_ARGUMENT

REPO_ROOT = Path(__file__).resolve().parents[2]
INSTALLER_CHILD = Path(__file__).resolve().parent / 'fixtures' / 'installer_child.py'

INSTALL_DIR_VARIABLE = 'CLAUDE_CODE_TOOLBOX_INSTALL_DIR'
VERSION_VARIABLE = 'CLAUDE_CODE_TOOLBOX_VERSION'
INSTALL_METHOD_VARIABLE = 'CLAUDE_CODE_TOOLBOX_INSTALL_METHOD'

# A release channel address nothing listens on: a test that names no
# FakeReleaseChannel makes every release request fail instead of reaching the
# release bucket
UNREACHABLE_RELEASE_URL = 'http://127.0.0.1:9'

# Seconds an installer child may run: a real release is a few hundred
# megabytes, downloaded or served locally, then hashed and probed
INSTALLER_TIMEOUT_SECONDS = 600

# Variables a child never inherits: every Claude Code and toolbox setting of
# the shell running the tests, and the sudo marker that would send the
# installer to another user's home
_STRIPPED_PREFIXES = ('CLAUDE_', 'ANTHROPIC_')
_STRIPPED_VARIABLES = ('SUDO_USER',)

# The files the ~/.local/bin PATH step may write on Linux and macOS, relative
# to the home
SHELL_PATH_FILES: frozenset[str] = frozenset({
    '.bashrc', '.bash_profile', '.profile', '.zshenv', '.zprofile', '.zshrc', '.config/fish/config.fish',
})


@dataclass(frozen=True)
class InstallerRun:
    """One finished installer child.

    Attributes:
        returncode: Its exit code.
        output: Its standard output followed by its standard error.
        records: The calls it recorded, in order, the ``start`` record first.
    """

    returncode: int
    output: str
    records: list[dict[str, Any]]

    def steps(self) -> list[str]:
        """Return the name of every recorded call after ``start``, in order."""
        return [record['step'] for record in self.records if record['step'] != 'start']

    def received_variables(self) -> dict[str, str]:
        """Return the CLAUDE_CODE_TOOLBOX_ variables the child received."""
        return dict(self.records[0]['variables'])

    def describe(self) -> str:
        """Return the exit code, the recorded calls and the output, for assertion messages."""
        return f'returncode={self.returncode}\nrecords={self.records!r}\noutput:\n{self.output}'


class InstallerSandbox:
    """A home, a temporary directory and a record file for installer children of one test."""

    def __init__(self, root: Path) -> None:
        """Create the sandbox directories under ``root``.

        Args:
            root: An empty directory owned by the test.
        """
        self.root = root
        self.home = root / 'home'
        self.temp = root / 'temp'
        self.record = root / 'installer-record.jsonl'
        for directory in (
            self.home / 'AppData' / 'Local', self.home / 'AppData' / 'Roaming', self.home / '.config',
            self.home / '.cache', self.temp,
        ):
            directory.mkdir(parents=True, exist_ok=True)

    def environment(self, variables: Mapping[str, str], *, release_url: str | None = None) -> dict[str, str]:
        """Return the environment of an installer child.

        Args:
            variables: Toolbox variables to set, such as
                CLAUDE_CODE_TOOLBOX_INSTALL_DIR.
            release_url: Base URL standing in for the release bucket, or
                None to leave the child the RELEASE_URL_VARIABLE the calling
                process holds: inside a test body the address nothing
                listens on that installer_record sets, and the real bucket
                only where the variable is unset, as in the session-scoped
                second_release fixture, which is set up before it.

        Returns:
            The inherited environment without the shell's Claude Code
            settings, with the home, per-user, XDG and temporary
            directories in the sandbox and the record file named.
        """
        env = {
            name: value for name, value in os.environ.items()
            if not name.upper().startswith(_STRIPPED_PREFIXES) and name.upper() not in _STRIPPED_VARIABLES
        }
        env.update({
            'HOME': str(self.home),
            'USERPROFILE': str(self.home),
            'APPDATA': str(self.home / 'AppData' / 'Roaming'),
            'LOCALAPPDATA': str(self.home / 'AppData' / 'Local'),
            'XDG_CONFIG_HOME': str(self.home / '.config'),
            'XDG_CACHE_HOME': str(self.home / '.cache'),
            'XDG_DATA_HOME': str(self.home / '.local' / 'share'),
            'XDG_STATE_HOME': str(self.home / '.local' / 'state'),
            'TEMP': str(self.temp),
            'TMP': str(self.temp),
            'TMPDIR': str(self.temp),
            'PYTHONPATH': str(REPO_ROOT),
            RECORD_VARIABLE: str(self.record),
        })
        if sys.platform != 'win32':
            # The ~/.local/bin PATH step creates the profile of the login shell
            # SHELL names, so a run without the variable would write nothing
            env.setdefault('SHELL', '/bin/bash')
        if release_url is not None:
            env[RELEASE_URL_VARIABLE] = release_url
        env.update(variables)
        return env

    def run(
        self,
        variables: Mapping[str, str],
        *,
        release_url: str | None = None,
        via_cli: bool = False,
        timeout: float = INSTALLER_TIMEOUT_SECONDS,
    ) -> InstallerRun:
        """Run the installer child and return what it did.

        Args:
            variables: Toolbox variables to set.
            release_url: Base URL standing in for the release bucket.
            via_cli: Run through the cc-toolbox dispatcher instead of
                install_claude.main().
            timeout: Seconds before the child is killed.

        Returns:
            The finished run with the calls it recorded.
        """
        recorded_before = len(read_records(self.record))
        command = [sys.executable, str(INSTALLER_CHILD)]
        if via_cli:
            command.append(VIA_CLI_ARGUMENT)
        result = subprocess.run(
            command,
            env=self.environment(variables, release_url=release_url),
            cwd=self.root,
            capture_output=True,
            text=True,
            encoding='utf-8',
            errors='replace',
            timeout=timeout,
            check=False,
        )
        return InstallerRun(
            returncode=result.returncode,
            output=result.stdout + result.stderr,
            records=read_records(self.record)[recorded_before:],
        )


def read_records(record: Path) -> list[dict[str, Any]]:
    """Return every call the installer children recorded into ``record``, oldest first.

    Args:
        record: The file RECORD_VARIABLE named.

    Returns:
        One dict per recorded call; a ``start`` record opens each child's
        calls. Empty when no child recorded into the file.
    """
    if not record.is_file():
        return []
    return [json.loads(line) for line in record.read_text(encoding='utf-8').splitlines() if line]


def tree_snapshot(root: Path) -> dict[str, tuple[str, int, int]]:
    """Return every entry below ``root`` with its kind, size and modification time.

    Args:
        root: The directory to walk.

    Returns:
        A mapping of each path relative to ``root``, in POSIX form, to
        ``('dir', 0, 0)`` or ``('file', size, st_mtime_ns)``.
    """
    snapshot: dict[str, tuple[str, int, int]] = {}
    for directory, directory_names, file_names in os.walk(root):
        base = Path(directory)
        for name in directory_names:
            snapshot[(base / name).relative_to(root).as_posix()] = ('dir', 0, 0)
        for name in file_names:
            path = base / name
            stat = path.lstat()
            snapshot[path.relative_to(root).as_posix()] = ('file', stat.st_size, stat.st_mtime_ns)
    return snapshot


def changed_paths(before: Mapping[str, tuple[str, int, int]], after: Mapping[str, tuple[str, int, int]]) -> set[str]:
    """Return the entries a run created, removed or rewrote, given snapshots taken around it."""
    return {path for path in before.keys() | after.keys() if before.get(path) != after.get(path)}
