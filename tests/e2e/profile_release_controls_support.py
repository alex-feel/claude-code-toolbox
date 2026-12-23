"""Helpers for the E2E tests of the update controls of a profile that runs its own Claude Code release.

A profile with ``claude-code-binary: profile`` holds its release with
controls in its own files: ``autoUpdates`` and ``autoInstallIdeExtension``
false and ``installMethod`` native in its ``.claude.json``, the three
environment controls in the ``env`` block of its ``config.json``. It sets
no control in the OS environment. The tests install such profiles through
main() in an isolated home from a stub release already in place (with
``--skip-install``, so Step 1 only checks the file), next to profiles that
run the machine's binary, and read what each run wrote.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest

from tests.e2e.profile_release_support import INSTALL
from tests.e2e.profile_release_support import profile_config
from tests.e2e.profile_release_support import release_binary
from tests.e2e.profile_support import run_main
from tests.e2e.profile_support import write_config
from tests.e2e.release_channel_support import StubReleases

# The environment controls and the value that switches each on
CONTROL_VALUES = {'DISABLE_AUTOUPDATER': '1', 'DISABLE_UPDATES': '1', 'CLAUDE_CODE_IDE_SKIP_AUTO_INSTALL': '1'}
CONTROLS = tuple(CONTROL_VALUES)
# What an own-release run writes into the profile's .claude.json
PROFILE_CLAUDE_JSON = {'autoUpdates': False, 'autoInstallIdeExtension': False, 'installMethod': 'native'}
EXPORT_ROW = '[auto] launch.sh: export DISABLE_AUTOUPDATER=1 DISABLE_UPDATES=1 CLAUDE_CODE_IDE_SKIP_AUTO_INSTALL=1'
PLUGIN_VARIABLE = 'FORCE_AUTOUPDATE_PLUGINS'
MACHINE_PIN = '2.1.80'
_ANSI = re.compile(r'\x1b\[[0-9;]*m')


def printed(capsys: pytest.CaptureFixture[str]) -> str:
    """Return everything the run printed, color codes stripped and Windows line endings normalized."""
    captured = capsys.readouterr()
    return _ANSI.sub('', captured.out + captured.err).replace('\r\n', '\n')


def read_json(path: Path) -> dict[str, Any]:
    """Read a JSON object file."""
    content: dict[str, Any] = json.loads(path.read_text(encoding='utf-8'))
    return content


def config_env(profile_dir: Path) -> dict[str, Any]:
    """Return the env block of a profile's config.json."""
    env: dict[str, Any] = read_json(profile_dir / 'config.json').get('env', {})
    return env


def install_own(
    claude_dir: Path,
    stub_releases: StubReleases,
    configs: Path,
    *,
    name: str = 'own',
    version: str | None = '2.1.900',
    args: tuple[str, ...] = (),
    os_env_writes: list[dict[str, str | None]] | None = None,
    real_os_env: bool = False,
    extra: dict[str, Any] | None = None,
) -> int:
    """Run the setup of profile ``name`` on its own release, from a stub release already at its path.

    Args:
        claude_dir: The isolated home's ~/.claude.
        stub_releases: Builds the stub release.
        configs: Where the configuration is written.
        name: The profile's command name.
        version: The claude-code-version value; None leaves it out (latest).
        args: Further arguments of the run, such as --dry-run.
        os_env_writes: Collects every dict the run hands the OS environment writer.
        real_os_env: Whether the run writes the OS environment for real.
        extra: Further configuration keys.

    Returns:
        The run's exit code.
    """
    stub_releases.write(release_binary(claude_dir, name), '2.1.900')
    cfg = write_config(configs, f'{name}.yaml', profile_config(version, name=name, **(extra or {})))
    return run_main(
        [str(cfg), '--skip-install', *INSTALL, *args], os_env_writes=os_env_writes, real_os_env=real_os_env,
    )


def install_machine(
    configs: Path,
    name: str,
    *,
    pin: str | None = None,
    args: tuple[str, ...] = (),
    os_env_writes: list[dict[str, str | None]] | None = None,
    real_os_env: bool = False,
    extra: dict[str, Any] | None = None,
) -> int:
    """Run the setup of profile ``name`` on the machine's binary, pinned to ``pin`` or not.

    Args:
        configs: Where the configuration is written.
        name: The profile's command name.
        pin: The claude-code-version value, or None.
        args: Further arguments of the run, such as --dry-run.
        os_env_writes: Collects every dict the run hands the OS environment writer.
        real_os_env: Whether the run writes the OS environment for real.
        extra: Further configuration keys.

    Returns:
        The run's exit code.
    """
    config: dict[str, Any] = {'name': name, 'command-names': [name], **(extra or {})}
    if pin is not None:
        config['claude-code-version'] = pin
    cfg = write_config(configs, f'{name}.yaml', config)
    return run_main(
        [str(cfg), '--skip-install', *INSTALL, *args], os_env_writes=os_env_writes, real_os_env=real_os_env,
    )


def controls_written(os_env_writes: list[dict[str, str | None]]) -> dict[str, str | None]:
    """Return what the recorded OS environment writes did to the three controls: a value set, or None deleted."""
    return {key: value for writes in os_env_writes for key, value in writes.items() if key in CONTROLS}


def deletion_rows(output: str) -> list[str]:
    """Return the machine-wide rows that delete one of the three controls from the OS environment."""
    return [key for key in CONTROLS if f'[machine-wide] OS environment: delete {key}' in output]
