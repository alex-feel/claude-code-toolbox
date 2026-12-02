"""Unit tests for the Claude Code a setup run starts for its own claude commands, and the Step 6 environment.

A run resolves one ClaudeExecutable: the release a profile that runs its own
release records (its source's for a profile that links content), started
with the update controls its launcher exports, or else the machine's binary
the lookup finds, started with nothing added. Steps 13 and 23 run every
claude command with it. The Step 6 dependency commands of a profile with its
own release start with an environment composed for each command: the run's
environment as it is then, the release's directory first on PATH and the
controls set; the sudo retry of a global npm install receives the same.
Those of a profile that runs the machine's binary start as a session of
that profile does: without the directories whose claude a manifest records
as a profile's own release, without their list, and with the update
controls the terminal of an enclosing session of such a release had.
"""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path
from types import ModuleType
from typing import Any
from unittest.mock import MagicMock
from unittest.mock import mock_open
from unittest.mock import patch

import pytest

from scripts import install_claude
from scripts import setup_environment
from scripts.setup_environment import ClaudeExecutable
from scripts.setup_environment import ProfileReleaseRecord

CONTROLS = {'DISABLE_AUTOUPDATER': '1', 'DISABLE_UPDATES': '1', 'CLAUDE_CODE_IDE_SKIP_AUTO_INSTALL': '1'}
RELEASE = ClaudeExecutable('/profiles/own/bin/claude', CONTROLS)
OK = subprocess.CompletedProcess([], 0, '', '')


def _record(path: Path) -> ProfileReleaseRecord:
    return ProfileReleaseRecord('2.1.900', 'latest', path, 'own', 'identity')


@pytest.fixture(autouse=True)
def _clear_controls(monkeypatch: pytest.MonkeyPatch) -> None:
    """Clear the controls a shell running the tests may export, so the ones the setup adds are told apart."""
    for name in CONTROLS:
        monkeypatch.delenv(name, raising=False)


class TestResolution:
    """setup_claude_executable() picks the profile's release or the machine's binary."""

    def test_a_profile_release_is_started_with_the_launcher_controls(self, tmp_path: Path) -> None:
        binary = tmp_path / 'own' / 'bin' / 'claude'

        with patch.object(setup_environment, 'find_command') as lookup:
            executable = setup_environment.setup_claude_executable(_record(binary))

        assert executable == ClaudeExecutable(str(binary), CONTROLS)
        lookup.assert_not_called()

    def test_the_controls_are_the_ones_every_launcher_of_a_profile_release_exports(self) -> None:
        assert dict(setup_environment.PROFILE_RELEASE_CONTROLS) == CONTROLS
        block = setup_environment._claude_binary_block(
            setup_environment.ProfileBinary(Path('/profiles/own/bin/claude'), 'own'), windows=False,
        )
        assert 'export ' + ' '.join(f'{name}={value}' for name, value in CONTROLS.items()) in block

    def test_a_machine_binary_run_starts_what_the_lookup_finds(self) -> None:
        with patch.object(setup_environment, 'find_command', return_value='/usr/bin/claude') as lookup:
            executable = setup_environment.setup_claude_executable(None)

        assert executable == ClaudeExecutable('/usr/bin/claude', {})
        lookup.assert_called_once_with('claude')

    def test_no_machine_binary_resolves_to_none(self) -> None:
        with patch.object(setup_environment, 'find_command', return_value=None):
            assert setup_environment.setup_claude_executable(None) is None


class TestCommandEnvironment:
    """A claude command starts with the run's environment, the executable's variables and the profile directory."""

    def test_the_controls_and_the_profile_directory_are_added(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv('CCT_UNIT_MARKER', 'kept')
        monkeypatch.setenv('CLAUDE_CONFIG_DIR', str(tmp_path / 'other'))

        env = RELEASE.environment(tmp_path / 'own')

        assert env['CCT_UNIT_MARKER'] == 'kept'
        assert env['CLAUDE_CONFIG_DIR'] == str(tmp_path / 'own')
        assert {name: env[name] for name in CONTROLS} == CONTROLS

    def test_the_base_profile_keeps_the_run_value(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.delenv('CLAUDE_CONFIG_DIR', raising=False)
        machine = ClaudeExecutable('/usr/bin/claude', {})

        env = machine.environment(None)

        assert 'CLAUDE_CONFIG_DIR' not in env
        assert not any(name in env for name in CONTROLS)


class TestDependencyEnvironment:
    """dependency_environment() reads the run's environment when the command starts."""

    def test_the_release_directory_goes_first_and_the_controls_are_set(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        binary = tmp_path / 'own' / 'bin' / 'claude'
        monkeypatch.setenv('PATH', os.pathsep.join(['/first', '/second']))

        env = setup_environment.dependency_environment(_record(binary))

        assert env['PATH'].split(os.pathsep) == [str(binary.parent), '/first', '/second']
        assert {name: env[name] for name in CONTROLS} == CONTROLS

    def test_a_path_rebuilt_later_is_the_one_composed(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        binary = tmp_path / 'own' / 'bin' / 'claude'
        monkeypatch.setenv('PATH', '/before')
        setup_environment.dependency_environment(_record(binary))
        monkeypatch.setenv('PATH', '/rebuilt')

        env = setup_environment.dependency_environment(_record(binary))

        assert env['PATH'].split(os.pathsep) == [str(binary.parent), '/rebuilt']
        assert os.environ['PATH'] == '/rebuilt'
        assert not any(name in os.environ for name in CONTROLS)


class TestMachineDependencyEnvironment:
    """machine_dependency_environment() starts a command as a session of the machine's binary starts."""

    def _release_dir(self, tmp_path: Path) -> Path:
        """Install a profile whose manifest records its own release, and return the release's directory."""
        binary = setup_environment.profile_release_binary(tmp_path / 'own')
        binary.parent.mkdir(parents=True)
        binary.write_bytes(b'release')
        (tmp_path / 'own' / 'manifest.json').write_text(
            json.dumps({'claude_code_binary': {'path': str(binary)}}), encoding='utf-8',
        )
        return binary.parent

    def test_a_session_of_a_profile_release_is_undone(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """The release's directory, its list and the records go; each recorded control gets its terminal value."""
        release_dir = self._release_dir(tmp_path)
        monkeypatch.setenv('PATH', os.pathsep.join([str(release_dir), '/first', '/second']))
        monkeypatch.setenv(setup_environment.PROFILE_RELEASE_DIRS_VARIABLE, str(release_dir))
        for name, value in CONTROLS.items():
            monkeypatch.setenv(name, value)
        caller = setup_environment.CALLER_CONTROL_PREFIX
        monkeypatch.setenv(f'{caller}DISABLE_AUTOUPDATER', '+')
        monkeypatch.setenv(f'{caller}DISABLE_UPDATES', '-')
        monkeypatch.setenv('CCT_UNIT_MARKER', 'kept')

        env = setup_environment.machine_dependency_environment()

        assert env['PATH'].split(os.pathsep) == ['/first', '/second']
        assert env['DISABLE_AUTOUPDATER'] == ''
        assert 'DISABLE_UPDATES' not in env
        assert env['CLAUDE_CODE_IDE_SKIP_AUTO_INSTALL'] == '1', 'a control without a record stays as it is'
        assert env['CCT_UNIT_MARKER'] == 'kept'
        assert setup_environment.PROFILE_RELEASE_DIRS_VARIABLE not in env
        assert not [name for name in env if name.startswith(caller)]
        assert os.environ['PATH'].split(os.pathsep)[0] == str(release_dir), 'the run keeps its own environment'
        assert os.environ['DISABLE_UPDATES'] == '1'

    def test_a_run_outside_such_a_session_starts_with_its_own_environment(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv('PATH', os.pathsep.join(['/first', '/second']))
        monkeypatch.setenv('DISABLE_UPDATES', '1')

        assert setup_environment.machine_dependency_environment() == dict(os.environ)


class TestInstallDependencies:
    """install_dependencies() starts every command with an environment composed when the command starts."""

    @pytest.mark.parametrize(
        ('system', 'command', 'expected'),
        [
            ('Linux', 'make tool', ['bash', '-c', 'make tool']),
            ('Linux', 'uv tool install ruff', ['bash', '-c', 'uv tool install --force ruff']),
            ('Windows', 'npm install -g tool', ['npm', 'install', '-g', 'tool']),
            ('Windows', 'uv tool install ruff', ['uv', 'tool', 'install', '--force', 'ruff']),
            ('Windows', 'Get-Item tool', ['powershell', '-NoProfile', '-Command', 'Get-Item tool']),
        ],
    )
    def test_every_command_form_gets_the_environment(self, system: str, command: str, expected: list[str]) -> None:
        composed: list[dict[str, str]] = []

        def _environment() -> dict[str, str]:
            composed.append({'MARK': str(len(composed))})
            return composed[-1]

        with (
            patch('platform.system', return_value=system),
            patch.object(setup_environment, 'run_command', return_value=OK) as run,
            patch.object(setup_environment, 'refresh_path_from_registry'),
        ):
            failed = setup_environment.install_dependencies({'common': [command, command]}, environment=_environment)

        assert failed == []
        assert [call.args[0] for call in run.call_args_list] == [expected, expected]
        assert [call.kwargs['env'] for call in run.call_args_list] == composed
        assert len(composed) == 2

    def test_without_an_environment_commands_inherit_the_run(self) -> None:
        with (
            patch('platform.system', return_value='Linux'),
            patch.object(setup_environment, 'run_command', return_value=OK) as run,
        ):
            setup_environment.install_dependencies({'common': ['make tool']})

        run.assert_called_once_with(['bash', '-c', 'make tool'], capture_output=False, env=None)

    def test_the_sudo_retry_receives_the_environment(self) -> None:
        environment = {'PATH': '/profiles/own/bin:/usr/bin', **CONTROLS}

        with (
            patch('platform.system', return_value='Linux'),
            patch.object(setup_environment, 'run_command', return_value=subprocess.CompletedProcess([], 1, '', '')),
            patch.object(setup_environment, 'needs_sudo_for_npm', return_value=True),
            patch.object(setup_environment, '_run_with_sudo_fallback', return_value=OK) as sudo,
        ):
            failed = setup_environment.install_dependencies(
                {'common': ['npm install -g tool']}, environment=lambda: environment,
            )

        assert failed == []
        sudo.assert_called_once_with(['npm', 'install', '-g', 'tool'], capture_output=False, timeout=600, env=environment)


SUDO_COMMAND = ['sudo', 'npm', 'install', '-g', 'tool']
SUDO_ENVIRONMENT = {'PATH': '/profiles/own/bin:/usr/bin'}


@pytest.mark.parametrize('script', [setup_environment, install_claude], ids=['setup_environment', 'install_claude'])
class TestSudoFallbackEnvironment:
    """_run_with_sudo_fallback() of each script hands sudo the environment it is given, in every tier."""

    @staticmethod
    def _run(script: ModuleType, monkeypatch: pytest.MonkeyPatch, *, cached: bool, tty: bool) -> MagicMock:
        """Run the helper with stdin not a terminal, so tier 2 (cached credentials) or tier 3 (/dev/tty) runs sudo."""
        monkeypatch.setattr(script.sys, 'platform', 'linux')

        def run(command: list[str], **_kwargs: Any) -> subprocess.CompletedProcess[str]:
            if command == ['sudo', '-n', 'true']:
                return subprocess.CompletedProcess(command, 0 if cached else 1, '', '')
            return OK

        recorder = MagicMock(side_effect=run)
        with (
            patch.object(script.sys.stdin, 'isatty', return_value=False),
            patch.object(script.subprocess, 'run', recorder),
            patch.object(script, '_dev_tty_sudo_available', return_value=tty),
            patch.object(script, 'open', mock_open(), create=True),
        ):
            assert script._run_with_sudo_fallback(['npm', 'install', '-g', 'tool'], env=SUDO_ENVIRONMENT) is OK
        return recorder

    @staticmethod
    def _sudo_kwargs(recorder: MagicMock) -> dict[str, Any]:
        """Return the keyword arguments of the one call that ran the command through sudo."""
        calls = [entry for entry in recorder.call_args_list if entry.args[0] == SUDO_COMMAND]
        assert len(calls) == 1, recorder.call_args_list
        return dict(calls[0].kwargs)

    def test_tier_1_terminal(self, script: ModuleType, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(script.sys, 'platform', 'linux')
        run = MagicMock(return_value=OK)

        with (
            patch.object(script.sys.stdin, 'isatty', return_value=True),
            patch.object(script.subprocess, 'run', run),
        ):
            script._run_with_sudo_fallback(['npm', 'install', '-g', 'tool'], env=SUDO_ENVIRONMENT)

        assert self._sudo_kwargs(run)['env'] == SUDO_ENVIRONMENT

    def test_tier_2_cached_credentials(self, script: ModuleType, monkeypatch: pytest.MonkeyPatch) -> None:
        recorder = self._run(script, monkeypatch, cached=True, tty=False)

        assert self._sudo_kwargs(recorder)['env'] == SUDO_ENVIRONMENT

    def test_tier_3_terminal_device(self, script: ModuleType, monkeypatch: pytest.MonkeyPatch) -> None:
        recorder = self._run(script, monkeypatch, cached=False, tty=True)

        sudo = self._sudo_kwargs(recorder)
        assert 'stdin' in sudo
        assert sudo['env'] == SUDO_ENVIRONMENT


class TestMcpCommands:
    """Every claude command of Steps 13 and 23 runs the run's executable with its environment."""

    def test_a_unix_stdio_server_is_added_with_the_release(self, tmp_path: Path) -> None:
        server = {'name': 'local', 'scope': 'user', 'command': 'tool-server'}

        with (
            patch('platform.system', return_value='Linux'),
            patch.object(setup_environment, 'run_command', return_value=OK) as run,
            patch.object(setup_environment, 'find_command') as lookup,
        ):
            assert setup_environment.configure_mcp_server(
                server, artifact_base_dir=tmp_path, remove_scopes=[], claude=RELEASE,
            )

        lookup.assert_not_called()
        add = run.call_args
        assert add.args[0][:3] == [RELEASE.path, 'mcp', 'add']
        assert {name: add.kwargs['env'][name] for name in CONTROLS} == CONTROLS
        assert add.kwargs['env']['CLAUDE_CONFIG_DIR'] == str(tmp_path)

    @pytest.mark.parametrize('system', ['Linux', 'Windows'])
    def test_an_http_server_is_added_with_the_release(self, system: str, tmp_path: Path) -> None:
        server = {'name': 'remote', 'scope': 'user', 'transport': 'http', 'url': 'http://127.0.0.1:9/r'}
        windows_env = setup_environment._WindowsBashEnv(unix_explicit_path='/usr/bin', unix_claude_cmd='/p/claude')

        with (
            patch('platform.system', return_value=system),
            patch.object(setup_environment, 'run_bash_command', return_value=OK) as bash,
            patch.object(setup_environment, '_prepare_windows_bash_env', return_value=windows_env) as prepare,
        ):
            assert setup_environment.configure_mcp_server(
                server, artifact_base_dir=tmp_path, remove_scopes=[], claude=RELEASE,
            )

        extra_env = bash.call_args.kwargs['extra_env']
        assert {name: extra_env[name] for name in CONTROLS} == CONTROLS
        assert extra_env['CLAUDE_CONFIG_DIR'] == str(tmp_path)
        if system == 'Windows':
            assert prepare.call_args.args[0] == RELEASE.path
        else:
            assert bash.call_args.args[0].startswith(RELEASE.path)

    def test_a_windows_stdio_server_is_added_with_the_release(self, tmp_path: Path) -> None:
        server = {'name': 'local', 'scope': 'user', 'command': 'tool-server'}
        windows_env = setup_environment._WindowsBashEnv(unix_explicit_path='/usr/bin', unix_claude_cmd='/p/claude')

        with (
            patch('platform.system', return_value='Windows'),
            patch.object(setup_environment, 'run_bash_command', return_value=OK) as bash,
            patch.object(setup_environment, '_prepare_windows_bash_env', return_value=windows_env),
        ):
            assert setup_environment.configure_mcp_server(
                server, artifact_base_dir=tmp_path, remove_scopes=[], claude=RELEASE,
            )

        extra_env = bash.call_args.kwargs['extra_env']
        assert {name: extra_env[name] for name in CONTROLS} == CONTROLS

    def test_no_executable_fails_the_server(self) -> None:
        server = {'name': 'remote', 'scope': 'user', 'transport': 'http', 'url': 'http://127.0.0.1:9/r'}

        assert setup_environment.configure_mcp_server(server, claude=None) is False

    @pytest.mark.parametrize('system', ['Linux', 'Windows'])
    def test_a_removal_runs_the_release(self, system: str, tmp_path: Path) -> None:
        windows_env = setup_environment._WindowsBashEnv(unix_explicit_path='/usr/bin', unix_claude_cmd='/p/claude')

        with (
            patch('platform.system', return_value=system),
            patch.object(setup_environment, 'run_command', return_value=OK) as run,
            patch.object(setup_environment, 'run_bash_command', return_value=OK) as bash,
            patch.object(setup_environment, '_prepare_windows_bash_env', return_value=windows_env),
        ):
            setup_environment._remove_mcp_server_from_cli_scopes(RELEASE, 'stale', ['user'], None, tmp_path)

        if system == 'Windows':
            env: dict[str, str] = bash.call_args.kwargs['extra_env']
        else:
            assert run.call_args.args[0][0] == RELEASE.path
            env = run.call_args.kwargs['env']
        assert {name: env[name] for name in CONTROLS} == CONTROLS
        assert env['CLAUDE_CONFIG_DIR'] == str(tmp_path)

    def test_every_server_of_step_13_gets_the_executable(self, tmp_path: Path) -> None:
        servers: list[dict[str, Any]] = [{'name': 'remote', 'scope': 'user', 'transport': 'http', 'url': 'http://x'}]

        with (
            patch.object(setup_environment, '_plan_mcp_server_action',
                         return_value=setup_environment.McpServerActionPlan('reconfigure', [], False)),
            patch.object(setup_environment, 'configure_mcp_server', return_value=True) as configure,
        ):
            setup_environment.configure_all_mcp_servers(servers, artifact_base_dir=tmp_path, claude=RELEASE)

        assert configure.call_args.kwargs['claude'] is RELEASE

    def test_a_deselected_server_is_removed_with_the_release(self, tmp_path: Path) -> None:
        deselected: dict[str, list[Any]] = {
            'agents': [], 'slash-commands': [], 'rules': [], 'skills': [],
            'mcp-servers': [{'name': 'extra', 'scope': 'user'}], 'files-to-download': [],
            'hooks-files': [], 'hooks-events': [],
        }

        with (
            patch.object(setup_environment, 'run_command', return_value=OK) as run,
            patch.object(setup_environment, 'find_command') as lookup,
        ):
            setup_environment.execute_deselection_cleanup(
                deselected, {}, agents_dir=tmp_path, commands_dir=tmp_path, rules_dir=tmp_path, skills_dir=tmp_path,
                hooks_dir=tmp_path, is_isolated=True, claude=RELEASE, config_dir=tmp_path / 'own',
            )

        lookup.assert_not_called()
        assert run.call_args.args[0] == [RELEASE.path, 'mcp', 'remove', 'extra', '--scope', 'user']
        env = run.call_args.kwargs['env']
        assert {name: env[name] for name in CONTROLS} == CONTROLS
        assert env['CLAUDE_CONFIG_DIR'] == str(tmp_path / 'own')
