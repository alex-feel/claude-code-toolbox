"""Real-binary E2E tests of the setup installing a profile that runs its own Claude Code release.

main() runs in a child interpreter (tests/e2e/fixtures/setup_child.py) in an
isolated home, for a configuration with ``claude-code-binary: profile`` and
a real release other than the machine's (the session's second_release,
served from a local FakeReleaseChannel); Step 1 installs it through the
installer's target mode, run as the confined installer child:

- every entry point of the profile -- launch.sh, and on Windows start.cmd,
  start.ps1 and the ~/.local/bin wrappers of the command, elsewhere the
  ~/.local/bin symlink -- starts that release, which prints its own version;
- the machine's binary is byte-identical afterwards, no ~/.local/bin binary
  appears in the isolated home, and the profile's file is the release the
  channel served;
- the control runs the machine's binary the same way and gets the machine's
  version, which shows that a launcher reaching the machine's binary would
  be told apart;
- the run sets none of the update controls in the OS environment (the fake
  user environment the child writes on Windows, the isolated home's shell
  files elsewhere), because the profile holds its release with its own files.

Skipped when the binary is absent; CLAUDE_CODE_TOOLBOX_REQUIRE_REAL_BINARY=1
(set in CI) turns absence into a failure instead of a silent skip.
"""

from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import sys
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from unittest.mock import patch

import pytest
import yaml

from scripts import setup_environment
from tests.e2e import linked_entries_support as support
from tests.e2e.fixtures.installer_child import RECORD_VARIABLE as INSTALLER_RECORD_VARIABLE
from tests.e2e.fixtures.installer_child import RELEASE_URL_VARIABLE
from tests.e2e.release_channel_support import FakeReleaseChannel
from tests.e2e.release_channel_support import RealRelease
from tests.e2e.release_channel_support import binary_name
from tests.e2e.release_channel_support import reported_version
from tests.e2e.shells import find_powershell
from tests.e2e.user_environment_fake import ENVIRONMENT_VARIABLE as USER_ENVIRONMENT_VARIABLE
from tests.e2e.user_environment_fake import FakeUserEnvironment

_REQUIRE_REAL_BINARY = os.environ.get('CLAUDE_CODE_TOOLBOX_REQUIRE_REAL_BINARY') == '1'
_REPO_ROOT = Path(__file__).resolve().parents[2]
_SETUP_CHILD = _REPO_ROOT / 'tests' / 'e2e' / 'fixtures' / 'setup_child.py'
# Seconds a setup run may take: Step 1 copies, hashes and probes a whole release
_SETUP_TIMEOUT = 900
_RUN_TIMEOUT = 120
PROFILE = 'e2e-own'

pytestmark = [
    pytest.mark.real_binary,
    pytest.mark.skipif(
        support.CLAUDE_CMD is None and not _REQUIRE_REAL_BINARY,
        reason='claude binary not available',
    ),
]


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open('rb') as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


@dataclass(frozen=True)
class Installed:
    """A profile installed by main() that runs the second release, and what the run left."""

    home: Path
    profile_dir: Path
    release: RealRelease
    machine_binary: Path
    machine_sha256_before: str
    user_environment: FakeUserEnvironment

    def env(self) -> dict[str, str]:
        """The environment of a shell that starts the profile: its wrappers first on PATH, then the machine's binary."""
        env = support.isolated_home_env(self.home)
        env['PATH'] = os.pathsep.join([str(self.home / '.local' / 'bin'), str(self.machine_binary.parent), env['PATH']])
        return env

    def run(self, argv: list[str] | str) -> subprocess.CompletedProcess[str]:
        """Run one command line from the home folder; a string is handed to the OS verbatim."""
        return subprocess.run(
            argv, cwd=self.home, env=self.env(), capture_output=True, encoding='utf-8', errors='replace',
            check=False, timeout=_RUN_TIMEOUT,
        )


@pytest.fixture(scope='module')
def installed(tmp_path_factory: pytest.TempPathFactory, second_release: RealRelease) -> Iterator[Installed]:
    """Run the setup once for a profile that runs the second release, through Step 1's target mode."""
    assert support.CLAUDE_CMD is not None, 'the machine binary is compared before and after the run'
    machine_binary = Path(support.CLAUDE_CMD)
    machine_sha256_before = _sha256(machine_binary)
    root, cleanup = support.workspace_root(tmp_path_factory.mktemp('profile-release-setup'))
    channel = FakeReleaseChannel().start()
    try:
        channel.add_release(second_release.version, second_release.binary)
        home = root / 'home'
        home.mkdir()
        user_environment = FakeUserEnvironment(root / 'user-environment.json')
        config = root / 'own.yaml'
        config.write_text(yaml.safe_dump({
            'name': 'Own Release',
            'command-names': [PROFILE],
            'claude-code-binary': 'profile',
            'claude-code-version': second_release.version,
        }, sort_keys=False), encoding='utf-8')
        env = support.isolated_home_env(home)
        env.update({
            'PYTHONPATH': str(_REPO_ROOT),
            RELEASE_URL_VARIABLE: channel.url,
            INSTALLER_RECORD_VARIABLE: str(root / 'installer-record.jsonl'),
            USER_ENVIRONMENT_VARIABLE: str(user_environment.path),
        })
        if sys.platform != 'win32':
            env.setdefault('SHELL', '/bin/bash')
        completed = subprocess.run(
            [sys.executable, str(_SETUP_CHILD), str(config), '--yes', '--no-admin'],
            cwd=home, env=env, capture_output=True, encoding='utf-8', errors='replace', check=False,
            timeout=_SETUP_TIMEOUT,
        )
        assert completed.returncode == 0, (completed.stdout + completed.stderr)[-6000:]
        assert channel.binary_downloads() == [second_release.version]
        yield Installed(
            home=home,
            profile_dir=home / '.claude' / PROFILE,
            release=second_release,
            machine_binary=machine_binary,
            machine_sha256_before=machine_sha256_before,
            user_environment=user_environment,
        )
    finally:
        channel.stop()
        cleanup()


def _bash() -> str:
    bash = setup_environment.find_bash_windows() if sys.platform == 'win32' else shutil.which('bash')
    if bash is None:
        pytest.skip('bash is required to run the toolbox launcher')
    return bash


def _entry_points(installed: Installed) -> dict[str, list[str] | str]:
    """Every way a user starts the profile, each asking Claude Code for its version."""
    local_bin = installed.home / '.local' / 'bin'
    points: dict[str, list[str] | str] = {
        'launch.sh': [_bash(), (installed.profile_dir / 'launch.sh').as_posix(), '--version'],
    }
    if sys.platform != 'win32':
        points[PROFILE] = [str(local_bin / PROFILE), '--version']
        return points
    points['start.cmd'] = f'cmd.exe /d /s /c ""{installed.profile_dir / "start.cmd"}" --version"'
    points[f'{PROFILE}.cmd'] = f'cmd.exe /d /s /c "{PROFILE} --version"'
    points[PROFILE] = [_bash(), str(local_bin / PROFILE), '--version']
    powershell = find_powershell()
    if powershell is not None:
        scripts = (('start.ps1', installed.profile_dir / 'start.ps1'), (f'{PROFILE}.ps1', local_bin / f'{PROFILE}.ps1'))
        for name, script in scripts:
            points[name] = [
                powershell, '-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass', '-File', str(script), '--version',
            ]
    return points


def _entry_point_ids() -> list[str]:
    if sys.platform != 'win32':
        return ['launch.sh', PROFILE]
    return ['launch.sh', 'start.cmd', f'{PROFILE}.cmd', PROFILE, 'start.ps1', f'{PROFILE}.ps1']


@pytest.mark.parametrize('entry_point', _entry_point_ids())
def test_every_entry_point_runs_the_profile_release(installed: Installed, entry_point: str) -> None:
    """Each entry point starts the profile's own release, which reports the second release's version."""
    points = _entry_points(installed)
    if entry_point not in points:
        pytest.skip(f'{entry_point} needs PowerShell, which is not installed')

    completed = installed.run(points[entry_point])

    assert completed.returncode == 0, completed.stdout + completed.stderr
    assert installed.release.version in completed.stdout, completed.stdout + completed.stderr


def test_the_run_installs_the_release_and_leaves_the_machine_binary(installed: Installed) -> None:
    """The profile holds the served release; the machine's binary is unchanged and no other binary appears."""
    binary = installed.profile_dir / 'bin' / binary_name()
    assert _sha256(binary) == _sha256(installed.release.binary)
    assert reported_version(binary) == installed.release.version
    assert _sha256(installed.machine_binary) == installed.machine_sha256_before
    assert not (installed.home / '.local' / 'bin' / binary_name()).exists()


def test_control_the_machine_binary_reports_another_version(installed: Installed) -> None:
    """The machine's binary, run the same way, reports its own version, which the entry points would have shown."""
    completed = installed.run([str(installed.machine_binary), '--version'])

    assert completed.returncode == 0, completed.stdout + completed.stderr
    assert installed.release.version not in completed.stdout
    assert reported_version(installed.machine_binary) in completed.stdout


def test_the_run_sets_no_os_level_control(installed: Installed) -> None:
    """None of the three update controls holds a value where Step 7 writes the OS environment."""
    controls = (*(key for key, _ in setup_environment.AUTO_UPDATE_ENV_CONTROLS), setup_environment.IDE_SKIP_AUTO_INSTALL_KEY)
    if sys.platform == 'win32':
        # The run deleted the controls there, so the file exists: the child wrote to it
        assert installed.user_environment.path.is_file()
        values = installed.user_environment.values()
        assert {name: installed.user_environment.read(name) for name in controls} == dict.fromkeys(controls), values
        return
    with patch.object(setup_environment, 'get_real_user_home', lambda: installed.home):
        files = [path for path in setup_environment.get_all_shell_config_files() if path.is_file()]
    # The installer's PATH step wrote the shell files these reads cover
    assert any('.local/bin' in path.read_text(encoding='utf-8') for path in files), files
    values = {name: setup_environment._read_shell_export_values(files, name) for name in controls}
    assert values == dict.fromkeys(controls, ())
