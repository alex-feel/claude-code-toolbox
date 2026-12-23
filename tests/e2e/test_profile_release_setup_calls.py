"""E2E tests of the Claude Code a setup run starts while it installs a profile.

A profile that runs its own release (``claude-code-binary: profile``) is
configured through that release: Step 13 registers its MCP servers, and Step
23 removes deselected and leftover registrations, with the profile's own file
and with the update controls its launcher exports, also when the machine has
a binary of its own in ~/.local/bin. Its Step 6 dependency commands find that
release first on PATH and see the same controls, composed for each command,
so a command after the Windows registry refresh between the platform and the
common lists still gets them. A run of a profile that runs the machine's
binary starts that binary and adds nothing to the dependency environment.

Every run goes through main() in an isolated home: Step 1 installs a stub
release from a FakeReleaseChannel through the confined installer child, and
each stub run records its arguments and environment.
"""

from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any
from typing import cast

import pytest

from scripts import setup_environment
from tests.e2e.launcher_support import same_path
from tests.e2e.profile_release_support import BINARY_NAME
from tests.e2e.profile_release_support import INSTALL
from tests.e2e.profile_release_support import output
from tests.e2e.profile_release_support import path_without_claude
from tests.e2e.profile_release_support import profile_config
from tests.e2e.profile_release_support import release_binary
from tests.e2e.profile_support import run_main
from tests.e2e.profile_support import write_config
from tests.e2e.release_channel_support import STUB_RECORD_VARIABLE
from tests.e2e.release_channel_support import FakeReleaseChannel
from tests.e2e.release_channel_support import StubReleases
from tests.e2e.release_channel_support import StubRun
from tests.e2e.release_channel_support import read_stub_runs

WINDOWS = sys.platform == 'win32'
CONTROLS = ('DISABLE_AUTOUPDATER', 'DISABLE_UPDATES', 'CLAUDE_CODE_IDE_SKIP_AUTO_INSTALL')
PROFILE_RELEASE = '2.1.900'
MACHINE_RELEASE = '2.1.800'
PLATFORM_KEY = 'windows' if WINDOWS else ('macos' if sys.platform == 'darwin' else 'linux')
# Runs setup_child.main() with the registry refresh of PATH putting one
# directory first, as a fresh install the registry PATH names does
REFRESH_RUNNER = '''\
import os

from scripts import setup_environment
from tests.e2e.fixtures import setup_child


def _refresh() -> bool:
    os.environ['PATH'] = os.pathsep.join([{directory!r}, os.environ['PATH']])
    return True


setup_environment.refresh_path_from_registry = _refresh
setup_child.main()
'''
# Seconds a setup child may run
SETUP_TIMEOUT_SECONDS = 600


def _http_server(name: str, scope: str = 'user') -> dict[str, Any]:
    return {'name': name, 'scope': scope, 'transport': 'http', 'url': f'http://127.0.0.1:9/{name}'}


def _with_servers(config: dict[str, Any], servers: list[dict[str, Any]]) -> dict[str, Any]:
    config['mcp-servers'] = servers
    return config


@pytest.fixture
def configs(tmp_path: Path) -> Path:
    """A directory for the configurations of a test, outside the isolated home."""
    directory = tmp_path / 'configs'
    directory.mkdir()
    return directory


@pytest.fixture
def clean_controls(monkeypatch: pytest.MonkeyPatch) -> None:
    """Clear the update controls a shell running the tests may export, so a run's own are told apart."""
    for name in CONTROLS:
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def stub_record(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The file every stub release run appends its record to."""
    record = tmp_path / 'stub-runs.jsonl'
    monkeypatch.setenv(STUB_RECORD_VARIABLE, str(record))
    return record


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The working directory of the runs, outside every real configuration."""
    directory = tmp_path / 'project'
    directory.mkdir()
    monkeypatch.chdir(directory)
    return directory


@pytest.fixture
def channel(setup_release_channel: FakeReleaseChannel, stub_releases: StubReleases) -> FakeReleaseChannel:
    """The release channel, its latest pointer naming the profile's release."""
    setup_release_channel.add_release(PROFILE_RELEASE, stub_releases.payload(PROFILE_RELEASE))
    setup_release_channel.latest = PROFILE_RELEASE
    return setup_release_channel


@pytest.fixture
def machine_binary(e2e_isolated_home: dict[str, Path], stub_releases: StubReleases) -> Path:
    """The machine's own binary in ~/.local/bin, a release other than the profile's."""
    return stub_releases.write(e2e_isolated_home['local_bin'] / BINARY_NAME, MACHINE_RELEASE)


def _claude_runs(record: Path, command: str) -> list[StubRun]:
    """Return the stub runs of one ``claude <command>`` subcommand, oldest first."""
    return [run for run in read_stub_runs(record) if run.argv[:1] == [command]]


def _assert_profile_release_run(run: StubRun, binary: Path, profile_dir: Path) -> None:
    """Assert a stub run started the profile's own release with its controls and its configuration directory."""
    assert run.version == PROFILE_RELEASE, run
    assert same_path(run.executable, binary), run.executable
    assert {name: run.env.get(name) for name in CONTROLS} == dict.fromkeys(CONTROLS, '1'), run.env
    assert same_path(run.env['CLAUDE_CONFIG_DIR'], profile_dir), run.env.get('CLAUDE_CONFIG_DIR')


@pytest.mark.usefixtures('e2e_isolated_home', 'project', 'clean_controls')
class TestMcpRegistration:
    """Step 13 registers a profile's servers through the profile's own release."""

    @pytest.mark.usefixtures('channel')
    def test_servers_are_added_and_stale_entries_removed_through_the_profile_release(
        self, e2e_isolated_home: dict[str, Path], machine_binary: Path,
        stub_record: Path, configs: Path,
    ) -> None:
        """Every claude mcp call of Step 13 runs the profile's file, never the machine's binary in ~/.local/bin."""
        profile_dir = e2e_isolated_home['claude_dir'] / 'own'
        profile_dir.mkdir()
        # A user-scope entry of a server the configuration now serves at the
        # profile scope only: Step 13 removes it from the CLI scope
        (profile_dir / '.claude.json').write_text(
            json.dumps({'mcpServers': {'stale': {'type': 'http', 'url': 'http://127.0.0.1:9/stale'}}}),
            encoding='utf-8',
        )
        servers = [
            _http_server('remote'),
            {'name': 'local', 'scope': 'user', 'command': 'npx -y cct-e2e-local-server'},
            _http_server('stale', 'profile'),
        ]
        cfg = write_config(configs, 'own.yaml', _with_servers(profile_config('latest'), servers))

        assert run_main([str(cfg), *INSTALL], real_mcp=True, claude_path=str(machine_binary)) == 0

        binary = release_binary(e2e_isolated_home['claude_dir'])
        adds = _claude_runs(stub_record, 'mcp')
        assert sorted(run.argv[1] for run in adds) == ['add', 'add', 'remove'], [run.argv for run in adds]
        assert any('remote' in run.argv for run in adds)
        assert any('local' in run.argv for run in adds)
        assert any(run.argv[1] == 'remove' and 'stale' in run.argv for run in adds)
        for run in adds:
            _assert_profile_release_run(run, binary, profile_dir)

    @pytest.mark.usefixtures('channel')
    def test_a_server_with_a_headers_helper_is_registered_through_the_profile_release(
        self, e2e_isolated_home: dict[str, Path], machine_binary: Path,
        stub_record: Path, configs: Path,
    ) -> None:
        """The `claude mcp add-json` registration of a headers-helper server runs the profile's file with its controls."""
        server = {**_http_server('helped'), 'headers-helper': 'print-headers --profile own'}
        cfg = write_config(configs, 'own.yaml', _with_servers(profile_config('latest'), [server]))

        assert run_main([str(cfg), *INSTALL], real_mcp=True, claude_path=str(machine_binary)) == 0

        [run] = [run for run in _claude_runs(stub_record, 'mcp') if run.argv[1] == 'add-json']
        assert run.argv[2:5] == ['--scope', 'user', 'helped'], run.argv
        assert json.loads(run.argv[5])['headersHelper'] == 'print-headers --profile own', run.argv
        _assert_profile_release_run(
            run, release_binary(e2e_isolated_home['claude_dir']), e2e_isolated_home['claude_dir'] / 'own',
        )

    def test_a_machine_binary_profile_registers_through_the_machine_binary(
        self, e2e_isolated_home: dict[str, Path], machine_binary: Path, stub_record: Path, configs: Path,
    ) -> None:
        """A profile that runs the machine's binary starts the binary the machine lookup finds, with nothing added."""
        cfg = write_config(configs, 'machine.yaml', {
            'name': 'Machine Release', 'command-names': ['mach'], 'mcp-servers': [_http_server('remote')],
        })

        assert run_main([str(cfg), '--yes', '--no-admin', '--skip-install'], real_mcp=True,
                        claude_path=str(machine_binary)) == 0

        [run] = _claude_runs(stub_record, 'mcp')
        assert run.version == MACHINE_RELEASE
        assert same_path(run.executable, machine_binary), run.executable
        assert {name: run.env.get(name) for name in CONTROLS} == dict.fromkeys(CONTROLS), run.env
        assert same_path(run.env['CLAUDE_CONFIG_DIR'], e2e_isolated_home['claude_dir'] / 'mach')

    @pytest.mark.skipif(not WINDOWS, reason='Step 13 refreshes PATH from the registry on Windows only')
    def test_the_machine_binary_is_looked_up_after_the_registry_refresh(
        self, stub_releases: StubReleases, stub_record: Path, configs: Path, project: Path, tmp_path: Path,
    ) -> None:
        """A machine binary that only the registry PATH names, as after a fresh install, is the one Step 13 runs."""
        machine = stub_releases.write(tmp_path / 'registry-only' / BINARY_NAME, MACHINE_RELEASE)
        runner = tmp_path / 'setup_runner.py'
        runner.write_text(REFRESH_RUNNER.format(directory=str(machine.parent)), encoding='utf-8')
        cfg = write_config(configs, 'machine.yaml', {
            'name': 'Machine Release', 'command-names': ['mach'], 'mcp-servers': [_http_server('remote')],
        })

        completed = subprocess.run(
            [sys.executable, str(runner), str(cfg), '--yes', '--no-admin'],
            cwd=project, env={**os.environ, 'PATH': os.pathsep.join(path_without_claude())},
            capture_output=True, encoding='utf-8', errors='replace', check=False, timeout=SETUP_TIMEOUT_SECONDS,
        )

        assert completed.returncode == 0, (completed.stdout + completed.stderr)[-6000:]
        assert [run.version for run in _claude_runs(stub_record, 'mcp')] == [MACHINE_RELEASE], (
            (completed.stdout + completed.stderr)[-6000:]
        )


@pytest.mark.usefixtures('e2e_isolated_home', 'project', 'clean_controls', 'channel')
class TestRemovals:
    """Step 23 removes deselected and leftover registrations through the profile's own release."""

    def test_a_deselected_server_is_removed_through_the_profile_release(
        self, e2e_isolated_home: dict[str, Path], machine_binary: Path,
        stub_record: Path, configs: Path,
    ) -> None:
        """The deselection cleanup runs the profile's file with the controls and the profile directory."""
        config = _with_servers(profile_config('latest'), [_http_server('kept'), _http_server('extra')])
        config['components'] = [
            {'name': 'core', 'includes': {'mcp-servers': ['kept']}},
            {'name': 'extra', 'includes': {'mcp-servers': ['extra']}},
        ]
        cfg = write_config(configs, 'own.yaml', config)
        assert run_main([str(cfg), *INSTALL], real_mcp=True, claude_path=str(machine_binary)) == 0
        stub_record.unlink()

        assert run_main([str(cfg), *INSTALL, '--without', 'extra'], real_mcp=True,
                        claude_path=str(machine_binary)) == 0

        removals = [run for run in _claude_runs(stub_record, 'mcp') if run.argv[1] == 'remove']
        assert [run.argv[2:] for run in removals] == [['extra', '--scope', 'user']]
        _assert_profile_release_run(
            removals[0], release_binary(e2e_isolated_home['claude_dir']), e2e_isolated_home['claude_dir'] / 'own',
        )

    def test_a_leftover_server_is_removed_through_the_profile_release(
        self, e2e_isolated_home: dict[str, Path], machine_binary: Path,
        stub_record: Path, configs: Path, capsys: pytest.CaptureFixture[str],
    ) -> None:
        """Step 23 removes a dropped server through the profile's file.

        The stub release records the removal and changes no file, so the
        registration is still there afterwards: the run reports it as not
        removed and exits 1, as it does whenever a removal leaves the server
        registered.
        """
        profile_dir = e2e_isolated_home['claude_dir'] / 'own'
        profile_dir.mkdir()
        # The entry `claude mcp add --scope user` stores, already in place, so
        # the run records its digest and later finds it unchanged
        server = _http_server('lefty')
        (profile_dir / '.claude.json').write_text(
            json.dumps({'mcpServers': {'lefty': {'type': 'http', 'url': server['url']}}}), encoding='utf-8',
        )
        cfg = write_config(configs, 'own.yaml', _with_servers(profile_config('latest'), [server]))
        assert run_main([str(cfg), *INSTALL], real_mcp=True, claude_path=str(machine_binary)) == 0
        write_config(configs, 'own.yaml', profile_config('latest'))
        capsys.readouterr()

        assert run_main([str(cfg), *INSTALL, '--remove-leftovers'], real_mcp=True,
                        claude_path=str(machine_binary)) == 1

        assert 'MCP server: lefty (scope: user)' in output(capsys)
        removals = [run for run in _claude_runs(stub_record, 'mcp') if run.argv[1] == 'remove']
        assert [run.argv[2:] for run in removals] == [['--scope', 'user', 'lefty']]
        _assert_profile_release_run(removals[0], release_binary(e2e_isolated_home['claude_dir']), profile_dir)


def _probe_command(target: Path) -> str:
    """Return a dependency command that writes where claude resolves, the three controls and PATH, one per line."""
    if WINDOWS:
        values = ', '.join([
            '[string](Get-Command claude -ErrorAction SilentlyContinue).Source',
            *(f'[string]$env:{name}' for name in CONTROLS),
            '[string]$env:PATH',
        ])
        return f"Set-Content -LiteralPath '{target}' -Encoding utf8 -Value @({values})"
    values = ' '.join([*(f'"${{{name}-}}"' for name in CONTROLS), '"$PATH"'])
    return f"{{ command -v claude || echo; printf '%s\\n' {values}; }} > '{target}'"


def _read_probe(target: Path) -> tuple[str, dict[str, str], list[str]]:
    """Return what a probe command wrote: where claude resolved, the controls, and the PATH entries."""
    lines = target.read_text(encoding='utf-8-sig').splitlines()
    assert len(lines) == len(CONTROLS) + 2, lines
    path_entries = lines[-1].split(os.pathsep)
    return lines[0], dict(zip(CONTROLS, lines[1:-1], strict=True)), path_entries


@pytest.mark.usefixtures('e2e_isolated_home', 'project', 'clean_controls')
class TestDependencyEnvironment:
    """Step 6 dependency commands of a profile with its own release find that release first and see the controls."""

    @pytest.mark.usefixtures('channel')
    def test_both_lists_find_the_profile_release_and_see_the_controls(
        self, e2e_isolated_home: dict[str, Path], machine_binary: Path,
        configs: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """The platform and the common command each get the profile's bin first on PATH and the three controls."""
        monkeypatch.setattr(setup_environment, 'refresh_path_from_registry', lambda: True)
        platform_probe, common_probe = tmp_path / 'platform.txt', tmp_path / 'common.txt'
        cfg = write_config(configs, 'own.yaml', profile_config('latest', dependencies={
            PLATFORM_KEY: [_probe_command(platform_probe)], 'common': [_probe_command(common_probe)],
        }))
        # The setup process itself, as a step after Step 6 finds it
        later: list[tuple[list[str], dict[str, str | None]]] = []
        real_launcher = cast(Callable[..., object], setup_environment.create_launcher_script)

        def _launcher(*args: object, **kwargs: object) -> object:
            later.append((os.environ['PATH'].split(os.pathsep), {name: os.environ.get(name) for name in CONTROLS}))
            return real_launcher(*args, **kwargs)

        monkeypatch.setattr(setup_environment, 'create_launcher_script', _launcher)

        assert run_main([str(cfg), *INSTALL], claude_path=str(machine_binary)) == 0

        binary = release_binary(e2e_isolated_home['claude_dir'])
        for probe in (platform_probe, common_probe):
            claude, controls, path_entries = _read_probe(probe)
            assert same_path(claude, binary), claude
            assert controls == dict.fromkeys(CONTROLS, '1')
            assert same_path(path_entries[0], binary.parent), path_entries[:3]
        [(process_path, process_controls)] = later
        assert not any(same_path(entry, binary.parent) for entry in process_path if entry), process_path[:3]
        assert process_controls == dict.fromkeys(CONTROLS)

    @pytest.mark.skipif(not WINDOWS, reason='the registry refresh between the two lists runs on Windows only')
    @pytest.mark.usefixtures('channel')
    def test_the_common_list_gets_the_environment_after_the_registry_refresh(
        self, e2e_isolated_home: dict[str, Path], machine_binary: Path,
        configs: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """A PATH the refresh rebuilds reaches the common command with the profile's bin still first."""
        introduced = tmp_path / 'from-the-registry'
        introduced.mkdir()

        def _rebuild_from_registry() -> bool:
            os.environ['PATH'] = os.pathsep.join([str(introduced), os.environ['PATH']])
            return True

        monkeypatch.setattr(setup_environment, 'refresh_path_from_registry', _rebuild_from_registry)
        platform_probe, common_probe = tmp_path / 'platform.txt', tmp_path / 'common.txt'
        cfg = write_config(configs, 'own.yaml', profile_config('latest', dependencies={
            PLATFORM_KEY: [_probe_command(platform_probe)], 'common': [_probe_command(common_probe)],
        }))

        assert run_main([str(cfg), *INSTALL], claude_path=str(machine_binary)) == 0

        binary = release_binary(e2e_isolated_home['claude_dir'])
        _, _, platform_path = _read_probe(platform_probe)
        assert not any(same_path(entry, introduced) for entry in platform_path if entry)
        claude, controls, common_path = _read_probe(common_probe)
        assert same_path(claude, binary), claude
        assert controls == dict.fromkeys(CONTROLS, '1')
        assert same_path(common_path[0], binary.parent), common_path[:3]
        assert any(same_path(entry, introduced) for entry in common_path if entry), common_path

    def test_a_machine_binary_profile_adds_nothing(
        self, machine_binary: Path, configs: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """A dependency command of a profile that runs the machine's binary gets the run's own PATH and no controls."""
        monkeypatch.setattr(setup_environment, 'refresh_path_from_registry', lambda: True)
        probe = tmp_path / 'common.txt'
        cfg = write_config(configs, 'machine.yaml', {
            'name': 'Machine Release', 'command-names': ['mach'], 'dependencies': {'common': [_probe_command(probe)]},
        })
        first_entry = os.environ['PATH'].split(os.pathsep)[0]

        assert run_main([str(cfg), '--yes', '--no-admin', '--skip-install'], claude_path=str(machine_binary)) == 0

        _, controls, path_entries = _read_probe(probe)
        assert controls == dict.fromkeys(CONTROLS, '')
        assert path_entries[0] == first_entry


@pytest.mark.skipif(WINDOWS, reason='the sudo retry of a global npm install runs on Linux and macOS only')
@pytest.mark.usefixtures('e2e_isolated_home', 'project', 'channel', 'clean_controls')
class TestSudoRetry:
    """The sudo retry of a global npm install hands sudo the same dependency environment."""

    def test_sudo_receives_the_profile_release_environment(
        self, e2e_isolated_home: dict[str, Path], machine_binary: Path,
        configs: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """A failed global npm install is retried through sudo, which receives the profile's bin and the controls."""
        tools = tmp_path / 'tools'
        tools.mkdir()
        sudo_record = tmp_path / 'sudo-env.txt'
        values = ' '.join([*(f'"${{{name}-}}"' for name in CONTROLS), '"$PATH"'])
        scripts = {
            # sudo with cached credentials: records the environment it was
            # started with, then runs the command as the stand-in for root
            'sudo': (
                '#!/bin/sh\n'
                'if [ "$1" = "-n" ]; then exit 0; fi\n'
                f"printf '%s\\n' {values} > '{sudo_record}'\n"
                'export CCT_E2E_AS_ROOT=1\n'
                'exec "$@"\n'
            ),
            # npm whose global prefix only root can write
            'npm': '#!/bin/sh\n[ "${CCT_E2E_AS_ROOT-}" = 1 ]\n',
        }
        for name, body in scripts.items():
            script = tools / name
            script.write_text(body, encoding='utf-8')
            script.chmod(script.stat().st_mode | stat.S_IXUSR)
        monkeypatch.setenv('PATH', os.pathsep.join([str(tools), os.environ['PATH']]))
        monkeypatch.setattr(setup_environment, 'needs_sudo_for_npm', lambda: True)
        cfg = write_config(configs, 'own.yaml', profile_config(
            'latest', dependencies={'common': ['npm install -g cct-e2e-global-package']},
        ))

        assert run_main([str(cfg), *INSTALL], claude_path=str(machine_binary)) == 0

        lines = sudo_record.read_text(encoding='utf-8').splitlines()
        assert dict(zip(CONTROLS, lines[:-1], strict=True)) == dict.fromkeys(CONTROLS, '1')
        assert same_path(lines[-1].split(os.pathsep)[0], release_binary(e2e_isolated_home['claude_dir']).parent)
