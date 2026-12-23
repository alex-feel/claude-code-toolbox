"""Run install_claude.main() as a child process confined to its home directory.

E2E tests start this runner as a separate interpreter with an isolated home
directory and the installer's variables in its environment::

    PYTHONPATH=<repo root> python tests/e2e/fixtures/installer_child.py [--via-cli]

With ``--via-cli`` the runner goes through the ``cc-toolbox`` dispatcher
(``scripts.cli.main()`` with the ``install`` subcommand), the entry point
the PyPI package installs; otherwise it calls install_claude.main()
directly.

Everything main() does stays real -- the root guard, the target-mode checks,
the download, its verification against the release manifest, the version
probe and the .old sweep -- except what reaches outside the isolated home or
installs a program on the machine. Those are replaced with recorders that
append one JSON object per call to the file RECORD_VARIABLE names:

- ``ensure_git_bash_windows``: only looks for Git Bash, never installs it;
- ``set_windows_env_var``: records the user variable the installer would set;
- ``configure_powershell_policy``: records the policy step;
- ``ensure_local_bin_in_path_windows``: records the user PATH entry the
  installer would add to the registry;
- ``ensure_claude``: records the machine-wide installation (native
  installer, release download, winget or npm into ~/.local/bin) and
  reports success, so a test child never installs a release from the
  network outside the directory a test chose. With LOOKUP_VARIABLE set to
  ``1`` the installer's own ``ensure_claude`` runs instead -- its lookup of
  the installed binary and its version check -- and the two installation
  methods it dispatches to, ``install_claude_native_cross_platform`` and
  ``install_claude_npm``, are recorded with the version they were asked
  for and report success.

On Linux and macOS the ~/.local/bin PATH step writes the isolated home's
shell files for real. The first record, ``start``, lists every
CLAUDE_CODE_TOOLBOX_ variable the runner received. When RELEASE_URL_VARIABLE
is set, releases come from that address (a FakeReleaseChannel, see
tests/e2e/release_channel_support.py) instead of the release bucket.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any

from scripts import install_claude

# File the runner appends one JSON object per recorded call to
RECORD_VARIABLE = 'CCT_E2E_INSTALLER_RECORD'
# Base URL that stands in for the release bucket
RELEASE_URL_VARIABLE = 'CCT_E2E_RELEASE_BASE_URL'
# Argument that runs the installer through the cc-toolbox dispatcher
VIA_CLI_ARGUMENT = '--via-cli'
# Set to 1 to keep the installer's own lookup of the installed binary
LOOKUP_VARIABLE = 'CCT_E2E_INSTALLER_KEEP_LOOKUP'
TOOLBOX_VARIABLE_PREFIX = 'CLAUDE_CODE_TOOLBOX_'


def _record(step: str, **details: Any) -> None:
    """Append one recorded call to the record file, when one is named."""
    record = os.environ.get(RECORD_VARIABLE)
    if not record:
        return
    with open(record, 'a', encoding='utf-8') as handle:
        handle.write(json.dumps({'step': step, **details}) + '\n')


def _ensure_git_bash_windows() -> str | None:
    bash_path = install_claude.find_bash_windows()
    _record('ensure_git_bash_windows', bash=bash_path)
    return bash_path


def _set_windows_env_var(name: str, value: str) -> None:
    os.environ[name] = value
    _record('set_windows_env_var', name=name, value=value)


def _configure_powershell_policy() -> None:
    _record('configure_powershell_policy')


def _ensure_local_bin_in_path_windows() -> bool:
    _record('ensure_local_bin_in_path_windows', directory=str(install_claude.get_real_user_home() / '.local' / 'bin'))
    return True


def _ensure_claude() -> bool:
    _record('ensure_claude')
    return True


def _install_native(version: str | None = None, *, exact_version_only: bool = False) -> bool:
    _record('install_claude_native_cross_platform', version=version, exact_version_only=exact_version_only)
    return True


def _install_npm(upgrade: bool = False, version: str | None = None) -> bool:
    _record('install_claude_npm', upgrade=upgrade, version=version)
    return True


def main() -> None:
    """Run the installer with the recorders in place."""
    via_cli = VIA_CLI_ARGUMENT in sys.argv[1:]
    _record(
        'start',
        variables={name: value for name, value in os.environ.items() if name.startswith(TOOLBOX_VARIABLE_PREFIX)},
    )
    release_url = os.environ.get(RELEASE_URL_VARIABLE)
    if release_url:
        install_claude.CLAUDE_RELEASES_BASE_URL = release_url
    install_claude.ensure_git_bash_windows = _ensure_git_bash_windows
    install_claude.set_windows_env_var = _set_windows_env_var
    install_claude.configure_powershell_policy = _configure_powershell_policy
    install_claude.ensure_local_bin_in_path_windows = _ensure_local_bin_in_path_windows
    if os.environ.get(LOOKUP_VARIABLE) == '1':
        install_claude.install_claude_native_cross_platform = _install_native
        install_claude.install_claude_npm = _install_npm
    else:
        install_claude.ensure_claude = _ensure_claude
    if via_cli:
        from scripts import cli

        sys.argv = ['cc-toolbox', 'install']
        cli.main()
        return
    sys.argv = [str(Path(install_claude.__file__))]
    install_claude.main()


if __name__ == '__main__':
    main()
