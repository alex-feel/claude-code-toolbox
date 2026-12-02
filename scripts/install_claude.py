"""
Cross-platform Claude Code installer.
Handles Git Bash (Windows), Node.js, and Claude Code CLI installation.
"""

import contextlib
import errno
import glob as glob_module
import hashlib
import json
import os
import platform
import re
import shutil
import ssl
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from collections.abc import Mapping
from pathlib import Path
from typing import Any
from typing import NoReturn
from typing import cast
from urllib.request import urlopen
from urllib.request import urlretrieve


# ANSI color codes for pretty output
class Colors:
    """ANSI color codes for terminal output."""

    _RED = '\033[0;31m'
    _GREEN = '\033[0;32m'
    _YELLOW = '\033[1;33m'
    _BLUE = '\033[0;34m'
    _CYAN = '\033[0;36m'
    _NC = '\033[0m'  # No Color
    _BOLD = '\033[1m'

    # Check if colors should be disabled
    _NO_COLOR = platform.system() == 'Windows' and not os.environ.get('WT_SESSION')

    # Public color attributes (computed properties)
    RED = '' if _NO_COLOR else _RED
    GREEN = '' if _NO_COLOR else _GREEN
    YELLOW = '' if _NO_COLOR else _YELLOW
    BLUE = '' if _NO_COLOR else _BLUE
    CYAN = '' if _NO_COLOR else _CYAN
    NC = '' if _NO_COLOR else _NC
    BOLD = '' if _NO_COLOR else _BOLD

    @classmethod
    def strip(cls) -> None:
        """Strip ANSI color codes for environments that don't support them."""
        if platform.system() == 'Windows' and not os.environ.get('WT_SESSION'):
            # Use setattr for dynamic attribute assignment on class variables
            for attr in ['RED', 'GREEN', 'YELLOW', 'BLUE', 'CYAN', 'NC', 'BOLD']:
                setattr(cls, attr, '')


# Configuration
MIN_NODE_VERSION = '18.0.0'
NODE_LTS_API = 'https://nodejs.org/dist/index.json'
GIT_WINDOWS_URL = 'https://git-scm.com/downloads/win'
GIT_GITHUB_API = 'https://api.github.com/repos/git-for-windows/git/releases/latest'
CLAUDE_NPM_PACKAGE = '@anthropic-ai/claude-code'
CLAUDE_INSTALLER_URL = 'https://claude.ai/install.ps1'
CLAUDE_GITHUB_RELEASES_API = 'https://api.github.com/repos/anthropics/claude-code/releases/latest'
# The release bucket: {version}/manifest.json and {version}/{platform}/{binary}
# for every release, and the latest and stable pointers
CLAUDE_RELEASES_BASE_URL = (
    'https://storage.googleapis.com/claude-code-dist-'
    '86c565f3-f756-42ad-8dfa-d59b1c096819/claude-code-releases'
)
# How the release bucket names a release (2.1.332); target mode
# (CLAUDE_CODE_TOOLBOX_INSTALL_DIR) installs only a version of this shape
EXACT_RELEASE_VERSION_PATTERN = re.compile(r'\d+\.\d+\.\d+')
CLAUDE_NPM_SLOWBUFFER_FIXED_VERSION: str | None = None  # Update when Anthropic fixes #9628
# Claude Code prints this and exits 0 when DISABLE_UPDATES blocks `claude install`
# or `claude update`. The official installer scripts run `claude install` and
# report success on its exit 0, so an exit-0 installer run can have installed nothing.
CLAUDE_UPDATES_DISABLED_MESSAGE = 'Updates are disabled by your administrator'
# Set once an official installer run in this process is refused by DISABLE_UPDATES:
# the failure guidance then stops recommending the official installer, which the
# same DISABLE_UPDATES refuses.
_disable_updates_refusal_observed = False

# Shell config marker block constants
SHELL_CONFIG_MARKER_START = '# >>> claude-code-toolbox >>>'
SHELL_CONFIG_MARKER_END = '# <<< claude-code-toolbox <<<'


# Logging functions
def info(msg: str) -> None:
    """Print info message."""
    print(f'{Colors.CYAN}[INFO]{Colors.NC} {msg}')


def success(msg: str) -> None:
    """Print success message."""
    print(f'{Colors.GREEN}[OK]{Colors.NC} {msg}')


def warning(msg: str) -> None:
    """Print warning message."""
    print(f'{Colors.YELLOW}[WARN]{Colors.NC} {msg}')


def error(msg: str) -> None:
    """Print error message."""
    print(f'{Colors.RED}[FAIL]{Colors.NC} {msg}', file=sys.stderr)


def _line_buffer_output_streams() -> None:
    """Make stdout and stderr write every line as it is printed, whatever they are connected to.

    Python buffers stdout in blocks when it is a file or a pipe, while each
    child process this program starts writes straight to the descriptors it
    inherits and stderr writes every line at once. A redirected run would
    hold its own stdout lines back until the buffer fills, so the file would
    show them after the output of children started later and after error
    lines printed later. A stream without ``reconfigure()``, such as an
    in-memory buffer a caller put in place of a standard stream, is left as
    it is.
    """
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, 'reconfigure', None)
        if reconfigure is not None:
            reconfigure(line_buffering=True)


def banner() -> None:
    """Print installation banner."""
    os_name = platform.system()
    print()
    print(f'{Colors.CYAN}============================================{Colors.NC}')
    print(f'{Colors.CYAN}  Claude Code {os_name} Installer{Colors.NC}')
    print(f'{Colors.CYAN}============================================{Colors.NC}')
    print()


def get_real_user_home() -> Path:
    """Get the real user's home directory, even when running under sudo.

    On Linux/macOS, when running with sudo, the HOME environment variable
    and Path.home() return /root instead of the actual user's home.
    This function detects the real user via SUDO_USER and returns their home.

    Returns:
        Path: The real user's home directory.
    """
    if sys.platform != 'win32':
        # Check if running under sudo (Unix-only)
        sudo_user = os.environ.get('SUDO_USER')
        if sudo_user:
            try:
                # Get the home directory of the user who invoked sudo
                # pwd is imported at module level for non-Windows platforms
                import pwd as pwd_module

                return Path(pwd_module.getpwnam(sudo_user).pw_dir)
            except KeyError:
                # User not found in password database, fall back
                warning(f'Could not find home directory for sudo user: {sudo_user}')

    # Windows or not running under sudo - use default home
    return Path.home()


def _get_shell_config_files() -> list[Path]:
    """Get shell configuration files for environment variable persistence.

    Returns all common shell config files, with Linux conditional
    filtering for zsh (only if installed) and fish (only if installed).
    On macOS, zsh is always included (default shell since Catalina),
    but fish is only included if installed.

    Returns:
        List of shell config file paths to update.
    """
    home = get_real_user_home()
    config_files: list[Path] = [
        # Bash files
        home / '.bashrc',
        home / '.bash_profile',
        home / '.profile',
        # Zsh files
        home / '.zshenv',
        home / '.zprofile',
        home / '.zshrc',
        # Fish files
        home / '.config' / 'fish' / 'config.fish',
    ]

    # On Linux, only include zsh files if zsh is installed
    if platform.system() == 'Linux' and not shutil.which('zsh'):
        config_files = [f for f in config_files if not f.name.startswith('.zsh')]

    # On both Linux and macOS, only include fish config if fish is installed
    if sys.platform != 'win32' and not shutil.which('fish'):
        config_files = [f for f in config_files if 'fish' not in str(f)]

    return config_files


def _is_fish_config(config_file: Path) -> bool:
    """Check if a config file path is a Fish shell config."""
    return 'fish' in str(config_file)


def run_command(cmd: list[str], capture_output: bool = True, **kwargs: Any) -> subprocess.CompletedProcess[str]:
    """Run a command and return the result with robust encoding handling.

    Uses UTF-8 encoding with 'replace' error handling to prevent UnicodeDecodeError
    on Windows when subprocess output contains characters not in the system codepage.

    Returns:
        subprocess.CompletedProcess[str]: The completed process result with decoded output.
    """
    try:
        # Debug: print command being run if not capturing output
        if not capture_output:
            info(f"Executing: {', '.join(cmd)}")
        return subprocess.run(
            cmd,
            capture_output=capture_output,
            encoding='utf-8',
            errors='replace',
            **kwargs,
        )
    except FileNotFoundError as e:
        error(f'Command not found: {cmd[0]} - {e}')
        return subprocess.CompletedProcess(cmd, 1, '', f'Command not found: {cmd[0]}')
    except Exception as e:
        error(f'Error running command {cmd[0]}: {e}')
        return subprocess.CompletedProcess(cmd, 1, '', str(e))


def is_admin() -> bool:
    """Check if running with admin/sudo privileges."""
    if platform.system() == 'Windows':
        try:
            import ctypes

            # Use getattr to handle platform-specific attributes
            windll = getattr(ctypes, 'windll', None)
            if windll is not None:
                return bool(windll.shell32.IsUserAnAdmin())
            return False
        except Exception:
            return False
    else:
        # Only available on Unix-like systems
        try:
            # Use getattr to safely access geteuid (Unix-only)
            geteuid = getattr(os, 'geteuid', None)
            if geteuid is not None:
                return bool(geteuid() == 0)
            return False
        except Exception:
            return False


def _prefer_windows_executable(cmd: str, resolved: str | None, search_path: str | None = None) -> str | None:
    """Prefer a launchable Windows wrapper over an extensionless shim.

    ``shutil.which()`` can resolve a command to the extensionless Unix shell
    shim that Node.js ships beside its Windows wrapper (for example the ``npm``
    script next to ``npm.cmd``). ``subprocess.run(..., shell=False)`` launches
    resolved paths through ``CreateProcess``, which cannot execute such a shim
    and fails with ``OSError`` ``[WinError 193] %1 is not a valid Win32
    application``. On Python builds before the gh-109590 fix (Windows
    ``shutil.which`` on CPython 3.12.0 and every 3.11-or-earlier release), the
    bare command name is probed ahead of the PATHEXT variants, so the shim
    wins. When ``resolved`` lacks an executable extension, fall back to the
    ``.exe``/``.cmd``/``.bat``/``.com`` sibling that Windows can launch.

    Args:
        cmd: The command name originally passed to ``shutil.which()``.
        resolved: The path ``shutil.which(cmd)`` returned (possibly ``None``).
        search_path: The PATH ``resolved`` was searched on, or None for the
            process PATH; the wrapper is searched on the same one.

    Returns:
        A launchable executable path when one is found, otherwise ``resolved``.
    """
    executable_suffixes = ('.exe', '.cmd', '.bat', '.com')
    if resolved and Path(resolved).suffix.lower() in executable_suffixes:
        return resolved
    # ``resolved`` is missing or a non-launchable shim. Probe each executable
    # extension explicitly: appending a PATHEXT extension makes shutil.which()
    # return the direct wrapper match on every Python version.
    for suffix in executable_suffixes:
        wrapper = shutil.which(cmd + suffix) if search_path is None else shutil.which(cmd + suffix, path=search_path)
        if wrapper:
            return wrapper
    return resolved


def _is_profile_release_file(candidate: str) -> bool:
    """Tell whether a claude file is the Claude Code release of a toolbox profile.

    A profile that runs its own release keeps it at <profile>/bin/claude[.exe],
    and the manifest in the profile directory records that file in its
    claude_code_binary field. The launcher of such a profile puts the file's
    directory first on PATH, so every claude a session of the profile looks up
    by name is that release; a lookup of the machine's binary must never take
    it.

    Args:
        candidate: A file a PATH directory holds under a claude name.

    Returns:
        True when the manifest in the directory above the file's directory
        records this very file as its profile's release; False otherwise,
        also when that manifest is missing or cannot be read.
    """
    if not os.path.isfile(candidate):
        return False
    manifest_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(candidate))), 'manifest.json')
    try:
        with open(manifest_path, encoding='utf-8') as manifest_file:
            manifest = json.load(manifest_file)
    except (OSError, ValueError):
        return False
    record = manifest.get('claude_code_binary') if isinstance(manifest, dict) else None
    recorded = record.get('path') if isinstance(record, dict) else None
    if not isinstance(recorded, str) or not recorded:
        return False
    try:
        return os.path.samefile(recorded, candidate)
    except OSError:
        return False


def _machine_claude_search_path() -> str | None:
    """Return the PATH a lookup of the machine's claude searches.

    Every PATH directory whose claude is a profile's own release
    (_is_profile_release_file()) is left out, so a setup or installer run
    started from a session of such a profile finds the machine's binary, or
    none, and never the profile's release.

    Returns:
        PATH without those directories, or None when PATH holds none of them
        and is searched as it is.
    """
    path = os.environ.get('PATH')
    if not path:
        return None
    names = ('claude.exe', 'claude') if sys.platform == 'win32' else ('claude',)
    directories = path.split(os.pathsep)
    kept = [
        directory for directory in directories
        if not (directory and any(_is_profile_release_file(os.path.join(directory, name)) for name in names))
    ]
    return os.pathsep.join(kept) if len(kept) < len(directories) else None


def find_command(cmd: str, fallback_paths: list[str] | None = None) -> str | None:
    """Find a command with robust platform-specific fallback search.

    For the 'claude' command, checks the native installer target path first
    to ensure the native binary is preferred over npm even when PATH ordering
    would resolve to the npm binary first, and never returns a profile's own
    release (_machine_claude_search_path()).

    Args:
        cmd: Command name to find (e.g., 'claude', 'node')
        fallback_paths: Optional list of additional paths to check

    Returns:
        Full path to command if found, None otherwise
    """
    # For 'claude' command: check native installer target FIRST
    # This ensures the native binary is preferred over npm even when
    # PATH ordering would resolve to the npm binary first.
    if cmd == 'claude':
        if sys.platform == 'win32':
            native_path = get_real_user_home() / '.local' / 'bin' / 'claude.exe'
        else:
            native_path = get_real_user_home() / '.local' / 'bin' / 'claude'
        try:
            if native_path.exists() and native_path.stat().st_size > 1000:
                return str(native_path)
        except (OSError, ValueError, TypeError):
            pass  # Path inaccessible or invalid

    # Primary: Use standard PATH search with retry for PATH synchronization.
    # A lookup of claude leaves out every directory holding a profile's own
    # release, which a session of that profile puts first on PATH
    search_path = _machine_claude_search_path() if cmd == 'claude' else None
    for attempt in range(2):
        cmd_path = shutil.which(cmd) if search_path is None else shutil.which(cmd, path=search_path)
        if sys.platform == 'win32':
            # shutil.which() can resolve a command to the extensionless Unix
            # shim shipped beside its Windows wrapper (e.g. 'npm' next to
            # 'npm.cmd'); subprocess.run(shell=False) cannot launch that shim
            # and raises WinError 193. Prefer the executable wrapper instead.
            cmd_path = _prefer_windows_executable(cmd, cmd_path, search_path)
        if cmd_path:
            # Normalize extension case on Windows for Git Bash compatibility
            # shutil.which() uses Windows PATHEXT which has uppercase extensions (.EXE)
            # but Git Bash is case-sensitive and needs lowercase (.exe)
            if sys.platform == 'win32':
                path_obj = Path(cmd_path)
                ext = path_obj.suffix
                if ext.upper() in ['.EXE', '.CMD', '.BAT', '.COM'] and ext != ext.lower():
                    cmd_path = str(path_obj.with_suffix(ext.lower()))
            return cmd_path

        # Brief delay for PATH synchronization (especially on Windows)
        if attempt == 0:
            time.sleep(0.5)

    # Secondary: Platform-specific common locations
    system = platform.system()
    common_paths: list[str] = []

    if system == 'Windows':
        if cmd == 'claude':
            common_paths = [
                # Native installer location (checked first)
                os.path.expandvars(r'%USERPROFILE%\.local\bin\claude.exe'),
                os.path.expandvars(r'%USERPROFILE%\.local\bin\claude'),
                # npm global installation paths
                os.path.expandvars(r'%APPDATA%\npm\claude.cmd'),
                os.path.expandvars(r'%APPDATA%\npm\claude'),
                os.path.expandvars(r'%ProgramFiles%\nodejs\claude.cmd'),
                os.path.expandvars(r'%LOCALAPPDATA%\Programs\claude\claude.exe'),
            ]
        elif cmd == 'node':
            common_paths = [
                # Official installer paths
                r'C:\Program Files\nodejs\node.exe',
                r'C:\Program Files (x86)\nodejs\node.exe',
                # nvm-windows: %APPDATA%\nvm\<version>\node.exe
                os.path.expandvars(r'%APPDATA%\nvm'),
                # fnm: %LOCALAPPDATA%\fnm_multishells\<id>\node.exe
                os.path.expandvars(r'%LOCALAPPDATA%\fnm_multishells'),
                # volta: %USERPROFILE%\.volta\bin\node.exe
                os.path.expandvars(r'%USERPROFILE%\.volta\bin\node.exe'),
                # scoop: %USERPROFILE%\scoop\apps\nodejs\current\node.exe
                os.path.expandvars(r'%USERPROFILE%\scoop\apps\nodejs\current\node.exe'),
                # scoop (alternative): %USERPROFILE%\scoop\shims\node.exe
                os.path.expandvars(r'%USERPROFILE%\scoop\shims\node.exe'),
                # chocolatey: C:\ProgramData\chocolatey\bin\node.exe
                r'C:\ProgramData\chocolatey\bin\node.exe',
            ]
        elif cmd == 'npm':
            common_paths = [
                r'C:\Program Files\nodejs\npm.cmd',
                r'C:\Program Files (x86)\nodejs\npm.cmd',
            ]
    else:
        # Unix-like systems
        if cmd == 'claude':
            common_paths = [
                # Native installer target (checked first for correct precedence)
                str(get_real_user_home() / '.local' / 'bin' / 'claude'),
                str(get_real_user_home() / '.npm-global' / 'bin' / 'claude'),
                '/usr/local/bin/claude',
                '/usr/bin/claude',
            ]
        elif cmd == 'node':
            common_paths = [
                '/usr/local/bin/node',
                '/usr/bin/node',
            ]
        elif cmd == 'npm':
            common_paths = [
                '/usr/local/bin/npm',
                '/usr/bin/npm',
            ]

    # Check common locations
    for path in common_paths:
        expanded = os.path.expandvars(path)
        expanded_path = Path(expanded)

        # Direct file check
        if expanded_path.exists() and expanded_path.is_file():
            return str(expanded_path.resolve())

        # Directory-based search for version managers (nvm, fnm)
        # These store node.exe in subdirectories like: nvm/<version>/node.exe
        if expanded_path.exists() and expanded_path.is_dir() and cmd == 'node':
            # Search for node.exe in subdirectories (one level deep)
            pattern = str(expanded_path / '*' / 'node.exe')
            matches = glob_module.glob(pattern)
            if matches:
                # Return the most recently modified (likely active version)
                matches.sort(key=lambda x: os.path.getmtime(x), reverse=True)
                return str(Path(matches[0]).resolve())

    # Tertiary: Custom fallback paths
    if fallback_paths:
        for path in fallback_paths:
            expanded = os.path.expandvars(path)
            if Path(expanded).exists():
                return str(Path(expanded).resolve())

    return None


def _classify_localappdata_claude() -> str:
    """Classify a Claude installation that may be from the native installer or winget.

    Distinguishes between native installer and winget by checking for
    winget package metadata in the WinGet Packages directory. Both the
    legacy path (%LOCALAPPDATA%\\Programs\\claude) and current portable
    installers can result in a binary that needs classification.

    Returns:
        'winget' if winget package metadata is found, 'native' otherwise.
    """
    winget_packages = Path(os.path.expandvars(r'%LOCALAPPDATA%\Microsoft\WinGet\Packages'))
    if winget_packages.exists():
        try:
            for item in winget_packages.iterdir():
                if 'claude' in item.name.lower() and item.is_dir():
                    return 'winget'
        except OSError:
            pass
    return 'native'


def verify_claude_installation() -> tuple[bool, str | None, str]:
    """Verify Claude installation with source detection and explicit file existence checks.

    This function performs robust verification by checking actual file existence,
    not just PATH availability. It distinguishes between different installation sources
    to prevent false positives when native installer fails but npm installation exists.

    Both Windows and Unix branches check the native installer path explicitly first,
    before falling back to PATH search.

    Returns:
        Tuple of (is_installed, path, source) where:
        - is_installed: True if Claude exists and is accessible
        - path: Full path to Claude executable (or None if not found)
        - source: Installation source ('native', 'npm', 'winget', 'unknown', 'none')

    Note:
        Minimum file size check (1KB) ensures the file is not empty or corrupted.
    """
    result: tuple[bool, str | None, str]

    if sys.platform == 'win32':
        # Check native installer location first
        native_path = get_real_user_home() / '.local' / 'bin' / 'claude.exe'
        if native_path.exists() and native_path.stat().st_size > 1000:
            result = (True, str(native_path), 'native')
        else:
            # Check npm global installation locations
            npm_cmd = Path(os.path.expandvars(r'%APPDATA%\npm\claude.cmd'))
            if npm_cmd.exists():
                result = (True, str(npm_cmd), 'npm')
            else:
                npm_exe = Path(os.path.expandvars(r'%APPDATA%\npm\claude'))
                if npm_exe.exists():
                    result = (True, str(npm_exe), 'npm')
                else:
                    # Check %LOCALAPPDATA%\Programs\claude (native installer or winget)
                    programs_path = Path(os.path.expandvars(r'%LOCALAPPDATA%\Programs\claude\claude.exe'))
                    if programs_path.exists() and programs_path.stat().st_size > 1000:
                        source = _classify_localappdata_claude()
                        result = (True, str(programs_path), source)
                    else:
                        # Check winget portable installation (InstallerType: portable)
                        winget_links = Path(os.path.expandvars(r'%LOCALAPPDATA%\Microsoft\WinGet\Links\claude.exe'))
                        if winget_links.exists():
                            result = (True, str(winget_links), 'winget')
                        else:
                            # Fallback to PATH search (with source detection)
                            claude_path = find_command('claude')
                            if claude_path:
                                source = 'unknown'
                                claude_lower = claude_path.lower()
                                if 'npm' in claude_lower or 'roaming' in claude_lower:
                                    source = 'npm'
                                elif '.local\\bin' in claude_lower:
                                    source = 'native'
                                elif 'programs\\claude' in claude_lower:
                                    source = _classify_localappdata_claude()
                                elif 'winget\\links' in claude_lower or 'winget\\packages' in claude_lower:
                                    source = 'winget'
                                result = (True, claude_path, source)
                            else:
                                result = (False, None, 'none')
    else:
        # Non-Windows platforms: check native path explicitly first (mirrors Windows branch)
        native_path = get_real_user_home() / '.local' / 'bin' / 'claude'
        if native_path.exists() and native_path.stat().st_size > 1000:
            result = (True, str(native_path), 'native')
        else:
            claude_path = find_command('claude')
            if claude_path:
                if 'npm' in claude_path or '.npm-global' in claude_path:
                    result = (True, claude_path, 'npm')
                elif '.local/bin' in claude_path or '.claude/bin' in claude_path:
                    result = (True, claude_path, 'native')
                elif '/usr/local/bin' in claude_path:
                    # /usr/local/bin could be npm or native -- classify as unknown
                    # to trigger proper detection via npm list -g
                    result = (True, claude_path, 'unknown')
                else:
                    result = (True, claude_path, 'unknown')
            else:
                result = (False, None, 'none')

    return result


def _dev_tty_sudo_available() -> bool:
    """Check if sudo can acquire credentials via /dev/tty in non-interactive mode.

    When stdin is piped (e.g., curl | bash), sudo cannot prompt via stdin.
    However, if /dev/tty is available, sudo can be invoked with stdin
    redirected from /dev/tty to prompt the user directly on the terminal.

    Returns:
        True if /dev/tty is available and sudo can be used through it,
        False otherwise.
    """
    if sys.platform != 'win32':
        try:
            with open('/dev/tty'):
                return True
        except OSError:
            pass
    return False


def _run_with_sudo_fallback(
    cmd: list[str],
    *,
    capture_output: bool = True,
    timeout: int = 30,
    tty_timeout: int = 60,
    env: Mapping[str, str] | None = None,
) -> subprocess.CompletedProcess[str] | None:
    """Run a command with sudo, using a three-tier fallback strategy.

    Tier 1: Interactive mode (stdin is a TTY) -- sudo prompts directly.
    Tier 2: Cached credentials (sudo -n true succeeds) -- sudo without prompt.
    Tier 3: /dev/tty available -- sudo with stdin redirected from /dev/tty.

    If all tiers fail, returns None without running the command.

    Args:
        cmd: Command to execute with sudo prepended
             (e.g., ['npm', 'uninstall', '-g', 'pkg']).
        capture_output: Whether to capture stdout/stderr.
        timeout: Timeout in seconds for Tier 1 and Tier 2 attempts.
        tty_timeout: Timeout for Tier 3 (/dev/tty) attempt. Longer because
                     the user may need time to type their password.
        env: The environment sudo starts with, or None for this process's;
             what sudo hands the command is decided by its own policy.

    Returns:
        CompletedProcess if sudo was attempted (check returncode for success),
        None if no sudo mechanism was available.
    """
    if sys.platform != 'win32':
        sudo_cmd = ['sudo'] + cmd

        # Tier 1: Interactive mode -- user can enter password at stdin
        if sys.stdin.isatty():
            try:
                return subprocess.run(
                    sudo_cmd,
                    capture_output=capture_output,
                    encoding='utf-8',
                    errors='replace',
                    timeout=timeout,
                    env=env,
                )
            except subprocess.TimeoutExpired:
                warning(f'Sudo command timed out after {timeout} seconds')
                return None
            except FileNotFoundError:
                warning('sudo command not found')
                return None

        # Tier 2: Non-interactive with cached credentials
        try:
            cred_check = subprocess.run(
                ['sudo', '-n', 'true'],
                capture_output=True,
                timeout=5,
            )
            if cred_check.returncode == 0:
                try:
                    return subprocess.run(
                        sudo_cmd,
                        capture_output=capture_output,
                        encoding='utf-8',
                        errors='replace',
                        timeout=timeout,
                        env=env,
                    )
                except subprocess.TimeoutExpired:
                    warning(f'Sudo command timed out after {timeout} seconds')
                    return None
                except FileNotFoundError:
                    return None
        except (subprocess.TimeoutExpired, FileNotFoundError):
            pass

        # Tier 3: /dev/tty available -- redirect sudo stdin from terminal
        if _dev_tty_sudo_available():
            info('Terminal available via /dev/tty - attempting sudo with terminal prompt...')
            try:
                with open('/dev/tty') as tty:
                    return subprocess.run(
                        sudo_cmd,
                        stdin=tty,
                        capture_output=capture_output,
                        encoding='utf-8',
                        errors='replace',
                        timeout=tty_timeout,
                        env=env,
                    )
            except (subprocess.TimeoutExpired, FileNotFoundError, OSError):
                pass

    # Windows or all tiers exhausted
    return None


def _finalize_native_install(method: str = 'native') -> None:
    """Finalize installation by removing npm Claude and updating config.

    Performs the standard post-install cleanup sequence:
    1. Remove npm Claude Code installation to prevent PATH conflicts
    2. Update installation method config to the specified method

    Args:
        method: Installation method identifier to record in config.
            Defaults to 'native' for standard native installations.
            Use 'winget' for winget installations, etc.

    When remove_npm_claude() reports success (True), the secondary
    npm-list verification is skipped. Direct file removal may leave
    stale npm registry metadata causing ``npm list -g`` to falsely
    report the package as installed, which would trigger a spurious
    warning.
    """
    if not remove_npm_claude() and _check_npm_claude_installed():
        warning('npm Claude Code package is STILL installed after removal attempt')
    update_install_method_config(method)


def _install_claude_winget(version: str | None = None) -> bool:
    """Install Claude Code using winget on Windows.

    Uses the official Anthropic winget package (Anthropic.ClaudeCode).
    Supports version pinning via winget's --version flag, though specific
    versions may not be available due to winget manifest publishing lag.

    Args:
        version: Specific version to install (e.g., "2.0.76"). If None,
                 installs the latest available version.

    Returns:
        True if installation succeeded and was verified, False otherwise.

    Note:
        Windows only. Returns False if winget is not available.
        Exit code -1978335189 (APPINSTALLER_CLI_ERROR_UPDATE_NOT_APPLICABLE)
        is treated as success (already installed at the requested version).
    """
    if not check_winget():
        return False

    info('Installing Claude Code via winget...')
    cmd = [
        'winget',
        'install',
        '--id',
        'Anthropic.ClaudeCode',
        '-e',
        '--source',
        'winget',
        '--accept-package-agreements',
        '--accept-source-agreements',
        '--silent',
        '--disable-interactivity',
    ]

    if version:
        cmd.extend(['--version', version])

    result = run_command(cmd, capture_output=True)

    # Exit code -1978335189 = APPINSTALLER_CLI_ERROR_UPDATE_NOT_APPLICABLE
    # Means the requested version (or latest) is already installed
    if result.returncode == 0 or result.returncode == -1978335189:
        if result.returncode == -1978335189:
            info('winget reports Claude Code is already installed at the requested version')
        else:
            success('Claude Code installed via winget')

        # Verify installation
        is_installed, claude_path, source = verify_claude_installation()
        if is_installed:
            if source == 'winget':
                update_install_method_config('winget')
            return True
        warning('winget installation reported success but Claude executable not found')
        return False

    # Distinguish version-not-available from other failures for specific versions
    if version:
        stderr_lower = (result.stderr or '').lower()
        if 'no applicable update' in stderr_lower or 'no package found' in stderr_lower or 'version' in stderr_lower:
            warning(f'winget: version {version} not yet available in winget manifest')
            info('winget manifest updates may lag behind official releases by hours/days')
            info('Cascading to next fallback method...')
        else:
            warning(f'winget install exited with code {result.returncode}')
        if result.stderr and result.stderr.strip():
            info(f'winget error: {result.stderr.strip()[:500]}')
        return False

    warning(f'winget install exited with code {result.returncode}')
    if result.stderr and result.stderr.strip():
        info(f'winget error: {result.stderr.strip()[:500]}')
    return False


def _warn_npm_removal_failed(npm_path: str | None = None) -> None:
    """Display a prominent warning when npm Claude Code removal fails.

    Provides clear manual removal instructions using direct file deletion
    rather than ``npm uninstall``, since npm uninstall can also fail with
    the same ENOTEMPTY error (npm/cli#5825).

    Args:
        npm_path: Path to npm executable, used to query the global prefix
                  for accurate removal paths. If None, uses common defaults.
    """
    # Determine the prefix for accurate paths
    prefix = None
    if npm_path:
        prefix = _get_npm_global_prefix(npm_path)

    print()
    warning('=' * 70)
    warning('  WARNING: npm Claude Code installation was NOT removed')
    warning('  This may cause the OLD npm version to run instead of the')
    warning('  new native version due to PATH precedence.')
    warning('')
    warning('  To fix manually, run:')
    if sys.platform == 'win32':
        npm_cmd = npm_path or 'npm'
        warning(f'    {npm_cmd} uninstall -g {CLAUDE_NPM_PACKAGE}')
    else:
        if prefix:
            pkg_parent = f'{prefix}/lib/node_modules/@anthropic-ai'
            warning(f'    sudo rm -rf {pkg_parent}/.claude-code-* {pkg_parent}/claude-code')
            warning(f'    sudo rm -f {prefix}/bin/claude')
        else:
            pkg_parent = '/usr/lib/node_modules/@anthropic-ai'
            warning(f'    sudo rm -rf {pkg_parent}/.claude-code-* {pkg_parent}/claude-code')
            warning('    sudo rm -f /usr/bin/claude')
    warning('')
    warning('  After removal, restart your terminal to use the native version.')
    warning('=' * 70)
    print()


def _warn_migration_failed(npm_path: str) -> None:
    """Display a prominent warning when npm-to-native migration fails.

    Provides clear information about which binary will execute and its path,
    ensuring users are not confused about which Claude Code version is active.

    Args:
        npm_path: Path to the npm Claude executable that remains active.
    """
    print()
    warning('=' * 70)
    warning('  WARNING: Migration from npm to native installation FAILED')
    warning(f'  The npm version at {npm_path} will continue to be used.')
    warning('')
    warning('  Claude Code is still functional via npm.')
    warning('  To retry native installation later, run the setup script again.')
    warning('=' * 70)
    print()


def _check_npm_claude_installed() -> bool:
    """Check if Claude Code is installed via npm global packages.

    Uses ``npm list -g`` to directly query the npm registry, bypassing
    PATH-based detection which can miss installations at non-standard
    locations or when PATH ordering creates shadows.

    Returns:
        True if @anthropic-ai/claude-code is installed via npm, False otherwise.
    """
    npm_path = find_command('npm')
    if not npm_path:
        return False

    result = run_command([npm_path, 'list', '-g', CLAUDE_NPM_PACKAGE])
    return result.returncode == 0


def _get_npm_global_prefix(npm_path: str) -> str | None:
    """Determine the npm global installation prefix directory.

    Runs ``npm config get prefix`` to discover where npm stores global
    packages. This path is used to locate package directories and binary
    symlinks for direct file removal when ``npm uninstall`` fails.

    Args:
        npm_path: Absolute path to the npm executable.

    Returns:
        The npm global prefix path (e.g., ``/usr``, ``/usr/local``),
        or None if the command fails or returns an empty string.
    """
    try:
        result = subprocess.run(
            [npm_path, 'config', 'get', 'prefix'],
            capture_output=True,
            encoding='utf-8',
            errors='replace',
            timeout=10,
        )
        if result.returncode == 0 and result.stdout.strip():
            return result.stdout.strip()
    except (subprocess.TimeoutExpired, FileNotFoundError, OSError):
        pass
    return None


def remove_npm_claude() -> bool:
    """Remove npm-installed Claude Code to prevent PATH conflicts.

    Removes npm global installation of @anthropic-ai/claude-code using a
    multi-tier strategy:

    1. ``npm uninstall -g`` (direct, then with sudo on Unix)
    2. Dynamic prefix ``rm -rf`` fallback using ``npm config get prefix``
       to locate and remove package files directly
    3. Static binary removal at common paths as last resort

    On total failure, displays manual removal instructions via
    ``_warn_npm_removal_failed()``.

    Returns:
        True if npm installation was removed or did not exist, False if
        removal failed.

    Note:
        Safe to call even if npm is not installed -- returns True in that case.
        Permission failures are handled gracefully without user-facing errors.
    """
    npm_path = find_command('npm')
    if not npm_path:
        # No npm found - nothing to uninstall
        return True

    info('Removing npm installation to prevent PATH conflicts...')

    # Check if npm Claude package is actually installed
    # npm list -g returns non-zero if package not found
    check_result = run_command([npm_path, 'list', '-g', CLAUDE_NPM_PACKAGE])
    if check_result.returncode != 0:
        # Package not installed via npm
        info('No npm Claude installation detected')
        return True

    # Attempt uninstallation with captured output to suppress noisy error messages
    result = run_command([npm_path, 'uninstall', '-g', CLAUDE_NPM_PACKAGE])

    if result.returncode == 0:
        success('Removed npm Claude installation successfully')
        return True

    # Non-sudo uninstall failed - try with sudo on Unix systems
    if sys.platform != 'win32':
        sudo_result = _run_with_sudo_fallback(
            [npm_path, 'uninstall', '-g', CLAUDE_NPM_PACKAGE],
            capture_output=True,
            timeout=30,
            tty_timeout=60,
        )

        if sudo_result is not None and sudo_result.returncode == 0:
            success('Removed npm Claude installation successfully')
            return True

        if sudo_result is None:
            # No sudo mechanism available -- provide guidance
            warning('Cannot use sudo (non-interactive mode, no terminal available)')
            info('When running via curl | bash, sudo cannot prompt for a password.')

    # Dynamic prefix rm-rf fallback (Unix only)
    # When npm uninstall fails (e.g., ENOTEMPTY from npm/cli#5825),
    # remove package files directly using the npm global prefix path.
    if sys.platform != 'win32':
        prefix = _get_npm_global_prefix(npm_path)
        if prefix:
            parent_dir = Path(prefix) / 'lib' / 'node_modules' / '@anthropic-ai'
            pkg_dir = parent_dir / 'claude-code'
            bin_path = Path(prefix) / 'bin' / 'claude'

            # Build rm-rf target list with Python-side glob expansion.
            # subprocess.run() does NOT expand globs without shell=True,
            # so we expand .claude-code-* using Path.glob() first.
            rm_targets: list[str] = []

            # Stale temp directories from interrupted npm operations
            if parent_dir.exists():
                rm_targets.extend(str(d) for d in parent_dir.glob('.claude-code-*'))

            # Package directory
            if pkg_dir.exists():
                rm_targets.append(str(pkg_dir))

            # Binary symlink
            if bin_path.exists() or bin_path.is_symlink():
                rm_targets.append(str(bin_path))

            if rm_targets:
                info('Attempting direct file removal using npm prefix path...')
                rm_cmd = ['rm', '-rf'] + rm_targets
                rm_result = _run_with_sudo_fallback(
                    rm_cmd,
                    capture_output=True,
                    timeout=30,
                    tty_timeout=60,
                )

                if rm_result is not None and rm_result.returncode == 0:
                    # Clean up empty parent directory
                    if parent_dir.exists() and not any(parent_dir.iterdir()):
                        with contextlib.suppress(OSError):
                            parent_dir.rmdir()

                    # Verify removal via file-based check (not npm list)
                    if not pkg_dir.exists() and not bin_path.exists():
                        success('Removed npm Claude installation via direct file removal')
                        return True

    # Direct binary removal as last resort
    # Most effective on Windows where npm globals are user-writable
    if sys.platform == 'win32':
        npm_binary_paths = [
            Path(os.path.expandvars(r'%APPDATA%\npm\claude.cmd')),
            Path(os.path.expandvars(r'%APPDATA%\npm\claude')),
            Path(os.path.expandvars(r'%APPDATA%\npm\claude.ps1')),
        ]
    else:
        npm_binary_paths = [
            Path('/usr/local/bin/claude'),
            Path('/usr/bin/claude'),
            get_real_user_home() / '.npm-global' / 'bin' / 'claude',
        ]

    removed_any = False
    for binary_path in npm_binary_paths:
        if binary_path.exists():
            try:
                binary_path.unlink()
                info(f'Removed: {binary_path}')
                removed_any = True
            except PermissionError:
                pass  # Expected on macOS/Linux for /usr/local/bin
            except OSError:
                pass

    if removed_any:
        info('Direct file removal partially successful')
        info('Note: npm registry may still list the package, but the binary is gone')
        return True

    # Self-warn on total failure. Callers (e.g., _finalize_native_install())
    # must NOT call _warn_npm_removal_failed() separately to avoid double-warning.
    _warn_npm_removal_failed(npm_path)
    return False


def _read_json_dict(path: Path) -> dict[str, Any]:
    """Read a JSON file and return its content as a dict.

    Handles missing files, empty files, invalid JSON, and non-dict JSON
    gracefully by returning an empty dict with a warning.

    Args:
        path: Path to the JSON file.

    Returns:
        Parsed dict content, or empty dict if file is missing/invalid.
    """
    if not path.exists():
        return {}
    try:
        file_content = path.read_text(encoding='utf-8')
        if not file_content.strip():
            return {}
        result = json.loads(file_content)
        if not isinstance(result, dict):
            warning(f'Existing {path} is not a dict, starting fresh')
            return {}
        return cast(dict[str, Any], result)
    except json.JSONDecodeError as e:
        warning(f'Invalid JSON in {path}: {e}, starting fresh')
        return {}


def update_install_method_config(method: str = 'native') -> bool:
    """Update installMethod in Claude global configuration.

    Reads the existing ~/.claude.json, merges the installMethod value,
    and writes the result back. This approach preserves all other keys
    in the file (including those written by setup_environment.py's
    write_global_config function).

    Args:
        method: Installation method to set. Values written by this script:
            - 'native': Native installer or GCS direct download to ~/.local/bin
            - 'global': npm global (-g) installations
            - 'winget': winget package manager installations (Windows)
            Claude Code itself recognizes 'native', 'global', and 'local';
            it reports a missing value as 'unknown'.

    Returns:
        True if configuration was successfully updated, False otherwise.

    Note:
        This function is non-blocking - failure does not affect the calling
        installation function's success status. A warning is logged on failure
        to inform the user that manual config update may be needed.
    """
    config_path = get_real_user_home() / '.claude.json'
    try:
        # READ existing config (preserves all existing keys)
        config: dict[str, Any] = _read_json_dict(config_path)

        # MERGE: update the single key
        config['installMethod'] = method

        # WRITE merged result back
        config_path.write_text(
            json.dumps(config, indent=2, ensure_ascii=False) + '\n',
            encoding='utf-8',
        )

        success(f'Updated installMethod to "{method}" in ~/.claude.json')
        return True

    except PermissionError as e:
        warning(f'Permission denied updating config: {e}')
        return False
    except OSError as e:
        warning(f'Could not update config file: {e}')
        return False


def parse_version(version_str: str) -> tuple[int, int, int] | None:
    """Parse version string to tuple."""
    match = re.match(r'v?(\d+)\.(\d+)\.(\d+)', version_str)
    if match:
        # Explicitly return as a 3-element tuple for type checker
        major = int(match.group(1))
        minor = int(match.group(2))
        patch = int(match.group(3))
        return (major, minor, patch)
    return None


def compare_versions(current: str, required: str) -> bool:
    """Check if current version meets required version."""
    current_tuple = parse_version(current)
    required_tuple = parse_version(required)
    if not current_tuple or not required_tuple:
        return False
    return current_tuple >= required_tuple


# Windows-specific functions
def find_bash_windows() -> str | None:
    """Find Git Bash on Windows.

    Git Bash is required for Claude Code on Windows and provides consistent
    cross-platform bash behavior for CLI command execution.

    Returns:
        Full path to bash.exe if found, None otherwise.

    Note:
        Prioritizes Git Bash locations over PATH search to avoid
        accidentally finding WSL's bash.exe at C:\\Windows\\System32.
    """
    # Check CLAUDE_CODE_TOOLBOX_GIT_BASH_PATH env var first
    env_path = os.environ.get('CLAUDE_CODE_TOOLBOX_GIT_BASH_PATH')
    if env_path and Path(env_path).exists():
        return str(Path(env_path).resolve())

    # Check Git Bash common locations FIRST (before PATH search)
    # This prevents accidentally finding WSL's bash.exe in System32
    common_paths = [
        r'C:\Program Files\Git\bin\bash.exe',
        r'C:\Program Files\Git\usr\bin\bash.exe',
        r'C:\Program Files (x86)\Git\bin\bash.exe',
        r'C:\Program Files (x86)\Git\usr\bin\bash.exe',
        os.path.expandvars(r'%LOCALAPPDATA%\Programs\Git\bin\bash.exe'),
        os.path.expandvars(r'%LOCALAPPDATA%\Programs\Git\usr\bin\bash.exe'),
    ]

    for path in common_paths:
        expanded = os.path.expandvars(path)
        if Path(expanded).exists():
            return str(Path(expanded).resolve())

    # Fall back to PATH search (may find Git Bash if installed elsewhere)
    bash_path = shutil.which('bash.exe')
    if bash_path:
        # Skip WSL bash in System32/SysWOW64
        bash_lower = bash_path.lower()
        if 'system32' not in bash_lower and 'syswow64' not in bash_lower:
            return bash_path
        # WSL bash found - don't use it, return None instead

    return None


def check_winget() -> bool:
    """Check if winget is available on Windows."""
    return shutil.which('winget') is not None


def install_git_windows_winget(scope: str = 'user') -> bool:
    """Install Git for Windows using winget."""
    if not check_winget():
        return False

    info(f'Installing Git for Windows via winget, scope: {scope}')
    result = run_command([
        'winget',
        'install',
        '--id',
        'Git.Git',
        '-e',
        '--source',
        'winget',
        '--accept-package-agreements',
        '--accept-source-agreements',
        '--silent',
        '--disable-interactivity',
        '--scope',
        scope,
    ])

    if result.returncode == 0:
        success('Git for Windows installed via winget')
        return True
    warning(f'winget exited with code {result.returncode}')
    return False


def check_github_rate_limit() -> dict[str, int] | None:
    """Check current GitHub API rate limit status.

    Uses GITHUB_TOKEN environment variable for authentication if available.
    Provides diagnostic information about remaining API quota.

    Returns:
        Dict with 'limit', 'remaining', 'reset' (Unix timestamp) keys,
        or None on error.
    """
    try:
        github_token = os.environ.get('GITHUB_TOKEN')
        request = urllib.request.Request('https://api.github.com/rate_limit')
        request.add_header('User-Agent', 'claude-code-toolbox-installer')
        if github_token:
            request.add_header('Authorization', f'Bearer {github_token}')

        with urlopen(request) as response:
            data = json.loads(response.read())
            core = data.get('resources', {}).get('core', {})
            return {
                'limit': core.get('limit', 0),
                'remaining': core.get('remaining', 0),
                'reset': core.get('reset', 0),
            }
    except Exception:
        return None


def get_git_installer_url_from_github() -> str | None:
    """Get Git for Windows installer URL from GitHub releases API.

    Uses the official git-for-windows GitHub repository to find the latest
    64-bit Windows installer. Uses GITHUB_TOKEN environment variable for
    authentication if available, increasing rate limit from 60/hour to 5000/hour.

    Returns:
        Direct download URL for Git-{version}-64-bit.exe, or None if unavailable.
        Returns None on any error for graceful fallback to other download methods.
    """
    try:
        # Build request with optional authentication
        request = urllib.request.Request(GIT_GITHUB_API)
        request.add_header('User-Agent', 'claude-code-toolbox-installer')

        # Use GITHUB_TOKEN if available for higher rate limits
        github_token = os.environ.get('GITHUB_TOKEN')
        if github_token:
            request.add_header('Authorization', f'Bearer {github_token}')
            request.add_header('X-GitHub-Api-Version', '2022-11-28')

        # Fetch GitHub releases API (with SSL fallback pattern)
        try:
            with urlopen(request) as response:
                data = json.loads(response.read())
        except urllib.error.URLError as e:
            if 'SSL' in str(e) or 'certificate' in str(e).lower():
                warning('SSL certificate verification failed, trying with unverified context')
                ctx = ssl.create_default_context()
                ctx.check_hostname = False
                ctx.verify_mode = ssl.CERT_NONE
                with urlopen(request, context=ctx) as response:
                    data = json.loads(response.read())
            else:
                # Non-SSL error, return None for fallback
                warning(f'Error fetching Git installer from GitHub API: {e}')
                return None

        # Find 64-bit installer in assets
        for asset in data.get('assets', []):
            name = asset.get('name', '')
            if name.endswith('-64-bit.exe') and 'Git-' in name:
                download_url = asset.get('browser_download_url')
                if download_url and isinstance(download_url, str):
                    return str(download_url)

        warning('No 64-bit installer found in GitHub release assets')
        return None

    except Exception as e:
        warning(f'Error fetching Git installer from GitHub API: {e}')
        return None


def get_git_installer_with_retry(max_retries: int = 3) -> str | None:
    """Get Git installer URL with retry logic for rate limiting.

    Implements exponential backoff as recommended by GitHub API documentation.
    Checks rate limit headers and Retry-After for optimal retry timing.

    Args:
        max_retries: Maximum number of retry attempts (default: 3).

    Returns:
        Git installer URL or None if all attempts fail.
    """
    for attempt in range(max_retries):
        try:
            # Build request with optional authentication
            request = urllib.request.Request(GIT_GITHUB_API)
            request.add_header('User-Agent', 'claude-code-toolbox-installer')

            # Use GITHUB_TOKEN if available for higher rate limits
            github_token = os.environ.get('GITHUB_TOKEN')
            if github_token:
                request.add_header('Authorization', f'Bearer {github_token}')
                request.add_header('X-GitHub-Api-Version', '2022-11-28')

            with urlopen(request) as response:
                data = json.loads(response.read())

            # Find 64-bit installer in assets
            for asset in data.get('assets', []):
                name = asset.get('name', '')
                if name.endswith('-64-bit.exe') and 'Git-' in name:
                    download_url = asset.get('browser_download_url')
                    if download_url and isinstance(download_url, str):
                        return str(download_url)

            warning('No 64-bit installer found in GitHub release assets')
            return None

        except urllib.error.HTTPError as e:
            if e.code == 403:
                # Check if it's rate limiting
                retry_after = e.headers.get('retry-after')
                reset_time = e.headers.get('x-ratelimit-reset')

                if retry_after:
                    wait_time = int(retry_after)
                elif reset_time:
                    wait_time = max(0, int(reset_time) - int(time.time()))
                else:
                    # Exponential backoff: 1, 2, 4 seconds
                    wait_time = 2**attempt

                if attempt < max_retries - 1:
                    # Cap wait time at 60 seconds
                    wait_time = min(wait_time, 60)
                    info(f'Rate limited, retrying in {wait_time}s (attempt {attempt + 1}/{max_retries})')
                    time.sleep(wait_time)
                    continue

                # Final attempt failed
                warning(f'GitHub API rate limit exceeded after {max_retries} attempts')
                return None

            # Non-rate-limit HTTP error
            warning(f'HTTP error {e.code}: {e.reason}')
            return None

        except urllib.error.URLError as e:
            if 'SSL' in str(e) or 'certificate' in str(e).lower():
                # SSL errors - try fallback without retry
                warning('SSL certificate verification failed')
                return get_git_installer_url_from_github()

            warning(f'Network error: {e}')
            if attempt < max_retries - 1:
                wait_time = 2**attempt
                info(f'Retrying in {wait_time}s (attempt {attempt + 1}/{max_retries})')
                time.sleep(wait_time)
                continue
            return None

        except Exception as e:
            warning(f'Error fetching Git installer: {e}')
            return None

    return None


def install_git_windows_download() -> bool:
    """Install Git for Windows by direct download.

    Tries multiple download sources in order:
    1. GitHub API with retry and GITHUB_TOKEN authentication (primary method)
    2. git-scm.com scraping (legacy fallback)

    Uses GITHUB_TOKEN environment variable for authentication if available,
    which increases rate limit from 60/hour to 5000/hour.

    Returns:
        True if installation succeeded, False otherwise.

    Raises:
        urllib.error.URLError: Network errors (caught internally, returns False).
        Exception: General errors during download/install (caught internally, returns False).

    Note:
        All exceptions are caught and handled internally - this function never
        propagates exceptions to callers.
    """
    try:
        installer_url = None

        # Method 1: GitHub API with retry logic and authentication
        info('Attempting to download Git via GitHub API...')
        github_token = os.environ.get('GITHUB_TOKEN')
        if github_token:
            info('Using GITHUB_TOKEN for authenticated GitHub API access')
        installer_url = get_git_installer_with_retry()

        if not installer_url:
            # Method 2: Legacy scraping (existing code as fallback)
            info('GitHub API unavailable, trying git-scm.com download page...')

            # Get the download page (with SSL fallback) - EXISTING CODE
            try:
                with urlopen(GIT_WINDOWS_URL) as response:
                    html = response.read().decode('utf-8')
            except urllib.error.URLError as e:
                if 'SSL' in str(e) or 'certificate' in str(e).lower():
                    warning('SSL certificate verification failed, trying with unverified context')
                    ctx = ssl.create_default_context()
                    ctx.check_hostname = False
                    ctx.verify_mode = ssl.CERT_NONE
                    with urlopen(GIT_WINDOWS_URL, context=ctx) as response:
                        html = response.read().decode('utf-8')
                else:
                    raise

            # Find the installer link - EXISTING CODE
            match = re.search(r'href="([^"]+Git-[\d.]+-64-bit\.exe)"', html)
            if match:
                installer_url = match.group(1)
                if not installer_url.startswith('http'):
                    installer_url = f'https://github.com{installer_url}'

        if not installer_url:
            raise Exception('Could not find Git installer from any source')

        # Download and install - EXISTING CODE
        with tempfile.NamedTemporaryFile(suffix='.exe', delete=False) as tmp:
            temp_path = tmp.name

        info(f'Downloading {installer_url}')
        try:
            urlretrieve(installer_url, temp_path)
        except urllib.error.URLError as e:
            if 'SSL' in str(e) or 'certificate' in str(e).lower():
                warning('SSL certificate verification failed, trying with unverified context')
                ctx = ssl.create_default_context()
                ctx.check_hostname = False
                ctx.verify_mode = ssl.CERT_NONE
                opener = urllib.request.build_opener(urllib.request.HTTPSHandler(context=ctx))
                # Save current opener state; build_opener() creates a fresh default opener for restoration
                saved_opener = getattr(urllib.request, '_opener', None) or urllib.request.build_opener()
                urllib.request.install_opener(opener)
                try:
                    urlretrieve(installer_url, temp_path)
                finally:
                    urllib.request.install_opener(saved_opener)
            else:
                raise

        # Run installer silently - EXISTING CODE
        info('Running Git installer silently...')
        result = run_command([
            temp_path,
            '/VERYSILENT',
            '/NORESTART',
            '/NOCANCEL',
            '/SP-',
            '/CLOSEAPPLICATIONS',
            '/RESTARTAPPLICATIONS',
            '/COMPONENTS="icons,ext\\reg\\shellhere,assoc,assoc_sh"',
        ])

        # Clean up
        with contextlib.suppress(Exception):
            os.unlink(temp_path)

        if result.returncode == 0:
            success('Git for Windows installed via direct download')
            return True
        error(f'Git installer exited with code {result.returncode}')
        return False

    except Exception as e:
        error(f'Failed to install Git by download: {e}')

        # Check if this might be a rate limit issue and provide helpful info
        if 'rate limit' in str(e).lower() or '403' in str(e):
            rate_limit = check_github_rate_limit()
            if rate_limit:
                if rate_limit['remaining'] == 0:
                    reset_time = time.strftime('%H:%M:%S', time.localtime(rate_limit['reset']))
                    error(f'GitHub API rate limit exhausted (resets at {reset_time})')
                else:
                    info(f'GitHub API rate limit: {rate_limit["remaining"]}/{rate_limit["limit"]} remaining')

            if not os.environ.get('GITHUB_TOKEN'):
                info('Tip: Set GITHUB_TOKEN environment variable for higher rate limits (5000/hour vs 60/hour)')

        error('This may be a network issue or service unavailability')
        info('Manual installation options:')
        info('  1. Install winget: https://learn.microsoft.com/windows/package-manager/winget/')
        info('  2. Download Git manually: https://gitforwindows.org/')
        info('  3. Set CLAUDE_CODE_TOOLBOX_GIT_BASH_PATH to existing Git installation')
        return False


def ensure_git_bash_windows() -> str | None:
    """Ensure Git Bash is installed on Windows."""
    bash_path = find_bash_windows()
    if bash_path:
        success(f'Git Bash found at: {bash_path}')
        return bash_path

    info('Git Bash not found, installing...')

    # Check winget availability
    winget_available = check_winget()
    if not winget_available:
        info('winget is not available, using direct download method')

    # Try user-scope winget install first
    if winget_available and install_git_windows_winget('user'):
        time.sleep(2)
        bash_path = find_bash_windows()
        if bash_path:
            success(f'Git Bash installed for current user: {bash_path}')
            return bash_path

    # Try machine-scope (requires admin)
    if not is_admin():
        warning('Machine-wide installation requires administrator privileges')
        info('Please run this installer as administrator for machine-wide installation')
    else:
        if winget_available and install_git_windows_winget('machine'):
            time.sleep(2)
            bash_path = find_bash_windows()
            if bash_path:
                success(f'Git Bash installed machine-wide: {bash_path}')
                return bash_path

    # Last resort: direct download
    if install_git_windows_download():
        time.sleep(2)
        bash_path = find_bash_windows()
        if bash_path:
            success(f'Git Bash installed via direct download: {bash_path}')
            return bash_path

    error('Could not install or detect Git Bash')
    return None


def set_windows_env_var(name: str, value: str) -> None:
    """Set Windows environment variable."""
    try:
        # Set for current process
        os.environ[name] = value

        # Set persistently for user
        if platform.system() == 'Windows':
            run_command(
                [
                    'setx',
                    name,
                    value,
                ],
                capture_output=False,
            )
            success(f'Set environment variable: {name}')
    except Exception as e:
        warning(f'Could not set environment variable {name}: {e}')


def configure_powershell_policy() -> None:
    """Configure PowerShell execution policy for npm scripts.

    This function checks the current PowerShell execution policy before attempting
    to set it. If the policy is already RemoteSigned or less restrictive, no action
    is needed. This prevents unnecessary warnings in environments where the policy
    is already configured or restricted by Group Policy.

    Note: PowerShell execution policy primarily affects .ps1 scripts. NPM global
    commands use .cmd files which bypass PowerShell restrictions, so Claude will
    work correctly even if this configuration fails.
    """
    if platform.system() == 'Windows':
        info('Checking PowerShell execution policy...')

        # Check current execution policy
        check_result = run_command([
            'powershell',
            '-Command',
            'Get-ExecutionPolicy -Scope CurrentUser',
        ])

        if check_result.returncode == 0:
            current_policy = check_result.stdout.strip()

            # Only set if not already RemoteSigned or less restrictive
            # Policy hierarchy (least to most restrictive): Bypass < Unrestricted < RemoteSigned < AllSigned < Restricted
            if current_policy in ['RemoteSigned', 'Unrestricted', 'Bypass']:
                success(f'PowerShell execution policy already configured ({current_policy})')
                return

        info('Configuring PowerShell execution policy...')

        # Try to set for current user
        result = run_command([
            'powershell',
            '-Command',
            'Set-ExecutionPolicy -ExecutionPolicy RemoteSigned -Scope CurrentUser -Force',
        ])

        if result.returncode == 0:
            success('PowerShell execution policy configured for current user')
        else:
            # Improved warning message with actionable guidance
            warning('Could not set PowerShell execution policy (may be restricted by Group Policy)')
            info('This warning can be safely ignored - Claude will still work correctly')
            info('NPM global commands use .cmd files which bypass PowerShell restrictions')


# Node.js functions
def get_node_version() -> str | None:
    """Get installed Node.js version."""
    node_path = shutil.which('node')
    if not node_path:
        return None

    result = run_command([node_path, '--version'])
    if result.returncode == 0:
        return result.stdout.strip()
    return None


def check_nodejs_compatibility(claude_code_version: str | None = None) -> bool:
    """Check if Node.js version is compatible with Claude Code.

    Node.js v25+ removed the SlowBuffer API that Claude Code's npm package
    depends on (via buffer-equal-constant-time v1.0.1), causing TypeError
    when running MCP servers and other operations.

    The check can be skipped for Claude Code versions that have fixed
    this dependency issue (tracked via CLAUDE_NPM_SLOWBUFFER_FIXED_VERSION).

    Args:
        claude_code_version: Installed Claude Code npm version string.
            If provided and the version is known to have fixed SlowBuffer,
            the v25+ check is skipped.

    Returns:
        True if Node.js version is compatible, False otherwise.
    """
    node_version = get_node_version()
    if not node_version:
        return False

    version_match = re.match(r'v?(\d+)\.(\d+)\.(\d+)', node_version)
    if not version_match:
        return False

    major = int(version_match.group(1))

    # Node.js v25+ is incompatible due to SlowBuffer removal (DEP0030)
    if major >= 25:
        # Check if the installed Claude Code version has fixed the issue
        if (
            CLAUDE_NPM_SLOWBUFFER_FIXED_VERSION is not None
            and claude_code_version is not None
            and compare_versions(claude_code_version, CLAUDE_NPM_SLOWBUFFER_FIXED_VERSION)
        ):
            info(f'Node.js {node_version} accepted: Claude Code {claude_code_version} has SlowBuffer fix')
            return True

        error(f'Node.js {node_version} is incompatible with Claude Code')
        error('Node.js v25+ removed the SlowBuffer API that Claude Code depends on')
        info('Please downgrade to Node.js v22 or v20 (LTS)')
        if platform.system() == 'Darwin':
            info('On macOS: brew uninstall node && brew install node@22 && brew link --force --overwrite node@22')
        elif platform.system() == 'Linux':
            info('On Linux: Use nvm or n to install Node.js 22')
            info('  nvm install 22 && nvm use 22')
        elif platform.system() == 'Windows':
            info('On Windows: Download Node.js 22 from https://nodejs.org/')
        return False

    if major < 18:
        error(f'Node.js {node_version} is too old (minimum v18 required)')
        return False

    return True


def install_nodejs_winget(scope: str = 'user') -> bool:
    """Install Node.js using winget on Windows."""
    if not check_winget():
        return False

    info(f'Installing Node.js LTS via winget, scope: {scope}')
    result = run_command([
        'winget',
        'install',
        '--id',
        'OpenJS.NodeJS.LTS',
        '-e',
        '--source',
        'winget',
        '--accept-package-agreements',
        '--accept-source-agreements',
        '--silent',
        '--disable-interactivity',
        '--scope',
        scope,
    ])

    if result.returncode == 0:
        success('Node.js LTS installed via winget')
        return True
    warning(f'winget exited with code {result.returncode}')
    return False


def install_nodejs_direct() -> bool:
    """Install Node.js by direct download."""
    try:
        info('Downloading Node.js LTS installer...')

        # Get LTS version info (with SSL fallback)
        try:
            with urlopen(NODE_LTS_API) as response:
                versions = json.loads(response.read())
        except urllib.error.URLError as e:
            if 'SSL' in str(e) or 'certificate' in str(e).lower():
                warning('SSL certificate verification failed, trying with unverified context')
                ctx = ssl.create_default_context()
                ctx.check_hostname = False
                ctx.verify_mode = ssl.CERT_NONE
                with urlopen(NODE_LTS_API, context=ctx) as response:
                    versions = json.loads(response.read())
            else:
                raise

        lts_version = None
        for v in versions:
            if v.get('lts'):
                lts_version = v['version']
                break

        if not lts_version:
            raise Exception('Could not determine LTS version')

        # Determine installer URL based on OS
        system = platform.system()
        machine = platform.machine().lower()

        if system == 'Windows':
            ext = 'msi'
            arch = 'x64' if machine in ['amd64', 'x86_64'] else 'x86'
            installer_url = f'https://nodejs.org/dist/{lts_version}/node-{lts_version}-{arch}.{ext}'
        elif system == 'Darwin':  # macOS
            arch = 'arm64' if machine == 'arm64' else 'x64'
            ext = 'pkg'
            installer_url = f'https://nodejs.org/dist/{lts_version}/node-{lts_version}-darwin-{arch}.{ext}'
        else:  # Linux
            arch = 'x64' if machine in ['amd64', 'x86_64'] else 'armv7l'
            ext = 'tar.xz'
            installer_url = f'https://nodejs.org/dist/{lts_version}/node-{lts_version}-linux-{arch}.{ext}'

        # Download installer
        with tempfile.NamedTemporaryFile(suffix=f'.{ext}', delete=False) as tmp:
            temp_path = tmp.name

        info(f'Downloading {installer_url}')
        try:
            urlretrieve(installer_url, temp_path)
        except urllib.error.URLError as e:
            if 'SSL' in str(e) or 'certificate' in str(e).lower():
                warning('SSL certificate verification failed, trying with unverified context')
                ctx = ssl.create_default_context()
                ctx.check_hostname = False
                ctx.verify_mode = ssl.CERT_NONE
                opener = urllib.request.build_opener(urllib.request.HTTPSHandler(context=ctx))
                saved_opener = getattr(urllib.request, '_opener', None) or urllib.request.build_opener()
                urllib.request.install_opener(opener)
                try:
                    urlretrieve(installer_url, temp_path)
                finally:
                    urllib.request.install_opener(saved_opener)
            else:
                raise

        # Install based on OS
        if system == 'Windows':
            # Create log directory for MSI installation
            log_dir = Path(tempfile.gettempdir()) / 'claude-installer-logs'
            log_dir.mkdir(exist_ok=True)
            log_file = log_dir / f'nodejs-install-{int(time.time())}.log'

            info('Installing Node.js silently...')

            # Enhanced MSI command with verbose logging for truly silent installation
            result = run_command([
                'msiexec',
                '/i',
                temp_path,
                '/qn',  # No UI (truly silent installation)
                '/norestart',  # Don't restart automatically
                '/l*v',
                str(log_file),  # Verbose logging for diagnostics
                # Node.js MSI installs to C:\Program Files\nodejs by default
            ])

            # After MSI installation, add Node.js to PATH for current process
            if result.returncode == 0:
                nodejs_path = r'C:\Program Files\nodejs'
                if Path(nodejs_path).exists():
                    current_path = os.environ.get('PATH', '')
                    if nodejs_path not in current_path:
                        os.environ['PATH'] = f'{nodejs_path};{current_path}'
                        info(f'Added {nodejs_path} to PATH for current session')
            else:
                # Provide diagnostic information for MSI failures
                error(f'Node.js installer exited with code {result.returncode}')

                if log_file.exists():
                    warning(f'Installation log available at: {log_file}')
                    # Read last 50 lines of log for immediate diagnostics
                    try:
                        # MSI logs are typically UTF-16 LE encoded
                        log_content = log_file.read_text(encoding='utf-16-le', errors='ignore')
                        lines = log_content.splitlines()
                        if lines:
                            error_context = '\n'.join(lines[-50:])
                            info('Last 50 lines of installation log:')
                            print(error_context)
                    except Exception as e:
                        warning(f'Could not read log file: {e}')

                # Provide troubleshooting suggestions
                info('Troubleshooting steps:')
                info('1. Check if Node.js is already partially installed')
                info('2. Remove Node.js from Control Panel if present')
                info('3. Clear Node.js entries from registry (regedit)')
                info('4. Remove Node.js from PATH environment variable')
                info('5. Rerun installer as Administrator')

                # Return early to maintain existing flow
                return False
        elif system == 'Darwin':
            info('Installing Node.js (may require password)...')
            result = run_command(['sudo', 'installer', '-pkg', temp_path, '-target', '/'])
        else:
            error('Direct Linux installation not yet implemented - use package manager')
            return False

        # Clean up
        with contextlib.suppress(Exception):
            os.unlink(temp_path)

        if result.returncode == 0:
            success('Node.js installed via direct download')
            return True
        error(f'Node.js installer exited with code {result.returncode}')
        return False

    except Exception as e:
        error(f'Failed to install Node.js by download: {e}')
        return False


def install_nodejs_homebrew() -> bool:
    """Install Node.js LTS using Homebrew on macOS."""
    if not shutil.which('brew'):
        info('Installing Homebrew first...')
        result = run_command([
            '/bin/bash',
            '-c',
            '$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)',
        ])
        if result.returncode != 0:
            return False

    info('Installing Node.js LTS (v22) using Homebrew...')
    run_command(['brew', 'update'])
    result = run_command(['brew', 'install', 'node@22'])

    if result.returncode != 0:
        return False

    # node@22 is keg-only; create symlinks so node is available in PATH
    link_result = run_command(['brew', 'link', '--force', '--overwrite', 'node@22'])
    if link_result.returncode != 0:
        warning('brew link failed for node@22; node may not be in PATH')

    success('Node.js LTS installed via Homebrew')
    return True


def install_nodejs_apt() -> bool:
    """Install Node.js using apt on Debian/Ubuntu."""
    info('Installing Node.js LTS for Debian/Ubuntu...')

    # Update and install prerequisites
    run_command(['sudo', 'apt-get', 'update'])
    run_command(['sudo', 'apt-get', 'install', '-y', 'ca-certificates', 'curl', 'gnupg'])

    # Add NodeSource repository
    result = run_command([
        'bash',
        '-c',
        'curl -fsSL https://deb.nodesource.com/setup_lts.x | sudo -E bash -',
    ])

    if result.returncode != 0:
        return False

    # Install Node.js
    result = run_command(['sudo', 'apt-get', 'install', '-y', 'nodejs'])

    if result.returncode == 0:
        success('Node.js installed via NodeSource')
        return True
    return False


def _verify_nodejs_version(check_claude_compat: bool = True) -> bool:
    """Verify installed Node.js meets version requirements.

    Checks minimum version and optionally checks Claude Code compatibility.
    Used after fresh Node.js installation to ensure consistent validation.

    Args:
        check_claude_compat: If True, also reject versions incompatible
            with Claude Code's npm package (v25+ due to SlowBuffer removal).

    Returns:
        True if Node.js version is acceptable, False otherwise.
    """
    node_version = get_node_version()
    if not node_version:
        return False
    if check_claude_compat:
        claude_ver = get_claude_version()
        if not check_nodejs_compatibility(claude_code_version=claude_ver):
            return False
    return compare_versions(node_version, MIN_NODE_VERSION)


def ensure_nodejs(check_claude_compat: bool = True) -> bool:
    """Ensure Node.js is installed and meets minimum version.

    Args:
        check_claude_compat: If True (default), also check Node.js version
            compatibility with Claude Code's npm package (rejects v25+
            due to SlowBuffer removal). Set to False when Node.js is needed
            for general purposes (e.g., npx-based MCP servers) rather than
            Claude Code itself.

    Returns:
        True if Node.js is installed and meets requirements, False otherwise.
    """
    info('Checking Node.js installation...')

    # On Windows, check standard installation location even if not in PATH
    if platform.system() == 'Windows':
        nodejs_path = r'C:\Program Files\nodejs'
        if Path(nodejs_path).exists():
            current_path = os.environ.get('PATH', '')
            if nodejs_path not in current_path:
                os.environ['PATH'] = f'{nodejs_path};{current_path}'
                info(f'Found Node.js at {nodejs_path}, adding to PATH')

    current_version = get_node_version()
    if current_version:
        info(f'Node.js {current_version} found')

        # Check for Node.js compatibility (v25+ incompatibility)
        if check_claude_compat:
            claude_ver = get_claude_version()
            if not check_nodejs_compatibility(claude_code_version=claude_ver):
                error('Node.js version is incompatible with Claude Code')
                return False

        if compare_versions(current_version, MIN_NODE_VERSION):
            success(f'Node.js version meets minimum requirement (>= {MIN_NODE_VERSION})')
            return True
        warning(f'Node.js {current_version} is below minimum required version {MIN_NODE_VERSION}')
    else:
        info('Node.js not found')

    # Install Node.js based on OS
    system = platform.system()

    if system == 'Windows':
        # Try winget first
        if check_winget():
            if install_nodejs_winget('user'):
                time.sleep(2)
                # Update PATH after winget installation
                nodejs_path = r'C:\Program Files\nodejs'
                if Path(nodejs_path).exists():
                    current_path = os.environ.get('PATH', '')
                    if nodejs_path not in current_path:
                        os.environ['PATH'] = f'{nodejs_path};{current_path}'
                        info(f'Added {nodejs_path} to PATH after winget installation')

                if _verify_nodejs_version(check_claude_compat):
                    return True

            if is_admin() and install_nodejs_winget('machine'):
                time.sleep(2)
                # Update PATH after winget installation (machine scope)
                nodejs_path = r'C:\Program Files\nodejs'
                if Path(nodejs_path).exists():
                    current_path = os.environ.get('PATH', '')
                    if nodejs_path not in current_path:
                        os.environ['PATH'] = f'{nodejs_path};{current_path}'
                        info(f'Added {nodejs_path} to PATH after winget installation')

                if _verify_nodejs_version(check_claude_compat):
                    return True

        # Fallback to direct download
        if install_nodejs_direct():
            time.sleep(2)
            # After installation, check standard location on Windows
            if platform.system() == 'Windows':
                nodejs_path = r'C:\Program Files\nodejs'
                if Path(nodejs_path).exists():
                    current_path = os.environ.get('PATH', '')
                    if nodejs_path not in current_path:
                        os.environ['PATH'] = f'{nodejs_path};{current_path}'
                        info(f'Added {nodejs_path} to PATH after installation')

            if _verify_nodejs_version(check_claude_compat):
                return True

    elif system == 'Darwin':
        # Try Homebrew first
        if install_nodejs_homebrew() and _verify_nodejs_version(check_claude_compat):
            return True

        # Fallback to direct download
        if install_nodejs_direct():
            time.sleep(2)
            if _verify_nodejs_version(check_claude_compat):
                return True

    else:  # Linux
        # Detect distro and use package manager
        if (
            Path('/etc/debian_version').exists()
            and install_nodejs_apt()
            and _verify_nodejs_version(check_claude_compat)
        ):
            return True
        warning('Unsupported Linux distribution - please install Node.js manually')
        return False

    error(f'Could not install Node.js >= {MIN_NODE_VERSION}')
    return False


# Claude Code installation
def _is_exec_format_error(exc: OSError) -> bool:
    """Check whether an OSError means the binary cannot execute on this machine.

    Windows raises winerror 193 (ERROR_BAD_EXE_FORMAT) or 216
    (ERROR_EXE_MACHINE_TYPE_MISMATCH) when launching a corrupt or
    architecture-mismatched executable; POSIX raises errno ENOEXEC.

    Args:
        exc: The OSError raised when launching the binary.

    Returns:
        True if the error indicates a corrupt or incompatible binary.
    """
    return getattr(exc, 'winerror', None) in (193, 216) or getattr(exc, 'errno', None) == errno.ENOEXEC


def _is_windows_file_in_use_error(exc: OSError) -> bool:
    """Check whether an OSError means Windows refused to replace a running executable.

    Windows refuses to replace an executable a process runs from with
    winerror 5 (ERROR_ACCESS_DENIED), or 32 (ERROR_SHARING_VIOLATION) while
    another process holds the file open. The error code decides, never the
    message, which Windows words in its display language.

    Args:
        exc: The OSError raised by the replace.

    Returns:
        True on Windows when the error carries winerror 5 or 32.
    """
    return sys.platform == 'win32' and getattr(exc, 'winerror', None) in (5, 32)


def _probe_claude_version(claude_path: str) -> tuple[str | None, bool]:
    """Run 'claude --version' and classify why the probe failed, if it did.

    Unlike run_command(), this probe distinguishes a binary that exists but
    cannot execute on this machine (corrupt file or architecture mismatch)
    from a binary that is missing or merely exits with a failure code.
    A missing binary (FileNotFoundError) is never classified as corrupt.

    Args:
        claude_path: Path to the Claude executable to probe.

    Returns:
        Tuple of (version, is_corrupt) where version is the parsed version
        string (None when the probe fails) and is_corrupt is True only when
        launching the binary failed with an exec-format error.
    """
    try:
        result = subprocess.run(
            [claude_path, '--version'],
            capture_output=True,
            encoding='utf-8',
            errors='replace',
        )
    except FileNotFoundError as e:
        error(f'Command not found: {claude_path} - {e}')
        return (None, False)
    except OSError as e:
        if _is_exec_format_error(e):
            warning(
                f'Claude Code binary at {claude_path} cannot execute on this machine '
                f'(corrupt or architecture mismatch): {e}',
            )
            return (None, True)
        error(f'Error running command {claude_path}: {e}')
        return (None, False)
    except Exception as e:
        error(f'Error running command {claude_path}: {e}')
        return (None, False)

    if result.returncode != 0:
        return (None, False)

    # Parse version from output like "claude, version 0.7.7" or "@anthropic-ai/claude-code/0.7.7"
    output = (result.stdout or '').strip()
    # Try to extract version number
    match = re.search(r'(\d+\.\d+\.\d+)', output)
    if match:
        return (match.group(1), False)
    return (output, False)  # Return full string if can't parse


def get_claude_version(claude_path: str | None = None, quarantine_corrupt: bool = False) -> str | None:
    """Get installed Claude Code version.

    Args:
        claude_path: Explicit path to Claude executable. If None,
                     uses find_command() to locate it.
        quarantine_corrupt: When True and the probe classifies the binary as
                            unable to execute on this machine, move the
                            native binary aside so it cannot shadow a
                            subsequent reinstallation.

    Returns:
        Version string (e.g., "2.0.14") if detected, None if not found.
    """
    if claude_path is None:
        claude_path = find_command('claude')
    if not claude_path:
        return None

    version, is_corrupt = _probe_claude_version(claude_path)
    if is_corrupt and quarantine_corrupt:
        _quarantine_corrupt_native_binary(claude_path)
    return version


def _get_latest_claude_version_github() -> str | None:
    """Get the latest Claude Code version from GitHub Releases API.

    This provides a version check channel that does not require npm.
    Uses the same urllib approach as other GitHub API calls in this script.

    Returns:
        Latest version string (e.g., "2.1.83") or None if cannot determine.
    """
    try:
        req = urllib.request.Request(
            CLAUDE_GITHUB_RELEASES_API,
            headers={'Accept': 'application/vnd.github.v3+json', 'User-Agent': 'claude-code-toolbox'},
        )
        with urllib.request.urlopen(req, timeout=10) as response:
            data = json.loads(response.read().decode())
            tag = data.get('tag_name', '')
            # Strip 'v' prefix if present (e.g., "v2.1.83" -> "2.1.83")
            return tag.lstrip('v') if tag else None
    except Exception:
        return None


def get_latest_claude_version() -> str | None:
    """Get the latest available Claude Code version.

    Tries npm registry first (faster, more reliable for npm users),
    falls back to GitHub Releases API if npm is unavailable.

    Returns:
        Latest version string (e.g., "2.1.83") or None if cannot determine.
    """
    npm_path = find_command('npm')
    if npm_path:
        # Query npm for latest version
        cmd = [npm_path, 'view', f'{CLAUDE_NPM_PACKAGE}@latest', 'version']
        result = run_command(cmd, capture_output=True)

        if result.returncode == 0:
            version = result.stdout.strip()
            # Remove quotes if present
            version = version.strip("\"'")
            if version:
                return version

    # npm unavailable or failed - try GitHub Releases API
    return _get_latest_claude_version_github()


def needs_sudo_for_npm() -> bool:
    """Check if npm global directory requires sudo on Unix-like systems.

    Returns:
        True if sudo is needed for npm global installation, False otherwise.
    """
    if platform.system() == 'Windows':
        return False

    npm_path = shutil.which('npm')
    if not npm_path:
        return False

    # Get npm global installation directory
    result = run_command([npm_path, 'config', 'get', 'prefix'], capture_output=True)
    if result.returncode == 0:
        prefix_path = Path(result.stdout.strip()) / 'lib' / 'node_modules'
        # Check if we have write access to the directory
        try:
            return not os.access(prefix_path, os.W_OK)
        except Exception:
            return False
    return False


def install_claude_npm(upgrade: bool = False, version: str | None = None) -> bool:
    """Install Claude Code using npm.

    Args:
        upgrade: Whether this is an upgrade operation.
        version: Specific version to install (e.g., "1.0.128"). If None, installs latest.

    Returns:
        True if installation succeeded, False otherwise.
    """
    # On Windows, check if npm is in Program Files even if not in PATH
    if platform.system() == 'Windows':
        nodejs_path = r'C:\Program Files\nodejs'
        if Path(nodejs_path).exists():
            current_path = os.environ.get('PATH', '')
            if nodejs_path not in current_path:
                os.environ['PATH'] = f'{nodejs_path};{current_path}'
                info(f'Added {nodejs_path} to PATH for npm access')

        # Also check for npm.cmd specifically on Windows
        npm_cmd = Path(nodejs_path) / 'npm.cmd'
        if npm_cmd.exists():
            info(f'Found npm.cmd at {npm_cmd}')

    npm_path = find_command('npm')
    if not npm_path:
        # On Windows, try to find npm.cmd explicitly
        if platform.system() == 'Windows':
            npm_cmd_path = Path(r'C:\Program Files\nodejs\npm.cmd')
            if npm_cmd_path.exists():
                npm_path = str(npm_cmd_path)
                info(f'Using npm.cmd at {npm_path}')
            else:
                error('npm not found. Please install Node.js with npm')
                return False
        else:
            error('npm not found. Please install Node.js with npm')
            return False

    # Validate npm path before execution
    if npm_path:
        npm_path_obj = Path(npm_path)
        if not npm_path_obj.exists():
            error(f'npm executable not found at: {npm_path}')
            error('This usually indicates a PATH synchronization issue')
            return False

        # On Windows, ensure we're using the .cmd version
        if platform.system() == 'Windows' and not npm_path.lower().endswith('.cmd'):
            # Check if .cmd version exists
            npm_cmd_path_str = npm_path if npm_path.lower().endswith('.cmd') else npm_path + '.cmd'
            if Path(npm_cmd_path_str).exists():
                warning(f'Using {npm_cmd_path_str} instead of {npm_path}')
                npm_path = npm_cmd_path_str
            else:
                error(f'npm.cmd not found. Found non-executable: {npm_path}')
                error('This file cannot be executed directly on Windows')
                return False

        info(f'Validated npm executable: {npm_path}')

    action = 'Upgrading' if upgrade else 'Installing'

    # Determine version to install
    if version:
        package_spec = f'{CLAUDE_NPM_PACKAGE}@{version}'
        info(f'{action} Claude Code CLI version {version} via npm (npm path: {npm_path})...')

        # Check if specified version exists
        info(f'Verifying that version {version} exists...')
        check_cmd = [npm_path, 'view', f'{CLAUDE_NPM_PACKAGE}@{version}', 'version']
        check_result = run_command(check_cmd, capture_output=True)

        if check_result.returncode != 0:
            warning(f'Version {version} not found. Installing latest version instead.')
            package_spec = f'{CLAUDE_NPM_PACKAGE}@latest'
            version = None  # Reset version to indicate we're installing latest
    else:
        package_spec = f'{CLAUDE_NPM_PACKAGE}@latest'
        info(f'{action} Claude Code CLI (latest version) via npm (npm path: {npm_path})...')

    # Check if sudo will be needed on Unix-like systems
    will_need_sudo = platform.system() != 'Windows' and needs_sudo_for_npm()
    if will_need_sudo:
        info('Global npm directory requires elevated permissions')

    # Try without sudo first (show output for debugging)
    cmd = [npm_path, 'install', '-g', package_spec]
    info(f"Running command: {' '.join(cmd)}")
    result = run_command(cmd, capture_output=False)

    if result.returncode == 0:
        success(f"Claude Code {'upgraded' if upgrade else 'installed'} successfully")
        return True

    # Try with sudo on Unix systems using the three-tier fallback strategy
    if platform.system() != 'Windows':
        if will_need_sudo:
            warning('Global npm directory requires elevated permissions - attempting sudo...')
        else:
            warning('Non-sudo install failed, attempting with sudo...')

        sudo_result = _run_with_sudo_fallback(
            [npm_path, 'install', '-g', package_spec],
            capture_output=True,
            timeout=30,
            tty_timeout=60,
        )

        if sudo_result is not None and sudo_result.returncode == 0:
            success(f"Claude Code {'upgraded' if upgrade else 'installed'} successfully")
            return True

        if sudo_result is None:
            # No sudo mechanism available
            warning('Cannot use sudo (non-interactive mode, no terminal available)')
            info('When running via curl | bash without /dev/tty, sudo cannot prompt.')
            info('Options:')
            info(f'  1. Run manually: sudo {npm_path} install -g {CLAUDE_NPM_PACKAGE}')
            info('  2. Configure npm for user installs: npm config set prefix ~/.npm-global')
            info('  3. Force native installer: CLAUDE_CODE_TOOLBOX_INSTALL_METHOD=native')
        else:
            # Sudo was attempted but command failed
            if sys.stdin.isatty():
                warning('Sudo failed. Please check:')
                info('  1. Your password is correct')
                info('  2. Your user has sudo privileges (check /etc/sudoers)')
                info(f'  3. Try manually: sudo {npm_path} install -g {CLAUDE_NPM_PACKAGE}')
            else:
                warning('Sudo failed (credentials available but install command failed)')
                info('Options:')
                info(f'  1. Run manually: sudo {npm_path} install -g {CLAUDE_NPM_PACKAGE}')
                info('  2. Configure npm for user installs: npm config set prefix ~/.npm-global')
                info('  3. Force native installer: CLAUDE_CODE_TOOLBOX_INSTALL_METHOD=native')

    error(f"Failed to {'upgrade' if upgrade else 'install'} Claude Code via npm")
    info('Manual installation options:')
    if platform.system() == 'Windows':
        info(f'  1. Run manually: npm install -g {CLAUDE_NPM_PACKAGE}')
        info('  2. Force native installer only: $env:CLAUDE_CODE_TOOLBOX_INSTALL_METHOD="native"')
        installer_item = 3
        installer_command = f'irm {CLAUDE_INSTALLER_URL} | iex'
    else:
        info(f'  1. Run with sudo: sudo npm install -g {CLAUDE_NPM_PACKAGE}')
        info('  2. Configure npm user directory:')
        info('       npm config set prefix ~/.npm-global')
        info('       export PATH=~/.npm-global/bin:$PATH')
        info(f'       npm install -g {CLAUDE_NPM_PACKAGE}')
        info('  3. Force native installer only: CLAUDE_CODE_TOOLBOX_INSTALL_METHOD=native')
        installer_item = 4
        installer_command = 'curl -fsSL https://claude.ai/install.sh | bash'
    if _disable_updates_refusal_observed:
        _info_official_installer_blocked(installer_item, installer_command)
    else:
        info(f'  {installer_item}. Install native directly: {installer_command}')
    return False


def _cleanup_old_file_before_rename(old_path: Path) -> bool:
    """Remove existing .old file to make room for new rename.

    Handles the multiple installer runs scenario where .old file may already
    exist from a previous installation. If the .old file is not in use, it
    is deleted to allow the rename operation to proceed.

    Args:
        old_path: Path to the .old file to remove (e.g., claude.exe.old).

    Returns:
        True if .old file is gone (deleted or did not exist).
        False if .old file exists and is locked (cannot delete).

    Note:
        Windows only. On non-Windows platforms, returns True immediately.
    """
    if sys.platform == 'win32':
        if not old_path.exists():
            return True

        try:
            old_path.unlink()
            info('Removed previous backup file')
            return True
        except PermissionError:
            # .old file is ALSO running (rare edge case: user running both versions)
            warning(f'{old_path.name} is also in use, will use alternative backup name')
            return False
        except Exception as e:
            warning(f'Could not remove {old_path.name}: {e}')
            return False
    else:
        # Non-Windows platforms
        return True


def _get_unique_old_path(target_path: Path) -> Path:
    """Generate unique .old path when standard .old is locked.

    When the standard .old file cannot be used (because it is also locked
    by a running process), generates unique suffixes: .old.1, .old.2, etc.

    For each candidate path, attempts to delete if it exists (in case it
    is an orphaned file from a previous failed installation).

    Args:
        target_path: Path to the target executable (e.g., claude.exe).

    Returns:
        Path object for the next available .old suffix.
        Example: claude.exe.old.2 if .old and .old.1 are locked.

    Note:
        Limits to 10 iterations to prevent runaway in pathological cases.
        Windows only - relies on PermissionError for lock detection.
    """
    base = target_path.with_suffix('.exe.old')
    counter = 1

    while counter <= 10:
        candidate = Path(f'{base}.{counter}')
        if not candidate.exists():
            return candidate

        # Try to delete existing candidate (may be orphaned from previous run)
        try:
            candidate.unlink()
            return candidate
        except PermissionError:
            # This one is also locked - try next
            counter += 1

    # Excessive .old files - something is wrong, but return anyway
    warning('Too many locked backup files exist. Consider restarting your system.')
    return Path(f'{base}.{counter}')


def _rename_running_file_aside(target_path: Path) -> Path:
    """Move a running executable out of its name so a new file can take the name.

    Windows refuses to replace or delete an executable a process runs from but
    lets it be renamed, and the process keeps running from the renamed file.
    The file moves to ``<name>.old`` beside it, deleting an earlier .old file
    first when nothing runs from that one any more; when one still runs, the
    file moves to the first of ``<name>.old.1``, ``<name>.old.2`` and so on
    that nothing holds. A failed rename leaves the file under its name and
    its OSError reaches the caller.

    Args:
        target_path: The executable to move aside (e.g., claude.exe).

    Returns:
        The path the file now has.
    """
    old_path = target_path.with_suffix('.exe.old')
    if not _cleanup_old_file_before_rename(old_path):
        # The .old file is in use as well: use a numbered name
        old_path = _get_unique_old_path(target_path)
        info(f'Using unique backup path: {old_path.name}')
    target_path.rename(old_path)
    return old_path


def _handle_windows_file_lock(
    temp_path: Path, target_path: Path, version: str, file_size: int,
) -> bool:
    """Handle Windows file locking when replacing claude.exe.

    Windows locks running executables, preventing direct replacement.
    However, renaming is allowed while the process is running. This function
    implements the rename-before-replace strategy:
    1. Attempts to remove existing .old file (if not locked)
    2. Falls back to unique suffix (.old.1, .old.2) if .old is locked
    3. Renames running claude.exe to .old
    4. Renames temp file to claude.exe

    Args:
        temp_path: Path to the downloaded temp file (claude.tmp).
        target_path: Path to the target executable (claude.exe).
        version: Version string for success message.
        file_size: Downloaded file size in bytes for success message.

    Returns:
        True if rename strategy succeeded, False otherwise.

    Note:
        Windows only. Should only be called after PermissionError on
        Path.replace() when claude.exe is locked.
    """
    warning('Claude Code appears to be running, attempting rename strategy...')

    try:
        old_path = _rename_running_file_aside(target_path)

        # Rename new file to target name
        temp_path.rename(target_path)

        info('Successfully installed using rename strategy')
        info(f'Old version renamed to {old_path.name}')

        success(f'Downloaded Claude Code v{version} ({file_size:,} bytes)')
        return True

    except PermissionError as rename_err:
        error(f'Rename strategy failed: {rename_err}')
        error('Please close ALL Claude Code processes and try again')

        # Clean up temp file
        with contextlib.suppress(Exception):
            temp_path.unlink()

        return False


def _cleanup_old_claude_files(directory: Path) -> None:
    """Remove the binaries earlier installations renamed aside in ``directory``.

    Replacing a running claude.exe renames it to claude.exe.old (or
    claude.exe.old.1, claude.exe.old.2, ...); once nothing runs from such a
    file any more, the next installation into the same directory deletes it.

    Args:
        directory: The directory holding claude.exe.

    Note:
        Windows only. No-op on other platforms.
        Silently ignores locked files (will try again next time).
    """
    if sys.platform == 'win32':
        if not directory.exists():
            return

        # Clean up standard .old file
        old_file = directory / 'claude.exe.old'
        if old_file.exists():
            try:
                old_file.unlink()
                info('Cleaned up old Claude Code backup')
            except PermissionError:
                # Still in use, will try again next time
                pass
            except Exception:
                # Unexpected error, ignore
                pass

        # Clean up numbered .old files (claude.exe.old.1, claude.exe.old.2, etc.)
        for old_numbered in directory.glob('claude.exe.old.*'):
            try:
                old_numbered.unlink()
                info(f'Cleaned up {old_numbered.name}')
            except PermissionError:
                # Still in use
                pass
            except Exception:
                # Unexpected error, ignore
                pass


def _quarantine_corrupt_native_binary(claude_path: str) -> bool:
    """Move a native Claude binary that cannot execute out of the way.

    find_command() and verify_claude_installation() prefer the native target
    ~/.local/bin/claude[.exe] based on existence and size alone, so a binary
    that cannot execute would keep shadowing any subsequent installation
    (including npm installs). On Windows the file is renamed to a .old backup
    (reusing the rename machinery that tolerates locked files; the backup is
    swept by _cleanup_old_claude_files() on the next run). On Unix the file
    is removed directly.

    Args:
        claude_path: Path to the binary that failed the executability probe.
            Only the native install target is quarantined; other locations
            are left for their owning installer to manage.

    Returns:
        True if the binary was moved aside or removed, False otherwise.
    """
    binary_name = 'claude.exe' if sys.platform == 'win32' else 'claude'
    native_path = get_real_user_home() / '.local' / 'bin' / binary_name
    if Path(claude_path) != native_path:
        return False

    if sys.platform == 'win32':
        old_path = native_path.with_suffix('.exe.old')
        if not _cleanup_old_file_before_rename(old_path):
            old_path = _get_unique_old_path(native_path)
        try:
            native_path.rename(old_path)
        except OSError as e:
            warning(f'Could not move corrupt Claude Code binary aside: {e}')
            return False
        info(f'Moved corrupt Claude Code binary to {old_path.name}')
        return True

    try:
        native_path.unlink()
    except OSError as e:
        warning(f'Could not remove corrupt Claude Code binary: {e}')
        return False
    info(f'Removed corrupt Claude Code binary at {native_path}')
    return True


def _verify_installed_binary_executes(claude_path: str | None) -> bool:
    """Confirm an installed Claude binary actually executes.

    Existence and size checks cannot detect a corrupt or architecture-
    mismatched binary, so this runs the version probe on the installed
    file. A binary classified as unable to execute is quarantined so it
    cannot shadow recovery installs.

    Args:
        claude_path: Path to the installed binary. None means there is
            nothing to probe and verification passes.

    Returns:
        True when the probe does not classify the binary as unable to
        execute on this machine, False otherwise.
    """
    if not claude_path:
        return True
    post_version, is_corrupt = _probe_claude_version(claude_path)
    if is_corrupt:
        _quarantine_corrupt_native_binary(claude_path)
        return False
    info(f'Post-install binary version: {post_version}')
    return True


def _get_gcs_platform_path() -> tuple[str, str] | None:
    """Get the GCS platform path and binary name for the current platform.

    Returns:
        Tuple of (platform_path, binary_name) for GCS URL construction,
        or None when the machine architecture has no binary in the GCS
        release manifest. Examples: ('win32-x64', 'claude.exe'),
        ('darwin-arm64', 'claude'), ('linux-x64-musl', 'claude') on
        Alpine/musl systems.

    Note:
        Maps current platform to GCS bucket directory structure. Refusing
        unrecognized architectures prevents downloading a binary that cannot
        execute on this machine.
    """
    system = platform.system()
    machine = platform.machine().lower()

    if system == 'Windows':
        if machine in ('arm64', 'aarch64'):
            return ('win32-arm64', 'claude.exe')
        if machine in ('amd64', 'x86_64'):
            return ('win32-x64', 'claude.exe')
        error(f'Unsupported Windows architecture for GCS download: {platform.machine()}')
        return None
    if system == 'Darwin':
        # macOS: arm64 for Apple Silicon, x64 for Intel
        if machine in ('arm64', 'aarch64'):
            return ('darwin-arm64', 'claude')
        if machine in ('amd64', 'x86_64'):
            return ('darwin-x64', 'claude')
        error(f'Unsupported macOS architecture for GCS download: {platform.machine()}')
        return None
    # Linux: select architecture explicitly and use the musl variant on Alpine
    if machine in ('amd64', 'x86_64'):
        arch = 'x64'
    elif machine in ('arm64', 'aarch64'):
        arch = 'arm64'
    else:
        error(f'Unsupported Linux architecture for GCS download: {platform.machine()}')
        return None
    musl_suffix = '-musl' if Path('/etc/alpine-release').exists() else ''
    return (f'linux-{arch}{musl_suffix}', 'claude')


def _sha256_file(path: Path) -> str:
    """Compute the sha256 hex digest of a file using streamed reads."""
    sha256 = hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b''):
            sha256.update(chunk)
    return sha256.hexdigest()


def _fetch_gcs_manifest_entry(gcs_base_url: str, version: str, platform_path: str) -> tuple[str, int] | None:
    """Fetch the GCS release manifest entry for a platform.

    The manifest at {gcs_base_url}/{version}/manifest.json lists the expected
    sha256 checksum and exact byte size for every platform binary.

    Args:
        gcs_base_url: Base URL of the GCS release bucket.
        version: Release version whose manifest to fetch.
        platform_path: Manifest platform key (e.g., 'win32-x64').

    Returns:
        Tuple of (checksum, size) on success, None when the manifest cannot
        be fetched or does not contain the requested platform.
    """
    manifest_url = f'{gcs_base_url}/{version}/manifest.json'
    manifest_raw: str | None = None
    try:
        with urlopen(manifest_url, timeout=30) as response:
            manifest_raw = response.read().decode('utf-8')
    except urllib.error.URLError as e:
        if 'SSL' in str(e) or 'certificate' in str(e).lower():
            warning('SSL certificate verification failed for manifest, trying with unverified context')
            ctx = ssl.create_default_context()
            ctx.check_hostname = False
            ctx.verify_mode = ssl.CERT_NONE
            try:
                with urlopen(manifest_url, timeout=30, context=ctx) as response:
                    manifest_raw = response.read().decode('utf-8')
            except Exception as ssl_err:
                error(f'Could not fetch release manifest: {ssl_err}')
                return None
        else:
            error(f'Could not fetch release manifest: {e}')
            return None
    except Exception as e:
        error(f'Could not fetch release manifest: {e}')
        return None

    if manifest_raw is None:
        error('Could not fetch release manifest: empty response')
        return None

    try:
        manifest = json.loads(manifest_raw)
        entry = manifest['platforms'][platform_path]
        checksum = str(entry['checksum'])
        size = int(entry['size'])
    except (json.JSONDecodeError, KeyError, TypeError, ValueError) as e:
        error(f'Release manifest is missing data for platform {platform_path}: {e}')
        return None
    return (checksum, size)


def _verify_gcs_download_integrity(
    temp_path: Path, file_size: int, gcs_base_url: str, version: str, platform_path: str,
) -> bool:
    """Verify a downloaded GCS binary against the release manifest.

    Fails closed: when the manifest cannot be fetched, or the downloaded
    file's size or sha256 checksum does not match the manifest entry, the
    download is rejected.

    Args:
        temp_path: Path to the downloaded temp file.
        file_size: Size of the downloaded file in bytes.
        gcs_base_url: Base URL of the GCS release bucket.
        version: Release version that was downloaded.
        platform_path: Manifest platform key (e.g., 'win32-x64').

    Returns:
        True when both size and checksum match the manifest, False otherwise.
    """
    manifest_entry = _fetch_gcs_manifest_entry(gcs_base_url, version, platform_path)
    if manifest_entry is None:
        error('Cannot verify download integrity without the release manifest')
        return False
    expected_checksum, expected_size = manifest_entry

    if file_size != expected_size:
        error(f'Downloaded file size mismatch: expected {expected_size:,} bytes, got {file_size:,}')
        return False

    try:
        actual_checksum = _sha256_file(temp_path)
    except OSError as e:
        error(f'Could not hash downloaded file: {e}')
        return False
    if actual_checksum.lower() != expected_checksum.lower():
        error(f'Downloaded file sha256 mismatch: expected {expected_checksum}, got {actual_checksum}')
        return False

    info('Download integrity verified against release manifest (sha256 and size)')
    return True


def _download_claude_direct_from_gcs(version: str, target_path: Path) -> bool:
    """Download Claude Code binary directly from Google Cloud Storage.

    Bypasses the native installer to avoid the Anthropic version-check bug.
    See: https://github.com/anthropics/claude-code/issues/14942

    Handles Windows file locking when Claude Code is running by using a
    rename-before-replace strategy (rename running .exe to .old, then
    rename new file to .exe).

    Args:
        version: Specific version to download (e.g., "2.0.76").
        target_path: Full path where the binary should be saved.

    Returns:
        True if download succeeded and file is valid, False otherwise.

    Raises:
        PermissionError: Re-raised on non-Windows platforms, and on Windows
            when its error code is neither 5 nor 32, the codes of a file a
            process runs from or holds open (see _is_windows_file_in_use_error()).

    Note:
        All network errors are caught internally and result in False return.
        Automatically detects platform and architecture for correct binary.
        On Windows, handles locked files via rename strategy.
    """
    gcs_base_url = CLAUDE_RELEASES_BASE_URL
    platform_info = _get_gcs_platform_path()
    if platform_info is None:
        return False
    platform_path, binary_name = platform_info
    gcs_url = f'{gcs_base_url}/{version}/{platform_path}/{binary_name}'

    info(f'Downloading Claude Code v{version} directly from GCS...')
    info(f'URL: {gcs_url}')

    # Ensure target directory exists
    target_path.parent.mkdir(parents=True, exist_ok=True)

    # Download to temp file first, then move atomically
    temp_path = target_path.with_suffix('.tmp')

    try:
        # Attempt download with SSL fallback for corporate environments
        ssl_retry_needed = False
        try:
            urlretrieve(gcs_url, str(temp_path))
        except urllib.error.URLError as e:
            if 'SSL' in str(e) or 'certificate' in str(e).lower():
                ssl_retry_needed = True
            else:
                error(f'Network error downloading from GCS: {e}')
                return False

        if ssl_retry_needed:
            warning('SSL certificate verification failed, trying with unverified context')
            ctx = ssl.create_default_context()
            ctx.check_hostname = False
            ctx.verify_mode = ssl.CERT_NONE
            opener = urllib.request.build_opener(urllib.request.HTTPSHandler(context=ctx))
            saved_opener = getattr(urllib.request, '_opener', None) or urllib.request.build_opener()
            urllib.request.install_opener(opener)
            try:
                urlretrieve(gcs_url, str(temp_path))
            except Exception as ssl_download_error:
                error(f'Download with SSL fallback failed: {ssl_download_error}')
                return False
            finally:
                urllib.request.install_opener(saved_opener)

        # Validate downloaded file (minimum size check)
        if not temp_path.exists():
            error('Download failed - temp file not created')
            return False

        file_size = temp_path.stat().st_size
        min_size = 1000  # 1KB minimum to ensure file is not empty/corrupted

        if file_size < min_size:
            error(f'Downloaded file too small ({file_size} bytes), likely invalid')
            with contextlib.suppress(Exception):
                temp_path.unlink()
            return False

        # Integrity gate (fail closed): the release manifest provides the
        # authoritative sha256 and size per platform, so a manifest fetch
        # failure or any mismatch rejects the download.
        if not _verify_gcs_download_integrity(temp_path, file_size, gcs_base_url, version, platform_path):
            with contextlib.suppress(Exception):
                temp_path.unlink()
            return False

        # Move temp file to target (atomic on same filesystem)
        try:
            temp_path.replace(target_path)
            success(f'Downloaded Claude Code v{version} ({file_size:,} bytes)')
            return True
        except PermissionError as e:
            # Windows file locking: running executable cannot be replaced directly
            if _is_windows_file_in_use_error(e):
                return _handle_windows_file_lock(temp_path, target_path, version, file_size)
            # Non-Windows or different PermissionError - re-raise for outer handler
            raise

    except urllib.error.HTTPError as e:
        if e.code == 404:
            error(f'Version {version} not found in GCS bucket (HTTP 404)')
        else:
            error(f'HTTP error downloading from GCS: {e.code} {e.reason}')
        return False

    except urllib.error.URLError as e:
        error(f'Network error downloading from GCS: {e}')
        return False

    except PermissionError:
        # Re-raise PermissionError from inner try block (non-Windows or non-locking case)
        raise

    except Exception as e:
        error(f'Failed to download from GCS: {e}')
        return False

    finally:
        # Clean up temp file if still exists
        with contextlib.suppress(Exception):
            if temp_path.exists():
                temp_path.unlink()


def install_claude_into_directory(version: str, directory: Path) -> bool:
    """Install one Claude Code release into ``directory`` and nowhere else.

    The binary takes the release's own file name in the directory
    (claude.exe on Windows, claude elsewhere). A binary there that already
    reports ``version`` is kept. Otherwise the release is downloaded from
    the release bucket, verified against the release manifest and moved
    into place under that name, replacing the previous binary as a new
    file; on Windows a binary a session runs from is renamed aside first
    and keeps running. The installed binary must then report ``version``.
    Either way, the binaries earlier replacements renamed aside are deleted
    once nothing runs from them. Nothing outside ``directory`` changes: no
    ~/.local/bin binary, no installation method record, no npm, winget or
    official installer.

    Args:
        version: An exact release version (e.g., "2.1.332").
        directory: The directory that holds the release.

    Returns:
        True when the directory's binary reports ``version``.
    """
    platform_info = _get_gcs_platform_path()
    if platform_info is None:
        return False
    target = directory / platform_info[1]
    if target.is_file() and _probe_claude_version(str(target))[0] == version:
        success(f'Claude Code {version} is already installed at {target}')
        installed = True
    else:
        installed = _download_release_into(version, target)
    _cleanup_old_claude_files(directory)
    return installed


def _download_release_into(version: str, target: Path) -> bool:
    """Download a release to ``target``, make it executable, and check the version it reports.

    Args:
        version: An exact release version.
        target: The binary's path.

    Returns:
        True when the downloaded binary reports ``version``.
    """
    if not _download_claude_direct_from_gcs(version, target):
        return False
    if sys.platform != 'win32':
        target.chmod(0o755)
    reported, is_corrupt = _probe_claude_version(str(target))
    if reported != version:
        found = 'cannot execute on this machine' if is_corrupt else f'reports {reported or "no version"}'
        error(f'The installed binary {target} {found}, not Claude Code {version}')
        return False
    success(f'Claude Code {version} installed at {target}')
    return True


def _ensure_local_bin_in_path_unix() -> bool:
    """Ensure ~/.local/bin is in PATH on Unix-like systems.

    Adds ~/.local/bin to shell profile files for Bash, Zsh, and Fish
    and updates the current process PATH for immediate availability.

    If the user's current shell profile does not exist, creates it to ensure
    the PATH update persists across sessions on fresh systems.

    Returns:
        True if PATH was updated or already correct, False on error.

    Note:
        No-op on Windows (returns True immediately).
    """
    if sys.platform != 'win32':
        home = get_real_user_home()
        local_bin = home / '.local' / 'bin'
        local_bin.mkdir(parents=True, exist_ok=True)
        local_bin_str = str(local_bin)

        # Update current process PATH
        current_path = os.environ.get('PATH', '')
        if local_bin_str not in current_path:
            os.environ['PATH'] = f'{local_bin_str}:{current_path}'
            info(f'Updated current session PATH with {local_bin_str}')

        # Update shell profile files
        profile_files = _get_shell_config_files()

        # Detect the user's login shell to ensure its profile exists
        current_shell = os.environ.get('SHELL', '')
        shell_profile_map: dict[str, Path] = {
            'bash': home / '.bashrc',
            'zsh': home / '.zshrc',
            'fish': home / '.config' / 'fish' / 'config.fish',
        }

        # Identify which profile corresponds to the current shell
        current_shell_profile: Path | None = None
        for shell_name, profile_path in shell_profile_map.items():
            if shell_name in current_shell:
                current_shell_profile = profile_path
                break

        updated_files: list[Path] = []

        for profile_file in profile_files:
            should_update = profile_file.exists()
            # Create the profile for the user's current shell if it does not exist
            if not should_update and profile_file == current_shell_profile:
                should_update = True

            if should_update:
                try:
                    content = profile_file.read_text() if profile_file.exists() else ''
                    # .local/bin substring check correctly detects the PATH entry regardless
                    # of format (~/.local/bin, $HOME/.local/bin, or absolute path).
                    # Theoretical false-match risk from comments is negligible.
                    if '.local/bin' not in content:
                        # Use Fish-specific PATH syntax
                        if _is_fish_config(profile_file):
                            export_line = 'fish_add_path ~/.local/bin'
                        else:
                            export_line = 'export PATH="$HOME/.local/bin:$PATH"'

                        # Use marker block for managed entries
                        if SHELL_CONFIG_MARKER_START in content:
                            # Append inside existing marker block
                            marker_end_idx = content.find(SHELL_CONFIG_MARKER_END)
                            if marker_end_idx != -1:
                                content = (
                                    content[:marker_end_idx]
                                    + export_line + '\n'
                                    + content[marker_end_idx:]
                                )
                            else:
                                content += f'\n{SHELL_CONFIG_MARKER_START}\n{export_line}\n{SHELL_CONFIG_MARKER_END}\n'
                        else:
                            content += f'\n{SHELL_CONFIG_MARKER_START}\n{export_line}\n{SHELL_CONFIG_MARKER_END}\n'

                        # Ensure parent directory exists (e.g. ~/.config/fish/)
                        profile_file.parent.mkdir(parents=True, exist_ok=True)
                        profile_file.write_text(content)
                        updated_files.append(profile_file)
                except Exception as e:
                    warning(f'Could not update {profile_file}: {e}')

        if updated_files:
            info(f"Added ~/.local/bin to PATH in: {', '.join(str(f) for f in updated_files)}")

    return True


def install_claude_native_windows(version: str | None = None, *, exact_version_only: bool = False) -> bool:
    """Install Claude Code using native installer on Windows.

    Uses a hybrid approach with multiple fallback methods:
    - If version is None or "latest": Native installer (with HTTP retry) -> GCS direct download
    - If specific version: GCS direct download -> winget --version -> native installer "latest"

    Note: ensure_claude() upgrade paths pass the resolved latest_version, routing
    through the specific-version path for version-precise GCS download.

    See: https://github.com/anthropics/claude-code/issues/14942

    Args:
        version: Specific version to install (e.g., "2.0.14", "latest", "stable").
                 If None, installs stable channel. Supports semantic versions
                 and pre-release tags (e.g., "2.0.0-beta").
        exact_version_only: When True, a specific version is installed only
            natively by the direct download; neither winget nor the official
            installer (which installs the latest release) is used as a
            fallback, and the call returns False instead.

    Returns:
        True if installation succeeded and was verified, False otherwise.

    Note:
        Windows only. Returns False on other platforms (should not be called).
        All network errors are caught internally and result in False return.
    """
    if platform.system() != 'Windows':
        return False

    # Clean up any leftover .old files from previous installations
    _cleanup_old_claude_files(get_real_user_home() / '.local' / 'bin')

    native_target = get_real_user_home() / '.local' / 'bin' / 'claude.exe'

    # CASE 1: No specific version or "latest" requested
    if not version or version.lower() == 'latest':
        if _install_claude_native_windows_installer(version='latest'):
            return True
        # Native installer failed -- try GCS direct download
        info('Native installer failed, trying GCS direct download...')
        latest_version = get_latest_claude_version()
        if not latest_version:
            warning('Could not determine latest version for GCS download')
            return False
        if _download_claude_direct_from_gcs(latest_version, native_target):
            info('Updating PATH for native installation...')
            ensure_local_bin_in_path_windows()
            time.sleep(1)
            is_installed, claude_path, source = verify_claude_installation()
            if is_installed and source == 'native':
                if not _verify_installed_binary_executes(claude_path):
                    warning('GCS download succeeded but verification failed')
                    return False
                success(f'GCS download installation verified at: {claude_path}')
                _finalize_native_install()
                return True
            if is_installed:
                warning(f'Claude found but from {source} source at: {claude_path}')
                if _check_npm_claude_installed():
                    warning('npm Claude Code package detected alongside non-native installation')
                    _warn_npm_removal_failed()
                return True
            warning('GCS download succeeded but verification failed')
        return False

    # CASE 2: Specific version requested
    info(f'Specific version {version} requested.')
    info('Using direct download to bypass Anthropic installer bug.')

    # Attempt direct download from GCS
    if _download_claude_direct_from_gcs(version, native_target):
        # Configure PATH directly without calling 'claude install'.
        # The 'claude install' subcommand triggers auto-update behavior,
        # which would replace the downloaded specific version with the latest.
        # Using ensure_local_bin_in_path_windows() updates PATH via Windows
        # registry and current session without any auto-update risk.
        info('Updating PATH for native installation...')
        ensure_local_bin_in_path_windows()

        # Give Windows time to process PATH update
        time.sleep(1)

        # Verify installation
        is_installed, claude_path, source = verify_claude_installation()
        if is_installed and source == 'native':
            if not _verify_installed_binary_executes(claude_path):
                error('Installation verification failed')
                return False
            success(f'Direct download installation verified at: {claude_path}')
            _finalize_native_install()
            return True
        if is_installed:
            warning(f'Claude found but from {source} source at: {claude_path}')
            # Check for lingering npm even when source is not native
            if _check_npm_claude_installed():
                warning('npm Claude Code package detected alongside non-native installation')
                _warn_npm_removal_failed()
            return True  # Still successful if found somewhere
        error('Installation verification failed')
        return False

    # A winget installation is not a native one, so it cannot complete the
    # native installation exact_version_only asks for.
    if exact_version_only:
        warning(
            f'The direct download of version {version} failed; winget and the official '
            'installer, which installs the latest release, are not used here',
        )
        return False

    # Direct download failed -- try winget with version
    info(f'Direct download failed for version {version}, trying winget...')
    if _install_claude_winget(version=version):
        return True

    # winget also failed -- fall back to native installer with "latest"
    warning(f'winget installation of version {version} also failed.')
    warning('Falling back to native installer with "latest" version.')
    info('Note: This will install the latest version instead of the requested version.')

    return _install_claude_native_windows_installer(version='latest')


def _installer_refused_by_disable_updates(result: subprocess.CompletedProcess[str]) -> bool:
    """Check whether an official installer run carries the DISABLE_UPDATES refusal.

    Args:
        result: The completed installer process.

    Returns:
        True when stdout or stderr contains CLAUDE_UPDATES_DISABLED_MESSAGE.
    """
    return any(
        CLAUDE_UPDATES_DISABLED_MESSAGE in stream
        for stream in (result.stdout, result.stderr)
        if stream
    )


def _warn_installer_refused_by_disable_updates() -> None:
    """Report an official installer run whose `claude install` step was refused.

    Also records the refusal for this process in _disable_updates_refusal_observed.
    """
    global _disable_updates_refusal_observed
    _disable_updates_refusal_observed = True
    warning(
        'The official native installer installed nothing: DISABLE_UPDATES blocks '
        'the `claude install` step it runs',
    )
    info('Claude Code reads DISABLE_UPDATES from the environment and from the env block of its settings files')


def _info_official_installer_blocked(number: int, installer_command: str) -> None:
    """Print the troubleshooting item that replaces the official-installer recommendation.

    Used once an official installer run in this process was refused by
    DISABLE_UPDATES, because running the official installer directly is
    refused the same way.

    Args:
        number: The item number in the surrounding numbered list.
        installer_command: The shell command that runs the official installer.
    """
    info(f'  {number}. Official native installer: blocked while DISABLE_UPDATES is set')
    info('     (in the environment or in the env block of a Claude Code settings file)')
    info('     - setup configuration that pins claude-code-version: change the pin and re-run the setup')
    info(f'     - otherwise: remove DISABLE_UPDATES first, then run: {installer_command}')


def _install_claude_native_windows_installer(version: str = 'latest') -> bool:
    """Install Claude Code using the official PowerShell installer script.

    Internal function that executes the native installer. Should be called
    with version="latest" to bypass the Anthropic installer bug.

    An installer run that exits 0 while carrying the DISABLE_UPDATES refusal
    installed nothing: it is reported with a warning and returns False without
    verification or recovery, so the caller moves on to its remaining methods.

    Args:
        version: Version argument to pass to installer. Use "latest" to
                 bypass the version-check bug on fresh installations.

    Returns:
        True if installation succeeded and was verified, False otherwise
        (including a run refused by DISABLE_UPDATES).

    Note:
        All network errors are caught internally and result in False return.
    """
    try:
        info('Trying official native installer...')

        # Download installer script (with retry for transient HTTP errors and SSL fallback)
        installer_script: str | None = None
        ssl_retry_needed = False
        max_attempts = 3
        backoff_delays = [1, 2, 4]

        for attempt in range(max_attempts):
            try:
                with urlopen(CLAUDE_INSTALLER_URL) as response:
                    installer_script = response.read().decode('utf-8')
                break  # Success
            except urllib.error.HTTPError as e:
                # Transient HTTP errors: 403 (Cloudflare challenge), 429, 5xx
                if e.code in {403, 429, 500, 502, 503, 504} and attempt < max_attempts - 1:
                    delay = backoff_delays[attempt]
                    warning(
                        f'HTTP {e.code} downloading installer '
                        f'(attempt {attempt + 1}/{max_attempts}), retrying in {delay}s...',
                    )
                    time.sleep(delay)
                    continue
                error(f'HTTP error downloading installer: {e.code} {e.reason}')
                return False
            except urllib.error.URLError as e:
                if 'SSL' in str(e) or 'certificate' in str(e).lower():
                    ssl_retry_needed = True
                    break
                error(f'Network error downloading installer: {e}')
                return False

        if ssl_retry_needed:
            # Fallback: create unverified SSL context for corporate environments
            warning('SSL certificate verification failed, trying with unverified context')
            ctx = ssl.create_default_context()
            ctx.check_hostname = False
            ctx.verify_mode = ssl.CERT_NONE
            try:
                with urlopen(CLAUDE_INSTALLER_URL, context=ctx) as response:
                    installer_script = response.read().decode('utf-8')
            except Exception as ssl_error:
                error(f'Download with SSL fallback failed: {ssl_error}')
                return False

        if installer_script is None:
            error('Failed to download installer script')
            return False

        # Save to temp file and execute
        with tempfile.NamedTemporaryFile(suffix='.ps1', delete=False, mode='w') as tmp:
            tmp.write(installer_script)
            temp_path = tmp.name

        # Build command with version parameter
        cmd = [
            'powershell',
            '-NoProfile',
            '-ExecutionPolicy',
            'Bypass',
            '-File',
            temp_path,
            version,  # Always pass version to bypass bug
        ]

        version_msg = f' version {version}' if version != 'latest' else ''
        info(f'Installing Claude Code{version_msg} via native installer...')
        result = run_command(cmd, capture_output=True)

        # Clean up
        with contextlib.suppress(Exception):
            os.unlink(temp_path)

        if result.returncode == 0:
            if _installer_refused_by_disable_updates(result):
                _warn_installer_refused_by_disable_updates()
                return False
            success('Claude Code installed via native installer')
            # Log installer output for diagnostics
            if result.stdout and result.stdout.strip():
                info(f'Installer output: {result.stdout.strip()[:500]}')

            # CRITICAL: Ensure ~/.local/bin is in PATH after native installation
            info('Updating PATH for native installation...')
            ensure_local_bin_in_path_windows()

            # Give Windows time to process PATH update
            time.sleep(1)

            # Verify installation with source detection
            is_installed, claude_path, source = verify_claude_installation()
            post_corrupt = False
            if is_installed and source == 'native':
                if _verify_installed_binary_executes(claude_path):
                    success(f'Native installation verified at: {claude_path}')
                    _finalize_native_install()
                    return True
                post_corrupt = True
            # --- Recovery chain: installer reported success but binary not at expected location ---
            if post_corrupt:
                warning('Native installation produced a binary that cannot execute on this machine')
            elif is_installed:
                warning(f'Claude found but from {source} source at: {claude_path}')
            else:
                warning('Native installation reported success but no Claude executable found')
            info('Attempting recovery...')

            # Step A: Retry verification with backoff (handles filesystem flush delays)
            for attempt in range(3):
                info(f'Retry {attempt + 1}/3: waiting for filesystem sync...')
                time.sleep(2)
                is_installed, claude_path, source = verify_claude_installation()
                if is_installed and source == 'native':
                    success(f'Native installation verified on retry at: {claude_path}')
                    _finalize_native_install()
                    return True

            # Step B: Check alternative native installer paths
            alt_paths = [
                Path(os.path.expandvars(r'%LOCALAPPDATA%\Programs\claude\claude.exe')),
                get_real_user_home() / '.claude' / 'bin' / 'claude.exe',
            ]
            for alt_path in alt_paths:
                if alt_path.exists() and alt_path.stat().st_size > 1000:
                    info(f'Found Claude binary at alternative path: {alt_path}')
                    native_target = get_real_user_home() / '.local' / 'bin' / 'claude.exe'
                    native_target.parent.mkdir(parents=True, exist_ok=True)
                    try:
                        shutil.copy2(str(alt_path), str(native_target))
                        success(f'Copied Claude binary to: {native_target}')
                        ensure_local_bin_in_path_windows()
                        is_installed, claude_path, source = verify_claude_installation()
                        if is_installed and source == 'native':
                            success(f'Native installation verified at: {claude_path}')
                            _finalize_native_install()
                            return True
                    except OSError as copy_err:
                        warning(f'Failed to copy binary: {copy_err}')

            # Step C: GCS direct download fallback
            info('Attempting direct download from GCS as fallback...')
            native_target = get_real_user_home() / '.local' / 'bin' / 'claude.exe'
            gcs_version = get_latest_claude_version()
            if gcs_version:
                if _download_claude_direct_from_gcs(gcs_version, native_target):
                    ensure_local_bin_in_path_windows()
                    time.sleep(1)
                    is_installed, claude_path, source = verify_claude_installation()
                    if is_installed and source == 'native' and _verify_installed_binary_executes(claude_path):
                        success(f'GCS download installation verified at: {claude_path}')
                        _finalize_native_install()
                        return True
                    warning('GCS download completed but verification failed')
                else:
                    warning('GCS direct download failed')
            else:
                warning('Could not determine latest version for GCS download')

            # All recovery steps failed
            error('Native installation failed after all recovery attempts')
            info('The native installer completed but the binary could not be verified')
            info('You may need to restart your terminal or run in a new session')
            return False

        # Installer failed - log diagnostics
        error(f'Native installer exited with code {result.returncode}')
        if result.stderr and result.stderr.strip():
            error(f'Installer error output: {result.stderr.strip()[:500]}')
        if result.stdout and result.stdout.strip():
            info(f'Installer output: {result.stdout.strip()[:500]}')

    except Exception as e:
        error(f'Native installer failed: {e}')

    return False


def _install_claude_native_macos_installer(version: str = 'latest') -> bool:
    """Execute the official macOS shell installer from claude.ai.

    Downloads and runs the shell installer script, optionally with a version.
    An installer run that exits 0 while carrying the DISABLE_UPDATES refusal
    installed nothing: it is reported with a warning and returns False without
    verification, so the caller moves on to its remaining methods.

    Args:
        version: Version to install. Use 'latest' for the latest stable version.

    Returns:
        True if installation succeeded, False otherwise (including a run
        refused by DISABLE_UPDATES).

    Note:
        All network errors are caught internally and result in False return.
    """
    try:
        info(f'Running official native installer for macOS (version: {version})...')

        # Download installer script (with SSL fallback)
        installer_url = 'https://claude.ai/install.sh'
        installer_script: str | None = None
        try:
            with urlopen(installer_url) as response:
                installer_script = response.read().decode('utf-8')
        except urllib.error.URLError as e:
            if 'SSL' in str(e) or 'certificate' in str(e).lower():
                warning('SSL certificate verification failed, trying with unverified context')
                ctx = ssl.create_default_context()
                ctx.check_hostname = False
                ctx.verify_mode = ssl.CERT_NONE
                with urlopen(installer_url, context=ctx) as response:
                    installer_script = response.read().decode('utf-8')
            else:
                error(f'Failed to download installer: {e}')
                return False

        if installer_script is None:
            error('Failed to download installer script')
            return False

        # Save to temp file and execute
        with tempfile.NamedTemporaryFile(suffix='.sh', delete=False, mode='w') as tmp:
            tmp.write(installer_script)
            temp_path = tmp.name

        # Make executable
        os.chmod(temp_path, 0o755)

        # Execute installer with version argument
        cmd = ['bash', temp_path]
        if version != 'latest':
            cmd.append(version)  # Shell script accepts version as $1

        info('Running native installer (may require password)...')
        result = run_command(cmd, capture_output=True)

        # Clean up
        with contextlib.suppress(Exception):
            os.unlink(temp_path)

        if result.returncode == 0:
            if _installer_refused_by_disable_updates(result):
                _warn_installer_refused_by_disable_updates()
                return False
            success('Claude Code installed via native installer')
            # Log installer output for diagnostics
            if result.stdout and result.stdout.strip():
                info(f'Installer output: {result.stdout.strip()[:500]}')
            time.sleep(1)

            # Verify installation
            is_installed, claude_path, source = verify_claude_installation()
            if is_installed:
                if not _verify_installed_binary_executes(claude_path):
                    error('Installation verification failed')
                    return False
                success(f'Native installation verified at: {claude_path} (source: {source})')
                # Remove npm installation and update config (only if native confirmed)
                if source == 'native':
                    _finalize_native_install()
                return True
            warning('Native installation completed but Claude executable not found')
            error('Installation verification failed')
            info('You may need to restart your terminal or run in a new session')
            return False

        error(f'Native installer exited with code {result.returncode}')
        if result.stderr and result.stderr.strip():
            error(f'Installer error output: {result.stderr.strip()[:500]}')
        if result.stdout and result.stdout.strip():
            info(f'Installer output: {result.stdout.strip()[:500]}')
        return False

    except Exception as e:
        error(f'Native installer failed: {e}')
        return False


def install_claude_native_macos(version: str | None = None, *, exact_version_only: bool = False) -> bool:
    """Install Claude Code using native installer on macOS.

    Implements a hybrid approach with GCS direct download fallback:
    - For latest version (None or 'latest'): Native installer -> GCS direct download
    - For specific versions: GCS direct download -> native installer "latest"

    Args:
        version: Specific version to install (e.g., "2.0.76"). If None or
                 "latest", installs latest stable version via native installer.
        exact_version_only: When True, a specific version is installed only
            by the direct download; the official installer, which installs
            the latest release, is never used as a fallback and the call
            returns False instead.

    Returns:
        True if installation succeeded and was verified, False otherwise.

    Note:
        macOS only. Returns False on other platforms.
        See: https://github.com/anthropics/claude-code/issues/14942
    """
    if sys.platform == 'darwin':
        if version is None or version.lower() == 'latest':
            info('Installing latest version via native installer...')
            if _install_claude_native_macos_installer(version='latest'):
                return True

            # Native installer failed -- try GCS direct download
            info('Native installer failed, attempting GCS direct download...')
            latest_version = get_latest_claude_version()
            if latest_version:
                native_path = get_real_user_home() / '.local' / 'bin' / 'claude'
                if _download_claude_direct_from_gcs(latest_version, native_path):
                    native_path.chmod(0o755)
                    _ensure_local_bin_in_path_unix()
                    time.sleep(1)
                    is_installed, claude_path, source = verify_claude_installation()
                    if is_installed and source == 'native' and _verify_installed_binary_executes(claude_path):
                        success(f'GCS download installation verified at: {claude_path}')
                        _finalize_native_install()
                        return True
                    if is_installed and source != 'native':
                        warning(f'Claude found but from {source} source at: {claude_path}')
                warning('GCS direct download failed')
            else:
                warning('Could not determine latest version for GCS download')
            return False

        # Specific version requested - use direct GCS download to bypass buggy installer
        info(f'Specific version {version} requested - using direct GCS download...')

        native_path = get_real_user_home() / '.local' / 'bin' / 'claude'

        # Try direct download from GCS
        if _download_claude_direct_from_gcs(version, native_path):
            # Make binary executable
            native_path.chmod(0o755)

            # Configure PATH directly without calling 'claude install'.
            # The 'claude install' subcommand triggers auto-update behavior,
            # which would replace the downloaded specific version with the latest.
            # Using _ensure_local_bin_in_path_unix() updates shell profiles
            # and current session PATH without any auto-update risk.
            _ensure_local_bin_in_path_unix()

            time.sleep(1)

            # Verify installation
            is_installed, claude_path, source = verify_claude_installation()
            if is_installed and source == 'native':
                if not _verify_installed_binary_executes(claude_path):
                    error('Installation verification failed')
                    return False
                success(f'Native installation verified at: {claude_path}')
                _finalize_native_install()
                return True
            if is_installed:
                warning(f'Claude found but from {source} source at: {claude_path}')
                warning('Direct download did not create expected file at ~/.local/bin/claude')
                error('Installation failed - file not created at expected location')
                return False
            warning('Installation failed - no Claude executable found')
            error('Claude not accessible after direct download')
            return False

        # GCS download failed - fall back to native installer with "latest"
        if exact_version_only:
            warning(
                f'No exact-version installation method succeeded for version {version}; '
                'the official installer, which installs the latest release, is not used here',
            )
            return False
        warning(f'Direct download failed for version {version}, falling back to native installer')
        info('Note: Falling back to latest version due to installer limitations')
        return _install_claude_native_macos_installer(version='latest')

    # Non-macOS platform
    return False


def _install_claude_native_linux_installer(version: str = 'latest') -> bool:
    """Execute the official Linux shell installer from claude.ai.

    Downloads and runs the shell installer script, optionally with a version.
    An installer run that exits 0 while carrying the DISABLE_UPDATES refusal
    installed nothing: it is reported with a warning and returns False without
    verification, so the caller moves on to its remaining methods.

    Args:
        version: Version to install. Use 'latest' for the latest stable version.

    Returns:
        True if installation succeeded, False otherwise (including a run
        refused by DISABLE_UPDATES).

    Note:
        All network errors are caught internally and result in False return.
    """
    try:
        info(f'Running official native installer for Linux (version: {version})...')

        # Download installer script (with SSL fallback)
        installer_url = 'https://claude.ai/install.sh'
        installer_script: str | None = None
        try:
            with urlopen(installer_url) as response:
                installer_script = response.read().decode('utf-8')
        except urllib.error.URLError as e:
            if 'SSL' in str(e) or 'certificate' in str(e).lower():
                warning('SSL certificate verification failed, trying with unverified context')
                ctx = ssl.create_default_context()
                ctx.check_hostname = False
                ctx.verify_mode = ssl.CERT_NONE
                with urlopen(installer_url, context=ctx) as response:
                    installer_script = response.read().decode('utf-8')
            else:
                error(f'Failed to download installer: {e}')
                return False

        if installer_script is None:
            error('Failed to download installer script')
            return False

        # Save to temp file and execute
        with tempfile.NamedTemporaryFile(suffix='.sh', delete=False, mode='w') as tmp:
            tmp.write(installer_script)
            temp_path = tmp.name

        # Make executable
        os.chmod(temp_path, 0o755)

        # Execute installer with version argument
        cmd = ['bash', temp_path]
        if version != 'latest':
            cmd.append(version)  # Shell script accepts version as $1

        info('Running native installer (may require password)...')
        result = run_command(cmd, capture_output=True)

        # Clean up
        with contextlib.suppress(Exception):
            os.unlink(temp_path)

        if result.returncode == 0:
            if _installer_refused_by_disable_updates(result):
                _warn_installer_refused_by_disable_updates()
                return False
            success('Claude Code installed via native installer')
            # Log installer output for diagnostics
            if result.stdout and result.stdout.strip():
                info(f'Installer output: {result.stdout.strip()[:500]}')
            time.sleep(1)

            # Verify installation
            is_installed, claude_path, source = verify_claude_installation()
            if is_installed:
                if not _verify_installed_binary_executes(claude_path):
                    error('Installation verification failed')
                    return False
                success(f'Native installation verified at: {claude_path} (source: {source})')
                # Remove npm installation and update config (only if native confirmed)
                if source == 'native':
                    _finalize_native_install()
                return True
            warning('Native installation completed but Claude executable not found')
            error('Installation verification failed')
            info('You may need to restart your terminal or run in a new session')
            return False

        error(f'Native installer exited with code {result.returncode}')
        if result.stderr and result.stderr.strip():
            error(f'Installer error output: {result.stderr.strip()[:500]}')
        if result.stdout and result.stdout.strip():
            info(f'Installer output: {result.stdout.strip()[:500]}')
        return False

    except Exception as e:
        error(f'Native installer failed: {e}')
        return False


def install_claude_native_linux(version: str | None = None, *, exact_version_only: bool = False) -> bool:
    """Install Claude Code using native installer on Linux.

    Implements a hybrid approach with GCS direct download fallback:
    - For latest version (None or 'latest'): Native installer -> GCS direct download
    - For specific versions: GCS direct download -> native installer "latest"

    Supports: Ubuntu 20.04+, Debian 10+, and other modern Linux distributions.

    Args:
        version: Specific version to install (e.g., "2.0.76"). If None or
                 "latest", installs latest stable version via native installer.
        exact_version_only: When True, a specific version is installed only
            by the direct download; the official installer, which installs
            the latest release, is never used as a fallback and the call
            returns False instead.

    Returns:
        True if installation succeeded and was verified, False otherwise.

    Note:
        Linux only. Returns False on other platforms.
        See: https://github.com/anthropics/claude-code/issues/14942
    """
    if platform.system() != 'Linux':
        return False

    if version is None or version.lower() == 'latest':
        info('Installing latest version via native installer...')
        if _install_claude_native_linux_installer(version='latest'):
            return True

        # Native installer failed -- try GCS direct download
        info('Native installer failed, attempting GCS direct download...')
        latest_version = get_latest_claude_version()
        if latest_version:
            native_path = get_real_user_home() / '.local' / 'bin' / 'claude'
            if _download_claude_direct_from_gcs(latest_version, native_path):
                native_path.chmod(0o755)
                _ensure_local_bin_in_path_unix()
                time.sleep(1)
                is_installed, claude_path, source = verify_claude_installation()
                if is_installed and source == 'native' and _verify_installed_binary_executes(claude_path):
                    success(f'GCS download installation verified at: {claude_path}')
                    _finalize_native_install()
                    return True
                if is_installed:
                    warning(f'Claude found but from {source} source at: {claude_path}')
            warning('GCS direct download failed')
        else:
            warning('Could not determine latest version for GCS download')
        return False

    # Specific version requested - use direct GCS download to bypass buggy installer
    info(f'Specific version {version} requested - using direct GCS download...')

    native_path = get_real_user_home() / '.local' / 'bin' / 'claude'

    # Try direct download from GCS
    if _download_claude_direct_from_gcs(version, native_path):
        # Make binary executable
        native_path.chmod(0o755)

        # Configure PATH directly without calling 'claude install'.
        # The 'claude install' subcommand triggers auto-update behavior,
        # which would replace the downloaded specific version with the latest.
        # Using _ensure_local_bin_in_path_unix() updates shell profiles
        # and current session PATH without any auto-update risk.
        _ensure_local_bin_in_path_unix()

        time.sleep(1)

        # Verify installation
        is_installed, claude_path, source = verify_claude_installation()
        if is_installed and source == 'native':
            if not _verify_installed_binary_executes(claude_path):
                error('Installation verification failed')
                return False
            success(f'Native installation verified at: {claude_path}')
            _finalize_native_install()
            return True
        if is_installed:
            warning(f'Claude found but from {source} source at: {claude_path}')
            warning('Direct download did not create expected file at ~/.local/bin/claude')
            error('Installation failed - file not created at expected location')
            return False
        warning('Installation failed - no Claude executable found')
        error('Claude not accessible after direct download')
        return False

    # GCS download failed - fall back to native installer with "latest"
    if exact_version_only:
        warning(
            f'No exact-version installation method succeeded for version {version}; '
            'the official installer, which installs the latest release, is not used here',
        )
        return False
    warning(f'Direct download failed for version {version}, falling back to native installer')
    info('Note: Falling back to latest version due to installer limitations')
    return _install_claude_native_linux_installer(version='latest')


def install_claude_native_cross_platform(version: str | None = None, *, exact_version_only: bool = False) -> bool:
    """Install Claude Code using native installer (cross-platform dispatcher).

    Dispatches to platform-specific native installation functions based on
    the current operating system. This is the unified entry point for native
    installation across all supported platforms.

    Supported platforms:
        - Windows: Uses PowerShell installer script
        - macOS: Uses shell installer script
        - Linux: Uses shell installer script

    Args:
        version: Specific version to install. If None, installs stable version.
                 Supports semantic versions (x.y.z) and pre-release tags.
                 Passed to platform-specific installer scripts.
        exact_version_only: When True, a specific version is installed only
            by the direct download of exactly that version; neither winget
            nor the official installer (which installs the latest release)
            is used as a fallback, and the call returns False instead.

    Returns:
        True if installation succeeded, False otherwise.

    Note:
        This function automatically detects the platform and calls the
        appropriate platform-specific installer.
    """
    system = platform.system()

    if system == 'Windows':
        return install_claude_native_windows(version, exact_version_only=exact_version_only)
    if system == 'Darwin':
        return install_claude_native_macos(version, exact_version_only=exact_version_only)
    # Linux and other Unix-like systems
    return install_claude_native_linux(version, exact_version_only=exact_version_only)


def _verify_upgrade_version(expected_version: str, method_label: str) -> tuple[bool, str | None]:
    """Verify that the installed Claude Code binary matches the expected version.

    Compares the actual installed version against the expected version using
    >= semantics to handle race conditions where a newer version is installed
    during the upgrade process.

    Args:
        expected_version: The version that should have been installed (e.g., "2.1.92").
        method_label: Human-readable label for logging (e.g., "native installer",
            "winget", "npm").

    Returns:
        Tuple of (version_matches, actual_version) where:
        - version_matches: True if actual version >= expected version
        - actual_version: Detected version string, or None if undetectable
    """
    actual_version = get_claude_version()
    if not actual_version:
        warning(f'Could not detect Claude Code version after {method_label} upgrade')
        return (False, None)

    if compare_versions(actual_version, expected_version):
        return (True, actual_version)

    warning(
        f'Version mismatch after {method_label} upgrade: '
        f'expected >= {expected_version}, got {actual_version}',
    )
    return (False, actual_version)


def _recover_from_versions_directory(target_version: str) -> str | None:
    """Promote an already-downloaded binary from the Anthropic versions cache.

    The Anthropic native installer downloads binaries to
    ~/.local/share/claude/versions/{version}/ before promotion. When the
    installer's promotion step fails silently, the correct binary may still
    be available in this cache directory.

    Only promotes the EXACT target_version -- no "newest available" fallback.
    Uses shutil.copy2 for cross-volume compatibility (the versions directory
    and ~/.local/bin/ may be on different filesystems).

    Args:
        target_version: Exact version to look for (e.g., "2.1.92").

    Returns:
        Promoted version string on success, None on failure.
    """
    home = get_real_user_home()
    versions_dir = home / '.local' / 'share' / 'claude' / 'versions' / target_version

    # Determine correct binary name for current platform
    binary_name = 'claude.exe' if sys.platform == 'win32' else 'claude'
    version_binary = versions_dir / binary_name

    if not version_binary.exists():
        return None

    # Validate file size (same check as verify_claude_installation)
    if version_binary.stat().st_size <= 1000:
        warning(f'Binary in versions cache too small: {version_binary}')
        return None

    info(f'Found cached binary for v{target_version} at: {version_binary}')

    # Determine target path
    native_target = home / '.local' / 'bin' / binary_name
    native_target.parent.mkdir(parents=True, exist_ok=True)

    try:
        shutil.copy2(str(version_binary), str(native_target))
    except PermissionError:
        if sys.platform == 'win32':
            # Windows file locking: copy source to temp, then use rename strategy
            info('Target binary is locked, attempting rename strategy...')
            temp_path = native_target.with_suffix('.tmp')
            try:
                shutil.copy2(str(version_binary), str(temp_path))
                file_size = temp_path.stat().st_size
                return (
                    target_version
                    if _handle_windows_file_lock(temp_path, native_target, target_version, file_size)
                    else None
                )
            except OSError as copy_err:
                warning(f'Failed to copy cached binary to temp file: {copy_err}')
                with contextlib.suppress(Exception):
                    temp_path.unlink()
                return None
        # Non-Windows PermissionError
        warning(f'Permission denied copying cached binary: {version_binary}')
        return None
    except OSError as e:
        warning(f'Failed to promote cached binary: {e}')
        return None

    # Set executable permission on Unix
    if sys.platform != 'win32':
        native_target.chmod(native_target.stat().st_mode | 0o755)

    # Verify the promoted binary
    promoted_version = get_claude_version(str(native_target))
    if promoted_version and compare_versions(promoted_version, target_version):
        success(f'Promoted cached binary v{promoted_version} to {native_target}')
        return promoted_version

    warning(f'Promoted binary version mismatch: expected >= {target_version}, got {promoted_version}')
    return None


def _recovery_cascade(target_version: str) -> bool:
    """Attempt multi-tier recovery when upgrade verification fails.

    Tries recovery methods in priority order:
    1. Promote from Anthropic versions cache directory
    2. Direct GCS binary download to ~/.local/bin/

    Both tiers produce a native binary at ~/.local/bin/, so on success
    the installation method is recorded as 'native'.

    Args:
        target_version: The version to recover (e.g., "2.1.92").

    Returns:
        True if any recovery tier succeeded, False if all failed.
    """
    info('Attempting version recovery...')

    # Tier 1: Promote from versions cache
    recovered = _recover_from_versions_directory(target_version)
    if recovered:
        success(f'Claude Code upgraded to version {recovered} via versions cache recovery')
        update_install_method_config('native')
        return True

    # Tier 2: Direct GCS binary download
    binary_name = 'claude.exe' if sys.platform == 'win32' else 'claude'
    native_target = get_real_user_home() / '.local' / 'bin' / binary_name
    if _download_claude_direct_from_gcs(target_version, native_target):
        gcs_version = get_claude_version()
        if gcs_version:
            success(f'Claude Code upgraded to version {gcs_version} via GCS recovery')
        update_install_method_config('native')
        return True

    return False


def ensure_claude() -> bool:
    """Ensure Claude Code is installed (native-first, npm fallback).

    Installation method can be controlled via CLAUDE_CODE_TOOLBOX_INSTALL_METHOD environment variable:
    - 'auto' (default): Try native first, fall back to npm if needed
    - 'native': Only use native installer (includes GCS and winget on Windows), no npm fallback
    - 'npm': Only use npm installer

    Specific versions can be requested via CLAUDE_CODE_TOOLBOX_VERSION environment variable.
    All methods (native, GCS, winget, npm) support version pinning.

    Returns:
        True if Claude Code is installed successfully, False otherwise.
    """
    info('Checking Claude Code CLI...')

    # Check installation method preference
    install_method = os.environ.get('CLAUDE_CODE_TOOLBOX_INSTALL_METHOD', 'auto').lower()
    if install_method not in ['auto', 'native', 'npm']:
        warning(f'Invalid CLAUDE_CODE_TOOLBOX_INSTALL_METHOD "{install_method}", using "auto"')
        install_method = 'auto'

    # Check if a specific version is requested
    requested_version = os.environ.get('CLAUDE_CODE_TOOLBOX_VERSION')

    # Check if already installed. A native binary that exists but cannot
    # execute (corrupt file or architecture mismatch) is quarantined here so
    # it cannot shadow the installation methods dispatched below.
    current_version = get_claude_version(quarantine_corrupt=True)

    if current_version:
        if requested_version:
            # Specific version requested - check if it matches
            if current_version != requested_version:
                info(f'Claude Code version {current_version} is installed, but version {requested_version} is requested')

                # Try installation based on method preference
                if install_method == 'npm':
                    # NPM-only mode
                    info(f'Installing Claude Code version {requested_version} via npm (method: npm)...')
                    if install_claude_npm(upgrade=False, version=requested_version):
                        new_version = get_claude_version()
                        if new_version:
                            success(f'Claude Code version {new_version} installed successfully')
                        return True
                    error(f'Failed to install specific version {requested_version}')
                    return False

                if install_method == 'native':
                    # Native-only mode with version support
                    info(f'Installing Claude Code version {requested_version} via native installer (method: native)...')
                    if install_claude_native_cross_platform(version=requested_version):
                        return True
                    error('Native installation failed and npm fallback is disabled (method: native)')
                    return False

                # 'auto'
                # Auto mode: Try native first with version, npm fallback
                info(f'Trying native installation for version {requested_version} (method: auto)...')
                if install_claude_native_cross_platform(version=requested_version):
                    return True

                warning('Native installation failed, falling back to npm...')
                info(
                    'If this is unexpected, set CLAUDE_CODE_TOOLBOX_INSTALL_METHOD=native'
                    ' to see only native installer output',
                )
                if install_claude_npm(upgrade=False, version=requested_version):
                    new_version = get_claude_version()
                    if new_version:
                        success(f'Claude Code version {new_version} installed successfully via npm fallback')
                    update_install_method_config('global')
                    return True

                error(f'Failed to install specific version {requested_version} with all methods')
                return False
            success(f'Claude Code version {current_version} is already installed (matches requested version)')

            # Check if migration from npm to native is beneficial (even when version matches)
            # Only auto-migrate if: (1) auto mode, (2) currently npm
            if install_method == 'auto':
                is_installed, claude_path, source = verify_claude_installation()

                if is_installed and source == 'npm':
                    info(f'Detected npm installation at: {claude_path}')
                    info('Attempting migration to native installer for better stability...')

                    # Store current version before migration
                    pre_migration_version = current_version

                    # Try native installation WITH the requested version. The
                    # installed version already matches, so only the direct
                    # download of exactly that version may run: the official
                    # installer's latest-release fallback would move the binary,
                    # and a winget installation is not a native one.
                    if install_claude_native_cross_platform(
                        version=requested_version, exact_version_only=True,
                    ):
                        # Verify native installation succeeded
                        post_install, _, post_source = verify_claude_installation()

                        if post_install and post_source == 'native':
                            success('Successfully migrated from npm to native installation')
                            info(f'Version maintained: {requested_version}')
                            # Verify the requested version was actually installed
                            post_version = get_claude_version()
                            if post_version and post_version != requested_version:
                                warning(
                                    f'Requested version {requested_version} but got {post_version} '
                                    f'after migration',
                                )
                            _finalize_native_install()
                            return True
                        _warn_migration_failed(claude_path or '')
                        update_install_method_config('global')
                        return True  # Don't fail, npm still works
                    _warn_migration_failed(claude_path or '')
                    update_install_method_config('global')
                    return True  # Don't fail, npm still works

            return True

        # Check if migration from npm to native is beneficial
        # Only auto-migrate if: (1) auto mode, (2) no specific version, (3) currently npm
        if install_method == 'auto':
            is_installed, claude_path, source = verify_claude_installation()

            if is_installed and source == 'npm':
                info(f'Detected npm installation at: {claude_path}')
                info('Attempting migration to native installer for better stability...')

                # Store current version before migration
                pre_migration_version = current_version

                # Try native installation (will install latest stable)
                if install_claude_native_cross_platform(version=None):
                    # Verify native installation succeeded
                    post_install, _, post_source = verify_claude_installation()

                    if post_install and post_source == 'native':
                        success('Successfully migrated from npm to native installation')
                        info(f'Previous version: {pre_migration_version}')
                        new_version = get_claude_version()
                        info(f'Current version: {new_version}')
                        # Verify migration installed a reasonable version
                        if new_version and pre_migration_version and not compare_versions(new_version, pre_migration_version):
                            warning(
                                f'Post-migration version ({new_version}) is older than '
                                f'pre-migration version ({pre_migration_version})',
                            )
                            info('The native installer may have installed an earlier stable release')
                        _finalize_native_install()
                        return True
                    _warn_migration_failed(claude_path or '')
                    update_install_method_config('global')
                    return True  # Don't fail, npm still works
                _warn_migration_failed(claude_path or '')
                update_install_method_config('global')
                return True  # Don't fail, npm still works

        # No specific version requested - check if update needed
        latest_version = get_latest_claude_version()
        if latest_version:
            if compare_versions(current_version, latest_version):
                # Current version is >= latest
                success(f'Claude Code version {current_version} is already up-to-date (latest: {latest_version})')
                return True
            # Current version is older - upgrade using source-aware method
            info(f'Claude Code version {current_version} is installed, but {latest_version} is available')

            # Detect current installation source
            _, upgrade_claude_path, upgrade_source = verify_claude_installation()

            if install_method == 'npm':
                # NPM-only mode - always use npm
                info(f'Upgrading to {latest_version} via npm (method: npm)...')
                if install_claude_npm(upgrade=True, version=latest_version):
                    new_version = get_claude_version()
                    if new_version:
                        success(f'Claude Code upgraded to version {new_version}')
                    return True
                warning('npm upgrade failed, continuing with current version')
                return True  # Don't fail the entire installation

            if install_method == 'native':
                # Native-only mode - use native installer
                info('Upgrading via native installer (method: native)...')
                if install_claude_native_cross_platform(version=latest_version):
                    version_ok, actual_version = _verify_upgrade_version(latest_version, 'native installer')
                    if version_ok:
                        success(f'Claude Code upgraded to version {actual_version} via native installer')
                        return True
                    if _recovery_cascade(latest_version):
                        return True
                    warning(
                        f'Upgrade verification failed: expected >= {latest_version}, '
                        f'got {actual_version}. Continuing with current version.',
                    )
                    return True
                warning('Native upgrade failed, continuing with current version')
                return True  # Don't fail the entire installation

            # Auto mode: Use source-matching upgrade method
            if upgrade_source == 'native':
                info(f'Detected native installation at: {upgrade_claude_path}')
                info(f'Upgrading to {latest_version} via native installer...')
                if install_claude_native_cross_platform(version=latest_version):
                    version_ok, actual_version = _verify_upgrade_version(
                        latest_version, 'native installer',
                    )
                    if version_ok:
                        success(
                            f'Claude Code upgraded to version {actual_version} via native installer',
                        )
                        return True
                    if _recovery_cascade(latest_version):
                        return True
                    if install_claude_npm(upgrade=True, version=latest_version):
                        npm_version = get_claude_version()
                        if npm_version:
                            success(
                                f'Claude Code upgraded to version {npm_version} via npm recovery',
                            )
                        update_install_method_config('global')
                        return True
                    warning(
                        f'Upgrade verification failed: expected >= {latest_version}, '
                        f'got {actual_version}. Continuing with current version.',
                    )
                    return True
                # Native upgrade failed - fall back to npm in auto mode
                warning('Native upgrade failed, falling back to npm...')
                if install_claude_npm(upgrade=True, version=latest_version):
                    new_version = get_claude_version()
                    if new_version:
                        success(f'Claude Code upgraded to version {new_version} via npm fallback')
                    update_install_method_config('global')
                    return True
                warning('All upgrade methods failed, continuing with current version')
                return True  # Don't fail the entire installation

            if upgrade_source == 'unknown':
                # Unknown source likely indicates a native installation at an
                # unrecognized path. Try native upgrade first, fall back to npm.
                info(f'Detected unknown installation source at: {upgrade_claude_path}')
                info(f'Trying native upgrade to {latest_version} first...')
                if install_claude_native_cross_platform(version=latest_version):
                    version_ok, actual_version = _verify_upgrade_version(
                        latest_version, 'native installer',
                    )
                    if version_ok:
                        success(
                            f'Claude Code upgraded to version {actual_version} '
                            f'via native installer',
                        )
                        return True
                    if _recovery_cascade(latest_version):
                        return True
                    if install_claude_npm(upgrade=True, version=latest_version):
                        npm_version = get_claude_version()
                        if npm_version:
                            success(
                                f'Claude Code upgraded to version {npm_version} via npm recovery',
                            )
                        update_install_method_config('global')
                        return True
                    warning(
                        f'Upgrade verification failed: expected >= {latest_version}, '
                        f'got {actual_version}. Continuing with current version.',
                    )
                    return True
                warning('Native upgrade failed for unknown source, falling back to npm...')
                if install_claude_npm(upgrade=True, version=latest_version):
                    new_version = get_claude_version()
                    if new_version:
                        success(f'Claude Code upgraded to version {new_version} via npm fallback')
                    update_install_method_config('global')
                    return True
                warning('All upgrade methods failed, continuing with current version')
                return True  # Don't fail the entire installation

            if upgrade_source == 'winget':
                info(f'Detected winget installation at: {upgrade_claude_path}')
                info(f'Upgrading to {latest_version} via winget...')
                # Try winget upgrade first
                upgrade_cmd = [
                    'winget',
                    'upgrade',
                    '--id',
                    'Anthropic.ClaudeCode',
                    '-e',
                    '--source',
                    'winget',
                    '--accept-package-agreements',
                    '--accept-source-agreements',
                    '--silent',
                    '--disable-interactivity',
                ]
                upgrade_result = run_command(upgrade_cmd, capture_output=True)
                if upgrade_result.returncode == 0 or upgrade_result.returncode == -1978335189:
                    version_ok, actual_version = _verify_upgrade_version(
                        latest_version, 'winget',
                    )
                    if version_ok:
                        success(
                            f'Claude Code upgraded to version {actual_version} via winget',
                        )
                        return True
                    if _recovery_cascade(latest_version):
                        return True
                    if install_claude_npm(upgrade=True, version=latest_version):
                        npm_version = get_claude_version()
                        if npm_version:
                            success(
                                f'Claude Code upgraded to version {npm_version} via npm recovery',
                            )
                        update_install_method_config('global')
                        return True
                    warning(
                        f'Upgrade verification failed: expected >= {latest_version}, '
                        f'got {actual_version}. Continuing with current version.',
                    )
                    return True
                # winget upgrade failed -- fall back to npm in auto mode
                warning('winget upgrade failed, falling back to npm...')
                if install_claude_npm(upgrade=True, version=latest_version):
                    new_version = get_claude_version()
                    if new_version:
                        success(f'Claude Code upgraded to version {new_version} via npm fallback')
                    update_install_method_config('global')
                    return True
                warning('All upgrade methods failed, continuing with current version')
                return True  # Don't fail the entire installation

            if upgrade_source == 'npm':
                info(f'Detected npm installation at: {upgrade_claude_path}')
                info(f'Upgrading to {latest_version} via npm...')
                if install_claude_npm(upgrade=True, version=latest_version):
                    version_ok, actual_version = _verify_upgrade_version(
                        latest_version, 'npm',
                    )
                    if version_ok:
                        success(f'Claude Code upgraded to version {actual_version}')
                        return True
                    # npm version mismatch is unusual but handle gracefully
                    warning(
                        f'npm upgrade reported success but version mismatch: '
                        f'expected >= {latest_version}, got {actual_version}. '
                        f'Continuing with current version.',
                    )
                    return True
                warning('Upgrade failed, continuing with current version')
                return True  # Don't fail the entire installation

            # Unexpected source - handle gracefully
            warning(f'Unexpected installation source: {upgrade_source}')
            info(f'Attempting npm upgrade to {latest_version} as fallback...')
            if install_claude_npm(upgrade=True, version=latest_version):
                new_version = get_claude_version()
                if new_version:
                    success(f'Claude Code upgraded to version {new_version}')
                return True
            warning('Upgrade failed, continuing with current version')
            return True  # Don't fail the entire installation

        # Cannot determine latest version - keep current
        info(f'Claude Code version {current_version} is installed (could not check for updates)')
        return True

    # Fresh installation - Claude not found
    info('Claude Code not found, installing...')

    # Installation logic based on method
    if install_method == 'npm':
        # npm-only mode
        info('Using npm installation (method: npm)...')
        if install_claude_npm(upgrade=False, version=requested_version):
            # Verify with retries to handle PATH synchronization delays
            for attempt in range(3):
                claude_path = find_command('claude')
                if claude_path:
                    new_version = get_claude_version(claude_path)
                    if new_version:
                        success(f'Claude Code version {new_version} installed successfully')
                    return True
                if attempt < 2:
                    info(f'Waiting for PATH synchronization... (attempt {attempt + 1}/3)')
                    time.sleep(2)

        error('npm installation failed')
        return False

    if install_method == 'native':
        # native-only mode
        info('Using native installation (method: native)...')
        if install_claude_native_cross_platform(version=requested_version):
            return True

        error('Native installation failed and npm fallback is disabled (method: native)')
        info('To enable npm fallback, use: export CLAUDE_CODE_TOOLBOX_INSTALL_METHOD=auto')
        return False

    # auto mode (default) - try native first, npm fallback
    info('Trying native installation first (method: auto)...')
    if install_claude_native_cross_platform(version=requested_version):
        return True

    warning('Native installation failed, falling back to npm...')
    info(
        'If this is unexpected, set CLAUDE_CODE_TOOLBOX_INSTALL_METHOD=native'
        ' to see only native installer output',
    )
    if install_claude_npm(upgrade=False, version=requested_version):
        # Verify with retries to handle PATH synchronization delays
        for attempt in range(3):
            claude_path = find_command('claude')
            if claude_path:
                new_version = get_claude_version(claude_path)
                if new_version:
                    success(f'Claude Code version {new_version} installed successfully via npm fallback')
                update_install_method_config('global')
                return True
            if attempt < 2:
                info(f'Waiting for PATH synchronization... (attempt {attempt + 1}/3)')
                time.sleep(2)

    # All methods failed
    error('Claude Code installation failed with all methods')
    print()
    info('Troubleshooting steps:')
    if platform.system() == 'Windows':
        if _disable_updates_refusal_observed:
            _info_official_installer_blocked(1, f'irm {CLAUDE_INSTALLER_URL} | iex')
        else:
            info(f'  1. Try native installer directly: irm {CLAUDE_INSTALLER_URL} | iex')
        info(f'  2. Try npm: npm install -g {CLAUDE_NPM_PACKAGE}')
        info('  3. Force specific method:')
        info('       $env:CLAUDE_CODE_TOOLBOX_INSTALL_METHOD="native"  (skip npm)')
        info('       $env:CLAUDE_CODE_TOOLBOX_INSTALL_METHOD="npm"     (skip native)')
    else:
        if _disable_updates_refusal_observed:
            _info_official_installer_blocked(1, 'curl -fsSL https://claude.ai/install.sh | bash')
        else:
            info('  1. Try native installer directly:')
            info('     curl -fsSL https://claude.ai/install.sh | bash')
        info('  2. Try npm with sudo:')
        info(f'     sudo npm install -g {CLAUDE_NPM_PACKAGE}')
        info('  3. Configure npm for user installs:')
        info('     npm config set prefix ~/.npm-global')
        info('     export PATH=~/.npm-global/bin:$PATH')
        info(f'     npm install -g {CLAUDE_NPM_PACKAGE}')
        info('  4. Force specific method:')
        info('     CLAUDE_CODE_TOOLBOX_INSTALL_METHOD=native  (skip npm)')
        info('     CLAUDE_CODE_TOOLBOX_INSTALL_METHOD=npm     (skip native)')

    return False


def update_path() -> None:
    """Update PATH environment variable."""
    if platform.system() != 'Windows':
        return

    # Add npm global path to PATH if not already there
    npm_path = os.path.expandvars(r'%APPDATA%\npm')
    if Path(npm_path).exists():
        current_path = os.environ.get('PATH', '')
        if npm_path not in current_path:
            os.environ['PATH'] = f'{npm_path};{current_path}'
            info(f'Added {npm_path} to PATH')


def ensure_local_bin_in_path_windows() -> bool:
    """Ensure ~/.local/bin is in PATH on Windows after Claude installation.

    This function updates both the Windows registry (for persistence across sessions)
    and the current process environment (for immediate availability).

    Returns:
        True if PATH was updated or already correct, False on error.
    """
    success = True
    if sys.platform == 'win32':
        try:
            local_bin = get_real_user_home() / '.local' / 'bin'
            local_bin.mkdir(parents=True, exist_ok=True)

            # Import winreg here to avoid import errors on non-Windows platforms
            import winreg

            # Open registry key for user environment variables
            reg_key = winreg.OpenKey(
                winreg.HKEY_CURRENT_USER,
                r'Environment',
                0,
                winreg.KEY_READ | winreg.KEY_WRITE,
            )

            try:
                current_path, _ = winreg.QueryValueEx(reg_key, 'PATH')
            except FileNotFoundError:
                current_path = ''

            local_bin_str = str(local_bin)

            # Check if already in PATH (case-insensitive)
            path_components = [p.strip() for p in current_path.split(';') if p.strip()]
            already_in_path = any(p.lower() == local_bin_str.lower() for p in path_components)

            if not already_in_path:
                # Add to PATH
                new_path = f'{local_bin_str};{current_path}' if current_path else local_bin_str

                # Check PATH length limit (setx has a 1024 character limit)
                if len(new_path) > 1024:
                    warning(f'PATH too long ({len(new_path)} chars, limit 1024). Manual intervention needed.')
                    winreg.CloseKey(reg_key)
                    success = False
                else:
                    # Update registry
                    winreg.SetValueEx(reg_key, 'PATH', 0, winreg.REG_EXPAND_SZ, new_path)
                    info(f'Added {local_bin_str} to Windows PATH registry')

                    # Broadcast WM_SETTINGCHANGE to notify other processes
                    # Use setx with a temporary variable to trigger the broadcast
                    run_command(['setx', 'CLAUDE_CODE_TOOLBOX_TEMP', 'temp'], capture_output=True)
                    run_command(
                        ['reg', 'delete', r'HKCU\Environment', '/v', 'CLAUDE_CODE_TOOLBOX_TEMP', '/f'],
                        capture_output=True,
                    )

            if success:
                winreg.CloseKey(reg_key)

                # CRITICAL: Update current process PATH immediately for same-session availability
                current_env_path = os.environ.get('PATH', '')
                if local_bin_str.lower() not in current_env_path.lower():
                    os.environ['PATH'] = f'{local_bin_str};{current_env_path}'
                    info(f'Updated current session PATH with {local_bin_str}')

        except Exception as e:
            warning(f'Failed to update PATH: {e}')
            success = False

    return success


USAGE = '''usage: install_claude.py

Installs Git Bash (Windows), checks Node.js compatibility, and installs
Claude Code via the native installer with npm fallback.

With CLAUDE_CODE_TOOLBOX_INSTALL_DIR set, the installer runs in target
mode: it prepares the machine as the regular install does (Git Bash and
the PowerShell execution policy on Windows, ~/.local/bin on PATH), needs
no Node.js or npm, puts the exact release CLAUDE_CODE_TOOLBOX_VERSION
names into that directory and never into ~/.local/bin, and refuses latest
and CLAUDE_CODE_TOOLBOX_INSTALL_METHOD=npm.

The installer takes no command-line arguments; behavior is controlled by
environment variables:

  CLAUDE_CODE_TOOLBOX_INSTALL_METHOD  auto (default) | native | npm
  CLAUDE_CODE_TOOLBOX_VERSION         install a specific Claude Code version
  CLAUDE_CODE_TOOLBOX_INSTALL_DIR     install the exact release CLAUDE_CODE_TOOLBOX_VERSION
                                      names into this directory (target mode)
  CLAUDE_CODE_TOOLBOX_ALLOW_ROOT     1 allows running as root on Linux/macOS
  CLAUDE_CODE_TOOLBOX_GIT_BASH_PATH   override the Git Bash executable path
  GITHUB_TOKEN                        raises GitHub API rate limits
'''


def _target_mode_refusal(version: str, install_method: str) -> str | None:
    """Return why target mode cannot install this request, or None when it can.

    Args:
        version: The value of CLAUDE_CODE_TOOLBOX_VERSION ('' when unset).
        install_method: The lowercased value of CLAUDE_CODE_TOOLBOX_INSTALL_METHOD.

    Returns:
        The message to fail with, naming the variable to change, or None.
    """
    if not EXACT_RELEASE_VERSION_PATTERN.fullmatch(version):
        shown = f'"{version}"' if version else 'unset'
        return (
            'CLAUDE_CODE_TOOLBOX_INSTALL_DIR installs one exact release: set CLAUDE_CODE_TOOLBOX_VERSION '
            f'to a release version such as 2.1.332 (it is {shown})'
        )
    if install_method == 'npm':
        return (
            'CLAUDE_CODE_TOOLBOX_INSTALL_DIR installs the native release binary; '
            'unset CLAUDE_CODE_TOOLBOX_INSTALL_METHOD=npm or set it to native'
        )
    return None


def _fail_installation(message: str) -> NoReturn:
    """Print the failure and how to get help, then exit 1.

    Args:
        message: What failed.
    """
    print()
    error(message)
    print()
    print(f'{Colors.RED}Installation failed. Please check the error above.{Colors.NC}')
    print(f'{Colors.YELLOW}For help, visit: https://github.com/alex-feel/claude-code-toolbox{Colors.NC}')
    print()
    sys.exit(1)


def _require_git_bash() -> None:
    """Find or install Git Bash, and record it in CLAUDE_CODE_TOOLBOX_GIT_BASH_PATH when bash.exe is not on PATH.

    The toolbox's own Git Bash lookups read that variable.

    Raises:
        Exception: Git Bash is still unavailable after the installation attempts.
    """
    bash_path = ensure_git_bash_windows()
    if not bash_path:
        raise Exception('Git Bash unavailable after installation attempts')

    # Set CLAUDE_CODE_TOOLBOX_GIT_BASH_PATH if bash not in PATH
    if not shutil.which('bash.exe'):
        info('bash.exe is not on PATH, configuring CLAUDE_CODE_TOOLBOX_GIT_BASH_PATH...')
        set_windows_env_var('CLAUDE_CODE_TOOLBOX_GIT_BASH_PATH', bash_path)


def _run_target_mode(directory: Path) -> None:
    """Prepare the machine, then install the requested release into ``directory`` only.

    The machine preparation is the regular install's: Git Bash and the
    PowerShell execution policy on Windows, and ~/.local/bin on PATH. The
    release is the exact version CLAUDE_CODE_TOOLBOX_VERSION names; a
    request that is no exact version, or that asks for npm, fails before
    anything changes.

    Args:
        directory: The value of CLAUDE_CODE_TOOLBOX_INSTALL_DIR.
    """
    version = os.environ.get('CLAUDE_CODE_TOOLBOX_VERSION', '')
    install_method = os.environ.get('CLAUDE_CODE_TOOLBOX_INSTALL_METHOD', 'auto').lower()
    refusal = _target_mode_refusal(version, install_method)
    if refusal:
        _fail_installation(refusal)

    windows = platform.system() == 'Windows'
    total = 3 if windows else 2
    try:
        if windows:
            info(f'Step 1/{total}: Checking Git Bash...')
            _require_git_bash()
        info(f'Step {total - 1}/{total}: Configuring environment...')
        if windows:
            configure_powershell_policy()
            ensure_local_bin_in_path_windows()
        else:
            _ensure_local_bin_in_path_unix()
        info(f'Step {total}/{total}: Installing Claude Code {version} into {directory}...')
        installed = install_claude_into_directory(version, directory)
    except Exception as e:
        _fail_installation(str(e))
    if not installed:
        _fail_installation(f'Claude Code {version} could not be installed into {directory}')

    print()
    print(f'{Colors.GREEN}============================================{Colors.NC}')
    print(f'{Colors.GREEN}  Installation Complete!{Colors.NC}')
    print(f'{Colors.GREEN}============================================{Colors.NC}')
    print()
    info(f'Claude Code {version} is installed in {directory}')


def main() -> None:
    """Main installation flow."""
    _line_buffer_output_streams()
    # Answer -h/--help with the usage text before anything else: the script
    # builds no ArgumentParser, and silently starting an installation on a
    # help request would modify the system
    if any(arg in ('-h', '--help') for arg in sys.argv[1:]):
        print(USAGE)
        sys.exit(0)
    banner()

    # Refuse to run as root on Unix unless explicitly allowed
    if platform.system() != 'Windows':
        geteuid = getattr(os, 'geteuid', None)
        if geteuid is not None and geteuid() == 0 and os.environ.get('CLAUDE_CODE_TOOLBOX_ALLOW_ROOT') != '1':
            error('This script should NOT be run as root or with sudo')
            print()
            warning('Running as root creates configuration under /root/,')
            warning('not for the regular user you intend to configure.')
            print()
            info('Instead, run as your regular user:')
            info('  curl -fsSL https://raw.githubusercontent.com/alex-feel/'
                 'claude-code-toolbox/main/scripts/linux/install-claude-linux.sh | bash')
            print()
            info('The installer will request sudo only when needed (e.g., npm).')
            info('To force root execution: CLAUDE_CODE_TOOLBOX_ALLOW_ROOT=1 bash <script>')
            sys.exit(1)

    install_dir = os.environ.get('CLAUDE_CODE_TOOLBOX_INSTALL_DIR', '')
    if install_dir:
        _run_target_mode(Path(install_dir).expanduser().absolute())
        return

    system = platform.system()

    try:
        # Step 1: Check Git Bash (Windows only)
        if system == 'Windows':
            info('Step 1/4: Checking Git Bash...')
            _require_git_bash()

        # Step 2: Check/Install Node.js (only if npm method will be used)
        step_num = '2/4' if system == 'Windows' else '1/3'
        info(f'Step {step_num}: Checking Node.js...')

        # Determine if we'll need Node.js based on installation method
        install_method = os.environ.get('CLAUDE_CODE_TOOLBOX_INSTALL_METHOD', 'auto').lower()
        will_need_nodejs = install_method == 'npm'

        if will_need_nodejs:
            info(f'Node.js will be needed for npm installation method (minimum version: {MIN_NODE_VERSION})')
            if not ensure_nodejs():
                error('Node.js installation failed')
                raise Exception(f'Node.js >= {MIN_NODE_VERSION} unavailable after installation attempts')
        else:
            if install_method == 'native':
                info('Skipping Node.js installation (native-only mode)')
            else:
                # auto mode: native will be tried first, npm is a potential fallback
                info('Skipping Node.js pre-installation (native installer will be tried first)')

        # Step 3: Configure environment (Windows only)
        if system == 'Windows':
            info('Step 3/4: Configuring environment...')
            configure_powershell_policy()
            update_path()

        # Step 4: Install Claude Code
        step_num = '4/4' if system == 'Windows' else '3/3' if system == 'Darwin' else '3/3'
        info(f'Step {step_num}: Installing Claude Code CLI...')
        if not ensure_claude():
            raise Exception('Claude Code installation failed with all methods')

        # Success!
        print()
        print(f'{Colors.GREEN}============================================{Colors.NC}')
        print(f'{Colors.GREEN}  Installation Complete!{Colors.NC}')
        print(f'{Colors.GREEN}============================================{Colors.NC}')
        print()

        info('You can now start using Claude by running: claude')
        info('If claude command is not found, please open a new terminal.')

        if system == 'Windows' and not is_admin():
            print()
            warning('IMPORTANT: Not installed as administrator')
            info("If you get 'cannot be loaded' errors in PowerShell, run:")
            info('  Set-ExecutionPolicy -ExecutionPolicy RemoteSigned -Scope CurrentUser')

    except Exception as e:
        _fail_installation(str(e))


if __name__ == '__main__':
    main()
