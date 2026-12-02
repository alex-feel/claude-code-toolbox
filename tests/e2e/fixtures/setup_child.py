"""Run setup_environment.main() as a child process confined to its home directory.

The real-binary E2E tests start this runner as a separate interpreter that
runs setup_environment.main() with ``--yes --skip-install --no-admin``
against an isolated home directory::

    PYTHONPATH=<repo root> python tests/e2e/fixtures/setup_child.py <config> --yes --skip-install --no-admin

Everything main() does stays real -- the elevation gate, dependency
installation, settings and manifest writes -- except the writers that reach
outside the isolated home: the Windows registry (OS environment variables,
the WM_SETTINGCHANGE broadcast, the user PATH cleanup and extension) and
Fish universal variables. Those are replaced with no-ops so a test run never
changes the machine it runs on; the Windows user environment is never read
either.

Step 1 runs the Claude Code installer through tests/e2e/fixtures/installer_child.py,
which keeps it inside the isolated home and records its machine-wide steps
(see that runner). When the environment names a release channel address
(RELEASE_URL_VARIABLE, a FakeReleaseChannel), the setup reads the releases
of a profile that runs its own release there too.

When the environment names a fake user environment file (see
tests/e2e/user_environment_fake.py), the child sets, deletes and reads its
OS environment variables there instead, so it sees what the parent test and
its other children wrote.

When the environment names a fake scheduler registry (see
tests/e2e/fake_scheduler.py), the child answers its scheduler commands from
that registry instead of the real scheduler, so a profile with auto-update
registers its daily update job with the same fake the parent test uses; the
child counts as holding administrator rights, so a Windows registration
succeeds, and a fake shaped for another platform replaces the platform the
setup builds, so the parent's backend is the child's too.

When the environment names a hook sync record file (see
tests/e2e/hook_sync_recorder.py), the child records the uv commands that
prepare its hook environments into that file instead of running uv, so the
parent test sees what every child would have run.

When the environment names a Node.js command record file (see
tests/e2e/node_upgrade_support.py), the child reads the Node.js release
documents from the fixtures, checks only a node inside the test's
temporary directory, and records the Node.js commands and installer
downloads of its Step 5 into that file instead of running them.

Setting SIMULATE_NON_ADMIN_VARIABLE to ``1`` makes the child behave as a
process without an administrator token whatever token it actually holds:
is_admin() reports False, and the elevation request the main() gate makes
prints ELEVATION_MARKER and exits 1 instead of opening an elevated window.
A test can then observe the gate firing, or being skipped by --no-admin, on
an elevated developer session and on CI runners alike. The variable sits
outside the CLAUDE_CODE_TOOLBOX_ namespace because it belongs to this
runner, not to the toolbox interface.
"""

from __future__ import annotations

import contextlib
import os
import shutil
import sys
from pathlib import Path
from typing import Any
from unittest.mock import patch

from scripts import setup_environment
from tests.e2e.fake_scheduler import REGISTRY_VARIABLE
from tests.e2e.fake_scheduler import FakeScheduler
from tests.e2e.fake_scheduler import fake_platform
from tests.e2e.fixtures.installer_child import RELEASE_URL_VARIABLE
from tests.e2e.hook_sync_recorder import RECORDER_VARIABLE
from tests.e2e.hook_sync_recorder import HookSyncRecorder
from tests.e2e.installer_child_support import INSTALLER_CHILD
from tests.e2e.node_upgrade_support import RECORD_VARIABLE as NODE_RECORD_VARIABLE
from tests.e2e.node_upgrade_support import NodeCommandRecorder
from tests.e2e.node_upgrade_support import replacements as node_upgrade_replacements
from tests.e2e.user_environment_fake import ENVIRONMENT_VARIABLE as USER_ENVIRONMENT_VARIABLE
from tests.e2e.user_environment_fake import FakeUserEnvironment
from tests.e2e.user_environment_fake import replacements as user_environment_replacements

SIMULATE_NON_ADMIN_VARIABLE = 'CCT_E2E_SIMULATE_NON_ADMIN'
ELEVATION_MARKER = '[setup_child] elevation requested by the administrator gate'

_real_which = shutil.which


def _which_without_fish(cmd: str, *args: Any, **kwargs: Any) -> str | None:
    if cmd == 'fish':
        return None
    return _real_which(cmd, *args, **kwargs)


def _refuse_elevation(*_args: Any, **_kwargs: Any) -> None:
    """Stand in for the elevation request: print the marker and exit 1."""
    print(ELEVATION_MARKER, flush=True)
    sys.exit(1)


def main() -> None:
    """Run the setup with the runner's arguments and no machine-wide writes."""
    sys.argv = [str(Path(setup_environment.__file__)), *sys.argv[1:]]
    with contextlib.ExitStack() as stack:
        # The Windows user environment of the parent test, or none: the
        # child never reads or writes the machine's own
        user_environment = os.environ.get(USER_ENVIRONMENT_VARIABLE)
        if user_environment:
            for name, value in user_environment_replacements(FakeUserEnvironment(Path(user_environment))).items():
                stack.enter_context(patch.object(setup_environment, name, value))
        else:
            stack.enter_context(patch.object(
                setup_environment, 'set_os_env_variable_windows', lambda *_args, **_kwargs: True,
            ))
            stack.enter_context(patch.object(setup_environment, '_read_user_environment_value', lambda _name: None))
            stack.enter_context(patch.object(
                setup_environment, '_broadcast_wm_settingchange', lambda *_args, **_kwargs: None,
            ))
        stack.enter_context(patch.object(
            setup_environment, 'add_directory_to_windows_path',
            lambda directory: (True, f'[neutralized] {directory}'),
        ))
        stack.enter_context(patch.object(setup_environment, 'cleanup_temp_paths_from_registry', lambda: (0, [])))
        stack.enter_context(patch.object(shutil, 'which', _which_without_fish))
        # The installer Step 1 starts stays inside the isolated home, and the
        # releases come from the parent test's channel when it names one
        stack.enter_context(patch.object(
            setup_environment, 'installer_command', lambda: [sys.executable, str(INSTALLER_CHILD)],
        ))
        release_url = os.environ.get(RELEASE_URL_VARIABLE)
        if release_url:
            stack.enter_context(patch.object(setup_environment, 'CLAUDE_RELEASES_BASE_URL', release_url))
        # The scheduler the parent test replaced with a fake: the child shares
        # its registry, so the daily update job of a profile with auto-update
        # never reaches the real scheduler and the parent sees what the child did
        registry = os.environ.get(REGISTRY_VARIABLE)
        if registry:
            fake = FakeScheduler(Path(registry))
            stack.enter_context(patch.object(setup_environment, '_run_scheduler_command', fake))
            stack.enter_context(patch.object(setup_environment, 'is_admin', lambda: True))
            if fake.platform_name is not None:
                stack.enter_context(patch.object(
                    setup_environment, 'default_scheduler_platform', lambda: fake_platform(fake, setup_environment),
                ))
        # The uv commands of the hook environment step the parent test records:
        # the child appends to the same record file instead of running uv
        record = os.environ.get(RECORDER_VARIABLE)
        if record:
            stack.enter_context(patch.object(
                setup_environment, '_run_hook_environment_uv', HookSyncRecorder(Path(record)),
            ))
        # The Node.js step the parent test confined: release documents from the
        # fixtures, only a node of the test checked, every command recorded
        node_record = os.environ.get(NODE_RECORD_VARIABLE)
        if node_record:
            replacements = node_upgrade_replacements(setup_environment, NodeCommandRecorder(Path(node_record)))
            for name, value in replacements.items():
                stack.enter_context(patch.object(setup_environment, name, value))
        if os.environ.get(SIMULATE_NON_ADMIN_VARIABLE) == '1':
            stack.enter_context(patch.object(setup_environment, 'is_admin', lambda: False))
            stack.enter_context(patch.object(setup_environment, 'request_admin_elevation', _refuse_elevation))
        setup_environment.main()


if __name__ == '__main__':
    main()
