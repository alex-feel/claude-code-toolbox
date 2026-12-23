"""Tests for the headers-helper of an http or sse MCP server.

A server's headers-helper reaches Claude Code as the entry's headersHelper
at every scope the setup writes: `claude mcp add-json` registers the whole
entry at the user, local and project scopes (`claude mcp add` has no option
for it), and the profile mcp.json carries it beside the url and headers.
The idempotent comparison treats it as a toolbox-controlled field, and an
isolated run re-roots a base config-home path in it the way it re-roots an
apiKeyHelper, with the same Windows tilde expansion.
"""

from __future__ import annotations

import contextlib
import json
import os
import shlex
import subprocess
import sys
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock
from unittest.mock import patch

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent / 'scripts'))

import setup_environment
from setup_environment import ConfigHomeReroot
from setup_environment import RerootedPath

PROFILE = 'team-1'
HELPER = 'uv run --no-project --python 3.12 ~/.claude/scripts/headers.py'


def _http_server(**extra: Any) -> dict[str, Any]:
    """Build an http server spec that declares HELPER, plus any extra fields."""
    return {
        'name': 'metrics-a',
        'transport': 'http',
        'url': 'https://metrics.example.com/api/mcp',
        'headers-helper': HELPER,
        **extra,
    }


def _completed(returncode: int = 0) -> subprocess.CompletedProcess[str]:
    return subprocess.CompletedProcess(args=[], returncode=returncode, stdout='', stderr='')


@pytest.fixture
def isolated_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Point every home lookup at a temporary home."""
    home = tmp_path / 'home'
    (home / '.claude').mkdir(parents=True)
    monkeypatch.setattr(Path, 'home', lambda: home)
    monkeypatch.setattr(setup_environment, 'get_real_user_home', lambda: home)
    monkeypatch.setenv('HOME', str(home))
    monkeypatch.setenv('USERPROFILE', str(home))
    return home


class TestHelperValue:
    """mcp_headers_helper() returns the command as Claude Code receives it."""

    def test_absent_or_empty_helper_is_none(self) -> None:
        assert setup_environment.mcp_headers_helper({'name': 'srv'}) is None
        assert setup_environment.mcp_headers_helper({'name': 'srv', 'headers-helper': ''}) is None

    def test_kept_as_written_outside_windows(self) -> None:
        with patch.object(setup_environment.sys, 'platform', 'linux'):
            assert setup_environment.mcp_headers_helper(_http_server()) == HELPER

    def test_tilde_paths_expanded_and_quoted_on_windows(self, isolated_home: Path) -> None:
        """cmd.exe resolves no ~, so the path is expanded and quoted as an apiKeyHelper's is."""
        with patch.object(setup_environment.sys, 'platform', 'win32'):
            value = setup_environment.mcp_headers_helper(_http_server())

        expected = os.path.normpath(str(isolated_home / '.claude' / 'scripts' / 'headers.py'))
        assert value == f'uv run --no-project --python 3.12 "{expected}"'


class TestExpectedEntry:
    """The predicted entry carries headersHelper alone or beside the parsed header."""

    @patch('platform.system', return_value='Linux')
    def test_http_helper_alone(self, mock_system: MagicMock) -> None:
        del mock_system
        with patch.object(setup_environment.sys, 'platform', 'linux'):
            entry = setup_environment._build_expected_mcp_entry(_http_server())
        assert entry == {
            'type': 'http',
            'url': 'https://metrics.example.com/api/mcp',
            'headersHelper': HELPER,
        }

    @patch('platform.system', return_value='Linux')
    def test_sse_helper_beside_header(self, mock_system: MagicMock) -> None:
        del mock_system
        server = _http_server(transport='sse', header='X-Tenant: alpha')
        with patch.object(setup_environment.sys, 'platform', 'linux'):
            entry = setup_environment._build_expected_mcp_entry(server)
        assert entry == {
            'type': 'sse',
            'url': 'https://metrics.example.com/api/mcp',
            'headers': {'X-Tenant': 'alpha'},
            'headersHelper': HELPER,
        }

    @patch('platform.system', return_value='Linux')
    def test_server_without_helper_has_no_key(self, mock_system: MagicMock) -> None:
        del mock_system
        server = {'name': 'srv', 'transport': 'http', 'url': 'https://x.example.com/mcp'}
        entry = setup_environment._build_expected_mcp_entry(server)
        assert entry is not None
        assert 'headersHelper' not in entry


class TestComparison:
    """headersHelper is a toolbox-controlled field of the idempotent comparison."""

    BASE: dict[str, Any] = {'type': 'http', 'url': 'https://metrics.example.com/api/mcp'}

    def test_same_helper_matches(self) -> None:
        entry = {**self.BASE, 'headersHelper': HELPER}
        assert setup_environment._mcp_entries_equal(dict(entry), entry)

    def test_changed_helper_does_not_match(self) -> None:
        live = {**self.BASE, 'headersHelper': HELPER}
        expected = {**self.BASE, 'headersHelper': HELPER.replace('headers.py', 'other.py')}
        assert not setup_environment._mcp_entries_equal(live, expected)

    def test_helper_added_to_a_stored_server_does_not_match(self) -> None:
        assert not setup_environment._mcp_entries_equal(dict(self.BASE), {**self.BASE, 'headersHelper': HELPER})

    def test_helper_dropped_from_the_configuration_does_not_match(self) -> None:
        assert not setup_environment._mcp_entries_equal({**self.BASE, 'headersHelper': HELPER}, dict(self.BASE))

    def test_server_without_helper_still_matches(self) -> None:
        assert setup_environment._mcp_entries_equal(dict(self.BASE), dict(self.BASE))


class TestRegistrationAtCliScopes:
    """A server with a helper is registered whole with `claude mcp add-json` at its CLI scope."""

    @pytest.mark.parametrize('scope', ['user', 'local', 'project'])
    def test_unix_runs_add_json_with_the_expected_entry(self, scope: str, tmp_path: Path) -> None:
        server = _http_server(scope=scope, header='X-Tenant: alpha')
        mock_run = MagicMock(return_value=_completed())
        mock_bash = MagicMock(return_value=_completed())
        with (
            patch('platform.system', return_value='Linux'),
            patch.object(setup_environment.sys, 'platform', 'linux'),
            patch.object(setup_environment, 'find_command', return_value='/usr/local/bin/claude'),
            patch.object(setup_environment, 'run_command', mock_run),
            patch.object(setup_environment, 'run_bash_command', mock_bash),
        ):
            assert setup_environment.configure_mcp_server(
                server, artifact_base_dir=tmp_path, remove_scopes=[],
                claude=setup_environment.setup_claude_executable(None),
            )
            expected = setup_environment._build_expected_mcp_entry(server)

        mock_bash.assert_not_called()
        add_calls = [c for c in mock_run.call_args_list if c.args[0][1:3] == ['mcp', 'add-json']]
        assert len(add_calls) == 1
        argv = add_calls[0].args[0]
        assert argv[:6] == ['/usr/local/bin/claude', 'mcp', 'add-json', '--scope', scope, 'metrics-a']
        assert json.loads(argv[6]) == expected
        assert add_calls[0].kwargs['env']['CLAUDE_CONFIG_DIR'] == str(tmp_path)

    def test_windows_hands_the_json_to_git_bash_in_a_variable(self) -> None:
        """Git Bash reads a pair of backslashes on its command line as one, so the JSON travels in the environment."""
        server = _http_server(scope='user', **{'headers-helper': 'uv run "C:\\tools\\headers.py"'})
        mock_bash = MagicMock(return_value=_completed())
        bash_env = MagicMock(unix_claude_cmd='/c/tools/claude', unix_explicit_path='/c/tools:/usr/bin')
        with (
            patch('platform.system', return_value='Windows'),
            patch.object(setup_environment.sys, 'platform', 'linux'),
            patch.object(setup_environment, 'find_command', return_value='C:/tools/claude.exe'),
            patch.object(setup_environment, '_prepare_windows_bash_env', return_value=bash_env),
            patch.object(setup_environment, 'run_bash_command', mock_bash),
        ):
            assert setup_environment.configure_mcp_server(
                server, remove_scopes=[], claude=setup_environment.setup_claude_executable(None),
            )
            expected = setup_environment._build_expected_mcp_entry(server)

        variable = setup_environment.MCP_ENTRY_JSON_VARIABLE
        bash_cmd = mock_bash.call_args.args[0]
        assert '\\' not in bash_cmd
        assert shlex.split(bash_cmd) == [
            '/c/tools/claude', 'mcp', 'add-json', '--scope', 'user', 'metrics-a', f'${variable}',
        ]
        assert json.loads(mock_bash.call_args.kwargs['extra_env'][variable]) == expected

    @pytest.mark.parametrize('system', ['Linux', 'Windows'])
    def test_a_profile_release_registers_with_its_update_controls(
        self, system: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """The add-json command of a profile with its own release starts that file with the controls its launcher sets."""
        # A shell inside a profile session exports the controls itself, which
        # would hide a command that leaves them out
        for name, _value in setup_environment.PROFILE_RELEASE_CONTROLS:
            monkeypatch.delenv(name, raising=False)
        release = setup_environment.ClaudeExecutable(
            str(tmp_path / 'bin' / 'claude'), dict(setup_environment.PROFILE_RELEASE_CONTROLS),
        )
        mock_run = MagicMock(return_value=_completed())
        mock_bash = MagicMock(return_value=_completed())
        bash_env = MagicMock(unix_claude_cmd='/c/profile/bin/claude', unix_explicit_path='/c/profile/bin:/usr/bin')
        with (
            patch('platform.system', return_value=system),
            patch.object(setup_environment.sys, 'platform', 'linux'),
            patch.object(setup_environment, '_prepare_windows_bash_env', return_value=bash_env),
            patch.object(setup_environment, 'run_command', mock_run),
            patch.object(setup_environment, 'run_bash_command', mock_bash),
        ):
            assert setup_environment.configure_mcp_server(
                _http_server(scope='user'), artifact_base_dir=tmp_path, remove_scopes=[], claude=release,
            )

        if system == 'Windows':
            assert '/c/profile/bin/claude' in mock_bash.call_args.args[0]
            environment = mock_bash.call_args.kwargs['extra_env']
        else:
            [add_call] = [c for c in mock_run.call_args_list if c.args[0][1:3] == ['mcp', 'add-json']]
            assert add_call.args[0][0] == release.path
            environment = add_call.kwargs['env']
        controls = dict(setup_environment.PROFILE_RELEASE_CONTROLS)
        assert {name: environment.get(name) for name in controls} == controls
        assert environment['CLAUDE_CONFIG_DIR'] == str(tmp_path)

    def test_failed_registration_reports_failure(self) -> None:
        with (
            patch('platform.system', return_value='Linux'),
            patch.object(setup_environment, 'find_command', return_value='/usr/local/bin/claude'),
            patch.object(setup_environment, 'run_command', return_value=_completed(1)),
        ):
            assert not setup_environment.configure_mcp_server(
                _http_server(scope='user'), remove_scopes=[], claude=setup_environment.setup_claude_executable(None),
            )

    def test_server_without_helper_keeps_mcp_add(self) -> None:
        server = {'name': 'srv', 'scope': 'user', 'transport': 'http', 'url': 'https://x.example.com/mcp'}
        mock_run = MagicMock(return_value=_completed())
        mock_bash = MagicMock(return_value=_completed())
        with (
            patch('platform.system', return_value='Linux'),
            patch.object(setup_environment, 'find_command', return_value='/usr/local/bin/claude'),
            patch.object(setup_environment, 'run_command', mock_run),
            patch.object(setup_environment, 'run_bash_command', mock_bash),
        ):
            assert setup_environment.configure_mcp_server(
                server, remove_scopes=[], claude=setup_environment.setup_claude_executable(None),
            )

        assert ' mcp add --scope user --transport http ' in mock_bash.call_args.args[0]
        assert not any(c.args[0][1:3] == ['mcp', 'add-json'] for c in mock_run.call_args_list)


class TestProfileScope:
    """The profile mcp.json carries the helper beside the url and headers."""

    def test_profile_config_writes_headers_helper(self, tmp_path: Path) -> None:
        config_path = tmp_path / 'mcp.json'
        server = _http_server(scope='profile', header='X-Tenant: alpha')
        with patch.object(setup_environment.sys, 'platform', 'linux'):
            assert setup_environment.create_mcp_config_file([server], config_path)

        stored = json.loads(config_path.read_text(encoding='utf-8'))['mcpServers']['metrics-a']
        assert stored == {
            'type': 'http',
            'url': 'https://metrics.example.com/api/mcp',
            'headers': {'X-Tenant': 'alpha'},
            'headersHelper': HELPER,
        }


class TestSkipOnRerun:
    """An unchanged helper keeps the stored server; a changed one registers it again."""

    def _store(self, config_dir: Path, entry: dict[str, Any]) -> None:
        (config_dir / '.claude.json').write_text(json.dumps({'mcpServers': {'metrics-a': entry}}), encoding='utf-8')

    def _plan(self, server: dict[str, Any], config_dir: Path) -> str:
        with (
            contextlib.chdir(config_dir),
            patch('platform.system', return_value='Linux'),
            patch.object(setup_environment.sys, 'platform', 'linux'),
        ):
            return setup_environment._plan_mcp_server_action(server, 'user', config_dir).action

    def test_unchanged_helper_skips(self, tmp_path: Path) -> None:
        self._store(tmp_path, {'type': 'http', 'url': 'https://metrics.example.com/api/mcp', 'headersHelper': HELPER})
        assert self._plan(_http_server(scope='user'), tmp_path) == 'skip'

    def test_changed_helper_reconfigures(self, tmp_path: Path) -> None:
        self._store(tmp_path, {'type': 'http', 'url': 'https://metrics.example.com/api/mcp', 'headersHelper': 'old'})
        assert self._plan(_http_server(scope='user'), tmp_path) == 'reconfigure'


class TestRerooting:
    """An isolated run moves a base config-home path of the helper into the profile."""

    def test_helper_is_rewritten_and_recorded(self, isolated_home: Path) -> None:
        servers = [_http_server(), {'name': 'plain', 'transport': 'http', 'url': 'https://x.example.com/mcp'}]
        reroot = ConfigHomeReroot(isolated_home / '.claude' / PROFILE, isolated_home, [PROFILE])
        with patch.object(setup_environment.sys, 'platform', 'linux'):
            records = reroot.apply({'mcp-servers': servers})

        rewritten = f'uv run --no-project --python 3.12 ~/.claude/{PROFILE}/scripts/headers.py'
        assert servers[0]['headers-helper'] == rewritten
        assert 'headers-helper' not in servers[1]
        assert records == [RerootedPath('mcp-servers', 'metrics-a headers-helper', HELPER, rewritten)]

    def test_helper_outside_the_config_home_stays(self, isolated_home: Path) -> None:
        servers = [_http_server(**{'headers-helper': '/opt/bin/get-mcp-auth-headers.sh'})]
        reroot = ConfigHomeReroot(isolated_home / '.claude' / PROFILE, isolated_home, [PROFILE])
        with patch.object(setup_environment.sys, 'platform', 'linux'):
            assert reroot.apply({'mcp-servers': servers}) == []
        assert servers[0]['headers-helper'] == '/opt/bin/get-mcp-auth-headers.sh'

    def test_windows_expansion_lands_inside_the_profile(self, isolated_home: Path) -> None:
        """The rewrite runs through rewrite_for_cmd() on Windows and the expansion follows it."""
        relocated = isolated_home / 'My Profiles' / PROFILE
        server = _http_server()
        with patch.object(setup_environment.sys, 'platform', 'win32'):
            ConfigHomeReroot(relocated, isolated_home, [PROFILE]).apply({'mcp-servers': [server]})
            value = setup_environment.mcp_headers_helper(server)

        expected = os.path.normpath(str(relocated / 'scripts' / 'headers.py'))
        assert value == f'uv run --no-project --python 3.12 "{expected}"'
