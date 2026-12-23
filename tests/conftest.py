"""Pytest configuration and shared fixtures for all tests."""

import http.client
import importlib
import json
import os
import shutil
import ssl
import subprocess
import sys
import tempfile
import urllib.request
import uuid
from collections.abc import Callable
from collections.abc import Generator
from pathlib import Path
from typing import Any
from typing import NoReturn

import pytest
import yaml

from tests.winget_guard import winget_guard

pytest_plugins = ['pytester']

# Known test artifact names used by the post-test leak detector.
# Maintain this set when adding new test command names to the test suite.
_KNOWN_TEST_ARTIFACT_NAMES: frozenset[str] = frozenset({
    'test-cmd', 'test-env', 'valid', 'invalid name',
})

# The variable PowerShell takes the file of its module analysis cache from.
POWERSHELL_MODULE_CACHE_VARIABLE = 'PSModuleAnalysisCachePath'

# Add parent directory to path to import modules
sys.path.insert(0, str(Path(__file__).parent.parent))


def empty_mcp_stats() -> dict[str, int]:
    """Return the stats dict configure_all_mcp_servers produces for a no-op run.

    Tests that patch configure_all_mcp_servers must supply every key main()
    reads, so this helper keeps the stubbed shape in one place.

    Returns:
        All-zero stats dict matching the production key set.
    """
    return {
        'global_count': 0,
        'profile_count': 0,
        'combined_count': 0,
        'unchanged_count': 0,
        'strict_hidden_count': 0,
    }


# What the release channel answers in unit tests (_mock_profile_release_resolution):
# the release the latest pointer names, and the size of every release
UNIT_TEST_LATEST_RELEASE = '2.1.900'
UNIT_TEST_RELEASE_SIZE = 400_000_000


@pytest.fixture(autouse=True)
def _isolate_claude_config_dir(monkeypatch: pytest.MonkeyPatch) -> None:
    """Start every test with no ambient CLAUDE_CONFIG_DIR.

    main() exports CLAUDE_CONFIG_DIR for its setup-time child processes, so a
    main()-flow test of an isolated environment leaves the variable behind for
    the rest of the session. The same variable is exported by the launcher of
    any isolated profile, so a developer running the suite from inside such a
    session would inherit it too. Both would reach the non-isolated guard and
    fail tests for reasons unrelated to what they assert. Tests that exercise
    the guard or the export set the variable themselves.
    """
    monkeypatch.delenv('CLAUDE_CONFIG_DIR', raising=False)


@pytest.fixture(autouse=True)
def _isolate_profile_release_dirs(monkeypatch: pytest.MonkeyPatch) -> None:
    """Start every test with no list of the release directories own-release launchers put on PATH, and no record of controls.

    The launcher of a profile that runs its own release exports the list and
    the record of its caller's update controls for its session, so a
    developer running the suite from inside such a session would hand them
    to every launcher a test starts, whose machine-binary launch.sh would
    then drop those directories from the PATH the test built and set the
    recorded controls. Tests of the list and the record set them themselves.
    """
    from scripts.setup_environment import CALLER_CONTROL_PREFIX
    from scripts.setup_environment import PROFILE_RELEASE_DIRS_VARIABLE

    monkeypatch.delenv(PROFILE_RELEASE_DIRS_VARIABLE, raising=False)
    for name in list(os.environ):
        if name.upper().startswith(CALLER_CONTROL_PREFIX):
            monkeypatch.delenv(name, raising=False)


@pytest.fixture(autouse=True)
def _isolate_argument_twins(monkeypatch: pytest.MonkeyPatch) -> None:
    """Start every test with no environment twin of a setup argument.

    Each ENV_TWINS variable stands in for an argument of setup_environment's
    main(), and --env KEY=VALUE writes into the process environment for the
    rest of the process, so a main()-flow test that passes --env leaves its
    variable behind for the rest of the session. A developer whose shell
    exports one, CLAUDE_CODE_TOOLBOX_COMMAND_NAMES for instance, would steer
    every main()-flow test into another profile. Tests that exercise a twin
    set it themselves.
    """
    from scripts.setup_environment import ENV_TWINS

    for twin in ENV_TWINS:
        monkeypatch.delenv(twin.variable, raising=False)


@pytest.fixture(autouse=True)
def _restore_session_path(monkeypatch: pytest.MonkeyPatch) -> None:
    """Restore PATH after every test, whatever the code under test assigned to it.

    The setup code updates the session PATH in place: refresh_path_from_registry()
    rebuilds it from the Windows registry after installs (main() Step 13
    among other places), and the installers prepend the directories they
    create. A main()-flow test would hand that PATH to every later test, and
    a registry rebuild drops each directory that exists only in the process
    PATH -- such as the one a CI runner installs uv into -- so later lookups
    of those tools fail. Recording the current value through monkeypatch
    makes its undo put that value back.
    """
    monkeypatch.setenv('PATH', os.environ['PATH'])


@pytest.fixture(autouse=True)
def _restore_https_verification(monkeypatch: pytest.MonkeyPatch) -> None:
    """Restore ssl.SSLContext and urllib's default opener after every test.

    main() calls use_os_trust_store(), which points ssl.SSLContext at the
    truststore class for the rest of the process, so every later test would
    verify HTTPS against the operating system's trust store and build its
    contexts, a local test server's among them, from that class. urlopen()
    also keeps the opener it builds on its first call, and with it the TLS
    context of that moment, so a test that reaches urlopen() would decide
    the verification of every later one; each test therefore starts without
    that opener. Both go through monkeypatch, whose undo puts them back.
    """
    monkeypatch.setattr(ssl, 'SSLContext', ssl.SSLContext)
    monkeypatch.setattr('urllib.request._opener', None)


@pytest.fixture
def temp_dir() -> Generator[Path, None, None]:
    """Create a temporary directory for testing."""
    with tempfile.TemporaryDirectory() as tmpdir:
        yield Path(tmpdir)


@pytest.fixture
def mock_home_dir(temp_dir: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Mock home directory for testing."""
    monkeypatch.setattr(Path, 'home', lambda: temp_dir)
    return temp_dir


@pytest.fixture
def claude_user_dir(mock_home_dir: Path) -> Path:
    """Create and return Claude user directory."""
    claude_dir = mock_home_dir / '.claude'
    claude_dir.mkdir(exist_ok=True)
    return claude_dir


@pytest.fixture
def sample_environment_config() -> dict[str, Any]:
    """Return a sample environment configuration."""
    return {
        'name': 'Test Environment',
        'command-names': ['claude-test'],
        'base-url': 'https://example.com/repo',
        'dependencies': ['pytest', 'pyyaml'],
        'agents': ['agents/test-agent.md'],
        'mcp-servers': [
            {
                'name': 'test-server',
                'scope': 'user',
                'transport': 'http',
                'url': 'http://localhost:3000',
            },
        ],
        'slash-commands': ['commands/test-command.md'],
        'hooks': {
            'files': [
                'hooks/test-hook.py',
                'configs/test-hook-config.yaml',
            ],
            'events': [
                {
                    'event': 'PostToolUse',
                    'matcher': 'Edit|Write',
                    'type': 'command',
                    'command': 'test-hook.py',
                    'config': 'test-hook-config.yaml',
                },
            ],
        },
        'model': 'sonnet',
        'env-variables': {'TEST_VAR': 'test_value'},
        'permissions': {
            'default-mode': 'default',
            'allow': ['mcp__test'],
        },
        'command-defaults': {
            'system-prompt': 'prompts/test-prompt.md',
            'mode': 'replace',  # Optional: 'append' or 'replace' (default: 'replace')
        },
    }


@pytest.fixture
def valid_yaml_content(sample_environment_config: dict) -> str:
    """Return valid YAML content for testing."""
    return yaml.dump(sample_environment_config)


@pytest.fixture
def invalid_yaml_content() -> str:
    """Return invalid YAML content for testing."""
    return '''
name: Test
command-names:
  - "invalid name with spaces"
'''


@pytest.fixture
def mock_urls(monkeypatch: pytest.MonkeyPatch) -> None:
    """Mock URL fetching for testing."""

    def mock_urlopen(url, *args, **kwargs):
        # Mark args and kwargs as intentionally unused
        del args, kwargs

        class MockResponse:
            def read(self):
                if 'node' in str(url):
                    return json.dumps([{'version': 'v20.0.0', 'lts': 'Iron'}]).encode()
                if 'git-scm' in str(url):
                    return b'<a href="Git-2.40.0-64-bit.exe">Download</a>'
                return b'Mock content'

            def __enter__(self):
                return self

            def __exit__(self, *args):
                pass

        return MockResponse()

    import urllib.request

    monkeypatch.setattr(urllib.request, 'urlopen', mock_urlopen)


@pytest.fixture
def mock_commands(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """Mock system commands for testing."""
    commands_output = {
        'node': '--version: v20.0.0',
        'npm': 'v10.0.0',
        'claude': '--version: 0.8.0',
        'git': '--version: git version 2.40.0',
        'bash': '--version: GNU bash, version 5.0.0',
        'winget': 'v1.5.0',
        'python': '3.12.0',
        'py': '3.12.0',
    }

    def mock_which(cmd):
        if cmd in commands_output:
            return f'/usr/bin/{cmd}'
        return None

    def mock_run(cmd, *args, **kwargs):
        # Mark args and kwargs as intentionally unused
        del args, kwargs
        import subprocess

        cmd_name = cmd[0] if isinstance(cmd, list) else cmd.split()[0]

        # Remove .exe, .cmd extensions for Windows
        cmd_name = cmd_name.replace('.exe', '').replace('.cmd', '')

        if cmd_name in commands_output:
            return subprocess.CompletedProcess(
                cmd,
                0,
                commands_output.get(cmd_name, ''),
                '',
            )
        return subprocess.CompletedProcess(cmd, 1, '', 'Command not found')

    import subprocess

    monkeypatch.setattr(shutil, 'which', mock_which)
    monkeypatch.setattr(subprocess, 'run', mock_run)

    return commands_output


@pytest.fixture
def mock_platform(monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest) -> str:
    """Mock platform detection."""
    system = getattr(request, 'param', 'Linux')
    monkeypatch.setattr('platform.system', lambda: system)
    monkeypatch.setattr('platform.machine', lambda: 'x86_64')
    return system


@pytest.fixture
def environment_yaml_files(temp_dir: Path) -> dict[str, Path]:
    """Create sample environment YAML files for testing."""
    env_dir = temp_dir / 'environments' / 'library'
    env_dir.mkdir(parents=True, exist_ok=True)

    files = {}

    # Valid environment
    valid_env = env_dir / 'python.yaml'
    valid_env.write_text('''
name: Python Development
command-names:
  - claude-python
dependencies:
  - uv
  - pytest
agents:
  - my-agents/custom-agent.md
''')
    files['valid'] = valid_env

    # Invalid environment
    invalid_env = env_dir / 'invalid.yaml'
    invalid_env.write_text('''
name: Invalid
command-names:
  - "invalid name"
''')
    files['invalid'] = invalid_env

    # Empty environment
    empty_env = env_dir / 'empty.yaml'
    empty_env.write_text('')
    files['empty'] = empty_env

    return files


@pytest.fixture
def mock_env_vars(monkeypatch: pytest.MonkeyPatch) -> dict[str, str]:
    """Mock environment variables for testing."""
    env_vars = {
        'HOME': '/home/test',
        'USERPROFILE': 'C:\\Users\\test',
        'APPDATA': 'C:\\Users\\test\\AppData\\Roaming',
        'LOCALAPPDATA': 'C:\\Users\\test\\AppData\\Local',
        'PATH': '/usr/bin:/bin',
    }

    for key, value in env_vars.items():
        monkeypatch.setenv(key, value)

    return env_vars


@pytest.fixture
def mock_ssl_context(monkeypatch: pytest.MonkeyPatch) -> None:
    """Mock SSL context for testing certificate errors."""
    import ssl

    class MockSSLContext:
        def __init__(self):
            self.check_hostname = True
            self.verify_mode = ssl.CERT_REQUIRED

    def mock_create_default_context():
        return MockSSLContext()

    monkeypatch.setattr(ssl, 'create_default_context', mock_create_default_context)


@pytest.fixture(autouse=True)
def _guard_real_home_writes(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    """Prevent unit and E2E tests from writing to the real ~/.claude/ directory.

    Autouse safety guard that intercepts Path.open(), Path.write_text(),
    Path.write_bytes(), Path.mkdir(), Path.unlink(), and builtins.open()
    in the test process to detect writes targeting the real user home.
    Tests that legitimately need real home access can mark themselves with
    @pytest.mark.allow_real_home.

    Protected paths:
      - ~/.claude/ (Claude configuration directory)
      - ~/.local/bin/ (global command symlinks)
      - ~/.claude.json (global Claude config)
      - Shell config files (~/.bashrc, ~/.bash_profile, ~/.profile, ~/.zshrc,
        ~/.zprofile, ~/.config/fish/config.fish)

    An E2E test that runs main() gets its home from e2e_isolated_home or a
    sibling fixture; one that misses it writes the real profile directory and
    the global command wrappers, which this guard turns into a failure. The
    guard records the home before those fixtures patch it, because autouse
    fixtures are set up before the fixtures a test requests.
    """
    import builtins

    # Skip for tests explicitly marked as allowing real home access
    if request.node.get_closest_marker('allow_real_home'):
        return

    real_home = Path.home()
    assert real_home.exists(), (
        f'Guard initialization failed: home directory {real_home} does not exist'
    )

    # Pre-resolve all protected paths once at fixture initialization (not per-call)
    real_claude_dir = real_home / '.claude'
    real_claude_json = real_home / '.claude.json'
    real_local_bin = real_home / '.local' / 'bin'

    real_claude_resolved = str(real_claude_dir.resolve())
    real_local_bin_resolved = str(real_local_bin.resolve())
    real_claude_json_resolved = str(real_claude_json.resolve())
    protected_prefixes = (real_claude_resolved, real_local_bin_resolved)

    # Shell config files to protect from accidental writes
    shell_config_paths = [
        real_home / '.bashrc',
        real_home / '.bash_profile',
        real_home / '.profile',
        real_home / '.zshrc',
        real_home / '.zprofile',
        real_home / '.config' / 'fish' / 'config.fish',
        real_home / '.config' / 'fish',
    ]
    shell_config_resolved = [str(p.resolve()) for p in shell_config_paths]

    original_path_open = Path.open
    original_write_text = Path.write_text
    original_write_bytes = Path.write_bytes
    original_mkdir = Path.mkdir
    original_unlink = Path.unlink
    original_builtin_open = builtins.open

    def _check_path(path: Path, operation: str) -> None:
        """Raise if a test attempts to write under real home directories."""
        try:
            resolved = path.resolve()
        except (OSError, ValueError):
            return
        resolved_str = str(resolved)
        if (
            resolved_str.startswith(protected_prefixes)
            or resolved_str == real_claude_json_resolved
            or any(
                resolved_str == sc or resolved_str.startswith(sc + os.sep)
                for sc in shell_config_resolved
            )
        ):
            pytest.fail(
                f'Test attempted {operation} to real home directory: {resolved}\n'
                f'This test is missing mocks for Path.home() or filesystem writers.\n'
                f'Add @pytest.mark.allow_real_home to override (not recommended).',
            )

    def guarded_path_open(self, *args, **kwargs):
        mode = args[0] if args else kwargs.get('mode', 'r')
        if isinstance(mode, str) and ('w' in mode or 'a' in mode or 'x' in mode):
            _check_path(self, f'Path.open({mode!r})')
        return original_path_open(self, *args, **kwargs)

    def guarded_builtin_open(file, mode='r', *args, **kwargs):
        if (
            isinstance(mode, str)
            and ('w' in mode or 'a' in mode or 'x' in mode)
            and isinstance(file, (str, Path))
        ):
            _check_path(
                Path(file) if isinstance(file, str) else file,
                f'builtins.open({mode!r})',
            )
        return original_builtin_open(file, mode, *args, **kwargs)

    def guarded_write_text(self, *args, **kwargs):
        _check_path(self, 'write_text()')
        return original_write_text(self, *args, **kwargs)

    def guarded_write_bytes(self, *args, **kwargs):
        _check_path(self, 'write_bytes()')
        return original_write_bytes(self, *args, **kwargs)

    def guarded_mkdir(self, *args, **kwargs):
        _check_path(self, 'mkdir()')
        return original_mkdir(self, *args, **kwargs)

    def guarded_unlink(self, *args, **kwargs):
        _check_path(self, 'unlink()')
        return original_unlink(self, *args, **kwargs)

    monkeypatch.setattr(Path, 'open', guarded_path_open)
    monkeypatch.setattr(builtins, 'open', guarded_builtin_open)
    monkeypatch.setattr(Path, 'write_text', guarded_write_text)
    monkeypatch.setattr(Path, 'write_bytes', guarded_write_bytes)
    monkeypatch.setattr(Path, 'mkdir', guarded_mkdir)
    monkeypatch.setattr(Path, 'unlink', guarded_unlink)

    # Guard Fish shell subprocess (set -Ux modifies universal variables permanently)
    original_which = shutil.which

    def guarded_which(name, *args, **kwargs):
        if name == 'fish':
            return None
        return original_which(name, *args, **kwargs)

    monkeypatch.setattr(shutil, 'which', guarded_which)


@pytest.fixture(autouse=True)
def _reset_credential_lookups(monkeypatch: pytest.MonkeyPatch) -> None:
    """Start every test with no cached host-CLI token and no host marked as authenticated.

    resolve_credentials() asks the logged-in gh or glab once per host and
    caches the answer for the process, and get_auth_headers() records the
    hosts that needed credentials so the scheduled update job can warn about
    a private configuration. Both are process state a test must not inherit
    from an earlier one.
    """
    for module_name in ('setup_environment', 'scripts.setup_environment'):
        try:
            module = importlib.import_module(module_name)
        except ImportError:
            continue
        monkeypatch.setattr(module, '_CLI_TOKEN_CACHE', {})
        monkeypatch.setattr(module, '_AUTHENTICATED_HOSTS', {})


@pytest.fixture(autouse=True)
def _guard_real_scheduler(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    """Fail a unit test that reaches the real operating-system scheduler.

    Step 25 of main() registers, re-registers or removes the daily update
    job of a profile whose configuration declares auto-update, through one
    command runner for schtasks, launchctl, systemctl and crontab. A unit
    test must never register a real job on the machine running the suite,
    so the runner is replaced by a guard that fails the test. E2E tests
    replace it with a fake of their own, and tests marked real_scheduler
    opt out.
    """
    if request.node.get_closest_marker('real_scheduler'):
        return
    if 'e2e' in request.path.parts:
        return

    def _refuse(command: list[str]) -> NoReturn:
        pytest.fail(f'a unit test reached the real OS scheduler: {command!r}')

    for module_name in ('setup_environment', 'scripts.setup_environment'):
        try:
            module = importlib.import_module(module_name)
        except ImportError:
            continue
        monkeypatch.setattr(module, '_run_scheduler_command', _refuse)


@pytest.fixture(scope='session')
def _winget_record_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The directory holding the record file of each test's winget guard."""
    return tmp_path_factory.mktemp('winget-guard')


@pytest.fixture(autouse=True)
def _guard_real_winget(
    request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch, _winget_record_dir: Path,
) -> Generator[None, None, None]:
    """Fail a unit or E2E test whose process, or any process it starts, tries to run winget.

    winget writes the registration of a package it installs into the real
    user registry, which the redirected home of a test does not cover, so
    the registration outlives the test. Every process the subprocess module
    starts goes through subprocess.Popen._execute_child, which is replaced for the test: a
    command whose program is winget, or a shell command line that runs it,
    fails the test through pytest.fail before anything starts, and every
    other command starts with tests/winget_guard first on PYTHONPATH and the
    test's record file named, so a Python child refuses its own winget
    attempts and records them, and the test fails at teardown when the
    record holds any. A test that replaces the process starter itself never
    reaches the guard, and tests marked real_winget opt out.
    """
    if request.node.get_closest_marker('real_winget'):
        yield
        return
    record = _winget_record_dir / f'{uuid.uuid4().hex}.jsonl'

    def _refuse(command: str) -> NoReturn:
        pytest.fail(f'the test started winget: {command}')

    monkeypatch.setattr(
        subprocess.Popen, winget_guard.STARTER, winget_guard.guard_process_starts(_refuse, record),
    )
    yield
    attempts = winget_guard.read_attempts(record)
    if attempts:
        pytest.fail('a process the test started tried to run winget: ' + '; '.join(attempts))


@pytest.fixture(autouse=True, scope='session')
def _keep_powershell_module_cache_in_temp(tmp_path_factory: pytest.TempPathFactory) -> Generator[None, None, None]:
    """Send the module cache of every PowerShell a test starts to the session's temporary directory.

    Windows PowerShell caches what its modules export in a file below the
    local application data folder, which it resolves from USERPROFILE. Under
    the redirected home a test hands it that folder does not exist, the
    resolved path is empty, and a session that looks a command up and is
    still running when PowerShell writes the cache, some seconds later,
    leaves Microsoft/Windows/PowerShell/ModuleAnalysisCache below its working
    directory: the checkout, for a test that sets none. PowerShell takes the
    file from PSModuleAnalysisCachePath when the variable is set, and every
    environment a test builds for a PowerShell child starts from the process
    environment, so the variable names one file of the session there.
    """
    cache = tmp_path_factory.mktemp('powershell') / 'ModuleAnalysisCache'
    with pytest.MonkeyPatch.context() as session_patch:
        session_patch.setenv(POWERSHELL_MODULE_CACHE_VARIABLE, str(cache))
        yield


@pytest.fixture(autouse=True)
def _guard_real_os_env_reads(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    """Fail a unit test that reads the machine's own OS environment variables.

    A re-run of the base profile reads the value of every OS environment
    variable an earlier run set, where Step 7 writes it: the Windows user
    environment, or the shell configuration files under the real home on
    Linux and macOS. A unit test must decide what that read finds, so the
    reader is replaced by a guard that fails the test; a test hands the
    leftovers code a reader of its own. E2E tests read the isolated home's
    shell files, or the file-backed user environment their conftest installs
    on Windows. Tests of the reader itself call the reference they capture
    at import time.
    """
    if 'e2e' in request.path.parts:
        return

    def _refuse(name: str) -> NoReturn:
        pytest.fail(f'a unit test read the real OS environment variable {name!r}')

    for module_name in ('setup_environment', 'scripts.setup_environment'):
        try:
            module = importlib.import_module(module_name)
        except ImportError:
            continue
        monkeypatch.setattr(module, 'read_os_env_variable', _refuse)


@pytest.fixture(autouse=True)
def _guard_real_process_listing(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    """Fail a unit test that lists the machine's own running processes.

    A re-run of a profile whose earlier runs installed a Claude Code release
    it no longer runs asks whether a running process still executes that
    file, through executable_in_use(): /proc on Linux, the path each process
    was started from on macOS, Win32_Process on Windows. A unit test must decide what that listing
    finds, so the reader is replaced by a guard that fails the test; a test
    hands the leftovers code a reader of its own. E2E tests list the real
    processes. Tests of the reader itself call the reference they capture at
    import time.
    """
    if 'e2e' in request.path.parts:
        return

    def _refuse(path: Path) -> NoReturn:
        pytest.fail(f'a unit test reached the real process listing for {path}')

    for module_name in ('setup_environment', 'scripts.setup_environment'):
        try:
            module = importlib.import_module(module_name)
        except ImportError:
            continue
        monkeypatch.setattr(module, 'executable_in_use', _refuse)


@pytest.fixture(autouse=True)
def _mock_stale_controls_cleanup(monkeypatch: pytest.MonkeyPatch) -> None:
    """Prevent the stale-controls cleanup sweeps from touching the real filesystem.

    cleanup_stale_auto_update_controls and cleanup_stale_ide_extension_controls
    iterate ~/.claude/ subdirectories and write to settings.json and
    .claude.json files. In test environments, they must be mocked to prevent
    the conftest safety guard from blocking writes to real user paths.

    Tests that exercise the real implementations bypass this mock by capturing
    module-level references to the functions at test-module import time
    (collection happens before this function-scoped fixture patches the
    module attributes).
    """
    try:
        import setup_environment
        monkeypatch.setattr(
            setup_environment,
            'cleanup_stale_auto_update_controls',
            lambda **_kwargs: None,
        )
        monkeypatch.setattr(
            setup_environment,
            'cleanup_stale_ide_extension_controls',
            lambda **_kwargs: None,
        )
    except (ImportError, AttributeError):
        pass  # Not all test modules import setup_environment


@pytest.fixture(autouse=True)
def _mock_install_method_propagation(monkeypatch: pytest.MonkeyPatch) -> None:
    """Replace _propagate_install_method with a pass-through in unit tests.

    The propagation reads the real ~/.claude.json baseline and can turn an
    otherwise empty global-config into a non-empty one, which would make
    main()-flow unit tests write to the real home directory (blocked by the
    conftest safety guard). The pass-through returns global_config unchanged.

    Tests that exercise the real implementation bypass this mock by capturing
    a module-level reference to the function at test-module import time.
    """
    try:
        import setup_environment
        monkeypatch.setattr(
            setup_environment,
            '_propagate_install_method',
            lambda global_config, _primary_command_name, _auto_injected_items: global_config,
        )
    except (ImportError, AttributeError):
        pass  # Not all test modules import setup_environment


@pytest.fixture(autouse=True)
def _mock_manifest_write(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    """Prevent write_manifest from writing to real ~/.claude/.

    write_manifest writes manifest.json under the profile directory --
    ~/.claude/{cmd}/ for an isolated profile, ~/.claude/ for the base
    profile -- which is caught by _guard_real_home_writes. Tests that need to
    exercise it directly capture the real function at import time.
    """
    if request.node.get_closest_marker('allow_real_home'):
        return
    if 'e2e' in request.path.parts:
        return
    try:
        import setup_environment
        monkeypatch.setattr(setup_environment, 'write_manifest', lambda *_a, **_kw: True)
    except (ImportError, AttributeError):
        pass


@pytest.fixture(autouse=True)
def _mock_manifest_leftovers_patch(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    """Prevent the Step 23 manifest patch from rewriting a manifest under the real ~/.claude/.

    _record_manifest_leftovers() rewrites the manifest Step 20 wrote with
    what Step 23 removed, kept and dropped, which in a main()-flow unit test
    lies under the real home. Both module objects are patched, as the setup
    script is imported as setup_environment and as scripts.setup_environment.
    Tests that exercise it directly capture the real function at import time.
    """
    if request.node.get_closest_marker('allow_real_home'):
        return
    if 'e2e' in request.path.parts:
        return
    for module_name in ('setup_environment', 'scripts.setup_environment'):
        try:
            module = importlib.import_module(module_name)
        except ImportError:
            continue
        monkeypatch.setattr(module, '_record_manifest_leftovers', lambda *_a, **_kw: True)


@pytest.fixture(autouse=True)
def _mock_command_name_conflicts(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    """Replace command_name_conflicts with a check that finds nothing in unit tests.

    The real check reads every ~/.claude/*/manifest.json and ~/.local/bin of
    the machine running the suite, so a main()-flow unit test would pass or
    fail depending on which profiles and commands that machine has. The
    setup script is imported both as setup_environment and as
    scripts.setup_environment, which are distinct module objects, so both
    are patched. E2E tests run the real check inside their isolated home.

    Tests that exercise the real implementation bypass this mock by capturing
    a module-level reference to the function at test-module import time.
    """
    if request.node.get_closest_marker('allow_real_home'):
        return
    if 'e2e' in request.path.parts:
        return
    for module_name in ('setup_environment', 'scripts.setup_environment'):
        try:
            module = importlib.import_module(module_name)
        except ImportError:
            continue
        monkeypatch.setattr(module, 'command_name_conflicts', lambda *_a, **_kw: [])


@pytest.fixture(autouse=True)
def _mock_profile_registry_reads(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    """Make unit tests see no installed profile.

    main() reads the manifest of the profile it installs into (for the
    names and component delta it remembers, and for the configuration-switch
    guard) and lists every installed profile (for the pin effect, the
    destination warnings and the unrefreshed-profile lines). Both reads
    reach the real ~/.claude of the machine running the suite, so a
    main()-flow unit test would pass or fail depending on what that machine
    has installed. E2E tests run the real readers inside their isolated
    home, and tests of the readers themselves call them with their own
    paths.
    """
    if request.node.get_closest_marker('allow_real_home'):
        return
    if 'e2e' in request.path.parts:
        return
    for module_name in ('setup_environment', 'scripts.setup_environment'):
        try:
            module = importlib.import_module(module_name)
        except ImportError:
            continue
        monkeypatch.setattr(module, '_read_target_manifest', lambda *_a, **_kw: None)
        monkeypatch.setattr(module, 'installed_profiles', lambda *_a, **_kw: [])


@pytest.fixture(autouse=True)
def _mock_npm_shadowing_check(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    """Make main()-flow unit tests see no npm copy shadowing the bundled one.

    The real check runs the npm of the machine running the suite and reads its
    Node.js installation, so a unit test would print a warning, or not,
    depending on that machine. The setup script is imported both as
    setup_environment and as scripts.setup_environment, which are distinct
    module objects, so both are patched. E2E tests run the real check against
    the npm layouts they build.

    Tests that exercise the real implementation bypass this mock by capturing
    a module-level reference to the function at test-module import time.
    """
    if 'e2e' in request.path.parts:
        return
    for module_name in ('setup_environment', 'scripts.setup_environment'):
        try:
            module = importlib.import_module(module_name)
        except ImportError:
            continue
        monkeypatch.setattr(module, 'find_shadowing_global_npm', lambda: None)


@pytest.fixture(autouse=True)
def _mock_node_upgrade_planning(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    """Make main()-flow unit tests plan the Node.js step as an installation.

    The real planner runs the node of the machine running the suite and reads
    the Node.js release index and schedule over the network, and a planned
    upgrade would make Step 5 run winget, brew or apt-get. The replacement
    plans ``install`` without a Homebrew formula and names the stub as what
    Step 5 installs, so Step 5 calls _ensure_nodejs() exactly as a run
    without a Node.js upgrade does; the tests that care patch that function.
    Both module objects are patched (see _mock_npm_shadowing_check). E2E tests
    run the real planner against stub installations, release fixtures and a
    recorder of the commands. Tests of the planner itself bypass this mock
    through a module-level reference captured at import time.
    """
    if 'e2e' in request.path.parts:
        return
    for module_name in ('setup_environment', 'scripts.setup_environment'):
        try:
            module = importlib.import_module(module_name)
        except ImportError:
            continue
        monkeypatch.setattr(
            module, 'plan_node_upgrade',
            lambda *_args, _module=module, **_kwargs: _module.NodeUpgradePlan(
                'install', reason='not found', installs=('the stubbed installer of the unit tests',),
            ),
        )


@pytest.fixture(autouse=True)
def _mock_profile_release_resolution(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    """Make main()-flow unit tests resolve a fixed Claude Code release, asking no channel and running no binary.

    A run whose configuration says claude-code-binary: profile reads the
    release channel before the summary (the latest pointer and the manifest
    of the release it downloads) and probes the release the profile already
    holds by running its binary. The replacements make the latest pointer
    name UNIT_TEST_LATEST_RELEASE, give every release UNIT_TEST_RELEASE_SIZE
    and find no installed release, so a unit test neither reaches the network
    nor runs a file under the real ~/.claude. Both module objects are patched
    (see _mock_npm_shadowing_check). E2E tests read a FakeReleaseChannel and
    probe stub releases instead. Tests of the readers and the probe call the
    references they capture at import time.
    """
    if 'e2e' in request.path.parts:
        return
    for module_name in ('setup_environment', 'scripts.setup_environment'):
        try:
            module = importlib.import_module(module_name)
        except ImportError:
            continue
        monkeypatch.setattr(module, 'read_latest_release', lambda _fetch: UNIT_TEST_LATEST_RELEASE)
        monkeypatch.setattr(
            module, 'read_release_manifest',
            lambda version, _platform_path, _fetch, _module=module: _module.ProfileRelease(
                version, UNIT_TEST_RELEASE_SIZE, '0' * 64,
            ),
        )
        monkeypatch.setattr(module, 'probe_profile_release', lambda _binary: None)


@pytest.fixture(autouse=True)
def _guard_release_bucket(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    """Fail a unit test that sends a request to the Claude Code release bucket.

    _mock_profile_release_resolution keeps main()-flow unit tests off the
    release channel; this guard catches every other way a unit test could
    reach the bucket, such as a reader captured at import time called with
    the real fetcher. Every HTTP request of the setup goes through _urlopen,
    which the guard wraps: a URL below the bucket fails the test, any other
    request goes through. Both module objects are patched (see
    _mock_npm_shadowing_check). E2E tests point the setup at a
    FakeReleaseChannel instead.
    """
    if 'e2e' in request.path.parts:
        return
    for module_name in ('setup_environment', 'scripts.setup_environment'):
        try:
            module = importlib.import_module(module_name)
        except ImportError:
            continue

        def _guarded(
            target: str | urllib.request.Request, *, timeout: float | None, context: ssl.SSLContext | None,
            _real: Callable[..., http.client.HTTPResponse] = module._urlopen,
            _bucket: str = module.CLAUDE_RELEASES_BASE_URL,
        ) -> http.client.HTTPResponse:
            url = target if isinstance(target, str) else target.full_url
            if url.startswith(_bucket):
                pytest.fail(f'a unit test reached the Claude Code release bucket: {url}')
            return _real(target, timeout=timeout, context=context)

        monkeypatch.setattr(module, '_urlopen', _guarded)


@pytest.fixture(autouse=True)
def _mock_hook_environment_preparation(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    """Make main()-flow unit tests prepare no hook environment.

    The real step runs the machine's uv against the hooks a test wrote, so a
    unit test would reach the developer's uv cache and the network. Both
    module objects are patched (see _mock_npm_shadowing_check). E2E tests
    keep the step and replace the runner of its uv commands with a recorder
    instead, in the parent run and in every child run. Tests of the step
    itself bypass this mock through a module-level reference captured at
    import time and replace that runner themselves.
    """
    if 'e2e' in request.path.parts:
        return
    for module_name in ('setup_environment', 'scripts.setup_environment'):
        try:
            module = importlib.import_module(module_name)
        except ImportError:
            continue
        monkeypatch.setattr(
            module, 'prepare_hook_environments',
            lambda *_args, _module=module, **_kwargs: _module.HookEnvironmentResult([], [], [], None),
        )


@pytest.fixture(autouse=True)
def _mock_dependency_entry_observation(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    """Make main()-flow unit tests observe no content directory around the Step 6 dependency commands.

    The real observer lists the content directories of the profile a run
    installs, which in a main()-flow unit test is the real ~/.claude of the
    machine running the suite, so the dependency entries a test records
    would depend on that machine. The replacement observes no directory and
    still runs every command. Both module objects are patched (see
    _mock_npm_shadowing_check). E2E tests keep the real observer, which
    watches the isolated home while the dependency commands run for real.
    Tests of the observer itself call the reference they capture at import
    time.
    """
    if 'e2e' in request.path.parts:
        return
    for module_name in ('setup_environment', 'scripts.setup_environment'):
        try:
            module = importlib.import_module(module_name)
        except ImportError:
            continue
        monkeypatch.setattr(
            module, 'dependency_entry_observer',
            lambda profile_dir, _linked_entries, _module=module: _module.DependencyEntryObserver(profile_dir, ()),
        )


@pytest.fixture(autouse=True)
def _mock_old_binary_cleanup(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    """Replace install_claude._cleanup_old_claude_files with a no-op in unit tests.

    install_claude_native_windows() calls the cleanup first, and on Windows it
    deletes claude.exe.old and claude.exe.old.* from the real
    get_real_user_home()/.local/bin, where replacing a running binary leaves
    the previous one behind. Without this mock every unit test that reaches the
    native Windows installer would depend on that machine state and trip
    _guard_real_home_writes whenever such a file exists. The installer is
    imported both as install_claude and as scripts.install_claude, which are
    distinct module objects, so both are patched.

    Tests that exercise the real implementation bypass this mock by capturing
    a module-level reference to the function at test-module import time.
    """
    if request.node.get_closest_marker('allow_real_home'):
        return
    if 'e2e' in request.path.parts:
        return
    for module_name in ('install_claude', 'scripts.install_claude'):
        try:
            module = importlib.import_module(module_name)
        except ImportError:
            continue
        monkeypatch.setattr(module, '_cleanup_old_claude_files', lambda _directory: None)


@pytest.fixture(autouse=True)
def _mock_env_loader_generation(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    """Replace generate_env_loader_files with a no-op in main()-flow unit tests.

    Loader files are rebuilt on every isolated-mode run (even when every
    os-env entry is a deletion), so any main()-flow unit test that declares
    command-names would write env loader files under the real ~/.claude/{cmd}/
    (blocked by the conftest safety guard). The no-op returns an empty dict,
    matching the "nothing generated" main() path.

    Test classes that exercise the real implementation against tmp_path
    directories are excluded.
    """
    if request.node.get_closest_marker('allow_real_home'):
        return
    if 'e2e' in request.path.parts:
        return

    _excluded_classes = {
        'TestGenerateEnvLoaderFiles',
    }
    parent = request.node.getparent(pytest.Class)
    if parent is not None and parent.name in _excluded_classes:
        return

    try:
        import setup_environment
        monkeypatch.setattr(
            setup_environment,
            'generate_env_loader_files',
            lambda *_a, **_kw: {},
        )
    except (ImportError, AttributeError):
        pass


@pytest.fixture(autouse=True)
def _guard_windows_registry_writes(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    """Prevent unit tests from modifying Windows registry.

    On Windows, set_os_env_variable_windows() calls setx/reg,
    _broadcast_wm_settingchange() runs real setx/reg delete, and
    add_directory_to_windows_path() uses winreg.SetValueEx().
    This fixture mocks these at function level to avoid real registry writes.

    Tests that directly test these functions (identified by test class name)
    are excluded so they can exercise the real function with their own mocks.
    """
    if request.node.get_closest_marker('allow_real_home'):
        return
    if 'e2e' in request.path.parts:
        return
    if sys.platform != 'win32':
        return

    # Skip for test classes that directly test the guarded functions
    _excluded_classes = {
        'TestSetOsEnvVariableWindows',
        'TestBroadcastWmSettingchange',
        'TestSetOsEnvVariableWindowsBroadcast',
        'TestAddDirectoryToWindowsPathLength',
    }
    parent = request.node.getparent(pytest.Class)
    if parent is not None and parent.name in _excluded_classes:
        return

    try:
        import setup_environment
        monkeypatch.setattr(
            setup_environment, 'set_os_env_variable_windows', lambda *_a, **_kw: True,
        )
        monkeypatch.setattr(
            setup_environment, 'add_directory_to_windows_path',
            lambda *_a, **_kw: (True, '[mock] guarded'),
        )
        monkeypatch.setattr(
            setup_environment, '_broadcast_wm_settingchange', lambda *_a, **_kw: None,
        )
    except (ImportError, AttributeError):
        pass


@pytest.fixture(autouse=True, scope='session')
def _check_leaked_artifacts():
    """Detect test artifacts leaked to real filesystem after the session completes.

    Scans ~/.local/bin/ and ~/.claude/ for files/directories matching known
    test artifact names. Emits a warning (does not fail the session) if any
    are found, enabling early detection of guard bypasses.
    """
    import warnings

    yield  # Run after all tests

    real_home = Path.home()
    leaked = []

    # Check ~/.local/bin/ for test-named files
    local_bin = real_home / '.local' / 'bin'
    if local_bin.exists():
        for item in local_bin.iterdir():
            stem = item.stem if item.suffix else item.name
            if stem in _KNOWN_TEST_ARTIFACT_NAMES:
                leaked.append(str(item))

    # Check ~/.claude/ for test-named directories
    claude_dir = real_home / '.claude'
    if claude_dir.exists():
        leaked.extend(
            str(item)
            for item in claude_dir.iterdir()
            if item.is_dir() and item.name in _KNOWN_TEST_ARTIFACT_NAMES
        )

    if leaked:
        warnings.warn(
            f'Test artifacts leaked to real filesystem ({len(leaked)} files):\n'
            + '\n'.join(f'  - {f}' for f in sorted(leaked)),
            stacklevel=1,
        )
