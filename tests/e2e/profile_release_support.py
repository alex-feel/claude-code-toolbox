"""Helpers for the E2E tests that install a profile running its own Claude Code release through main().

A configuration with ``claude-code-binary: profile`` gives its isolated
profile a release of its own at ``<profile>/bin/claude[.exe]``. The tests
run main() in an isolated home against a FakeReleaseChannel the setup and
its installer children read (the setup_release_channel fixture), with stub
releases from StubReleases standing in for real ones; Step 1 runs the real
installer in target mode as the confined installer child the installer_record
fixture names (see tests/e2e/fixtures/installer_child.py).
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any

import pytest

from scripts import setup_environment
from tests.e2e.installer_child_support import read_records
from tests.e2e.validators import validate_launcher_runs_profile_release

BINARY_NAME = 'claude.exe' if sys.platform == 'win32' else 'claude'
# The arguments of a run that installs without asking and without elevation
INSTALL = ['--yes', '--no-admin']
MACHINE_ROW = 'Machine Claude Code binary: left unchanged'
RECORD_FIELDS = ('version', 'requested', 'path', 'owner', 'identity')
# Every name a claude on PATH can have
CLAUDE_NAMES = ('claude', 'claude.exe', 'claude.cmd', 'claude.bat', 'claude.ps1')
# The variable that turns --skip-install on, and the clearing a command the
# setup names carries while it is 1
SKIP_INSTALL_VARIABLE = 'CLAUDE_CODE_TOOLBOX_SKIP_INSTALL'
CLEARING = (
    f', after clearing {SKIP_INSTALL_VARIABLE} (unset {SKIP_INSTALL_VARIABLE}, '
    f'or Remove-Item Env:{SKIP_INSTALL_VARIABLE} in PowerShell)'
)


def profile_config(version: object = '2.1.900', *, name: str | None = 'own', **extra: Any) -> dict[str, Any]:
    """Return the configuration of an isolated profile that runs its own release.

    Args:
        version: The claude-code-version value; None leaves the key out.
        name: The profile's command name; None leaves command-names out,
            for a run that names it with --command-names.
        **extra: Further top-level keys.

    Returns:
        The configuration.
    """
    config: dict[str, Any] = {'name': 'Own Release', 'claude-code-binary': 'profile'}
    if name is not None:
        config['command-names'] = [name]
    if version is not None:
        config['claude-code-version'] = version
    config.update(extra)
    return config


def path_without_claude() -> list[str]:
    """Return the PATH entries that hold no claude, so a child run cannot reach the machine's own binary."""
    return [
        entry for entry in os.environ['PATH'].split(os.pathsep)
        if entry and not any((Path(entry) / name).exists() for name in CLAUDE_NAMES)
    ]


def release_binary(claude_dir: Path, name: str = 'own') -> Path:
    """Return the file the profile ``name`` runs its own release from."""
    return claude_dir / name / 'bin' / BINARY_NAME


def output(capsys: pytest.CaptureFixture[str]) -> str:
    """Return everything the run printed, with Windows line endings normalized."""
    captured = capsys.readouterr()
    return (captured.out + captured.err).replace('\r\n', '\n')


def installer_starts(record: Path) -> list[dict[str, str]]:
    """Return the CLAUDE_CODE_TOOLBOX_ variables each installer child received, one dict per child."""
    return [dict(entry['variables']) for entry in read_records(record) if entry['step'] == 'start']


def installer_steps(record: Path) -> list[str]:
    """Return every machine-wide step the installer children recorded, in order."""
    return [str(entry['step']) for entry in read_records(record) if entry['step'] != 'start']


def launcher_errors(profile_dir: Path, binary: Path | None) -> list[str]:
    """Check that the profile's launch.sh starts ``binary``, or the machine's binary when it is None."""
    spelled = setup_environment._spell_posix_path(binary) if binary is not None else None
    return validate_launcher_runs_profile_release(
        profile_dir / 'launch.sh', binary=spelled, windows=sys.platform == 'win32',
    )


def expected_record(version: str, requested: str, binary: Path, owner: str) -> dict[str, str]:
    """Return the claude_code_binary record a manifest holds for a profile that runs ``binary``."""
    identity = setup_environment.release_file_identity(binary)
    assert identity is not None, f'{binary} does not exist'
    return {'version': version, 'requested': requested, 'path': str(binary), 'owner': owner, 'identity': identity}
