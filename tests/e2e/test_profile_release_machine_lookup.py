"""E2E tests: a lookup of the machine's Claude Code never takes a profile's own release.

The launcher of a profile that runs its own release puts the release's
directory first on PATH, so a claude the session starts -- a hook, the Bash
tool, a script -- is that release. A setup run or an installer run started in
such a session for the machine's binary looks past that directory: the setup
registers the MCP servers of a profile that runs the machine's binary with
the next claude on PATH, and the installer installs the machine's binary
instead of taking the profile's release for it. A copy of the same release
outside every profile is accepted where it stands, which shows that the
lookup tells the two apart by the profile's manifest, not by the file.

The profile is installed through main() in an isolated home; the setup and
the installer then run as child processes (tests/e2e/fixtures/setup_child.py
and tests/e2e/fixtures/installer_child.py) with the real lookup, from a PATH
that holds no claude other than the ones a test puts on it. The setup child
keeps that PATH: its Windows registry refresh, which would rebuild PATH from
the machine's registry and bring the machine's own claude back in reach, is
replaced.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from tests.e2e.fixtures.installer_child import LOOKUP_VARIABLE
from tests.e2e.installer_child_support import INSTALL_METHOD_VARIABLE
from tests.e2e.installer_child_support import VERSION_VARIABLE
from tests.e2e.installer_child_support import InstallerSandbox
from tests.e2e.profile_release_support import BINARY_NAME
from tests.e2e.profile_release_support import INSTALL
from tests.e2e.profile_release_support import profile_config
from tests.e2e.profile_release_support import release_binary
from tests.e2e.profile_support import run_main
from tests.e2e.profile_support import write_config
from tests.e2e.release_channel_support import STUB_RECORD_VARIABLE
from tests.e2e.release_channel_support import FakeReleaseChannel
from tests.e2e.release_channel_support import StubReleases
from tests.e2e.release_channel_support import read_stub_runs

PROFILE_RELEASE = '2.1.900'
MACHINE_RELEASE = '2.1.800'
# Runs setup_child.main() with the registry refresh of PATH replaced
SETUP_RUNNER = '''\
from scripts import setup_environment
from tests.e2e.fixtures import setup_child

setup_environment.refresh_path_from_registry = lambda: True
setup_child.main()
'''
# Seconds a setup child may run
SETUP_TIMEOUT_SECONDS = 600
# Every name a claude on PATH can have
CLAUDE_NAMES = ('claude', 'claude.exe', 'claude.cmd', 'claude.bat', 'claude.ps1')


def _path_without_claude() -> list[str]:
    """Return the PATH entries that hold no claude, so the machine's own binary stays out of reach."""
    return [
        entry for entry in os.environ['PATH'].split(os.pathsep)
        if entry and not any((Path(entry) / name).exists() for name in CLAUDE_NAMES)
    ]


@pytest.fixture
def own_release(
    e2e_isolated_home: dict[str, Path], setup_release_channel: FakeReleaseChannel, stub_releases: StubReleases,
    tmp_path: Path,
) -> Path:
    """Install the profile ``own``, which runs its own release, and return that release's file."""
    setup_release_channel.add_release(PROFILE_RELEASE, stub_releases.payload(PROFILE_RELEASE))
    setup_release_channel.latest = PROFILE_RELEASE
    configs = tmp_path / 'configs'
    configs.mkdir()
    cfg = write_config(configs, 'own.yaml', profile_config('latest'))
    assert run_main([str(cfg), *INSTALL]) == 0
    binary = release_binary(e2e_isolated_home['claude_dir'])
    assert binary.is_file()
    return binary


@pytest.fixture
def plain_release(own_release: Path, tmp_path: Path) -> Path:
    """A copy of the profile's release in a directory no profile manifest records."""
    copy = tmp_path / 'plain' / 'bin' / BINARY_NAME
    copy.parent.mkdir(parents=True)
    shutil.copy2(own_release, copy)
    return copy


def _first_on_path(which: str, own_release: Path, plain_release: Path) -> Path:
    return own_release if which == 'own' else plain_release


@pytest.mark.usefixtures('e2e_isolated_home')
class TestSetup:
    """A setup run for a profile that runs the machine's binary looks past a profile's own release on PATH."""

    @pytest.mark.parametrize(
        ('first', 'started'),
        [('own', MACHINE_RELEASE), ('plain', PROFILE_RELEASE)],
        ids=['profile-release-skipped', 'control-plain-copy-taken'],
    )
    def test_mcp_servers_are_registered_with_the_claude_the_lookup_takes(
        self, first: str, started: str, own_release: Path, plain_release: Path, stub_releases: StubReleases,
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Step 13 starts the next claude on PATH after a profile's release, and a plain copy in its place."""
        machine = stub_releases.write(tmp_path / 'machine' / BINARY_NAME, MACHINE_RELEASE)
        record = tmp_path / 'stub-runs.jsonl'
        monkeypatch.setenv(STUB_RECORD_VARIABLE, str(record))
        cfg = write_config(tmp_path / 'configs', 'machine.yaml', {
            'name': 'Machine Release',
            'command-names': ['mach'],
            'mcp-servers': [{'name': 'remote', 'scope': 'user', 'transport': 'http', 'url': 'http://127.0.0.1:9/r'}],
        })
        project = tmp_path / 'project'
        project.mkdir()
        runner = tmp_path / 'setup_runner.py'
        runner.write_text(SETUP_RUNNER, encoding='utf-8')
        path = [str(_first_on_path(first, own_release, plain_release).parent), str(machine.parent)]
        env = {**os.environ, 'PATH': os.pathsep.join([*path, *_path_without_claude()])}

        completed = subprocess.run(
            [sys.executable, str(runner), str(cfg), '--yes', '--skip-install', '--no-admin'],
            cwd=project, env=env, capture_output=True, encoding='utf-8', errors='replace', check=False,
            timeout=SETUP_TIMEOUT_SECONDS,
        )

        assert completed.returncode == 0, (completed.stdout + completed.stderr)[-6000:]
        adds = [run for run in read_stub_runs(record) if run.argv[:2] == ['mcp', 'add']]
        assert [run.version for run in adds] == [started], (completed.stdout + completed.stderr)[-6000:]


@pytest.mark.usefixtures('e2e_isolated_home')
class TestInstaller:
    """The installer of the machine's binary looks past a profile's own release on PATH."""

    @pytest.mark.parametrize(
        ('first', 'installs'),
        [('own', True), ('plain', False)],
        ids=['profile-release-skipped', 'control-plain-copy-taken'],
    )
    def test_the_installer_installs_the_machine_binary_past_a_profile_release(
        self, first: str, installs: bool, own_release: Path, plain_release: Path, tmp_path: Path,
    ) -> None:
        """Asked for the profile's version, the installer installs it rather than finding it already there."""
        sandbox = InstallerSandbox(tmp_path / 'installer')
        path = [str(_first_on_path(first, own_release, plain_release).parent), *_path_without_claude()]

        run = sandbox.run({
            'PATH': os.pathsep.join(path),
            VERSION_VARIABLE: PROFILE_RELEASE,
            INSTALL_METHOD_VARIABLE: 'native',
            LOOKUP_VARIABLE: '1',
        })

        assert run.returncode == 0, run.describe()
        installed = [record for record in run.records if record['step'] == 'install_claude_native_cross_platform']
        if installs:
            assert [record['version'] for record in installed] == [PROFILE_RELEASE], run.describe()
            assert 'is already installed' not in run.output
        else:
            assert installed == [], run.describe()
            assert f'Claude Code version {PROFILE_RELEASE} is already installed' in run.output, run.describe()
