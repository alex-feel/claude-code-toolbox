"""E2E test fixtures providing filesystem isolation and configuration loading.

This module provides comprehensive fixtures for E2E testing of setup_environment.py.
Every fixture uses function scope for complete test isolation, except
stub_releases, a session-wide builder of stub Claude Code releases whose
programs every test may run, and second_release, a real Claude Code release
other than the machine's, downloaded once per session for the real-binary
tests.
"""

import os
import shutil
import sys
from collections.abc import Generator
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
import yaml

from scripts import setup_environment
from tests.e2e import linked_entries_support
from tests.e2e.fake_scheduler import REGISTRY_VARIABLE
from tests.e2e.fake_scheduler import FakeScheduler
from tests.e2e.fake_scheduler import fake_platform
from tests.e2e.fixtures.installer_child import RECORD_VARIABLE as INSTALLER_RECORD_VARIABLE
from tests.e2e.fixtures.installer_child import RELEASE_URL_VARIABLE
from tests.e2e.hook_sync_recorder import FAILING_VARIABLE
from tests.e2e.hook_sync_recorder import INTERPRETER_MISSING_VARIABLE
from tests.e2e.hook_sync_recorder import RECORDER_VARIABLE
from tests.e2e.hook_sync_recorder import HookSyncRecorder
from tests.e2e.installer_child_support import INSTALLER_CHILD
from tests.e2e.installer_child_support import REPO_ROOT
from tests.e2e.installer_child_support import UNREACHABLE_RELEASE_URL
from tests.e2e.node_upgrade_support import ALL_VARIABLES as NODE_UPGRADE_VARIABLES
from tests.e2e.node_upgrade_support import CONFINEMENT_VARIABLE as NODE_CONFINEMENT_VARIABLE
from tests.e2e.node_upgrade_support import RECORD_VARIABLE as NODE_RECORD_VARIABLE
from tests.e2e.node_upgrade_support import NodeCommandRecorder
from tests.e2e.node_upgrade_support import replacements as node_upgrade_replacements
from tests.e2e.release_channel_support import FakeReleaseChannel
from tests.e2e.release_channel_support import RealRelease
from tests.e2e.release_channel_support import StubReleases
from tests.e2e.release_channel_support import install_second_release
from tests.e2e.user_environment_fake import ENVIRONMENT_VARIABLE as USER_ENVIRONMENT_VARIABLE
from tests.e2e.user_environment_fake import FakeUserEnvironment
from tests.e2e.user_environment_fake import replacements as user_environment_replacements


def _setup_modules() -> list[ModuleType]:
    """Every module object the setup script is imported as in this session."""
    return [
        module for module in (sys.modules.get(name) for name in ('setup_environment', 'scripts.setup_environment'))
        if module is not None
    ]


def _install_fake_scheduler(fake: FakeScheduler, monkeypatch: pytest.MonkeyPatch) -> None:
    """Make every setup module drive the fake instead of the machine's scheduler.

    The process counts as holding administrator rights, so a registration
    that needs them (a Windows task) succeeds on any host; tests of that
    requirement patch ``is_admin`` themselves. A fake shaped for another
    platform also replaces the platform the setup builds, so the backend of
    that platform runs on every CI operating system.
    """
    fake.save()
    for module in _setup_modules():
        monkeypatch.setattr(module, '_run_scheduler_command', fake)
        monkeypatch.setattr(module, 'is_admin', lambda: True)
        if fake.platform_name is not None:
            monkeypatch.setattr(module, 'default_scheduler_platform', lambda module=module: fake_platform(fake, module))


@pytest.fixture(autouse=True)
def fake_scheduler(
    request: pytest.FixtureRequest, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> FakeScheduler | None:
    """Replace the operating-system scheduler with a fake for every E2E test.

    A configuration with auto-update (the golden configuration among them)
    makes Step 25 register a daily job. The fake answers every scheduler
    command the toolbox runs and keeps the jobs in a registry file under the
    test's temporary directory, which it also hands to every child run
    through REGISTRY_VARIABLE, so a dependent refresh or a scheduled run
    sees the parent's jobs the way it would see a real scheduler's. The
    process counts as elevated (``is_admin`` answers True), so a Windows
    registration, which needs administrator rights, succeeds in a
    non-elevated test process too; tests of that requirement patch
    ``is_admin`` back to False.

    Tests marked ``real_scheduler`` opt out and reach the real scheduler.

    Returns:
        The fake, or None for a test that opted out.
    """
    if request.node.get_closest_marker('real_scheduler') is not None:
        return None
    registry = tmp_path / 'fake-scheduler.json'
    fake = FakeScheduler(registry)
    _install_fake_scheduler(fake, monkeypatch)
    monkeypatch.setenv(REGISTRY_VARIABLE, str(registry))
    return fake


@pytest.fixture(autouse=True)
def installer_record(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Run every Claude Code installer a setup run starts as the confined installer child.

    Step 1 runs the installer as a child process. In every E2E test that
    child is tests/e2e/fixtures/installer_child.py, which keeps the installer
    inside the isolated home and records its machine-wide steps (Git Bash,
    the PowerShell policy and the user PATH entry on Windows, and the
    installation of the machine's binary) into the file this fixture names,
    which child runs of the setup inherit. The setup and the installer read
    releases from an address nothing listens on, so no run reaches the
    release bucket; setup_release_channel points both at a FakeReleaseChannel.

    Returns:
        The record file the installer children append to.
    """
    record = tmp_path / 'installer-record.jsonl'
    command = [sys.executable, str(INSTALLER_CHILD)]
    for module in _setup_modules():
        monkeypatch.setattr(module, 'installer_command', lambda: list(command))
        monkeypatch.setattr(module, 'CLAUDE_RELEASES_BASE_URL', UNREACHABLE_RELEASE_URL)
    monkeypatch.setenv(INSTALLER_RECORD_VARIABLE, str(record))
    monkeypatch.setenv(RELEASE_URL_VARIABLE, UNREACHABLE_RELEASE_URL)
    monkeypatch.setenv('PYTHONPATH', os.pathsep.join(filter(None, [str(REPO_ROOT), os.environ.get('PYTHONPATH')])))
    if sys.platform != 'win32' and not os.environ.get('SHELL'):
        # The ~/.local/bin PATH step of the installer writes the profile of
        # the shell SHELL names, and writes nothing without one
        monkeypatch.setenv('SHELL', '/bin/bash')
    return record


@pytest.fixture(autouse=True)
def hook_sync_recorder(
    request: pytest.FixtureRequest, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> HookSyncRecorder | None:
    """Record the uv commands that prepare hook environments instead of running uv.

    Step 19 runs ``uv sync --script`` for every wired PEP 723 hook (the
    golden configuration's Python hook among them), and ``uv python find``
    after the first failed sync, which would reach the machine's uv, its
    cache and the network. The recorder replaces the runner of those
    commands in every setup module and keeps its records in a file under
    the test's temporary directory, which it also hands to every child run
    through RECORDER_VARIABLE, so a ``--profile all`` child, a dependent
    refresh or a source refresh records into the same file. A failure a
    test asks for through FAILING_VARIABLE or INTERPRETER_MISSING_VARIABLE
    never leaks into the next test.

    Tests marked ``real_uv_sync`` opt out and run the real uv.

    Returns:
        The recorder, or None for a test that opted out.
    """
    monkeypatch.delenv(FAILING_VARIABLE, raising=False)
    monkeypatch.delenv(INTERPRETER_MISSING_VARIABLE, raising=False)
    if request.node.get_closest_marker('real_uv_sync') is not None:
        monkeypatch.delenv(RECORDER_VARIABLE, raising=False)
        return None
    recorder = HookSyncRecorder(tmp_path / 'hook-syncs.jsonl')
    for module in _setup_modules():
        monkeypatch.setattr(module, '_run_hook_environment_uv', recorder)
    monkeypatch.setenv(RECORDER_VARIABLE, str(recorder.path))
    return recorder


@pytest.fixture(autouse=True)
def node_command_recorder(
    tmp_path: Path, tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch,
) -> NodeCommandRecorder:
    """Keep the machine's Node.js, the network and the package managers out of the Node.js step.

    Step 5 of a configuration with install-nodejs checks the installed
    Node.js against the release index and schedule of the Node.js project
    and may upgrade it through winget, an official installer, brew or
    apt-get. In every setup module the fixture serves the release documents
    from fixtures, read against a fixed day, makes a node outside the pytest
    base temporary directory count as absent (so only a stub a test builds
    is checked), and records every command and installer download instead
    of running it; the record file and the confinement reach child runs
    through the environment (see tests/e2e/node_upgrade_support.py). A
    failure or an upgraded version a test asks for never leaks into the
    next test.

    Returns:
        The recorder.
    """
    for variable in NODE_UPGRADE_VARIABLES:
        monkeypatch.delenv(variable, raising=False)
    recorder = NodeCommandRecorder(tmp_path / 'node-commands.jsonl')
    for module in _setup_modules():
        for name, value in node_upgrade_replacements(module, recorder).items():
            monkeypatch.setattr(module, name, value)
    monkeypatch.setenv(NODE_RECORD_VARIABLE, str(recorder.path))
    monkeypatch.setenv(NODE_CONFINEMENT_VARIABLE, str(tmp_path_factory.getbasetemp()))
    return recorder


@pytest.fixture(autouse=True)
def fake_user_environment(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> FakeUserEnvironment | None:
    """Keep the Windows user environment of the machine out of every E2E test.

    On Windows Step 7 of a base run sets the profile's OS environment
    variables with setx and reg delete in HKCU\\Environment, broadcasts the
    change, and a re-run reads the variables back from there to find the
    leftovers of earlier runs. In every setup module the fixture replaces the
    writer, the reader and the broadcast with a user environment kept in a
    file under the test's temporary directory, which it also hands to every
    child run through USER_ENVIRONMENT_VARIABLE. On Linux and macOS the setup
    writes the shell files of the isolated home, so nothing is replaced.

    Returns:
        The fake on Windows, None elsewhere.
    """
    monkeypatch.delenv(USER_ENVIRONMENT_VARIABLE, raising=False)
    if sys.platform != 'win32':
        return None
    fake = FakeUserEnvironment(tmp_path / 'user-environment.json')
    for module in _setup_modules():
        for name, value in user_environment_replacements(fake).items():
            monkeypatch.setattr(module, name, value)
    monkeypatch.setenv(USER_ENVIRONMENT_VARIABLE, str(fake.path))
    return fake


def _shaped_scheduler(
    fake_scheduler: FakeScheduler | None, monkeypatch: pytest.MonkeyPatch, **shape: Any,
) -> FakeScheduler:
    assert fake_scheduler is not None
    fake = FakeScheduler(fake_scheduler.registry, **shape)
    _install_fake_scheduler(fake, monkeypatch)
    return fake


@pytest.fixture
def cron_scheduler(fake_scheduler: FakeScheduler | None, monkeypatch: pytest.MonkeyPatch) -> FakeScheduler:
    """The fake as a Linux machine without a systemd user manager: the job is a crontab entry.

    The shape is written into the registry, so a child run started by the
    test answers the same way.

    Returns:
        The reshaped fake.
    """
    return _shaped_scheduler(fake_scheduler, monkeypatch, platform_name='linux', systemd=False)


@pytest.fixture
def linux_scheduler(fake_scheduler: FakeScheduler | None, monkeypatch: pytest.MonkeyPatch) -> FakeScheduler:
    """The fake as a Linux machine with a systemd user manager: the job is a user timer.

    Returns:
        The reshaped fake.
    """
    return _shaped_scheduler(fake_scheduler, monkeypatch, platform_name='linux')


@pytest.fixture
def windows_scheduler(fake_scheduler: FakeScheduler | None, monkeypatch: pytest.MonkeyPatch) -> FakeScheduler:
    """The fake as a Windows machine: the job is a Task Scheduler task that needs an elevated registration.

    Returns:
        The reshaped fake.
    """
    return _shaped_scheduler(fake_scheduler, monkeypatch, platform_name='win32')


@pytest.fixture(autouse=True)
def mock_claude_cli(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    """Prevent E2E tests from executing real Claude CLI commands.

    When Claude is installed locally, a run of a profile that runs the
    machine's binary looks it up with find_command('claude')
    (setup_claude_executable()) and then runs
    ``claude mcp add --scope {scope} ...`` which writes to real config files:
    - scope=project: writes to .mcp.json in the current working directory
    - scope=user: writes to ~/.claude.json (the global Claude config)

    By returning None for 'claude', this fixture ensures:
    1. No real ``claude mcp add`` subprocess is spawned during tests
    2. MCP server configuration is tested via file output verification only
    3. All other find_command() lookups (e.g., 'node', 'npm') pass through
       to the real implementation, preserving their test behavior

    This fixture is autouse=True to automatically apply to all E2E tests.
    Individual tests do NOT need to mock find_command separately for Claude.

    Tests marked ``real_binary`` opt out: they exercise the real Claude CLI
    against an isolated CLAUDE_CONFIG_DIR and provide their own isolation.
    """
    if request.node.get_closest_marker('real_binary') is not None:
        return

    original_find = setup_environment.find_command

    def mock_find(cmd: str) -> str | None:
        if cmd == 'claude':
            return None  # Pretend Claude is not installed
        return original_find(cmd)

    monkeypatch.setattr(setup_environment, 'find_command', mock_find)


def _isolated_home(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, home_name: str,
) -> Generator[dict[str, Path], None, None]:
    """Build the isolated home the E2E home fixtures yield, its folder named ``home_name``."""
    # Create isolated home directory
    home = tmp_path / home_name
    home.mkdir()

    # Create Claude user directory (~/.claude)
    claude_dir = home / '.claude'
    claude_dir.mkdir(parents=True)

    # Create local bin directory (~/.local/bin)
    local_bin = home / '.local' / 'bin'
    local_bin.mkdir(parents=True)

    # Create XDG config directory (~/.config/claude) - Linux/macOS
    config_claude = home / '.config' / 'claude'
    config_claude.mkdir(parents=True)

    # Create Windows AppData directories
    appdata_local = tmp_path / 'AppData' / 'Local'
    appdata_local.mkdir(parents=True)
    localappdata_claude = appdata_local / 'Claude'
    localappdata_claude.mkdir(parents=True)

    appdata_roaming = tmp_path / 'AppData' / 'Roaming'
    appdata_roaming.mkdir(parents=True)

    # Monkeypatch Path.home() to return our isolated home
    monkeypatch.setattr(Path, 'home', lambda: home)

    # Monkeypatch all home-related environment variables
    # Unix/Linux/macOS
    monkeypatch.setenv('HOME', str(home))

    # Windows
    monkeypatch.setenv('USERPROFILE', str(home))
    monkeypatch.setenv('LOCALAPPDATA', str(appdata_local))
    monkeypatch.setenv('APPDATA', str(appdata_roaming))

    # XDG Base Directory Specification (Linux)
    monkeypatch.setenv('XDG_CONFIG_HOME', str(home / '.config'))
    monkeypatch.setenv('XDG_DATA_HOME', str(home / '.local' / 'share'))

    # Create paths dictionary for easy access in tests
    paths = {
        'home': home,
        'claude_dir': claude_dir,
        'local_bin': local_bin,
        'config_claude': config_claude,
        'localappdata_claude': localappdata_claude,
        'appdata_roaming': appdata_roaming,
        'appdata_local': appdata_local,
    }

    # Prevent real Windows registry writes during E2E tests.
    # register_global_command() calls add_directory_to_windows_path() which
    # writes to HKCU\Environment\PATH. Mock to prevent real registry modification.
    if sys.platform == 'win32':
        monkeypatch.setattr(
            setup_environment,
            'add_directory_to_windows_path',
            lambda directory: (True, f'[mock] Would add {directory} to PATH'),
        )

    # Yield paths to the test
    yield paths

    # Post-test cleanup verification
    # Verify no artifacts leaked outside tmp_path
    # This is handled automatically by pytest's tmp_path fixture
    # but we verify the structure was used correctly

    # Verify home directory exists (test didn't accidentally delete it)
    if not home.exists():
        pytest.fail(
            'E2E isolated home: the home directory was deleted during the test - '
            'this may indicate a test bug',
        )


@pytest.fixture
def e2e_isolated_home(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> Generator[dict[str, Path], None, None]:
    """Create an isolated home directory with complete filesystem and environment isolation.

    This fixture provides:
    - Isolated home directory structure mimicking real user environment
    - Complete monkeypatching of Path.home() and all relevant environment variables
    - Pre-created directory structure required by setup_environment.py
    - Post-test cleanup verification to detect artifact leakage

    The fixture uses function scope to ensure complete isolation between tests.

    Args:
        tmp_path: pytest's built-in temporary directory fixture (auto-cleanup)
        monkeypatch: pytest's monkeypatch fixture for environment modification

    Yields:
        Dictionary containing all relevant paths:
        - home: The isolated home directory
        - claude_dir: ~/.claude directory
        - local_bin: ~/.local/bin directory
        - config_claude: ~/.config/claude directory (Linux/macOS)
        - localappdata_claude: AppData/Local/Claude directory (Windows)
        - appdata_roaming: AppData/Roaming directory (Windows)

    Example:
        def test_example(e2e_isolated_home):
            home = e2e_isolated_home["home"]
            claude_dir = e2e_isolated_home["claude_dir"]
            # Test code that uses isolated directories...
    """
    yield from _isolated_home(tmp_path, monkeypatch, 'home')


@pytest.fixture
def e2e_spaced_home(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> Generator[dict[str, Path], None, None]:
    """Create the isolated home of e2e_isolated_home in a folder whose name contains a space.

    A Windows account folder such as ``C:\\Users\\First Last`` holds a space,
    which an unquoted path in a command splits into two arguments.

    Args:
        tmp_path: pytest's built-in temporary directory fixture (auto-cleanup)
        monkeypatch: pytest's monkeypatch fixture for environment modification

    Yields:
        The same paths dictionary e2e_isolated_home yields.
    """
    yield from _isolated_home(tmp_path, monkeypatch, 'Test User')


@pytest.fixture
def golden_config() -> dict[str, Any]:
    """Load the golden configuration YAML for E2E testing.

    This fixture loads the comprehensive golden_config.yaml that contains
    ALL supported configuration keys for complete E2E test coverage.

    The golden config includes:
    - version: Configuration version recorded in the profile manifest
    - merge-keys: Selective merge keys (exercises warning path without inherit)
    - command-names: Array of command names/aliases
    - base-url: Resource URL (uses local mock_repo)
    - claude-code-version: Version specification
    - install-nodejs: Node.js installation flag
    - link-dirs: Entries the isolated profile links from another profile (projects)
    - link-from: The profile the linked entries come from (base)
    - dependencies: Platform-specific dependencies
    - agents: Agent markdown files
    - slash-commands: Slash command files
    - rules: Rule markdown files (user-scope)
    - skills: Skills configuration with name, base, files
    - files-to-download: Additional files with source/dest
    - hooks: Files and events configuration
    - mcp-servers: All transport types (http, sse, stdio)
    - os-env-variables: OS-level environment variables
    - command-defaults: System prompt and mode
    - user-settings: Raw settings.json content (camelCase keys), including
      model, permissions, env, alwaysThinkingEnabled, effortLevel,
      companyAnnouncements, and attribution
    - global-config: Raw ~/.claude.json content
    - status-line: Status line configuration

    Returns:
        Dictionary containing the parsed golden configuration.

    Raises:
        FileNotFoundError: If golden_config.yaml is missing (indicates Phase 1 incomplete)
        ValueError: If golden_config.yaml is empty or contains only comments

    Example:
        def test_parse_config(golden_config):
            assert golden_config["name"] == "E2E Test Environment"
            assert "mcp-servers" in golden_config
    """
    # Determine path to golden_config.yaml relative to this file
    # This file is at: tests/e2e/conftest.py
    # Golden config is at: tests/e2e/golden_config.yaml
    config_path = Path(__file__).parent / 'golden_config.yaml'

    if not config_path.exists():
        raise FileNotFoundError(
            f'golden_config.yaml not found at {config_path}. '
            'Ensure Phase 1 of E2E framework is complete.',
        )

    with config_path.open('r', encoding='utf-8') as f:
        config = yaml.safe_load(f)

    if config is None:
        raise ValueError('golden_config.yaml is empty or contains only comments')

    # Ensure proper type (yaml.safe_load returns Any)
    result: dict[str, Any] = config
    return result


@pytest.fixture
def golden_resolved_config(golden_config: dict[str, Any]) -> dict[str, Any]:
    """The golden configuration as a run records it in resolved-config.yaml.

    Applies the author-default component selection the way main() does
    (the golden components all default to selected) and strips the keys
    that name the profile, so the result is what write_manifest() renders
    and what validate_resolved_config() expects.

    Args:
        golden_config: The parsed golden configuration.

    Returns:
        The component-selected snapshot without command-names.
    """
    import argparse
    import copy

    config = copy.deepcopy(golden_config)
    components = [c for c in config.get('components') or [] if isinstance(c, dict)]
    args = argparse.Namespace(select=None, with_=None, without=None, yes=True, dry_run=False, origins={})
    selection = setup_environment.resolve_component_selection(components, args)
    if selection.is_active:
        setup_environment.apply_component_selection(config, selection)
    return setup_environment.resolved_config_snapshot(config)


@pytest.fixture
def mock_repo_path() -> Path:
    """Return the path to the mock repository for E2E testing.

    The mock repository contains sample files that simulate a remote
    repository structure. This is used with the file:// protocol
    in golden_config.yaml's base-url setting.

    Directory structure:
        tests/e2e/fixtures/mock_repo/
        ├── agents/
        │   └── e2e-test-agent.md
        ├── commands/
        │   └── e2e-test-command.md
        ├── rules/
        │   └── e2e-test-rule.md
        ├── skills/
        │   ├── SKILL.md
        │   └── e2e-test-skill.md
        ├── hooks/
        │   ├── e2e_test_hook.py
        │   ├── e2e_statusline.py
        │   ├── e2e_hook_helper.py        # hooks.helpers sibling module
        │   ├── e2e_test_hook.js          # JavaScript hook (standard)
        │   ├── e2e_test_hook_esm.mjs     # JavaScript hook (ES module)
        │   └── e2e_test_hook_cjs.cjs     # JavaScript hook (CommonJS)
        ├── configs/
        │   ├── e2e-hook-config.yaml
        │   ├── e2e-statusline-config.yaml
        │   ├── e2e-extra-file.txt
        │   └── e2e-js-hook-config.json   # Config for JavaScript hooks
        └── prompts/
            └── e2e-test-prompt.md

    Returns:
        Path object pointing to the mock_repo directory.

    Raises:
        AssertionError: If mock_repo directory doesn't exist (Phase 1 incomplete)

    Example:
        def test_file_download(mock_repo_path, e2e_isolated_home):
            agent_file = mock_repo_path / "agents" / "e2e-test-agent.md"
            assert agent_file.exists()
    """
    # This file is at: tests/e2e/conftest.py
    # Mock repo is at: tests/e2e/fixtures/mock_repo/
    repo_path = Path(__file__).parent / 'fixtures' / 'mock_repo'

    if not repo_path.exists():
        raise AssertionError(
            f'Mock repository not found at {repo_path}. '
            'Ensure Phase 1 of E2E framework is complete.',
        )

    return repo_path


@pytest.fixture(scope='session')
def stub_releases(tmp_path_factory: pytest.TempPathFactory) -> StubReleases:
    """Build stub Claude Code releases on demand, once per version for the whole session.

    uv is resolved here, when the fixture is first requested, because a
    setup run inside a test can rebuild PATH.

    Returns:
        The builder; its stub programs live in a session temporary directory.
    """
    return StubReleases(tmp_path_factory.mktemp('stub-releases'), shutil.which('uv'))


@pytest.fixture
def release_channel() -> Iterator[FakeReleaseChannel]:
    """Serve releases in the release bucket's layout from 127.0.0.1 for one test."""
    channel = FakeReleaseChannel().start()
    try:
        yield channel
    finally:
        channel.stop()


@pytest.fixture
def setup_release_channel(release_channel: FakeReleaseChannel, monkeypatch: pytest.MonkeyPatch) -> FakeReleaseChannel:
    """The fake release channel, read by the setup run and by every installer child it starts.

    Returns:
        The channel; a test adds its releases and moves its pointers.
    """
    for module in _setup_modules():
        monkeypatch.setattr(module, 'CLAUDE_RELEASES_BASE_URL', release_channel.url)
    monkeypatch.setenv(RELEASE_URL_VARIABLE, release_channel.url)
    return release_channel


@pytest.fixture(scope='session')
def second_release(tmp_path_factory: pytest.TempPathFactory) -> RealRelease:
    """Install a real Claude Code release other than the machine's, once for the whole session.

    The installer downloads it from the release bucket in target mode, verified
    against the bucket's manifest, into a session temporary directory; tests
    serve it from a FakeReleaseChannel or copy it, and never change it.

    Returns:
        The release; requesting it needs the machine's claude binary.
    """
    assert linked_entries_support.CLAUDE_CMD is not None, 'the second release is chosen against the machine binary'
    return install_second_release(tmp_path_factory.mktemp('second-release'), linked_entries_support.CLAUDE_CMD)
