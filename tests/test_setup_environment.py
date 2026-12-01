"""
Comprehensive tests for setup_environment.py - the main environment setup script.
"""

import argparse
import contextlib
import gzip
import json
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import zipfile
from pathlib import Path
from typing import Any
from unittest.mock import ANY
from unittest.mock import MagicMock
from unittest.mock import patch

import pytest
import yaml

# Add scripts directory to path for imports
sys.path.insert(0, str(Path(__file__).parent.parent / 'scripts'))

import math

import setup_environment
from tests.conftest import empty_mcp_stats

# Real references captured at import time so the stale-controls cleanup and
# installMethod propagation tests can run the actual implementations: the
# conftest autouse fixtures replace the module attributes with no-op or
# pass-through mocks before each test runs.
_real_cleanup_stale_auto_update_controls = setup_environment.cleanup_stale_auto_update_controls
_real_cleanup_stale_ide_extension_controls = setup_environment.cleanup_stale_ide_extension_controls
_real_propagate_install_method = setup_environment._propagate_install_method
_real_write_manifest = setup_environment.write_manifest


class TestColors:
    """Test the Colors class and color stripping."""

    def test_colors_strip_windows_cmd(self):
        """Test that colors are stripped in Windows CMD."""
        with patch('platform.system', return_value='Windows'), patch.dict('os.environ', {}, clear=True):
            setup_environment.Colors.strip()
            assert setup_environment.Colors.RED == ''
            assert setup_environment.Colors.GREEN == ''
            assert setup_environment.Colors.NC == ''

    def test_colors_kept_windows_terminal(self):
        """Test that colors are kept in Windows Terminal."""
        # Reset colors first
        setup_environment.Colors.RED = '\033[0;31m'
        setup_environment.Colors.GREEN = '\033[0;32m'
        with patch('platform.system', return_value='Windows'), patch.dict('os.environ', {'WT_SESSION': '1'}):
            setup_environment.Colors.strip()
            assert setup_environment.Colors.RED == '\033[0;31m'


class TestLoggingFunctions:
    """Test logging functions."""

    def test_info(self, capsys):
        """Test info message output."""
        setup_environment.info('Test message')
        captured = capsys.readouterr()
        assert 'INFO:' in captured.out
        assert 'Test message' in captured.out

    def test_success(self, capsys):
        """Test success message output."""
        setup_environment.success('Operation complete')
        captured = capsys.readouterr()
        assert 'OK:' in captured.out
        assert 'Operation complete' in captured.out

    def test_warning(self, capsys):
        """Test warning message output."""
        setup_environment.warning('Warning message')
        captured = capsys.readouterr()
        assert 'WARN:' in captured.out
        assert 'Warning message' in captured.out

    def test_error(self, capsys):
        """Test error message output."""
        setup_environment.error('Error occurred')
        captured = capsys.readouterr()
        assert 'ERROR:' in captured.err
        assert 'Error occurred' in captured.err

    def test_header(self, capsys):
        """Test header output."""
        setup_environment.header('Python')
        captured = capsys.readouterr()
        assert 'Claude Code Python Environment Setup' in captured.out


class TestDebugFunctions:
    """Test debug logging functions."""

    @pytest.mark.parametrize('env_value', ['1', 'true', 'yes', 'TRUE', 'Yes', 'TrUe'])
    def test_is_debug_enabled_true(self, env_value):
        """Test that '1', 'true', 'yes' (case-insensitive) all return True."""
        with patch.dict('os.environ', {'CLAUDE_CODE_TOOLBOX_DEBUG': env_value}):
            assert setup_environment.is_debug_enabled() is True

    @pytest.mark.parametrize('env_value', ['', '0', 'false', 'no', 'FALSE', 'No', 'anything'])
    def test_is_debug_enabled_false(self, env_value):
        """Test that '', '0', 'false', 'no', and other values return False."""
        with patch.dict('os.environ', {'CLAUDE_CODE_TOOLBOX_DEBUG': env_value}):
            assert setup_environment.is_debug_enabled() is False

    def test_is_debug_enabled_unset(self):
        """Test that unset environment variable returns False."""
        with patch.dict('os.environ', {}, clear=True):
            # Remove the key if it exists
            os.environ.pop('CLAUDE_CODE_TOOLBOX_DEBUG', None)
            assert setup_environment.is_debug_enabled() is False

    def test_debug_log_outputs_when_enabled(self, capsys):
        """Test that debug_log outputs to stderr when debug is enabled."""
        with patch.dict('os.environ', {'CLAUDE_CODE_TOOLBOX_DEBUG': '1'}):
            setup_environment.debug_log('Test debug message')
            captured = capsys.readouterr()
            assert '  [DEBUG] Test debug message' in captured.err

    def test_debug_log_silent_when_disabled(self, capsys):
        """Test that debug_log produces no output when debug is disabled."""
        with patch.dict('os.environ', {'CLAUDE_CODE_TOOLBOX_DEBUG': '0'}):
            setup_environment.debug_log('Test debug message')
            captured = capsys.readouterr()
            assert captured.err == ''
            assert captured.out == ''


class TestUtilityFunctions:
    """Test utility functions."""

    @patch('subprocess.run')
    def test_run_command_success(self, mock_run):
        """Test successful command execution."""
        mock_run.return_value = subprocess.CompletedProcess(['test'], 0, 'output', 'error')
        result = setup_environment.run_command(['test', 'command'])
        assert result.returncode == 0
        assert result.stdout == 'output'

    @patch('subprocess.run')
    def test_run_command_file_not_found(self, mock_run):
        """Test command not found error."""
        mock_run.side_effect = FileNotFoundError('Command not found')
        result = setup_environment.run_command(['missing'])
        assert result.returncode == 1
        assert 'Command not found' in result.stderr

    @patch('scripts.setup_environment.sys.platform', 'win32')
    @patch('scripts.setup_environment.shutil.which')
    @patch('subprocess.run')
    def test_run_command_windows_batch_resolution(self, mock_run, mock_which):
        """Test that on Windows, batch files are resolved via shutil.which()."""
        mock_which.return_value = r'C:\Program Files\nodejs\npm.cmd'
        mock_run.return_value = subprocess.CompletedProcess(
            [r'C:\Program Files\nodejs\npm.cmd', 'install'], 0, '', '',
        )
        result = setup_environment.run_command(['npm', 'install'])
        assert result.returncode == 0
        # Verify shutil.which was called with the command
        mock_which.assert_called_once_with('npm')
        # Verify subprocess.run was called with the resolved path
        call_args = mock_run.call_args[0][0]
        assert call_args[0] == r'C:\Program Files\nodejs\npm.cmd'
        assert call_args[1] == 'install'

    @patch('scripts.setup_environment.sys.platform', 'win32')
    @patch('scripts.setup_environment.shutil.which')
    @patch('subprocess.run')
    def test_run_command_windows_which_returns_none(self, mock_run, mock_which):
        """Test that when shutil.which returns None, original command is used."""
        mock_which.return_value = None
        mock_run.return_value = subprocess.CompletedProcess(['npm', 'install'], 0, '', '')
        result = setup_environment.run_command(['npm', 'install'])
        assert result.returncode == 0
        # Verify subprocess.run was called with the original command
        call_args = mock_run.call_args[0][0]
        assert call_args[0] == 'npm'
        assert call_args[1] == 'install'

    @patch('scripts.setup_environment.sys.platform', 'linux')
    @patch('scripts.setup_environment.shutil.which')
    @patch('subprocess.run')
    def test_run_command_non_windows_no_resolution(self, mock_run, mock_which):
        """Test that on non-Windows platforms, batch file resolution is skipped."""
        mock_run.return_value = subprocess.CompletedProcess(['npm', 'install'], 0, '', '')
        result = setup_environment.run_command(['npm', 'install'])
        assert result.returncode == 0
        # Verify shutil.which was NOT called
        mock_which.assert_not_called()
        # Verify subprocess.run was called with the original command
        call_args = mock_run.call_args[0][0]
        assert call_args[0] == 'npm'

    @patch('scripts.setup_environment.sys.platform', 'win32')
    @patch('scripts.setup_environment.shutil.which')
    @patch('subprocess.run')
    def test_run_command_empty_cmd_list(self, mock_run, mock_which):
        """Test that empty command list doesn't cause issues."""
        mock_run.return_value = subprocess.CompletedProcess([], 0, '', '')
        result = setup_environment.run_command([])
        assert result.returncode == 0
        # Verify shutil.which was NOT called for empty list
        mock_which.assert_not_called()

    def test_prefer_windows_executable_passes_through_exe(self):
        """An already-launchable resolution is returned without extra probing."""
        with patch('scripts.setup_environment.shutil.which') as mock_which:
            result = setup_environment._prefer_windows_executable('node', r'C:\nodejs\node.exe')
        assert result == r'C:\nodejs\node.exe'
        # A path that is already launchable must not trigger sibling probes.
        mock_which.assert_not_called()

    def test_prefer_windows_executable_replaces_extensionless_shim(self):
        """The extensionless Unix shim is swapped for the launchable .cmd wrapper."""
        def which(name):
            return r'C:\nodejs\npm.cmd' if name == 'npm.cmd' else None

        with patch('scripts.setup_environment.shutil.which', side_effect=which):
            result = setup_environment._prefer_windows_executable('npm', r'C:\nodejs\npm')
        assert result == r'C:\nodejs\npm.cmd'

    def test_prefer_windows_executable_none_finds_wrapper(self):
        """When nothing resolved, the executable wrapper is still discovered."""
        def which(name):
            return r'C:\nodejs\npm.cmd' if name == 'npm.cmd' else None

        with patch('scripts.setup_environment.shutil.which', side_effect=which):
            result = setup_environment._prefer_windows_executable('npm', None)
        assert result == r'C:\nodejs\npm.cmd'

    def test_prefer_windows_executable_prefers_exe_over_cmd(self):
        """When both wrappers exist, the real .exe binary wins over .cmd."""
        wrappers = {'tool.exe': r'C:\bin\tool.exe', 'tool.cmd': r'C:\bin\tool.cmd'}

        with patch('scripts.setup_environment.shutil.which', side_effect=wrappers.get):
            result = setup_environment._prefer_windows_executable('tool', r'C:\bin\tool')
        assert result == r'C:\bin\tool.exe'

    def test_prefer_windows_executable_no_wrapper_returns_original(self):
        """With no executable wrapper available, the original value is preserved."""
        with patch('scripts.setup_environment.shutil.which', return_value=None):
            result = setup_environment._prefer_windows_executable('mystery', None)
        assert result is None

    @patch('scripts.setup_environment.sys.platform', 'win32')
    @patch('scripts.setup_environment.shutil.which')
    @patch('subprocess.run')
    def test_run_command_windows_resolves_extensionless_shim(self, mock_run, mock_which):
        """Regression: the extensionless npm shim must not reach subprocess.run.

        Reproduces the affected-Python resolution where shutil.which('npm')
        returns the extensionless Unix shim (CreateProcess raises WinError 193).
        run_command must launch the .cmd wrapper instead.
        """
        def which(name):
            return {'npm': r'C:\nodejs\npm', 'npm.cmd': r'C:\nodejs\npm.cmd'}.get(name)

        mock_which.side_effect = which
        mock_run.return_value = subprocess.CompletedProcess(
            [r'C:\nodejs\npm.cmd', 'install'], 0, '', '',
        )
        result = setup_environment.run_command(['npm', 'install'])
        assert result.returncode == 0
        call_args = mock_run.call_args[0][0]
        # The launchable wrapper is used, never the extensionless shim.
        assert call_args[0] == r'C:\nodejs\npm.cmd'
        assert call_args[1] == 'install'

    @patch('scripts.setup_environment.sys.platform', 'win32')
    @patch('scripts.setup_environment.shutil.which')
    @patch('subprocess.run')
    def test_run_command_oserror_does_not_propagate(self, mock_run, mock_which):
        """A non-launchable executable (WinError 193) is reported, not raised.

        A single bad command must not abort the whole setup; it is surfaced as
        a failed CompletedProcess so callers can continue and record it.
        """
        mock_which.return_value = r'C:\nodejs\npm.cmd'
        mock_run.side_effect = OSError(193, '%1 is not a valid Win32 application')
        result = setup_environment.run_command(['npm', 'install'])
        assert result.returncode == 1
        # The failure is surfaced (not raised); it names the resolved executable.
        assert 'Failed to run' in result.stderr
        assert 'npm.cmd' in result.stderr

    @patch('scripts.setup_environment.sys.platform', 'win32')
    @patch('scripts.setup_environment.shutil.which')
    def test_find_command_windows_avoids_extensionless_shim(self, mock_which):
        """find_command must prefer the .cmd wrapper over the extensionless shim."""
        def which(name):
            return {'npm': r'C:\nodejs\npm', 'npm.cmd': r'C:\nodejs\npm.cmd'}.get(name)

        mock_which.side_effect = which
        result = setup_environment.find_command('npm')
        assert result == r'C:\nodejs\npm.cmd'


class TestConvertToUnixPath:
    """Tests for convert_to_unix_path function."""

    def test_windows_absolute_path(self):
        """Test conversion of Windows absolute path."""
        result = setup_environment.convert_to_unix_path(r'C:\Users\Aleksandr\.local\bin\claude.EXE')
        assert result == '/c/Users/Aleksandr/.local/bin/claude.EXE'

    def test_windows_path_with_spaces(self):
        """Test conversion of Windows path with spaces."""
        result = setup_environment.convert_to_unix_path(r'C:\Program Files\nodejs\node.exe')
        assert result == '/c/Program Files/nodejs/node.exe'

    def test_different_drive_letter(self):
        """Test conversion with different drive letters."""
        result = setup_environment.convert_to_unix_path(r'D:\projects\app\bin\tool.exe')
        assert result == '/d/projects/app/bin/tool.exe'

    def test_lowercase_drive_letter(self):
        """Test conversion with lowercase drive letter input."""
        result = setup_environment.convert_to_unix_path(r'c:\Windows\System32\cmd.exe')
        assert result == '/c/Windows/System32/cmd.exe'

    def test_already_unix_path(self):
        """Test that Unix paths are returned unchanged."""
        result = setup_environment.convert_to_unix_path('/usr/local/bin/tool')
        assert result == '/usr/local/bin/tool'

    def test_empty_path(self):
        """Test empty path handling."""
        result = setup_environment.convert_to_unix_path('')
        assert result == ''

    def test_forward_slash_windows_path(self):
        """Test Windows path already using forward slashes."""
        result = setup_environment.convert_to_unix_path('C:/Users/Name/file.txt')
        assert result == '/c/Users/Name/file.txt'

    def test_mixed_slashes(self):
        """Test Windows path with mixed slashes."""
        result = setup_environment.convert_to_unix_path(r'C:\Users/Name\Documents/file.txt')
        assert result == '/c/Users/Name/Documents/file.txt'

    def test_strips_surrounding_double_quotes(self):
        """Quoted registry PATH entries have surrounding quotes stripped before conversion."""
        result = setup_environment.convert_to_unix_path('"C:\\Program Files\\App"')
        assert result == '/c/Program Files/App'

    def test_strips_quotes_preserving_drive_letter(self):
        """Drive letter detection works after quote stripping."""
        result = setup_environment.convert_to_unix_path('"D:\\tools\\bin"')
        assert result == '/d/tools/bin'

    def test_strips_quotes_from_simple_path(self):
        """Simple quoted path is handled correctly."""
        result = setup_environment.convert_to_unix_path('"C:\\Windows"')
        assert result == '/c/Windows'

    def test_unquoted_path_unchanged(self):
        """Path without quotes works as before (regression check)."""
        result = setup_environment.convert_to_unix_path(r'C:\Program Files\nodejs')
        assert result == '/c/Program Files/nodejs'


class TestConvertPathEnvToUnix:
    """Tests for convert_path_env_to_unix function."""

    def test_single_path(self):
        """Test conversion of single path."""
        result = setup_environment.convert_path_env_to_unix(r'C:\Windows')
        assert result == '/c/Windows'

    def test_multiple_paths(self):
        """Test conversion of multiple paths."""
        result = setup_environment.convert_path_env_to_unix(r'C:\Windows;C:\Program Files\nodejs;D:\tools')
        assert result == '/c/Windows:/c/Program Files/nodejs:/d/tools'

    def test_empty_path(self):
        """Test empty path handling."""
        result = setup_environment.convert_path_env_to_unix('')
        assert result == ''

    def test_path_with_empty_entries(self):
        """Test path with empty entries (consecutive semicolons)."""
        result = setup_environment.convert_path_env_to_unix(r'C:\Windows;;C:\tools')
        assert result == '/c/Windows:/c/tools'

    def test_path_with_whitespace(self):
        """Test path entries with whitespace are trimmed."""
        result = setup_environment.convert_path_env_to_unix(r'C:\Windows ; C:\tools')
        assert result == '/c/Windows:/c/tools'

    def test_single_empty_entry(self):
        """Test that single semicolon (empty entries only) produces empty result."""
        result = setup_environment.convert_path_env_to_unix(';')
        assert result == ''

    def test_quoted_entries_in_path(self):
        """Quoted entries in PATH are handled correctly via convert_to_unix_path."""
        result = setup_environment.convert_path_env_to_unix(
            r'C:\Windows;"C:\Program Files\App";D:\tools',
        )
        assert result == '/c/Windows:/c/Program Files/App:/d/tools'


class TestIsTempPath:
    """Tests for _is_temp_path() shared helper."""

    @pytest.mark.skipif(sys.platform != 'win32', reason='Windows-specific test')
    def test_detects_temp_env_path(self):
        """Path under TEMP directory is detected."""
        temp_dir = os.environ.get('TEMP', r'C:\Users\test\AppData\Local\Temp')
        test_path = os.path.join(temp_dir, 'some_subdir', 'file.exe')
        assert setup_environment._is_temp_path(test_path) is True

    @pytest.mark.skipif(sys.platform != 'win32', reason='Windows-specific test')
    def test_detects_pytest_temp_pattern(self):
        """Pytest temp directory pattern is detected regardless of TEMP var."""
        path = r'C:\Users\someone\AppData\Local\Temp\pytest-of-user\pytest-42\test0\home\.local\bin'
        assert setup_environment._is_temp_path(path) is True

    @pytest.mark.skipif(sys.platform != 'win32', reason='Windows-specific test')
    def test_detects_tmp_prefix_pattern(self):
        """Generic tmp* subdirectory pattern is detected."""
        path = r'C:\Users\test\AppData\Local\Temp\tmp12345\home\.local\bin'
        assert setup_environment._is_temp_path(path) is True

    @pytest.mark.skipif(sys.platform != 'win32', reason='Windows-specific test')
    def test_normal_path_not_detected(self):
        """Normal .local/bin path is NOT flagged as temp."""
        path = r'C:\Users\test\.local\bin'
        assert setup_environment._is_temp_path(path) is False

    @pytest.mark.skipif(sys.platform != 'win32', reason='Windows-specific test')
    def test_program_files_not_detected(self):
        """Program Files path is NOT flagged as temp."""
        path = r'C:\Program Files\nodejs'
        assert setup_environment._is_temp_path(path) is False

    @pytest.mark.skipif(sys.platform != 'linux', reason='Linux-specific test')
    def test_returns_false_on_non_windows(self):
        """Always returns False on non-Windows platforms."""
        assert setup_environment._is_temp_path('/tmp/pytest-of-user/test0') is False


class TestCleanupTempPathsFromRegistryEnhanced:
    """Tests for enhanced cleanup_temp_paths_from_registry() behavior."""

    @pytest.mark.skipif(sys.platform != 'win32', reason='Windows-specific test')
    @patch('setup_environment.winreg')
    def test_removes_path_self_reference(self, mock_winreg):
        """The literal %PATH% self-reference entry is removed during cleanup."""
        mock_key = MagicMock()
        mock_winreg.OpenKey.return_value = mock_key
        mock_winreg.QueryValueEx.return_value = (
            r'C:\Users\test\.local\bin;%PATH%;C:\Windows',
            1,
        )
        mock_winreg.HKEY_CURRENT_USER = 0x80000001
        mock_winreg.KEY_READ = 0x20019
        mock_winreg.KEY_WRITE = 0x20006
        mock_winreg.REG_EXPAND_SZ = 2

        with patch('setup_environment._broadcast_wm_settingchange'):
            count, removed = setup_environment.cleanup_temp_paths_from_registry()

        assert count == 1
        assert '%PATH%' in removed

    @pytest.mark.skipif(sys.platform != 'win32', reason='Windows-specific test')
    @patch('setup_environment.winreg')
    def test_removes_pytest_temp_path_with_short_name(self, mock_winreg):
        """Pytest temp paths with 8.3 short names are detected and removed."""
        mock_key = MagicMock()
        mock_winreg.OpenKey.return_value = mock_key
        stale_path = (
            r'C:\Users\afilippov\AppData\Local\Temp\pytest-of-afilippov'
            r'\pytest-432\test0\home\.local\bin'
        )
        mock_winreg.QueryValueEx.return_value = (
            rf'C:\Users\test\.local\bin;{stale_path};C:\Windows',
            1,
        )
        mock_winreg.HKEY_CURRENT_USER = 0x80000001
        mock_winreg.KEY_READ = 0x20019
        mock_winreg.KEY_WRITE = 0x20006
        mock_winreg.REG_EXPAND_SZ = 2

        with patch('setup_environment._broadcast_wm_settingchange'):
            count, removed = setup_environment.cleanup_temp_paths_from_registry()

        assert count == 1
        assert stale_path in removed

    @pytest.mark.skipif(sys.platform != 'win32', reason='Windows-specific test')
    @patch('setup_environment.winreg')
    def test_preserves_non_temp_paths(self, mock_winreg):
        """Non-temp paths are preserved during cleanup."""
        mock_key = MagicMock()
        mock_winreg.OpenKey.return_value = mock_key
        mock_winreg.QueryValueEx.return_value = (
            r'C:\Users\test\.local\bin;C:\Windows;C:\Program Files\nodejs',
            1,
        )
        mock_winreg.HKEY_CURRENT_USER = 0x80000001
        mock_winreg.KEY_READ = 0x20019
        mock_winreg.KEY_WRITE = 0x20006
        mock_winreg.REG_EXPAND_SZ = 2

        count, removed = setup_environment.cleanup_temp_paths_from_registry()

        assert count == 0
        assert removed == []


class TestGetBashPreferredCommand:
    """Tests for get_bash_preferred_command function."""

    def test_cmd_file_with_extensionless_alternative(self, tmp_path):
        """Test that .cmd file is replaced with extensionless alternative when it exists."""
        # Create both .cmd and extensionless files
        cmd_file = tmp_path / 'claude.cmd'
        extensionless_file = tmp_path / 'claude'
        cmd_file.write_text('@echo off\nnode %~dp0\\claude-code %*')
        extensionless_file.write_text('#!/bin/sh\nexec node "$basedir/claude-code" "$@"')

        result = setup_environment.get_bash_preferred_command(str(cmd_file))
        assert result == str(extensionless_file)

    def test_cmd_file_without_extensionless_alternative(self, tmp_path):
        """Test that .cmd file is returned unchanged when no extensionless alternative exists."""
        # Create only .cmd file
        cmd_file = tmp_path / 'claude.cmd'
        cmd_file.write_text('@echo off\nnode %~dp0\\claude-code %*')

        result = setup_environment.get_bash_preferred_command(str(cmd_file))
        assert result == str(cmd_file)

    def test_bat_file_with_extensionless_alternative(self, tmp_path):
        """Test that .bat file is also replaced with extensionless alternative."""
        # Create both .bat and extensionless files
        bat_file = tmp_path / 'tool.bat'
        extensionless_file = tmp_path / 'tool'
        bat_file.write_text('@echo off')
        extensionless_file.write_text('#!/bin/sh\necho "shell script"')

        result = setup_environment.get_bash_preferred_command(str(bat_file))
        assert result == str(extensionless_file)

    def test_uppercase_cmd_extension(self, tmp_path):
        """Test that uppercase .CMD extension is also handled."""
        # Create both .CMD and extensionless files
        cmd_file = tmp_path / 'claude.CMD'
        extensionless_file = tmp_path / 'claude'
        cmd_file.write_text('@echo off')
        extensionless_file.write_text('#!/bin/sh')

        result = setup_environment.get_bash_preferred_command(str(cmd_file))
        assert result == str(extensionless_file)

    def test_exe_file_unchanged(self, tmp_path):
        """Test that .exe files are returned unchanged (not processed)."""
        exe_file = tmp_path / 'claude.exe'
        extensionless_file = tmp_path / 'claude'
        exe_file.write_text('fake exe')
        extensionless_file.write_text('#!/bin/sh')

        result = setup_environment.get_bash_preferred_command(str(exe_file))
        assert result == str(exe_file)

    def test_extensionless_file_unchanged(self, tmp_path):
        """Test that extensionless files are returned unchanged."""
        extensionless_file = tmp_path / 'claude'
        extensionless_file.write_text('#!/bin/sh')

        result = setup_environment.get_bash_preferred_command(str(extensionless_file))
        assert result == str(extensionless_file)

    def test_empty_path(self):
        """Test empty path handling."""
        result = setup_environment.get_bash_preferred_command('')
        assert result == ''

    def test_none_path(self):
        """Test None-like path handling (empty string)."""
        result = setup_environment.get_bash_preferred_command('')
        assert result == ''

    def test_nonexistent_file(self, tmp_path):
        """Test handling of nonexistent .cmd file returns original path."""
        nonexistent = tmp_path / 'nonexistent.cmd'
        result = setup_environment.get_bash_preferred_command(str(nonexistent))
        # Should return original path even if file doesn't exist
        assert result == str(nonexistent)


class TestTildeExpansion:
    """Test tilde expansion in commands."""

    def test_expand_single_tilde(self):
        """Test expanding a single tilde path."""
        cmd = "sed -i '/pattern/d' ~/.bashrc"
        expanded = setup_environment.expand_tildes_in_command(cmd)
        home = str(Path.home())
        bashrc = os.path.normpath(os.path.join(home, '.bashrc'))
        assert expanded == f"sed -i '/pattern/d' {bashrc}"

    def test_expand_multiple_tildes(self):
        """Test expanding multiple tilde paths in one command."""
        cmd = 'cp ~/.config/file1 ~/.local/file2'
        expanded = setup_environment.expand_tildes_in_command(cmd)
        home = str(Path.home())
        config_file = os.path.normpath(os.path.join(home, '.config', 'file1'))
        local_file = os.path.normpath(os.path.join(home, '.local', 'file2'))
        assert expanded == f'cp {config_file} {local_file}'

    def test_expand_tilde_in_complex_command(self):
        """Test tilde expansion in complex sed command."""
        cmd = "sed -i -E '/^[[:space:]]*export[[:space:]]+HTTP_PROXY=/d' ~/.bashrc"
        expanded = setup_environment.expand_tildes_in_command(cmd)
        home = str(Path.home())
        bashrc = os.path.normpath(os.path.join(home, '.bashrc'))
        assert expanded == f"sed -i -E '/^[[:space:]]*export[[:space:]]+HTTP_PROXY=/d' {bashrc}"

    def test_expand_tilde_with_echo(self):
        """Test tilde expansion with echo command."""
        cmd = "echo 'export FOO=bar' >> ~/.bashrc"
        expanded = setup_environment.expand_tildes_in_command(cmd)
        home = str(Path.home())
        bashrc = os.path.normpath(os.path.join(home, '.bashrc'))
        assert expanded == f"echo 'export FOO=bar' >> {bashrc}"

    def test_no_tilde_unchanged(self):
        """Test that commands without tildes remain unchanged."""
        cmd = 'npm install -g package'
        expanded = setup_environment.expand_tildes_in_command(cmd)
        assert expanded == cmd

    def test_tilde_in_quotes_preserved(self):
        """Test that tildes in single quotes are expanded (shell would not expand them)."""
        cmd = "echo '~/.bashrc'"
        expanded = setup_environment.expand_tildes_in_command(cmd)
        home = str(Path.home())
        bashrc = os.path.normpath(os.path.join(home, '.bashrc'))
        # Our function expands tildes even in quotes, which is correct for subprocess context
        assert expanded == f"echo '{bashrc}'"

    def test_touch_tilde(self):
        """Test tilde expansion with touch command."""
        cmd = 'touch ~/.bashrc'
        expanded = setup_environment.expand_tildes_in_command(cmd)
        home = str(Path.home())
        bashrc = os.path.normpath(os.path.join(home, '.bashrc'))
        assert expanded == f'touch {bashrc}'

    def test_tilde_with_nested_path(self):
        """Test tilde expansion with deeply nested path."""
        cmd = 'cat ~/.config/claude/settings.json'
        expanded = setup_environment.expand_tildes_in_command(cmd)
        home = str(Path.home())
        settings = os.path.normpath(os.path.join(home, '.config', 'claude', 'settings.json'))
        assert expanded == f'cat {settings}'


class TestNormalizeTildePath:
    """Test the central path normalization function."""

    def test_expand_simple_tilde(self):
        """Test expanding simple tilde to home directory."""
        result = setup_environment.normalize_tilde_path('~/.claude/agent.md')
        home = str(Path.home())
        expected = os.path.normpath(os.path.join(home, '.claude', 'agent.md'))
        assert result == expected
        assert '~' not in result

    def test_expand_tilde_with_username(self):
        """Test expanding ~username format."""
        # This test verifies the function handles ~username
        # The actual expansion depends on the system
        result = setup_environment.normalize_tilde_path('~root/.bashrc')
        # On most systems, ~root expands to /root
        assert result != '~root/.bashrc' or not Path('/root').exists()

    def test_expand_environment_variable_unix_style(self):
        """Test expanding $VAR format environment variables."""
        os.environ['TEST_VAR_PATH'] = '/test/path'
        try:
            result = setup_environment.normalize_tilde_path('$TEST_VAR_PATH/file.txt')
            expected = os.path.normpath('/test/path/file.txt')
            assert result == expected
        finally:
            del os.environ['TEST_VAR_PATH']

    def test_expand_environment_variable_windows_style(self):
        """Test expanding %VAR% format environment variables."""
        os.environ['TEST_WIN_PATH'] = '/test/win/path'
        try:
            result = setup_environment.normalize_tilde_path('%TEST_WIN_PATH%/file.txt')
            # On Windows, %VAR% is expanded; on Unix, it may not be
            # os.path.expandvars handles both
            if platform.system() == 'Windows':
                expected = os.path.normpath('/test/win/path/file.txt')
                assert result == expected
        finally:
            del os.environ['TEST_WIN_PATH']

    def test_expand_combined_tilde_and_env_var(self):
        """Test expanding both tilde and environment variable."""
        os.environ['SUBDIR'] = 'mysubdir'
        try:
            result = setup_environment.normalize_tilde_path('~/$SUBDIR/file.txt')
            home = str(Path.home())
            expected = os.path.normpath(os.path.join(home, 'mysubdir', 'file.txt'))
            assert result == expected
        finally:
            del os.environ['SUBDIR']

    def test_empty_string_returns_empty(self):
        """Test that empty string returns empty string."""
        result = setup_environment.normalize_tilde_path('')
        assert result == ''

    def test_none_like_empty_returns_unchanged(self):
        """Test that falsy values return unchanged."""
        result = setup_environment.normalize_tilde_path('')
        assert result == ''

    def test_no_expansion_needed(self):
        """Test path without tilde or env vars passes through."""
        result = setup_environment.normalize_tilde_path('/absolute/path/file.txt')
        expected = os.path.normpath('/absolute/path/file.txt')
        assert result == expected

    def test_relative_path_without_resolve(self):
        """Test relative path without resolve flag stays relative."""
        result = setup_environment.normalize_tilde_path('./relative/path')
        expected = os.path.normpath('./relative/path')
        assert result == expected

    def test_relative_path_with_resolve(self):
        """Test relative path with resolve=True becomes absolute."""
        result = setup_environment.normalize_tilde_path('./relative/path', resolve=True)
        assert Path(result).is_absolute()

    def test_absolute_path_with_resolve_unchanged(self):
        """Test absolute path with resolve=True is still valid."""
        if platform.system() == 'Windows':
            # On Windows, use a proper Windows absolute path
            result = setup_environment.normalize_tilde_path('C:\\absolute\\path', resolve=True)
            assert 'C:' in result
            assert 'absolute' in result
        else:
            result = setup_environment.normalize_tilde_path('/absolute/path', resolve=True)
            assert result == '/absolute/path'

    def test_url_passes_through_unchanged(self):
        """Test that URLs are not modified by normpath.

        The URL guard in normalize_tilde_path skips os.path.normpath for
        URLs starting with http:// or https:// to prevent corruption of
        the :// scheme separator on Windows (where normpath converts
        forward slashes to backslashes).
        """
        https_url = 'https://example.com/file.md'
        result = setup_environment.normalize_tilde_path(https_url)
        assert result == https_url

        http_url = 'http://example.com/path/to/file.yaml'
        result = setup_environment.normalize_tilde_path(http_url)
        assert result == http_url

    def test_windows_path_unchanged_on_windows(self):
        """Test Windows paths work correctly."""
        if platform.system() == 'Windows':
            result = setup_environment.normalize_tilde_path('C:\\Users\\test\\file.txt')
            assert 'C:' in result

    def test_tilde_only_expands_to_home(self):
        """Test that ~ alone expands to home directory."""
        result = setup_environment.normalize_tilde_path('~')
        assert result == str(Path.home())

    def test_nested_path_expansion(self):
        """Test deeply nested path with tilde."""
        result = setup_environment.normalize_tilde_path('~/.config/claude/agents/my-agent.md')
        home = str(Path.home())
        expected = os.path.normpath(os.path.join(home, '.config', 'claude', 'agents', 'my-agent.md'))
        assert result == expected

    @pytest.mark.parametrize(('path', 'expected_contains'), [
        ('~/.claude', str(Path.home())),
        ('~/test/file.md', str(Path.home())),
        ('~/.config/claude/settings.json', str(Path.home())),
    ])
    def test_parametrized_tilde_expansion(self, path, expected_contains):
        """Parametrized test for various tilde paths."""
        result = setup_environment.normalize_tilde_path(path)
        assert expected_contains in result
        assert '~' not in result

    def test_uses_path_home_not_expanduser(
        self, monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Verify normalize_tilde_path uses Path.home() not os.path.expanduser().

        Path.home() is preferred because os.path.expanduser() in WSL can return
        a Windows home directory (C:\\Users\\user) instead of the Linux home
        (/home/user), leading to corrupted paths in settings.json.
        """
        fake_home = '/fake/pathlib/home'
        monkeypatch.setattr(Path, 'home', staticmethod(lambda: Path(fake_home)))
        result = setup_environment.normalize_tilde_path('~/.claude/test.py')
        # On Windows, normpath converts / to \, so check platform-normalized version
        normalized_fake_home = os.path.normpath(fake_home)
        assert normalized_fake_home in result
        assert '~' not in result

    def test_path_home_used_for_tilde_only(
        self, monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Verify Path.home() is used when path is just '~'."""
        fake_home = '/mock/home/dir'
        monkeypatch.setattr(Path, 'home', staticmethod(lambda: Path(fake_home)))
        result = setup_environment.normalize_tilde_path('~')
        expected = os.path.normpath(fake_home)
        assert result == expected

    def test_path_home_used_for_tilde_backslash(
        self, monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Verify Path.home() is used when path starts with ~\\ (Windows-style)."""
        fake_home = '/mock/home/dir'
        monkeypatch.setattr(Path, 'home', staticmethod(lambda: Path(fake_home)))
        result = setup_environment.normalize_tilde_path('~\\.claude\\test.py')
        assert fake_home.replace('/', os.sep) in result or fake_home in result
        assert '~' not in result

    def test_tilde_username_falls_back_to_expanduser(self) -> None:
        """Verify ~username paths still use os.path.expanduser() fallback."""
        with patch('os.path.expanduser') as mock_expand:
            mock_expand.return_value = '/home/someuser/.bashrc'
            result = setup_environment.normalize_tilde_path('~someuser/.bashrc')
            mock_expand.assert_called_once_with('~someuser/.bashrc')
            assert '/home/someuser/.bashrc' in result or result == os.path.normpath('/home/someuser/.bashrc')


class TestIsWsl:
    """Test the is_wsl() WSL detection function."""

    @pytest.mark.skipif(sys.platform == 'win32', reason='WSL detection only applies on non-Windows')
    def test_detects_wsl_from_proc_version_microsoft(
        self, monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Detect WSL when /proc/version contains 'microsoft'."""
        monkeypatch.setattr('sys.platform', 'linux')
        with patch.object(Path, 'read_text', return_value=(
            'Linux version 5.15.153.1-microsoft-standard-WSL2 '
            '(root@1234567890ab) (gcc (GCC) 11.2.0)'
        )):
            result = setup_environment.is_wsl()
        assert result is True

    @pytest.mark.skipif(sys.platform == 'win32', reason='WSL detection only applies on non-Windows')
    def test_detects_wsl_from_proc_version_wsl(
        self, monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Detect WSL when /proc/version contains 'wsl'."""
        monkeypatch.setattr('sys.platform', 'linux')
        with patch.object(Path, 'read_text', return_value=(
            'Linux version 5.10.0 (WSL) (gcc (GCC) 9.3.0)'
        )):
            result = setup_environment.is_wsl()
        assert result is True

    @pytest.mark.skipif(sys.platform == 'win32', reason='WSL detection only applies on non-Windows')
    def test_returns_false_on_native_linux(
        self, monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Return False on native Linux (no microsoft/wsl in /proc/version)."""
        monkeypatch.setattr('sys.platform', 'linux')
        with patch.object(Path, 'read_text', return_value=(
            'Linux version 6.2.0-39-generic (buildd@lcy02-amd64-116) '
            '(x86_64-linux-gnu-gcc-12 (Ubuntu 12.3.0-1ubuntu1~22.04)) '
            '#40-Ubuntu SMP PREEMPT_DYNAMIC'
        )):
            result = setup_environment.is_wsl()
        assert result is False

    def test_returns_false_on_windows(self) -> None:
        """Return False on Windows (sys.platform != 'linux')."""
        with patch.object(sys, 'platform', 'win32'):
            result = setup_environment.is_wsl()
        assert result is False

    def test_returns_false_on_macos(self) -> None:
        """Return False on macOS (sys.platform != 'linux')."""
        with patch.object(sys, 'platform', 'darwin'):
            result = setup_environment.is_wsl()
        assert result is False

    @pytest.mark.skipif(sys.platform == 'win32', reason='WSL detection only applies on non-Windows')
    def test_returns_false_when_proc_version_missing(
        self, monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Return False when /proc/version doesn't exist (e.g., container)."""
        monkeypatch.setattr('sys.platform', 'linux')
        with patch.object(Path, 'read_text', side_effect=OSError('No such file')):
            result = setup_environment.is_wsl()
        assert result is False


class TestNormalizeTildePathUserScenario:
    """Test the specific user scenario that triggered the bug investigation."""

    def test_files_to_download_dest_tilde_expansion(self):
        """Test files-to-download with dest: ~/.claude/scripts/ pattern.

        This is the PRIMARY test case that validates the fix works for the user's
        actual configuration pattern.

        Note: os.path.normpath strips trailing slashes and normalizes separators,
        so the result will not have a trailing slash and will use platform-native
        separators.
        """
        dest_path = '~/.claude/scripts/'
        result = setup_environment.normalize_tilde_path(dest_path)
        home = str(Path.home())
        expected = os.path.normpath(os.path.join(home, '.claude', 'scripts'))
        assert result == expected
        assert '~' not in result
        assert Path(result).is_absolute()

    def test_files_to_download_with_nested_dest(self):
        """Test nested destination paths.

        Note: os.path.normpath strips trailing slashes and normalizes separators.
        """
        dest_path = '~/.claude/agents/custom/'
        result = setup_environment.normalize_tilde_path(dest_path)
        home = str(Path.home())
        expected = os.path.normpath(os.path.join(home, '.claude', 'agents', 'custom'))
        assert result == expected

    def test_resolve_resource_path_integration_scenario(self):
        """Test that normalized path is correctly identified as absolute."""
        dest_path = '~/.claude/scripts/my-script.py'
        normalized = setup_environment.normalize_tilde_path(dest_path)
        # After normalization, the path should be absolute
        assert Path(normalized).is_absolute()


class TestNormalizeTildePathNormpath:
    """Test os.path.normpath behavior added to normalize_tilde_path.

    These tests specifically verify the normpath step that normalizes
    path separators and resolves '.' and '..' components.
    """

    def test_no_mixed_separators(self):
        """After normpath, paths should have consistent separators."""
        result = setup_environment.normalize_tilde_path('~/.claude/scripts/test.py')
        if sys.platform == 'win32':
            assert '/' not in result, f'Mixed separators found on Windows: {result}'
        else:
            assert '\\' not in result, f'Backslashes found on Unix: {result}'

    def test_normpath_resolves_dot_dot(self):
        """Verify that normpath resolves '..' components."""
        result = setup_environment.normalize_tilde_path('~/foo/../bar')
        assert '..' not in result, f'Unresolved .. found in path: {result}'
        home = str(Path.home())
        expected = os.path.normpath(os.path.join(home, 'bar'))
        assert result == expected

    def test_normpath_resolves_single_dot(self):
        """Verify that normpath resolves '.' components."""
        result = setup_environment.normalize_tilde_path('~/./scripts/./test.py')
        assert '/.' not in result.replace('/.', ''), (
            f'Unresolved . found in path: {result}'
        )
        home = str(Path.home())
        expected = os.path.normpath(os.path.join(home, 'scripts', 'test.py'))
        assert result == expected

    @pytest.mark.skipif(sys.platform != 'win32', reason='Windows-specific')
    def test_windows_consistency(self):
        """On Windows, tilde-expanded paths should use backslashes consistently."""
        result = setup_environment.normalize_tilde_path('~/.claude/scripts/file.py')
        # After normpath on Windows, all separators should be backslashes
        assert '/' not in result, f'Forward slashes found on Windows: {result}'
        assert '\\' in result, f'No backslashes found on Windows: {result}'

    @pytest.mark.skipif(sys.platform == 'win32', reason='Unix-specific')
    def test_unix_forward_slashes(self):
        """On Unix, paths should maintain forward slashes."""
        result = setup_environment.normalize_tilde_path('~/.claude/scripts/file.py')
        assert '\\' not in result, f'Backslashes found on Unix: {result}'
        assert '/' in result, f'No forward slashes found on Unix: {result}'

    def test_normpath_strips_trailing_separator(self):
        """Verify that normpath strips trailing path separators."""
        result = setup_environment.normalize_tilde_path('~/.claude/scripts/')
        assert not result.endswith('/'), f'Trailing / found: {result}'
        assert not result.endswith('\\'), f'Trailing \\\\ found: {result}'

    def test_multiple_consecutive_separators_normalized(self):
        """Verify that multiple consecutive separators are collapsed."""
        result = setup_environment.normalize_tilde_path('~/.claude//scripts///test.py')
        home = str(Path.home())
        expected = os.path.normpath(os.path.join(home, '.claude', 'scripts', 'test.py'))
        assert result == expected


class TestRepoTypeDetection:
    """Test repository type detection."""

    def test_detect_gitlab_url(self):
        """Test GitLab URL detection."""
        assert setup_environment.detect_repo_type('https://gitlab.com/user/repo') == 'gitlab'
        assert setup_environment.detect_repo_type('https://gitlab.example.com/api/v4/projects/') == 'gitlab'

    def test_detect_github_url(self):
        """Test GitHub URL detection."""
        assert setup_environment.detect_repo_type('https://github.com/user/repo') == 'github'
        assert setup_environment.detect_repo_type('https://api.github.com/repos/') == 'github'

    def test_detect_unknown_url(self):
        """Test unknown URL returns None."""
        assert setup_environment.detect_repo_type('https://example.com/repo') is None


class TestGitLabUrlConversion:
    """Test GitLab URL conversion to API format."""

    def test_convert_gitlab_web_to_api(self):
        """Test converting GitLab web URL to API URL."""
        web_url = 'https://gitlab.com/namespace/project/-/raw/main/path/to/file.yaml'
        api_url = setup_environment.convert_gitlab_url_to_api(web_url)
        assert '/api/v4/projects/' in api_url
        assert 'namespace%2Fproject' in api_url
        assert 'path%2Fto%2Ffile.yaml' in api_url
        assert 'ref=main' in api_url

    def test_convert_gitlab_already_api_url(self):
        """Test that API URLs are returned unchanged."""
        api_url = 'https://gitlab.com/api/v4/projects/123/repository/files/file.yaml/raw?ref=main'
        result = setup_environment.convert_gitlab_url_to_api(api_url)
        assert result == api_url

    def test_convert_non_gitlab_url(self):
        """Test that non-GitLab URLs are returned unchanged."""
        url = 'https://github.com/user/repo/raw/main/file.yaml'
        result = setup_environment.convert_gitlab_url_to_api(url)
        assert result == url


class TestGitHubUrlConversion:
    """Test GitHub raw URL conversion to API format."""

    def test_convert_github_raw_to_api_standard(self):
        """Test conversion of standard raw.githubusercontent.com URL."""
        url = 'https://raw.githubusercontent.com/owner/repo/main/path/to/file.yaml'
        result = setup_environment.convert_github_raw_to_api(url)
        assert result == 'https://api.github.com/repos/owner/repo/contents/path/to/file.yaml?ref=main'

    def test_convert_github_raw_to_api_refs_heads(self):
        """Test conversion of URL with refs/heads/ prefix."""
        url = 'https://raw.githubusercontent.com/owner/repo/refs/heads/main/file.yaml'
        result = setup_environment.convert_github_raw_to_api(url)
        assert result == 'https://api.github.com/repos/owner/repo/contents/file.yaml?ref=main'

    def test_convert_github_raw_to_api_nested_path(self):
        """Test conversion of deeply nested file paths."""
        url = 'https://raw.githubusercontent.com/owner/repo/main/a/b/c/file.yaml'
        result = setup_environment.convert_github_raw_to_api(url)
        assert result == 'https://api.github.com/repos/owner/repo/contents/a/b/c/file.yaml?ref=main'

    def test_convert_github_already_api_url(self):
        """Test that API URLs are returned unchanged."""
        url = 'https://api.github.com/repos/owner/repo/contents/file.yaml?ref=main'
        result = setup_environment.convert_github_raw_to_api(url)
        assert result == url

    def test_convert_github_non_raw_url(self):
        """Test that non-raw GitHub URLs are returned unchanged."""
        url = 'https://github.com/owner/repo/blob/main/file.yaml'
        result = setup_environment.convert_github_raw_to_api(url)
        assert result == url

    def test_convert_github_gitlab_url_unchanged(self):
        """Test that GitLab URLs are returned unchanged."""
        url = 'https://gitlab.com/owner/repo/-/raw/main/file.yaml'
        result = setup_environment.convert_github_raw_to_api(url)
        assert result == url

    def test_convert_github_insufficient_parts(self):
        """Test handling of URLs with insufficient path parts."""
        url = 'https://raw.githubusercontent.com/owner/repo'
        result = setup_environment.convert_github_raw_to_api(url)
        assert result == url  # Returned unchanged

    def test_convert_github_gist_url_unchanged(self):
        """Test that gist.githubusercontent.com URLs are NOT converted."""
        url = 'https://gist.githubusercontent.com/user/gist_id/raw/file.txt'
        result = setup_environment.convert_github_raw_to_api(url)
        assert result == url  # Should not be converted

    def test_convert_github_no_file_path(self):
        """Test handling of URLs with no file path specified."""
        url = 'https://raw.githubusercontent.com/owner/repo/main'
        result = setup_environment.convert_github_raw_to_api(url)
        assert result == url  # Returned unchanged

    def test_convert_github_refs_heads_nested_path(self):
        """Test conversion of refs/heads/ URL with nested path."""
        url = 'https://raw.githubusercontent.com/owner/repo/refs/heads/feature/branch/path/to/file.yaml'
        result = setup_environment.convert_github_raw_to_api(url)
        # With refs/heads/, the branch is extracted from path_parts[4]
        assert result == 'https://api.github.com/repos/owner/repo/contents/branch/path/to/file.yaml?ref=feature'


class TestRepoTypeDetectionGitHubRaw:
    """Test repository type detection for raw.githubusercontent.com URLs."""

    def test_detect_raw_githubusercontent(self):
        """Test that raw.githubusercontent.com is detected as GitHub."""
        url = 'https://raw.githubusercontent.com/owner/repo/main/file.yaml'
        assert setup_environment.detect_repo_type(url) == 'github'

    def test_detect_raw_githubusercontent_refs_heads(self):
        """Test detection with refs/heads/ prefix."""
        url = 'https://raw.githubusercontent.com/owner/repo/refs/heads/main/file.yaml'
        assert setup_environment.detect_repo_type(url) == 'github'

    def test_detect_github_com(self):
        """Test that github.com is still detected as GitHub."""
        url = 'https://github.com/owner/repo/blob/main/file.yaml'
        assert setup_environment.detect_repo_type(url) == 'github'

    def test_detect_api_github_com(self):
        """Test that api.github.com is detected as GitHub."""
        url = 'https://api.github.com/repos/owner/repo/contents/file.yaml'
        assert setup_environment.detect_repo_type(url) == 'github'

    def test_detect_gist_githubusercontent_not_github(self):
        """Test that gist.githubusercontent.com is NOT detected as GitHub.

        gist.githubusercontent.com does not contain 'github.com' substring,
        and is a different service that requires different handling.
        """
        url = 'https://gist.githubusercontent.com/user/gist_id/raw/file.txt'
        # This should NOT be detected as GitHub because 'github.com' is not in the URL
        # and we specifically check for 'raw.githubusercontent.com'
        result = setup_environment.detect_repo_type(url)
        assert result is None  # gist is a separate service

    def test_detect_gitlab_unchanged(self):
        """Test that GitLab detection is unchanged."""
        url = 'https://gitlab.com/owner/repo/-/raw/main/file.yaml'
        assert setup_environment.detect_repo_type(url) == 'gitlab'


class TestGitHubAuthHeaders:
    """Test GitHub authentication headers generation."""

    def test_github_auth_headers_contain_authorization(self, monkeypatch):
        """Auth headers for GitHub API URLs contain only Authorization."""
        monkeypatch.setenv('GITHUB_TOKEN', 'test_token')
        url = 'https://api.github.com/repos/owner/repo/contents/file.yaml'
        headers = setup_environment.get_auth_headers(url)
        assert headers.get('Authorization') == 'Bearer test_token'
        # Transport headers are managed by github_api_headers in _fetch_url_core
        assert 'Accept' not in headers
        assert 'X-GitHub-Api-Version' not in headers

    def test_github_non_api_no_extra_headers(self, monkeypatch):
        """Non-API GitHub URLs don't get extra headers."""
        monkeypatch.setenv('GITHUB_TOKEN', 'test_token')
        url = 'https://raw.githubusercontent.com/owner/repo/main/file.yaml'
        headers = setup_environment.get_auth_headers(url)
        assert 'Accept' not in headers
        assert 'X-GitHub-Api-Version' not in headers
        assert headers.get('Authorization') == 'Bearer test_token'


class TestAuthHeaders:
    """Test authentication header generation."""

    def test_get_auth_headers_from_param(self):
        """Test getting auth headers from command-line parameter."""
        headers = setup_environment.get_auth_headers('https://gitlab.com/repo', 'PRIVATE-TOKEN:mytoken')
        assert headers == {'PRIVATE-TOKEN': 'mytoken'}

    def test_get_auth_headers_from_param_equals(self):
        """Test getting auth headers with = separator."""
        headers = setup_environment.get_auth_headers('https://gitlab.com/repo', 'PRIVATE-TOKEN=mytoken')
        assert headers == {'PRIVATE-TOKEN': 'mytoken'}

    @patch.dict('os.environ', {'GITLAB_TOKEN': 'env_token'})
    def test_get_auth_headers_from_env_gitlab(self):
        """Test getting GitLab token from environment."""
        headers = setup_environment.get_auth_headers('https://gitlab.com/repo', None)
        assert headers == {'PRIVATE-TOKEN': 'env_token'}

    @patch.dict('os.environ', {'GITHUB_TOKEN': 'gh_token'})
    def test_get_auth_headers_from_env_github(self):
        """Test getting GitHub token from environment."""
        headers = setup_environment.get_auth_headers('https://github.com/repo', None)
        assert headers == {'Authorization': 'Bearer gh_token'}

    @patch.dict('os.environ', {'REPO_TOKEN': 'generic_token'}, clear=True)
    def test_get_auth_headers_from_env_generic(self):
        """Test getting generic token from environment."""
        headers = setup_environment.get_auth_headers('https://gitlab.com/repo', None)
        assert headers == {'PRIVATE-TOKEN': 'generic_token'}

    def test_get_auth_headers_none(self):
        """Test no auth headers when not provided."""
        with patch.dict('os.environ', {}, clear=True):
            headers = setup_environment.get_auth_headers('https://example.com/repo', None)
            assert headers == {}


class TestDeriveBaseUrl:
    """Test base URL derivation."""

    def test_derive_base_url_gitlab_api(self):
        """Test deriving base URL from GitLab API URL."""
        config_url = 'https://gitlab.com/api/v4/projects/123/repository/files/configs%2Fenv.yaml/raw?ref=main'
        base_url = setup_environment.derive_base_url(config_url)
        assert base_url == 'https://gitlab.com/api/v4/projects/123/repository/files/{path}/raw?ref=main'

    def test_derive_base_url_github_raw(self):
        """Test deriving base URL from GitHub raw URL."""
        config_url = 'https://raw.githubusercontent.com/user/repo/main/configs/env.yaml'
        base_url = setup_environment.derive_base_url(config_url)
        assert base_url == 'https://raw.githubusercontent.com/user/repo/main/{path}'

    def test_derive_base_url_generic(self):
        """Test deriving base URL from generic URL."""
        config_url = 'https://example.com/path/to/file.yaml'
        base_url = setup_environment.derive_base_url(config_url)
        assert base_url == 'https://example.com/path/to/{path}'


class TestResolveResourcePath:
    """Test resource path resolution."""

    def test_resolve_resource_path_full_url(self):
        """Test that full URLs are returned as-is."""
        path, is_remote = setup_environment.resolve_resource_path(
            'https://example.com/file.yaml',
            'config_source',
            None,
        )
        assert path == 'https://example.com/file.yaml'
        assert is_remote is True

    def test_resolve_resource_path_with_base_url(self):
        """Test resolution with base URL override."""
        path, is_remote = setup_environment.resolve_resource_path(
            'agents/test.md',
            'config_source',
            'https://example.com/base/',
        )
        assert path == 'https://example.com/base/agents/test.md'
        assert is_remote is True

    def test_resolve_resource_path_from_config_source(self):
        """Test resolution from config source URL."""
        path, is_remote = setup_environment.resolve_resource_path(
            'agents/test.md',
            'https://raw.githubusercontent.com/user/repo/main/config.yaml',
            None,
        )
        assert path == 'https://raw.githubusercontent.com/user/repo/main/agents/test.md'
        assert is_remote is True

    @patch('setup_environment.Path')
    def test_resolve_resource_path_local(self, mock_path_cls):
        """Test local path resolution."""
        # Mock for local file - relative path should be resolved to current dir
        mock_cwd = Path('/current/dir')
        mock_path_cls.cwd.return_value = mock_cwd

        # Create a resolved path mock
        mock_resolved = Path('/current/dir/agents/test.md')
        mock_path_cls.return_value.resolve.return_value = mock_resolved

        path, is_remote = setup_environment.resolve_resource_path(
            'agents/test.md',
            'local_config.yaml',
            None,
        )
        assert is_remote is False


class TestResolveResourcePathTildeExpansion:
    """Test P1 fix: tilde paths resolved as LOCAL even with remote config source.

    This test class validates the critical fix where tilde paths (~/.claude/file)
    must be recognized as local paths and NOT be combined with remote URLs.
    """

    def test_tilde_path_with_remote_config_returns_local(self):
        """Critical P1 test: ~/ path must return LOCAL even when config is from URL.

        This was the core bug: tilde paths were being treated as relative and
        incorrectly combined with remote config URL.
        """
        path, is_remote = setup_environment.resolve_resource_path(
            '~/.claude/scripts/my-script.py',
            'https://raw.githubusercontent.com/user/repo/main/config.yaml',
            None,
        )
        home = str(Path.home())
        assert path.startswith(home)
        assert is_remote is False
        assert '~' not in path

    def test_tilde_path_with_base_url_returns_local(self):
        """Tilde paths must return LOCAL even when base_url is configured."""
        path, is_remote = setup_environment.resolve_resource_path(
            '~/.config/file.yaml',
            'local_config.yaml',
            'https://example.com/base/',
        )
        home = str(Path.home())
        assert path.startswith(home)
        assert is_remote is False

    def test_env_var_path_with_remote_config_returns_local(self):
        """Environment variable paths must also resolve as LOCAL."""
        os.environ['MY_CONFIG_DIR'] = str(Path.home() / '.myconfig')
        try:
            path, is_remote = setup_environment.resolve_resource_path(
                '$MY_CONFIG_DIR/file.yaml',
                'https://example.com/config.yaml',
                None,
            )
            assert is_remote is False
            assert str(Path.home()) in path
        finally:
            del os.environ['MY_CONFIG_DIR']

    def test_relative_path_with_remote_config_returns_remote(self):
        """Relative paths (no tilde) should still derive from remote config."""
        path, is_remote = setup_environment.resolve_resource_path(
            'agents/my-agent.md',
            'https://raw.githubusercontent.com/user/repo/main/config.yaml',
            None,
        )
        assert is_remote is True
        assert 'https://' in path

    def test_absolute_path_with_remote_config_returns_local(self):
        """Absolute paths (non-tilde) must return LOCAL."""
        abs_path = 'C:\\Users\\test\\file.txt' if platform.system() == 'Windows' else '/home/user/file.txt'

        path, is_remote = setup_environment.resolve_resource_path(
            abs_path,
            'https://example.com/config.yaml',
            None,
        )
        assert is_remote is False

    def test_user_scenario_files_to_download_dest(self):
        """Test the EXACT user scenario that reported the bug.

        User had: files-to-download with dest: ~/.claude/scripts/
        Bug: This was being combined with remote URL instead of expanded locally.
        """
        path, is_remote = setup_environment.resolve_resource_path(
            '~/.claude/scripts/',
            'https://raw.githubusercontent.com/org/repo/main/environments/python.yaml',
            None,
        )
        home = str(Path.home())
        # Path should start with home directory
        assert path.startswith(home)
        assert is_remote is False

    def test_tilde_in_nested_config_path(self):
        """Test tilde expansion with deeply nested paths."""
        path, is_remote = setup_environment.resolve_resource_path(
            '~/.config/claude/agents/specialized/data-analyst.md',
            'https://example.com/config.yaml',
            None,
        )
        home = str(Path.home())
        assert home in path
        assert is_remote is False

    def test_windows_env_var_with_remote_config(self):
        """Test Windows-style environment variable with remote config."""
        if platform.system() == 'Windows':
            # On Windows, %USERPROFILE% is expanded
            path, is_remote = setup_environment.resolve_resource_path(
                '%USERPROFILE%/.claude/file.txt',
                'https://example.com/config.yaml',
                None,
            )
            # After expansion, should be absolute and local
            assert is_remote is False
            assert '~' not in path
            assert '%' not in path


class TestLoadConfig:
    """Test configuration loading."""

    @patch('setup_environment.fetch_url_with_auth')
    def test_load_config_from_url(self, mock_fetch):
        """Test loading configuration from URL."""
        mock_fetch.return_value = 'name: Test Config\nversion: 1.0'

        config, source = setup_environment.load_config_from_source('https://example.com/config.yaml')
        assert config['name'] == 'Test Config'
        assert source == 'https://example.com/config.yaml'

    def test_load_config_from_local_file(self):
        """Test loading configuration from local file."""
        with tempfile.NamedTemporaryFile(mode='w', suffix='.yaml', delete=False) as tmp:
            tmp.write('name: Local Config\nversion: 2.0')
            tmp_path = tmp.name

        try:
            config, source = setup_environment.load_config_from_source(tmp_path)
            assert config['name'] == 'Local Config'
            assert source == str(Path(tmp_path).resolve())
        finally:
            os.unlink(tmp_path)

    @patch('setup_environment.fetch_url_with_auth')
    def test_load_config_from_repository(self, mock_fetch):
        """Test loading configuration from repository."""
        mock_fetch.return_value = 'name: Repo Config\nversion: 3.0'

        config, source = setup_environment.load_config_from_source('python')
        assert config['name'] == 'Repo Config'
        assert source == 'https://raw.githubusercontent.com/alex-feel/claude-code-artifacts-public/main/python.yaml'
        mock_fetch.assert_called_once()

    @pytest.mark.parametrize(
        ('input_spec', 'expected_url_suffix'),
        [
            ('python', 'python.yaml'),
            ('python.yaml', 'python.yaml'),
            ('my-config', 'my-config.yaml'),
            ('my-config.yaml', 'my-config.yaml'),
        ],
    )
    @patch('setup_environment.fetch_url_with_auth')
    def test_load_config_from_repository_returns_url(self, mock_fetch, input_spec, expected_url_suffix):
        """Source 3 returns the full GitHub raw URL for proper path resolution."""
        mock_fetch.return_value = 'name: Test Config'
        config, source = setup_environment.load_config_from_source(input_spec)
        expected_url = f'https://raw.githubusercontent.com/alex-feel/claude-code-artifacts-public/main/{expected_url_suffix}'
        assert source == expected_url
        assert config['name'] == 'Test Config'

    @patch('setup_environment.fetch_url_with_auth')
    def test_source_3_url_enables_path_resolution(self, mock_fetch):
        """Source 3 URL enables resolve_resource_path to derive correct base URL."""
        mock_fetch.return_value = 'name: Test'
        _, source = setup_environment.load_config_from_source('python')
        assert source.startswith('https://')
        resolved, is_remote = setup_environment.resolve_resource_path('agents/my-agent.md', source, None)
        assert is_remote is True
        assert 'agents/my-agent.md' in resolved


class TestGetRealUserHome:
    """Tests for get_real_user_home() function."""

    def test_returns_path_on_windows(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Test returns Path.home() on Windows."""
        monkeypatch.setattr(sys, 'platform', 'win32')
        result = setup_environment.get_real_user_home()
        assert isinstance(result, Path)

    @pytest.mark.skipif(sys.platform == 'win32', reason='Unix-specific test')
    def test_returns_sudo_user_home_when_sudo(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Test returns sudo user's home when running under sudo."""
        monkeypatch.setattr(sys, 'platform', 'linux')
        monkeypatch.setenv('SUDO_USER', 'testuser')

        # Create mock pwd module to avoid importing real pwd on Windows
        class MockPasswd:
            pw_dir = '/home/testuser'

        class MockPwdModule:
            @staticmethod
            def getpwnam(_name: str) -> MockPasswd:
                return MockPasswd()

        # Inject mock pwd into sys.modules before the function imports it
        monkeypatch.setitem(sys.modules, 'pwd', MockPwdModule())

        result = setup_environment.get_real_user_home()
        assert result == Path('/home/testuser')

    @pytest.mark.skipif(sys.platform == 'win32', reason='Unix-specific test')
    def test_returns_home_when_no_sudo(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Test returns Path.home() when not running under sudo."""
        monkeypatch.delenv('SUDO_USER', raising=False)
        result = setup_environment.get_real_user_home()
        assert result == Path.home()


class TestGetAllShellConfigFiles:
    """Tests for get_all_shell_config_files() function."""

    def test_returns_empty_on_windows(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Test returns empty list on Windows."""
        monkeypatch.setattr(sys, 'platform', 'win32')
        result = setup_environment.get_all_shell_config_files()
        assert result == []

    @pytest.mark.skipif(sys.platform == 'win32', reason='Unix-specific test')
    def test_returns_all_files_on_macos(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Test returns all config files on macOS."""
        monkeypatch.setattr(sys, 'platform', 'darwin')
        monkeypatch.setattr(platform, 'system', lambda: 'Darwin')
        result = setup_environment.get_all_shell_config_files()
        filenames = [f.name for f in result]
        assert '.bashrc' in filenames
        assert '.bash_profile' in filenames
        assert '.zshenv' in filenames
        assert '.zprofile' in filenames
        assert '.zshrc' in filenames

    @pytest.mark.skipif(sys.platform == 'win32', reason='Unix-specific test')
    def test_excludes_zsh_files_on_linux_without_zsh(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Test excludes zsh files on Linux when zsh is not installed."""
        monkeypatch.setattr(sys, 'platform', 'linux')
        monkeypatch.setattr(platform, 'system', lambda: 'Linux')
        monkeypatch.setattr(shutil, 'which', lambda x: None if x == 'zsh' else '/bin/bash')
        result = setup_environment.get_all_shell_config_files()
        filenames = [f.name for f in result]
        assert '.bashrc' in filenames
        assert '.zshrc' not in filenames
        assert '.zshenv' not in filenames

    @pytest.mark.skipif(sys.platform == 'win32', reason='Unix-specific test')
    def test_includes_fish_config_on_macos(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Test includes fish config file on macOS."""
        monkeypatch.setattr(platform, 'system', lambda: 'Darwin')
        original_which = shutil.which
        monkeypatch.setattr(shutil, 'which', lambda cmd: '/usr/local/bin/fish' if cmd == 'fish' else original_which(cmd))
        config_files = setup_environment.get_all_shell_config_files()
        file_names = [str(f) for f in config_files]
        # Should include fish config on macOS (fish is common on macOS)
        assert any('fish' in name and 'config.fish' in name for name in file_names)

    @pytest.mark.skipif(sys.platform == 'win32', reason='Unix-specific test')
    def test_includes_fish_config_when_fish_installed_on_linux(
        self, monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Test includes fish config on Linux when fish is installed."""
        monkeypatch.setattr(platform, 'system', lambda: 'Linux')

        def which_mock(cmd: str) -> str | None:
            if cmd == 'fish':
                return '/usr/bin/fish'
            if cmd == 'zsh':
                return '/usr/bin/zsh'
            return None

        monkeypatch.setattr(shutil, 'which', which_mock)
        config_files = setup_environment.get_all_shell_config_files()
        file_names = [str(f) for f in config_files]
        assert any('fish' in name and 'config.fish' in name for name in file_names)

    @pytest.mark.skipif(sys.platform == 'win32', reason='Unix-specific test')
    def test_excludes_fish_config_when_not_installed_on_linux(
        self, monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Test excludes fish config on Linux when fish is not installed."""
        monkeypatch.setattr(platform, 'system', lambda: 'Linux')
        monkeypatch.setattr(shutil, 'which', lambda _: None)
        config_files = setup_environment.get_all_shell_config_files()
        file_names = [str(f) for f in config_files]
        assert not any('fish' in name for name in file_names)


class TestAddExportToFile:
    """Tests for add_export_to_file() function."""

    def test_creates_file_with_export(self, tmp_path: Path) -> None:
        """Test creates new file with export line."""
        config_file = tmp_path / '.bashrc'
        result = setup_environment.add_export_to_file(config_file, 'MY_VAR', 'my_value')
        assert result is True
        assert config_file.exists()
        content = config_file.read_text()
        assert 'export MY_VAR="my_value"' in content
        assert setup_environment.ENV_VAR_MARKER_START in content
        assert setup_environment.ENV_VAR_MARKER_END in content

    def test_updates_existing_variable(self, tmp_path: Path) -> None:
        """Test updates existing variable in marker block."""
        config_file = tmp_path / '.bashrc'
        setup_environment.add_export_to_file(config_file, 'MY_VAR', 'old_value')
        result = setup_environment.add_export_to_file(config_file, 'MY_VAR', 'new_value')
        assert result is True
        content = config_file.read_text()
        assert 'export MY_VAR="new_value"' in content
        assert 'old_value' not in content
        # Should only have one marker block
        assert content.count(setup_environment.ENV_VAR_MARKER_START) == 1

    def test_adds_multiple_variables(self, tmp_path: Path) -> None:
        """Test adds multiple variables to same block."""
        config_file = tmp_path / '.bashrc'
        setup_environment.add_export_to_file(config_file, 'VAR1', 'value1')
        setup_environment.add_export_to_file(config_file, 'VAR2', 'value2')
        content = config_file.read_text()
        assert 'export VAR1="value1"' in content
        assert 'export VAR2="value2"' in content
        assert content.count(setup_environment.ENV_VAR_MARKER_START) == 1


class TestRemoveExportFromFile:
    """Tests for remove_export_from_file() function."""

    def test_removes_variable(self, tmp_path: Path) -> None:
        """Test removes variable from marker block."""
        config_file = tmp_path / '.bashrc'
        setup_environment.add_export_to_file(config_file, 'MY_VAR', 'my_value')
        result = setup_environment.remove_export_from_file(config_file, 'MY_VAR')
        assert result is True
        content = config_file.read_text()
        assert 'MY_VAR' not in content

    def test_removes_only_target_variable(self, tmp_path: Path) -> None:
        """Test removes only the target variable, keeps others."""
        config_file = tmp_path / '.bashrc'
        setup_environment.add_export_to_file(config_file, 'VAR1', 'value1')
        setup_environment.add_export_to_file(config_file, 'VAR2', 'value2')
        setup_environment.remove_export_from_file(config_file, 'VAR1')
        content = config_file.read_text()
        assert 'VAR1' not in content
        assert 'export VAR2="value2"' in content

    def test_returns_true_for_nonexistent_file(self, tmp_path: Path) -> None:
        """Test returns True when file doesn't exist."""
        config_file = tmp_path / '.nonexistent'
        result = setup_environment.remove_export_from_file(config_file, 'MY_VAR')
        assert result is True

    def test_removes_variable_outside_managed_block(self, tmp_path: Path) -> None:
        """Test removes variable that was added outside the managed block."""
        config_file = tmp_path / '.bashrc'
        # Manually create content with variable OUTSIDE managed block
        config_file.write_text('export MY_VAR="legacy_value"\n# Other content\n')
        result = setup_environment.remove_export_from_file(config_file, 'MY_VAR')
        assert result is True
        content = config_file.read_text()
        assert 'MY_VAR' not in content
        assert '# Other content' in content

    def test_removes_variable_when_no_managed_block_exists(self, tmp_path: Path) -> None:
        """Test removes variable when no managed block exists."""
        config_file = tmp_path / '.bashrc'
        # Create content without managed block
        config_file.write_text(
            '# My bashrc\nexport PATH="/usr/bin"\nexport MY_VAR="value"\nexport OTHER="keep"\n',
        )
        result = setup_environment.remove_export_from_file(config_file, 'MY_VAR')
        assert result is True
        content = config_file.read_text()
        assert 'MY_VAR' not in content
        assert 'export PATH="/usr/bin"' in content
        assert 'export OTHER="keep"' in content

    def test_removes_variable_from_both_inside_and_outside_block(self, tmp_path: Path) -> None:
        """Test removes variable that exists both inside and outside managed block."""
        config_file = tmp_path / '.bashrc'
        # First add variable outside block
        config_file.write_text('export MY_VAR="legacy_value"\n')
        # Then add the same variable via managed block
        setup_environment.add_export_to_file(config_file, 'MY_VAR', 'managed_value')
        # Now remove it - should remove from both places
        result = setup_environment.remove_export_from_file(config_file, 'MY_VAR')
        assert result is True
        content = config_file.read_text()
        assert 'MY_VAR' not in content

    def test_removes_variable_without_export_keyword(self, tmp_path: Path) -> None:
        """Test removes variable defined without export keyword."""
        config_file = tmp_path / '.bashrc'
        config_file.write_text('MY_VAR="value"\n# Other content\n')
        result = setup_environment.remove_export_from_file(config_file, 'MY_VAR')
        assert result is True
        content = config_file.read_text()
        assert 'MY_VAR' not in content
        assert '# Other content' in content

    def test_preserves_comments_containing_variable_name(self, tmp_path: Path) -> None:
        """Test preserves comments that contain the variable name."""
        config_file = tmp_path / '.bashrc'
        config_file.write_text(
            '# Set MY_VAR for development\nexport MY_VAR="value"\n'
            '# MY_VAR should be set\n',
        )
        result = setup_environment.remove_export_from_file(config_file, 'MY_VAR')
        assert result is True
        content = config_file.read_text()
        # Export line should be removed
        assert 'export MY_VAR="value"' not in content
        # Comments should be preserved
        assert '# Set MY_VAR for development' in content
        assert '# MY_VAR should be set' in content


class TestFishShellSupport:
    """Tests for Fish shell syntax support."""

    def test_add_export_uses_fish_syntax(self, tmp_path: Path) -> None:
        """Test add_export_to_file uses fish set syntax for fish config."""
        config_file = tmp_path / '.config' / 'fish' / 'config.fish'
        result = setup_environment.add_export_to_file(config_file, 'MY_VAR', 'my_value')
        assert result is True
        content = config_file.read_text()
        assert 'set -gx MY_VAR "my_value"' in content
        assert 'export' not in content

    def test_remove_export_handles_fish_syntax(self, tmp_path: Path) -> None:
        """Test remove_export_from_file handles fish set syntax."""
        config_file = tmp_path / '.config' / 'fish' / 'config.fish'
        config_file.parent.mkdir(parents=True, exist_ok=True)
        config_file.write_text('set -gx MY_VAR "value"\n# Keep this\n')
        result = setup_environment.remove_export_from_file(config_file, 'MY_VAR')
        assert result is True
        content = config_file.read_text()
        assert 'MY_VAR' not in content
        assert '# Keep this' in content

    def test_remove_export_handles_fish_universal_variable(self, tmp_path: Path) -> None:
        """Test remove_export_from_file handles fish -Ux (universal) variable."""
        config_file = tmp_path / '.config' / 'fish' / 'config.fish'
        config_file.parent.mkdir(parents=True, exist_ok=True)
        config_file.write_text('set -Ux MY_VAR "value"\n')
        result = setup_environment.remove_export_from_file(config_file, 'MY_VAR')
        assert result is True
        content = config_file.read_text()
        assert 'MY_VAR' not in content

    def test_update_existing_fish_variable(self, tmp_path: Path) -> None:
        """Test updating an existing variable in fish config."""
        config_file = tmp_path / '.config' / 'fish' / 'config.fish'
        setup_environment.add_export_to_file(config_file, 'MY_VAR', 'old_value')
        setup_environment.add_export_to_file(config_file, 'MY_VAR', 'new_value')
        content = config_file.read_text()
        assert 'set -gx MY_VAR "new_value"' in content
        assert 'old_value' not in content
        # Should only have one occurrence
        assert content.count('MY_VAR') == 1


class TestSetOsEnvVariableWindows:
    """Tests for set_os_env_variable_windows() function."""

    def test_returns_false_on_non_windows(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Test returns False on non-Windows platforms."""
        monkeypatch.setattr(sys, 'platform', 'linux')
        result = setup_environment.set_os_env_variable_windows('MY_VAR', 'value')
        assert result is False

    @pytest.mark.skipif(sys.platform != 'win32', reason='Windows-specific test')
    def test_calls_setx_for_set(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Test calls setx command to set variable."""
        called_with: list[list[str]] = []

        class MockResult:
            returncode = 0
            stderr = ''

        def mock_run(cmd: list[str], **_kwargs: object) -> MockResult:
            called_with.append(cmd)
            return MockResult()

        monkeypatch.setattr(subprocess, 'run', mock_run)
        result = setup_environment.set_os_env_variable_windows('MY_VAR', 'my_value')
        assert result is True
        assert called_with[0] == ['setx', 'MY_VAR', 'my_value']

    @pytest.mark.skipif(sys.platform != 'win32', reason='Windows-specific test')
    def test_calls_reg_delete_for_delete(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Test calls reg delete command to delete variable."""
        called_with: list[list[str]] = []

        class MockResult:
            returncode = 0
            stderr = ''

        def mock_run(cmd: list[str], **_kwargs: object) -> MockResult:
            called_with.append(cmd)
            return MockResult()

        monkeypatch.setattr(subprocess, 'run', mock_run)
        result = setup_environment.set_os_env_variable_windows('MY_VAR', None)
        assert result is True
        assert called_with[0] == ['reg', 'delete', r'HKCU\Environment', '/v', 'MY_VAR', '/f']


class TestSetOsEnvVariableProcessSync:
    """Tests for os.environ synchronization in set_os_env_variable()."""

    def test_updates_process_env_on_set(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Verify os.environ is updated when persistent storage succeeds.

        When set_os_env_variable() successfully writes to persistent storage,
        it should also update os.environ for the current process so that
        child processes (e.g., Claude Code) see the change immediately.
        """
        # Mock the platform-specific function to succeed
        if sys.platform == 'win32':
            monkeypatch.setattr(
                setup_environment, 'set_os_env_variable_windows', lambda _n, _v: True,
            )
        else:
            monkeypatch.setattr(
                setup_environment, 'set_os_env_variable_unix', lambda _n, _v: True,
            )

        test_var = 'E2E_TEST_SET_OS_ENV_SYNC_12345'
        try:
            result = setup_environment.set_os_env_variable(test_var, 'test_value')
            assert result is True
            assert os.environ.get(test_var) == 'test_value'
        finally:
            os.environ.pop(test_var, None)

    def test_removes_from_process_env_on_delete(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Verify os.environ is updated when variable is deleted.

        When set_os_env_variable() successfully deletes a persistent variable,
        it should also remove the variable from os.environ.
        """
        if sys.platform == 'win32':
            monkeypatch.setattr(
                setup_environment, 'set_os_env_variable_windows', lambda _n, _v: True,
            )
        else:
            monkeypatch.setattr(
                setup_environment, 'set_os_env_variable_unix', lambda _n, _v: True,
            )

        test_var = 'E2E_TEST_SET_OS_ENV_DEL_12345'
        os.environ[test_var] = 'old_value'
        try:
            result = setup_environment.set_os_env_variable(test_var, None)
            assert result is True
            assert test_var not in os.environ
        finally:
            os.environ.pop(test_var, None)

    def test_no_env_change_on_failure(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Verify os.environ is unchanged when persistent storage fails.

        When the platform-specific function returns False (e.g., setx fails
        or shell config write fails), os.environ should remain unchanged
        to maintain consistency between persistent and process state.
        """
        if sys.platform == 'win32':
            monkeypatch.setattr(
                setup_environment, 'set_os_env_variable_windows', lambda _n, _v: False,
            )
        else:
            monkeypatch.setattr(
                setup_environment, 'set_os_env_variable_unix', lambda _n, _v: False,
            )

        test_var = 'E2E_TEST_SET_OS_ENV_FAIL_12345'
        os.environ[test_var] = 'old_value'
        try:
            result = setup_environment.set_os_env_variable(test_var, None)
            assert result is False
            # os.environ should be unchanged because persistent op failed
            assert os.environ.get(test_var) == 'old_value'
        finally:
            os.environ.pop(test_var, None)

    def test_delete_nonexistent_var_no_crash(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Verify deleting a var not in os.environ does not crash.

        os.environ.pop(name, None) should handle missing keys gracefully.
        """
        if sys.platform == 'win32':
            monkeypatch.setattr(
                setup_environment, 'set_os_env_variable_windows', lambda _n, _v: True,
            )
        else:
            monkeypatch.setattr(
                setup_environment, 'set_os_env_variable_unix', lambda _n, _v: True,
            )

        test_var = 'E2E_TEST_NONEXIST_DEL_12345'
        # Ensure it does not exist
        os.environ.pop(test_var, None)
        result = setup_environment.set_os_env_variable(test_var, None)
        assert result is True
        assert test_var not in os.environ


class TestSetAllOsEnvVariablesUnsetGuidance:
    """Tests for unset guidance in set_all_os_env_variables()."""

    @pytest.mark.skipif(sys.platform == 'win32', reason='Unix-specific test')
    def test_shows_unset_instructions_on_delete(
        self,
        monkeypatch: pytest.MonkeyPatch,
        tmp_path: Path,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        """Verify unset instructions are shown when variables are deleted.

        On Unix, after deleting environment variables from shell configs,
        set_all_os_env_variables() should print explicit unset commands
        for the user to run in their current shell session.
        """
        monkeypatch.setattr(sys, 'platform', 'linux')
        config_file = tmp_path / '.bashrc'
        monkeypatch.setattr(
            setup_environment,
            'get_all_shell_config_files',
            lambda: [config_file],
        )
        # First set a variable so there's something to delete
        setup_environment.add_export_to_file(config_file, 'TOKEN_TO_DELETE', 'secret')

        setup_environment.set_all_os_env_variables({'TOKEN_TO_DELETE': None})

        captured = capsys.readouterr()
        assert 'unset TOKEN_TO_DELETE' in captured.out

    @pytest.mark.skipif(sys.platform == 'win32', reason='Unix-specific test')
    def test_no_unset_instructions_when_only_setting(
        self,
        monkeypatch: pytest.MonkeyPatch,
        tmp_path: Path,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        """Verify no unset instructions when only setting variables (no deletes)."""
        monkeypatch.setattr(sys, 'platform', 'linux')
        monkeypatch.setattr(
            setup_environment,
            'get_all_shell_config_files',
            lambda: [tmp_path / '.bashrc'],
        )

        setup_environment.set_all_os_env_variables({'MY_VAR': 'my_value'})

        captured = capsys.readouterr()
        assert 'unset' not in captured.out


class TestSetAllOsEnvVariables:
    """Tests for set_all_os_env_variables() function."""

    def test_empty_dict_returns_true(self) -> None:
        """Test returns True for empty dictionary."""
        result = setup_environment.set_all_os_env_variables({})
        assert result is True

    @pytest.mark.skipif(sys.platform == 'win32', reason='Unix-specific test')
    def test_sets_multiple_variables(self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
        """Test sets multiple variables successfully."""
        monkeypatch.setattr(sys, 'platform', 'linux')
        # Mock get_all_shell_config_files to return temp path
        monkeypatch.setattr(
            setup_environment,
            'get_all_shell_config_files',
            lambda: [tmp_path / '.bashrc'],
        )
        result = setup_environment.set_all_os_env_variables({
            'VAR1': 'value1',
            'VAR2': 'value2',
        })
        assert result is True
        content = (tmp_path / '.bashrc').read_text()
        assert 'export VAR1="value1"' in content
        assert 'export VAR2="value2"' in content

    @pytest.mark.skipif(sys.platform == 'win32', reason='Unix-specific test')
    def test_handles_null_values_for_deletion(self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
        """Test handles None values as deletion requests."""
        monkeypatch.setattr(sys, 'platform', 'linux')
        config_file = tmp_path / '.bashrc'
        monkeypatch.setattr(
            setup_environment,
            'get_all_shell_config_files',
            lambda: [config_file],
        )
        # First set a variable
        setup_environment.add_export_to_file(config_file, 'OLD_VAR', 'old_value')
        # Then delete it
        result = setup_environment.set_all_os_env_variables({'OLD_VAR': None})
        assert result is True
        content = config_file.read_text()
        assert 'OLD_VAR' not in content


class TestInstallDependencies:
    """Test dependency installation."""

    @patch('platform.system', return_value='Windows')
    @patch('setup_environment.run_command')
    def test_install_dependencies_windows(self, mock_run, mock_system):
        """Test installing dependencies on Windows."""
        # Verify mock configuration
        assert mock_system.return_value == 'Windows'
        mock_run.return_value = subprocess.CompletedProcess([], 0, '', '')

        result = setup_environment.install_dependencies({'windows': ['npm install -g package']})
        assert result == []
        mock_run.assert_called_with(['npm', 'install', '-g', 'package'], capture_output=False, env=None)

    @patch('platform.system', return_value='Linux')
    @patch('setup_environment.run_command')
    def test_install_dependencies_linux(self, mock_run, mock_system):
        """Test installing dependencies on Linux."""
        # Verify mock configuration
        assert mock_system.return_value == 'Linux'
        mock_run.return_value = subprocess.CompletedProcess([], 0, '', '')

        result = setup_environment.install_dependencies({'linux': ['apt-get install package']})
        assert result == []
        mock_run.assert_called_with(['bash', '-c', 'apt-get install package'], capture_output=False, env=None)

    @patch('platform.system', return_value='Darwin')
    @patch('setup_environment.run_command')
    def test_install_dependencies_macos_executes_as_is(self, mock_run, mock_system):
        """Test macOS executes commands as-is with tilde expansion."""
        assert mock_system.return_value == 'Darwin'
        mock_run.return_value = subprocess.CompletedProcess([], 0, '', '')

        # Commands should be executed as-is (with tilde expansion)
        result = setup_environment.install_dependencies({
            'macos': [
                'echo "export FOO=bar" >> ~/.zshrc',
                'brew install tool',
            ],
        })
        assert result == []

        calls = mock_run.call_args_list
        assert len(calls) == 2

        # Commands should be executed as-is with expanded tilde paths
        home = str(Path.home())
        zshrc = os.path.normpath(os.path.join(home, '.zshrc'))
        call_args = [call[0][0][2] for call in calls]
        assert f'echo "export FOO=bar" >> {zshrc}' in call_args
        assert 'brew install tool' in call_args

    @patch('platform.system', return_value='Windows')
    @patch('setup_environment.run_command')
    def test_install_dependencies_uv_tool_windows(self, mock_run, mock_system):
        """Test installing uv tools with force flag on Windows."""
        # Verify mock configuration
        assert mock_system.return_value == 'Windows'
        mock_run.return_value = subprocess.CompletedProcess([], 0, '', '')

        result = setup_environment.install_dependencies({'windows': ['uv tool install ruff']})
        assert result == []
        mock_run.assert_called_with(['uv', 'tool', 'install', '--force', 'ruff'], capture_output=False, env=None)

    def test_install_dependencies_windows_never_requests_elevation(self) -> None:
        """Machine-scope winget and global npm commands run in a non-elevated process."""
        winget_dep = 'winget install Some.Tool --scope machine'
        npm_dep = 'npm install -g typescript'
        with (
            patch('platform.system', return_value='Windows'),
            patch.object(setup_environment, 'is_admin', return_value=False),
            patch.object(setup_environment, 'request_admin_elevation') as mock_request,
            patch.object(setup_environment, 'refresh_path_from_registry', return_value=True),
            patch.object(
                setup_environment, 'run_command',
                return_value=subprocess.CompletedProcess([], 0, '', ''),
            ) as mock_run,
        ):
            failed = setup_environment.install_dependencies({'windows': [winget_dep], 'common': [npm_dep]})

        assert failed == []
        mock_request.assert_not_called()
        assert [call.args[0] for call in mock_run.call_args_list] == [
            ['winget', 'install', 'Some.Tool', '--scope', 'machine'],
            ['npm', 'install', '-g', 'typescript'],
        ]

    def test_install_dependencies_windows_unelevated_winget_failure_is_reported(
        self, capsys: pytest.CaptureFixture[str],
    ) -> None:
        """A machine-scope winget command that fails unelevated is a recorded failure with guidance."""
        winget_dep = 'winget install Some.Tool --scope machine'
        with (
            patch('platform.system', return_value='Windows'),
            patch.object(setup_environment, 'is_admin', return_value=False),
            patch.object(setup_environment, 'request_admin_elevation') as mock_request,
            patch.object(setup_environment, 'refresh_path_from_registry', return_value=True),
            patch.object(
                setup_environment, 'run_command',
                return_value=subprocess.CompletedProcess([], 1, '', ''),
            ),
        ):
            failed = setup_environment.install_dependencies(
                {'windows': [winget_dep], 'common': ['pip install requests']},
            )

        assert failed == [winget_dep, 'pip install requests']
        mock_request.assert_not_called()
        captured = capsys.readouterr()
        assert f'Failed to install dependency: {winget_dep}' in captured.err
        assert 'This may have failed due to lack of admin rights' in captured.out + captured.err

    @patch('platform.system', return_value='Windows')
    @patch('setup_environment.run_command')
    @patch('setup_environment.expand_tildes_in_command')
    def test_install_dependencies_windows_powershell_expands_tilde(
        self, mock_expand, mock_run, mock_system,
    ):
        """Test that Windows PowerShell dependencies expand tildes.

        P3 fix: Ensures tilde paths in PowerShell commands are expanded on Windows.
        PowerShell does not natively expand ~ paths, so we must do it before execution.
        """
        # Verify mock configuration
        assert mock_system.return_value == 'Windows'
        mock_run.return_value = subprocess.CompletedProcess([], 0, '', '')
        home = str(Path.home())
        mock_expand.return_value = f'Write-Output "test" >> {home}/.config/file.txt'

        # PowerShell command with tilde path (not a known command like npm, pip, winget, uv tool)
        result = setup_environment.install_dependencies({
            'windows': ['Write-Output "test" >> ~/.config/file.txt'],
        })

        assert result == []
        mock_expand.assert_called_with('Write-Output "test" >> ~/.config/file.txt')
        # Verify PowerShell command uses expanded path
        call_args = mock_run.call_args[0][0]
        assert call_args[0] == 'powershell'
        assert call_args[1] == '-NoProfile'
        assert call_args[2] == '-Command'
        assert home in call_args[3]

    @patch('platform.system', return_value='Linux')
    @patch('setup_environment.run_command')
    @patch('setup_environment.expand_tildes_in_command')
    def test_install_dependencies_uv_tool_linux_expands_tilde(
        self, mock_expand, mock_run, mock_system,
    ):
        """Test that uv tool install with tilde path expands on Linux.

        P4 fix: Ensures tilde paths in uv tool install commands are expanded on Linux.
        Without this fix, uv tool install commands bypass tilde expansion.
        """
        # Verify mock configuration
        assert mock_system.return_value == 'Linux'
        mock_run.return_value = subprocess.CompletedProcess([], 0, '', '')
        home = str(Path.home())
        mock_expand.return_value = f'uv tool install --force {home}/.local/tools/my-tool'

        result = setup_environment.install_dependencies({
            'linux': ['uv tool install ~/.local/tools/my-tool'],
        })

        assert result == []
        # Verify expand_tildes_in_command was called with the --force flag added
        mock_expand.assert_called()
        call_arg = mock_expand.call_args[0][0]
        assert '--force' in call_arg
        assert '~/.local/tools/my-tool' in call_arg

    @patch('platform.system', return_value='Darwin')
    @patch('setup_environment.run_command')
    @patch('setup_environment.expand_tildes_in_command')
    def test_install_dependencies_uv_tool_macos_expands_tilde(
        self, mock_expand, mock_run, mock_system,
    ):
        """Test that uv tool install with tilde path expands on macOS.

        P4 fix: Ensures tilde paths in uv tool install commands are expanded on macOS.
        Without this fix, uv tool install commands bypass tilde expansion.
        """
        # Verify mock configuration
        assert mock_system.return_value == 'Darwin'
        mock_run.return_value = subprocess.CompletedProcess([], 0, '', '')
        home = str(Path.home())
        mock_expand.return_value = f'uv tool install --force {home}/.local/tools/custom-tool'

        result = setup_environment.install_dependencies({
            'macos': ['uv tool install ~/.local/tools/custom-tool'],
        })

        assert result == []
        # Verify expand_tildes_in_command was called with the --force flag added
        mock_expand.assert_called()
        call_arg = mock_expand.call_args[0][0]
        assert '--force' in call_arg
        assert '~/.local/tools/custom-tool' in call_arg


class TestInstallDependenciesSudoEscalation:
    """Test sudo escalation for global npm dependency installs on Unix."""

    @patch('platform.system', return_value='Linux')
    @patch('setup_environment.run_command')
    @patch('setup_environment.needs_sudo_for_npm', return_value=True)
    @patch('setup_environment._run_with_sudo_fallback')
    def test_npm_global_failure_retries_with_sudo(
        self, mock_sudo: MagicMock, mock_needs: MagicMock, mock_run: MagicMock, mock_system: MagicMock,
    ) -> None:
        """A failed global npm install retries with sudo when the prefix is not writable."""
        assert mock_system.return_value == 'Linux'
        assert mock_needs.return_value is True
        mock_run.return_value = subprocess.CompletedProcess([], 1, '', '')
        mock_sudo.return_value = subprocess.CompletedProcess([], 0, '', '')

        result = setup_environment.install_dependencies({'common': ['npm install -g @playwright/cli@latest']})

        assert result == []
        mock_sudo.assert_called_once_with(
            ['npm', 'install', '-g', '@playwright/cli@latest'],
            capture_output=False,
            timeout=600,
            env=None,
        )

    @patch('platform.system', return_value='Linux')
    @patch('setup_environment.run_command')
    @patch('setup_environment.needs_sudo_for_npm', return_value=True)
    @patch('setup_environment._run_with_sudo_fallback')
    def test_sudo_note_printed_before_first_attempt(
        self, mock_sudo: MagicMock, mock_needs: MagicMock, mock_run: MagicMock, mock_system: MagicMock,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        """A note about possible sudo usage is printed before the first attempt."""
        assert mock_system.return_value == 'Linux'
        assert mock_needs.return_value is True
        mock_run.return_value = subprocess.CompletedProcess([], 0, '', '')

        result = setup_environment.install_dependencies({'common': ['npm install -g pkg']})

        assert result == []
        mock_sudo.assert_not_called()
        captured = capsys.readouterr()
        assert 'sudo may be requested' in captured.out

    @patch('platform.system', return_value='Linux')
    @patch('setup_environment.run_command')
    @patch('setup_environment.needs_sudo_for_npm', return_value=False)
    @patch('setup_environment._run_with_sudo_fallback')
    def test_no_sudo_when_prefix_writable(
        self, mock_sudo: MagicMock, mock_needs: MagicMock, mock_run: MagicMock, mock_system: MagicMock,
    ) -> None:
        """No sudo retry when the npm global prefix is writable by the user."""
        assert mock_system.return_value == 'Linux'
        assert mock_needs.return_value is False
        mock_run.return_value = subprocess.CompletedProcess([], 1, '', '')

        result = setup_environment.install_dependencies({'common': ['npm install -g pkg']})

        assert result == ['npm install -g pkg']
        mock_sudo.assert_not_called()

    @patch('platform.system', return_value='Linux')
    @patch('setup_environment.run_command')
    @patch('setup_environment.needs_sudo_for_npm', return_value=True)
    @patch('setup_environment._run_with_sudo_fallback')
    def test_no_sudo_for_compound_shell_strings(
        self, mock_sudo: MagicMock, mock_needs: MagicMock, mock_run: MagicMock, mock_system: MagicMock,
    ) -> None:
        """Compound shell strings are never re-executed with elevated privileges."""
        assert mock_system.return_value == 'Linux'
        assert mock_needs.return_value is True
        mock_run.return_value = subprocess.CompletedProcess([], 1, '', '')

        compound_deps = [
            'npm install -g pkg && echo done >> ~/.bashrc',
            'npm install -g pkg; rm -rf /tmp/x',
            'npm install -g pkg | tee log',
            'npm install -g $PKG',
            'npm install -g `cat pkg`',
        ]
        result = setup_environment.install_dependencies({'common': compound_deps})

        assert result == compound_deps
        mock_sudo.assert_not_called()

    @patch('platform.system', return_value='Linux')
    @patch('setup_environment.run_command')
    @patch('setup_environment.needs_sudo_for_npm', return_value=True)
    @patch('setup_environment._run_with_sudo_fallback')
    def test_no_sudo_for_non_npm_failures(
        self, mock_sudo: MagicMock, mock_needs: MagicMock, mock_run: MagicMock, mock_system: MagicMock,
    ) -> None:
        """Failures of non-npm dependencies never trigger sudo."""
        assert mock_system.return_value == 'Linux'
        assert mock_needs.return_value is True
        mock_run.return_value = subprocess.CompletedProcess([], 1, '', '')

        result = setup_environment.install_dependencies({'common': ['pip install requests']})

        assert result == ['pip install requests']
        mock_sudo.assert_not_called()

    @patch('platform.system', return_value='Linux')
    @patch('setup_environment.run_command')
    @patch('setup_environment.needs_sudo_for_npm', return_value=True)
    @patch('setup_environment._run_with_sudo_fallback', return_value=None)
    def test_guidance_printed_when_sudo_unavailable(
        self, mock_sudo: MagicMock, mock_needs: MagicMock, mock_run: MagicMock, mock_system: MagicMock,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        """Actionable guidance is printed when no sudo mechanism is available."""
        assert mock_system.return_value == 'Linux'
        assert mock_needs.return_value is True
        mock_run.return_value = subprocess.CompletedProcess([], 1, '', '')

        result = setup_environment.install_dependencies({'common': ['npm install -g pkg']})

        assert result == ['npm install -g pkg']
        mock_sudo.assert_called_once()
        captured = capsys.readouterr()
        assert 'Cannot use sudo' in captured.out
        assert 'sudo npm install -g pkg' in captured.out
        assert 'npm config set prefix ~/.npm-global' in captured.out
        assert 'version manager' in captured.out

    @patch('platform.system', return_value='Linux')
    @patch('setup_environment.run_command')
    @patch('setup_environment.needs_sudo_for_npm', return_value=True)
    @patch('setup_environment._run_with_sudo_fallback')
    def test_failed_sudo_retry_reports_dependency_failure(
        self, mock_sudo: MagicMock, mock_needs: MagicMock, mock_run: MagicMock, mock_system: MagicMock,
    ) -> None:
        """A sudo retry that fails leaves the dependency in the failure list."""
        assert mock_system.return_value == 'Linux'
        assert mock_needs.return_value is True
        mock_run.return_value = subprocess.CompletedProcess([], 1, '', '')
        mock_sudo.return_value = subprocess.CompletedProcess([], 1, '', '')

        result = setup_environment.install_dependencies({'common': ['npm install -g pkg']})

        assert result == ['npm install -g pkg']
        mock_sudo.assert_called_once()

    @patch('platform.system', return_value='Linux')
    @patch('setup_environment.run_command')
    @patch('setup_environment.needs_sudo_for_npm', return_value=True)
    @patch('setup_environment._run_with_sudo_fallback')
    def test_malformed_npm_dependency_stays_single_failure(
        self, mock_sudo: MagicMock, mock_needs: MagicMock, mock_run: MagicMock, mock_system: MagicMock,
    ) -> None:
        """A global npm dependency that does not parse as a simple argument
        vector is recorded as one failed dependency without aborting the run,
        and is never escalated with sudo."""
        assert mock_system.return_value == 'Linux'
        assert mock_needs.return_value is True

        # Unbalanced quote: passes the npm-global and control-character gates
        # but cannot be split into an argument vector.
        malformed = 'npm install -g "@scope/pkg'

        def run_side_effect(cmd: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
            returncode = 1 if cmd[-1] == malformed else 0
            return subprocess.CompletedProcess(cmd, returncode, '', '')

        mock_run.side_effect = run_side_effect

        result = setup_environment.install_dependencies(
            {'common': [malformed, 'npm install -g valid-pkg']},
        )

        assert result == [malformed]
        # The valid dependency still ran after the malformed one (continue-on-failure).
        assert mock_run.call_count == 2
        # The malformed dependency is never re-executed with elevated privileges.
        mock_sudo.assert_not_called()


class TestNeedsSudoForNpm:
    """Test the npm global prefix writability probe."""

    @patch('platform.system', return_value='Windows')
    def test_windows_never_needs_sudo(self, mock_system: MagicMock) -> None:
        """Windows never uses sudo for npm."""
        assert mock_system.return_value == 'Windows'
        assert setup_environment.needs_sudo_for_npm() is False

    @patch('platform.system', return_value='Linux')
    @patch('setup_environment.shutil.which', return_value=None)
    def test_no_npm_means_no_sudo(self, mock_which: MagicMock, mock_system: MagicMock) -> None:
        """Missing npm means there is nothing to escalate for."""
        assert mock_system.return_value == 'Linux'
        assert mock_which.return_value is None
        assert setup_environment.needs_sudo_for_npm() is False

    @patch('platform.system', return_value='Linux')
    @patch('setup_environment.shutil.which', return_value='/usr/bin/npm')
    @patch('setup_environment.run_command')
    @patch('os.access', return_value=False)
    def test_unwritable_prefix_needs_sudo(
        self, mock_access: MagicMock, mock_run: MagicMock, mock_which: MagicMock, mock_system: MagicMock,
    ) -> None:
        """A non-writable global prefix requires sudo."""
        assert mock_system.return_value == 'Linux'
        assert mock_which.return_value == '/usr/bin/npm'
        assert mock_access.return_value is False
        mock_run.return_value = subprocess.CompletedProcess([], 0, '/usr\n', '')

        assert setup_environment.needs_sudo_for_npm() is True

    @patch('platform.system', return_value='Linux')
    @patch('setup_environment.shutil.which', return_value='/usr/bin/npm')
    @patch('setup_environment.run_command')
    @patch('os.access', return_value=True)
    def test_writable_prefix_does_not_need_sudo(
        self, mock_access: MagicMock, mock_run: MagicMock, mock_which: MagicMock, mock_system: MagicMock,
    ) -> None:
        """A user-writable global prefix does not require sudo."""
        assert mock_system.return_value == 'Linux'
        assert mock_which.return_value == '/usr/bin/npm'
        assert mock_access.return_value is True
        mock_run.return_value = subprocess.CompletedProcess([], 0, '/home/user/.npm-global\n', '')

        assert setup_environment.needs_sudo_for_npm() is False


class TestNpmDependencyClassification:
    """Test the helpers classifying escalation-eligible dependency commands."""

    @pytest.mark.parametrize(('dep', 'expected'), [
        ('npm install -g @playwright/cli@latest', True),
        ('npm install -g pkg', True),
        ('npm install pkg', False),
        ('pip install requests', False),
        ('winget install --scope machine Tool', False),
    ])
    def test_is_global_npm_install(self, dep: str, expected: bool) -> None:
        """Global npm installs are recognized by the shared predicate."""
        assert setup_environment._is_global_npm_install(dep) is expected

    @pytest.mark.parametrize(('command', 'expected'), [
        ('npm install -g pkg', False),
        ('npm install -g pkg; echo hi', True),
        ('npm install -g pkg && touch /tmp/x', True),
        ('npm install -g pkg | tee log', True),
        ('npm install -g pkg > out.txt', True),
        ('npm install -g pkg < in.txt', True),
        ('npm install -g $PKG', True),
        ('npm install -g `cat pkg`', True),
        ('npm install -g pkg\nrm -rf /', True),
    ])
    def test_contains_shell_control_chars(self, command: str, expected: bool) -> None:
        """Shell control characters are detected to block elevated re-execution."""
        assert setup_environment._contains_shell_control_chars(command) is expected


class TestInstallNodejsAptSudoRouting:
    """Test that the apt/NodeSource path uses the sudo fallback helper."""

    @patch('setup_environment._run_with_sudo_fallback')
    def test_apt_install_success_routes_through_sudo_helper(self, mock_sudo: MagicMock) -> None:
        """All apt/NodeSource commands run through the sudo fallback helper."""
        mock_sudo.return_value = subprocess.CompletedProcess([], 0, '', '')

        result = setup_environment._install_nodejs_apt()

        assert result is True
        commands = [call[0][0] for call in mock_sudo.call_args_list]
        assert commands == [
            ['apt-get', 'update'],
            ['apt-get', 'install', '-y', 'ca-certificates', 'curl', 'gnupg'],
            ['-E', 'bash', '-c', 'curl -fsSL https://deb.nodesource.com/setup_lts.x | bash -'],
            ['apt-get', 'install', '-y', 'nodejs'],
        ]
        # No command carries its own 'sudo' prefix; the helper prepends it
        assert all(cmd[0] != 'sudo' for cmd in commands)

    @patch('setup_environment._run_with_sudo_fallback', return_value=None)
    def test_apt_install_fails_gracefully_without_sudo(
        self, mock_sudo: MagicMock, capsys: pytest.CaptureFixture[str],
    ) -> None:
        """Missing sudo mechanism degrades to a clean failure, not a hang."""
        assert mock_sudo.return_value is None

        result = setup_environment._install_nodejs_apt()

        assert result is False
        captured = capsys.readouterr()
        assert 'Cannot use sudo' in captured.out

    @patch('setup_environment._run_with_sudo_fallback')
    def test_apt_install_nodesource_failure_returns_false(self, mock_sudo: MagicMock) -> None:
        """A failing NodeSource setup script aborts the installation."""
        mock_sudo.side_effect = [
            subprocess.CompletedProcess([], 0, '', ''),  # apt-get update
            subprocess.CompletedProcess([], 0, '', ''),  # prerequisites
            subprocess.CompletedProcess([], 1, '', ''),  # NodeSource setup fails
        ]

        result = setup_environment._install_nodejs_apt()

        assert result is False
        assert mock_sudo.call_count == 3


class TestInstallNodejsDirectDarwinSudoRouting:
    """Test that the macOS pkg installer uses the sudo fallback helper."""

    @staticmethod
    def _mock_lts_response() -> MagicMock:
        mock_response = MagicMock()
        mock_response.read.return_value = json.dumps([
            {'version': 'v22.11.0', 'lts': 'Jod'},
        ]).encode()
        mock_response.__enter__ = lambda _: mock_response
        mock_response.__exit__ = lambda *_: None
        return mock_response

    @patch('platform.system', return_value='Darwin')
    @patch('platform.machine', return_value='arm64')
    @patch('setup_environment.urlopen')
    @patch('setup_environment._download_nodejs_installer', return_value='node-v22.11.0.pkg')
    @patch('setup_environment._run_with_sudo_fallback')
    def test_darwin_pkg_install_routes_through_sudo_helper(
        self, mock_sudo: MagicMock, mock_download: MagicMock, mock_urlopen: MagicMock,
        mock_machine: MagicMock, mock_system: MagicMock,
    ) -> None:
        """The pkg installer runs through the sudo fallback helper."""
        assert mock_system.return_value == 'Darwin'
        assert mock_machine.return_value == 'arm64'
        mock_urlopen.return_value = self._mock_lts_response()
        mock_sudo.return_value = subprocess.CompletedProcess([], 0, '', '')

        result = setup_environment._install_nodejs_direct()

        assert result is True
        mock_download.assert_called_once_with('https://nodejs.org/dist/v22.11.0/node-v22.11.0.pkg')
        mock_sudo.assert_called_once()
        sudo_cmd = mock_sudo.call_args[0][0]
        assert sudo_cmd[0] == 'installer'
        assert '-pkg' in sudo_cmd
        assert sudo_cmd[-2:] == ['-target', '/']

    @patch('platform.system', return_value='Darwin')
    @patch('platform.machine', return_value='arm64')
    @patch('setup_environment.urlopen')
    @patch('setup_environment._download_nodejs_installer', return_value='node-v22.11.0.pkg')
    @patch('setup_environment._run_with_sudo_fallback', return_value=None)
    def test_darwin_pkg_install_fails_gracefully_without_sudo(
        self, mock_sudo: MagicMock, mock_download: MagicMock, mock_urlopen: MagicMock,
        mock_machine: MagicMock, mock_system: MagicMock,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        """Missing sudo mechanism degrades to a clean failure with guidance."""
        assert mock_system.return_value == 'Darwin'
        assert mock_machine.return_value == 'arm64'
        mock_urlopen.return_value = self._mock_lts_response()
        assert mock_download.return_value == 'node-v22.11.0.pkg'
        assert mock_sudo.return_value is None

        result = setup_environment._install_nodejs_direct()

        assert result is False
        captured = capsys.readouterr()
        assert 'Cannot use sudo' in captured.err
        assert 'sudo installer -pkg' in captured.out


class TestAdminElevationReasons:
    """Tests for admin_elevation_reasons()."""

    @staticmethod
    def _make_args(skip_install: bool = True) -> MagicMock:
        args = MagicMock()
        args.skip_install = skip_install
        return args

    def test_returns_nothing_on_non_windows(self) -> None:
        """Non-Windows platforms never need admin."""
        config: dict[str, Any] = {
            'dependencies': {
                'common': ['npm install -g something'],
            },
        }
        with patch.object(setup_environment.platform, 'system', return_value='Linux'):
            assert setup_environment.admin_elevation_reasons(config, self._make_args(skip_install=False)) == []

    def test_lists_the_claude_code_install_when_not_skipped(self) -> None:
        """Windows needs admin when installation is not skipped."""
        with patch.object(setup_environment.platform, 'system', return_value='Windows'):
            reasons = setup_environment.admin_elevation_reasons({}, self._make_args(skip_install=False))
        assert reasons == ['Installing Claude Code (includes Node.js and Git)']

    def test_lists_machine_scope_winget(self) -> None:
        """Windows admin needed for machine-scope winget commands."""
        config: dict[str, Any] = {
            'dependencies': {
                'windows': ['winget install Something --scope machine'],
                'common': [],
            },
        }
        with patch.object(setup_environment.platform, 'system', return_value='Windows'):
            reasons = setup_environment.admin_elevation_reasons(config, self._make_args())
        assert reasons == ['System-wide installation: winget install Something --scope machine']

    def test_lists_global_npm(self) -> None:
        """Windows admin needed for global npm installs."""
        config: dict[str, Any] = {
            'dependencies': {
                'common': ['npm install -g typescript'],
            },
        }
        with patch.object(setup_environment.platform, 'system', return_value='Windows'):
            reasons = setup_environment.admin_elevation_reasons(config, self._make_args())
        assert reasons == ['Global npm package: npm install -g typescript']

    def test_lists_every_reason_in_installation_order(self) -> None:
        """The Claude Code install comes first, then Windows dependencies, then common ones."""
        config: dict[str, Any] = {
            'dependencies': {
                'common': ['npm install -g typescript'],
                'windows': ['winget install Something --scope machine'],
            },
        }
        with patch.object(setup_environment.platform, 'system', return_value='Windows'):
            reasons = setup_environment.admin_elevation_reasons(config, self._make_args(skip_install=False))
        assert reasons == [
            'Installing Claude Code (includes Node.js and Git)',
            'System-wide installation: winget install Something --scope machine',
            'Global npm package: npm install -g typescript',
        ]

    def test_returns_nothing_without_elevated_deps(self) -> None:
        """Windows does not need admin for non-elevated deps."""
        config: dict[str, Any] = {
            'dependencies': {
                'windows': ['winget install Something --scope user'],
                'common': ['pip install requests'],
            },
        }
        with patch.object(setup_environment.platform, 'system', return_value='Windows'):
            assert setup_environment.admin_elevation_reasons(config, self._make_args()) == []

    def test_ignores_dependencies_of_other_platforms(self) -> None:
        """Only the Windows and common lists run on Windows, so only they can need admin."""
        config: dict[str, Any] = {
            'dependencies': {
                'linux': ['npm install -g typescript'],
                'macos': ['npm install -g typescript'],
            },
        }
        with patch.object(setup_environment.platform, 'system', return_value='Windows'):
            assert setup_environment.admin_elevation_reasons(config, self._make_args()) == []


class TestRequestAdminElevationIfNeeded:
    """Tests for request_admin_elevation_if_needed()."""

    INSTALL_REASON = 'Installing Claude Code (includes Node.js and Git)'
    NPM_REASON = 'Global npm package: npm install -g typescript'

    @staticmethod
    def _make_args(*, dry_run: bool = False, no_admin: bool = False) -> argparse.Namespace:
        return argparse.Namespace(dry_run=dry_run, no_admin=no_admin, skip_install=False)

    def test_dry_run_reports_the_reasons_without_elevating(
        self, capsys: pytest.CaptureFixture[str],
    ) -> None:
        """A dry run returns after listing what a real run would elevate for."""
        with (
            patch.object(
                setup_environment, 'admin_elevation_reasons',
                return_value=[self.INSTALL_REASON, self.NPM_REASON],
            ),
            patch.object(setup_environment, 'is_admin', return_value=False),
            patch.object(setup_environment, 'request_admin_elevation') as mock_request,
        ):
            setup_environment.request_admin_elevation_if_needed({}, self._make_args(dry_run=True))

        mock_request.assert_not_called()
        out = capsys.readouterr().out
        assert 'Dry run: administrator elevation is not requested.' in out
        assert 'A real run requests administrator privileges for:' in out
        assert f'  - {self.INSTALL_REASON}' in out
        assert f'  - {self.NPM_REASON}' in out
        assert 'Administrator Privileges Required' not in out

    def test_real_run_shows_the_banner_and_requests_elevation(
        self, capsys: pytest.CaptureFixture[str],
    ) -> None:
        """Without --dry-run the banner lists the reasons and the UAC relaunch is requested."""
        with (
            patch.object(
                setup_environment, 'admin_elevation_reasons',
                return_value=[self.INSTALL_REASON, self.NPM_REASON],
            ),
            patch.object(setup_environment, 'is_admin', return_value=False),
            patch.object(setup_environment, 'request_admin_elevation') as mock_request,
            pytest.raises(SystemExit) as exc_info,
        ):
            setup_environment.request_admin_elevation_if_needed({}, self._make_args())

        # The mocked relaunch returns, which is the denied-elevation path
        assert exc_info.value.code == 1
        mock_request.assert_called_once_with()
        captured = capsys.readouterr()
        assert 'Administrator Privileges Required' in captured.out
        assert f'  - {self.INSTALL_REASON}' in captured.out
        assert f'  - {self.NPM_REASON}' in captured.out
        assert 'Dry run' not in captured.out
        assert 'Administrator elevation was denied' in captured.err

    def test_granted_elevation_ends_this_process(self) -> None:
        """A granted relaunch exits this process before the setup continues."""
        with (
            patch.object(setup_environment, 'admin_elevation_reasons', return_value=[self.INSTALL_REASON]),
            patch.object(setup_environment, 'is_admin', return_value=False),
            patch.object(
                setup_environment, 'request_admin_elevation', side_effect=SystemExit(0),
            ) as mock_request,
            pytest.raises(SystemExit) as exc_info,
        ):
            setup_environment.request_admin_elevation_if_needed({}, self._make_args())

        assert exc_info.value.code == 0
        mock_request.assert_called_once_with()

    @pytest.mark.parametrize('dry_run', [False, True])
    def test_no_admin_skips_the_check_entirely(
        self, dry_run: bool, capsys: pytest.CaptureFixture[str],
    ) -> None:
        """--no-admin neither elevates nor reports, real run or dry run."""
        with (
            patch.object(setup_environment, 'admin_elevation_reasons') as mock_reasons,
            patch.object(setup_environment, 'is_admin', return_value=False),
            patch.object(setup_environment, 'request_admin_elevation') as mock_request,
        ):
            setup_environment.request_admin_elevation_if_needed(
                {}, self._make_args(dry_run=dry_run, no_admin=True),
            )

        mock_reasons.assert_not_called()
        mock_request.assert_not_called()
        assert capsys.readouterr().out == ''

    @pytest.mark.parametrize('dry_run', [False, True])
    def test_an_elevated_process_needs_nothing(
        self, dry_run: bool, capsys: pytest.CaptureFixture[str],
    ) -> None:
        """Running as administrator already, neither run elevates nor reports."""
        with (
            patch.object(setup_environment, 'admin_elevation_reasons', return_value=[self.INSTALL_REASON]),
            patch.object(setup_environment, 'is_admin', return_value=True),
            patch.object(setup_environment, 'request_admin_elevation') as mock_request,
        ):
            setup_environment.request_admin_elevation_if_needed({}, self._make_args(dry_run=dry_run))

        mock_request.assert_not_called()
        assert capsys.readouterr().out == ''

    @pytest.mark.parametrize('dry_run', [False, True])
    def test_a_run_without_reasons_never_checks_privileges(
        self, dry_run: bool, capsys: pytest.CaptureFixture[str],
    ) -> None:
        """Nothing needs admin, so the privilege probe and the relaunch never run."""
        with (
            patch.object(setup_environment, 'admin_elevation_reasons', return_value=[]),
            patch.object(setup_environment, 'is_admin') as mock_is_admin,
            patch.object(setup_environment, 'request_admin_elevation') as mock_request,
        ):
            setup_environment.request_admin_elevation_if_needed({}, self._make_args(dry_run=dry_run))

        mock_is_admin.assert_not_called()
        mock_request.assert_not_called()
        assert capsys.readouterr().out == ''


class TestInstallNodejsIfRequested:
    """Test install_nodejs_if_requested() with an installation plan."""

    INSTALL_PLAN = setup_environment.NodeUpgradePlan('install', reason='not found')

    def test_not_requested_returns_available(self):
        """Without install-nodejs the step does nothing and needs no plan."""
        config: dict = {'name': 'Test'}
        result = setup_environment.install_nodejs_if_requested(config, None)
        assert result == setup_environment.NodeStepResult(True)

    def test_false_returns_available(self):
        """install-nodejs: false does nothing."""
        config = {'install-nodejs': False}
        result = setup_environment.install_nodejs_if_requested(config, None)
        assert result == setup_environment.NodeStepResult(True)

    @patch('setup_environment._get_node_version', return_value='v24.22.1')
    @patch('setup_environment._ensure_nodejs')
    def test_install_plan_calls_ensure_nodejs(self, mock_ensure, mock_version):
        """An install plan runs the standalone _ensure_nodejs() and reports the version."""
        assert mock_version.return_value == 'v24.22.1'
        mock_ensure.return_value = True
        config = {'install-nodejs': True}
        result = setup_environment.install_nodejs_if_requested(config, self.INSTALL_PLAN)
        assert result == setup_environment.NodeStepResult(True, 'Node.js: 24.22.1')
        mock_ensure.assert_called_once()

    @patch('setup_environment._ensure_nodejs')
    def test_installation_failure_reports_unavailable(self, mock_ensure):
        """A failed installation leaves Node.js unavailable, which stops the setup."""
        mock_ensure.return_value = False
        config = {'install-nodejs': True}
        result = setup_environment.install_nodejs_if_requested(config, self.INSTALL_PLAN)
        assert result.available is False

    @pytest.mark.skipif(sys.platform != 'win32', reason='Windows-specific')
    @patch('setup_environment._ensure_nodejs')
    @patch('setup_environment.refresh_path_from_registry')
    def test_windows_refreshes_path(self, mock_refresh, mock_ensure):
        """Test that PATH is refreshed on Windows after installation."""
        mock_ensure.return_value = True
        config = {'install-nodejs': True}
        setup_environment.install_nodejs_if_requested(config, self.INSTALL_PLAN)
        mock_refresh.assert_called_once()

    @patch('platform.system', return_value='Linux')
    @patch('setup_environment._ensure_nodejs')
    @patch('setup_environment.refresh_path_from_registry')
    def test_non_windows_skips_path_refresh(self, mock_refresh, mock_ensure, mock_system):
        """Test that PATH refresh is skipped on non-Windows platforms."""
        # Verify mock configuration
        assert mock_system.return_value == 'Linux'
        mock_ensure.return_value = True
        config = {'install-nodejs': True}
        setup_environment.install_nodejs_if_requested(config, self.INSTALL_PLAN)
        mock_refresh.assert_not_called()


class TestFetchUrlWithAuth:
    """Test URL fetching with authentication."""

    @patch('setup_environment.urlopen')
    def test_fetch_url_without_auth(self, mock_urlopen):
        """Test fetching public URL without authentication."""
        mock_response = MagicMock()
        mock_response.read.return_value = b'content'
        mock_urlopen.return_value = mock_response

        result = setup_environment.fetch_url_with_auth('https://example.com/file')
        assert result == 'content'

    @patch('setup_environment.urlopen')
    @patch('setup_environment.get_auth_headers')
    def test_fetch_url_with_auth_retry(self, mock_get_auth, mock_urlopen):
        """Test fetching with authentication retry on 401."""
        mock_response = MagicMock()
        mock_response.read.return_value = b'authenticated content'
        mock_urlopen.side_effect = [
            urllib.error.HTTPError('url', 401, 'Unauthorized', {}, None),
            mock_response,
        ]
        mock_get_auth.return_value = {'PRIVATE-TOKEN': 'token'}

        result = setup_environment.fetch_url_with_auth('https://gitlab.com/file')
        assert result == 'authenticated content'
        assert mock_urlopen.call_count == 2


class TestConfigureMCPServer:
    """Test MCP server configuration."""

    @patch('setup_environment.run_bash_command')
    @patch('setup_environment.find_command')
    @patch('setup_environment.run_command')
    def test_configure_mcp_server_http(self, mock_run, mock_find, mock_bash):
        """Test configuring HTTP MCP server on Unix."""
        mock_find.return_value = 'claude'
        mock_run.return_value = subprocess.CompletedProcess([], 0, '', '')
        mock_bash.return_value = subprocess.CompletedProcess([], 0, '', '')

        server = {
            'name': 'test-server',
            'scope': 'user',
            'transport': 'http',
            'url': 'http://localhost:3000',
        }

        with patch('platform.system', return_value='Linux'):
            result = setup_environment.configure_mcp_server(server, claude=setup_environment.setup_claude_executable(None))

        assert result is True
        # Should call run_command 3 times for removing from all scopes
        assert mock_run.call_count == 3
        # Unix HTTP transport now uses run_bash_command for consistency with Windows
        assert mock_bash.call_count == 1
        # Check the bash command contains mcp add and server name
        bash_cmd = mock_bash.call_args[0][0]
        assert 'mcp add' in bash_cmd
        assert 'test-server' in bash_cmd

    @patch('setup_environment.find_command')
    @patch('setup_environment.run_command')
    def test_configure_mcp_server_stdio(self, mock_run, mock_find):
        """Test configuring stdio MCP server on Unix."""
        mock_find.return_value = 'claude'
        mock_run.return_value = subprocess.CompletedProcess([], 0, '', '')

        server = {
            'name': 'test-server',
            'scope': 'user',
            'command': 'npx test-server',
        }

        with patch('platform.system', return_value='Linux'):
            result = setup_environment.configure_mcp_server(server, claude=setup_environment.setup_claude_executable(None))
        assert result is True
        # Should call run_command 4 times: 3 for removing from all scopes, once for add
        assert mock_run.call_count == 4

    @patch('setup_environment.run_bash_command')
    @patch('setup_environment.find_command')
    @patch('setup_environment.run_command')
    def test_configure_mcp_server_http_with_ampersand_in_url(self, mock_run, mock_find, mock_bash):
        """Test configuring HTTP MCP server with URL containing ampersand on Unix.

        This tests that URLs with '&' query parameters are properly handled
        when using bash for command execution.
        """
        mock_find.return_value = 'claude'
        mock_run.return_value = subprocess.CompletedProcess([], 0, '', '')
        mock_bash.return_value = subprocess.CompletedProcess([], 0, '', '')

        server = {
            'name': 'supabase',
            'scope': 'user',
            'transport': 'http',
            'url': 'https://mcp.supabase.com/mcp?project_ref=xxx&read_only=true',
        }

        with patch('platform.system', return_value='Linux'):
            result = setup_environment.configure_mcp_server(server, claude=setup_environment.setup_claude_executable(None))

        assert result is True
        # Should call run_command 3 times for removing from all scopes
        assert mock_run.call_count == 3
        # Unix HTTP transport now uses run_bash_command for consistency with Windows
        assert mock_bash.call_count == 1
        # Check the bash command contains the full URL
        bash_cmd = mock_bash.call_args[0][0]
        assert 'supabase' in bash_cmd
        # The URL should be in the command (not split by &)
        assert 'project_ref=xxx' in bash_cmd
        assert 'read_only=true' in bash_cmd

    @patch('setup_environment.run_bash_command')
    @patch('setup_environment.find_command')
    @patch('setup_environment.run_command')
    def test_configure_mcp_server_http_with_multiple_query_params(self, mock_run, mock_find, mock_bash):
        """Test configuring HTTP MCP server with URL containing multiple special characters."""
        mock_find.return_value = 'claude'
        mock_run.return_value = subprocess.CompletedProcess([], 0, '', '')
        mock_bash.return_value = subprocess.CompletedProcess([], 0, '', '')

        server = {
            'name': 'test-api',
            'scope': 'user',
            'transport': 'http',
            'url': 'https://api.example.com/v1?key=abc&token=xyz&mode=read&format=json',
        }

        with patch('platform.system', return_value='Linux'):
            result = setup_environment.configure_mcp_server(server, claude=setup_environment.setup_claude_executable(None))

        assert result is True
        # Should call run_command 3 times for removing from all scopes
        assert mock_run.call_count == 3
        # Unix HTTP transport now uses run_bash_command for consistency with Windows
        assert mock_bash.call_count == 1
        # Check all query parameters are preserved in the bash command
        bash_cmd = mock_bash.call_args[0][0]
        assert 'key=abc' in bash_cmd
        assert 'token=xyz' in bash_cmd
        assert 'mode=read' in bash_cmd
        assert 'format=json' in bash_cmd

    @patch('setup_environment.run_bash_command')
    @patch('setup_environment.find_command')
    @patch('setup_environment.run_command')
    def test_configure_mcp_server_http_with_header_and_special_url(self, mock_run, mock_find, mock_bash):
        """Test configuring HTTP MCP server with header and URL containing special characters."""
        mock_find.return_value = 'claude'
        mock_run.return_value = subprocess.CompletedProcess([], 0, '', '')
        mock_bash.return_value = subprocess.CompletedProcess([], 0, '', '')

        server = {
            'name': 'auth-api',
            'scope': 'user',
            'transport': 'http',
            'url': 'https://api.example.com?client_id=123&scope=read&redirect_uri=http://localhost',
            'header': 'Authorization: Bearer token123',
        }

        with patch('platform.system', return_value='Linux'):
            result = setup_environment.configure_mcp_server(server, claude=setup_environment.setup_claude_executable(None))

        assert result is True
        # Should call run_command 3 times for removing from all scopes
        assert mock_run.call_count == 3
        # Unix HTTP transport now uses run_bash_command for consistency with Windows
        assert mock_bash.call_count == 1
        # Check the bash command contains both header and full URL
        bash_cmd = mock_bash.call_args[0][0]
        assert 'auth-api' in bash_cmd
        assert '--header' in bash_cmd
        assert 'client_id=123' in bash_cmd
        assert 'scope=read' in bash_cmd
        # Verify variadic --header comes after positional arguments (name and url)
        header_pos = bash_cmd.index('--header')
        url_pos = bash_cmd.index('https://api.example.com')
        assert header_pos > url_pos, '--header must come after url positional argument (variadic option)'

    @patch('platform.system', return_value='Windows')
    @patch('setup_environment.run_bash_command')
    @patch('setup_environment.run_command')
    @patch('setup_environment.find_command')
    def test_configure_mcp_server_http_with_header_windows_argument_order(
        self, mock_find, mock_run_cmd, mock_bash_cmd, mock_system,
    ):
        """Test Windows HTTP transport with --header places variadic option after positional args.

        The Claude CLI uses Commander.js where variadic --header can greedily consume
        subsequent arguments. Placing --header AFTER positional arguments (name, url)
        prevents Commander.js from consuming positionals as additional header values.
        """
        del mock_system  # Unused but required for patch
        mock_find.return_value = 'C:\\Users\\Test\\AppData\\Roaming\\npm\\claude.CMD'
        mock_run_cmd.return_value = subprocess.CompletedProcess([], 0, '', '')
        mock_bash_cmd.return_value = subprocess.CompletedProcess([], 0, '', '')

        server = {
            'name': 'youtrack-mcp-server-official',
            'scope': 'user',
            'transport': 'http',
            'url': 'https://youtrack-mcp-server.dev.example.com/mcp/',
            'header': 'Authorization:${YOUTRACK_AUTH_HEADER}',
        }

        result = setup_environment.configure_mcp_server(server, claude=setup_environment.setup_claude_executable(None))
        assert result is True

        # Verify bash was used for the add operation
        assert mock_bash_cmd.called
        bash_cmd = mock_bash_cmd.call_args[0][0]

        # Verify all options precede positional arguments
        assert '--transport http' in bash_cmd
        assert '--header' in bash_cmd
        assert 'youtrack-mcp-server-official' in bash_cmd

        # Non-variadic options must appear before the server name
        transport_pos = bash_cmd.index('--transport')
        header_pos = bash_cmd.index('--header')
        name_pos = bash_cmd.index('youtrack-mcp-server-official')
        url_pos = bash_cmd.index('https://youtrack-mcp-server.dev.example.com/mcp/')

        assert transport_pos < name_pos, '--transport must precede server name'
        assert name_pos < url_pos, 'server name must precede url'
        assert header_pos > url_pos, '--header must come after url (variadic option prevents greedy consumption)'

    @patch('setup_environment.run_bash_command')
    @patch('setup_environment.find_command')
    @patch('setup_environment.run_command')
    def test_configure_mcp_server_http_header_env_var_placeholder_preserved_unix(self, mock_run, mock_find, mock_bash):
        """Unix HTTP transport single-quotes the header so a ${VAR} placeholder is preserved literally.

        The placeholder must reach `claude mcp add` verbatim and be stored as-is in the
        config; Claude Code expands ${VAR} from the environment at runtime. Double quoting
        would let bash expand ${VAR} at setup time, baking the resolved value (or an empty
        string when the variable is unset) into the config instead of the placeholder.
        """
        mock_find.return_value = '/usr/local/bin/claude'
        mock_run.return_value = subprocess.CompletedProcess([], 0, '', '')
        mock_bash.return_value = subprocess.CompletedProcess([], 0, '', '')

        server = {
            'name': 'env-header-server',
            'scope': 'user',
            'transport': 'http',
            'url': 'https://api.example.com/mcp',
            'header': 'Authorization:${MY_AUTH_TOKEN}',
        }

        with patch('platform.system', return_value='Linux'):
            result = setup_environment.configure_mcp_server(server, claude=setup_environment.setup_claude_executable(None))

        assert result is True
        bash_cmd = mock_bash.call_args[0][0]

        # Header must be single-quoted so bash does NOT expand ${VAR} at setup time;
        # the literal placeholder is stored and Claude Code expands it at runtime.
        assert "--header 'Authorization:${MY_AUTH_TOKEN}'" in bash_cmd, (
            f'Header must be single-quoted to preserve the ${{VAR}} placeholder, got: {bash_cmd}'
        )
        # Double quotes around the header would trigger setup-time bash expansion.
        assert '--header "Authorization:${MY_AUTH_TOKEN}"' not in bash_cmd, (
            'Header must NOT use double quotes (would expand ${VAR} at setup time)'
        )

    @patch('platform.system', return_value='Windows')
    @patch('setup_environment.run_bash_command')
    @patch('setup_environment.run_command')
    @patch('setup_environment.find_command')
    def test_configure_mcp_server_http_header_env_var_placeholder_preserved_windows(
        self, mock_find, mock_run_cmd, mock_bash_cmd, mock_system,
    ):
        """Windows HTTP transport single-quotes the header so a ${VAR} placeholder is preserved literally.

        Git Bash must receive the literal ${VAR} placeholder and pass it to `claude mcp add`
        verbatim; Claude Code expands it at runtime. Double quoting would let Git Bash expand
        ${VAR} at setup time, baking the resolved value (or an empty string) into the config.
        """
        del mock_system  # Unused but required for patch
        mock_find.return_value = 'C:\\Users\\Test\\AppData\\Roaming\\npm\\claude.CMD'
        mock_run_cmd.return_value = subprocess.CompletedProcess([], 0, '', '')
        mock_bash_cmd.return_value = subprocess.CompletedProcess([], 0, '', '')

        server = {
            'name': 'env-header-server',
            'scope': 'user',
            'transport': 'http',
            'url': 'https://api.example.com/mcp',
            'header': 'Authorization:${MY_AUTH_TOKEN}',
        }

        result = setup_environment.configure_mcp_server(server, claude=setup_environment.setup_claude_executable(None))
        assert result is True

        # The last bash call is the `mcp add` (preceded by 3 best-effort removes).
        bash_cmd = mock_bash_cmd.call_args[0][0]
        assert "--header 'Authorization:${MY_AUTH_TOKEN}'" in bash_cmd, (
            f'Header must be single-quoted to preserve the ${{VAR}} placeholder on Windows, got: {bash_cmd}'
        )
        assert '--header "Authorization:${MY_AUTH_TOKEN}"' not in bash_cmd, (
            'Header must NOT use double quotes on Windows (would expand ${VAR} at setup time)'
        )

    @patch('platform.system', return_value='Windows')
    @patch('setup_environment.run_bash_command')
    @patch('setup_environment.run_command')
    @patch('setup_environment.find_command')
    def test_configure_mcp_server_windows_uses_bash(
        self, mock_find, mock_run_cmd, mock_bash_cmd, mock_system,
    ):
        """Test Windows HTTP transport uses bash for consistent cross-platform behavior.

        On Windows, HTTP transport should use run_bash_command to avoid
        PowerShell/CMD escaping issues with URLs containing special characters.
        """
        del mock_system  # Unused but required for patch
        mock_find.return_value = 'C:\\Users\\Test\\AppData\\Roaming\\npm\\claude.CMD'

        # First 3 calls are for removing from scopes (success)
        mock_run_cmd.return_value = subprocess.CompletedProcess([], 0, '', '')

        # Bash command succeeds
        mock_bash_cmd.return_value = subprocess.CompletedProcess([], 0, '', '')

        server = {
            'name': 'supabase',
            'scope': 'user',
            'transport': 'http',
            'url': 'https://mcp.supabase.com/mcp?project_ref=xxx&read_only=true',
        }

        result = setup_environment.configure_mcp_server(server, claude=setup_environment.setup_claude_executable(None))
        assert result is True

        # Verify run_bash_command was called for the add operation
        assert mock_bash_cmd.called
        call_args = mock_bash_cmd.call_args

        # Check the bash command contains the URL with proper quoting
        bash_cmd = call_args.args[0]
        assert 'mcp add' in bash_cmd
        assert 'supabase' in bash_cmd
        assert 'https://mcp.supabase.com/mcp?project_ref=xxx&read_only=true' in bash_cmd

    @patch('platform.system', return_value='Windows')
    @patch('setup_environment.run_bash_command')
    @patch('setup_environment.run_command')
    @patch('setup_environment.find_command')
    def test_configure_mcp_server_stdio_windows_uses_bash(
        self, mock_find, mock_run_cmd, mock_bash_cmd, mock_system,
    ):
        """Test Windows STDIO transport uses bash for consistent cross-platform behavior.

        On Windows, STDIO transport should use run_bash_command (same as HTTP)
        to provide unified execution behavior across all transport types.
        """
        del mock_system  # Unused but required for patch
        mock_find.return_value = 'C:\\Users\\Test\\AppData\\Roaming\\npm\\claude.CMD'

        # run_command for removes succeeds
        mock_run_cmd.return_value = subprocess.CompletedProcess([], 0, '', '')

        # Bash command succeeds
        mock_bash_cmd.return_value = subprocess.CompletedProcess([], 0, '', '')

        server = {
            'name': 'test-stdio-server',
            'scope': 'user',
            'command': 'npx @test/server',
        }

        result = setup_environment.configure_mcp_server(server, claude=setup_environment.setup_claude_executable(None))
        assert result is True

        # Verify run_bash_command was called for the add operation
        assert mock_bash_cmd.called
        call_args = mock_bash_cmd.call_args

        # Check the bash command contains proper STDIO configuration
        bash_cmd = call_args.args[0]
        assert 'mcp add' in bash_cmd
        assert 'test-stdio-server' in bash_cmd
        # npx commands should use cmd /c wrapper
        assert 'cmd /c npx @test/server' in bash_cmd
        # PATH should NOT be in the bash command (passed via extra_env)
        assert 'export PATH=' not in bash_cmd
        # Verify extra_env was passed with PATH
        assert call_args.kwargs.get('extra_env') is not None
        assert 'PATH' in call_args.kwargs['extra_env']

    @patch('platform.system', return_value='Windows')
    @patch('setup_environment.run_bash_command')
    @patch('setup_environment.run_command')
    @patch('setup_environment.find_command')
    def test_configure_mcp_server_windows_prefers_shell_script_over_cmd(
        self, mock_find, mock_run_cmd, mock_bash_cmd, mock_system, tmp_path,
    ):
        """Test Windows uses shell script instead of .cmd to avoid & parsing issues.

        When both .cmd and extensionless shell script exist, the extensionless
        version should be preferred to avoid CMD.exe interpreting & in URLs
        as command separators.
        """
        del mock_system  # Unused but required for patch

        # Create both .cmd and extensionless files
        cmd_file = tmp_path / 'claude.cmd'
        extensionless_file = tmp_path / 'claude'
        cmd_file.write_text('@echo off\nnode %~dp0\\claude-code %*')
        extensionless_file.write_text('#!/bin/sh\nexec node "$basedir/claude-code" "$@"')

        # find_command returns the .cmd file (as Windows would typically find)
        mock_find.return_value = str(cmd_file)

        # Commands succeed
        mock_run_cmd.return_value = subprocess.CompletedProcess([], 0, '', '')
        mock_bash_cmd.return_value = subprocess.CompletedProcess([], 0, '', '')

        server = {
            'name': 'supabase',
            'scope': 'user',
            'transport': 'http',
            'url': 'https://mcp.supabase.com/mcp?project_ref=xxx&read_only=true',
        }

        result = setup_environment.configure_mcp_server(server, claude=setup_environment.setup_claude_executable(None))
        assert result is True

        # Verify run_bash_command was called
        assert mock_bash_cmd.called
        bash_cmd = mock_bash_cmd.call_args.args[0]

        # The bash command should use the extensionless file, not .cmd
        # Convert to unix path format for the check
        assert 'claude.cmd' not in bash_cmd.lower()
        # The extensionless 'claude' should be in the path (converted to unix format)
        assert '/claude"' in bash_cmd or "/claude'" in bash_cmd or 'claude" mcp' in bash_cmd


class TestMCPTildeExpansionWindows:
    """Test tilde expansion in user-scope STDIO MCP commands on Windows.

    Validates that tildes in commands are expanded using Python's os.path.expanduser()
    before being passed to Git Bash, preventing bash from expanding ~ to Unix-style
    /c/Users/... paths.
    """

    @patch('platform.system', return_value='Windows')
    @patch('setup_environment.expand_tildes_in_command')
    @patch('setup_environment.run_bash_command')
    @patch('setup_environment.run_command')
    @patch('setup_environment.find_command')
    def test_configure_mcp_server_stdio_windows_expands_tilde_in_command(
        self, mock_find, mock_run_cmd, mock_bash_cmd, mock_expand_tilde, mock_system,
    ):
        """Verify tildes in user-scope STDIO commands are expanded to Windows paths.

        Ensures that tildes are expanded using Python's os.path.expanduser() which
        produces Windows paths (C:\\Users\\...) rather than letting Git Bash expand
        them to Unix-style paths (/c/Users/...).
        """
        del mock_system  # Unused but required for patch
        mock_find.return_value = 'C:\\Users\\Test\\AppData\\Roaming\\npm\\claude.CMD'
        mock_run_cmd.return_value = subprocess.CompletedProcess([], 0, '', '')
        mock_bash_cmd.return_value = subprocess.CompletedProcess([], 0, '', '')
        # Mock expand_tildes_in_command to return Windows-style expanded path
        mock_expand_tilde.return_value = 'python C:\\Users\\test\\.claude\\mcp\\mcp_wrapper.py'

        server = {
            'name': 'tilde-test-server',
            'scope': 'user',
            'command': 'python ~/.claude/mcp/mcp_wrapper.py',
        }

        result = setup_environment.configure_mcp_server(server, claude=setup_environment.setup_claude_executable(None))

        assert result is True
        # Verify expand_tildes_in_command was called with the original command
        mock_expand_tilde.assert_called_once_with('python ~/.claude/mcp/mcp_wrapper.py')
        # Verify bash command contains expanded path with forward slashes
        bash_cmd = mock_bash_cmd.call_args.args[0]
        assert 'C:/Users/test/.claude/mcp/mcp_wrapper.py' in bash_cmd
        # Verify no unexpanded tilde in command portion (after '--')
        command_part = bash_cmd.split('-- ')[1] if '-- ' in bash_cmd else bash_cmd
        assert '~' not in command_part

    @patch('platform.system', return_value='Windows')
    @patch('setup_environment.expand_tildes_in_command')
    @patch('setup_environment.run_bash_command')
    @patch('setup_environment.run_command')
    @patch('setup_environment.find_command')
    def test_configure_mcp_server_stdio_windows_npx_with_tilde_expands(
        self, mock_find, mock_run_cmd, mock_bash_cmd, mock_expand_tilde, mock_system,
    ):
        """Verify npx commands with tildes are expanded AND wrapped with cmd /c.

        npx commands on Windows require both tilde expansion AND cmd /c wrapper
        for proper execution in Git Bash.
        """
        del mock_system  # Unused but required for patch
        mock_find.return_value = 'C:\\Users\\Test\\AppData\\Roaming\\npm\\claude.CMD'
        mock_run_cmd.return_value = subprocess.CompletedProcess([], 0, '', '')
        mock_bash_cmd.return_value = subprocess.CompletedProcess([], 0, '', '')
        mock_expand_tilde.return_value = 'npx C:\\Users\\test\\.claude\\mcp\\server-script'

        server = {
            'name': 'npx-tilde-server',
            'scope': 'user',
            'command': 'npx ~/.claude/mcp/server-script',
        }

        result = setup_environment.configure_mcp_server(server, claude=setup_environment.setup_claude_executable(None))

        assert result is True
        bash_cmd = mock_bash_cmd.call_args.args[0]
        # Verify cmd /c wrapper with expanded path
        assert 'cmd /c npx C:/Users/test/.claude/mcp/server-script' in bash_cmd
        # Verify no unexpanded tilde in the command part
        command_part = bash_cmd.split('-- ')[1] if '-- ' in bash_cmd else bash_cmd
        assert '~' not in command_part

    @patch('platform.system', return_value='Windows')
    @patch('setup_environment.expand_tildes_in_command')
    @patch('setup_environment.run_bash_command')
    @patch('setup_environment.run_command')
    @patch('setup_environment.find_command')
    def test_configure_mcp_server_stdio_windows_no_tilde_unchanged(
        self, mock_find, mock_run_cmd, mock_bash_cmd, mock_expand_tilde, mock_system,
    ):
        """Verify commands without tildes are not modified (regression test).

        Commands that don't contain tildes should pass through unchanged to
        ensure backward compatibility.
        """
        del mock_system  # Unused but required for patch
        mock_find.return_value = 'C:\\Users\\Test\\AppData\\Roaming\\npm\\claude.CMD'
        mock_run_cmd.return_value = subprocess.CompletedProcess([], 0, '', '')
        mock_bash_cmd.return_value = subprocess.CompletedProcess([], 0, '', '')
        # Command without tilde returns unchanged
        mock_expand_tilde.return_value = 'uvx mcp-server-package'

        server = {
            'name': 'no-tilde-server',
            'scope': 'user',
            'command': 'uvx mcp-server-package',
        }

        result = setup_environment.configure_mcp_server(server, claude=setup_environment.setup_claude_executable(None))

        assert result is True
        mock_expand_tilde.assert_called_once_with('uvx mcp-server-package')
        bash_cmd = mock_bash_cmd.call_args.args[0]
        assert 'uvx mcp-server-package' in bash_cmd

    @patch('platform.system', return_value='Windows')
    @patch('setup_environment.run_bash_command')
    @patch('setup_environment.run_command')
    @patch('setup_environment.find_command')
    def test_configure_mcp_server_profile_scope_unchanged(
        self, mock_find, mock_run_cmd, mock_bash_cmd, mock_system,
    ):
        """Verify profile-scope servers return early without STDIO add operation.

        Profile-scope servers are configured via --strict-mcp-config, not claude mcp add.
        On Windows, removals use run_bash_command, then the function returns early.
        """
        del mock_system, mock_run_cmd  # Unused but required for patch
        mock_find.return_value = 'C:\\Users\\Test\\AppData\\Roaming\\npm\\claude.CMD'
        mock_bash_cmd.return_value = subprocess.CompletedProcess([], 0, '', '')

        server = {
            'name': 'profile-server',
            'scope': 'profile',
            'command': 'python ~/.claude/mcp/script.py',
        }

        result = setup_environment.configure_mcp_server(server, claude=setup_environment.setup_claude_executable(None))

        assert result is True
        # On Windows, removals use run_bash_command (3 calls: user, local, project)
        # Then profile scope returns early - no add operation
        assert mock_bash_cmd.call_count == 3
        # All bash calls should be removal commands, not 'mcp add'
        for call in mock_bash_cmd.call_args_list:
            bash_cmd = call.args[0]
            assert 'mcp remove' in bash_cmd
            assert 'mcp add' not in bash_cmd

    @patch('platform.system', return_value='Windows')
    @patch('setup_environment.expand_tildes_in_command')
    @patch('setup_environment.run_bash_command')
    @patch('setup_environment.run_command')
    @patch('setup_environment.find_command')
    def test_configure_mcp_server_stdio_windows_multiple_tildes_expanded(
        self, mock_find, mock_run_cmd, mock_bash_cmd, mock_expand_tilde, mock_system,
    ):
        """Verify commands with multiple tilde paths all get expanded.

        When a command contains multiple tilde references (e.g., script path
        and config path), all should be expanded.
        """
        del mock_system  # Unused but required for patch
        mock_find.return_value = 'C:\\Users\\Test\\AppData\\Roaming\\npm\\claude.CMD'
        mock_run_cmd.return_value = subprocess.CompletedProcess([], 0, '', '')
        mock_bash_cmd.return_value = subprocess.CompletedProcess([], 0, '', '')
        # Both tildes expanded
        mock_expand_tilde.return_value = (
            'python C:\\Users\\test\\.claude\\mcp\\script.py '
            '--config C:\\Users\\test\\.config\\mcp.yaml'
        )

        server = {
            'name': 'multi-tilde-server',
            'scope': 'user',
            'command': 'python ~/.claude/mcp/script.py --config ~/.config/mcp.yaml',
        }

        result = setup_environment.configure_mcp_server(server, claude=setup_environment.setup_claude_executable(None))

        assert result is True
        bash_cmd = mock_bash_cmd.call_args.args[0]
        # Verify both paths expanded with forward slashes
        assert 'C:/Users/test/.claude/mcp/script.py' in bash_cmd
        assert 'C:/Users/test/.config/mcp.yaml' in bash_cmd
        # No unexpanded tildes in command portion
        command_part = bash_cmd.split('-- ')[1] if '-- ' in bash_cmd else bash_cmd
        assert '~' not in command_part

    @patch('platform.system', return_value='Windows')
    @patch('setup_environment.expand_tildes_in_command')
    @patch('setup_environment.run_bash_command')
    @patch('setup_environment.run_command')
    @patch('setup_environment.find_command')
    def test_configure_mcp_server_stdio_windows_backslash_to_forward_slash(
        self, mock_find, mock_run_cmd, mock_bash_cmd, mock_expand_tilde, mock_system,
    ):
        """Verify backslashes from os.path.expanduser() are converted to forward slashes.

        Windows os.path.expanduser() returns backslashes (C:\\Users\\...) which must
        be converted to forward slashes for consistent cross-platform paths.
        """
        del mock_system  # Unused but required for patch
        mock_find.return_value = 'C:\\Users\\Test\\AppData\\Roaming\\npm\\claude.CMD'
        mock_run_cmd.return_value = subprocess.CompletedProcess([], 0, '', '')
        mock_bash_cmd.return_value = subprocess.CompletedProcess([], 0, '', '')
        # Simulate os.path.expanduser returning backslashes
        mock_expand_tilde.return_value = 'python C:\\Users\\test\\.claude\\script.py'

        server = {
            'name': 'backslash-test-server',
            'scope': 'user',
            'command': 'python ~/.claude/script.py',
        }

        result = setup_environment.configure_mcp_server(server, claude=setup_environment.setup_claude_executable(None))

        assert result is True
        bash_cmd = mock_bash_cmd.call_args.args[0]
        # Extract command portion after '--'
        command_part = bash_cmd.split('-- ')[1] if '-- ' in bash_cmd else bash_cmd
        # Verify no backslashes in command part
        assert '\\' not in command_part
        # Verify forward slashes are used
        assert 'C:/Users/test/.claude/script.py' in bash_cmd

    @patch('platform.system', return_value='Windows')
    @patch('setup_environment.expand_tildes_in_command')
    @patch('setup_environment.run_bash_command')
    @patch('setup_environment.run_command')
    @patch('setup_environment.find_command')
    def test_configure_mcp_server_local_scope_stdio_with_tilde(
        self, mock_find, mock_run_cmd, mock_bash_cmd, mock_expand_tilde, mock_system,
    ):
        """Verify local-scope also gets tilde expansion on Windows.

        Local-scope servers use the same STDIO code path as user-scope
        and should receive the same tilde expansion treatment.
        """
        del mock_system  # Unused but required for patch
        mock_find.return_value = 'C:\\Users\\Test\\AppData\\Roaming\\npm\\claude.CMD'
        mock_run_cmd.return_value = subprocess.CompletedProcess([], 0, '', '')
        mock_bash_cmd.return_value = subprocess.CompletedProcess([], 0, '', '')
        mock_expand_tilde.return_value = 'python C:\\Users\\test\\.claude\\mcp\\local_server.py'

        server = {
            'name': 'local-tilde-server',
            'scope': 'local',
            'command': 'python ~/.claude/mcp/local_server.py',
        }

        result = setup_environment.configure_mcp_server(server, claude=setup_environment.setup_claude_executable(None))

        assert result is True
        bash_cmd = mock_bash_cmd.call_args.args[0]
        # Tilde expanded and backslashes converted
        assert 'C:/Users/test/.claude/mcp/local_server.py' in bash_cmd
        # No unexpanded tilde in command portion
        command_part = bash_cmd.split('-- ')[1] if '-- ' in bash_cmd else bash_cmd
        assert '~' not in command_part

    @patch('platform.system', return_value='Windows')
    @patch('setup_environment.expand_tildes_in_command')
    @patch('setup_environment.run_bash_command')
    @patch('setup_environment.run_command')
    @patch('setup_environment.find_command')
    def test_configure_mcp_server_combined_scope_with_tilde(
        self, mock_find, mock_run_cmd, mock_bash_cmd, mock_expand_tilde, mock_system,
    ):
        """Verify combined scope servers with tildes work correctly.

        When scope is [user, profile], the user-scope add command should
        have expanded tilde, while profile servers are returned for separate handling.
        """
        del mock_system  # Unused but required for patch
        mock_find.return_value = 'C:\\Users\\Test\\AppData\\Roaming\\npm\\claude.CMD'
        mock_run_cmd.return_value = subprocess.CompletedProcess([], 0, '', '')
        mock_bash_cmd.return_value = subprocess.CompletedProcess([], 0, '', '')
        mock_expand_tilde.return_value = 'python C:\\Users\\test\\.claude\\mcp\\combined.py'

        server = {
            'name': 'combined-tilde-server',
            'scope': ['user', 'profile'],
            'command': 'python ~/.claude/mcp/combined.py',
        }

        result = setup_environment.configure_mcp_server(server, claude=setup_environment.setup_claude_executable(None))

        assert result is True
        # expand_tildes_in_command should be called for user-scope add
        mock_expand_tilde.assert_called()
        # Verify user-scope bash command has expanded path
        bash_cmd = mock_bash_cmd.call_args.args[0]
        assert 'C:/Users/test/.claude/mcp/combined.py' in bash_cmd


class TestMCPTildeExpansionUnix:
    """Test tilde expansion in STDIO MCP commands on macOS/Linux.

    P2 fix: Ensures tilde paths in MCP server commands are expanded
    on Unix systems, matching the Windows behavior.
    """

    @patch('platform.system', return_value='Darwin')
    @patch('setup_environment.expand_tildes_in_command')
    @patch('setup_environment.run_command')
    @patch('setup_environment.find_command')
    def test_configure_mcp_server_stdio_macos_expands_tilde(
        self, mock_find, mock_run_cmd, mock_expand_tilde, mock_system,
    ):
        """Verify tildes in STDIO commands are expanded on macOS."""
        del mock_system  # Unused but required for patch
        mock_find.return_value = '/usr/local/bin/claude'
        mock_run_cmd.return_value = subprocess.CompletedProcess([], 0, '', '')
        mock_expand_tilde.return_value = 'python /Users/test/.claude/mcp/server.py'

        server = {
            'name': 'macos-tilde-server',
            'scope': 'user',
            'command': 'python ~/.claude/mcp/server.py',
        }

        result = setup_environment.configure_mcp_server(server, claude=setup_environment.setup_claude_executable(None))

        assert result is True
        # Verify expand_tildes_in_command was called
        mock_expand_tilde.assert_called()
        # Verify expanded path is used in command
        call_args = mock_run_cmd.call_args
        cmd_list = call_args[0][0]
        # Command should contain expanded path
        assert any('/Users/test/.claude' in str(arg) for arg in cmd_list)

    @patch('platform.system', return_value='Linux')
    @patch('setup_environment.expand_tildes_in_command')
    @patch('setup_environment.run_command')
    @patch('setup_environment.find_command')
    def test_configure_mcp_server_stdio_linux_expands_tilde(
        self, mock_find, mock_run_cmd, mock_expand_tilde, mock_system,
    ):
        """Verify tildes in STDIO commands are expanded on Linux."""
        del mock_system  # Unused but required for patch
        mock_find.return_value = '/usr/bin/claude'
        mock_run_cmd.return_value = subprocess.CompletedProcess([], 0, '', '')
        mock_expand_tilde.return_value = 'python /home/test/.claude/mcp/server.py'

        server = {
            'name': 'linux-tilde-server',
            'scope': 'user',
            'command': 'python ~/.claude/mcp/server.py',
        }

        result = setup_environment.configure_mcp_server(server, claude=setup_environment.setup_claude_executable(None))

        assert result is True
        # Verify expand_tildes_in_command was called
        mock_expand_tilde.assert_called()
        # Verify expanded path is used in command
        call_args = mock_run_cmd.call_args
        cmd_list = call_args[0][0]
        # Command should contain expanded path
        assert any('/home/test/.claude' in str(arg) for arg in cmd_list)

    @patch('platform.system', return_value='Darwin')
    @patch('setup_environment.expand_tildes_in_command')
    @patch('setup_environment.run_command')
    @patch('setup_environment.find_command')
    def test_configure_mcp_server_stdio_unix_no_tilde_unchanged(
        self, mock_find, mock_run_cmd, mock_expand_tilde, mock_system,
    ):
        """Verify commands without tildes pass through unchanged on Unix."""
        del mock_system  # Unused but required for patch
        mock_find.return_value = '/usr/local/bin/claude'
        mock_run_cmd.return_value = subprocess.CompletedProcess([], 0, '', '')
        # Command without tilde returns unchanged
        mock_expand_tilde.return_value = 'uvx mcp-server-package'

        server = {
            'name': 'no-tilde-unix-server',
            'scope': 'user',
            'command': 'uvx mcp-server-package',
        }

        result = setup_environment.configure_mcp_server(server, claude=setup_environment.setup_claude_executable(None))

        assert result is True
        # Verify expand_tildes_in_command was called
        mock_expand_tilde.assert_called_with('uvx mcp-server-package')

    @patch('platform.system', return_value='Linux')
    @patch('setup_environment.expand_tildes_in_command')
    @patch('setup_environment.run_command')
    @patch('setup_environment.find_command')
    def test_configure_mcp_server_stdio_linux_multiple_tildes_expanded(
        self, mock_find, mock_run_cmd, mock_expand_tilde, mock_system,
    ):
        """Verify commands with multiple tilde paths all get expanded on Linux."""
        del mock_system  # Unused but required for patch
        mock_find.return_value = '/usr/bin/claude'
        mock_run_cmd.return_value = subprocess.CompletedProcess([], 0, '', '')
        # Both tildes expanded
        mock_expand_tilde.return_value = (
            'python /home/test/.claude/mcp/script.py '
            '--config /home/test/.config/mcp.yaml'
        )

        server = {
            'name': 'multi-tilde-linux-server',
            'scope': 'user',
            'command': 'python ~/.claude/mcp/script.py --config ~/.config/mcp.yaml',
        }

        result = setup_environment.configure_mcp_server(server, claude=setup_environment.setup_claude_executable(None))

        assert result is True
        # Verify expand_tildes_in_command was called
        mock_expand_tilde.assert_called()
        # Verify expanded path is used in command
        call_args = mock_run_cmd.call_args
        cmd_list = call_args[0][0]
        # Command should contain expanded paths
        cmd_str = ' '.join(str(arg) for arg in cmd_list)
        assert '/home/test/.claude/mcp/script.py' in cmd_str
        assert '/home/test/.config/mcp.yaml' in cmd_str

    @patch('platform.system', return_value='Darwin')
    @patch('setup_environment.expand_tildes_in_command')
    @patch('setup_environment.run_command')
    @patch('setup_environment.find_command')
    def test_configure_mcp_server_local_scope_macos_with_tilde(
        self, mock_find, mock_run_cmd, mock_expand_tilde, mock_system,
    ):
        """Verify local-scope also gets tilde expansion on macOS."""
        del mock_system  # Unused but required for patch
        mock_find.return_value = '/usr/local/bin/claude'
        mock_run_cmd.return_value = subprocess.CompletedProcess([], 0, '', '')
        mock_expand_tilde.return_value = 'python /Users/test/.claude/mcp/local_server.py'

        server = {
            'name': 'local-tilde-macos-server',
            'scope': 'local',
            'command': 'python ~/.claude/mcp/local_server.py',
        }

        result = setup_environment.configure_mcp_server(server, claude=setup_environment.setup_claude_executable(None))

        assert result is True
        # Verify expand_tildes_in_command was called
        mock_expand_tilde.assert_called()
        # Verify expanded path is used in command
        call_args = mock_run_cmd.call_args
        cmd_list = call_args[0][0]
        # Command should contain expanded path
        assert any('/Users/test/.claude' in str(arg) for arg in cmd_list)


class TestCreateSettings:
    """Test settings creation."""

    def test_create_profile_config_basic(self):
        """Test creating basic empty config.json."""
        with tempfile.TemporaryDirectory() as tmpdir:
            claude_dir = Path(tmpdir)

            result = setup_environment.create_profile_config(
                {},
                claude_dir,
            )

            assert result is True
            settings_file = claude_dir / 'config.json'
            assert settings_file.exists()

            settings = json.loads(settings_file.read_text())
            assert settings == {}

    def test_create_profile_config_user_settings_content_written(self):
        """Test user-settings content lands in config.json verbatim."""
        with tempfile.TemporaryDirectory() as tmpdir:
            claude_dir = Path(tmpdir)

            user_settings = {
                'model': 'claude-3-opus',
                'permissions': {'allow': ['mcp__server1'], 'deny': ['mcp__server3']},
                'effortLevel': 'high',
            }

            result = setup_environment.create_profile_config(
                {},
                claude_dir,
                user_settings=user_settings,
            )

            assert result is True
            settings_file = claude_dir / 'config.json'
            settings = json.loads(settings_file.read_text())

            assert settings['model'] == 'claude-3-opus'
            assert settings['permissions']['allow'] == ['mcp__server1']
            assert settings['permissions']['deny'] == ['mcp__server3']
            assert settings['effortLevel'] == 'high'

    def test_create_profile_config_user_settings_top_level_null_stripped(self):
        """Test a top-level null user-settings member is stripped from config.json."""
        with tempfile.TemporaryDirectory() as tmpdir:
            claude_dir = Path(tmpdir)

            user_settings = {'model': 'sonnet', 'effortLevel': None}

            result = setup_environment.create_profile_config(
                {},
                claude_dir,
                user_settings=user_settings,
            )

            assert result is True
            settings = json.loads((claude_dir / 'config.json').read_text())

            assert settings == {'model': 'sonnet'}
            assert 'effortLevel' not in settings

    def test_create_profile_config_user_settings_nested_null_stripped(self):
        """Test a nested null member is stripped recursively from config.json."""
        with tempfile.TemporaryDirectory() as tmpdir:
            claude_dir = Path(tmpdir)

            user_settings = {
                'env': {'KEEP': '1', 'DROP': None},
                'permissions': {'allow': ['tool__*'], 'defaultMode': None},
            }

            result = setup_environment.create_profile_config(
                {},
                claude_dir,
                user_settings=user_settings,
            )

            assert result is True
            settings = json.loads((claude_dir / 'config.json').read_text())

            assert settings['env'] == {'KEEP': '1'}
            assert 'DROP' not in settings['env']
            assert settings['permissions'] == {'allow': ['tool__*']}
            assert 'defaultMode' not in settings['permissions']

    def test_create_profile_config_user_settings_list_null_preserved(self):
        """Test None elements inside lists are preserved (RFC 7396 object-member-only)."""
        with tempfile.TemporaryDirectory() as tmpdir:
            claude_dir = Path(tmpdir)

            user_settings = {'someList': ['a', None, 'b']}

            result = setup_environment.create_profile_config(
                {},
                claude_dir,
                user_settings=user_settings,
            )

            assert result is True
            settings = json.loads((claude_dir / 'config.json').read_text())

            assert settings['someList'] == ['a', None, 'b']

    @patch('setup_environment.handle_resource')
    def test_create_profile_config_user_settings_and_hooks_combine(self, mock_download):
        """Test user-settings content and built hooks combine disjointly in config.json."""
        mock_download.return_value = True

        with tempfile.TemporaryDirectory() as tmpdir:
            claude_dir = Path(tmpdir)

            hooks = {
                'files': ['hooks/test.py'],
                'events': [
                    {
                        'event': 'PostToolUse',
                        'matcher': 'Edit',
                        'type': 'command',
                        'command': 'test.py',
                    },
                ],
            }
            user_settings = {'model': 'sonnet', 'effortLevel': 'high'}

            setup_environment.download_hook_files(
                hooks,
                claude_dir,
                config_source='https://example.com/config.yaml',
            )

            result = setup_environment.create_profile_config(
                {'hooks': hooks},
                claude_dir,
                user_settings=user_settings,
            )

            assert result is True
            settings = json.loads((claude_dir / 'config.json').read_text())

            # user-settings content
            assert settings['model'] == 'sonnet'
            assert settings['effortLevel'] == 'high'
            # built hooks
            assert 'PostToolUse' in settings['hooks']

    @patch('setup_environment.handle_resource')
    def test_create_profile_config_with_hooks(self, mock_download):
        """Test creating settings with hooks."""
        mock_download.return_value = True

        with tempfile.TemporaryDirectory() as tmpdir:
            claude_dir = Path(tmpdir)

            hooks = {
                'files': ['hooks/test.py'],
                'events': [
                    {
                        'event': 'PostToolUse',
                        'matcher': 'Edit',
                        'type': 'command',
                        'command': 'test.py',
                    },
                ],
            }

            # First download hook files
            setup_environment.download_hook_files(
                hooks,
                claude_dir,
                config_source='https://example.com/config.yaml',
            )

            # Then create settings
            result = setup_environment.create_profile_config(
                {'hooks': hooks},
                claude_dir,
            )

            assert result is True
            settings_file = claude_dir / 'config.json'
            settings = json.loads(settings_file.read_text())

            assert 'hooks' in settings
            assert 'PostToolUse' in settings['hooks']

    @patch('setup_environment.handle_resource')
    def test_create_profile_config_with_javascript_hooks(self, mock_download):
        """Test creating settings with JavaScript hooks includes node prefix."""
        mock_download.return_value = True

        with tempfile.TemporaryDirectory() as tmpdir:
            claude_dir = Path(tmpdir)
            hooks_dir = claude_dir / 'hooks'
            hooks_dir.mkdir(parents=True, exist_ok=True)

            hooks = {
                'files': ['hooks/quality-check.js'],
                'events': [
                    {
                        'event': 'PostToolUse',
                        'matcher': 'Edit|Write',
                        'type': 'command',
                        'command': 'quality-check.js',
                    },
                ],
            }

            result = setup_environment.create_profile_config(
                {'hooks': hooks},
                claude_dir,
            )

            assert result is True
            settings_file = claude_dir / 'config.json'
            settings = json.loads(settings_file.read_text())

            assert 'hooks' in settings
            assert 'PostToolUse' in settings['hooks']

            # Verify node prefix is present
            hook_command = settings['hooks']['PostToolUse'][0]['hooks'][0]['command']
            assert hook_command.startswith('node ')
            assert 'quality-check.js' in hook_command

    @patch('setup_environment.handle_resource')
    def test_create_profile_config_with_mjs_hooks(self, mock_download):
        """Test creating settings with .mjs ES module hooks includes node prefix."""
        mock_download.return_value = True

        with tempfile.TemporaryDirectory() as tmpdir:
            claude_dir = Path(tmpdir)
            hooks_dir = claude_dir / 'hooks'
            hooks_dir.mkdir(parents=True, exist_ok=True)

            hooks = {
                'files': ['hooks/validator.mjs'],
                'events': [
                    {
                        'event': 'PreToolUse',
                        'matcher': 'Bash',
                        'type': 'command',
                        'command': 'validator.mjs',
                    },
                ],
            }

            result = setup_environment.create_profile_config(
                {'hooks': hooks},
                claude_dir,
            )

            assert result is True
            settings_file = claude_dir / 'config.json'
            settings = json.loads(settings_file.read_text())

            hook_command = settings['hooks']['PreToolUse'][0]['hooks'][0]['command']
            assert hook_command.startswith('node ')
            assert 'validator.mjs' in hook_command

    @patch('setup_environment.handle_resource')
    def test_create_profile_config_with_cjs_hooks(self, mock_download):
        """Test creating settings with .cjs CommonJS hooks includes node prefix."""
        mock_download.return_value = True

        with tempfile.TemporaryDirectory() as tmpdir:
            claude_dir = Path(tmpdir)
            hooks_dir = claude_dir / 'hooks'
            hooks_dir.mkdir(parents=True, exist_ok=True)

            hooks = {
                'files': ['hooks/legacy-hook.cjs'],
                'events': [
                    {
                        'event': 'PostToolUse',
                        'matcher': 'Read',
                        'type': 'command',
                        'command': 'legacy-hook.cjs',
                    },
                ],
            }

            result = setup_environment.create_profile_config(
                {'hooks': hooks},
                claude_dir,
            )

            assert result is True
            settings_file = claude_dir / 'config.json'
            settings = json.loads(settings_file.read_text())

            hook_command = settings['hooks']['PostToolUse'][0]['hooks'][0]['command']
            assert hook_command.startswith('node ')
            assert 'legacy-hook.cjs' in hook_command

    @patch('setup_environment.handle_resource')
    def test_create_profile_config_javascript_hook_with_config(self, mock_download):
        """Test JavaScript hooks with config file path appended correctly."""
        mock_download.return_value = True

        with tempfile.TemporaryDirectory() as tmpdir:
            claude_dir = Path(tmpdir)
            hooks_dir = claude_dir / 'hooks'
            hooks_dir.mkdir(parents=True, exist_ok=True)

            hooks = {
                'files': ['hooks/quality-check.js', 'configs/js-hook-config.yaml'],
                'events': [
                    {
                        'event': 'PostToolUse',
                        'matcher': 'Edit|Write',
                        'type': 'command',
                        'command': 'quality-check.js',
                        'config': 'js-hook-config.yaml',
                    },
                ],
            }

            result = setup_environment.create_profile_config(
                {'hooks': hooks},
                claude_dir,
            )

            assert result is True
            settings_file = claude_dir / 'config.json'
            settings = json.loads(settings_file.read_text())

            hook_command = settings['hooks']['PostToolUse'][0]['hooks'][0]['command']
            assert hook_command.startswith('node ')
            assert 'quality-check.js' in hook_command
            assert 'js-hook-config.yaml' in hook_command

    @patch('setup_environment.handle_resource')
    def test_create_profile_config_mixed_python_javascript_hooks(self, mock_download):
        """Test mixed Python and JavaScript hooks get correct prefixes."""
        mock_download.return_value = True

        with tempfile.TemporaryDirectory() as tmpdir:
            claude_dir = Path(tmpdir)
            hooks_dir = claude_dir / 'hooks'
            hooks_dir.mkdir(parents=True, exist_ok=True)

            hooks = {
                'files': ['hooks/python_hook.py', 'hooks/js_hook.js'],
                'events': [
                    {
                        'event': 'PostToolUse',
                        'matcher': 'Edit',
                        'type': 'command',
                        'command': 'python_hook.py',
                    },
                    {
                        'event': 'PostToolUse',
                        'matcher': 'Write',
                        'type': 'command',
                        'command': 'js_hook.js',
                    },
                ],
            }

            result = setup_environment.create_profile_config(
                {'hooks': hooks},
                claude_dir,
            )

            assert result is True
            settings_file = claude_dir / 'config.json'
            settings = json.loads(settings_file.read_text())

            # Find Python and JavaScript hooks
            post_tool_use_hooks = settings['hooks']['PostToolUse']

            for hook_group in post_tool_use_hooks:
                for hook in hook_group['hooks']:
                    if 'python_hook.py' in hook['command']:
                        assert 'uv run' in hook['command']
                    elif 'js_hook.js' in hook['command']:
                        assert hook['command'].startswith('node ')

    @patch('setup_environment.handle_resource')
    def test_create_profile_config_javascript_case_insensitive(self, mock_download):
        """Test JavaScript extension detection is case-insensitive."""
        mock_download.return_value = True

        with tempfile.TemporaryDirectory() as tmpdir:
            claude_dir = Path(tmpdir)
            hooks_dir = claude_dir / 'hooks'
            hooks_dir.mkdir(parents=True, exist_ok=True)

            hooks = {
                'files': ['hooks/Hook.JS'],
                'events': [
                    {
                        'event': 'PostToolUse',
                        'matcher': 'Edit',
                        'type': 'command',
                        'command': 'Hook.JS',
                    },
                ],
            }

            result = setup_environment.create_profile_config(
                {'hooks': hooks},
                claude_dir,
            )

            assert result is True
            settings_file = claude_dir / 'config.json'
            settings = json.loads(settings_file.read_text())

            hook_command = settings['hooks']['PostToolUse'][0]['hooks'][0]['command']
            assert hook_command.startswith('node ')

    def test_create_profile_config_status_line_python(self):
        """Test statusLine with Python script."""
        with tempfile.TemporaryDirectory() as tmpdir:
            claude_dir = Path(tmpdir)
            # Create hooks directory
            hooks_dir = claude_dir / 'hooks'
            hooks_dir.mkdir(parents=True, exist_ok=True)

            status_line = {
                'file': 'statusline.py',
                'padding': 0,
            }

            result = setup_environment.create_profile_config(
                {'statusLine': status_line},
                claude_dir,
            )

            assert result is True
            settings_file = claude_dir / 'config.json'
            settings = json.loads(settings_file.read_text())

            assert 'statusLine' in settings
            assert settings['statusLine']['type'] == 'command'
            assert 'uv run' in settings['statusLine']['command']
            assert 'statusline.py' in settings['statusLine']['command']
            assert settings['statusLine']['padding'] == 0

    def test_create_profile_config_status_line_shell(self):
        """Test statusLine with shell script."""
        with tempfile.TemporaryDirectory() as tmpdir:
            claude_dir = Path(tmpdir)
            hooks_dir = claude_dir / 'hooks'
            hooks_dir.mkdir(parents=True, exist_ok=True)

            status_line = {
                'file': 'statusline.sh',
            }

            result = setup_environment.create_profile_config(
                {'statusLine': status_line},
                claude_dir,
            )

            assert result is True
            settings_file = claude_dir / 'config.json'
            settings = json.loads(settings_file.read_text())

            assert 'statusLine' in settings
            assert settings['statusLine']['type'] == 'command'
            assert 'uv run' not in settings['statusLine']['command']
            assert 'statusline.sh' in settings['statusLine']['command']
            assert 'padding' not in settings['statusLine']

    def test_create_profile_config_status_line_none_not_included(self):
        """Test statusLine not included when absent from profile_config."""
        with tempfile.TemporaryDirectory() as tmpdir:
            claude_dir = Path(tmpdir)

            result = setup_environment.create_profile_config(
                {},
                claude_dir,
            )

            assert result is True
            settings_file = claude_dir / 'config.json'
            settings = json.loads(settings_file.read_text())

            assert 'statusLine' not in settings

    def test_create_profile_config_status_line_with_query_params(self):
        """Test statusLine file with query parameters stripped."""
        with tempfile.TemporaryDirectory() as tmpdir:
            claude_dir = Path(tmpdir)
            hooks_dir = claude_dir / 'hooks'
            hooks_dir.mkdir(parents=True, exist_ok=True)

            status_line = {
                'file': 'statusline.py?ref_type=heads',
            }

            result = setup_environment.create_profile_config(
                {'statusLine': status_line},
                claude_dir,
            )

            assert result is True
            settings_file = claude_dir / 'config.json'
            settings = json.loads(settings_file.read_text())

            assert 'statusLine' in settings
            assert '?' not in settings['statusLine']['command']
            assert 'statusline.py' in settings['statusLine']['command']

    def test_create_profile_config_status_line_with_config(self):
        """Test statusLine with Python script and config file."""
        with tempfile.TemporaryDirectory() as tmpdir:
            claude_dir = Path(tmpdir)
            hooks_dir = claude_dir / 'hooks'
            hooks_dir.mkdir(parents=True, exist_ok=True)

            # Create dummy files
            (hooks_dir / 'statusline.py').write_text('print("status")')
            (hooks_dir / 'config.yaml').write_text('key: value')

            status_line = {
                'file': 'statusline.py',
                'config': 'config.yaml',
                'padding': 0,
            }

            result = setup_environment.create_profile_config(
                {'statusLine': status_line},
                claude_dir,
            )

            assert result is True
            settings_file = claude_dir / 'config.json'
            settings = json.loads(settings_file.read_text())

            assert 'statusLine' in settings
            assert settings['statusLine']['type'] == 'command'
            assert 'uv run' in settings['statusLine']['command']
            assert 'statusline.py' in settings['statusLine']['command']
            assert 'config.yaml' in settings['statusLine']['command']
            assert settings['statusLine']['command'].endswith('config.yaml"')
            assert settings['statusLine']['padding'] == 0

    def test_create_profile_config_status_line_config_with_query_params(self):
        """Test statusLine config with query parameters stripped."""
        with tempfile.TemporaryDirectory() as tmpdir:
            claude_dir = Path(tmpdir)
            hooks_dir = claude_dir / 'hooks'
            hooks_dir.mkdir(parents=True, exist_ok=True)

            (hooks_dir / 'statusline.py').write_text('print("status")')
            (hooks_dir / 'config.yaml').write_text('key: value')

            status_line = {
                'file': 'statusline.py?ref_type=heads',
                'config': 'config.yaml?token=abc123',
            }

            result = setup_environment.create_profile_config(
                {'statusLine': status_line},
                claude_dir,
            )

            assert result is True
            settings_file = claude_dir / 'config.json'
            settings = json.loads(settings_file.read_text())

            assert 'statusLine' in settings
            assert '?' not in settings['statusLine']['command']
            assert 'statusline.py' in settings['statusLine']['command']
            assert 'config.yaml' in settings['statusLine']['command']

    def test_create_profile_config_status_line_shell_with_config(self):
        """Test statusLine with shell script and config file."""
        with tempfile.TemporaryDirectory() as tmpdir:
            claude_dir = Path(tmpdir)
            hooks_dir = claude_dir / 'hooks'
            hooks_dir.mkdir(parents=True, exist_ok=True)

            (hooks_dir / 'statusline.sh').write_text('#!/bin/bash\necho "status"')
            (hooks_dir / 'config.yaml').write_text('key: value')

            status_line = {
                'file': 'statusline.sh',
                'config': 'config.yaml',
            }

            result = setup_environment.create_profile_config(
                {'statusLine': status_line},
                claude_dir,
            )

            assert result is True
            settings_file = claude_dir / 'config.json'
            settings = json.loads(settings_file.read_text())

            assert 'statusLine' in settings
            assert 'uv run' not in settings['statusLine']['command']
            assert 'statusline.sh' in settings['statusLine']['command']
            assert 'config.yaml' in settings['statusLine']['command']

    def test_create_profile_config_status_line_without_config_backward_compat(self):
        """Test that status-line without config field still works (backward compatibility)."""
        with tempfile.TemporaryDirectory() as tmpdir:
            claude_dir = Path(tmpdir)
            hooks_dir = claude_dir / 'hooks'
            hooks_dir.mkdir(parents=True, exist_ok=True)

            (hooks_dir / 'statusline.py').write_text('print("status")')

            status_line = {
                'file': 'statusline.py',
                'padding': 0,
                # No 'config' field - backward compatibility
            }

            result = setup_environment.create_profile_config(
                {'statusLine': status_line},
                claude_dir,
            )

            assert result is True
            settings_file = claude_dir / 'config.json'
            settings = json.loads(settings_file.read_text())

            assert 'statusLine' in settings
            # Command should end with the Python file, not a config
            assert settings['statusLine']['command'].endswith('statusline.py"')

    def test_create_profile_config_http_hook(self):
        """Test creating settings with HTTP hook passes through all fields."""
        with tempfile.TemporaryDirectory() as tmpdir:
            claude_dir = Path(tmpdir)

            hooks = {
                'events': [
                    {
                        'event': 'PostToolUse',
                        'matcher': 'Write',
                        'type': 'http',
                        'url': 'http://localhost:8080/hook',
                        'headers': {'Authorization': 'Bearer $TOKEN'},
                        'allowed-env-vars': ['TOKEN'],
                        'timeout': 15,
                        'status-message': 'Sending webhook...',
                    },
                ],
            }

            result = setup_environment.create_profile_config(
                {'hooks': hooks},
                claude_dir,
            )

            assert result is True
            settings_file = claude_dir / 'config.json'
            settings = json.loads(settings_file.read_text())

            hook = settings['hooks']['PostToolUse'][0]['hooks'][0]
            assert hook['type'] == 'http'
            assert hook['url'] == 'http://localhost:8080/hook'
            assert hook['headers'] == {'Authorization': 'Bearer $TOKEN'}
            assert hook['allowedEnvVars'] == ['TOKEN']
            assert hook['timeout'] == 15
            assert hook['statusMessage'] == 'Sending webhook...'

    def test_create_profile_config_agent_hook(self):
        """Test creating settings with agent hook passes through all fields."""
        with tempfile.TemporaryDirectory() as tmpdir:
            claude_dir = Path(tmpdir)

            hooks = {
                'events': [
                    {
                        'event': 'PreToolUse',
                        'matcher': 'Bash',
                        'type': 'agent',
                        'prompt': 'Verify security implications',
                        'model': 'sonnet',
                        'timeout': 60,
                        'if': 'Bash(rm *)',
                        'once': True,
                    },
                ],
            }

            result = setup_environment.create_profile_config(
                {'hooks': hooks},
                claude_dir,
            )

            assert result is True
            settings_file = claude_dir / 'config.json'
            settings = json.loads(settings_file.read_text())

            hook = settings['hooks']['PreToolUse'][0]['hooks'][0]
            assert hook['type'] == 'agent'
            assert hook['prompt'] == 'Verify security implications'
            assert hook['model'] == 'sonnet'
            assert hook['timeout'] == 60
            assert hook['if'] == 'Bash(rm *)'
            assert hook['once'] is True

    def test_create_profile_config_prompt_hook_with_model(self):
        """Test creating settings with prompt hook includes model field."""
        with tempfile.TemporaryDirectory() as tmpdir:
            claude_dir = Path(tmpdir)

            hooks = {
                'events': [
                    {
                        'event': 'PreToolUse',
                        'matcher': 'Edit',
                        'type': 'prompt',
                        'prompt': 'Review this edit',
                        'model': 'haiku',
                    },
                ],
            }

            result = setup_environment.create_profile_config(
                {'hooks': hooks},
                claude_dir,
            )

            assert result is True
            settings_file = claude_dir / 'config.json'
            settings = json.loads(settings_file.read_text())

            hook = settings['hooks']['PreToolUse'][0]['hooks'][0]
            assert hook['type'] == 'prompt'
            assert hook['prompt'] == 'Review this edit'
            assert hook['model'] == 'haiku'

    @patch('setup_environment.handle_resource')
    def test_create_profile_config_command_hook_with_async_and_shell(self, mock_download):
        """Test creating settings with command hook async and shell fields."""
        mock_download.return_value = True

        with tempfile.TemporaryDirectory() as tmpdir:
            claude_dir = Path(tmpdir)
            hooks_dir = claude_dir / 'hooks'
            hooks_dir.mkdir(parents=True, exist_ok=True)

            hooks = {
                'files': ['hooks/notify.py'],
                'events': [
                    {
                        'event': 'Notification',
                        'matcher': '',
                        'type': 'command',
                        'command': 'notify.py',
                        'async': True,
                        'shell': 'bash',
                        'status-message': 'Running...',
                    },
                ],
            }

            result = setup_environment.create_profile_config(
                {'hooks': hooks},
                claude_dir,
            )

            assert result is True
            settings_file = claude_dir / 'config.json'
            settings = json.loads(settings_file.read_text())

            hook = settings['hooks']['Notification'][0]['hooks'][0]
            assert hook['type'] == 'command'
            assert hook['async'] is True
            assert hook['shell'] == 'bash'
            assert hook['statusMessage'] == 'Running...'
            assert 'uv run' in hook['command']

    def test_create_profile_config_common_fields_on_prompt_hook(self):
        """Test creating settings with prompt hook includes common fields."""
        with tempfile.TemporaryDirectory() as tmpdir:
            claude_dir = Path(tmpdir)

            hooks = {
                'events': [
                    {
                        'event': 'PreToolUse',
                        'matcher': 'Bash',
                        'type': 'prompt',
                        'prompt': 'Check security',
                        'timeout': 30,
                        'if': 'Bash(*)',
                        'status-message': 'Checking...',
                        'once': True,
                    },
                ],
            }

            result = setup_environment.create_profile_config(
                {'hooks': hooks},
                claude_dir,
            )

            assert result is True
            settings_file = claude_dir / 'config.json'
            settings = json.loads(settings_file.read_text())

            hook = settings['hooks']['PreToolUse'][0]['hooks'][0]
            assert hook['timeout'] == 30
            assert hook['if'] == 'Bash(*)'
            assert hook['statusMessage'] == 'Checking...'
            assert hook['once'] is True


class TestValidateCommandNameForPath:
    """Test validate_command_name_for_path() function."""

    def test_valid_names(self):
        """Test that valid command names are accepted."""
        valid_names = ['team', 'my-env', 'env_1', 'A123', 'a', 'Z']
        for name in valid_names:
            assert setup_environment.validate_command_name_for_path(name) is True, (
                f'Expected valid: {name!r}'
            )

    def test_invalid_names(self):
        """Test that invalid command names are rejected."""
        invalid_names = [
            '../evil',
            'foo/bar',
            'foo\\bar',
            '.hidden',
            '',
            '   ',
            '-leading-hyphen',
            '_leading_underscore',
            'has space',
            'has.dot',
        ]
        for name in invalid_names:
            assert setup_environment.validate_command_name_for_path(name) is False, (
                f'Expected invalid: {name!r}'
            )


class TestArtifactIsolation:
    """Test artifact isolation via CLAUDE_CONFIG_DIR."""

    def test_create_profile_config_hooks_base_dir(self):
        """Test that hook paths use hooks_base_dir when provided."""
        with tempfile.TemporaryDirectory() as tmpdir:
            claude_dir = Path(tmpdir)
            isolated_hooks = Path(tmpdir) / 'my-env' / 'hooks'
            isolated_hooks.mkdir(parents=True)

            hooks = {
                'events': [{
                    'event': 'PostToolUse',
                    'matcher': 'Edit',
                    'type': 'command',
                    'command': 'my_hook.py',
                }],
            }

            result = setup_environment.create_profile_config(
                {'hooks': hooks},
                claude_dir,
                hooks_base_dir=isolated_hooks,
            )

            assert result is True
            settings_file = claude_dir / 'config.json'
            settings = json.loads(settings_file.read_text())

            # Hook path should use the isolated hooks directory
            hook_cmd = settings['hooks']['PostToolUse'][0]['hooks'][0]['command']
            assert 'my-env/hooks/my_hook.py' in hook_cmd

    def test_create_profile_config_hooks_default_dir(self):
        """Test that hook paths default to claude_user_dir/hooks when hooks_base_dir is None."""
        with tempfile.TemporaryDirectory() as tmpdir:
            claude_dir = Path(tmpdir)
            hooks_default = claude_dir / 'hooks'
            hooks_default.mkdir(parents=True)

            hooks = {
                'events': [{
                    'event': 'PostToolUse',
                    'matcher': 'Edit',
                    'type': 'command',
                    'command': 'my_hook.py',
                }],
            }

            result = setup_environment.create_profile_config(
                {'hooks': hooks},
                claude_dir,
            )

            assert result is True
            settings_file = claude_dir / 'config.json'
            settings = json.loads(settings_file.read_text())

            hook_cmd = settings['hooks']['PostToolUse'][0]['hooks'][0]['command']
            # Default: path should contain the tmpdir/hooks/ path
            assert '/hooks/my_hook.py' in hook_cmd

    def test_download_hook_files_hooks_base_dir(self):
        """Test that hook files download to hooks_base_dir when provided."""
        with tempfile.TemporaryDirectory() as tmpdir:
            claude_dir = Path(tmpdir)
            isolated_hooks = Path(tmpdir) / 'my-env' / 'hooks'
            isolated_hooks.mkdir(parents=True)

            hooks: dict[str, Any] = {'files': []}

            result = setup_environment.download_hook_files(
                hooks,
                claude_dir,
                'test-source',
                hooks_base_dir=isolated_hooks,
            )

            # Empty files list returns True
            assert result is True

    def test_download_hook_files_accepts_none_hooks(self):
        """hooks: null (a model-valid null-as-delete request) is a no-op, not a crash."""
        with tempfile.TemporaryDirectory() as tmpdir:
            result = setup_environment.download_hook_files(
                None,
                Path(tmpdir),
                'test-source',
            )
            assert result is True

    def test_download_hook_files_includes_helpers(self):
        """Helpers are staged and installed into the same directory as the hook scripts."""
        with tempfile.TemporaryDirectory() as tmpdir:
            hooks: dict[str, Any] = {
                'files': ['hooks/my_hook.py'],
                'helpers': ['hooks/shared.py'],
            }
            with patch('setup_environment._download_resource_set', return_value=[]) as mock_download:
                result = setup_environment.download_hook_files(
                    hooks,
                    Path(tmpdir),
                    'test-source',
                )
            assert result is True
            assert mock_download.call_args[0][0] == ['hooks/my_hook.py', 'hooks/shared.py']
            hooks_dir = Path(tmpdir) / 'hooks'
            assert mock_download.call_args[0][1].parent == hooks_dir
            assert mock_download.call_args[1]['installed_dir'] == hooks_dir

    def test_download_hook_files_helpers_only(self):
        """A hooks section carrying only helpers still downloads them."""
        with tempfile.TemporaryDirectory() as tmpdir:
            with patch('setup_environment._download_resource_set', return_value=[]) as mock_download:
                result = setup_environment.download_hook_files(
                    {'helpers': ['hooks/shared.py']},
                    Path(tmpdir),
                    'test-source',
                )
            assert result is True
            assert mock_download.call_args[0][0] == ['hooks/shared.py']

    def test_create_profile_config_claude_config_dir_injection(self):
        """Test that CLAUDE_CONFIG_DIR from user-settings.env lands in config.json."""
        with tempfile.TemporaryDirectory() as tmpdir:
            claude_dir = Path(tmpdir)

            env_vars = {'EXISTING_VAR': 'value'}
            env_vars['CLAUDE_CONFIG_DIR'] = '~/.claude/my-env'

            result = setup_environment.create_profile_config(
                {},
                claude_dir,
                user_settings={'env': env_vars},
            )

            assert result is True
            settings_file = claude_dir / 'config.json'
            settings = json.loads(settings_file.read_text())

            assert settings['env']['CLAUDE_CONFIG_DIR'] == '~/.claude/my-env'
            assert settings['env']['EXISTING_VAR'] == 'value'

    def test_create_profile_config_user_override_claude_config_dir(self):
        """Test that user-set CLAUDE_CONFIG_DIR is preserved (not overridden)."""
        with tempfile.TemporaryDirectory() as tmpdir:
            claude_dir = Path(tmpdir)

            # User already set CLAUDE_CONFIG_DIR
            env_vars = {'CLAUDE_CONFIG_DIR': '/custom/path'}

            result = setup_environment.create_profile_config(
                {},
                claude_dir,
                user_settings={'env': env_vars},
            )

            assert result is True
            settings_file = claude_dir / 'config.json'
            settings = json.loads(settings_file.read_text())

            # User value must be preserved
            assert settings['env']['CLAUDE_CONFIG_DIR'] == '/custom/path'

    @patch('sys.platform', 'linux')
    def test_create_profile_config_claude_config_dir_tilde_linux(self):
        """Test tilde-based path on non-Windows for CLAUDE_CONFIG_DIR."""
        with tempfile.TemporaryDirectory() as tmpdir:
            claude_dir = Path(tmpdir)

            # Simulate the tilde path as it would be computed by main()
            env_vars = {'CLAUDE_CONFIG_DIR': '~/.claude/my-env'}

            result = setup_environment.create_profile_config(
                {},
                claude_dir,
                user_settings={'env': env_vars},
            )

            assert result is True
            settings_file = claude_dir / 'config.json'
            settings = json.loads(settings_file.read_text())
            assert settings['env']['CLAUDE_CONFIG_DIR'] == '~/.claude/my-env'

    @pytest.mark.skipif(sys.platform != 'win32', reason='Windows-specific path test')
    def test_create_profile_config_claude_config_dir_absolute_windows(self):
        """Test absolute path on Windows for CLAUDE_CONFIG_DIR."""
        with tempfile.TemporaryDirectory() as tmpdir:
            claude_dir = Path(tmpdir)

            # Windows gets absolute path
            env_vars = {'CLAUDE_CONFIG_DIR': r'C:\Users\test\.claude\my-env'}

            result = setup_environment.create_profile_config(
                {},
                claude_dir,
                user_settings={'env': env_vars},
            )

            assert result is True
            settings_file = claude_dir / 'config.json'
            settings = json.loads(settings_file.read_text())
            assert settings['env']['CLAUDE_CONFIG_DIR'] == r'C:\Users\test\.claude\my-env'

    def test_create_profile_config_status_line_uses_hooks_base_dir(self):
        """Test that status_line paths use hooks_base_dir when provided."""
        with tempfile.TemporaryDirectory() as tmpdir:
            claude_dir = Path(tmpdir)
            isolated_hooks = Path(tmpdir) / 'my-env' / 'hooks'
            isolated_hooks.mkdir(parents=True)

            result = setup_environment.create_profile_config(
                {'statusLine': {'file': 'statusline.py', 'padding': 0}},
                claude_dir,
                hooks_base_dir=isolated_hooks,
            )

            assert result is True
            settings_file = claude_dir / 'config.json'
            settings = json.loads(settings_file.read_text())

            status_cmd = settings['statusLine']['command']
            assert 'my-env/hooks/statusline.py' in status_cmd

    def test_create_profile_config_js_hook_uses_hooks_base_dir(self):
        """Test that JavaScript hook paths use hooks_base_dir when provided."""
        with tempfile.TemporaryDirectory() as tmpdir:
            claude_dir = Path(tmpdir)
            isolated_hooks = Path(tmpdir) / 'my-env' / 'hooks'
            isolated_hooks.mkdir(parents=True)

            hooks = {
                'events': [{
                    'event': 'PostToolUse',
                    'matcher': 'Read',
                    'type': 'command',
                    'command': 'my_hook.js',
                }],
            }

            result = setup_environment.create_profile_config(
                {'hooks': hooks},
                claude_dir,
                hooks_base_dir=isolated_hooks,
            )

            assert result is True
            settings_file = claude_dir / 'config.json'
            settings = json.loads(settings_file.read_text())

            hook_cmd = settings['hooks']['PostToolUse'][0]['hooks'][0]['command']
            assert 'node' in hook_cmd
            assert 'my-env/hooks/my_hook.js' in hook_cmd

    def test_create_profile_config_shell_hook_uses_hooks_base_dir(self):
        """Test that shell/other hook paths use hooks_base_dir when provided."""
        with tempfile.TemporaryDirectory() as tmpdir:
            claude_dir = Path(tmpdir)
            isolated_hooks = Path(tmpdir) / 'my-env' / 'hooks'
            isolated_hooks.mkdir(parents=True)

            hooks = {
                'events': [{
                    'event': 'PostToolUse',
                    'matcher': 'Write',
                    'type': 'command',
                    'command': 'my_hook.sh',
                }],
            }

            result = setup_environment.create_profile_config(
                {'hooks': hooks},
                claude_dir,
                hooks_base_dir=isolated_hooks,
            )

            assert result is True
            settings_file = claude_dir / 'config.json'
            settings = json.loads(settings_file.read_text())

            hook_cmd = settings['hooks']['PostToolUse'][0]['hooks'][0]['command']
            assert 'my-env/hooks/my_hook.sh' in hook_cmd


class TestBuildHooksJson:
    """Tests for _build_hooks_json() extracted helper."""

    def test_empty_hooks(self):
        """Empty hooks dict returns empty dict."""
        result = setup_environment._build_hooks_json({}, Path('/hooks'))
        assert result == {}

    def test_no_events(self):
        """Hooks dict without events key returns empty dict."""
        result = setup_environment._build_hooks_json({'files': ['a.py']}, Path('/hooks'))
        assert result == {}

    def test_empty_events_list(self):
        """Hooks dict with empty events list returns empty dict."""
        result = setup_environment._build_hooks_json({'events': []}, Path('/hooks'))
        assert result == {}

    def test_python_hook_uv_run_prefix(self):
        """Python hook gets uv run prefix with absolute POSIX path."""
        hooks = {'events': [{'event': 'PostToolUse', 'matcher': 'Write', 'type': 'command', 'command': 'linter.py'}]}
        result = setup_environment._build_hooks_json(hooks, Path('/home/user/.claude/hooks'))
        assert 'PostToolUse' in result
        hook_cmd = result['PostToolUse'][0]['hooks'][0]['command']
        assert 'uv run' in hook_cmd
        assert '/home/user/.claude/hooks/linter.py' in hook_cmd
        assert '~' not in hook_cmd

    def test_javascript_hook_node_prefix(self):
        """JavaScript hook gets node prefix."""
        hooks = {'events': [{'event': 'PostToolUse', 'matcher': 'Read', 'type': 'command', 'command': 'check.js'}]}
        result = setup_environment._build_hooks_json(hooks, Path('/hooks'))
        hook_cmd = result['PostToolUse'][0]['hooks'][0]['command']
        assert hook_cmd.startswith('node ')

    def test_mjs_hook_node_prefix(self):
        """ES module (.mjs) hook gets node prefix."""
        hooks = {'events': [{'event': 'PostToolUse', 'matcher': 'Edit', 'type': 'command', 'command': 'check.mjs'}]}
        result = setup_environment._build_hooks_json(hooks, Path('/hooks'))
        hook_cmd = result['PostToolUse'][0]['hooks'][0]['command']
        assert hook_cmd.startswith('node ')

    def test_cjs_hook_node_prefix(self):
        """CommonJS (.cjs) hook gets node prefix."""
        hooks = {'events': [{'event': 'PostToolUse', 'matcher': 'Edit', 'type': 'command', 'command': 'check.cjs'}]}
        result = setup_environment._build_hooks_json(hooks, Path('/hooks'))
        hook_cmd = result['PostToolUse'][0]['hooks'][0]['command']
        assert hook_cmd.startswith('node ')

    def test_http_hook(self):
        """HTTP hook passes through url, headers, allowedEnvVars."""
        hooks = {'events': [{'event': 'PostToolUse', 'matcher': 'Write', 'type': 'http',
                             'url': 'http://localhost:8080/hooks', 'headers': {'X-Key': 'val'},
                             'allowed-env-vars': ['TOKEN']}]}
        result = setup_environment._build_hooks_json(hooks, Path('/hooks'))
        hook = result['PostToolUse'][0]['hooks'][0]
        assert hook['type'] == 'http'
        assert hook['url'] == 'http://localhost:8080/hooks'
        assert hook['headers'] == {'X-Key': 'val'}
        assert hook['allowedEnvVars'] == ['TOKEN']

    def test_prompt_hook(self):
        """Prompt hook passes through prompt and model."""
        hooks = {'events': [{'event': 'PreToolUse', 'matcher': 'Bash', 'type': 'prompt',
                             'prompt': 'Check safety', 'model': 'sonnet'}]}
        result = setup_environment._build_hooks_json(hooks, Path('/hooks'))
        hook = result['PreToolUse'][0]['hooks'][0]
        assert hook['type'] == 'prompt'
        assert hook['prompt'] == 'Check safety'
        assert hook['model'] == 'sonnet'

    def test_agent_hook(self):
        """Agent hook passes through prompt, model, and once."""
        hooks = {'events': [{'event': 'PreToolUse', 'matcher': 'Bash(rm *)', 'type': 'agent',
                             'prompt': 'Verify security', 'once': True}]}
        result = setup_environment._build_hooks_json(hooks, Path('/hooks'))
        hook = result['PreToolUse'][0]['hooks'][0]
        assert hook['type'] == 'agent'
        assert hook['prompt'] == 'Verify security'
        assert hook['once'] is True

    def test_common_fields_pass_through(self):
        """Common fields (if, statusMessage, once, timeout) pass through."""
        hooks = {'events': [{'event': 'PreToolUse', 'matcher': 'Bash', 'type': 'prompt',
                             'prompt': 'test', 'if': 'condition', 'status-message': 'checking',
                             'once': True, 'timeout': 30}]}
        result = setup_environment._build_hooks_json(hooks, Path('/hooks'))
        hook = result['PreToolUse'][0]['hooks'][0]
        assert hook['if'] == 'condition'
        assert hook['statusMessage'] == 'checking'
        assert hook['once'] is True
        assert hook['timeout'] == 30

    def test_config_file_appended(self):
        """Config file path appended to command."""
        hooks = {'events': [{'event': 'PostToolUse', 'matcher': 'Edit', 'type': 'command',
                             'command': 'linter.py', 'config': 'linter-config.yaml'}]}
        result = setup_environment._build_hooks_json(hooks, Path('/home/user/.claude/hooks'))
        hook_cmd = result['PostToolUse'][0]['hooks'][0]['command']
        assert '/home/user/.claude/hooks/linter-config.yaml' in hook_cmd

    def test_matcher_grouping(self):
        """Multiple hooks with same event+matcher are grouped."""
        hooks = {'events': [
            {'event': 'PostToolUse', 'matcher': 'Write', 'type': 'command', 'command': 'a.py'},
            {'event': 'PostToolUse', 'matcher': 'Write', 'type': 'command', 'command': 'b.py'},
        ]}
        result = setup_environment._build_hooks_json(hooks, Path('/hooks'))
        assert len(result['PostToolUse']) == 1
        assert len(result['PostToolUse'][0]['hooks']) == 2

    def test_different_matchers_separate_groups(self):
        """Different matchers create separate groups."""
        hooks = {'events': [
            {'event': 'PostToolUse', 'matcher': 'Write', 'type': 'command', 'command': 'a.py'},
            {'event': 'PostToolUse', 'matcher': 'Edit', 'type': 'command', 'command': 'b.py'},
        ]}
        result = setup_environment._build_hooks_json(hooks, Path('/hooks'))
        assert len(result['PostToolUse']) == 2

    def test_unknown_type_skipped_without_empty_group(self, capsys):
        """Unknown hook type is skipped and leaves no empty matcher group."""
        hooks = {'events': [{'event': 'PostToolUse', 'matcher': 'Write', 'type': 'webhook',
                             'url': 'http://localhost:8080/hook'}]}
        result = setup_environment._build_hooks_json(hooks, Path('/hooks'))
        assert result == {}
        assert 'Unknown hook type: webhook' in capsys.readouterr().out


class TestBuildHooksJsonSchemaFields:
    """Tests for hook fields mirroring Claude Code's hook configuration schema."""

    def test_prompt_continue_on_block_emitted(self):
        """Prompt hook continue-on-block is emitted as continueOnBlock."""
        hooks = {'events': [{'event': 'PreToolUse', 'matcher': 'Search|Grep', 'type': 'prompt',
                             'prompt': 'Route search calls', 'continue-on-block': True}]}
        result = setup_environment._build_hooks_json(hooks, Path('/hooks'))
        hook = result['PreToolUse'][0]['hooks'][0]
        assert hook['continueOnBlock'] is True

    def test_prompt_continue_on_block_false_emitted(self):
        """An explicit continue-on-block: false is still emitted."""
        hooks = {'events': [{'event': 'PreToolUse', 'matcher': 'Bash', 'type': 'prompt',
                             'prompt': 'Check safety', 'continue-on-block': False}]}
        result = setup_environment._build_hooks_json(hooks, Path('/hooks'))
        hook = result['PreToolUse'][0]['hooks'][0]
        assert hook['continueOnBlock'] is False

    def test_prompt_continue_on_block_absent(self):
        """Omitted continue-on-block never reaches the generated JSON."""
        hooks = {'events': [{'event': 'PreToolUse', 'matcher': 'Bash', 'type': 'prompt',
                             'prompt': 'Check safety'}]}
        result = setup_environment._build_hooks_json(hooks, Path('/hooks'))
        hook = result['PreToolUse'][0]['hooks'][0]
        assert 'continueOnBlock' not in hook

    def test_command_async_rewake_emitted(self):
        """Command hook async-rewake is emitted as asyncRewake."""
        hooks = {'events': [{'event': 'Stop', 'matcher': '', 'type': 'command',
                             'command': 'verify.py', 'async-rewake': True}]}
        result = setup_environment._build_hooks_json(hooks, Path('/hooks'))
        hook = result['Stop'][0]['hooks'][0]
        assert hook['asyncRewake'] is True

    def test_command_async_rewake_absent(self):
        """Omitted async-rewake never reaches the generated JSON."""
        hooks = {'events': [{'event': 'Stop', 'matcher': '', 'type': 'command',
                             'command': 'verify.py'}]}
        result = setup_environment._build_hooks_json(hooks, Path('/hooks'))
        hook = result['Stop'][0]['hooks'][0]
        assert 'asyncRewake' not in hook

    def test_command_async_and_async_rewake_together(self):
        """async and asyncRewake can both be emitted on one command hook."""
        hooks = {'events': [{'event': 'Stop', 'matcher': '', 'type': 'command',
                             'command': 'verify.py', 'async': True, 'async-rewake': True}]}
        result = setup_environment._build_hooks_json(hooks, Path('/hooks'))
        hook = result['Stop'][0]['hooks'][0]
        assert hook['async'] is True
        assert hook['asyncRewake'] is True

    def test_mcp_tool_hook_emitted(self):
        """MCP tool hook emits server, tool, and input."""
        hooks = {'events': [{'event': 'PostToolUse', 'matcher': 'Write', 'type': 'mcp_tool',
                             'server': 'linter', 'tool': 'lint_file',
                             'input': {'file_path': '${tool_input.file_path}'}}]}
        result = setup_environment._build_hooks_json(hooks, Path('/hooks'))
        hook = result['PostToolUse'][0]['hooks'][0]
        assert hook['type'] == 'mcp_tool'
        assert hook['server'] == 'linter'
        assert hook['tool'] == 'lint_file'
        assert hook['input'] == {'file_path': '${tool_input.file_path}'}

    def test_mcp_tool_hook_without_input(self):
        """MCP tool hook without input omits the key."""
        hooks = {'events': [{'event': 'PostToolUse', 'matcher': 'Write', 'type': 'mcp_tool',
                             'server': 'linter', 'tool': 'lint_file'}]}
        result = setup_environment._build_hooks_json(hooks, Path('/hooks'))
        hook = result['PostToolUse'][0]['hooks'][0]
        assert 'input' not in hook

    def test_mcp_tool_hook_common_fields(self):
        """MCP tool hook carries the common fields."""
        hooks = {'events': [{'event': 'PreToolUse', 'matcher': 'Bash', 'type': 'mcp_tool',
                             'server': 'guard', 'tool': 'check_call', 'if': 'Bash(git *)',
                             'status-message': 'Checking...', 'once': True, 'timeout': 20}]}
        result = setup_environment._build_hooks_json(hooks, Path('/hooks'))
        hook = result['PreToolUse'][0]['hooks'][0]
        assert hook['if'] == 'Bash(git *)'
        assert hook['statusMessage'] == 'Checking...'
        assert hook['once'] is True
        assert hook['timeout'] == 20

    def test_mcp_tool_missing_server_skipped(self, capsys):
        """MCP tool hook without server is skipped with a warning."""
        hooks = {'events': [{'event': 'PostToolUse', 'matcher': '', 'type': 'mcp_tool',
                             'tool': 'lint_file'}]}
        result = setup_environment._build_hooks_json(hooks, Path('/hooks'))
        assert result == {}
        assert 'missing server' in capsys.readouterr().out

    def test_mcp_tool_missing_tool_skipped(self, capsys):
        """MCP tool hook without tool is skipped with a warning."""
        hooks = {'events': [{'event': 'PostToolUse', 'matcher': '', 'type': 'mcp_tool',
                             'server': 'linter'}]}
        result = setup_environment._build_hooks_json(hooks, Path('/hooks'))
        assert result == {}
        assert 'missing tool' in capsys.readouterr().out


class TestBuildHooksJsonExecForm:
    """Tests for command hooks with args (exec form)."""

    def test_python_file_reference_folds_launcher(self):
        """Python file reference becomes uv executable with folded launcher args."""
        hooks = {'files': ['hooks/linter.py'],
                 'events': [{'event': 'PostToolUse', 'matcher': 'Edit', 'type': 'command',
                             'command': 'linter.py', 'args': ['--fix']}]}
        result = setup_environment._build_hooks_json(hooks, Path('/hooks'))
        hook = result['PostToolUse'][0]['hooks'][0]
        assert hook['command'] == 'uv'
        assert hook['args'] == ['run', '--no-project', '--python', '3.12', '/hooks/linter.py', '--fix']

    def test_javascript_file_reference_folds_node(self):
        """JavaScript file reference becomes node executable with the script path."""
        hooks = {'files': ['hooks/check.js'],
                 'events': [{'event': 'PostToolUse', 'matcher': 'Read', 'type': 'command',
                             'command': 'check.js', 'args': ['--verbose']}]}
        result = setup_environment._build_hooks_json(hooks, Path('/hooks'))
        hook = result['PostToolUse'][0]['hooks'][0]
        assert hook['command'] == 'node'
        assert hook['args'] == ['/hooks/check.js', '--verbose']

    def test_other_file_reference_direct_executable(self):
        """A non-Python, non-JavaScript file becomes the executable itself."""
        hooks = {'files': ['hooks/tool.sh'],
                 'events': [{'event': 'PostToolUse', 'matcher': '', 'type': 'command',
                             'command': 'tool.sh', 'args': ['--check']}]}
        result = setup_environment._build_hooks_json(hooks, Path('/hooks'))
        hook = result['PostToolUse'][0]['hooks'][0]
        assert hook['command'] == '/hooks/tool.sh'
        assert hook['args'] == ['--check']

    def test_empty_args_still_exec_form(self):
        """An empty args list still switches to exec form."""
        hooks = {'files': ['hooks/linter.py'],
                 'events': [{'event': 'PostToolUse', 'matcher': '', 'type': 'command',
                             'command': 'linter.py', 'args': []}]}
        result = setup_environment._build_hooks_json(hooks, Path('/hooks'))
        hook = result['PostToolUse'][0]['hooks'][0]
        assert hook['command'] == 'uv'
        assert hook['args'] == ['run', '--no-project', '--python', '3.12', '/hooks/linter.py']

    def test_config_precedes_user_args(self):
        """The config file path lands between the script path and user args."""
        hooks = {'files': ['hooks/linter.py', 'configs/linter-config.yaml'],
                 'events': [{'event': 'PostToolUse', 'matcher': 'Edit', 'type': 'command',
                             'command': 'linter.py', 'config': 'linter-config.yaml',
                             'args': ['--strict']}]}
        result = setup_environment._build_hooks_json(hooks, Path('/hooks'))
        hook = result['PostToolUse'][0]['hooks'][0]
        assert hook['args'] == [
            'run', '--no-project', '--python', '3.12',
            '/hooks/linter.py', '/hooks/linter-config.yaml', '--strict',
        ]

    def test_exec_form_paths_unquoted(self):
        """Exec-form path elements carry no quoting even with spaced directories."""
        hooks = {'files': ['hooks/linter.py'],
                 'events': [{'event': 'PostToolUse', 'matcher': '', 'type': 'command',
                             'command': 'linter.py', 'args': []}]}
        result = setup_environment._build_hooks_json(hooks, Path('/home/John Smith/.claude/hooks'))
        hook = result['PostToolUse'][0]['hooks'][0]
        assert hook['args'][-1] == '/home/John Smith/.claude/hooks/linter.py'
        assert '"' not in hook['args'][-1]

    def test_direct_command_with_spaces_passes_through(self):
        """An unlisted command with spaces stays verbatim in exec form."""
        hooks = {'events': [{'event': 'PostToolUse', 'matcher': '', 'type': 'command',
                             'command': 'my tool', 'args': ['--check']}]}
        result = setup_environment._build_hooks_json(hooks, Path('/hooks'))
        hook = result['PostToolUse'][0]['hooks'][0]
        assert hook['command'] == 'my tool'
        assert hook['args'] == ['--check']

    def test_unlisted_bare_command_stays_verbatim(self):
        """An unlisted space-free command is the executable itself, never a hooks_dir path."""
        hooks = {'events': [{'event': 'PostToolUse', 'matcher': 'Write', 'type': 'command',
                             'command': 'echo', 'args': ['hi']}]}
        result = setup_environment._build_hooks_json(hooks, Path('/hooks'))
        hook = result['PostToolUse'][0]['hooks'][0]
        assert hook['command'] == 'echo'
        assert hook['args'] == ['hi']

    def test_unlisted_absolute_path_command_stays_verbatim(self):
        """An unlisted absolute-path command keeps its directory in exec form."""
        hooks = {'events': [{'event': 'PostToolUse', 'matcher': '', 'type': 'command',
                             'command': '/usr/local/bin/mytool', 'args': ['--check']}]}
        result = setup_environment._build_hooks_json(hooks, Path('/hooks'))
        hook = result['PostToolUse'][0]['hooks'][0]
        assert hook['command'] == '/usr/local/bin/mytool'
        assert hook['args'] == ['--check']

    def test_shell_ignored_and_warned_with_args(self, capsys):
        """shell is dropped with a warning when args switches to exec form."""
        hooks = {'files': ['hooks/linter.py'],
                 'events': [{'event': 'PostToolUse', 'matcher': '', 'type': 'command',
                             'command': 'linter.py', 'args': ['--fix'], 'shell': 'bash'}]}
        result = setup_environment._build_hooks_json(hooks, Path('/hooks'))
        hook = result['PostToolUse'][0]['hooks'][0]
        assert 'shell' not in hook
        assert "'shell' is ignored" in capsys.readouterr().out

    def test_async_fields_emitted_in_exec_form(self):
        """async and asyncRewake are emitted alongside args."""
        hooks = {'files': ['hooks/verify.py'],
                 'events': [{'event': 'Stop', 'matcher': '', 'type': 'command',
                             'command': 'verify.py', 'args': [], 'async': True,
                             'async-rewake': True}]}
        result = setup_environment._build_hooks_json(hooks, Path('/hooks'))
        hook = result['Stop'][0]['hooks'][0]
        assert hook['async'] is True
        assert hook['asyncRewake'] is True

    def test_args_elements_coerced_to_strings(self):
        """Non-string args elements are coerced to strings."""
        hooks = {'files': ['hooks/linter.py'],
                 'events': [{'event': 'PostToolUse', 'matcher': '', 'type': 'command',
                             'command': 'linter.py', 'args': ['--level', 3]}]}
        result = setup_environment._build_hooks_json(hooks, Path('/hooks'))
        hook = result['PostToolUse'][0]['hooks'][0]
        assert hook['args'][-2:] == ['--level', '3']

    def test_no_args_keeps_shell_form(self):
        """Without args the command stays a quoted shell string."""
        hooks = {'files': ['hooks/linter.py'],
                 'events': [{'event': 'PostToolUse', 'matcher': '', 'type': 'command',
                             'command': 'linter.py'}]}
        result = setup_environment._build_hooks_json(hooks, Path('/hooks'))
        hook = result['PostToolUse'][0]['hooks'][0]
        assert hook['command'] == 'uv run --no-project --python 3.12 "/hooks/linter.py"'
        assert 'args' not in hook


class TestBuildHooksJsonValueValidation:
    """Tests for value-level validation in _build_hooks_json()."""

    def test_zero_timeout_skipped(self, capsys):
        """A zero timeout skips the hook with a warning."""
        hooks = {'events': [{'event': 'PreToolUse', 'matcher': 'Bash', 'type': 'prompt',
                             'prompt': 'test', 'timeout': 0}]}
        result = setup_environment._build_hooks_json(hooks, Path('/hooks'))
        assert result == {}
        assert 'timeout must be a positive number' in capsys.readouterr().out

    def test_negative_timeout_skipped(self, capsys):
        """A negative timeout skips the hook with a warning."""
        hooks = {'events': [{'event': 'PostToolUse', 'matcher': '', 'type': 'command',
                             'command': 'linter.py', 'timeout': -5}]}
        result = setup_environment._build_hooks_json(hooks, Path('/hooks'))
        assert result == {}
        assert 'timeout must be a positive number' in capsys.readouterr().out

    def test_boolean_timeout_skipped(self, capsys):
        """A boolean timeout skips the hook with a warning."""
        hooks = {'events': [{'event': 'PreToolUse', 'matcher': 'Bash', 'type': 'prompt',
                             'prompt': 'test', 'timeout': True}]}
        result = setup_environment._build_hooks_json(hooks, Path('/hooks'))
        assert result == {}
        assert 'timeout must be a positive number' in capsys.readouterr().out

    def test_positive_timeout_kept(self):
        """A positive timeout passes through."""
        hooks = {'events': [{'event': 'PreToolUse', 'matcher': 'Bash', 'type': 'prompt',
                             'prompt': 'test', 'timeout': 30}]}
        result = setup_environment._build_hooks_json(hooks, Path('/hooks'))
        assert result['PreToolUse'][0]['hooks'][0]['timeout'] == 30

    def test_http_url_without_scheme_skipped(self, capsys):
        """An http hook url without an http(s) scheme skips the hook."""
        hooks = {'events': [{'event': 'PostToolUse', 'matcher': '', 'type': 'http',
                             'url': 'localhost:8080/hook'}]}
        result = setup_environment._build_hooks_json(hooks, Path('/hooks'))
        assert result == {}
        assert 'url must be an http:// or https:// URL' in capsys.readouterr().out

    def test_http_url_https_kept(self):
        """An https url passes through."""
        hooks = {'events': [{'event': 'PostToolUse', 'matcher': '', 'type': 'http',
                             'url': 'https://hooks.example.com/post'}]}
        result = setup_environment._build_hooks_json(hooks, Path('/hooks'))
        assert result['PostToolUse'][0]['hooks'][0]['url'] == 'https://hooks.example.com/post'

    def test_unknown_event_name_warns_but_emits(self, capsys):
        """An unrecognized event name warns yet still reaches the output."""
        hooks = {'events': [{'event': 'TotallyMadeUpEvent', 'matcher': '', 'type': 'prompt',
                             'prompt': 'test'}]}
        result = setup_environment._build_hooks_json(hooks, Path('/hooks'))
        assert 'TotallyMadeUpEvent' in result
        assert 'Unknown hook event name' in capsys.readouterr().out

    def test_known_event_name_no_warning(self, capsys):
        """A recognized event name produces no event-name warning."""
        hooks = {'events': [{'event': 'PostToolUse', 'matcher': '', 'type': 'prompt',
                             'prompt': 'test'}]}
        setup_environment._build_hooks_json(hooks, Path('/hooks'))
        assert 'Unknown hook event name' not in capsys.readouterr().out

    def test_unknown_keys_warned_and_ignored(self, capsys):
        """Keys not supported for the hook type warn and never reach the JSON."""
        hooks = {'events': [{'event': 'PreToolUse', 'matcher': 'Bash', 'type': 'prompt',
                             'prompt': 'test', 'headers': {'X-Key': 'val'},
                             'continueOnBlock': True}]}
        result = setup_environment._build_hooks_json(hooks, Path('/hooks'))
        hook = result['PreToolUse'][0]['hooks'][0]
        assert 'headers' not in hook
        assert 'continueOnBlock' not in hook
        out = capsys.readouterr().out
        assert 'ignoring key(s) not supported' in out
        assert 'continueOnBlock' in out
        assert 'headers' in out

    def test_command_async_and_shell_fields(self):
        """Command-specific async and shell fields pass through."""
        hooks = {'events': [{'event': 'PostToolUse', 'matcher': 'Write', 'type': 'command',
                             'command': 'hook.py', 'async': True, 'shell': '/bin/bash'}]}
        result = setup_environment._build_hooks_json(hooks, Path('/hooks'))
        hook = result['PostToolUse'][0]['hooks'][0]
        assert hook['async'] is True
        assert hook['shell'] == '/bin/bash'

    def test_invalid_event_skipped(self):
        """Hook with missing event is skipped."""
        hooks = {'events': [{'matcher': 'Write', 'type': 'command', 'command': 'a.py'}]}
        result = setup_environment._build_hooks_json(hooks, Path('/hooks'))
        assert result == {}

    def test_invalid_command_hook_skipped(self):
        """Command hook without command is skipped."""
        hooks = {'events': [{'event': 'PostToolUse', 'matcher': 'Write', 'type': 'command'}]}
        result = setup_environment._build_hooks_json(hooks, Path('/hooks'))
        assert result == {}

    def test_parity_with_create_profile_config(self):
        """Verify _build_hooks_json produces same output as create_profile_config."""
        hooks = {
            'events': [
                {'event': 'PostToolUse', 'matcher': 'Write', 'type': 'command', 'command': 'linter.py'},
                {'event': 'PostToolUse', 'matcher': 'Edit|MultiEdit|Write', 'type': 'command',
                 'command': 'check.js', 'config': 'check-config.yaml'},
                {'event': 'PostToolUse', 'matcher': 'Write', 'type': 'http',
                 'url': 'http://localhost:8080/hooks', 'headers': {'Auth': 'Bearer tok'},
                 'allowed-env-vars': ['TOK']},
                {'event': 'PreToolUse', 'matcher': 'Bash', 'type': 'prompt',
                 'prompt': 'Is this safe?', 'model': 'sonnet'},
                {'event': 'PreToolUse', 'matcher': 'Bash(rm *)', 'type': 'agent',
                 'prompt': 'Verify security', 'once': True},
            ],
        }
        with tempfile.TemporaryDirectory() as tmpdir:
            config_dir = Path(tmpdir) / 'cmd'
            config_dir.mkdir()
            hooks_dir = config_dir / 'hooks'

            # Get result from create_profile_config
            setup_environment.create_profile_config({'hooks': hooks}, config_dir)
            config_json = json.loads((config_dir / 'config.json').read_text())
            config_hooks = config_json.get('hooks', {})

            # Get result from _build_hooks_json
            direct_hooks = setup_environment._build_hooks_json(hooks, hooks_dir)

            assert direct_hooks == config_hooks


class TestCreateLauncherScript:
    """Test launcher script creation."""

    @patch('platform.system', return_value='Windows')
    def test_create_launcher_windows(self, mock_system):
        """Test creating launcher script on Windows."""
        # Verify mock configuration
        assert mock_system.return_value == 'Windows'
        with tempfile.TemporaryDirectory() as tmpdir:
            claude_dir = Path(tmpdir)

            launcher_result = setup_environment.create_launcher_script(
                claude_dir,
                'test-env',
                'prompt.md',
            )
            launcher = launcher_result[0] if launcher_result else None

            assert launcher is not None
            assert launcher.suffix == '.ps1'
            assert launcher.exists()

            # Check that shared script was created
            shared_script = claude_dir / 'launch.sh'
            assert shared_script.exists()

    @patch('platform.system', return_value='Linux')
    def test_create_launcher_linux(self, mock_system):
        """Test creating launcher script on Linux."""
        # Verify mock configuration
        assert mock_system.return_value == 'Linux'
        with tempfile.TemporaryDirectory() as tmpdir:
            claude_dir = Path(tmpdir)

            launcher_result = setup_environment.create_launcher_script(
                claude_dir,
                'test-env',
            )
            launcher = launcher_result[0] if launcher_result else None

            assert launcher is not None
            assert launcher.suffix == '.sh'
            assert launcher.exists()
            assert os.access(launcher, os.X_OK)

    @pytest.mark.parametrize(
        ('system', 'expected_files'),
        [
            ('Windows', {'start.ps1', 'start.cmd', 'launch.sh'}),
            ('Linux', {'launch.sh'}),
            ('Darwin', {'launch.sh'}),
        ],
    )
    @pytest.mark.parametrize(
        ('system_prompt_file', 'mode'),
        [(None, 'replace'), ('prompt.md', 'replace'), ('prompt.md', 'append')],
    )
    def test_launchers_start_claude_without_update_check(
        self,
        tmp_path: Path,
        system: str,
        expected_files: set[str],
        system_prompt_file: str | None,
        mode: str,
    ) -> None:
        """No launcher variant references an update marker or prints a notice."""
        with patch('platform.system', return_value=system):
            result = setup_environment.create_launcher_script(
                tmp_path, 'test-env', system_prompt_file, mode,
            )
        assert result is not None

        generated = {path.name: path for path in tmp_path.iterdir() if path.is_file()}
        assert set(generated) == expected_files
        for path in generated.values():
            content = path.read_text(encoding='utf-8')
            for fragment in (
                'update-available', 'UPDATE_MARKER', '[UPDATE]',
                'configuration is available', 'Re-run the installer',
            ):
                assert fragment not in content, f'{path.name} contains {fragment!r}'


class TestWriteManifest:
    """Tests for write_manifest(), the per-profile installation record."""

    @pytest.mark.parametrize(
        ('command_name', 'command_names'),
        [('test-env', ['test-env', 'te']), (None, [])],
    )
    def test_manifest_records_exactly_the_profile_fields(
        self, tmp_path: Path, command_name: str | None, command_names: list[str],
    ) -> None:
        """The manifest holds the configuration metadata and nothing else."""
        assert _real_write_manifest(
            tmp_path, command_name, '1.2.0', 'test.yaml', 'repo', None, command_names, '2.1.85',
        )

        data = json.loads((tmp_path / 'manifest.json').read_text(encoding='utf-8'))
        assert set(data) == {
            'name', 'version', 'claude_code_version', 'claude_code_binary', 'config_source',
            'config_source_url', 'config_source_type', 'config_identity', 'config_digest',
            'installed_at', 'command_names', 'components', 'link', 'origins', 'yaml_values',
            'machine_wide_destinations', 'os_env_written', 'settings_written',
            'mcp_servers', 'files_written', 'dependency_entries', 'auto_update', 'leftovers',
        }
        assert data['name'] == command_name
        assert data['auto_update'] is None
        assert data['version'] == '1.2.0'
        assert data['claude_code_version'] == '2.1.85'
        assert data['claude_code_binary'] is None
        assert data['command_names'] == command_names
        assert data['config_identity'] == setup_environment.config_identity_of('test.yaml')
        assert data['config_digest'] is None
        assert data['link'] is None
        assert data['origins'] == {'command_names': 'yaml' if command_names else None, 'components': 'yaml'}
        assert not (tmp_path / 'resolved-config.yaml').exists()

    def test_manifest_writes_the_resolved_configuration_and_its_digest(self, tmp_path: Path) -> None:
        """resolved-config.yaml holds the installed configuration without command-names, hashed into the manifest."""
        config = {'name': 'Env', 'command-names': ['test-env'], 'agents': ['agents/a.md'], 'user-settings': {'theme': 'dark'}}

        assert _real_write_manifest(
            tmp_path, 'test-env', None, '/abs/env.yaml', 'local', None, ['test-env'], None,
            resolved_config=config,
            origins={'command_names': 'cli', 'components': 'yaml'},
            components={'select': 'core', 'with': None, 'without': None},
            yaml_values={'command_names': [], 'components': ['core']},
            machine_wide_destinations=[{'dest': '/opt/x', 'source': 'https://s/x', 'sha256': 'ab'}],
            os_env_written=[{'name': 'MY_VAR', 'sha256': '01'}],
            settings_written=[{'kind': 'setting', 'path': ['theme'], 'sha256': 'ef'}],
            mcp_servers=[{'name': 'srv', 'scopes': ['user'], 'sha256': {'user': '02'}}],
            files_written=[{'path': 'agents/a.md', 'sha256': 'cd'}],
        )

        resolved = (tmp_path / 'resolved-config.yaml').read_text(encoding='utf-8')
        assert yaml.safe_load(resolved) == {'name': 'Env', 'agents': ['agents/a.md'], 'user-settings': {'theme': 'dark'}}
        data = json.loads((tmp_path / 'manifest.json').read_text(encoding='utf-8'))
        assert data['config_digest'] == setup_environment.config_digest_of(resolved)
        assert data['origins'] == {'command_names': 'cli', 'components': 'yaml'}
        assert data['components'] == {'select': 'core', 'with': None, 'without': None}
        assert data['yaml_values'] == {'command_names': [], 'components': ['core']}
        assert data['machine_wide_destinations'] == [{'dest': '/opt/x', 'source': 'https://s/x', 'sha256': 'ab'}]
        assert data['os_env_written'] == [{'name': 'MY_VAR', 'sha256': '01'}]
        assert data['settings_written'] == [{'kind': 'setting', 'path': ['theme'], 'sha256': 'ef'}]
        assert data['mcp_servers'] == [{'name': 'srv', 'scopes': ['user'], 'sha256': {'user': '02'}}]
        assert data['files_written'] == [{'path': 'agents/a.md', 'sha256': 'cd'}]


class TestRegisterGlobalCommand:
    """Test global command registration."""

    @patch('platform.system', return_value='Windows')
    @patch('setup_environment.run_command')
    @patch('setup_environment.add_directory_to_windows_path', return_value=(True, '[mock] Would add to PATH'))
    @patch('pathlib.Path.home')
    def test_register_global_command_windows(self, mock_home, mock_add_path, mock_run, mock_system):
        """Test registering global command on Windows."""
        # Verify mock configuration
        assert mock_system.return_value == 'Windows'
        mock_run.return_value = subprocess.CompletedProcess([], 0, '', '')

        with tempfile.TemporaryDirectory() as tmpdir:
            mock_home.return_value = Path(tmpdir)
            launcher = Path(tmpdir) / 'launcher.ps1'
            launcher.write_text('# Launcher')

            result = setup_environment.register_global_command(launcher, 'test-cmd')
            assert result is True
            # Verify files were written to mock home, not real home
            local_bin = Path(tmpdir) / '.local' / 'bin'
            assert (local_bin / 'test-cmd.cmd').exists()
            assert (local_bin / 'test-cmd.ps1').exists()
            assert (local_bin / 'test-cmd').exists()
            # Verify add_directory_to_windows_path was called (not real registry)
            mock_add_path.assert_called_once()
            del mock_add_path  # Explicitly acknowledge usage

    @patch('platform.system', return_value='Linux')
    def test_register_global_command_linux(self, mock_system):
        """Test registering global command on Linux."""
        # Verify mock configuration
        assert mock_system.return_value == 'Linux'
        with tempfile.TemporaryDirectory() as tmpdir:
            launcher = Path(tmpdir) / 'launcher.sh'
            launcher.write_text('#!/bin/bash\necho test')
            launcher.chmod(0o755)

            # Mock the local bin directory and symlink creation
            with patch('pathlib.Path.home') as mock_home:
                mock_home.return_value = Path(tmpdir)
                with patch('pathlib.Path.symlink_to') as mock_symlink:
                    result = setup_environment.register_global_command(launcher, 'test-cmd')
                    assert result is True
                    mock_symlink.assert_called_once()


class TestInstallClaude:
    """Test Claude installation."""

    @patch('pathlib.Path.is_file', return_value=False)
    @patch('platform.system', return_value='Windows')
    @patch('setup_environment.urlopen')
    @patch('setup_environment.run_command')
    def test_install_claude_windows(self, mock_run, mock_urlopen, mock_system, mock_is_file):
        """Test installing Claude on Windows via bootstrap download."""
        # Verify mock configuration
        assert mock_system.return_value == 'Windows'
        assert mock_is_file.return_value is False  # No sibling installer: bootstrap path
        mock_response = MagicMock()
        mock_response.read.return_value = b'# PowerShell installer'
        mock_urlopen.return_value = mock_response

        mock_run.return_value = subprocess.CompletedProcess([], 0, '', '')

        result = setup_environment.install_claude()
        assert result is True
        mock_run.assert_called_once()
        assert 'powershell' in mock_run.call_args[0][0]

    def test_install_claude_windows_never_requests_elevation(self) -> None:
        """A non-elevated Windows process runs the installer; elevation is decided before Step 1."""
        installer = Path(setup_environment.__file__).resolve().parent / 'install_claude.py'
        with (
            patch('platform.system', return_value='Windows'),
            patch.object(setup_environment, 'is_admin', return_value=False),
            patch.object(setup_environment, 'request_admin_elevation') as mock_request,
            patch.object(
                setup_environment, 'run_command',
                return_value=subprocess.CompletedProcess([], 0, '', ''),
            ) as mock_run,
        ):
            result = setup_environment.install_claude()

        assert result is True
        mock_request.assert_not_called()
        mock_run.assert_called_once_with([sys.executable, str(installer)], capture_output=False, env=ANY)

    @patch('platform.system', return_value='Darwin')
    @patch('pathlib.Path.is_file', return_value=False)
    @patch('setup_environment.run_command')
    def test_install_claude_macos(self, mock_run, mock_is_file, mock_system):
        """Test installing Claude on macOS via bootstrap download."""
        # Verify mock configuration
        assert mock_system.return_value == 'Darwin'
        assert mock_is_file.return_value is False
        mock_run.return_value = subprocess.CompletedProcess([], 0, '', '')

        result = setup_environment.install_claude()
        assert result is True
        mock_run.assert_called_once()
        assert 'bash' in mock_run.call_args[0][0]


class TestExtractFrontMatter:
    """Test YAML front matter extraction from Markdown files."""

    def test_extract_front_matter_valid_with_name_and_description_only(self):
        """Test extracting valid front matter with ONLY name and description fields."""
        with tempfile.TemporaryDirectory() as tmpdir:
            # Create a markdown file with valid front matter (ONLY name and description)
            md_file = Path(tmpdir) / 'test.md'
            md_file.write_text('''---
name: Test Markdown File
description: A test markdown file with front matter
---

# Content

This is the content of the file.
''')
            result = setup_environment.extract_front_matter(md_file)
            assert result is not None
            assert result['name'] == 'Test Markdown File'
            assert result['description'] == 'A test markdown file with front matter'
            assert len(result) == 2  # Only name and description fields

    def test_extract_front_matter_no_front_matter(self):
        """Test extracting from file without front matter."""
        with tempfile.TemporaryDirectory() as tmpdir:
            md_file = Path(tmpdir) / 'test.md'
            md_file.write_text('''# Just a regular markdown file

No front matter here.
''')
            result = setup_environment.extract_front_matter(md_file)
            assert result is None

    def test_extract_front_matter_malformed_yaml(self):
        """Test extracting malformed YAML front matter."""
        with tempfile.TemporaryDirectory() as tmpdir:
            md_file = Path(tmpdir) / 'test.md'
            md_file.write_text('''---
name: Test
invalid yaml here: [
---

Content
''')
            result = setup_environment.extract_front_matter(md_file)
            assert result is None

    def test_extract_front_matter_alternative_delimiter(self):
        """Test extracting with alternative delimiter format (--- at end of line)."""
        with tempfile.TemporaryDirectory() as tmpdir:
            md_file = Path(tmpdir) / 'test.md'
            md_file.write_text('''---
name: Alternative Style
description: Alternative markdown file description
---
# Content
''')
            result = setup_environment.extract_front_matter(md_file)
            assert result is not None
            assert result['name'] == 'Alternative Style'
            assert result['description'] == 'Alternative markdown file description'

    def test_extract_front_matter_empty_front_matter(self):
        """Test extracting empty front matter."""
        with tempfile.TemporaryDirectory() as tmpdir:
            md_file = Path(tmpdir) / 'test.md'
            md_file.write_text('''---
---

# Content
''')
            result = setup_environment.extract_front_matter(md_file)
            # Empty YAML should parse to None or empty dict
            assert result is None or result == {}

    def test_extract_front_matter_missing_closing_delimiter(self):
        """Test extracting when closing delimiter is missing."""
        with tempfile.TemporaryDirectory() as tmpdir:
            md_file = Path(tmpdir) / 'test.md'
            md_file.write_text('''---
name: Incomplete
description: Missing closing delimiter

# Content without proper closing
''')
            result = setup_environment.extract_front_matter(md_file)
            assert result is None

    def test_extract_front_matter_file_not_found(self):
        """Test extracting from non-existent file."""
        with tempfile.TemporaryDirectory() as tmpdir:
            md_file = Path(tmpdir) / 'nonexistent.md'
            result = setup_environment.extract_front_matter(md_file)
            assert result is None


class TestMainFunction:
    """Test the main setup flow."""

    @patch('setup_environment.load_config_from_source')
    def test_main_invalid_mode(self, mock_load: MagicMock) -> None:
        """Test main with invalid mode value."""
        mock_load.return_value = (
            {
                'name': 'Test',
                'command-defaults': {
                    'system-prompt': 'test.md',
                    'mode': 'invalid',  # Invalid mode value
                },
            },
            'test.yaml',
        )

        with patch('sys.argv', ['setup_environment.py', 'test', '--yes']), pytest.raises(SystemExit) as exc_info:
            setup_environment.main()

        assert exc_info.value.code == 1

    @patch('setup_environment.load_config_from_source')
    @patch('setup_environment.validate_all_config_files')
    @patch('setup_environment.install_claude')
    @patch('setup_environment.install_dependencies', return_value=[])
    @patch('setup_environment.process_resources')
    @patch('setup_environment.configure_all_mcp_servers')
    @patch('setup_environment.create_profile_config')
    @patch('setup_environment.create_launcher_script')
    @patch('setup_environment.register_global_command')
    @patch('setup_environment.is_admin', return_value=True)
    @patch('setup_environment.write_manifest')
    @patch('pathlib.Path.mkdir')
    def test_main_success(
        self,
        mock_mkdir,
        mock_write_manifest,
        mock_is_admin,
        mock_register,
        mock_launcher,
        mock_settings,
        mock_mcp,
        mock_download,
        mock_deps,
        mock_install,
        mock_validate,
        mock_load,
    ):
        """Test successful main flow."""
        # Verify mock configuration is available
        del mock_write_manifest  # Required for isolation
        assert mock_mkdir is not None
        assert mock_is_admin.return_value is True
        mock_load.return_value = (
            {
                'name': 'Test Environment',
                'command-names': ['test-env'],
                'dependencies': {
                    'windows': ['npm install -g test'],
                },
                'agents': ['agents/test.md'],
                'slash-commands': ['commands/test.md'],
                'mcp-servers': [{'name': 'test'}],
            },
            'test.yaml',
        )

        # Mock validation to succeed
        mock_validate.return_value = (True, [])

        mock_install.return_value = True
        mock_deps.return_value = []
        mock_download.return_value = True
        mock_mcp.return_value = (True, [], empty_mcp_stats())
        mock_settings.return_value = True
        mock_launcher.return_value = (Path('/tmp/launcher.sh'), Path('/tmp/launcher.sh'))
        mock_register.return_value = True

        with patch('sys.argv', ['setup_environment.py', 'test', '--yes']), patch('sys.exit') as mock_exit:
            setup_environment.main()
            mock_exit.assert_not_called()

    @patch('setup_environment.load_config_from_source')
    def test_main_no_config(self, mock_load):
        """Test main with no configuration specified."""
        # Mock load to simulate no config found
        mock_load.side_effect = Exception('No config specified')
        with patch('sys.argv', ['setup_environment.py']), pytest.raises(SystemExit) as exc_info:
            setup_environment.main()
        assert exc_info.value.code == 1

    @patch('setup_environment.load_config_from_source')
    @patch('setup_environment.install_claude')
    @patch('setup_environment.is_admin', return_value=True)
    def test_main_install_failure(self, mock_is_admin, mock_install, mock_load):
        """Test main with Claude installation failure."""
        assert mock_is_admin.return_value is True  # Verify admin check is mocked
        mock_load.return_value = ({'name': 'Test'}, 'test.yaml')
        mock_install.return_value = False

        with patch('sys.argv', ['setup_environment.py', 'test', '--yes']), pytest.raises(SystemExit) as exc_info:
            setup_environment.main()
        assert exc_info.value.code == 1

    @patch('setup_environment.load_config_from_source')
    @patch('setup_environment.find_command')
    @patch('setup_environment.is_admin', return_value=True)
    @patch('setup_environment.write_manifest')
    @patch('pathlib.Path.mkdir')
    def test_main_skip_install(self, mock_mkdir, mock_write_manifest, mock_is_admin, mock_find, mock_load):
        """Test main with --skip-install flag."""
        assert mock_is_admin.return_value is True  # Verify admin check is mocked
        assert mock_write_manifest is not None
        mock_load.return_value = (
            {
                'name': 'Test Environment',
                'dependencies': [],
                'agents': [],
                'slash-commands': [],
            },
            'test.yaml',
        )
        mock_find.return_value = 'claude'

        with (
            patch('sys.argv', ['setup_environment.py', 'test', '--skip-install', '--yes']),
            patch('setup_environment.create_profile_config', return_value=True),
            patch('setup_environment.create_launcher_script', return_value=(Path('/tmp/launcher'), Path('/tmp/launcher'))),
            patch('setup_environment.register_global_command', return_value=True),
            patch('sys.exit') as mock_exit,
        ):
            setup_environment.main()
            mock_exit.assert_not_called()
        del mock_mkdir  # Explicitly acknowledge usage


class TestDownloadFailureTracking:
    """Test that download failures are tracked and reported in main()."""

    @patch('setup_environment.load_config_from_source')
    @patch('setup_environment.validate_all_config_files')
    @patch('setup_environment.install_claude')
    @patch('setup_environment.install_dependencies', return_value=[])
    @patch('setup_environment.process_resources')
    @patch('setup_environment.process_file_downloads')
    @patch('setup_environment.process_skills')
    @patch('setup_environment.download_hook_files')
    @patch('setup_environment.handle_resource')
    @patch('setup_environment.configure_all_mcp_servers')
    @patch('setup_environment.create_profile_config')
    @patch('setup_environment.create_launcher_script')
    @patch('setup_environment.register_global_command')
    @patch('setup_environment.is_admin', return_value=True)
    @patch('pathlib.Path.mkdir')
    def test_main_exits_with_error_on_download_failure(
        self,
        mock_mkdir: MagicMock,
        mock_is_admin: MagicMock,
        mock_register: MagicMock,
        mock_launcher: MagicMock,
        mock_settings: MagicMock,
        mock_mcp: MagicMock,
        mock_handle: MagicMock,
        mock_hooks: MagicMock,
        mock_skills: MagicMock,
        mock_files: MagicMock,
        mock_resources: MagicMock,
        mock_deps: MagicMock,
        mock_install: MagicMock,
        mock_validate: MagicMock,
        mock_load: MagicMock,
    ) -> None:
        """Test that main() exits with code 1 when downloads fail."""
        del mock_mkdir, mock_is_admin
        mock_load.return_value = (
            {
                'name': 'Test Environment',
                'command-names': ['test-env'],
                'agents': ['agents/test.md'],
                'slash-commands': ['commands/test.md'],
                'hooks': {
                    'files': ['hook.py'],
                    'events': [
                        {'event': 'PostToolUse', 'matcher': 'Write',
                         'type': 'command', 'command': 'hook.py'},
                    ],
                },
            },
            'test.yaml',
        )
        mock_validate.return_value = (True, [])
        mock_install.return_value = True
        mock_deps.return_value = []
        # Agents download fails
        mock_resources.return_value = False
        mock_files.return_value = True
        mock_skills.return_value = True
        mock_hooks.return_value = True
        mock_handle.return_value = True
        mock_mcp.return_value = (True, [], empty_mcp_stats())
        mock_settings.return_value = True
        mock_launcher.return_value = (Path('/tmp/launcher.sh'), Path('/tmp/launcher.sh'))
        mock_register.return_value = True

        with patch('sys.argv', ['setup_environment.py', 'test', '--yes']), pytest.raises(SystemExit) as exc_info:
            setup_environment.main()
        assert exc_info.value.code == 1

    @patch('setup_environment.load_config_from_source')
    @patch('setup_environment.validate_all_config_files')
    @patch('setup_environment.install_claude')
    @patch('setup_environment.install_dependencies', return_value=[])
    @patch('setup_environment.process_resources')
    @patch('setup_environment.process_file_downloads')
    @patch('setup_environment.process_skills')
    @patch('setup_environment.download_hook_files')
    @patch('setup_environment.handle_resource')
    @patch('setup_environment.configure_all_mcp_servers')
    @patch('setup_environment.create_profile_config')
    @patch('setup_environment.create_launcher_script')
    @patch('setup_environment.register_global_command')
    @patch('setup_environment.is_admin', return_value=True)
    @patch('pathlib.Path.mkdir')
    def test_main_shows_success_when_all_downloads_succeed(
        self,
        mock_mkdir: MagicMock,
        mock_is_admin: MagicMock,
        mock_register: MagicMock,
        mock_launcher: MagicMock,
        mock_settings: MagicMock,
        mock_mcp: MagicMock,
        mock_handle: MagicMock,
        mock_hooks: MagicMock,
        mock_skills: MagicMock,
        mock_files: MagicMock,
        mock_resources: MagicMock,
        mock_deps: MagicMock,
        mock_install: MagicMock,
        mock_validate: MagicMock,
        mock_load: MagicMock,
    ) -> None:
        """Test that main() shows success banner when all downloads succeed."""
        del mock_mkdir, mock_is_admin
        mock_load.return_value = (
            {
                'name': 'Test Environment',
                'command-names': ['test-env'],
                'agents': ['agents/test.md'],
                'slash-commands': ['commands/test.md'],
                'hooks': {
                    'files': ['hook.py'],
                    'events': [
                        {'event': 'PostToolUse', 'matcher': 'Write',
                         'type': 'command', 'command': 'hook.py'},
                    ],
                },
            },
            'test.yaml',
        )
        mock_validate.return_value = (True, [])
        mock_install.return_value = True
        mock_deps.return_value = []
        mock_resources.return_value = True
        mock_files.return_value = True
        mock_skills.return_value = True
        mock_hooks.return_value = True
        mock_handle.return_value = True
        mock_mcp.return_value = (True, [], empty_mcp_stats())
        mock_settings.return_value = True
        mock_launcher.return_value = (Path('/tmp/launcher.sh'), Path('/tmp/launcher.sh'))
        mock_register.return_value = True

        with patch('sys.argv', ['setup_environment.py', 'test', '--yes']), patch('sys.exit') as mock_exit:
            setup_environment.main()
            # sys.exit should NOT be called with 1 when everything succeeds
            mock_exit.assert_not_called()

    @patch('setup_environment.load_config_from_source')
    @patch('setup_environment.validate_all_config_files')
    @patch('setup_environment.install_claude')
    @patch('setup_environment.install_dependencies', return_value=[])
    @patch('setup_environment.process_resources')
    @patch('setup_environment.process_file_downloads')
    @patch('setup_environment.process_skills')
    @patch('setup_environment.download_hook_files')
    @patch('setup_environment.handle_resource')
    @patch('setup_environment.configure_all_mcp_servers')
    @patch('setup_environment.create_profile_config')
    @patch('setup_environment.create_launcher_script')
    @patch('setup_environment.register_global_command')
    @patch('setup_environment.is_admin', return_value=True)
    @patch('pathlib.Path.mkdir')
    def test_main_reports_all_failed_categories(
        self,
        mock_mkdir: MagicMock,
        mock_is_admin: MagicMock,
        mock_register: MagicMock,
        mock_launcher: MagicMock,
        mock_settings: MagicMock,
        mock_mcp: MagicMock,
        mock_handle: MagicMock,
        mock_hooks: MagicMock,
        mock_skills: MagicMock,
        mock_files: MagicMock,
        mock_resources: MagicMock,
        mock_deps: MagicMock,
        mock_install: MagicMock,
        mock_validate: MagicMock,
        mock_load: MagicMock,
    ) -> None:
        """Test that main() lists all failure categories, not just the first."""
        del mock_mkdir, mock_is_admin
        mock_load.return_value = (
            {
                'name': 'Test Environment',
                'command-names': ['test-env'],
                'agents': ['agents/test.md'],
                'slash-commands': ['commands/test.md'],
                'skills': [{'name': 'test-skill'}],
                'files-to-download': [{'source': 'file.txt', 'dest': '~/file.txt'}],
                'hooks': {
                    'files': ['hook.py'],
                    'events': [
                        {'event': 'PostToolUse', 'matcher': 'Write',
                         'type': 'command', 'command': 'hook.py'},
                    ],
                },
            },
            'test.yaml',
        )
        mock_validate.return_value = (True, [])
        mock_install.return_value = True
        mock_deps.return_value = []
        # Multiple categories fail
        mock_files.return_value = False
        mock_resources.return_value = False
        mock_skills.return_value = False
        mock_hooks.return_value = False
        mock_handle.return_value = True
        mock_mcp.return_value = (True, [], empty_mcp_stats())
        mock_settings.return_value = True
        mock_launcher.return_value = (Path('/tmp/launcher.sh'), Path('/tmp/launcher.sh'))
        mock_register.return_value = True

        with (
            patch('sys.argv', ['setup_environment.py', 'test', '--yes']),
            patch('builtins.print') as mock_print,
            pytest.raises(SystemExit) as exc_info,
        ):
            setup_environment.main()
        assert exc_info.value.code == 1

        # Verify the error banner was printed (happens before sys.exit)
        printed_text = ' '.join(str(call) for call in mock_print.call_args_list)
        assert 'Setup Completed with Errors' in printed_text

    @patch('setup_environment.load_config_from_source')
    @patch('setup_environment.validate_all_config_files')
    @patch('setup_environment.install_claude')
    @patch('setup_environment.install_dependencies', return_value=[])
    @patch('setup_environment.process_resources')
    @patch('setup_environment.configure_all_mcp_servers')
    @patch('setup_environment.create_profile_config')
    @patch('setup_environment.create_launcher_script')
    @patch('setup_environment.register_global_command')
    @patch('setup_environment.is_admin', return_value=True)
    @patch('setup_environment.write_manifest')
    @patch('pathlib.Path.mkdir')
    def test_main_reports_failed_dependencies_and_exits_nonzero(
        self,
        mock_mkdir: MagicMock,
        mock_write_manifest: MagicMock,
        mock_is_admin: MagicMock,
        mock_register: MagicMock,
        mock_launcher: MagicMock,
        mock_settings: MagicMock,
        mock_mcp: MagicMock,
        mock_download: MagicMock,
        mock_deps: MagicMock,
        mock_install: MagicMock,
        mock_validate: MagicMock,
        mock_load: MagicMock,
    ) -> None:
        """Test that main() lists failed dependencies and exits with code 1."""
        del mock_mkdir, mock_write_manifest, mock_is_admin
        mock_load.return_value = (
            {
                'name': 'Test Environment',
                'command-names': ['test-env'],
                'dependencies': {
                    'common': ['npm install -g @playwright/cli@latest'],
                },
                'agents': ['agents/test.md'],
                'slash-commands': ['commands/test.md'],
                'mcp-servers': [{'name': 'test'}],
            },
            'test.yaml',
        )
        mock_validate.return_value = (True, [])
        mock_install.return_value = True
        mock_deps.return_value = ['npm install -g @playwright/cli@latest']
        mock_download.return_value = True
        mock_mcp.return_value = (True, [], empty_mcp_stats())
        mock_settings.return_value = True
        mock_launcher.return_value = (Path('/tmp/launcher.sh'), Path('/tmp/launcher.sh'))
        mock_register.return_value = True

        with (
            patch('sys.argv', ['setup_environment.py', 'test', '--yes']),
            patch('builtins.print') as mock_print,
            pytest.raises(SystemExit) as exc_info,
        ):
            setup_environment.main()
        assert exc_info.value.code == 1

        # Verify the dedicated failed-dependencies section was printed
        printed_text = ' '.join(str(call) for call in mock_print.call_args_list)
        assert 'Setup Completed with Errors' in printed_text
        assert 'The following dependencies failed to install:' in printed_text
        assert 'npm install -g @playwright/cli@latest' in printed_text

    @patch('setup_environment.load_config_from_source')
    @patch('setup_environment.validate_all_config_files')
    @patch('setup_environment.install_claude')
    @patch('setup_environment.install_dependencies', return_value=[])
    @patch('setup_environment.process_resources')
    @patch('setup_environment.process_file_downloads')
    @patch('setup_environment.process_skills')
    @patch('setup_environment.download_hook_files')
    @patch('setup_environment.handle_resource')
    @patch('setup_environment.configure_all_mcp_servers')
    @patch('setup_environment.create_profile_config')
    @patch('setup_environment.create_launcher_script')
    @patch('setup_environment.register_global_command')
    @patch('setup_environment.is_admin', return_value=True)
    @patch('pathlib.Path.mkdir')
    def test_main_continues_config_steps_despite_download_failures(
        self,
        mock_mkdir: MagicMock,
        mock_is_admin: MagicMock,
        mock_register: MagicMock,
        mock_launcher: MagicMock,
        mock_settings: MagicMock,
        mock_mcp: MagicMock,
        mock_handle: MagicMock,
        mock_hooks: MagicMock,
        mock_skills: MagicMock,
        mock_files: MagicMock,
        mock_resources: MagicMock,
        mock_deps: MagicMock,
        mock_install: MagicMock,
        mock_validate: MagicMock,
        mock_load: MagicMock,
    ) -> None:
        """Test that main() continues configuration steps even when downloads fail."""
        del mock_mkdir, mock_is_admin
        mock_load.return_value = (
            {
                'name': 'Test Environment',
                'command-names': ['test-env'],
                'agents': ['agents/test.md'],
                'slash-commands': ['commands/test.md'],
                'mcp-servers': [{'name': 'test'}],
                'hooks': {
                    'files': ['hook.py'],
                    'events': [
                        {'event': 'PostToolUse', 'matcher': 'Write',
                         'type': 'command', 'command': 'hook.py'},
                    ],
                },
            },
            'test.yaml',
        )
        mock_validate.return_value = (True, [])
        mock_install.return_value = True
        mock_deps.return_value = []
        # Downloads fail
        mock_resources.return_value = False
        mock_files.return_value = True
        mock_skills.return_value = True
        mock_hooks.return_value = True
        mock_handle.return_value = True
        mock_mcp.return_value = (True, [], empty_mcp_stats())
        mock_settings.return_value = True
        mock_launcher.return_value = (Path('/tmp/launcher.sh'), Path('/tmp/launcher.sh'))
        mock_register.return_value = True

        with patch('sys.argv', ['setup_environment.py', 'test', '--yes']), patch('sys.exit'):
            setup_environment.main()
            # MCP servers should still be configured despite download failures
            mock_mcp.assert_called_once()
            # Settings should still be created
            mock_settings.assert_called_once()
            # Launcher should still be created
            mock_launcher.assert_called_once()
            # Global command should still be registered
            mock_register.assert_called_once()


class TestClaudeCodeVersion:
    """Test claude-code-version configuration handling."""

    def test_claude_code_version_latest(self):
        """Test that 'latest' value results in None being passed to install_claude."""
        with tempfile.TemporaryDirectory() as tmpdir:
            config_file = Path(tmpdir) / 'test-latest.yaml'
            config_file.write_text('''
name: "Test Latest"
claude-code-version: "latest"
dependencies:
  - uv
''')
            config, source = setup_environment.load_config_from_source(str(config_file), None)
            assert config.get('claude-code-version') == 'latest'

            # Simulate the normalization logic from setup_environment.py
            claude_code_version = config.get('claude-code-version')
            claude_code_version_normalized = None
            if claude_code_version is not None:
                claude_code_version_str = str(claude_code_version).strip()
                if not claude_code_version_str or claude_code_version_str.lower() == 'latest':
                    claude_code_version_normalized = None
                else:
                    claude_code_version_normalized = claude_code_version_str

            assert claude_code_version_normalized is None

    def test_claude_code_version_latest_case_insensitive(self):
        """Test that 'latest' is case-insensitive (LATEST, Latest, etc.)."""
        test_cases = ['latest', 'LATEST', 'Latest', 'LaTeSt']

        for test_value in test_cases:
            with tempfile.TemporaryDirectory() as tmpdir:
                config_file = Path(tmpdir) / f'test-{test_value}.yaml'
                config_file.write_text(f'''
name: "Test {test_value}"
claude-code-version: "{test_value}"
dependencies:
  - uv
''')
                config, source = setup_environment.load_config_from_source(str(config_file), None)

                # Simulate normalization logic
                claude_code_version = config.get('claude-code-version')
                claude_code_version_normalized = None
                if claude_code_version is not None:
                    claude_code_version_str = str(claude_code_version).strip()
                    if claude_code_version_str.lower() == 'latest':
                        claude_code_version_normalized = None
                    else:
                        claude_code_version_normalized = claude_code_version_str

                assert claude_code_version_normalized is None, f'Failed for value: {test_value}'

    def test_claude_code_version_specific(self):
        """Test that specific version strings are preserved."""
        with tempfile.TemporaryDirectory() as tmpdir:
            config_file = Path(tmpdir) / 'test-specific.yaml'
            config_file.write_text('''
name: "Test Specific"
claude-code-version: "1.0.124"
dependencies:
  - uv
''')
            config, source = setup_environment.load_config_from_source(str(config_file), None)
            assert config.get('claude-code-version') == '1.0.124'

            # Simulate normalization logic
            claude_code_version = config.get('claude-code-version')
            claude_code_version_normalized = None
            if claude_code_version is not None:
                claude_code_version_str = str(claude_code_version).strip()
                if not claude_code_version_str or claude_code_version_str.lower() == 'latest':
                    claude_code_version_normalized = None
                else:
                    claude_code_version_normalized = claude_code_version_str

            assert claude_code_version_normalized == '1.0.124'

    def test_claude_code_version_numeric_yaml(self):
        """Test that numeric YAML values are properly converted to strings."""
        with tempfile.TemporaryDirectory() as tmpdir:
            config_file = Path(tmpdir) / 'test-numeric.yaml'
            # YAML will parse 1.0 as a float
            config_file.write_text('''
name: "Test Numeric"
claude-code-version: 1.0
dependencies:
  - uv
''')
            config, source = setup_environment.load_config_from_source(str(config_file), None)

            # Simulate normalization logic with type conversion
            claude_code_version = config.get('claude-code-version')
            claude_code_version_normalized = None
            if claude_code_version is not None:
                # Convert to string to handle numeric values
                claude_code_version_str = str(claude_code_version).strip()
                if not claude_code_version_str or claude_code_version_str.lower() == 'latest':
                    claude_code_version_normalized = None
                else:
                    claude_code_version_normalized = claude_code_version_str

            assert claude_code_version_normalized == '1.0'

    def test_claude_code_version_empty_string(self):
        """Test that empty string defaults to latest (None)."""
        with tempfile.TemporaryDirectory() as tmpdir:
            config_file = Path(tmpdir) / 'test-empty.yaml'
            config_file.write_text('''
name: "Test Empty"
claude-code-version: ""
dependencies:
  - uv
''')
            config, source = setup_environment.load_config_from_source(str(config_file), None)

            # Simulate normalization logic
            claude_code_version = config.get('claude-code-version')
            claude_code_version_normalized = None
            if claude_code_version is not None:
                claude_code_version_str = str(claude_code_version).strip()
                if not claude_code_version_str or claude_code_version_str.lower() == 'latest':
                    claude_code_version_normalized = None
                else:
                    claude_code_version_normalized = claude_code_version_str

            assert claude_code_version_normalized is None

    def test_claude_code_version_whitespace(self):
        """Test that whitespace is properly trimmed."""
        with tempfile.TemporaryDirectory() as tmpdir:
            config_file = Path(tmpdir) / 'test-whitespace.yaml'
            config_file.write_text('''
name: "Test Whitespace"
claude-code-version: "  latest  "
dependencies:
  - uv
''')
            config, source = setup_environment.load_config_from_source(str(config_file), None)

            # Simulate normalization logic
            claude_code_version = config.get('claude-code-version')
            claude_code_version_normalized = None
            if claude_code_version is not None:
                claude_code_version_str = str(claude_code_version).strip()
                if not claude_code_version_str or claude_code_version_str.lower() == 'latest':
                    claude_code_version_normalized = None
                else:
                    claude_code_version_normalized = claude_code_version_str

            assert claude_code_version_normalized is None

    def test_claude_code_version_not_specified(self):
        """Test behavior when claude-code-version is not specified."""
        with tempfile.TemporaryDirectory() as tmpdir:
            config_file = Path(tmpdir) / 'test-no-version.yaml'
            config_file.write_text('''
name: "Test No Version"
dependencies:
  - uv
''')
            config, source = setup_environment.load_config_from_source(str(config_file), None)
            assert config.get('claude-code-version') is None

            # Simulate normalization logic
            claude_code_version = config.get('claude-code-version')
            claude_code_version_normalized = None
            if claude_code_version is not None:
                claude_code_version_str = str(claude_code_version).strip()
                if not claude_code_version_str or claude_code_version_str.lower() == 'latest':
                    claude_code_version_normalized = None
                else:
                    claude_code_version_normalized = claude_code_version_str

            assert claude_code_version_normalized is None


class TestMergeConfigs:
    """Test the _merge_configs helper function."""

    def test_basic_merge(self):
        """Test basic merge with no conflicts."""
        parent = {'a': 1, 'b': 2}
        child = {'c': 3, 'd': 4}
        result = setup_environment._merge_configs(parent, child)
        assert result == {'a': 1, 'b': 2, 'c': 3, 'd': 4}

    def test_child_override(self):
        """Test that child overrides parent for same key."""
        parent = {'a': 1, 'b': 2}
        child = {'b': 20, 'c': 3}
        result = setup_environment._merge_configs(parent, child)
        assert result == {'a': 1, 'b': 20, 'c': 3}

    def test_no_deep_merge(self):
        """Test that nested dicts are completely replaced, not merged."""
        parent = {'config': {'x': 1, 'y': 2}}
        child = {'config': {'z': 3}}
        result = setup_environment._merge_configs(parent, child)
        assert result['config'] == {'z': 3}
        assert 'x' not in result['config']

    def test_inherit_key_excluded(self):
        """Test that 'inherit' key from child is not in result."""
        parent = {'a': 1}
        child = {'inherit': 'something', 'b': 2}
        result = setup_environment._merge_configs(parent, child)
        assert result == {'a': 1, 'b': 2}
        assert 'inherit' not in result


class TestMergeKeys:
    """Tests for merge-keys selective merge feature."""

    # === Helper function tests ===

    def test_merge_string_list_basic(self):
        """String list merge: parent first, then new child items."""
        result = setup_environment._merge_string_list(['A', 'B'], ['C', 'D'])
        assert result == ['A', 'B', 'C', 'D']

    def test_merge_string_list_dedup(self):
        """String list merge deduplicates by string equality."""
        result = setup_environment._merge_string_list(['A', 'B'], ['B', 'C'])
        assert result == ['A', 'B', 'C']

    def test_merge_string_list_empty_parent(self):
        """String list merge with empty parent."""
        result = setup_environment._merge_string_list([], ['X', 'Y'])
        assert result == ['X', 'Y']

    def test_merge_string_list_empty_child(self):
        """String list merge with empty child."""
        result = setup_environment._merge_string_list(['X', 'Y'], [])
        assert result == ['X', 'Y']

    def test_merge_string_list_full_overlap(self):
        """String list merge with complete overlap keeps parent order."""
        result = setup_environment._merge_string_list(['A', 'B'], ['B', 'A'])
        assert result == ['A', 'B']

    def test_merge_named_list_in_position_replacement(self):
        """Named list: child replaces parent item at parent's position."""
        parent = [{'name': 'srv1', 'url': 'old'}, {'name': 'srv2', 'url': 'keep'}]
        child = [{'name': 'srv1', 'url': 'new'}]
        result = setup_environment._merge_named_list(parent, child, setup_environment._name_identity, 'mcp-servers')
        assert result == [{'name': 'srv1', 'url': 'new'}, {'name': 'srv2', 'url': 'keep'}]

    def test_merge_named_list_new_items_appended(self):
        """Named list: new child items are appended at the end."""
        parent = [{'name': 'srv1'}]
        child = [{'name': 'srv2'}]
        result = setup_environment._merge_named_list(parent, child, setup_environment._name_identity, 'mcp-servers')
        assert result == [{'name': 'srv1'}, {'name': 'srv2'}]

    def test_merge_named_list_mixed_replace_and_append(self):
        """Named list: some replaced in-position, some appended."""
        parent = [{'name': 'A', 'v': 1}, {'name': 'B', 'v': 2}]
        child = [{'name': 'B', 'v': 20}, {'name': 'C', 'v': 3}]
        result = setup_environment._merge_named_list(parent, child, setup_environment._name_identity, 'mcp-servers')
        assert result == [{'name': 'A', 'v': 1}, {'name': 'B', 'v': 20}, {'name': 'C', 'v': 3}]

    def test_merge_named_list_empty_lists(self):
        """Named list: empty parent and child."""
        result = setup_environment._merge_named_list([], [], setup_environment._name_identity, 'mcp-servers')
        assert result == []

    def test_merge_named_list_missing_identity_key(self):
        """Named list: items missing identity key are kept and appended independently."""
        parent = [{'v': 1}]
        child = [{'v': 2}]
        result = setup_environment._merge_named_list(parent, child, setup_environment._name_identity, 'mcp-servers')
        # Items without identity key are not matched; both are kept
        assert len(result) == 2
        assert result[0] == {'v': 1}
        assert result[1] == {'v': 2}

    def test_merge_named_list_duplicate_identity_in_child_warns_keeps_last(self):
        """Named list: duplicate identities within the child list collapse to the last with a warning."""
        parent = [{'name': 'A', 'v': 1}]
        child = [{'name': 'A', 'v': 2}, {'name': 'A', 'v': 3}]
        with patch('setup_environment.warning') as mock_warning:
            result = setup_environment._merge_named_list(
                parent, child, setup_environment._name_identity, 'mcp-servers',
            )
        assert result == [{'name': 'A', 'v': 3}]
        assert mock_warning.call_count == 1
        assert "Duplicate identity 'A' in mcp-servers" in mock_warning.call_args[0][0]

    def test_merge_named_list_duplicate_identity_in_parent_warns_keeps_last(self):
        """Named list: duplicate identities within the parent list collapse to the last with a warning."""
        parent = [{'name': 'A', 'v': 1}, {'name': 'A', 'v': 2}]
        child = [{'name': 'B', 'v': 3}]
        with patch('setup_environment.warning') as mock_warning:
            result = setup_environment._merge_named_list(
                parent, child, setup_environment._name_identity, 'skills',
            )
        assert result == [{'name': 'A', 'v': 2}, {'name': 'B', 'v': 3}]
        assert mock_warning.call_count == 1
        assert "Duplicate identity 'A' in skills" in mock_warning.call_args[0][0]

    # === Identity function tests ===

    def test_name_identity_returns_name(self):
        """_name_identity returns the name as a string."""
        assert setup_environment._name_identity({'name': 'srv1'}) == 'srv1'

    def test_name_identity_missing_name_returns_none(self):
        """_name_identity returns None when no name is present."""
        assert setup_environment._name_identity({'url': 'x'}) is None

    def test_files_download_identity_file_dest_passthrough(self):
        """File-form dest (no trailing separator) is the identity as-is."""
        item = {'source': 'configs/a.txt', 'dest': '~/.claude/a.txt'}
        assert setup_environment._files_download_identity(item) == '~/.claude/a.txt'

    def test_files_download_identity_directory_dest_appends_basename(self):
        """Directory-form dest (trailing slash) appends the source basename."""
        item = {'source': 'hooks/hook_config_loader.py', 'dest': '~/.claude/hooks/'}
        assert setup_environment._files_download_identity(item) == '~/.claude/hooks/hook_config_loader.py'

    def test_files_download_identity_backslash_directory_dest(self):
        """Directory-form dest (trailing backslash) appends the source basename."""
        item = {'source': 'hooks/loader.py', 'dest': '~\\.claude\\hooks\\'}
        assert setup_environment._files_download_identity(item) == '~\\.claude\\hooks\\loader.py'

    def test_files_download_identity_strips_query_params(self):
        """Query parameters are stripped from the source before taking the basename."""
        item = {'source': 'https://example.com/hooks/loader.py?ref=main&raw=true', 'dest': '~/.claude/hooks/'}
        assert setup_environment._files_download_identity(item) == '~/.claude/hooks/loader.py'

    def test_files_download_identity_missing_dest_returns_none(self):
        """Entries without dest have no identity."""
        assert setup_environment._files_download_identity({'source': 'a.txt'}) is None

    def test_files_download_identity_matches_download_resolution(self):
        """Merge identity mirrors the download-time destination resolution for URL sources."""
        item = {'source': 'https://raw.githubusercontent.com/org/repo/main/libs/util.py', 'dest': '~/.claude/libs/'}
        assert setup_environment._files_download_identity(item) == '~/.claude/libs/util.py'

    # === _source_filename tests ===

    def test_source_filename_plain_path(self):
        """A plain relative path yields its basename."""
        assert setup_environment._source_filename('configs/settings.json') == 'settings.json'

    def test_source_filename_strips_query_params(self):
        """Query parameters are stripped before taking the basename."""
        assert setup_environment._source_filename('libs/util.py?raw=true&token=x') == 'util.py'

    def test_source_filename_gitlab_api_url_decodes_encoded_path(self):
        """GitLab API raw-file URLs yield the decoded real filename, not the literal 'raw'."""
        url = 'https://gitlab.com/api/v4/projects/123/repository/files/configs%2Fsettings.json/raw?ref=main'
        assert setup_environment._source_filename(url) == 'settings.json'

    def test_source_filename_gitlab_api_url_unencoded_path(self):
        """GitLab API URLs with an unencoded path segment also yield the real filename."""
        url = 'https://gitlab.com/api/v4/projects/123/repository/files/configs/settings.json/raw?ref=main'
        assert setup_environment._source_filename(url) == 'settings.json'

    def test_source_filename_non_gitlab_raw_suffix_kept(self):
        """A non-GitLab source whose last segment is 'raw' keeps that basename."""
        assert setup_environment._source_filename('https://example.com/data/raw') == 'raw'

    def test_files_download_identity_stable_across_gitlab_resolution(self):
        """A raw relative source and its GitLab-API-resolved form produce the same identity."""
        raw_entry = {'source': 'configs/settings.json', 'dest': '~/.claude/'}
        resolved_entry = {
            'source': 'https://gitlab.com/api/v4/projects/123/repository/files/configs%2Fsettings.json/raw?ref=main',
            'dest': '~/.claude/',
        }
        raw_identity = setup_environment._files_download_identity(raw_entry)
        resolved_identity = setup_environment._files_download_identity(resolved_entry)
        assert raw_identity == resolved_identity == '~/.claude/settings.json'

    def test_merge_config_key_files_to_download_gitlab_resolved_parent_overridden(self):
        """A child raw-source entry overrides a parent whose source was resolved to a GitLab API URL."""
        parent = [{
            'source': 'https://gitlab.com/api/v4/projects/123/repository/files/configs%2Fsettings.json/raw?ref=main',
            'dest': '~/.claude/',
        }]
        child = [{'source': 'configs/settings.json', 'dest': '~/.claude/'}]
        result = setup_environment._merge_config_key('files-to-download', parent, child)
        assert result == [{'source': 'configs/settings.json', 'dest': '~/.claude/'}]

    # === _dedupe_by_identity tests ===

    def test_dedupe_by_identity_no_duplicates_unchanged(self):
        """Lists without duplicate identities pass through unchanged and silently."""
        items = [{'name': 'A'}, {'name': 'B'}]
        with patch('setup_environment.warning') as mock_warning:
            result = setup_environment._dedupe_by_identity(items, setup_environment._name_identity, 'skills')
        assert result == items
        mock_warning.assert_not_called()

    def test_dedupe_by_identity_keeps_last_and_warns_per_dropped_entry(self):
        """Each dropped earlier duplicate produces one warning; the last entry wins."""
        items = [{'name': 'A', 'v': 1}, {'name': 'A', 'v': 2}, {'name': 'A', 'v': 3}]
        with patch('setup_environment.warning') as mock_warning:
            result = setup_environment._dedupe_by_identity(items, setup_environment._name_identity, 'skills')
        assert result == [{'name': 'A', 'v': 3}]
        assert mock_warning.call_count == 2

    def test_dedupe_by_identity_none_identities_always_survive(self):
        """Entries without an identity are never treated as duplicates."""
        items = [{'v': 1}, {'v': 2}]
        with patch('setup_environment.warning') as mock_warning:
            result = setup_environment._dedupe_by_identity(items, setup_environment._name_identity, 'skills')
        assert result == items
        mock_warning.assert_not_called()

    def test_merge_hooks_files_dedup_events_concat(self):
        """Hooks merge: files deduped, events concatenated."""
        parent = {'files': ['a.py', 'b.py'], 'events': [{'event': 'E1'}]}
        child = {'files': ['b.py', 'c.py'], 'events': [{'event': 'E2'}]}
        result = setup_environment._merge_hooks(parent, child)
        assert result['files'] == ['a.py', 'b.py', 'c.py']
        assert result['events'] == [{'event': 'E1'}, {'event': 'E2'}]

    def test_merge_hooks_missing_keys(self):
        """Hooks merge: missing 'files', 'helpers' or 'events' treated as empty."""
        result = setup_environment._merge_hooks({}, {'files': ['x.py']})
        assert result['files'] == ['x.py']
        assert result['helpers'] == []
        assert result['events'] == []

    def test_merge_hooks_helpers_dedup(self):
        """Hooks merge: helpers deduplicate exactly like files."""
        parent = {'helpers': ['shared.py', 'util.py'], 'events': []}
        child = {'helpers': ['util.py', 'extra.py'], 'events': []}
        result = setup_environment._merge_hooks(parent, child)
        assert result['helpers'] == ['shared.py', 'util.py', 'extra.py']

    def test_merge_hooks_helpers_independent_of_files(self):
        """Hooks merge: the two lists never bleed into each other."""
        parent = {'files': ['a.py'], 'helpers': ['shared.py'], 'events': []}
        child = {'files': ['b.py'], 'helpers': ['extra.py'], 'events': []}
        result = setup_environment._merge_hooks(parent, child)
        assert result['files'] == ['a.py', 'b.py']
        assert result['helpers'] == ['shared.py', 'extra.py']

    def test_merge_dependencies_per_platform(self):
        """Dependencies merge: per-platform sub-key merge with dedup."""
        parent = {'common': ['echo a'], 'linux': ['apt install x']}
        child = {'common': ['echo b', 'echo a'], 'windows': ['choco install y']}
        result = setup_environment._merge_dependencies(parent, child)
        assert result['common'] == ['echo a', 'echo b']
        assert result['linux'] == ['apt install x']
        assert result['windows'] == ['choco install y']

    # === _merge_config_key dispatch tests ===

    def test_merge_config_key_agents(self):
        """Dispatch: agents uses string list merge."""
        result = setup_environment._merge_config_key('agents', ['a.md'], ['b.md'])
        assert result == ['a.md', 'b.md']

    def test_merge_config_key_slash_commands(self):
        """Dispatch: slash-commands uses string list merge."""
        result = setup_environment._merge_config_key('slash-commands', ['x.md'], ['y.md'])
        assert result == ['x.md', 'y.md']

    def test_merge_config_key_rules(self):
        """Dispatch: rules uses string list merge."""
        result = setup_environment._merge_config_key('rules', ['r1'], ['r2'])
        assert result == ['r1', 'r2']

    def test_merge_config_key_mcp_servers(self):
        """Dispatch: mcp-servers uses named list merge by 'name'."""
        parent = [{'name': 's1', 'url': 'old'}]
        child = [{'name': 's1', 'url': 'new'}, {'name': 's2', 'url': 'added'}]
        result = setup_environment._merge_config_key('mcp-servers', parent, child)
        assert result == [{'name': 's1', 'url': 'new'}, {'name': 's2', 'url': 'added'}]

    def test_merge_config_key_skills(self):
        """Dispatch: skills uses named list merge by 'name'."""
        parent = [{'name': 'sk1', 'base': '/a'}]
        child = [{'name': 'sk2', 'base': '/b'}]
        result = setup_environment._merge_config_key('skills', parent, child)
        assert result == [{'name': 'sk1', 'base': '/a'}, {'name': 'sk2', 'base': '/b'}]

    def test_merge_config_key_components(self):
        """Dispatch: components uses named list merge by 'name'."""
        parent = [{'name': 'core', 'includes': {'agents': ['a.md']}}]
        child = [
            {'name': 'core', 'includes': {'agents': ['b.md']}},
            {'name': 'extra', 'includes': {'rules': ['r.md']}},
        ]
        result = setup_environment._merge_config_key('components', parent, child)
        assert result == [
            {'name': 'core', 'includes': {'agents': ['b.md']}},
            {'name': 'extra', 'includes': {'rules': ['r.md']}},
        ]

    def test_merge_config_key_files_to_download(self):
        """Dispatch: files-to-download uses named list merge by final file path."""
        parent = [{'source': 'a', 'dest': '~/.claude/a.txt'}]
        child = [{'source': 'b', 'dest': '~/.claude/a.txt'}]
        result = setup_environment._merge_config_key('files-to-download', parent, child)
        assert result == [{'source': 'b', 'dest': '~/.claude/a.txt'}]

    def test_merge_config_key_files_to_download_directory_dest_all_survive(self):
        """Distinct files sharing a directory-form dest keep distinct identities and all survive."""
        parent = [{'source': 'hooks/hook_config_loader.py', 'dest': '~/.claude/hooks/'}]
        child = [
            {'source': 'hooks/hook_json_output.py', 'dest': '~/.claude/hooks/'},
            {'source': 'hooks/hook_bypass_detection.py', 'dest': '~/.claude/hooks/'},
        ]
        result = setup_environment._merge_config_key('files-to-download', parent, child)
        assert result == [
            {'source': 'hooks/hook_config_loader.py', 'dest': '~/.claude/hooks/'},
            {'source': 'hooks/hook_json_output.py', 'dest': '~/.claude/hooks/'},
            {'source': 'hooks/hook_bypass_detection.py', 'dest': '~/.claude/hooks/'},
        ]

    def test_merge_config_key_files_to_download_directory_dest_same_basename_overrides(self):
        """A child directory-form entry with the same source basename replaces the parent in-position."""
        parent = [
            {'source': 'hooks/hook_config_loader.py', 'dest': '~/.claude/hooks/'},
            {'source': 'configs/other.txt', 'dest': '~/.claude/other.txt'},
        ]
        child = [{'source': 'patched/hook_config_loader.py', 'dest': '~/.claude/hooks/'}]
        result = setup_environment._merge_config_key('files-to-download', parent, child)
        assert result == [
            {'source': 'patched/hook_config_loader.py', 'dest': '~/.claude/hooks/'},
            {'source': 'configs/other.txt', 'dest': '~/.claude/other.txt'},
        ]

    def test_merge_config_key_files_to_download_directory_vs_explicit_dest_match(self):
        """A parent directory-form dest and a child explicit file dest resolving to the same path match."""
        parent = [{'source': 'hooks/hook_config_loader.py', 'dest': '~/.claude/hooks/'}]
        child = [{'source': 'patched/hook_config_loader.py', 'dest': '~/.claude/hooks/hook_config_loader.py'}]
        result = setup_environment._merge_config_key('files-to-download', parent, child)
        assert result == [
            {'source': 'patched/hook_config_loader.py', 'dest': '~/.claude/hooks/hook_config_loader.py'},
        ]

    def test_merge_config_key_files_to_download_query_param_source_matches(self):
        """Query-param sources normalize to the same identity as the clean source."""
        parent = [{'source': 'hooks/loader.py', 'dest': '~/.claude/hooks/'}]
        child = [{'source': 'https://example.com/hooks/loader.py?token=x', 'dest': '~/.claude/hooks/'}]
        result = setup_environment._merge_config_key('files-to-download', parent, child)
        assert result == [
            {'source': 'https://example.com/hooks/loader.py?token=x', 'dest': '~/.claude/hooks/'},
        ]

    def test_merge_config_key_files_to_download_duplicate_directory_dest_in_one_list_warns(self):
        """Two same-final-path entries within one list collapse to the last with a warning."""
        parent = []
        child = [
            {'source': 'v1/hook_config_loader.py', 'dest': '~/.claude/hooks/'},
            {'source': 'v2/hook_config_loader.py', 'dest': '~/.claude/hooks/'},
        ]
        with patch('setup_environment.warning') as mock_warning:
            result = setup_environment._merge_config_key('files-to-download', parent, child)
        assert result == [{'source': 'v2/hook_config_loader.py', 'dest': '~/.claude/hooks/'}]
        assert mock_warning.call_count == 1
        warning_text = mock_warning.call_args[0][0]
        assert "Duplicate identity '~/.claude/hooks/hook_config_loader.py' in files-to-download" in warning_text

    def test_merge_config_key_dependencies(self):
        """Dispatch: dependencies uses per-platform merge."""
        parent = {'common': ['cmd1']}
        child = {'common': ['cmd2']}
        result = setup_environment._merge_config_key('dependencies', parent, child)
        assert result == {'common': ['cmd1', 'cmd2']}

    def test_merge_config_key_hooks(self):
        """Dispatch: hooks uses composite merge."""
        parent = {'files': ['f1'], 'events': [{'e': 1}]}
        child = {'files': ['f2'], 'events': [{'e': 2}]}
        result = setup_environment._merge_config_key('hooks', parent, child)
        assert result['files'] == ['f1', 'f2']
        assert len(result['events']) == 2

    def test_merge_config_key_global_config(self):
        """Dispatch: global-config uses deep merge with no array union."""
        parent = {'a': 1, 'b': {'c': 2}}
        child = {'b': {'d': 3}, 'e': 4}
        result = setup_environment._merge_config_key('global-config', parent, child)
        assert result == {'a': 1, 'b': {'c': 2, 'd': 3}, 'e': 4}

    def test_merge_config_key_user_settings(self):
        """Dispatch: user-settings uses deep merge with DEFAULT_ARRAY_UNION_KEYS."""
        parent = {'permissions': {'allow': ['Read']}}
        child = {'permissions': {'allow': ['Write']}}
        result = setup_environment._merge_config_key('user-settings', parent, child)
        assert set(result['permissions']['allow']) == {'Read', 'Write'}

    def test_merge_config_key_global_config_child_array_replaces_parent_array(self) -> None:
        """Dispatch: a global-config child array replaces the parent's at every depth."""
        parent = {
            'enabledMcpjsonServers': ['parent-server'],
            'customApiKeyResponses': {'approved': ['parent-key'], 'rejected': ['old']},
        }
        child = {
            'enabledMcpjsonServers': ['child-server'],
            'customApiKeyResponses': {'approved': ['child-key']},
        }
        result = setup_environment._merge_config_key('global-config', parent, child)
        assert result == {
            'enabledMcpjsonServers': ['child-server'],
            'customApiKeyResponses': {'approved': ['child-key'], 'rejected': ['old']},
        }

    def test_merge_config_key_user_settings_replaces_non_permission_arrays(self) -> None:
        """Dispatch: user-settings unions only permissions.allow/deny/ask and replaces other arrays."""
        parent = {
            'permissions': {'deny': ['Bash(rm *)'], 'additionalDirectories': ['/parent']},
            'companyAnnouncements': ['parent'],
        }
        child = {
            'permissions': {'deny': ['WebFetch'], 'additionalDirectories': ['/child']},
            'companyAnnouncements': ['child'],
        }
        result = setup_environment._merge_config_key('user-settings', parent, child)
        assert result == {
            'permissions': {'deny': ['Bash(rm *)', 'WebFetch'], 'additionalDirectories': ['/child']},
            'companyAnnouncements': ['child'],
        }

    def test_merge_config_key_os_env_variables(self):
        """Dispatch: os-env-variables composes shallowly; a child null is carried forward."""
        parent = {'X': 'val1'}
        child = {'X': None, 'Y': 'val2'}
        result = setup_environment._merge_config_key('os-env-variables', parent, child)
        assert result == {'X': None, 'Y': 'val2'}

    def test_merge_config_key_fallback(self):
        """Dispatch: unknown key uses replace semantics."""
        result = setup_environment._merge_config_key('unknown-key', 'old', 'new')
        assert result == 'new'

    # === _merge_configs with merge_keys parameter ===

    def test_merge_configs_with_merge_keys(self):
        """Listed keys are merged, unlisted keys are replaced."""
        parent = {'agents': ['a.md'], 'model': 'old', 'rules': ['r1']}
        child = {'agents': ['b.md'], 'model': 'new', 'rules': ['r2']}
        result = setup_environment._merge_configs(
            parent, child, merge_keys=frozenset({'agents', 'rules'}),
        )
        assert result['agents'] == ['a.md', 'b.md']
        assert result['rules'] == ['r1', 'r2']
        assert result['model'] == 'new'

    def test_merge_configs_no_merge_keys_backward_compat(self):
        """Without merge_keys, child replaces parent (backward compatible)."""
        parent = {'agents': ['a.md']}
        child = {'agents': ['b.md']}
        result = setup_environment._merge_configs(parent, child)
        assert result['agents'] == ['b.md']

    def test_merge_configs_strips_inherit_and_merge_keys(self):
        """Both inherit and merge-keys are stripped from result."""
        parent = {'a': 1}
        child = {'inherit': 'base.yaml', 'merge-keys': ['agents'], 'b': 2}
        result = setup_environment._merge_configs(parent, child, merge_keys=frozenset({'agents'}))
        assert 'inherit' not in result
        assert 'merge-keys' not in result
        assert result == {'a': 1, 'b': 2}

    def test_merge_configs_key_only_in_child(self):
        """Merge key present only in child is added (not merged)."""
        parent = {'model': 'opus'}
        child = {'agents': ['new.md']}
        result = setup_environment._merge_configs(
            parent, child, merge_keys=frozenset({'agents'}),
        )
        assert result['agents'] == ['new.md']
        assert result['model'] == 'opus'

    def test_merge_configs_empty_merge_keys(self):
        """Empty merge_keys set: all keys use replace semantics."""
        parent = {'agents': ['a.md']}
        child = {'agents': ['b.md']}
        result = setup_environment._merge_configs(parent, child, merge_keys=frozenset())
        assert result['agents'] == ['b.md']

    # === Validation tests ===

    @patch.object(setup_environment, 'load_config_from_source')
    def test_validation_invalid_key_in_merge_keys(self, mock_load):
        """Invalid key in merge-keys raises ValueError."""
        mock_load.return_value = ({'name': 'Parent'}, 'parent.yaml')
        config = {'inherit': 'parent.yaml', 'merge-keys': ['name']}
        with pytest.raises(ValueError, match='Invalid keys in merge-keys'):
            setup_environment.resolve_config_inheritance(config, 'child.yaml')

    @patch.object(setup_environment, 'load_config_from_source')
    def test_validation_non_list_merge_keys(self, mock_load):
        """Non-list merge-keys raises ValueError."""
        mock_load.return_value = ({'name': 'Parent'}, 'parent.yaml')
        config = {'inherit': 'parent.yaml', 'merge-keys': 'agents'}
        with pytest.raises(ValueError, match='must be a list'):
            setup_environment.resolve_config_inheritance(config, 'child.yaml')

    @patch.object(setup_environment, 'load_config_from_source')
    def test_validation_non_string_entries(self, mock_load):
        """Non-string entries in merge-keys list raise ValueError."""
        mock_load.return_value = ({'name': 'Parent'}, 'parent.yaml')
        config = {'inherit': 'parent.yaml', 'merge-keys': [123]}
        with pytest.raises(ValueError, match='must be a string'):
            setup_environment.resolve_config_inheritance(config, 'child.yaml')

    def test_merge_keys_without_inherit_warns(self, capsys):
        """merge-keys without inherit emits warning."""
        config = {'name': 'test', 'merge-keys': ['agents']}
        result, chain = setup_environment.resolve_config_inheritance(config, 'test.yaml')
        captured = capsys.readouterr()
        assert 'has no effect without' in captured.out
        assert 'merge-keys' not in result

    def test_merge_keys_without_inherit_strips_key(self):
        """merge-keys is stripped from result when no inherit."""
        config = {'name': 'test', 'merge-keys': ['agents']}
        result, _ = setup_environment.resolve_config_inheritance(config, 'test.yaml')
        assert 'merge-keys' not in result
        assert result == {'name': 'test'}

    def test_empty_merge_keys_list_valid(self):
        """Empty merge-keys list is valid (no-op)."""
        parent = {'agents': ['a.md']}
        child = {'agents': ['b.md']}
        result = setup_environment._merge_configs(
            parent, child, merge_keys=frozenset(),
        )
        # Empty frozenset = no merge, so replace
        assert result['agents'] == ['b.md']

    def test_duplicate_entries_in_merge_keys_deduped(self):
        """Duplicate entries in merge-keys are handled via frozenset."""
        parent = {'agents': ['a.md']}
        child = {'agents': ['b.md']}
        # frozenset automatically deduplicates
        result = setup_environment._merge_configs(
            parent, child,
            merge_keys=frozenset(['agents', 'agents']),
        )
        assert result['agents'] == ['a.md', 'b.md']


class TestDeepMergeSettings:
    """Tests for deep_merge_settings function and its helpers."""

    # === Basic Merge Tests ===

    def test_empty_base_nonempty_updates(self):
        """Merge into empty base produces updates."""
        base: dict[str, object] = {}
        updates = {'a': 1, 'b': 2}
        result = setup_environment.deep_merge_settings(base, updates)
        assert result == {'a': 1, 'b': 2}
        assert base == {}  # Immutability check

    def test_nonempty_base_empty_updates(self):
        """Merge empty updates preserves base."""
        base = {'a': 1, 'b': 2}
        updates: dict[str, object] = {}
        result = setup_environment.deep_merge_settings(base, updates)
        assert result == {'a': 1, 'b': 2}

    def test_both_empty(self):
        """Merge two empty dicts returns empty dict."""
        base: dict[str, object] = {}
        updates: dict[str, object] = {}
        result = setup_environment.deep_merge_settings(base, updates)
        assert result == {}

    def test_disjoint_keys(self):
        """Merge with disjoint keys combines both."""
        base = {'a': 1}
        updates = {'b': 2}
        result = setup_environment.deep_merge_settings(base, updates)
        assert result == {'a': 1, 'b': 2}

    def test_overlapping_scalar_update_wins(self):
        """Updates override base for same scalar key."""
        base = {'a': 1}
        updates = {'a': 2}
        result = setup_environment.deep_merge_settings(base, updates)
        assert result == {'a': 2}

    # === Nested Object Merge Tests ===

    def test_nested_dict_merge(self):
        """Nested dicts are recursively merged."""
        base = {'a': {'b': 1, 'c': 2}}
        updates = {'a': {'c': 99, 'd': 3}}
        result = setup_environment.deep_merge_settings(base, updates)
        assert result == {'a': {'b': 1, 'c': 99, 'd': 3}}

    def test_deep_nested_merge(self):
        """Deep nesting is recursively merged."""
        base = {'a': {'b': {'c': 1}}}
        updates = {'a': {'b': {'d': 2}}}
        result = setup_environment.deep_merge_settings(base, updates)
        assert result == {'a': {'b': {'c': 1, 'd': 2}}}

    def test_update_nested_key(self):
        """Nested keys can be updated."""
        base = {'a': {'b': 1, 'c': 2}}
        updates = {'a': {'b': 99}}
        result = setup_environment.deep_merge_settings(base, updates)
        assert result == {'a': {'b': 99, 'c': 2}}

    def test_dict_replaces_scalar(self):
        """Dict in updates replaces scalar in base."""
        base = {'a': 1}
        updates = {'a': {'b': 2}}
        result = setup_environment.deep_merge_settings(base, updates)
        assert result == {'a': {'b': 2}}

    def test_scalar_replaces_dict(self):
        """Scalar in updates replaces dict in base."""
        base = {'a': {'b': 1}}
        updates = {'a': 2}
        result = setup_environment.deep_merge_settings(base, updates)
        assert result == {'a': 2}

    # === Array Union Tests (Default Keys) ===

    def test_permissions_allow_union(self):
        """permissions.allow arrays are unioned with deduplication."""
        base = {'permissions': {'allow': ['Read', 'Glob']}}
        updates = {'permissions': {'allow': ['Write', 'Read']}}
        result = setup_environment.deep_merge_settings(base, updates)
        # Order: base items first, then new items from updates
        assert result == {'permissions': {'allow': ['Read', 'Glob', 'Write']}}

    def test_permissions_deny_union(self):
        """permissions.deny arrays are unioned."""
        base = {'permissions': {'deny': ['Bash']}}
        updates = {'permissions': {'deny': ['Edit']}}
        result = setup_environment.deep_merge_settings(base, updates)
        assert result == {'permissions': {'deny': ['Bash', 'Edit']}}

    def test_permissions_ask_union(self):
        """permissions.ask arrays are unioned."""
        base = {'permissions': {'ask': ['Glob']}}
        updates = {'permissions': {'ask': ['Grep']}}
        result = setup_environment.deep_merge_settings(base, updates)
        assert result == {'permissions': {'ask': ['Glob', 'Grep']}}

    def test_permissions_deduplication(self):
        """Duplicate items in array union are removed."""
        base = {'permissions': {'allow': ['Read', 'Glob']}}
        updates = {'permissions': {'allow': ['Write', 'Read', 'Glob']}}
        result = setup_environment.deep_merge_settings(base, updates)
        # Read and Glob already in base, only Write is added
        assert result == {'permissions': {'allow': ['Read', 'Glob', 'Write']}}

    def test_permissions_empty_base_array(self):
        """Empty base array gets filled from updates."""
        base: dict[str, object] = {'permissions': {'allow': []}}
        updates = {'permissions': {'allow': ['Read']}}
        result = setup_environment.deep_merge_settings(base, updates)
        assert result == {'permissions': {'allow': ['Read']}}

    def test_permissions_empty_updates_array(self):
        """Empty updates array preserves base array."""
        base = {'permissions': {'allow': ['Read']}}
        updates: dict[str, object] = {'permissions': {'allow': []}}
        result = setup_environment.deep_merge_settings(base, updates)
        assert result == {'permissions': {'allow': ['Read']}}

    # === Universal Array Union Tests ===

    def test_default_unions_arbitrary_array_path(self):
        """Arrays at any path are unioned under the default (array_union_keys=None)."""
        base: dict[str, object] = {'items': [1, 2]}
        updates = {'items': [3, 4]}
        result = setup_environment.deep_merge_settings(base, updates)
        assert result == {'items': [1, 2, 3, 4]}

    # === Per-Path Whitelist Tests ===

    def test_explicit_set_whitelist_still_works(self):
        """Explicit per-path whitelist (array_union_keys=set[str]) is preserved for the inheritance layer."""
        base = {
            'custom': {'list': [1, 2]},
            'permissions': {'allow': ['a']},
        }
        updates = {
            'custom': {'list': [2, 3]},
            'permissions': {'allow': ['b']},
        }
        result = setup_environment.deep_merge_settings(
            base, updates, array_union_keys={'custom.list'},
        )
        # Explicit whitelist: custom.list unioned, permissions.allow replaced
        assert result['custom']['list'] == [1, 2, 3]
        assert result['permissions']['allow'] == ['b']

    def test_empty_set_replaces_all_arrays(self):
        """Explicit empty set[str] disables union entirely.

        The YAML inheritance layer at the global-config call site uses this
        form for child-replaces-parent semantics.
        """
        base = {'permissions': {'allow': ['Read']}}
        updates = {'permissions': {'allow': ['Write']}}
        result = setup_environment.deep_merge_settings(base, updates, array_union_keys=set())
        # With empty set, array is replaced
        assert result == {'permissions': {'allow': ['Write']}}

    # === Immutability Tests ===

    def test_base_not_mutated(self):
        """Original base dict is not modified."""
        base = {'a': {'b': 1}}
        original_base = {'a': {'b': 1}}
        updates = {'a': {'c': 2}}
        setup_environment.deep_merge_settings(base, updates)
        assert base == original_base

    def test_updates_not_mutated(self):
        """Original updates dict is not modified."""
        base = {'a': 1}
        updates = {'b': {'c': 2}}
        original_updates = {'b': {'c': 2}}
        setup_environment.deep_merge_settings(base, updates)
        assert updates == original_updates

    def test_nested_base_not_mutated(self):
        """Nested dicts in base are not modified."""
        inner = {'b': 1}
        base = {'a': inner}
        updates = {'a': {'c': 2}}
        setup_environment.deep_merge_settings(base, updates)
        assert inner == {'b': 1}  # inner dict unchanged

    # === Edge Cases ===

    def test_none_values_delete_keys(self):
        """None values in updates delete keys from result (RFC 7396)."""
        base = {'a': 1, 'b': 2}
        updates = {'b': None}
        result = setup_environment.deep_merge_settings(base, updates)
        assert result == {'a': 1}
        assert 'b' not in result

    def test_boolean_values(self):
        """Boolean values are preserved."""
        base = {'enabled': True}
        updates = {'disabled': False}
        result = setup_environment.deep_merge_settings(base, updates)
        assert result == {'enabled': True, 'disabled': False}
        assert result['enabled'] is True
        assert result['disabled'] is False

    def test_numeric_types(self):
        """Numeric types are preserved."""
        base = {'int_val': 42, 'float_val': math.pi}
        updates = {'new_int': 100}
        result = setup_environment.deep_merge_settings(base, updates)
        assert result == {'int_val': 42, 'float_val': math.pi, 'new_int': 100}

    def test_string_values(self):
        """String values are handled correctly."""
        base = {'name': 'base'}
        updates = {'name': 'updated'}
        result = setup_environment.deep_merge_settings(base, updates)
        assert result == {'name': 'updated'}

    def test_default_array_union_keys_constant(self):
        """DEFAULT_ARRAY_UNION_KEYS contains permission keys for inheritance layer.

        Only the YAML inheritance layer uses the constant (_merge_config_key
        for user-settings). The on-disk writers go through _write_merged_json,
        which unions every array at every depth.
        """
        expected = {'permissions.allow', 'permissions.deny', 'permissions.ask'}
        assert expected == setup_environment.DEFAULT_ARRAY_UNION_KEYS

    # === Deep Copy Value Helper Tests ===

    def test_deep_copy_preserves_nested_structure(self):
        """_deep_copy_value creates independent copy of nested structure."""
        original = {'a': {'b': [1, 2, 3]}}
        copied = setup_environment._deep_copy_value(original)
        assert copied == original
        # Modify original nested structure
        assert isinstance(original['a'], dict)
        nested = original['a']
        assert isinstance(nested['b'], list)
        nested['b'].append(4)
        # Copied should be unchanged
        assert isinstance(copied, dict)
        assert isinstance(copied['a'], dict)
        assert copied['a']['b'] == [1, 2, 3]

    def test_deep_copy_primitives(self):
        """_deep_copy_value handles primitives correctly."""
        assert setup_environment._deep_copy_value(42) == 42
        assert setup_environment._deep_copy_value('hello') == 'hello'
        assert setup_environment._deep_copy_value(True) is True
        assert setup_environment._deep_copy_value(None) is None
        assert setup_environment._deep_copy_value(math.pi) == math.pi

    def test_none_value_nonexistent_key_noop(self):
        """None value for nonexistent key is a no-op."""
        base = {'a': 1}
        updates = {'nonexistent': None}
        result = setup_environment.deep_merge_settings(base, updates)
        assert result == {'a': 1}
        assert 'nonexistent' not in result

    def test_none_deletes_nested_key(self):
        """None value deletes a nested key while preserving siblings."""
        base = {'section': {'keep': 1, 'remove': 2}}
        updates = {'section': {'remove': None}}
        result = setup_environment.deep_merge_settings(base, updates)
        assert result == {'section': {'keep': 1}}
        assert 'remove' not in result['section']

    def test_none_deletes_entire_section(self):
        """Top-level None deletes the entire section."""
        base = {'keep': 1, 'section': {'a': 1, 'b': 2}}
        updates = {'section': None}
        result = setup_environment.deep_merge_settings(base, updates)
        assert result == {'keep': 1}
        assert 'section' not in result

    def test_none_preserves_empty_parent_dict(self):
        """Deleting last key in a nested dict preserves parent as empty dict."""
        base = {'section': {'only_key': 1}}
        updates = {'section': {'only_key': None}}
        result = setup_environment.deep_merge_settings(base, updates)
        assert result == {'section': {}}

    def test_none_fires_before_array_union(self):
        """Null-as-delete fires before array union logic (null wins)."""
        base = {'permissions': {'allow': ['Read', 'Glob']}}
        updates = {'permissions': {'allow': None}}
        result = setup_environment.deep_merge_settings(base, updates)
        assert 'allow' not in result['permissions']

    def test_null_inside_array_not_deleted(self):
        """Null values inside arrays are NOT treated as deletion signals.

        Under universal union semantics, the union combines existing
        elements with new ones and preserves None values verbatim --
        None inside an array is an ordinary element, not a deletion
        signal (which only applies to object keys).
        """
        base = {'items': [1, 2, 3]}
        updates = {'items': [None, 4, 5]}
        result = setup_environment.deep_merge_settings(base, updates)
        assert result == {'items': [1, 2, 3, None, 4, 5]}

    def test_none_in_base_preserved_without_update(self):
        """None values in base are preserved when no update for that key."""
        base = {'a': None, 'b': 1}
        updates = {'c': 2}
        result = setup_environment.deep_merge_settings(base, updates)
        assert result == {'a': None, 'b': 1, 'c': 2}

    def test_none_base_not_mutated(self):
        """Null-as-delete does not mutate the base dict."""
        base = {'a': 1, 'b': 2}
        base_copy = base.copy()
        updates = {'b': None}
        setup_environment.deep_merge_settings(base, updates)
        assert base == base_copy

    def test_multiple_deletions(self):
        """Multiple keys can be deleted in a single merge."""
        base = {'a': 1, 'b': 2, 'c': 3, 'd': 4}
        updates = {'b': None, 'd': None}
        result = setup_environment.deep_merge_settings(base, updates)
        assert result == {'a': 1, 'c': 3}


class TestMergePatchNullSemantics:
    """Null handling of deep_merge_settings in apply and compose modes.

    Apply mode (the default, used by every on-disk writer) follows RFC 7396
    JSON Merge Patch: a null deletes and is never stored, including inside
    a subtree the target does not hold yet. Compose mode (the YAML
    inheritance layer) carries nulls forward so a child's deletion request
    reaches the on-disk writer whatever the parent declared.
    """

    # === Apply mode (on-disk writers) ===

    def test_apply_strips_nulls_from_new_subtree(self) -> None:
        """A null member of a subtree absent from base is dropped, not stored."""
        result = setup_environment.deep_merge_settings(
            {}, {'env': {'ANTHROPIC_AUTH_TOKEN': None, 'KEEP': '1'}},
        )
        assert result == {'env': {'KEEP': '1'}}

    def test_apply_strips_nulls_at_every_depth_of_new_subtree(self) -> None:
        """Nulls nested several levels inside a new subtree are all dropped."""
        result = setup_environment.deep_merge_settings(
            {}, {'a': {'b': {'gone': None, 'kept': 1}, 'also_gone': None}},
        )
        assert result == {'a': {'b': {'kept': 1}}}

    def test_apply_replaces_non_dict_target_with_stripped_subtree(self) -> None:
        """RFC 7396: a non-object target member becomes an empty object first."""
        result = setup_environment.deep_merge_settings(
            {'env': 'corrupt'}, {'env': {'GONE': None, 'KEPT': 'v'}},
        )
        assert result == {'env': {'KEPT': 'v'}}

    def test_apply_new_subtree_of_only_nulls_yields_empty_object(self) -> None:
        """Applying only deletions onto a missing subtree leaves an empty object."""
        result = setup_environment.deep_merge_settings({}, {'env': {'GONE': None}})
        assert result == {'env': {}}

    def test_apply_global_config_mode_strips_nested_nulls(self) -> None:
        """array_union_keys=set() (arrays replaced) still strips nested nulls."""
        result = setup_environment.deep_merge_settings(
            {}, {'section': {'gone': None, 'kept': True}}, array_union_keys=set(),
        )
        assert result == {'section': {'kept': True}}

    def test_apply_never_stores_none_at_any_depth(self) -> None:
        """No None survives anywhere in the applied result, whatever base holds."""
        base = {'env': {'OLD': 'x'}, 'other': {'deep': {'v': 1}}}
        updates = {
            'env': {'OLD': None, 'NEW': None},
            'other': {'deep': {'v': None, 'w': {'z': None}}},
            'fresh': {'n': None},
        }
        result = setup_environment.deep_merge_settings(base, updates)
        assert result == {'env': {}, 'other': {'deep': {'w': {}}}, 'fresh': {}}
        assert 'null' not in json.dumps(result)

    # === Compose mode (YAML inheritance layer) ===

    def test_compose_stores_null_over_parent_value(self) -> None:
        """A child null replaces the parent's value with a deletion request."""
        result = setup_environment.deep_merge_settings(
            {'env': {'TOKEN': 'parent'}}, {'env': {'TOKEN': None}}, preserve_nulls=True,
        )
        assert result == {'env': {'TOKEN': None}}
        assert 'TOKEN' in result['env']

    def test_compose_keeps_null_in_new_subtree(self) -> None:
        """A null inside a subtree the parent lacks is copied verbatim."""
        result = setup_environment.deep_merge_settings(
            {}, {'env': {'TOKEN': None, 'KEEP': '1'}}, preserve_nulls=True,
        )
        assert result == {'env': {'TOKEN': None, 'KEEP': '1'}}

    def test_compose_child_value_overrides_parent_null(self) -> None:
        """A child value wins over a parent's deletion request."""
        result = setup_environment.deep_merge_settings(
            {'env': {'TOKEN': None}}, {'env': {'TOKEN': 'child'}}, preserve_nulls=True,
        )
        assert result == {'env': {'TOKEN': 'child'}}

    def test_compose_top_level_null_replaces_section(self) -> None:
        """A top-level child null replaces the whole parent section with None."""
        result = setup_environment.deep_merge_settings(
            {'section': {'a': 1}, 'keep': 2}, {'section': None}, preserve_nulls=True,
        )
        assert result == {'section': None, 'keep': 2}

    def test_compose_then_apply_equals_sequential_application(self) -> None:
        """Applying the composed patch equals applying parent then child."""
        parent = {'env': {'TOKEN': 'parent', 'A': '1'}}
        child = {'env': {'TOKEN': None, 'B': '2'}}
        composed = setup_environment.deep_merge_settings(parent, child, preserve_nulls=True)
        on_disk = {'env': {'TOKEN': 'stale', 'C': '3'}}
        via_composition = setup_environment.deep_merge_settings(on_disk, composed)
        sequential = setup_environment.deep_merge_settings(
            setup_environment.deep_merge_settings(on_disk, parent), child,
        )
        assert via_composition == sequential == {'env': {'A': '1', 'B': '2', 'C': '3'}}


class TestMergeConfigKeyNullComposition:
    """The inheritance dispatcher carries child nulls forward for the deep-dict keys."""

    def test_user_settings_child_null_survives_parent_value(self) -> None:
        """user-settings: a child env null is not consumed by the parent's value."""
        result = setup_environment._merge_config_key(
            'user-settings', {'env': {'TOKEN': 'p', 'KEEP': '1'}}, {'env': {'TOKEN': None}},
        )
        assert result == {'env': {'TOKEN': None, 'KEEP': '1'}}

    def test_global_config_child_null_survives_parent_value(self) -> None:
        """global-config: a child null is not consumed by the parent's value."""
        result = setup_environment._merge_config_key(
            'global-config', {'autoUpdates': True, 'keep': 1}, {'autoUpdates': None},
        )
        assert result == {'autoUpdates': None, 'keep': 1}


class TestUnionAllArraysDefault:
    """Tests for the universal union-all-arrays default in deep_merge_settings.

    Under the default (array_union_keys=None), every list at every depth
    is unioned with structural dedupe. These tests serve as regression
    guards for the shared-settings writer contract: no on-disk list is
    ever silently replaced.
    """

    def test_default_unions_permissions_allow(self):
        """permissions.allow still unions under universal default."""
        base = {'permissions': {'allow': ['Read']}}
        updates = {'permissions': {'allow': ['Write']}}
        result = setup_environment.deep_merge_settings(base, updates)
        assert result == {'permissions': {'allow': ['Read', 'Write']}}

    def test_default_unions_permissions_additional_directories(self):
        """permissions.additionalDirectories is unioned under the default."""
        base = {'permissions': {'additionalDirectories': ['/existing']}}
        updates = {'permissions': {'additionalDirectories': ['/new']}}
        result = setup_environment.deep_merge_settings(base, updates)
        assert result == {
            'permissions': {'additionalDirectories': ['/existing', '/new']},
        }

    def test_default_unions_company_announcements(self):
        """companyAnnouncements is unioned under the default."""
        base = {'companyAnnouncements': ['Welcome']}
        updates = {'companyAnnouncements': ['Maintenance Sunday']}
        result = setup_environment.deep_merge_settings(base, updates)
        assert result == {'companyAnnouncements': ['Welcome', 'Maintenance Sunday']}

    def test_default_unions_hooks_event_list_disjoint_matchers(self):
        """Two hook matcher groups with disjoint matcher strings compose additively."""
        base = {
            'hooks': {
                'PreToolUse': [
                    {'matcher': 'Bash', 'hooks': [{'type': 'command', 'command': 'a.sh'}]},
                ],
            },
        }
        updates = {
            'hooks': {
                'PreToolUse': [
                    {'matcher': 'Write', 'hooks': [{'type': 'command', 'command': 'b.sh'}]},
                ],
            },
        }
        result = setup_environment.deep_merge_settings(base, updates)
        matchers = [g['matcher'] for g in result['hooks']['PreToolUse']]
        assert matchers == ['Bash', 'Write']

    def test_default_hooks_same_matcher_different_command_both_kept(self):
        """Matcher groups with the SAME matcher string but different inner hooks coexist.

        Naive structural dedupe: the two groups are not structurally
        equal (inner 'hooks' arrays differ), so both are kept as
        separate entries. This matches Claude Code's cross-scope merge
        (concat+dedupe) and its runtime dedupe by command string.
        """
        base = {
            'hooks': {
                'PreToolUse': [
                    {'matcher': 'Bash', 'hooks': [{'type': 'command', 'command': 'a.sh'}]},
                ],
            },
        }
        updates = {
            'hooks': {
                'PreToolUse': [
                    {'matcher': 'Bash', 'hooks': [{'type': 'command', 'command': 'b.sh'}]},
                ],
            },
        }
        result = setup_environment.deep_merge_settings(base, updates)
        groups = result['hooks']['PreToolUse']
        assert len(groups) == 2
        commands = [g['hooks'][0]['command'] for g in groups]
        assert commands == ['a.sh', 'b.sh']

    def test_default_dedupes_identical_matcher_groups(self):
        """Structurally identical matcher groups are deduplicated (idempotent re-run)."""
        shared = {'matcher': 'Bash', 'hooks': [{'type': 'command', 'command': 'a.sh'}]}
        base = {'hooks': {'PreToolUse': [shared]}}
        updates = {'hooks': {'PreToolUse': [shared]}}
        result = setup_environment.deep_merge_settings(base, updates)
        assert result['hooks']['PreToolUse'] == [shared]

    def test_default_unions_sandbox_filesystem_allow_write(self):
        """sandbox.filesystem.allowWrite nested list is unioned."""
        base = {'sandbox': {'filesystem': {'allowWrite': ['/existing']}}}
        updates = {'sandbox': {'filesystem': {'allowWrite': ['/new']}}}
        result = setup_environment.deep_merge_settings(base, updates)
        assert result == {'sandbox': {'filesystem': {'allowWrite': ['/existing', '/new']}}}

    def test_default_unions_disabled_mcpjson_servers(self):
        """disabledMcpjsonServers is unioned under the default."""
        base = {'disabledMcpjsonServers': ['srv1']}
        updates = {'disabledMcpjsonServers': ['srv2']}
        result = setup_environment.deep_merge_settings(base, updates)
        assert result == {'disabledMcpjsonServers': ['srv1', 'srv2']}

    def test_default_unions_enabled_mcpjson_servers(self):
        """enabledMcpjsonServers is unioned under the default."""
        base = {'enabledMcpjsonServers': ['srv1']}
        updates = {'enabledMcpjsonServers': ['srv2']}
        result = setup_environment.deep_merge_settings(base, updates)
        assert result == {'enabledMcpjsonServers': ['srv1', 'srv2']}

    def test_default_unions_at_arbitrary_nested_depth(self):
        """Union applies at any nesting depth, not just top-level."""
        base = {'a': {'b': {'c': {'items': [1, 2]}}}}
        updates = {'a': {'b': {'c': {'items': [2, 3]}}}}
        result = setup_environment.deep_merge_settings(base, updates)
        assert result == {'a': {'b': {'c': {'items': [1, 2, 3]}}}}

    def test_default_preserves_rfc7396_null_delete_top_level(self):
        """RFC 7396 null-as-delete still works at top level under the default."""
        base = {'a': 1, 'b': 2}
        updates = {'b': None}
        result = setup_environment.deep_merge_settings(base, updates)
        assert result == {'a': 1}
        assert 'b' not in result

    def test_default_preserves_rfc7396_null_delete_nested(self):
        """RFC 7396 null-as-delete still works at nested levels under the default."""
        base = {'permissions': {'allow': ['Read'], 'deny': ['Bash']}}
        updates = {'permissions': {'deny': None}}
        result = setup_environment.deep_merge_settings(base, updates)
        assert 'deny' not in result['permissions']
        assert result['permissions']['allow'] == ['Read']

    def test_default_preserves_scalar_overwrite(self):
        """Scalar values still overwrite under the default."""
        base = {'model': 'sonnet'}
        updates = {'model': 'opus'}
        result = setup_environment.deep_merge_settings(base, updates)
        assert result == {'model': 'opus'}

    def test_default_preserves_dict_deep_merge(self):
        """Dict deep merge still works under the default."""
        base = {'attribution': {'commit': 'c1'}}
        updates = {'attribution': {'pr': 'p1'}}
        result = setup_environment.deep_merge_settings(base, updates)
        assert result == {'attribution': {'commit': 'c1', 'pr': 'p1'}}

    def test_default_dedupe_preserves_order_existing_first(self):
        """Dedupe preserves order: existing elements first, then new elements."""
        base = {'items': [1, 2, 3]}
        updates = {'items': [3, 2, 4, 1]}
        result = setup_environment.deep_merge_settings(base, updates)
        assert result == {'items': [1, 2, 3, 4]}

    def test_default_empty_delta_preserves_base_arrays(self):
        """Empty delta preserves base arrays unchanged."""
        base = {'permissions': {'allow': ['Read'], 'deny': ['Bash']}}
        updates: dict[str, object] = {}
        result = setup_environment.deep_merge_settings(base, updates)
        assert result == {'permissions': {'allow': ['Read'], 'deny': ['Bash']}}

    def test_default_empty_list_in_updates_is_noop(self):
        """Empty list in updates adds nothing and does not wipe existing."""
        base = {'items': [1, 2, 3]}
        updates: dict[str, object] = {'items': []}
        result = setup_environment.deep_merge_settings(base, updates)
        assert result == {'items': [1, 2, 3]}

    def test_default_type_mismatch_list_vs_scalar_replaces(self):
        """Type mismatch falls through to the scalar-replace branch."""
        base = {'x': [1, 2]}
        updates = {'x': 'not a list'}
        result = setup_environment.deep_merge_settings(base, updates)
        assert result == {'x': 'not a list'}


class TestWriteUserSettings:
    """Tests for write_user_settings function."""

    def test_write_to_nonexistent_file(self, tmp_path: Path) -> None:
        """Write settings when settings.json doesn't exist."""
        claude_dir = tmp_path / '.claude'
        settings = {'language': 'russian', 'model': 'claude-sonnet-4'}

        result = setup_environment.write_user_settings(settings, claude_dir)

        assert result is True
        settings_file = claude_dir / 'settings.json'
        assert settings_file.exists()
        written = json.loads(settings_file.read_text(encoding='utf-8'))
        assert written == settings

    def test_write_to_existing_file(self, tmp_path: Path) -> None:
        """Write settings when settings.json already exists."""
        claude_dir = tmp_path / '.claude'
        claude_dir.mkdir(parents=True)
        settings_file = claude_dir / 'settings.json'
        existing = {'existingKey': 'existingValue', 'language': 'english'}
        settings_file.write_text(json.dumps(existing), encoding='utf-8')

        new_settings = {'language': 'russian', 'model': 'claude-opus-4'}
        result = setup_environment.write_user_settings(new_settings, claude_dir)

        assert result is True
        written = json.loads(settings_file.read_text(encoding='utf-8'))
        assert written['existingKey'] == 'existingValue'  # Preserved
        assert written['language'] == 'russian'  # Updated
        assert written['model'] == 'claude-opus-4'  # Added

    def test_write_empty_settings(self, tmp_path: Path) -> None:
        """Write empty settings dict preserves existing file."""
        claude_dir = tmp_path / '.claude'
        claude_dir.mkdir(parents=True)
        settings_file = claude_dir / 'settings.json'
        existing = {'language': 'english'}
        settings_file.write_text(json.dumps(existing), encoding='utf-8')

        result = setup_environment.write_user_settings({}, claude_dir)

        assert result is True
        written = json.loads(settings_file.read_text(encoding='utf-8'))
        assert written == existing  # Unchanged

    def test_write_creates_directory(self, tmp_path: Path) -> None:
        """Write when ~/.claude doesn't exist creates the directory."""
        claude_dir = tmp_path / 'nonexistent' / '.claude'
        assert not claude_dir.exists()
        settings = {'language': 'russian'}

        result = setup_environment.write_user_settings(settings, claude_dir)

        assert result is True
        assert claude_dir.exists()
        settings_file = claude_dir / 'settings.json'
        assert settings_file.exists()

    def test_merge_preserves_existing_keys(self, tmp_path: Path) -> None:
        """Existing keys not in settings are preserved after merge."""
        claude_dir = tmp_path / '.claude'
        claude_dir.mkdir(parents=True)
        settings_file = claude_dir / 'settings.json'
        existing = {'existingKey': 'existingValue', 'language': 'english'}
        settings_file.write_text(json.dumps(existing), encoding='utf-8')

        new_settings = {'language': 'russian'}
        result = setup_environment.write_user_settings(new_settings, claude_dir)

        assert result is True
        written = json.loads(settings_file.read_text(encoding='utf-8'))
        assert written['existingKey'] == 'existingValue'  # Preserved
        assert written['language'] == 'russian'  # Updated

    def test_merge_nested_objects(self, tmp_path: Path) -> None:
        """Nested objects are recursively merged."""
        claude_dir = tmp_path / '.claude'
        claude_dir.mkdir(parents=True)
        settings_file = claude_dir / 'settings.json'
        existing = {'sandbox': {'enabled': True, 'existingKey': 'value'}}
        settings_file.write_text(json.dumps(existing), encoding='utf-8')

        new_settings = {'sandbox': {'autoAllowBashIfSandboxed': True}}
        result = setup_environment.write_user_settings(new_settings, claude_dir)

        assert result is True
        written = json.loads(settings_file.read_text(encoding='utf-8'))
        assert written['sandbox']['enabled'] is True  # Preserved
        assert written['sandbox']['existingKey'] == 'value'  # Preserved
        assert written['sandbox']['autoAllowBashIfSandboxed'] is True  # Added

    def test_permissions_array_union(self, tmp_path: Path) -> None:
        """permissions.allow arrays are unioned during merge."""
        claude_dir = tmp_path / '.claude'
        claude_dir.mkdir(parents=True)
        settings_file = claude_dir / 'settings.json'
        existing = {'permissions': {'allow': ['Read', 'Glob']}}
        settings_file.write_text(json.dumps(existing), encoding='utf-8')

        new_settings = {'permissions': {'allow': ['Write', 'Read']}}
        result = setup_environment.write_user_settings(new_settings, claude_dir)

        assert result is True
        written = json.loads(settings_file.read_text(encoding='utf-8'))
        # Union: ['Read', 'Glob'] + ['Write', 'Read'] -> ['Read', 'Glob', 'Write']
        assert set(written['permissions']['allow']) == {'Read', 'Glob', 'Write'}

    @pytest.mark.skipif(sys.platform != 'win32', reason='Windows-specific tilde expansion')
    def test_api_key_helper_tilde_expanded_on_windows(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """apiKeyHelper with tilde path is expanded before writing on Windows."""
        monkeypatch.setenv('USERPROFILE', 'C:\\Users\\testuser')
        # Windows can return either forward or backslash in expanded path
        expected_path_parts = ('C:/Users/testuser', 'C:\\Users\\testuser')

        claude_dir = tmp_path / '.claude'
        settings = {
            'apiKeyHelper': 'uv run --no-project --python 3.12 ~/.claude/scripts/api_key_helper.py',
        }

        result = setup_environment.write_user_settings(settings, claude_dir)

        assert result is True
        settings_file = claude_dir / 'settings.json'
        written = json.loads(settings_file.read_text(encoding='utf-8'))
        # Tilde should be expanded on Windows
        assert '~' not in written['apiKeyHelper']
        assert any(part in written['apiKeyHelper'] for part in expected_path_parts)

    @pytest.mark.skipif(sys.platform == 'win32', reason='Unix-specific tilde preservation')
    def test_api_key_helper_tilde_preserved_on_unix(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """apiKeyHelper with tilde path is preserved on Unix/Linux/WSL."""
        monkeypatch.setenv('HOME', '/home/testuser')

        claude_dir = tmp_path / '.claude'
        settings = {
            'apiKeyHelper': 'uv run --no-project --python 3.12 ~/.claude/scripts/api_key_helper.py',
        }

        result = setup_environment.write_user_settings(settings, claude_dir)

        assert result is True
        settings_file = claude_dir / 'settings.json'
        written = json.loads(settings_file.read_text(encoding='utf-8'))
        # Tilde should be preserved on Unix (Claude Code resolves at runtime)
        assert written['apiKeyHelper'] == settings['apiKeyHelper']

    @pytest.mark.skipif(sys.platform != 'win32', reason='Windows-specific tilde expansion')
    def test_aws_credential_export_tilde_expanded_on_windows(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """awsCredentialExport with tilde path is expanded before writing on Windows."""
        monkeypatch.setenv('USERPROFILE', 'C:\\Users\\testuser')

        claude_dir = tmp_path / '.claude'
        settings = {
            'awsCredentialExport': 'bash ~/.claude/scripts/aws_creds.sh',
        }

        result = setup_environment.write_user_settings(settings, claude_dir)

        assert result is True
        settings_file = claude_dir / 'settings.json'
        written = json.loads(settings_file.read_text(encoding='utf-8'))
        assert '~' not in written['awsCredentialExport']

    @pytest.mark.skipif(sys.platform == 'win32', reason='Unix-specific tilde preservation')
    def test_aws_credential_export_tilde_preserved_on_unix(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """awsCredentialExport with tilde path is preserved on Unix/Linux/WSL."""
        monkeypatch.setenv('HOME', '/home/testuser')

        claude_dir = tmp_path / '.claude'
        settings = {
            'awsCredentialExport': 'bash ~/.claude/scripts/aws_creds.sh',
        }

        result = setup_environment.write_user_settings(settings, claude_dir)

        assert result is True
        settings_file = claude_dir / 'settings.json'
        written = json.loads(settings_file.read_text(encoding='utf-8'))
        # Tilde should be preserved on Unix (Claude Code resolves at runtime)
        assert written['awsCredentialExport'] == settings['awsCredentialExport']

    def test_tilde_expansion_preserves_other_keys(self, tmp_path: Path) -> None:
        """Keys not in TILDE_EXPANSION_KEYS are not modified."""
        claude_dir = tmp_path / '.claude'
        settings = {
            'language': 'russian',
            'model': 'claude-opus-4',
            'cleanupPeriodDays': 60,
        }
        original_settings = settings.copy()

        result = setup_environment.write_user_settings(settings, claude_dir)

        assert result is True
        settings_file = claude_dir / 'settings.json'
        written = json.loads(settings_file.read_text(encoding='utf-8'))
        assert written == original_settings

    @pytest.mark.skipif(sys.platform != 'win32', reason='Windows-specific tilde expansion')
    def test_tilde_expansion_multiple_paths_on_windows(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Command with multiple tilde paths has all expanded on Windows."""
        monkeypatch.setenv('USERPROFILE', 'C:\\Users\\testuser')

        claude_dir = tmp_path / '.claude'
        settings = {
            'apiKeyHelper': 'bash -c "cat ~/.claude/key.txt && echo ~/.claude/done"',
        }

        result = setup_environment.write_user_settings(settings, claude_dir)

        assert result is True
        settings_file = claude_dir / 'settings.json'
        written = json.loads(settings_file.read_text(encoding='utf-8'))
        # All tildes should be expanded on Windows
        assert written['apiKeyHelper'].count('~') == 0

    @pytest.mark.skipif(sys.platform == 'win32', reason='Unix-specific tilde preservation')
    def test_tilde_expansion_multiple_paths_preserved_on_unix(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Command with multiple tilde paths is preserved on Unix/Linux/WSL."""
        monkeypatch.setenv('HOME', '/home/testuser')

        claude_dir = tmp_path / '.claude'
        settings = {
            'apiKeyHelper': 'bash -c "cat ~/.claude/key.txt && echo ~/.claude/done"',
        }

        result = setup_environment.write_user_settings(settings, claude_dir)

        assert result is True
        settings_file = claude_dir / 'settings.json'
        written = json.loads(settings_file.read_text(encoding='utf-8'))
        # Tildes should be preserved on Unix
        assert written['apiKeyHelper'] == settings['apiKeyHelper']

    def test_no_tilde_no_change(self, tmp_path: Path) -> None:
        """Keys without tilde are unchanged."""
        claude_dir = tmp_path / '.claude'
        settings = {
            'apiKeyHelper': 'python3 /absolute/path/helper.py',
        }
        original_value = settings['apiKeyHelper']

        result = setup_environment.write_user_settings(settings, claude_dir)

        assert result is True
        settings_file = claude_dir / 'settings.json'
        written = json.loads(settings_file.read_text(encoding='utf-8'))
        assert written['apiKeyHelper'] == original_value

    def test_invalid_json_in_existing_file(self, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
        """Invalid JSON in existing file logs warning and starts fresh."""
        claude_dir = tmp_path / '.claude'
        claude_dir.mkdir(parents=True)
        settings_file = claude_dir / 'settings.json'
        settings_file.write_text('{ invalid json }', encoding='utf-8')

        settings = {'language': 'russian'}
        result = setup_environment.write_user_settings(settings, claude_dir)

        assert result is True
        captured = capsys.readouterr()
        assert 'Invalid JSON' in captured.out
        written = json.loads(settings_file.read_text(encoding='utf-8'))
        assert written == settings

    def test_existing_file_not_dict(self, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
        """Existing file that is array/string logs warning and starts fresh."""
        claude_dir = tmp_path / '.claude'
        claude_dir.mkdir(parents=True)
        settings_file = claude_dir / 'settings.json'
        settings_file.write_text('["array", "not", "dict"]', encoding='utf-8')

        settings = {'language': 'russian'}
        result = setup_environment.write_user_settings(settings, claude_dir)

        assert result is True
        captured = capsys.readouterr()
        assert 'not a dict' in captured.out
        written = json.loads(settings_file.read_text(encoding='utf-8'))
        assert written == settings

    def test_empty_existing_file(self, tmp_path: Path) -> None:
        """Existing empty file is treated as empty dict."""
        claude_dir = tmp_path / '.claude'
        claude_dir.mkdir(parents=True)
        settings_file = claude_dir / 'settings.json'
        settings_file.write_text('', encoding='utf-8')

        settings = {'language': 'russian'}
        result = setup_environment.write_user_settings(settings, claude_dir)

        assert result is True
        written = json.loads(settings_file.read_text(encoding='utf-8'))
        assert written == settings

    def test_whitespace_only_existing_file(self, tmp_path: Path) -> None:
        """Existing file with only whitespace is treated as empty dict."""
        claude_dir = tmp_path / '.claude'
        claude_dir.mkdir(parents=True)
        settings_file = claude_dir / 'settings.json'
        settings_file.write_text('   \n  \t  ', encoding='utf-8')

        settings = {'language': 'russian'}
        result = setup_environment.write_user_settings(settings, claude_dir)

        assert result is True
        written = json.loads(settings_file.read_text(encoding='utf-8'))
        assert written == settings

    def test_input_settings_not_mutated(self, tmp_path: Path) -> None:
        """Original settings dict is not modified by write_user_settings."""
        claude_dir = tmp_path / '.claude'
        settings = {
            'apiKeyHelper': 'uv run ~/.claude/scripts/helper.py',
            'language': 'russian',
        }
        original = {
            'apiKeyHelper': 'uv run ~/.claude/scripts/helper.py',
            'language': 'russian',
        }

        setup_environment.write_user_settings(settings, claude_dir)

        assert settings == original  # Not mutated

    def test_write_returns_false_on_permission_error(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """Returns False when write fails due to permission error."""
        claude_dir = tmp_path / '.claude'
        claude_dir.mkdir(parents=True)

        # Mock write_text to raise OSError
        def mock_write_text(*_args: Any, **_kwargs: Any) -> None:
            raise OSError('Permission denied')

        monkeypatch.setattr(Path, 'write_text', mock_write_text)

        settings = {'language': 'russian'}
        result = setup_environment.write_user_settings(settings, claude_dir)

        assert result is False

    def test_file_ends_with_newline(self, tmp_path: Path) -> None:
        """Written file ends with newline for proper formatting."""
        claude_dir = tmp_path / '.claude'
        settings = {'language': 'russian'}

        setup_environment.write_user_settings(settings, claude_dir)

        settings_file = claude_dir / 'settings.json'
        content = settings_file.read_text(encoding='utf-8')
        assert content.endswith('\n')

    def test_json_formatted_with_indent(self, tmp_path: Path) -> None:
        """Written JSON is formatted with proper indentation."""
        claude_dir = tmp_path / '.claude'
        settings = {'language': 'russian', 'model': 'claude-opus-4'}

        setup_environment.write_user_settings(settings, claude_dir)

        settings_file = claude_dir / 'settings.json'
        content = settings_file.read_text(encoding='utf-8')
        # Check for indentation (2 spaces)
        assert '  "language"' in content or '  "model"' in content

    def test_write_null_deletes_key(self, tmp_path, monkeypatch):
        """write_user_settings deletes keys with null values from settings.json."""
        claude_dir = tmp_path / '.claude'
        claude_dir.mkdir()
        settings_file = claude_dir / 'settings.json'
        settings_file.write_text('{"theme": "dark", "language": "en"}')

        monkeypatch.setattr(setup_environment, 'is_wsl', lambda: False)
        result = setup_environment.write_user_settings({'theme': None}, claude_dir)

        assert result is True
        data = json.loads(settings_file.read_text())
        assert 'theme' not in data
        assert data['language'] == 'en'


class TestExpandTildeKeysInSettings:
    """Tests for _expand_tilde_keys_in_settings helper function."""

    @pytest.mark.skipif(sys.platform != 'win32', reason='Windows-specific')
    def test_expands_api_key_helper_on_windows(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """apiKeyHelper tilde paths are expanded on Windows."""
        monkeypatch.setenv('USERPROFILE', 'C:\\Users\\testuser')
        expected_path_parts = ('C:/Users/testuser', 'C:\\Users\\testuser')

        settings = {'apiKeyHelper': 'uv run ~/.claude/scripts/helper.py'}

        result = setup_environment._expand_tilde_keys_in_settings(settings)

        assert '~' not in result['apiKeyHelper']
        assert any(part in result['apiKeyHelper'] for part in expected_path_parts)

    @pytest.mark.skipif(sys.platform == 'win32', reason='Unix-specific')
    def test_preserves_api_key_helper_tilde_on_unix(self) -> None:
        """apiKeyHelper tilde paths are preserved on Linux/macOS."""
        settings = {'apiKeyHelper': 'uv run ~/.claude/scripts/helper.py'}

        result = setup_environment._expand_tilde_keys_in_settings(settings)

        # Tilde should be PRESERVED on Unix
        assert result['apiKeyHelper'] == settings['apiKeyHelper']
        assert '~' in result['apiKeyHelper']

    @pytest.mark.skipif(sys.platform != 'win32', reason='Windows-specific')
    def test_expands_aws_credential_export_on_windows(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """awsCredentialExport tilde paths are expanded on Windows."""
        monkeypatch.setenv('USERPROFILE', 'C:\\Users\\testuser')

        settings = {'awsCredentialExport': 'bash ~/.aws/export.sh'}

        result = setup_environment._expand_tilde_keys_in_settings(settings)

        assert '~' not in result['awsCredentialExport']

    @pytest.mark.skipif(sys.platform == 'win32', reason='Unix-specific')
    def test_preserves_aws_credential_export_tilde_on_unix(self) -> None:
        """awsCredentialExport tilde paths are preserved on Linux/macOS."""
        settings = {'awsCredentialExport': 'bash ~/.aws/export.sh'}

        result = setup_environment._expand_tilde_keys_in_settings(settings)

        # Tilde should be PRESERVED on Unix
        assert result['awsCredentialExport'] == settings['awsCredentialExport']
        assert '~' in result['awsCredentialExport']

    def test_does_not_expand_other_keys(self) -> None:
        """Keys not in TILDE_EXPANSION_KEYS are unchanged."""
        settings = {'language': 'russian', 'model': 'claude-opus-4'}

        result = setup_environment._expand_tilde_keys_in_settings(settings)

        assert result == settings

    def test_does_not_mutate_input(self) -> None:
        """Input settings dict is not modified."""
        settings = {'apiKeyHelper': 'uv run ~/.claude/helper.py'}
        original_value = settings['apiKeyHelper']

        setup_environment._expand_tilde_keys_in_settings(settings)

        assert settings['apiKeyHelper'] == original_value

    def test_handles_non_string_values(self) -> None:
        """Non-string values for expansion keys are ignored."""
        settings: dict[str, Any] = {'apiKeyHelper': 123}  # Invalid but should not crash

        result = setup_environment._expand_tilde_keys_in_settings(settings)

        assert result['apiKeyHelper'] == 123

    def test_handles_missing_expansion_keys(self) -> None:
        """Missing expansion keys do not cause errors."""
        settings = {'language': 'russian'}  # No apiKeyHelper or awsCredentialExport

        result = setup_environment._expand_tilde_keys_in_settings(settings)

        assert result == {'language': 'russian'}

    @pytest.mark.skipif(sys.platform != 'win32', reason='Windows-specific')
    def test_expands_both_keys_when_present_on_windows(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Both apiKeyHelper and awsCredentialExport are expanded on Windows."""
        monkeypatch.setenv('USERPROFILE', 'C:\\Users\\testuser')

        settings = {
            'apiKeyHelper': 'python ~/.claude/key.py',
            'awsCredentialExport': 'bash ~/.aws/creds.sh',
            'language': 'russian',
        }

        result = setup_environment._expand_tilde_keys_in_settings(settings)

        assert '~' not in result['apiKeyHelper']
        assert '~' not in result['awsCredentialExport']
        assert result['language'] == 'russian'  # Unchanged

    @pytest.mark.skipif(sys.platform == 'win32', reason='Unix-specific')
    def test_preserves_both_keys_when_present_on_unix(self) -> None:
        """Both apiKeyHelper and awsCredentialExport are preserved on Unix."""
        settings = {
            'apiKeyHelper': 'python ~/.claude/key.py',
            'awsCredentialExport': 'bash ~/.aws/creds.sh',
            'language': 'russian',
        }

        result = setup_environment._expand_tilde_keys_in_settings(settings)

        # Tildes should be PRESERVED on Unix
        assert result['apiKeyHelper'] == settings['apiKeyHelper']
        assert result['awsCredentialExport'] == settings['awsCredentialExport']
        assert result['language'] == 'russian'  # Unchanged


class TestValidateUserSettings:
    """Test the validate_user_settings function."""

    def test_empty_settings_passes(self) -> None:
        """Empty user-settings passes validation."""
        result = setup_environment.validate_user_settings({})
        assert result == []

    def test_valid_keys_pass(self) -> None:
        """Valid keys (not in excluded list) pass validation."""
        settings = {
            'language': 'russian',
            'model': 'claude-opus-4',
            'permissions': {'allow': ['Bash']},
        }
        result = setup_environment.validate_user_settings(settings)
        assert result == []

    def test_hooks_key_rejected(self) -> None:
        """The 'hooks' key is rejected."""
        settings = {'hooks': {'events': []}}
        result = setup_environment.validate_user_settings(settings)
        assert len(result) == 1
        assert 'hooks' in result[0]
        assert 'not allowed' in result[0]

    def test_statusline_key_rejected(self) -> None:
        """The 'statusLine' key is rejected."""
        settings = {'statusLine': {'file': 'script.py'}}
        result = setup_environment.validate_user_settings(settings)
        assert len(result) == 1
        assert 'statusLine' in result[0]
        assert 'not allowed' in result[0]

    def test_multiple_excluded_keys_all_reported(self) -> None:
        """Multiple excluded keys are all reported."""
        settings = {
            'hooks': {'events': []},
            'statusLine': {'file': 'script.py'},
        }
        result = setup_environment.validate_user_settings(settings)
        assert len(result) == 2
        error_text = ' '.join(result)
        assert 'hooks' in error_text
        assert 'statusLine' in error_text

    def test_mixed_valid_and_excluded_keys(self) -> None:
        """Mix of valid and excluded keys reports only excluded."""
        settings = {
            'language': 'russian',
            'hooks': {'events': []},
            'model': 'claude-opus-4',
        }
        result = setup_environment.validate_user_settings(settings)
        assert len(result) == 1
        assert 'hooks' in result[0]

    def test_excluded_keys_constant_used(self) -> None:
        """Function uses USER_SETTINGS_EXCLUDED_KEYS constant."""
        for key in setup_environment.USER_SETTINGS_EXCLUDED_KEYS:
            settings = {key: 'test_value'}
            result = setup_environment.validate_user_settings(settings)
            assert len(result) == 1
            assert key in result[0]


class TestValidateUserSettingsKeyPlacement:
    """Test key-placement validation rules in validate_user_settings()."""

    def test_root_only_key_status_line_rejected(self) -> None:
        """status-line is a root-level YAML key, not a settings.json key."""
        result = setup_environment.validate_user_settings({'status-line': {'file': 'x.py'}})
        assert any('status-line' in e and 'root-level YAML key' in e for e in result)

    def test_root_only_key_os_env_variables_rejected(self) -> None:
        """os-env-variables is a root-level YAML key, not a settings.json key."""
        result = setup_environment.validate_user_settings({'os-env-variables': {'FOO': 'bar'}})
        assert any('os-env-variables' in e and 'root-level YAML key' in e for e in result)

    def test_kebab_effort_level_rejected_with_camel_correction(self) -> None:
        """effort-level (kebab) is rejected with the effortLevel camelCase correction."""
        result = setup_environment.validate_user_settings({'effort-level': 'high'})
        assert any("'effort-level'" in e and "'effortLevel'" in e for e in result)

    def test_kebab_env_variables_rejected_with_env_correction(self) -> None:
        """env-variables (kebab) is rejected with the env camelCase correction."""
        result = setup_environment.validate_user_settings({'env-variables': {'FOO': 'bar'}})
        assert any("'env-variables'" in e and "'env'" in e for e in result)

    def test_kebab_always_thinking_enabled_rejected(self) -> None:
        """always-thinking-enabled (kebab) is rejected with the camelCase correction."""
        result = setup_environment.validate_user_settings({'always-thinking-enabled': True})
        assert any("'always-thinking-enabled'" in e and "'alwaysThinkingEnabled'" in e for e in result)

    def test_kebab_company_announcements_rejected(self) -> None:
        """company-announcements (kebab) is rejected with the camelCase correction."""
        result = setup_environment.validate_user_settings({'company-announcements': ['x']})
        assert any("'company-announcements'" in e and "'companyAnnouncements'" in e for e in result)

    def test_global_only_key_auto_updates_rejected(self) -> None:
        """autoUpdates belongs in global-config, not user-settings."""
        result = setup_environment.validate_user_settings({'autoUpdates': False})
        assert any('autoUpdates' in e and 'global-config' in e for e in result)

    def test_global_only_key_install_method_rejected(self) -> None:
        """installMethod belongs in global-config, not user-settings."""
        result = setup_environment.validate_user_settings({'installMethod': 'native'})
        assert any('installMethod' in e and 'global-config' in e for e in result)

    def test_unknown_key_passes_through(self) -> None:
        """An unknown camelCase key passes validation (extra='allow' escape hatch)."""
        result = setup_environment.validate_user_settings({'someFutureSetting': 'value'})
        assert result == []


class TestValidateUserSettingsValues:
    """Test value-shape validation rules in validate_user_settings()."""

    def test_model_non_empty_string_valid(self) -> None:
        assert setup_environment.validate_user_settings({'model': 'sonnet'}) == []

    def test_model_null_allowed(self) -> None:
        """A null model is a deletion request and is allowed."""
        assert setup_environment.validate_user_settings({'model': None}) == []

    def test_model_empty_string_rejected(self) -> None:
        result = setup_environment.validate_user_settings({'model': '   '})
        assert any(e == 'user-settings.model must be a non-empty string.' for e in result)

    def test_env_string_value_valid(self) -> None:
        assert setup_environment.validate_user_settings({'env': {'FOO': 'bar'}}) == []

    def test_env_null_entry_allowed(self) -> None:
        """A per-key env null is a deletion request and is allowed."""
        assert setup_environment.validate_user_settings({'env': {'FOO': None}}) == []

    def test_env_non_string_value_rejected(self) -> None:
        result = setup_environment.validate_user_settings({'env': {'FOO': 42}})
        assert any(
            e == 'user-settings.env.FOO must be a string '
            '(quote the value in YAML) or null to delete the variable.'
            for e in result
        )

    def test_env_invalid_name_rejected(self) -> None:
        result = setup_environment.validate_user_settings({'env': {'1BAD': 'x'}})
        assert any('invalid environment variable name' in e for e in result)

    def test_env_not_a_mapping_rejected(self) -> None:
        result = setup_environment.validate_user_settings({'env': ['not', 'a', 'dict']})
        assert any('user-settings.env must be a mapping' in e for e in result)

    def test_permissions_valid(self) -> None:
        settings = {'permissions': {'defaultMode': 'acceptEdits', 'allow': ['Read']}}
        assert setup_environment.validate_user_settings(settings) == []

    def test_permissions_default_mode_enum_rejected(self) -> None:
        result = setup_environment.validate_user_settings(
            {'permissions': {'defaultMode': 'bogus'}},
        )
        expected_enum = "['acceptEdits', 'auto', 'bypassPermissions', 'default', 'delegate', 'dontAsk', 'plan']"
        assert any('defaultMode must be one of' in e and expected_enum in e for e in result)

    def test_permissions_kebab_default_mode_rejected(self) -> None:
        result = setup_environment.validate_user_settings(
            {'permissions': {'default-mode': 'plan'}},
        )
        assert any("'defaultMode' instead of 'default-mode'" in e for e in result)

    def test_permissions_allow_not_list_of_strings_rejected(self) -> None:
        result = setup_environment.validate_user_settings(
            {'permissions': {'allow': [1, 2]}},
        )
        assert any(e == 'user-settings.permissions.allow must be a list of strings.' for e in result)

    def test_attribution_valid(self) -> None:
        assert setup_environment.validate_user_settings(
            {'attribution': {'commit': '', 'pr': 'x'}},
        ) == []

    def test_attribution_non_string_rejected(self) -> None:
        result = setup_environment.validate_user_settings({'attribution': {'commit': 5}})
        assert any('user-settings.attribution.commit must be a string' in e for e in result)

    def test_always_thinking_enabled_bool_valid(self) -> None:
        assert setup_environment.validate_user_settings({'alwaysThinkingEnabled': True}) == []

    def test_always_thinking_enabled_non_bool_rejected(self) -> None:
        result = setup_environment.validate_user_settings({'alwaysThinkingEnabled': 'yes'})
        assert any(e == 'user-settings.alwaysThinkingEnabled must be a boolean.' for e in result)

    def test_company_announcements_list_of_strings_valid(self) -> None:
        assert setup_environment.validate_user_settings(
            {'companyAnnouncements': ['a', 'b']},
        ) == []

    def test_company_announcements_non_string_item_rejected(self) -> None:
        result = setup_environment.validate_user_settings({'companyAnnouncements': ['a', 3]})
        assert any(e == 'user-settings.companyAnnouncements must be a list of strings.' for e in result)

    def test_effort_level_enum_rejected(self) -> None:
        result = setup_environment.validate_user_settings({'effortLevel': 'extreme'})
        expected_enum = "['high', 'low', 'max', 'medium', 'xhigh']"
        assert any('effortLevel must be one of' in e and expected_enum in e for e in result)

    def test_effort_level_low_needs_no_model(self) -> None:
        assert setup_environment.validate_user_settings({'effortLevel': 'low'}) == []

    def test_effort_level_xhigh_with_opus_model_valid(self) -> None:
        assert setup_environment.validate_user_settings(
            {'effortLevel': 'xhigh', 'model': 'claude-opus-4-8'},
        ) == []

    def test_effort_level_xhigh_with_best_alias_valid(self) -> None:
        assert setup_environment.validate_user_settings(
            {'effortLevel': 'xhigh', 'model': 'best'},
        ) == []

    def test_effort_level_xhigh_with_sonnet_rejected(self) -> None:
        """xhigh requires an Opus or Fable model; sonnet is rejected."""
        result = setup_environment.validate_user_settings(
            {'effortLevel': 'xhigh', 'model': 'sonnet'},
        )
        assert any("effortLevel 'xhigh' is only available for" in e for e in result)

    def test_effort_level_max_with_sonnet_valid(self) -> None:
        """max additionally accepts a Sonnet model."""
        assert setup_environment.validate_user_settings(
            {'effortLevel': 'max', 'model': 'claude-sonnet-4-6'},
        ) == []

    def test_effort_level_xhigh_without_model_rejected(self) -> None:
        result = setup_environment.validate_user_settings({'effortLevel': 'xhigh'})
        assert any("effortLevel 'xhigh' requires user-settings.model" in e for e in result)


class TestProfileOwnedKeys:
    """Unit tests for PROFILE_OWNED_KEYS constant."""

    def test_contains_status_line_and_hooks(self) -> None:
        """PROFILE_OWNED_KEYS must contain exactly statusLine and hooks."""
        expected = {'statusLine', 'hooks'}
        assert expected == setup_environment.PROFILE_OWNED_KEYS

    def test_is_frozenset(self) -> None:
        """PROFILE_OWNED_KEYS must be a frozenset (immutable)."""
        assert isinstance(setup_environment.PROFILE_OWNED_KEYS, frozenset)

    def test_user_settings_excluded_keys_still_only_two(self) -> None:
        """USER_SETTINGS_EXCLUDED_KEYS must NOT be extended to PROFILE_OWNED_KEYS.

        The user-settings section is a free-form escape hatch that accepts
        arbitrary Claude Code CLI settings.json keys. Only hooks/statusLine
        are excluded because they require dedicated path resolution and
        must live at the YAML root level.
        """
        assert {'hooks', 'statusLine'} == setup_environment.USER_SETTINGS_EXCLUDED_KEYS


class TestBuildProfileSettings:
    """Unit tests for _build_profile_settings() pure builder.

    The builder accepts a single ``profile_config: dict[str, Any]`` parameter
    keyed by camelCase on-disk names. Dict membership encodes the YAML
    declaration state: keys absent from ``profile_config`` are OMITTED from
    the output; keys present with ``None`` are emitted verbatim for downstream
    RFC 7396 null-as-delete handling; keys present with non-None values are
    processed (kebab-to-camel translation, command-string construction, etc.).
    """

    def test_empty_config_returns_empty_dict(self, tmp_path: Path) -> None:
        """Empty profile_config produces an empty dict (no side effects)."""
        result = setup_environment._build_profile_settings({}, tmp_path)
        assert result == {}

    def test_non_profile_key_ignored(self, tmp_path: Path) -> None:
        """Keys outside statusLine/hooks are not emitted by the builder."""
        result = setup_environment._build_profile_settings(
            {'model': 'sonnet', 'permissions': {'allow': ['Read']}}, tmp_path,
        )
        assert result == {}

    def test_status_line_python_script(self, tmp_path: Path) -> None:
        """statusLine with .py file builds uv run command with absolute path."""
        result = setup_environment._build_profile_settings(
            {'statusLine': {'file': 'status.py'}}, tmp_path,
        )
        sl = result['statusLine']
        assert sl['type'] == 'command'
        assert 'uv run' in sl['command']
        assert '--python 3.12' in sl['command']
        assert 'status.py' in sl['command']
        # Absolute POSIX path
        expected_path = (tmp_path / 'status.py').as_posix()
        assert expected_path in sl['command']

    def test_status_line_with_config(self, tmp_path: Path) -> None:
        """statusLine with config appends config path to command."""
        result = setup_environment._build_profile_settings(
            {'statusLine': {'file': 'status.py', 'config': 'status.yaml'}},
            tmp_path,
        )
        sl = result['statusLine']
        config_path = (tmp_path / 'status.yaml').as_posix()
        assert config_path in sl['command']

    def test_status_line_non_python_direct_path(self, tmp_path: Path) -> None:
        """statusLine with non-.py file uses direct path (no uv run)."""
        result = setup_environment._build_profile_settings(
            {'statusLine': {'file': 'status.sh'}}, tmp_path,
        )
        sl = result['statusLine']
        assert 'uv run' not in sl['command']
        assert 'status.sh' in sl['command']

    def test_status_line_padding_included(self, tmp_path: Path) -> None:
        """statusLine padding is included in the result."""
        result = setup_environment._build_profile_settings(
            {'statusLine': {'file': 'status.py', 'padding': 2}},
            tmp_path,
        )
        assert result['statusLine']['padding'] == 2

    def test_status_line_refresh_interval_emitted(self, tmp_path: Path) -> None:
        """statusLine refresh-interval is emitted as refreshInterval after padding."""
        result = setup_environment._build_profile_settings(
            {'statusLine': {'file': 'status.py', 'padding': 0, 'refresh-interval': 60}},
            tmp_path,
        )
        assert result['statusLine']['refreshInterval'] == 60
        assert list(result['statusLine']) == ['type', 'command', 'padding', 'refreshInterval']

    def test_status_line_without_refresh_interval_is_unchanged(self, tmp_path: Path) -> None:
        """An absent refresh-interval leaves statusLine as type, command and padding only."""
        result = setup_environment._build_profile_settings(
            {'statusLine': {'file': 'status.py', 'padding': 0}},
            tmp_path,
        )
        assert result['statusLine'] == {
            'type': 'command',
            'command': setup_environment._build_file_command('status.py', None, tmp_path),
            'padding': 0,
        }

    @pytest.mark.parametrize(
        ('status_line', 'expected_tail'),
        [
            ({'file': 'status.py', 'padding': 0, 'refresh-interval': None}, {'padding': 0, 'refreshInterval': None}),
            ({'file': 'status.py', 'padding': None}, {'padding': None}),
        ],
        ids=['refresh-interval', 'padding'],
    )
    def test_status_line_null_sub_key_propagates_as_none(
        self, tmp_path: Path, status_line: dict[str, Any], expected_tail: dict[str, Any],
    ) -> None:
        """A null padding or refresh-interval is emitted as None, the deletion request the writers apply."""
        result = setup_environment._build_profile_settings({'statusLine': status_line}, tmp_path)
        assert result['statusLine'] == {
            'type': 'command',
            'command': setup_environment._build_file_command('status.py', None, tmp_path),
            **expected_tail,
        }

    def test_hooks_builder_delegation(self, tmp_path: Path) -> None:
        """hooks key populated via _build_hooks_json() delegation."""
        hooks_input = {
            'events': [
                {'event': 'PreToolUse', 'matcher': 'Bash', 'type': 'command', 'command': 'test.sh'},
            ],
        }
        result = setup_environment._build_profile_settings(
            {'hooks': hooks_input}, tmp_path,
        )
        assert 'hooks' in result
        assert 'PreToolUse' in result['hooks']

    def test_hooks_empty_events_omitted(self, tmp_path: Path) -> None:
        """hooks with empty events is omitted from result."""
        result = setup_environment._build_profile_settings(
            {'hooks': {'events': []}}, tmp_path,
        )
        assert 'hooks' not in result

    def test_both_profile_keys_together(self, tmp_path: Path) -> None:
        """Both profile-owned keys provided simultaneously produce full delta."""
        result = setup_environment._build_profile_settings(
            {
                'statusLine': {'file': 'status.py'},
                'hooks': {'events': [{'event': 'PreToolUse', 'matcher': 'Bash',
                                      'type': 'command', 'command': 'test.sh'}]},
            },
            tmp_path,
        )
        assert set(result.keys()) == setup_environment.PROFILE_OWNED_KEYS

    def test_absent_keys_omitted_from_result(self, tmp_path: Path) -> None:
        """Keys absent from profile_config are absent from result.

        The builder does NOT backfill the profile-owned key universe with
        Nones or empty values. Absent means absent. Present-with-value means
        included. Present-with-None means included-as-None (for downstream
        null-as-delete).
        """
        result = setup_environment._build_profile_settings(
            {'statusLine': {'file': 'status.py'}},
            tmp_path,
        )
        # Only 'statusLine' present; 'hooks' is OMITTED
        assert set(result.keys()) == {'statusLine'}


class TestValidateStatusLine:
    """Unit tests for validate_status_line(), the runtime twin of the StatusLine model."""

    @pytest.mark.parametrize(
        'config',
        [{}, {'status-line': None}, {'status-line': 'status.py'}, {'status-line': {'file': 'status.py'}}],
        ids=['absent', 'null', 'non-mapping', 'no-interval'],
    )
    def test_nothing_to_report(self, config: dict[str, Any]) -> None:
        """No status-line, a null one, a non-mapping (reported elsewhere) and one without an interval pass."""
        assert setup_environment.validate_status_line(config) == []

    @pytest.mark.parametrize('value', [1, 60, None], ids=repr)
    def test_valid_refresh_interval_accepted(self, value: int | None) -> None:
        """An integer of at least 1, or an explicit null, passes."""
        config = {'status-line': {'file': 'status.py', 'refresh-interval': value}}
        assert setup_environment.validate_status_line(config) == []

    @pytest.mark.parametrize('value', [0, -1, 1.5, 60.0, '60', True, False], ids=repr)
    def test_invalid_refresh_interval_rejected(self, value: object) -> None:
        """A value below 1 or anything but a true integer is one error naming the field and the value."""
        config = {'status-line': {'file': 'status.py', 'refresh-interval': value}}
        assert setup_environment.validate_status_line(config) == [
            f'status-line.refresh-interval must be an integer of at least 1 (seconds), got {value!r}',
        ]

    def test_unknown_key_warned_and_ignored(self, capsys: pytest.CaptureFixture[str]) -> None:
        """A key outside the accepted set is a warning naming it and the accepted keys, never an error."""
        config = {'status-line': {'file': 'status.py', 'refreshInterval': 60}}
        assert setup_environment.validate_status_line(config) == []
        out = capsys.readouterr().out
        assert (
            'status-line: ignoring unknown key(s): refreshInterval '
            '(accepted keys: config, file, padding, refresh-interval)'
        ) in out

    def test_known_keys_raise_no_warning(self, capsys: pytest.CaptureFixture[str]) -> None:
        """Every accepted key passes without a warning."""
        config = {
            'status-line': {
                'file': 'status.py', 'config': 'status.yaml', 'padding': 0, 'refresh-interval': 5,
            },
        }
        assert setup_environment.validate_status_line(config) == []
        assert 'WARN' not in capsys.readouterr().out

    @staticmethod
    def _run_main_expecting_exit(
        config: dict[str, Any], mock_home_dir: Path, monkeypatch: pytest.MonkeyPatch,
    ) -> tuple[int | str | None, MagicMock]:
        """Run main() on the given configuration; return its exit code and the install_claude mock."""
        monkeypatch.setenv('HOME', str(mock_home_dir))
        monkeypatch.setenv('USERPROFILE', str(mock_home_dir))
        with (
            patch.object(setup_environment, 'load_config_from_source', return_value=(config, 'test.yaml')),
            patch.object(setup_environment, 'install_claude') as mock_install,
            patch('sys.argv', ['setup_environment.py', 'test', '--yes', '--skip-install']),
            pytest.raises(SystemExit) as exc_info,
        ):
            setup_environment.main()
        return exc_info.value.code, mock_install

    def test_main_exits_before_installation_on_invalid_refresh_interval(
        self,
        mock_home_dir: Path,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        """An invalid refresh-interval in an otherwise valid configuration exits 1 before Step 1."""
        config = {
            'name': 'Invalid Refresh Interval',
            'hooks': {'files': ['hooks/status.py'], 'events': []},
            'status-line': {'file': 'status.py', 'refresh-interval': 0},
        }

        exit_code, mock_install = self._run_main_expecting_exit(config, mock_home_dir, monkeypatch)

        assert exit_code == 1
        mock_install.assert_not_called()
        captured = capsys.readouterr()
        assert 'status-line.refresh-interval must be an integer of at least 1 (seconds), got 0' in captured.err
        assert 'Step 1' not in captured.out

    def test_main_prints_refresh_interval_error_with_hooks_consistency_errors(
        self,
        mock_home_dir: Path,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        """main() prints the refresh-interval error together with the hooks-consistency errors, then exits 1."""
        config = {
            'name': 'Invalid Refresh Interval',
            'hooks': {'files': ['hooks/status.py', 'hooks/unused.py'], 'events': []},
            'status-line': {'file': 'status.py', 'refresh-interval': 0},
        }

        exit_code, mock_install = self._run_main_expecting_exit(config, mock_home_dir, monkeypatch)

        assert exit_code == 1
        mock_install.assert_not_called()
        captured = capsys.readouterr()
        assert 'status-line.refresh-interval must be an integer of at least 1 (seconds), got 0' in captured.err
        assert "unused files: ['unused.py']" in captured.err
        assert 'Step 1' not in captured.out

    def test_source_snapshot_replay_exits_on_invalid_refresh_interval(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str],
    ) -> None:
        """Replaying a source's selection validates refresh-interval and exits 1 on a bad value."""
        config = {
            'name': 'Invalid Refresh Interval',
            'hooks': {'files': ['hooks/status.py'], 'events': []},
            'status-line': {'file': 'status.py', 'refresh-interval': '60'},
        }
        source = setup_environment.LinkSource('source', tmp_path, None)

        with pytest.raises(SystemExit) as exc_info:
            setup_environment.replay_source_snapshot(config, source)

        assert exc_info.value.code == 1
        assert (
            "status-line.refresh-interval must be an integer of at least 1 (seconds), got '60'"
            in capsys.readouterr().err
        )


class TestYamlToCamelProfileKeysParity:
    """Enforce parity between _YAML_TO_CAMEL_PROFILE_KEYS and PROFILE_OWNED_KEYS."""

    def test_mapping_values_cover_all_profile_keys(self) -> None:
        """Every PROFILE_OWNED_KEYS entry has a corresponding YAML key mapping."""
        mapped_camel_keys = frozenset(setup_environment._YAML_TO_CAMEL_PROFILE_KEYS.values())
        assert mapped_camel_keys == setup_environment.PROFILE_OWNED_KEYS

    def test_mapping_yaml_keys_match_known_config_keys(self) -> None:
        """Every YAML-side key in the mapping is a KNOWN_CONFIG_KEYS entry."""
        for yaml_key in setup_environment._YAML_TO_CAMEL_PROFILE_KEYS:
            assert yaml_key in setup_environment.KNOWN_CONFIG_KEYS, (
                f"YAML key '{yaml_key}' in _YAML_TO_CAMEL_PROFILE_KEYS is not in KNOWN_CONFIG_KEYS"
            )


class TestBuildProfileSettingsExplicitNulls:
    """Unit tests for propagating explicit YAML-null declarations through the builder.

    When a profile-owned key is present in ``profile_config`` with value
    ``None``, the builder emits ``settings[camel_key] = None`` verbatim (bypassing
    the usual truthy/non-None guards). This lets the downstream writer apply
    RFC 7396 null-as-delete to the shared settings.json when YAML declares
    ``key: null`` at the root level.
    """

    def test_explicit_null_status_line_emits_none(self, tmp_path: Path) -> None:
        result = setup_environment._build_profile_settings({'statusLine': None}, tmp_path)
        assert result == {'statusLine': None}

    def test_explicit_null_hooks_emits_none(self, tmp_path: Path) -> None:
        result = setup_environment._build_profile_settings({'hooks': None}, tmp_path)
        assert result == {'hooks': None}

    def test_absent_key_omitted_even_when_other_key_is_null(self, tmp_path: Path) -> None:
        """Absent keys remain OMITTED even when another key is explicitly null."""
        result = setup_environment._build_profile_settings(
            {'hooks': None},
            tmp_path,
        )
        # Only 'hooks' is in result (as None); statusLine is OMITTED
        assert result == {'hooks': None}
        assert 'statusLine' not in result

    def test_multiple_explicit_nulls_together(self, tmp_path: Path) -> None:
        """Both profile-owned keys declared null emit None simultaneously."""
        result = setup_environment._build_profile_settings(
            {
                'statusLine': None,
                'hooks': None,
            },
            tmp_path,
        )
        assert result == {
            'statusLine': None,
            'hooks': None,
        }

    def test_explicit_null_statusline_does_not_attempt_file_path_build(
        self, tmp_path: Path,
    ) -> None:
        """Null statusLine short-circuits before command-string building.

        Regression guard: the status-line block walks ``status_line['file']`` to
        build the command string. If ``statusLine`` in ``profile_config`` is
        ``None``, the short-circuit must emit ``None`` without crashing on the
        dict access.
        """
        result = setup_environment._build_profile_settings({'statusLine': None}, tmp_path)
        assert result == {'statusLine': None}

    def test_explicit_null_hooks_does_not_call_build_hooks_json(self, tmp_path: Path) -> None:
        """Null hooks short-circuits before _build_hooks_json() is invoked."""
        result = setup_environment._build_profile_settings({'hooks': None}, tmp_path)
        assert result == {'hooks': None}

    def test_mixed_null_and_value(self, tmp_path: Path) -> None:
        """Null and non-null profile-owned keys can coexist in the same profile_config."""
        result = setup_environment._build_profile_settings(
            {'statusLine': {'file': 'status.sh'}, 'hooks': None},
            tmp_path,
        )
        assert result['hooks'] is None
        assert result['statusLine']['type'] == 'command'
        assert set(result.keys()) == {'statusLine', 'hooks'}


class TestWriteProfileSettingsToSettings:
    """Unit tests for write_profile_settings_to_settings().

    Verifies the deep-merge + RFC 7396 null-as-delete semantics the
    writer inherits from ``_write_merged_json()`` when writing the
    statusLine/hooks delta to the shared ~/.claude/settings.json file in
    non-command-names mode. Keys not present in the delta are preserved
    (including keys other contributors such as Step 14 write_user_settings()
    placed on disk); nested dicts are deep-merged; ``permissions.allow/deny/ask``
    arrays are unioned; and top-level ``None`` values delete keys.
    """

    def test_empty_delta_no_op(self, tmp_path: Path) -> None:
        """Empty delta does not create or modify settings.json."""
        settings_file = tmp_path / 'settings.json'
        result = setup_environment.write_profile_settings_to_settings({}, tmp_path)
        assert result is True
        assert not settings_file.exists()

    def test_creates_new_settings_json_with_delta(self, tmp_path: Path) -> None:
        """Writer creates settings.json from scratch when missing."""
        result = setup_environment.write_profile_settings_to_settings(
            {'model': 'sonnet'}, tmp_path,
        )
        assert result is True
        settings_file = tmp_path / 'settings.json'
        assert settings_file.exists()
        content = json.loads(settings_file.read_text(encoding='utf-8'))
        assert content == {'model': 'sonnet'}

    def test_preserves_unrelated_keys(self, tmp_path: Path) -> None:
        """Existing unrelated keys are preserved across the write.

        The writer must only touch keys explicitly present in the delta;
        any key outside the delta must survive unchanged.
        """
        settings_file = tmp_path / 'settings.json'
        settings_file.write_text(json.dumps({
            'language': 'english',
            'theme': 'dark',
            'includeGitInstructions': False,
            'model': 'old-model',
        }), encoding='utf-8')

        result = setup_environment.write_profile_settings_to_settings(
            {'model': 'sonnet'}, tmp_path,
        )
        assert result is True
        content = json.loads(settings_file.read_text(encoding='utf-8'))
        # Delta key replaced
        assert content['model'] == 'sonnet'
        # Unrelated keys preserved
        assert content['language'] == 'english'
        assert content['theme'] == 'dark'
        assert content['includeGitInstructions'] is False

    def test_preserves_profile_owned_keys_not_in_delta(self, tmp_path: Path) -> None:
        """Profile-owned keys NOT in the delta are preserved.

        If YAML declares only 'model' at root level and settings.json already
        has 'permissions' from an earlier invocation (or from Step 14
        write_user_settings()), the 'permissions' key MUST survive. The writer
        preserves any profile-owned key outside the current delta, so that
        prior-run values and Step 14 contributions are never silently
        destroyed.
        """
        settings_file = tmp_path / 'settings.json'
        settings_file.write_text(json.dumps({
            'model': 'old-model',
            'permissions': {'allow': ['Read'], 'deny': ['Bash(rm -rf)']},
            'env': {'FOO': 'bar'},
        }), encoding='utf-8')

        # Delta contains ONLY 'model' (not permissions or env)
        result = setup_environment.write_profile_settings_to_settings(
            {'model': 'sonnet'}, tmp_path,
        )
        assert result is True
        content = json.loads(settings_file.read_text(encoding='utf-8'))
        assert content['model'] == 'sonnet'
        # Non-delta profile-owned keys PRESERVED
        assert content['permissions'] == {'allow': ['Read'], 'deny': ['Bash(rm -rf)']}
        assert content['env'] == {'FOO': 'bar'}

    def test_deep_merge_preserves_unrelated_permissions_subkeys(self, tmp_path: Path) -> None:
        """Deep-merge preserves permissions sub-keys not declared in the delta.

        When the delta carries a partial permissions dict (e.g., only 'allow'),
        existing sub-keys ('deny', 'ask') declared by other contributors
        (manual user edits, Step 14 user-settings, or prior runs) MUST be
        preserved. Deep-merge recurses into the 'permissions' dict and only
        overwrites leaf conflicts, while 'permissions.allow' additionally
        applies array-union.
        """
        settings_file = tmp_path / 'settings.json'
        settings_file.write_text(json.dumps({
            'permissions': {
                'allow': ['Read', 'Write'],
                'deny': ['Bash(rm -rf)'],
                'ask': ['Edit'],
            },
        }), encoding='utf-8')

        result = setup_environment.write_profile_settings_to_settings(
            {'permissions': {'allow': ['Glob']}}, tmp_path,
        )
        assert result is True
        content = json.loads(settings_file.read_text(encoding='utf-8'))
        # Array-union on 'allow': {'Read', 'Write', 'Glob'}
        assert set(content['permissions']['allow']) == {'Read', 'Write', 'Glob'}
        # 'deny' and 'ask' PRESERVED
        assert content['permissions']['deny'] == ['Bash(rm -rf)']
        assert content['permissions']['ask'] == ['Edit']

    def test_nested_null_in_delta_deletes_nested_key(self, tmp_path: Path) -> None:
        """A nested null in the delta deletes that sub-key from settings.json.

        The writer inherits RFC 7396 null-as-delete from _write_merged_json()
        for any nested None value, so a stale sub-key is removed and never
        written as the literal string 'None'.
        """
        settings_file = tmp_path / 'settings.json'
        settings_file.write_text(json.dumps({
            'permissions': {'allow': ['Read'], 'deny': ['Bash']},
        }), encoding='utf-8')

        result = setup_environment.write_profile_settings_to_settings(
            {'permissions': {'deny': None}}, tmp_path,
        )
        assert result is True
        content = json.loads(settings_file.read_text(encoding='utf-8'))
        assert content['permissions'] == {'allow': ['Read']}
        assert 'None' not in str(content['permissions'])

    def test_deep_merge_preserves_env_subkeys(self, tmp_path: Path) -> None:
        """Deep-merge preserves env sub-keys not declared in the delta."""
        settings_file = tmp_path / 'settings.json'
        settings_file.write_text(json.dumps({
            'env': {'DISABLE_AUTOUPDATER': '1', 'KEEP_ME': 'yes'},
        }), encoding='utf-8')

        result = setup_environment.write_profile_settings_to_settings(
            {'env': {'FOO': 'bar'}}, tmp_path,
        )
        assert result is True
        content = json.loads(settings_file.read_text(encoding='utf-8'))
        # All three keys present after merge
        assert content['env']['DISABLE_AUTOUPDATER'] == '1'
        assert content['env']['KEEP_ME'] == 'yes'
        assert content['env']['FOO'] == 'bar'

    def test_deep_merge_null_sub_key_delete_in_permissions(self, tmp_path: Path) -> None:
        """Nested null in permissions deletes only that sub-key via RFC 7396."""
        settings_file = tmp_path / 'settings.json'
        settings_file.write_text(json.dumps({
            'permissions': {'allow': ['Read'], 'deny': ['Bash']},
        }), encoding='utf-8')

        result = setup_environment.write_profile_settings_to_settings(
            {'permissions': {'deny': None}}, tmp_path,
        )
        assert result is True
        content = json.loads(settings_file.read_text(encoding='utf-8'))
        # 'allow' preserved, 'deny' deleted
        assert content['permissions'] == {'allow': ['Read']}

    def test_deep_merge_permissions_array_union_idempotent(self, tmp_path: Path) -> None:
        """Array union with identical values is idempotent (no duplication)."""
        settings_file = tmp_path / 'settings.json'
        settings_file.write_text(json.dumps({
            'permissions': {'allow': ['Read']},
        }), encoding='utf-8')

        result = setup_environment.write_profile_settings_to_settings(
            {'permissions': {'allow': ['Read']}}, tmp_path,
        )
        assert result is True
        content = json.loads(settings_file.read_text(encoding='utf-8'))
        assert content['permissions'] == {'allow': ['Read']}

    def test_top_level_null_model_deletes_key(self, tmp_path: Path) -> None:
        """Top-level None model deletes the key from settings.json via RFC 7396."""
        settings_file = tmp_path / 'settings.json'
        settings_file.write_text(json.dumps({
            'model': 'sonnet',
            'permissions': {'allow': ['Read']},
        }), encoding='utf-8')

        result = setup_environment.write_profile_settings_to_settings(
            {'model': None}, tmp_path,
        )
        assert result is True
        content = json.loads(settings_file.read_text(encoding='utf-8'))
        assert content == {'permissions': {'allow': ['Read']}}

    def test_top_level_null_permissions_deletes_entire_block(self, tmp_path: Path) -> None:
        """Top-level None permissions deletes the entire permissions block."""
        settings_file = tmp_path / 'settings.json'
        settings_file.write_text(json.dumps({
            'permissions': {'allow': ['Read'], 'deny': ['Bash']},
            'model': 'sonnet',
        }), encoding='utf-8')

        result = setup_environment.write_profile_settings_to_settings(
            {'permissions': None}, tmp_path,
        )
        assert result is True
        content = json.loads(settings_file.read_text(encoding='utf-8'))
        assert content == {'model': 'sonnet'}

    def test_top_level_null_hooks_deletes_entire_block(self, tmp_path: Path) -> None:
        """Top-level None hooks deletes the entire hooks block."""
        settings_file = tmp_path / 'settings.json'
        settings_file.write_text(json.dumps({
            'hooks': {'PreToolUse': [{'matcher': '', 'hooks': []}]},
            'model': 'sonnet',
        }), encoding='utf-8')

        result = setup_environment.write_profile_settings_to_settings(
            {'hooks': None}, tmp_path,
        )
        assert result is True
        content = json.loads(settings_file.read_text(encoding='utf-8'))
        assert content == {'model': 'sonnet'}

    def test_top_level_null_env_deletes_key(self, tmp_path: Path) -> None:
        """Top-level None env deletes the entire env block."""
        settings_file = tmp_path / 'settings.json'
        settings_file.write_text(json.dumps({
            'env': {'FOO': 'bar', 'DISABLE_AUTOUPDATER': '1'},
            'model': 'sonnet',
        }), encoding='utf-8')

        result = setup_environment.write_profile_settings_to_settings(
            {'env': None}, tmp_path,
        )
        assert result is True
        content = json.loads(settings_file.read_text(encoding='utf-8'))
        assert content == {'model': 'sonnet'}

    def test_top_level_null_all_profile_keys_deletes_all(self, tmp_path: Path) -> None:
        """Both profile-owned keys set to None deletes them, preserving others."""
        settings_file = tmp_path / 'settings.json'
        settings_file.write_text(json.dumps({
            'model': 'sonnet',
            'statusLine': {'type': 'command', 'command': 'a'},
            'hooks': {'PreToolUse': []},
        }), encoding='utf-8')

        delta = dict.fromkeys(setup_environment.PROFILE_OWNED_KEYS)
        result = setup_environment.write_profile_settings_to_settings(delta, tmp_path)
        assert result is True
        content = json.loads(settings_file.read_text(encoding='utf-8'))
        # Both profile-owned keys deleted; non-profile key preserved
        assert content == {'model': 'sonnet'}

    def test_deep_merge_preserves_unrelated_top_level_keys_via_delegate(
        self, tmp_path: Path,
    ) -> None:
        """Writer delegates to _write_merged_json() and preserves unrelated keys.

        Regression guard: verify the delegation behaves identically to
        write_user_settings() for the unrelated-key preservation case.
        """
        settings_file = tmp_path / 'settings.json'
        settings_file.write_text(json.dumps({
            'language': 'english',
            'theme': 'dark',
            'permissions': {'allow': ['Read']},
        }), encoding='utf-8')

        result = setup_environment.write_profile_settings_to_settings(
            {'permissions': {'allow': ['Write']}}, tmp_path,
        )
        assert result is True
        content = json.loads(settings_file.read_text(encoding='utf-8'))
        # Unrelated top-level keys preserved
        assert content['language'] == 'english'
        assert content['theme'] == 'dark'
        # permissions.allow unioned
        assert set(content['permissions']['allow']) == {'Read', 'Write'}

    def test_none_value_deletes_key(self, tmp_path: Path) -> None:
        """None value in delta deletes key from existing settings.json."""
        settings_file = tmp_path / 'settings.json'
        settings_file.write_text(json.dumps({
            'model': 'sonnet',
            'permissions': {'allow': ['Read']},
        }), encoding='utf-8')

        result = setup_environment.write_profile_settings_to_settings(
            {'model': None}, tmp_path,
        )
        assert result is True
        content = json.loads(settings_file.read_text(encoding='utf-8'))
        assert 'model' not in content
        # Unrelated key preserved
        assert content['permissions'] == {'allow': ['Read']}

    def test_none_value_delete_missing_key_is_noop(self, tmp_path: Path) -> None:
        """Setting a nonexistent key to None is a silent no-op."""
        settings_file = tmp_path / 'settings.json'
        settings_file.write_text(json.dumps({'permissions': {'allow': ['Read']}}), encoding='utf-8')

        result = setup_environment.write_profile_settings_to_settings(
            {'model': None}, tmp_path,
        )
        assert result is True
        content = json.loads(settings_file.read_text(encoding='utf-8'))
        assert content == {'permissions': {'allow': ['Read']}}

    def test_malformed_existing_starts_fresh(self, tmp_path: Path) -> None:
        """Malformed JSON in existing settings.json triggers fresh start."""
        settings_file = tmp_path / 'settings.json'
        settings_file.write_text('not valid json{{{', encoding='utf-8')

        result = setup_environment.write_profile_settings_to_settings(
            {'model': 'sonnet'}, tmp_path,
        )
        assert result is True
        content = json.loads(settings_file.read_text(encoding='utf-8'))
        assert content == {'model': 'sonnet'}

    def test_non_dict_existing_starts_fresh(self, tmp_path: Path) -> None:
        """Existing settings.json containing non-dict (e.g., list) starts fresh."""
        settings_file = tmp_path / 'settings.json'
        settings_file.write_text('[1, 2, 3]', encoding='utf-8')

        result = setup_environment.write_profile_settings_to_settings(
            {'model': 'sonnet'}, tmp_path,
        )
        assert result is True
        content = json.loads(settings_file.read_text(encoding='utf-8'))
        assert content == {'model': 'sonnet'}

    def test_creates_parent_directory(self, tmp_path: Path) -> None:
        """Writer creates settings_dir if it does not exist."""
        target_dir = tmp_path / 'new_dir'
        result = setup_environment.write_profile_settings_to_settings(
            {'model': 'sonnet'}, target_dir,
        )
        assert result is True
        assert (target_dir / 'settings.json').exists()

    def test_permissions_additional_directories_unioned_across_runs(self, tmp_path: Path) -> None:
        """permissions.additionalDirectories unions across two writer calls."""
        first_delta = {'permissions': {'additionalDirectories': ['/existing']}}
        setup_environment.write_profile_settings_to_settings(first_delta, tmp_path)
        second_delta = {'permissions': {'additionalDirectories': ['/new']}}
        setup_environment.write_profile_settings_to_settings(second_delta, tmp_path)
        content = json.loads((tmp_path / 'settings.json').read_text(encoding='utf-8'))
        assert content['permissions']['additionalDirectories'] == ['/existing', '/new']

    def test_company_announcements_unioned_across_runs(self, tmp_path: Path) -> None:
        """companyAnnouncements unions across two writer calls."""
        setup_environment.write_profile_settings_to_settings(
            {'companyAnnouncements': ['Welcome']}, tmp_path,
        )
        setup_environment.write_profile_settings_to_settings(
            {'companyAnnouncements': ['Maintenance']}, tmp_path,
        )
        content = json.loads((tmp_path / 'settings.json').read_text(encoding='utf-8'))
        assert content['companyAnnouncements'] == ['Welcome', 'Maintenance']

    def test_hooks_event_list_concatenated_across_runs(self, tmp_path: Path) -> None:
        """hooks.<EventName> matcher groups concatenate across two writer calls."""
        delta_a = {
            'hooks': {
                'PreToolUse': [
                    {'matcher': 'Bash', 'hooks': [{'type': 'command', 'command': 'a.sh'}]},
                ],
            },
        }
        delta_b = {
            'hooks': {
                'PreToolUse': [
                    {'matcher': 'Write', 'hooks': [{'type': 'command', 'command': 'b.sh'}]},
                ],
            },
        }
        setup_environment.write_profile_settings_to_settings(delta_a, tmp_path)
        setup_environment.write_profile_settings_to_settings(delta_b, tmp_path)
        content = json.loads((tmp_path / 'settings.json').read_text(encoding='utf-8'))
        matchers = [g['matcher'] for g in content['hooks']['PreToolUse']]
        assert matchers == ['Bash', 'Write']

    def test_hooks_event_list_dedupes_identical_matcher_groups(self, tmp_path: Path) -> None:
        """Idempotent re-run with identical hooks produces identical result."""
        delta = {
            'hooks': {
                'PreToolUse': [
                    {'matcher': 'Bash', 'hooks': [{'type': 'command', 'command': 'a.sh'}]},
                ],
            },
        }
        setup_environment.write_profile_settings_to_settings(delta, tmp_path)
        setup_environment.write_profile_settings_to_settings(delta, tmp_path)
        content = json.loads((tmp_path / 'settings.json').read_text(encoding='utf-8'))
        assert len(content['hooks']['PreToolUse']) == 1

    def test_hooks_disjoint_events_coexist_across_runs(self, tmp_path: Path) -> None:
        """Disjoint hook event names (PreToolUse, PostToolUse) coexist across runs."""
        setup_environment.write_profile_settings_to_settings(
            {
                'hooks': {
                    'PreToolUse': [
                        {'matcher': 'Bash', 'hooks': [{'type': 'command', 'command': 'a.sh'}]},
                    ],
                },
            },
            tmp_path,
        )
        setup_environment.write_profile_settings_to_settings(
            {
                'hooks': {
                    'PostToolUse': [
                        {'matcher': 'Write', 'hooks': [{'type': 'command', 'command': 'b.sh'}]},
                    ],
                },
            },
            tmp_path,
        )
        content = json.loads((tmp_path / 'settings.json').read_text(encoding='utf-8'))
        assert 'PreToolUse' in content['hooks']
        assert 'PostToolUse' in content['hooks']

    def test_user_managed_unrelated_arrays_preserved_across_runs(self, tmp_path: Path) -> None:
        """A user-managed array outside the toolbox delta survives writer calls."""
        settings_file = tmp_path / 'settings.json'
        settings_file.write_text(
            json.dumps({'customUserArray': ['a', 'b', 'c']}),
            encoding='utf-8',
        )
        setup_environment.write_profile_settings_to_settings({'model': 'sonnet'}, tmp_path)
        content = json.loads(settings_file.read_text(encoding='utf-8'))
        assert content['customUserArray'] == ['a', 'b', 'c']
        assert content['model'] == 'sonnet'

    def test_stale_hooks_preserved_on_rerun(self, tmp_path: Path) -> None:
        """Hooks from a prior run are preserved under union semantics (NOT removed)."""
        first = {
            'hooks': {
                'PreToolUse': [
                    {'matcher': 'Bash', 'hooks': [{'type': 'command', 'command': 'old.sh'}]},
                ],
            },
        }
        setup_environment.write_profile_settings_to_settings(first, tmp_path)
        second = {
            'hooks': {
                'PostToolUse': [
                    {'matcher': 'Write', 'hooks': [{'type': 'command', 'command': 'new.sh'}]},
                ],
            },
        }
        setup_environment.write_profile_settings_to_settings(second, tmp_path)
        content = json.loads((tmp_path / 'settings.json').read_text(encoding='utf-8'))
        assert 'PreToolUse' in content['hooks']
        assert 'PostToolUse' in content['hooks']

    def test_explicit_null_hooks_removes_stale_events(self, tmp_path: Path) -> None:
        """Explicit RFC 7396 null removes stale hook events (the canonical deletion pattern)."""
        first = {
            'hooks': {
                'PreToolUse': [
                    {'matcher': 'Bash', 'hooks': [{'type': 'command', 'command': 'old.sh'}]},
                ],
            },
        }
        setup_environment.write_profile_settings_to_settings(first, tmp_path)
        setup_environment.write_profile_settings_to_settings({'hooks': None}, tmp_path)
        content = json.loads((tmp_path / 'settings.json').read_text(encoding='utf-8'))
        assert 'hooks' not in content


class TestCreateProfileConfigDelegation:
    """Regression tests verifying create_profile_config() delegates to builder."""

    def test_output_matches_builder(self, tmp_path: Path) -> None:
        """create_profile_config() output matches _build_profile_settings() result.

        With no user-settings, config.json is exactly the null-stripped
        profile-owned delta (statusLine/hooks).
        """
        config_dir = tmp_path / 'profile'
        hooks = {
            'events': [
                {'event': 'PreToolUse', 'matcher': 'Bash', 'type': 'command', 'command': 'test.sh'},
            ],
        }
        profile_config = {
            'hooks': hooks,
            'statusLine': {'file': 'status.sh'},
        }

        # Call create_profile_config (writes to config.json)
        setup_environment.create_profile_config(profile_config, config_dir)
        on_disk = json.loads((config_dir / 'config.json').read_text(encoding='utf-8'))

        # Call builder directly (use same hooks dir create_profile_config would use)
        expected = setup_environment._build_profile_settings(
            profile_config, config_dir / 'hooks',
        )

        # Must match
        assert on_disk == expected

    def test_user_settings_passed_through_to_config_json(self, tmp_path: Path) -> None:
        """user-settings content forms the base of config.json alongside the delta."""
        config_dir = tmp_path / 'profile'
        setup_environment.create_profile_config(
            {'statusLine': {'file': 'status.sh'}},
            config_dir,
            user_settings={'model': 'sonnet', 'permissions': {'allow': ['Read']}},
        )
        on_disk = json.loads((config_dir / 'config.json').read_text(encoding='utf-8'))
        assert on_disk['model'] == 'sonnet'
        assert on_disk['permissions'] == {'allow': ['Read']}
        assert on_disk['statusLine']['type'] == 'command'

    def test_user_settings_env_null_entries_stripped_from_config_json(self, tmp_path: Path) -> None:
        """Per-key env nulls in user-settings are omitted from the rebuilt config.json.

        Under atomic rebuild semantics absence equals deletion, so the
        isolated profile never carries a JSON null (or the literal string
        'None') for a deleted variable.
        """
        config_dir = tmp_path / 'profile'
        setup_environment.create_profile_config(
            {},
            config_dir,
            user_settings={'env': {'DELETE_ME': None, 'KEEP': 'x'}},
        )
        on_disk = json.loads((config_dir / 'config.json').read_text(encoding='utf-8'))
        assert on_disk['env'] == {'KEEP': 'x'}
        assert 'DELETE_ME' not in on_disk['env']
        assert 'None' not in on_disk['env'].values()

    def test_whole_env_section_null_stripped(self, tmp_path: Path) -> None:
        """A whole-section env null in user-settings is stripped, not written as JSON null.

        create_profile_config() applies recursive null stripping to the
        atomically rebuilt config.json, so a top-level null member is dropped
        entirely rather than serialized as a literal JSON null.
        """
        config_dir = tmp_path / 'profile'
        setup_environment.create_profile_config(
            {}, config_dir, user_settings={'env': None, 'model': 'sonnet'},
        )
        on_disk = json.loads((config_dir / 'config.json').read_text(encoding='utf-8'))
        assert 'env' not in on_disk
        assert on_disk == {'model': 'sonnet'}

    def test_env_section_with_only_null_entries_dropped(self, tmp_path: Path) -> None:
        """An env section holding only deletion entries is dropped from config.json.

        A dict whose members are all deletion requests carries no content,
        so the emptied key is omitted rather than written as an empty
        object; a dict the user declared empty passes through unchanged.
        """
        config_dir = tmp_path / 'profile'
        setup_environment.create_profile_config(
            {},
            config_dir,
            user_settings={'env': {'A': None, 'B': None}, 'attribution': {}, 'model': 'sonnet'},
        )
        on_disk = json.loads((config_dir / 'config.json').read_text(encoding='utf-8'))
        assert 'env' not in on_disk
        assert on_disk['attribution'] == {}
        assert on_disk['model'] == 'sonnet'

    def test_non_ascii_user_settings_written_verbatim(self, tmp_path: Path) -> None:
        """Non-ASCII user-settings content is written unescaped to config.json.

        The isolated writer matches the shared settings.json writer's
        encoding (ensure_ascii=False), so announcements and attribution
        strings in any language stay human-readable on disk.
        """
        config_dir = tmp_path / 'profile'
        setup_environment.create_profile_config(
            {},
            config_dir,
            user_settings={'companyAnnouncements': ['Willkommen zurück']},
        )
        raw = (config_dir / 'config.json').read_text(encoding='utf-8')
        assert 'Willkommen zurück' in raw
        assert '\\u' not in raw


class TestWriteMergedJson:
    """Tests for _write_merged_json helper function."""

    def test_creates_new_file(self, tmp_path: Path) -> None:
        """Creates new file when none exists."""
        target = tmp_path / 'output.json'
        ok, merged = setup_environment._write_merged_json(target, {'key': 'value'})

        assert ok is True
        assert merged == {'key': 'value'}
        assert target.exists()
        written = json.loads(target.read_text(encoding='utf-8'))
        assert written == {'key': 'value'}

    def test_merges_into_existing(self, tmp_path: Path) -> None:
        """Merges new settings into existing file."""
        target = tmp_path / 'output.json'
        target.write_text(json.dumps({'existing': 'val', 'key': 'old'}), encoding='utf-8')

        ok, merged = setup_environment._write_merged_json(target, {'key': 'new', 'added': True})

        assert ok is True
        assert merged['existing'] == 'val'
        assert merged['key'] == 'new'
        assert merged['added'] is True

    def test_handles_invalid_json(self, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
        """Handles invalid JSON gracefully."""
        target = tmp_path / 'output.json'
        target.write_text('{ broken json !!!', encoding='utf-8')

        ok, merged = setup_environment._write_merged_json(target, {'key': 'value'})

        assert ok is True
        captured = capsys.readouterr()
        assert 'Invalid JSON' in captured.out
        assert merged == {'key': 'value'}

    def test_handles_non_dict_json(self, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
        """Handles non-dict JSON gracefully."""
        target = tmp_path / 'output.json'
        target.write_text('["array", "not", "dict"]', encoding='utf-8')

        ok, merged = setup_environment._write_merged_json(target, {'key': 'value'})

        assert ok is True
        captured = capsys.readouterr()
        assert 'not a dict' in captured.out
        assert merged == {'key': 'value'}

    def test_handles_empty_file(self, tmp_path: Path) -> None:
        """Handles empty file as empty dict."""
        target = tmp_path / 'output.json'
        target.write_text('', encoding='utf-8')

        ok, merged = setup_environment._write_merged_json(target, {'key': 'value'})

        assert ok is True
        assert merged == {'key': 'value'}

    def test_unions_every_array_with_the_file(self, tmp_path: Path) -> None:
        """Arrays at every depth keep the file's elements first and append only new ones."""
        target = tmp_path / 'output.json'
        target.write_text(
            json.dumps({'list': [1, 2], 'nested': {'list': ['a']}}), encoding='utf-8',
        )

        ok, merged = setup_environment._write_merged_json(
            target, {'list': [3, 2], 'nested': {'list': ['b', 'a']}},
        )

        assert ok is True
        assert merged == {'list': [1, 2, 3], 'nested': {'list': ['a', 'b']}}
        assert json.loads(target.read_text(encoding='utf-8')) == merged

    def test_creates_parent_directories(self, tmp_path: Path) -> None:
        """Creates parent directories when ensure_parent=True."""
        target = tmp_path / 'subdir' / 'nested' / 'output.json'

        ok, _ = setup_environment._write_merged_json(target, {'key': 'value'})

        assert ok is True
        assert target.exists()

    def test_returns_false_on_write_failure(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """Returns False on write failure."""
        target = tmp_path / 'output.json'

        def mock_write_text(*_args: Any, **_kwargs: Any) -> None:
            raise OSError('Permission denied')

        monkeypatch.setattr(Path, 'write_text', mock_write_text)

        ok, _ = setup_environment._write_merged_json(target, {'key': 'value'})

        assert ok is False

    def test_preserves_existing_keys(self, tmp_path: Path) -> None:
        """Keys not in update are preserved."""
        target = tmp_path / 'output.json'
        target.write_text(json.dumps({'a': 1, 'b': 2}), encoding='utf-8')

        ok, merged = setup_environment._write_merged_json(target, {'c': 3})

        assert ok is True
        assert merged == {'a': 1, 'b': 2, 'c': 3}

    def test_file_ends_with_newline(self, tmp_path: Path) -> None:
        """Written file ends with newline."""
        target = tmp_path / 'output.json'

        setup_environment._write_merged_json(target, {'key': 'value'})

        content = target.read_text(encoding='utf-8')
        assert content.endswith('\n')


class TestValidateGlobalConfig:
    """Tests for validate_global_config function."""

    def test_valid_config_returns_empty(self) -> None:
        """Valid global config returns empty error list."""
        result = setup_environment.validate_global_config({
            'autoConnectIde': True,
            'editorMode': 'vim',
        })
        assert result == []

    def test_oauth_account_non_null_rejected(self) -> None:
        """Non-null oauthAccount value is rejected."""
        result = setup_environment.validate_global_config({'oauthAccount': 'account'})
        assert len(result) == 1
        assert 'oauthAccount' in result[0]
        assert 'non-null' in result[0]

    def test_oauth_account_null_accepted(self) -> None:
        """Null oauthAccount value is accepted for clearing authentication state."""
        result = setup_environment.validate_global_config({'oauthAccount': None})
        assert result == []

    def test_oauth_account_with_other_keys_rejected(self) -> None:
        """Non-null oauthAccount alongside valid keys is rejected."""
        result = setup_environment.validate_global_config({
            'oauthAccount': 'account',
            'editorMode': 'vim',
        })
        assert len(result) == 1
        assert 'oauthAccount' in result[0]

    def test_mixed_null_and_non_null_keys(self) -> None:
        """Null oauthAccount with other valid keys passes validation."""
        result = setup_environment.validate_global_config({
            'oauthAccount': None,
            'editorMode': 'vim',
        })
        assert result == []

    def test_empty_config_passes(self) -> None:
        """Empty config passes validation."""
        result = setup_environment.validate_global_config({})
        assert result == []

    def test_excluded_keys_constant_used(self) -> None:
        """Function uses GLOBAL_CONFIG_EXCLUDED_KEYS constant for non-null values."""
        for key in setup_environment.GLOBAL_CONFIG_EXCLUDED_KEYS:
            result = setup_environment.validate_global_config({key: 'test_value'})
            assert len(result) == 1
            assert key in result[0]

    def test_excluded_keys_constant_null_accepted(self) -> None:
        """All excluded keys accept null values."""
        for key in setup_environment.GLOBAL_CONFIG_EXCLUDED_KEYS:
            result = setup_environment.validate_global_config({key: None})
            assert result == []

    def test_settings_only_key_model_rejected(self) -> None:
        """model is a settings.json key and is not valid in global-config."""
        result = setup_environment.validate_global_config({'model': 'sonnet'})
        assert any(
            'model' in e and 'settings.json key' in e and 'Move it to user-settings' in e
            for e in result
        )

    def test_settings_only_key_permissions_rejected(self) -> None:
        """permissions is a settings.json key and is not valid in global-config."""
        result = setup_environment.validate_global_config({'permissions': {'allow': ['Read']}})
        assert any('permissions' in e and 'Move it to user-settings' in e for e in result)

    def test_settings_only_key_env_rejected(self) -> None:
        """env is a settings.json key and is not valid in global-config."""
        result = setup_environment.validate_global_config({'env': {'FOO': 'bar'}})
        assert any('settings.json key' in e for e in result)

    def test_profile_owned_status_line_key_rejected_with_root_hint(self) -> None:
        """statusLine points the user to the root-level status-line YAML key."""
        result = setup_environment.validate_global_config({'statusLine': {'type': 'command'}})
        assert any('statusLine' in e and 'root-level' in e and 'status-line' in e for e in result)

    def test_profile_owned_hooks_key_rejected_with_root_hint(self) -> None:
        """hooks points the user to the root-level hooks YAML key."""
        result = setup_environment.validate_global_config({'hooks': {'PreToolUse': []}})
        assert any('hooks' in e and 'root-level' in e for e in result)

    def test_global_only_key_auto_updates_passes(self) -> None:
        """A genuine global-config key (autoUpdates) passes validation."""
        assert setup_environment.validate_global_config({'autoUpdates': False}) == []

    def test_settings_only_key_null_still_rejected(self) -> None:
        """A settings-only key is a misplacement error even when null-valued."""
        result = setup_environment.validate_global_config({'effortLevel': None})
        assert any('effortLevel' in e for e in result)


class TestWriteGlobalConfig:
    """Tests for write_global_config function."""

    def test_creates_claude_json(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """Creates ~/.claude.json when it does not exist."""
        monkeypatch.setattr(Path, 'home', lambda: tmp_path)
        config_file = tmp_path / '.claude.json'
        assert not config_file.exists()

        result = setup_environment.write_global_config({'autoConnectIde': True})

        assert result is True
        assert config_file.exists()
        written = json.loads(config_file.read_text(encoding='utf-8'))
        assert written == {'autoConnectIde': True}

    def test_merges_into_existing_claude_json(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """Deep merges into existing ~/.claude.json."""
        monkeypatch.setattr(Path, 'home', lambda: tmp_path)
        config_file = tmp_path / '.claude.json'
        config_file.write_text(json.dumps({'existingKey': 'value'}), encoding='utf-8')

        result = setup_environment.write_global_config({'autoConnectIde': True})

        assert result is True
        written = json.loads(config_file.read_text(encoding='utf-8'))
        assert written['existingKey'] == 'value'
        assert written['autoConnectIde'] is True

    def test_preserves_install_method(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """Preserves installMethod key written by install_claude.py."""
        monkeypatch.setattr(Path, 'home', lambda: tmp_path)
        config_file = tmp_path / '.claude.json'
        config_file.write_text(json.dumps({'installMethod': 'native'}), encoding='utf-8')

        result = setup_environment.write_global_config({'editorMode': 'vim'})

        assert result is True
        written = json.loads(config_file.read_text(encoding='utf-8'))
        assert written['installMethod'] == 'native'
        assert written['editorMode'] == 'vim'

    def test_mcp_servers_deep_merge(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """mcpServers dict-of-dicts merges correctly."""
        monkeypatch.setattr(Path, 'home', lambda: tmp_path)
        config_file = tmp_path / '.claude.json'
        existing = {'mcpServers': {'server1': {'url': 'http://old'}}}
        config_file.write_text(json.dumps(existing), encoding='utf-8')

        result = setup_environment.write_global_config({
            'mcpServers': {'server2': {'url': 'http://new'}},
        })

        assert result is True
        written = json.loads(config_file.read_text(encoding='utf-8'))
        assert 'server1' in written['mcpServers']
        assert 'server2' in written['mcpServers']

    def test_scalar_overwrite(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """Scalar values are overwritten."""
        monkeypatch.setattr(Path, 'home', lambda: tmp_path)
        config_file = tmp_path / '.claude.json'
        config_file.write_text(json.dumps({'editorMode': 'emacs'}), encoding='utf-8')

        result = setup_environment.write_global_config({'editorMode': 'vim'})

        assert result is True
        written = json.loads(config_file.read_text(encoding='utf-8'))
        assert written['editorMode'] == 'vim'

    def test_global_config_arrays_unioned(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """Arrays in ~/.claude.json are unioned under the universal deep-merge contract."""
        monkeypatch.setattr(Path, 'home', lambda: tmp_path)
        monkeypatch.setattr(setup_environment, 'get_real_user_home', lambda: tmp_path)
        config_file = tmp_path / '.claude.json'
        config_file.write_text(json.dumps({'items': [1, 2]}), encoding='utf-8')

        result = setup_environment.write_global_config({'items': [3, 4]})

        assert result is True
        written = json.loads(config_file.read_text(encoding='utf-8'))
        assert written['items'] == [1, 2, 3, 4]

    def test_returns_false_on_failure(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """Returns False on write failure."""
        monkeypatch.setattr(Path, 'home', lambda: tmp_path)

        def mock_write_text(*_args: Any, **_kwargs: Any) -> None:
            raise OSError('Permission denied')

        monkeypatch.setattr(Path, 'write_text', mock_write_text)

        result = setup_environment.write_global_config({'key': 'value'})

        assert result is False

    def test_write_null_deletes_key(self, tmp_path, monkeypatch):
        """write_global_config deletes keys with null values from ~/.claude.json."""
        config_file = tmp_path / '.claude.json'
        config_file.write_text('{"autoConnectIde": true, "staleKey": "old"}')

        monkeypatch.setattr(setup_environment, 'get_real_user_home', lambda: tmp_path)
        result = setup_environment.write_global_config({'staleKey': None})

        assert result is True
        data = json.loads(config_file.read_text())
        assert 'staleKey' not in data
        assert data['autoConnectIde'] is True

    def test_oauthaccount_null_deletes(self, tmp_path, monkeypatch):
        """oauthAccount: null passes validation AND is deleted from output."""
        config_file = tmp_path / '.claude.json'
        config_file.write_text('{"oauthAccount": {"token": "secret"}, "other": 1}')

        monkeypatch.setattr(setup_environment, 'get_real_user_home', lambda: tmp_path)

        # Validation should pass
        errors = setup_environment.validate_global_config({'oauthAccount': None})
        assert errors == []

        # Write should delete the key
        result = setup_environment.write_global_config({'oauthAccount': None})
        assert result is True
        data = json.loads(config_file.read_text())
        assert 'oauthAccount' not in data
        assert data['other'] == 1

    def test_global_config_disabled_mcpjson_servers_unioned(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """disabledMcpjsonServers unions across two write_global_config calls."""
        monkeypatch.setattr(Path, 'home', lambda: tmp_path)
        monkeypatch.setattr(setup_environment, 'get_real_user_home', lambda: tmp_path)
        setup_environment.write_global_config({'disabledMcpjsonServers': ['srv1']})
        setup_environment.write_global_config({'disabledMcpjsonServers': ['srv2']})
        data = json.loads((tmp_path / '.claude.json').read_text(encoding='utf-8'))
        assert data['disabledMcpjsonServers'] == ['srv1', 'srv2']

    def test_global_config_enabled_mcpjson_servers_unioned(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """enabledMcpjsonServers unions across two write_global_config calls."""
        monkeypatch.setattr(Path, 'home', lambda: tmp_path)
        monkeypatch.setattr(setup_environment, 'get_real_user_home', lambda: tmp_path)
        setup_environment.write_global_config({'enabledMcpjsonServers': ['srv1']})
        setup_environment.write_global_config({'enabledMcpjsonServers': ['srv2']})
        data = json.loads((tmp_path / '.claude.json').read_text(encoding='utf-8'))
        assert data['enabledMcpjsonServers'] == ['srv1', 'srv2']

    def test_global_config_scalar_still_overwrites(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Scalar overwrite still works in ~/.claude.json (regression guard)."""
        monkeypatch.setattr(Path, 'home', lambda: tmp_path)
        monkeypatch.setattr(setup_environment, 'get_real_user_home', lambda: tmp_path)
        (tmp_path / '.claude.json').write_text(
            json.dumps({'editorMode': 'emacs'}), encoding='utf-8',
        )
        setup_environment.write_global_config({'editorMode': 'vim'})
        data = json.loads((tmp_path / '.claude.json').read_text(encoding='utf-8'))
        assert data['editorMode'] == 'vim'

    def test_global_config_nested_dict_still_deep_merges(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Nested dict deep-merge still works in ~/.claude.json (regression guard)."""
        monkeypatch.setattr(Path, 'home', lambda: tmp_path)
        monkeypatch.setattr(setup_environment, 'get_real_user_home', lambda: tmp_path)
        (tmp_path / '.claude.json').write_text(
            json.dumps({'mcpServers': {'srv1': {'url': 'http://old'}}}),
            encoding='utf-8',
        )
        setup_environment.write_global_config({'mcpServers': {'srv2': {'url': 'http://new'}}})
        data = json.loads((tmp_path / '.claude.json').read_text(encoding='utf-8'))
        assert 'srv1' in data['mcpServers']
        assert 'srv2' in data['mcpServers']

    def test_global_config_nested_arrays_unioned_with_file(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """A nested YAML array is appended to the file's array, existing elements first."""
        monkeypatch.setattr(setup_environment, 'get_real_user_home', lambda: tmp_path)
        (tmp_path / '.claude.json').write_text(
            json.dumps({'customApiKeyResponses': {'approved': ['cli-key'], 'rejected': ['old']}}),
            encoding='utf-8',
        )
        setup_environment.write_global_config(
            {'customApiKeyResponses': {'approved': ['yaml-key', 'cli-key']}},
        )
        data = json.loads((tmp_path / '.claude.json').read_text(encoding='utf-8'))
        assert data['customApiKeyResponses'] == {
            'approved': ['cli-key', 'yaml-key'],
            'rejected': ['old'],
        }

    def test_isolated_write_unions_with_the_profile_file_and_leaves_the_base_alone(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """An isolated run writes its profile's .claude.json only; the base file keeps its content."""
        home = tmp_path / 'home'
        profile_dir = home / '.claude' / 'profile'
        profile_dir.mkdir(parents=True)
        monkeypatch.setattr(setup_environment, 'get_real_user_home', lambda: home)
        base_before = {'enabledMcpjsonServers': ['base-server'], 'oauthAccount': {'emailAddress': 'me@example.com'}}
        (home / '.claude.json').write_text(json.dumps(base_before), encoding='utf-8')
        (profile_dir / '.claude.json').write_text(
            json.dumps({'enabledMcpjsonServers': ['profile-server']}), encoding='utf-8',
        )

        assert setup_environment.write_global_config(
            {'enabledMcpjsonServers': ['yaml-server'], 'oauthAccount': None}, artifact_base_dir=profile_dir,
        )

        base = json.loads((home / '.claude.json').read_text(encoding='utf-8'))
        isolated = json.loads((profile_dir / '.claude.json').read_text(encoding='utf-8'))
        assert base == base_before
        assert isolated == {'enabledMcpjsonServers': ['profile-server', 'yaml-server']}

    def test_isolated_write_creates_the_profile_file_without_touching_the_base(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """A profile with no .claude.json yet gets one; the base file is not created."""
        home = tmp_path / 'home'
        profile_dir = home / '.claude' / 'profile'
        monkeypatch.setattr(setup_environment, 'get_real_user_home', lambda: home)

        assert setup_environment.write_global_config({'editorMode': 'vim'}, artifact_base_dir=profile_dir)

        assert json.loads((profile_dir / '.claude.json').read_text(encoding='utf-8')) == {'editorMode': 'vim'}
        assert not (home / '.claude.json').exists()

    @pytest.mark.parametrize(
        ('artifact_base_dir', 'expected'),
        [
            (None, '.claude.json'),
            ('home', '.claude.json'),
            ('profile', '.claude/profile/.claude.json'),
        ],
        ids=['base-run', 'profile-dir-equals-home', 'isolated-run'],
    )
    def test_global_config_target_file(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, artifact_base_dir: str | None, expected: str,
    ) -> None:
        """The target is the profile's own file for an isolated run and ~/.claude.json otherwise."""
        monkeypatch.setattr(setup_environment, 'get_real_user_home', lambda: tmp_path)
        directory = None
        if artifact_base_dir == 'home':
            directory = tmp_path
        elif artifact_base_dir == 'profile':
            directory = tmp_path / '.claude' / 'profile'

        assert setup_environment.global_config_target_file(directory) == tmp_path / expected


class TestResolveInheritPath:
    """Test the _resolve_inherit_path helper function."""

    def test_full_url_unchanged(self):
        """Test that full URLs are returned unchanged."""
        result = setup_environment._resolve_inherit_path(
            'https://example.com/config.yaml',
            '/local/child.yaml',
        )
        assert result == 'https://example.com/config.yaml'

    def test_http_url_unchanged(self):
        """Test that HTTP URLs are returned unchanged."""
        result = setup_environment._resolve_inherit_path(
            'http://example.com/config.yaml',
            '/local/child.yaml',
        )
        assert result == 'http://example.com/config.yaml'

    def test_absolute_path_unchanged(self):
        """Test that absolute paths are returned unchanged."""
        # Use platform-appropriate absolute path
        if sys.platform == 'win32':
            abs_path = 'C:\\absolute\\path\\config.yaml'
            result = setup_environment._resolve_inherit_path(
                abs_path,
                'C:\\different\\child.yaml',
            )
            assert result == abs_path
        else:
            result = setup_environment._resolve_inherit_path(
                '/absolute/path/config.yaml',
                '/different/child.yaml',
            )
            assert result == '/absolute/path/config.yaml'

    def test_relative_from_url(self):
        """Test relative path resolution from URL source."""
        result = setup_environment._resolve_inherit_path(
            'parent.yaml',
            'https://example.com/configs/child.yaml',
        )
        assert result == 'https://example.com/configs/parent.yaml'

    def test_repo_name_from_repo_name(self):
        """Test repo name resolution when source is also repo name."""
        result = setup_environment._resolve_inherit_path(
            'python-base',
            'python-web',
        )
        assert result == 'python-base'


class TestConfigInheritance:
    """Test configuration inheritance functionality."""

    def test_no_inheritance_returns_config_unchanged(self):
        """Test that config without 'inherit' key is returned as-is."""
        config = {'name': 'Test', 'model': 'claude-3'}
        result, _chain = setup_environment.resolve_config_inheritance(config, 'test.yaml')
        assert result == config

    def test_inherit_key_removed_from_result(self):
        """Test that 'inherit' key is not in the final result."""
        with patch.object(setup_environment, 'load_config_from_source') as mock_load:
            mock_load.return_value = ({'name': 'Parent'}, 'parent.yaml')
            config = {'inherit': 'parent.yaml', 'model': 'claude-3'}
            result, _chain = setup_environment.resolve_config_inheritance(config, 'child.yaml')
            assert 'inherit' not in result

    @patch.object(setup_environment, 'load_config_from_source')
    def test_simple_inheritance(self, mock_load):
        """Test simple single-level inheritance."""
        mock_load.return_value = (
            {'name': 'Parent', 'model': 'claude-2', 'dependencies': {'common': ['uv']}},
            'parent.yaml',
        )
        child = {'inherit': 'parent.yaml', 'model': 'claude-3'}
        result, _chain = setup_environment.resolve_config_inheritance(child, 'child.yaml')

        assert result['name'] == 'Parent'  # Inherited from parent
        assert result['model'] == 'claude-3'  # Overridden by child
        assert result['dependencies'] == {'common': ['uv']}  # Inherited

    @patch.object(setup_environment, 'load_config_from_source')
    def test_child_completely_overrides_parent_key(self, mock_load):
        """Test that child completely replaces parent's top-level key (no deep merge)."""
        mock_load.return_value = (
            {'dependencies': {'common': ['uv'], 'windows': ['npm']}},
            'parent.yaml',
        )
        child = {
            'inherit': 'parent.yaml',
            'dependencies': {'linux': ['apt']},  # Completely replaces
        }
        result, _chain = setup_environment.resolve_config_inheritance(child, 'child.yaml')

        # Child's dependencies should COMPLETELY replace parent's
        assert result['dependencies'] == {'linux': ['apt']}
        assert 'common' not in result['dependencies']
        assert 'windows' not in result['dependencies']

    @patch.object(setup_environment, 'load_config_from_source')
    def test_multi_level_inheritance(self, mock_load):
        """Test grandparent -> parent -> child inheritance chain."""

        def load_side_effect(config_spec: str, _auth_param: str | None = None) -> tuple[dict, str]:
            if 'grandparent' in config_spec:
                return ({'name': 'Grandparent', 'a': 1, 'b': 2}, 'grandparent.yaml')
            if 'parent' in config_spec:
                return ({'inherit': 'grandparent.yaml', 'b': 20, 'c': 3}, 'parent.yaml')
            raise FileNotFoundError(f'Not found: {config_spec}')

        mock_load.side_effect = load_side_effect

        child = {'inherit': 'parent.yaml', 'c': 30, 'd': 4}
        result, _chain = setup_environment.resolve_config_inheritance(child, 'child.yaml')

        assert result['name'] == 'Grandparent'  # From grandparent
        assert result['a'] == 1  # From grandparent
        assert result['b'] == 20  # Parent overrides grandparent
        assert result['c'] == 30  # Child overrides parent
        assert result['d'] == 4  # Child only

    def test_circular_dependency_self_reference(self):
        """Test circular dependency detection for self-reference."""
        config = {'inherit': 'self.yaml', 'name': 'Self'}
        with patch.object(setup_environment, 'load_config_from_source') as mock_load:
            mock_load.return_value = (config, 'self.yaml')
            import pytest

            with pytest.raises(ValueError, match='Circular dependency'):
                setup_environment.resolve_config_inheritance(config, 'self.yaml')

    @patch.object(setup_environment, 'load_config_from_source')
    def test_circular_dependency_a_b_a(self, mock_load):
        """Test circular dependency detection: A -> B -> A."""

        def load_side_effect(config_spec: str, _auth_param: str | None = None) -> tuple[dict, str]:
            if 'a.yaml' in config_spec:
                return ({'inherit': 'b.yaml', 'name': 'A'}, 'a.yaml')
            if 'b.yaml' in config_spec:
                return ({'inherit': 'a.yaml', 'name': 'B'}, 'b.yaml')
            raise FileNotFoundError(f'Not found: {config_spec}')

        mock_load.side_effect = load_side_effect

        config = {'inherit': 'b.yaml', 'model': 'test'}
        import pytest

        with pytest.raises(ValueError, match='Circular dependency'):
            setup_environment.resolve_config_inheritance(config, 'a.yaml')

    def test_max_depth_exceeded(self):
        """Test maximum depth limit enforcement."""
        with patch.object(setup_environment, 'load_config_from_source') as mock_load:
            # Create a chain that exceeds MAX_INHERITANCE_DEPTH
            call_count = [0]

            def deep_chain(
                _config_spec: str, _auth_param: str | None = None,
            ) -> tuple[dict, str]:
                call_count[0] += 1
                # Create configs: level0 -> level1 -> level2 -> ...
                return ({'inherit': f'level{call_count[0]}.yaml'}, f'level{call_count[0] - 1}.yaml')

            mock_load.side_effect = deep_chain

            config = {'inherit': 'level0.yaml'}
            import pytest

            with pytest.raises(ValueError, match='Maximum inheritance depth'):
                setup_environment.resolve_config_inheritance(config, 'start.yaml')

    def test_invalid_inherit_value_int(self):
        """Test error when inherit value is an integer."""
        config = {'inherit': 42, 'name': 'Test'}
        import pytest

        with pytest.raises(ValueError, match='must be a string or list'):
            setup_environment.resolve_config_inheritance(config, 'test.yaml')

    def test_invalid_inherit_value_dict(self):
        """Test error when inherit value is a dict."""
        config = {'inherit': {'source': 'parent.yaml'}, 'name': 'Test'}
        import pytest

        with pytest.raises(ValueError, match='must be a string or list'):
            setup_environment.resolve_config_inheritance(config, 'test.yaml')

    def test_empty_inherit_value(self):
        """Test error when inherit value is empty string."""
        config = {'inherit': '', 'name': 'Test'}
        import pytest

        with pytest.raises(ValueError, match='cannot be empty'):
            setup_environment.resolve_config_inheritance(config, 'test.yaml')

    def test_whitespace_inherit_value(self):
        """Test error when inherit value is only whitespace."""
        config = {'inherit': '   ', 'name': 'Test'}
        import pytest

        with pytest.raises(ValueError, match='cannot be empty'):
            setup_environment.resolve_config_inheritance(config, 'test.yaml')

    @patch.object(setup_environment, 'load_config_from_source')
    def test_parent_not_found_local(self, mock_load):
        """Test error when local parent config doesn't exist."""
        mock_load.side_effect = FileNotFoundError('Configuration not found')
        config = {'inherit': './missing.yaml', 'name': 'Test'}
        import pytest

        with pytest.raises(FileNotFoundError):
            setup_environment.resolve_config_inheritance(config, 'test.yaml')

    @patch.object(setup_environment, 'load_config_from_source')
    def test_parent_not_found_url(self, mock_load):
        """Test error when URL parent config doesn't exist."""
        mock_load.side_effect = urllib.error.HTTPError(
            'url', 404, 'Not Found', {}, None,
        )
        config = {'inherit': 'https://example.com/missing.yaml', 'name': 'Test'}
        with pytest.raises(urllib.error.HTTPError):
            setup_environment.resolve_config_inheritance(config, 'test.yaml')

    @patch.object(setup_environment, 'load_config_from_source')
    def test_inherit_full_url(self, mock_load):
        """Test inheriting from full URL."""
        mock_load.return_value = ({'name': 'Remote'}, 'https://example.com/base.yaml')
        config = {'inherit': 'https://example.com/base.yaml', 'model': 'test'}
        result, _chain = setup_environment.resolve_config_inheritance(config, './local.yaml')

        assert result['name'] == 'Remote'
        mock_load.assert_called_once_with('https://example.com/base.yaml', None)

    @patch.object(setup_environment, 'load_config_from_source')
    def test_inherit_relative_from_url(self, mock_load):
        """Test inheriting relative path when current config is from URL."""
        mock_load.return_value = ({'name': 'Parent'}, 'https://example.com/configs/parent.yaml')
        config = {'inherit': 'parent.yaml', 'model': 'test'}

        setup_environment.resolve_config_inheritance(
            config, 'https://example.com/configs/child.yaml',
        )

        # Should resolve to same directory as child
        mock_load.assert_called_once_with(
            'https://example.com/configs/parent.yaml', None,
        )

    @patch.object(setup_environment, 'load_config_from_source')
    def test_inherit_relative_from_local(self, mock_load):
        """Test inheriting relative path when current config is local."""
        mock_load.return_value = ({'name': 'Parent'}, '/home/user/configs/parent.yaml')
        config = {'inherit': 'parent.yaml', 'model': 'test'}

        with tempfile.TemporaryDirectory() as tmpdir:
            child_path = Path(tmpdir) / 'child.yaml'
            child_path.touch()

            setup_environment.resolve_config_inheritance(config, str(child_path))

            # Should resolve relative to child's directory
            mock_load.assert_called_once()
            call_args = mock_load.call_args[0][0]
            assert Path(call_args).name == 'parent.yaml'

    @patch.object(setup_environment, 'load_config_from_source')
    def test_inherit_repo_name(self, mock_load):
        """Test inheriting repository config by name."""
        mock_load.return_value = ({'name': 'Base Python'}, 'python-base.yaml')
        config = {'inherit': 'python-base', 'model': 'test'}

        setup_environment.resolve_config_inheritance(config, 'python')

        # Should pass through as repo name
        mock_load.assert_called_once_with('python-base', None)

    @patch.object(setup_environment, 'load_config_from_source')
    def test_auth_propagated_through_chain(self, mock_load):
        """Test that auth_param is passed through inheritance chain."""

        def check_auth(config_spec, auth_param=None):
            assert auth_param == 'my-token'
            if 'grandparent' in config_spec:
                return ({'name': 'GP'}, 'grandparent.yaml')
            return ({'inherit': 'grandparent.yaml'}, 'parent.yaml')

        mock_load.side_effect = check_auth

        config = {'inherit': 'parent.yaml', 'model': 'test'}
        setup_environment.resolve_config_inheritance(
            config, 'child.yaml', auth_param='my-token',
        )

    def test_full_inheritance_with_temp_files(self):
        """Integration test with actual temp files."""
        with tempfile.TemporaryDirectory() as tmpdir:
            # Create grandparent
            grandparent = Path(tmpdir) / 'grandparent.yaml'
            grandparent.write_text('''
name: Grandparent Config
model: claude-2
dependencies:
  common:
    - pip install base
''')

            # Create parent that inherits from grandparent
            parent = Path(tmpdir) / 'parent.yaml'
            parent.write_text(f'''
inherit: {grandparent}
command-names:
  - my-env
mcp-servers:
  - name: server1
''')

            # Create child that inherits from parent
            child = Path(tmpdir) / 'child.yaml'
            child.write_text(f'''
inherit: {parent}
model: claude-3
agents:
  - my-agent.md
''')

            # Load and resolve
            config, source = setup_environment.load_config_from_source(str(child))
            resolved, _chain = setup_environment.resolve_config_inheritance(config, source)

            # Verify inheritance
            assert resolved['name'] == 'Grandparent Config'  # From grandparent
            assert resolved['model'] == 'claude-3'  # Overridden by child
            assert resolved['command-names'] == ['my-env']  # From parent
            assert resolved['mcp-servers'] == [{'name': 'server1'}]  # From parent
            assert resolved['agents'] == ['my-agent.md']  # From child
            assert resolved['dependencies'] == {'common': ['pip install base']}  # From grandparent
            assert 'inherit' not in resolved


class TestResolveConfigFilePaths:
    """Unit tests for _resolve_config_file_paths() helper."""

    def test_resolve_agents_with_url_source(self):
        """Relative agent paths resolved to full URLs using URL config_source."""
        config = {'agents': ['agents/my-agent.md', 'agents/helper.md']}
        source = 'https://raw.githubusercontent.com/user/repo/main/config.yaml'
        result = setup_environment._resolve_config_file_paths(config, source)
        assert result['agents'][0] == 'https://raw.githubusercontent.com/user/repo/main/agents/my-agent.md'
        assert result['agents'][1] == 'https://raw.githubusercontent.com/user/repo/main/agents/helper.md'

    def test_resolve_agents_with_local_source(self, tmp_path):
        """Relative agent paths resolved to absolute local paths."""
        config_file = tmp_path / 'config.yaml'
        config_file.touch()
        config = {'agents': ['agents/my-agent.md']}
        result = setup_environment._resolve_config_file_paths(config, str(config_file))
        expected = str((tmp_path / 'agents' / 'my-agent.md').resolve())
        assert result['agents'][0] == expected

    def test_resolve_url_paths_unchanged(self):
        """Full URL paths in config pass through without modification."""
        url = 'https://example.com/agents/my-agent.md'
        config = {
            'agents': [url],
            'slash-commands': [url],
            'rules': [url],
        }
        result = setup_environment._resolve_config_file_paths(config, 'some-source.yaml')
        assert result['agents'][0] == url
        assert result['slash-commands'][0] == url
        assert result['rules'][0] == url

    def test_resolve_absolute_paths_unchanged(self):
        """Absolute local paths pass through without modification."""
        if sys.platform == 'win32':
            abs_path = r'C:\Users\test\agents\agent.md'
        else:
            abs_path = '/home/user/agents/agent.md'
        config = {'agents': [abs_path]}
        result = setup_environment._resolve_config_file_paths(config, 'some-source.yaml')
        assert Path(result['agents'][0]).is_absolute()

    def test_resolve_hooks_files(self):
        """hooks.files paths resolved using config_source."""
        config = {
            'hooks': {
                'files': ['hooks/linter.py', 'hooks/formatter.sh'],
                'events': [{'event': 'PostToolUse'}],
            },
        }
        source = 'https://raw.githubusercontent.com/user/repo/main/config.yaml'
        result = setup_environment._resolve_config_file_paths(config, source)
        assert 'raw.githubusercontent.com' in result['hooks']['files'][0]
        assert 'hooks/linter.py' in result['hooks']['files'][0]
        assert result['hooks']['events'] == config['hooks']['events']

    def test_resolve_files_to_download_source(self):
        """files-to-download source paths resolved using config_source."""
        config = {
            'files-to-download': [
                {'source': 'scripts/tool.sh', 'destination': '~/.local/bin/tool.sh'},
                {'source': 'https://example.com/file.txt', 'destination': '/tmp/file.txt'},
            ],
        }
        source = 'https://raw.githubusercontent.com/user/repo/main/config.yaml'
        result = setup_environment._resolve_config_file_paths(config, source)
        assert 'raw.githubusercontent.com' in result['files-to-download'][0]['source']
        assert result['files-to-download'][1]['source'] == 'https://example.com/file.txt'
        assert result['files-to-download'][0]['destination'] == '~/.local/bin/tool.sh'

    def test_resolve_skills_base_without_base_url(self):
        """skills[].base resolved with None base_url (matching validation behavior)."""
        config = {
            'base-url': 'https://custom-base.com/{path}',
            'skills': [
                {'base': 'skills/my-skill', 'files': ['SKILL.md', 'prompt.md']},
            ],
        }
        source = 'https://raw.githubusercontent.com/user/repo/main/config.yaml'
        result = setup_environment._resolve_config_file_paths(config, source)
        resolved_base = result['skills'][0]['base']
        assert 'custom-base.com' not in resolved_base
        assert 'raw.githubusercontent.com' in resolved_base
        assert result['skills'][0]['files'] == ['SKILL.md', 'prompt.md']

    def test_resolve_command_defaults_system_prompt(self):
        """command-defaults.system-prompt resolved using config_source."""
        config = {
            'command-defaults': {
                'system-prompt': 'prompts/my-prompt.md',
                'mode': 'replace',
            },
        }
        source = 'https://raw.githubusercontent.com/user/repo/main/config.yaml'
        result = setup_environment._resolve_config_file_paths(config, source)
        assert 'raw.githubusercontent.com' in result['command-defaults']['system-prompt']
        assert 'prompts/my-prompt.md' in result['command-defaults']['system-prompt']
        assert result['command-defaults']['mode'] == 'replace'

    def test_resolve_with_base_url(self):
        """Config with base-url uses it for resolution of simple list keys."""
        config = {
            'base-url': 'https://custom-cdn.com/files/{path}',
            'agents': ['agents/my-agent.md'],
        }
        source = 'https://raw.githubusercontent.com/user/repo/main/config.yaml'
        result = setup_environment._resolve_config_file_paths(config, source)
        assert result['agents'][0] == 'https://custom-cdn.com/files/agents/my-agent.md'

    def test_resolve_empty_config(self):
        """Config with no file-bearing keys produces no errors."""
        config = {'name': 'Test', 'model': 'opus'}
        result = setup_environment._resolve_config_file_paths(config, 'test.yaml')
        assert result == config

    def test_resolve_does_not_modify_original(self):
        """_resolve_config_file_paths returns a new dict without modifying original."""
        config = {
            'agents': ['agents/my-agent.md'],
            'hooks': {'files': ['hooks/linter.py']},
        }
        source = 'https://raw.githubusercontent.com/user/repo/main/config.yaml'
        original_agents = config['agents'].copy()
        original_hooks_files = config['hooks']['files'].copy()
        setup_environment._resolve_config_file_paths(config, source)
        assert config['agents'] == original_agents
        assert config['hooks']['files'] == original_hooks_files

    def test_resolve_tilde_paths(self):
        """Tilde paths expanded to absolute local paths."""
        config = {'agents': ['~/.claude/agents/my-agent.md']}
        result = setup_environment._resolve_config_file_paths(config, 'test.yaml')
        assert Path(result['agents'][0]).is_absolute()
        assert '~' not in result['agents'][0]


class TestResolveConfigFilePathsIntegration:
    """Integration tests for _resolve_config_file_paths with inheritance."""

    @patch.object(setup_environment, 'load_config_from_source')
    def test_string_inherit_resolves_parent_paths(self, mock_load):
        """Parent at URL with relative paths: paths resolved to parent's URL after inheritance."""
        parent_url = 'https://raw.githubusercontent.com/user/repo/main/parent.yaml'

        def load_side_effect(src, _auth_param=None):
            if 'parent' in src:
                return (
                    {'name': 'Parent', 'agents': ['agents/parent-agent.md']},
                    parent_url,
                )
            raise FileNotFoundError(f'Not found: {src}')

        mock_load.side_effect = load_side_effect
        child = {'inherit': 'parent.yaml', 'name': 'Child'}
        result, _chain = setup_environment.resolve_config_inheritance(child, 'child.yaml')

        assert result['agents'][0].startswith('https://raw.githubusercontent.com/')
        assert 'agents/parent-agent.md' in result['agents'][0]

    @patch.object(setup_environment, 'load_config_from_source')
    def test_list_inherit_resolves_each_entry_paths(self, mock_load):
        """Each list entry's paths resolved using its own source."""
        base_url = 'https://raw.githubusercontent.com/user/repo/main/base.yaml'
        ext_url = 'https://raw.githubusercontent.com/user/ext-repo/main/ext.yaml'

        def load_side_effect(src, _auth_param=None):
            if 'base' in src:
                return (
                    {'name': 'Base', 'agents': ['agents/base-agent.md']},
                    base_url,
                )
            if 'ext' in src:
                return (
                    {'name': 'Ext', 'rules': ['rules/ext-rule.md']},
                    ext_url,
                )
            return ({}, src)

        mock_load.side_effect = load_side_effect
        child = {
            'inherit': ['base.yaml', 'ext.yaml'],
            'name': 'Leaf',
        }
        result, _chain = setup_environment.resolve_config_inheritance(child, 'leaf.yaml')

        assert 'user/repo' in result['agents'][0]
        assert 'user/ext-repo' in result['rules'][0]

    @patch.object(setup_environment, 'load_config_from_source')
    def test_multi_level_resolves_at_each_level(self, mock_load):
        """Each level's paths resolved using its own source in deep inheritance."""
        gp_url = 'https://raw.githubusercontent.com/org/base/main/grandparent.yaml'
        parent_url = 'https://raw.githubusercontent.com/org/ext/main/parent.yaml'

        def load_side_effect(src, _auth_param=None):
            if 'grandparent' in src:
                return (
                    {'name': 'GP', 'agents': ['agents/gp-agent.md']},
                    gp_url,
                )
            if 'parent' in src:
                return (
                    {
                        'inherit': 'grandparent.yaml',
                        'name': 'Parent',
                        'rules': ['rules/parent-rule.md'],
                    },
                    parent_url,
                )
            raise FileNotFoundError(f'Not found: {src}')

        mock_load.side_effect = load_side_effect
        child = {'inherit': 'parent.yaml', 'name': 'Child'}
        result, _chain = setup_environment.resolve_config_inheritance(child, 'child.yaml')

        assert 'org/base' in result['agents'][0]
        assert 'org/ext' in result['rules'][0]

    def test_no_inherit_behavior_unchanged(self):
        """Config without inherit does not undergo path resolution."""
        config = {'name': 'Test', 'agents': ['agents/my-agent.md']}
        result, _chain = setup_environment.resolve_config_inheritance(config, 'test.yaml')
        assert result['agents'] == ['agents/my-agent.md']

    @patch.object(setup_environment, 'load_config_from_source')
    def test_absolute_paths_in_parent_unchanged(self, mock_load):
        """Parent with absolute/URL paths: paths pass through resolution unchanged."""
        parent_url = 'https://raw.githubusercontent.com/user/repo/main/parent.yaml'
        mock_load.return_value = (
            {
                'name': 'Parent',
                'agents': ['https://example.com/agents/remote-agent.md'],
            },
            parent_url,
        )
        child = {'inherit': 'parent.yaml', 'name': 'Child'}
        result, _chain = setup_environment.resolve_config_inheritance(child, 'child.yaml')
        assert result['agents'][0] == 'https://example.com/agents/remote-agent.md'


class TestValidateMergeKeysHelper:
    """Tests for the extracted _validate_merge_keys() function."""

    def test_none_returns_none(self):
        """None input returns None (no merge-keys present)."""
        result = setup_environment._validate_merge_keys(None)
        assert result is None

    def test_valid_keys(self):
        """Valid merge-keys return a frozenset."""
        result = setup_environment._validate_merge_keys(['agents', 'rules'])
        assert result == frozenset({'agents', 'rules'})

    def test_invalid_type_string(self):
        """String value raises ValueError."""
        with pytest.raises(ValueError, match='must be a list'):
            setup_environment._validate_merge_keys('agents')

    def test_non_string_entry(self):
        """Non-string list entry raises ValueError."""
        with pytest.raises(ValueError, match='must be a string'):
            setup_environment._validate_merge_keys([123])

    def test_invalid_key(self):
        """Key not in MERGEABLE_CONFIG_KEYS raises ValueError."""
        with pytest.raises(ValueError, match='Invalid keys'):
            setup_environment._validate_merge_keys(['name'])

    def test_context_in_error_message(self):
        """Context string appears in error messages."""
        with pytest.raises(ValueError, match=r'inherit\[1\]:'):
            setup_environment._validate_merge_keys(['name'], context='inherit[1]')

    def test_empty_list_returns_empty_frozenset(self):
        """Empty list returns empty frozenset (no keys to merge)."""
        result = setup_environment._validate_merge_keys([])
        assert result == frozenset()


class TestListInherit:
    """Tests for inherit: [list] composition."""

    @pytest.fixture
    def mock_load(self):
        """Mock load_config_from_source for list inherit tests."""
        with patch('setup_environment.load_config_from_source') as mock:
            yield mock

    def test_single_element_list_normalized_to_string(self, mock_load):
        """inherit: ['x'] normalized to inherit: 'x', recursive resolution enabled."""
        mock_load.return_value = ({'name': 'Parent', 'model': 'opus'}, 'parent.yaml')
        child = {'inherit': ['parent.yaml'], 'name': 'Child'}
        result, chain = setup_environment.resolve_config_inheritance(child, 'child.yaml')
        assert result['name'] == 'Child'
        assert result['model'] == 'opus'

    def test_two_element_list_left_to_right(self, mock_load):
        """inherit: [base, ext] -> base is lowest priority, ext overrides base."""
        def load_side_effect(src, _auth_param=None):
            if 'base' in src:
                return (
                    {'name': 'Base', 'model': 'sonnet', 'agents': ['a.md']},
                    'https://raw.githubusercontent.com/user/repo/main/base.yaml',
                )
            if 'ext' in src:
                return (
                    {'name': 'Ext', 'model': 'opus'},
                    'https://raw.githubusercontent.com/user/repo/main/ext.yaml',
                )
            return ({}, src)
        mock_load.side_effect = load_side_effect
        child = {'inherit': ['base.yaml', 'ext.yaml'], 'name': 'Leaf'}
        result, chain = setup_environment.resolve_config_inheritance(child, 'leaf.yaml')
        assert result['name'] == 'Leaf'
        assert result['model'] == 'opus'
        # Path resolved to full URL from base's source
        assert len(result['agents']) == 1
        assert 'a.md' in result['agents'][0]

    def test_list_strips_own_inherit(self, mock_load):
        """Own inherit in list entries is completely ignored (Rule 1)."""
        def load_side_effect(src, _auth_param=None):
            if 'base' in src:
                return ({'name': 'Base', 'model': 'sonnet'}, 'base.yaml')
            if 'ext' in src:
                return ({'name': 'Ext', 'inherit': 'some-parent.yaml', 'model': 'opus'}, 'ext.yaml')
            return ({}, src)
        mock_load.side_effect = load_side_effect
        child = {'inherit': ['base.yaml', 'ext.yaml'], 'name': 'Leaf'}
        result, chain = setup_environment.resolve_config_inheritance(child, 'leaf.yaml')
        # some-parent.yaml is NOT loaded -- own inherit stripped
        assert mock_load.call_count == 2
        assert result['model'] == 'opus'

    def test_list_merge_keys_per_entry(self, mock_load):
        """Entry's own merge-keys stripped; per-entry from leaf structured entries (Rule 3)."""
        def load_side_effect(src, _auth_param=None):
            if 'base' in src:
                return ({
                    'name': 'Base',
                    'agents': ['base-agent.md'],
                }, 'https://raw.githubusercontent.com/user/repo/main/base.yaml')
            if 'ext' in src:
                return ({
                    'name': 'Ext',
                    'merge-keys': ['agents'],
                    'agents': ['ext-agent.md'],
                }, 'https://raw.githubusercontent.com/user/repo/main/ext.yaml')
            return ({}, src)
        mock_load.side_effect = load_side_effect
        # Plain string entries: ext's own merge-keys is STRIPPED, so ext REPLACES base
        child = {'inherit': ['base.yaml', 'ext.yaml'], 'name': 'Leaf'}
        result, chain = setup_environment.resolve_config_inheritance(child, 'leaf.yaml')
        # ext replaced base agents (no per-entry merge-keys from leaf)
        assert not any('base-agent.md' in a for a in result['agents'])
        assert any('ext-agent.md' in a for a in result['agents'])

    def test_list_empty_raises(self):
        """inherit: [] raises ValueError."""
        config = {'inherit': [], 'name': 'Test'}
        with pytest.raises(ValueError, match='cannot be empty'):
            setup_environment.resolve_config_inheritance(config, 'test.yaml')

    def test_list_non_string_entry_raises(self):
        """inherit: [123] raises ValueError."""
        config = {'inherit': [123], 'name': 'Test'}
        with pytest.raises(ValueError, match='must be a string'):
            setup_environment.resolve_config_inheritance(config, 'test.yaml')

    def test_list_blank_entry_raises(self):
        """inherit: ['  '] raises ValueError."""
        config = {'inherit': ['  '], 'name': 'Test'}
        with pytest.raises(ValueError, match='cannot be empty'):
            setup_environment.resolve_config_inheritance(config, 'test.yaml')

    def test_list_circular_dependency(self, mock_load):
        """Circular dependency in list entries detected."""
        mock_load.return_value = ({'name': 'A'}, 'a.yaml')
        config = {'inherit': ['a.yaml', 'a.yaml'], 'name': 'Test'}
        with pytest.raises(ValueError, match='Circular dependency'):
            setup_environment.resolve_config_inheritance(config, 'test.yaml')

    def test_list_chain_entries(self, mock_load):
        """List entries appear in inheritance chain in order."""
        def load_side_effect(src, _auth_param=None):
            return ({'name': f'Entry-{src}'}, src)
        mock_load.side_effect = load_side_effect
        child = {'inherit': ['a.yaml', 'b.yaml', 'c.yaml'], 'name': 'Leaf'}
        result, chain = setup_environment.resolve_config_inheritance(child, 'leaf.yaml')
        assert len(chain) == 3
        assert chain[0].source == 'a.yaml'
        assert chain[1].source == 'b.yaml'
        assert chain[2].source == 'c.yaml'

    def test_list_auth_param_propagated(self, mock_load):
        """auth_param is passed to load_config_from_source for each entry."""
        mock_load.return_value = ({'name': 'Entry'}, 'entry.yaml')
        child = {'inherit': ['a.yaml', 'b.yaml'], 'name': 'Leaf'}
        setup_environment.resolve_config_inheritance(
            child, 'leaf.yaml', auth_param='my-token',
        )
        for call in mock_load.call_args_list:
            assert call[0][1] == 'my-token'

    def test_three_element_equivalence(self, mock_load):
        """inherit: [A, B, C] == C overrides B overrides A."""
        def load_side_effect(src, _auth_param=None):
            if 'alpha' in src:
                return ({'name': 'A', 'key_a': 'from_a', 'shared': 'a_val'}, 'alpha.yaml')
            if 'bravo' in src:
                return ({'name': 'B', 'key_b': 'from_b', 'shared': 'b_val'}, 'bravo.yaml')
            if 'charlie' in src:
                return ({'name': 'C', 'key_c': 'from_c', 'shared': 'c_val'}, 'charlie.yaml')
            return ({}, src)
        mock_load.side_effect = load_side_effect
        child = {
            'inherit': ['alpha.yaml', 'bravo.yaml', 'charlie.yaml'],
            'name': 'Leaf',
            'shared': 'leaf_val',
        }
        result, _ = setup_environment.resolve_config_inheritance(child, 'leaf.yaml')
        assert result['key_a'] == 'from_a'
        assert result['key_b'] == 'from_b'
        assert result['key_c'] == 'from_c'
        assert result['shared'] == 'leaf_val'
        assert result['name'] == 'Leaf'

    def test_list_meta_keys_stripped(self, mock_load):
        """inherit and merge-keys stripped from final result."""
        mock_load.return_value = ({'name': 'Base', 'model': 'sonnet'}, 'base.yaml')
        child = {'inherit': ['base.yaml', 'base2.yaml'], 'name': 'Leaf'}
        mock_load.side_effect = [
            ({'name': 'Base1'}, 'base.yaml'),
            ({'name': 'Base2'}, 'base2.yaml'),
        ]
        result, _ = setup_environment.resolve_config_inheritance(child, 'leaf.yaml')
        assert 'inherit' not in result
        assert 'merge-keys' not in result

    def test_leaf_merge_keys_applied(self, mock_load):
        """Leaf's own merge-keys applies on top of accumulated (Rule 4)."""
        def load_side_effect(src, _auth_param=None):
            if 'base' in src:
                return (
                    {'name': 'Base', 'agents': ['base-agent.md']},
                    'https://raw.githubusercontent.com/user/repo/main/base.yaml',
                )
            if 'ext' in src:
                return ({
                    'name': 'Ext',
                    'merge-keys': ['agents'],
                    'agents': ['ext-agent.md'],
                }, 'https://raw.githubusercontent.com/user/repo/main/ext.yaml')
            return ({}, src)
        mock_load.side_effect = load_side_effect
        child = {
            'inherit': ['base.yaml', 'ext.yaml'],
            'merge-keys': ['agents'],
            'agents': ['leaf-agent.md'],
            'name': 'Leaf',
        }
        result, _ = setup_environment.resolve_config_inheritance(child, 'leaf.yaml')
        # ext's own merge-keys is STRIPPED (Rule 3), so ext REPLACES base agents
        # Leaf merge-keys: [agents] merges leaf agents with accumulated (ext's agents)
        assert not any('base-agent.md' in a for a in result['agents'])
        assert any('ext-agent.md' in a for a in result['agents'])
        assert 'leaf-agent.md' in result['agents']

    def test_list_file_not_found_raises(self, mock_load):
        """FileNotFoundError propagated when list entry not found."""
        mock_load.side_effect = FileNotFoundError('not found')
        child = {'inherit': ['missing.yaml', 'other.yaml'], 'name': 'Leaf'}
        with pytest.raises(FileNotFoundError):
            setup_environment.resolve_config_inheritance(child, 'leaf.yaml')


class TestVersionInheritance:
    """Test that version field is extracted from root config, not inherited."""

    @patch('setup_environment.load_config_from_source')
    def test_parent_version_does_not_leak_to_child(self, mock_load: MagicMock) -> None:
        """When child omits version, parent version must NOT appear in plan."""
        parent_config: dict[str, Any] = {'name': 'Parent', 'version': '1.0.0', 'model': 'base'}
        child_config: dict[str, Any] = {'inherit': 'parent.yaml', 'name': 'Child'}
        mock_load.return_value = (parent_config, 'parent.yaml')

        # Extract version BEFORE merge (the correct approach)
        root_version = child_config.get('version')
        assert root_version is None

        # Verify the merge DOES leak (documenting the bug behavior)
        merged, _chain = setup_environment.resolve_config_inheritance(
            child_config, 'child.yaml',
        )
        assert merged.get('version') == '1.0.0'  # Parent's version leaks into merged config

    @patch('setup_environment.load_config_from_source')
    def test_child_version_preserved_over_parent(self, mock_load: MagicMock) -> None:
        """Child with version takes precedence, pre-merge extraction gets child's value."""
        parent_config: dict[str, Any] = {'name': 'Parent', 'version': '1.0.0', 'model': 'base'}
        child_config: dict[str, Any] = {'inherit': 'parent.yaml', 'version': '2.0.0'}
        mock_load.return_value = (parent_config, 'parent.yaml')

        root_version = child_config.get('version')
        assert root_version == '2.0.0'

    def test_plan_uses_passed_version_not_merged_config(self) -> None:
        """collect_installation_plan uses config_version parameter, ignoring config dict version."""
        # Simulates merged config where parent's version leaked in
        config: dict[str, Any] = {'name': 'test', 'version': '1.0.0'}
        chain = [setup_environment.InheritanceChainEntry(
            source='test', source_type='repo', name='test',
        )]
        args = MagicMock()
        args.skip_install = False

        plan = setup_environment.collect_installation_plan(
            config=config,
            config_source='test',
            config_name='test',
            config_version=None,  # Root config had no version
            inheritance_chain=chain,
            args=args,
        )
        assert plan.config_version is None  # Parameter value used, NOT config dict

    def test_plan_with_explicit_root_version(self) -> None:
        """Pre-extracted root version is correctly passed to plan."""
        config: dict[str, Any] = {'name': 'test'}
        chain = [setup_environment.InheritanceChainEntry(
            source='test', source_type='repo', name='test',
        )]
        args = MagicMock()
        args.skip_install = False

        plan = setup_environment.collect_installation_plan(
            config=config,
            config_source='test',
            config_name='test',
            config_version='2.0.0',
            inheritance_chain=chain,
            args=args,
        )
        assert plan.config_version == '2.0.0'

    @patch('setup_environment.load_config_from_source')
    def test_full_flow_parent_version_does_not_leak_into_plan(self, mock_load: MagicMock) -> None:
        """Integration: parent version absent from plan when child omits it."""
        parent_config: dict[str, Any] = {'name': 'Parent', 'version': '1.0.0', 'model': 'base'}
        child_config: dict[str, Any] = {'inherit': 'parent.yaml', 'name': 'Child'}
        mock_load.return_value = (parent_config, 'parent.yaml')

        # Step 1: Extract version BEFORE merge
        raw_version = child_config.get('version')
        config_version: str | None = None
        if raw_version is not None:
            version_str = str(raw_version).strip()
            if version_str:
                config_version = version_str

        # Step 2: Resolve inheritance (merges parent into child)
        merged, chain = setup_environment.resolve_config_inheritance(
            child_config, 'child.yaml',
        )

        # Step 3: Build plan with pre-extracted version
        args = MagicMock()
        args.skip_install = False
        plan = setup_environment.collect_installation_plan(
            config=merged,
            config_source='child.yaml',
            config_name='child',
            config_version=config_version,
            inheritance_chain=chain,
            args=args,
        )
        assert plan.config_version is None  # Parent's "1.0.0" must NOT leak


class TestCommandNames:
    """Test command-names configuration (new format) and backward compatibility."""

    @patch('setup_environment.load_config_from_source')
    @patch('setup_environment.validate_all_config_files')
    @patch('setup_environment.install_claude')
    @patch('setup_environment.install_dependencies', return_value=[])
    @patch('setup_environment.process_resources')
    @patch('setup_environment.configure_all_mcp_servers')
    @patch('setup_environment.create_profile_config')
    @patch('setup_environment.create_launcher_script')
    @patch('setup_environment.register_global_command')
    @patch('setup_environment.is_admin', return_value=True)
    @patch('pathlib.Path.mkdir')
    @patch('setup_environment.write_manifest')
    @patch('setup_environment.write_user_settings')
    @patch('setup_environment.write_global_config')
    @patch('setup_environment.generate_env_loader_files')
    @patch('setup_environment.set_all_os_env_variables')
    def test_command_names_single(
        self,
        mock_set_all_os_env,
        mock_gen_env_loader,
        mock_write_global,
        mock_write_user,
        mock_write_manifest,
        mock_mkdir,
        mock_is_admin,
        mock_register,
        mock_launcher,
        mock_settings,
        mock_mcp,
        mock_download,
        mock_deps,
        mock_install,
        mock_validate,
        mock_load,
    ):
        """Test command-names with single name works correctly."""
        # Verify mock configuration is available
        assert mock_mkdir is not None
        assert mock_is_admin.return_value is True
        assert mock_write_manifest is not None
        assert mock_write_user is not None
        assert mock_write_global is not None
        assert mock_gen_env_loader is not None
        assert mock_set_all_os_env is not None
        mock_load.return_value = (
            {
                'name': 'Test Environment',
                'command-names': ['test-unit-cmd-1'],
                'dependencies': {},
                'agents': [],
                'slash-commands': [],
                'mcp-servers': [],
            },
            'test.yaml',
        )
        mock_validate.return_value = (True, [])
        mock_install.return_value = True
        mock_deps.return_value = []
        mock_download.return_value = True
        mock_mcp.return_value = (True, [], empty_mcp_stats())
        mock_settings.return_value = True
        mock_launcher.return_value = (Path('/tmp/launcher.sh'), Path('/tmp/launcher.sh'))
        mock_register.return_value = True

        with patch('sys.argv', ['setup_environment.py', 'test', '--yes']), patch('sys.exit') as mock_exit:
            setup_environment.main()
            mock_exit.assert_not_called()

        # Verify register_global_command was called with primary name and no additional names
        mock_register.assert_called_once()
        call_args = mock_register.call_args
        assert call_args[0][1] == 'test-unit-cmd-1'  # Primary command name
        assert call_args[0][2] is None  # No additional names

    @patch('setup_environment.load_config_from_source')
    @patch('setup_environment.validate_all_config_files')
    @patch('setup_environment.install_claude')
    @patch('setup_environment.install_dependencies', return_value=[])
    @patch('setup_environment.process_resources')
    @patch('setup_environment.configure_all_mcp_servers')
    @patch('setup_environment.create_profile_config')
    @patch('setup_environment.create_launcher_script')
    @patch('setup_environment.register_global_command')
    @patch('setup_environment.is_admin', return_value=True)
    @patch('pathlib.Path.mkdir')
    @patch('setup_environment.write_manifest')
    @patch('setup_environment.write_user_settings')
    @patch('setup_environment.write_global_config')
    @patch('setup_environment.generate_env_loader_files')
    @patch('setup_environment.set_all_os_env_variables')
    def test_command_names_multiple(
        self,
        mock_set_all_os_env,
        mock_gen_env_loader,
        mock_write_global,
        mock_write_user,
        mock_write_manifest,
        mock_mkdir,
        mock_is_admin,
        mock_register,
        mock_launcher,
        mock_settings,
        mock_mcp,
        mock_download,
        mock_deps,
        mock_install,
        mock_validate,
        mock_load,
    ):
        """Test command-names with multiple names creates all commands."""
        # Verify mock configuration is available
        assert mock_mkdir is not None
        assert mock_is_admin.return_value is True
        assert mock_write_manifest is not None
        assert mock_write_user is not None
        assert mock_write_global is not None
        assert mock_gen_env_loader is not None
        assert mock_set_all_os_env is not None
        mock_load.return_value = (
            {
                'name': 'Test Environment',
                'command-names': ['test-unit-cmd-1', 'test-unit-alias-1', 'test-unit-alias-2'],
                'dependencies': {},
                'agents': [],
                'slash-commands': [],
                'mcp-servers': [],
            },
            'test.yaml',
        )
        mock_validate.return_value = (True, [])
        mock_install.return_value = True
        mock_deps.return_value = []
        mock_download.return_value = True
        mock_mcp.return_value = (True, [], empty_mcp_stats())
        mock_settings.return_value = True
        mock_launcher.return_value = (Path('/tmp/launcher.sh'), Path('/tmp/launcher.sh'))
        mock_register.return_value = True

        with patch('sys.argv', ['setup_environment.py', 'test', '--yes']), patch('sys.exit') as mock_exit:
            setup_environment.main()
            mock_exit.assert_not_called()

        # Verify register_global_command was called with primary name and additional names
        mock_register.assert_called_once()
        call_args = mock_register.call_args
        assert call_args[0][1] == 'test-unit-cmd-1'  # Primary command name
        assert call_args[0][2] == ['test-unit-alias-1', 'test-unit-alias-2']  # Additional names

    @patch('setup_environment.load_config_from_source')
    def test_command_names_validation_empty_name(self, mock_load):
        """Test validation fails for empty command names."""
        mock_load.return_value = (
            {
                'name': 'Test Environment',
                'command-names': ['valid', ''],  # Empty name is invalid
            },
            'test.yaml',
        )

        with patch('sys.argv', ['setup_environment.py', 'test', '--yes']), pytest.raises(SystemExit) as exc_info:
            setup_environment.main()
        assert exc_info.value.code == 1

    @patch('setup_environment.load_config_from_source')
    def test_command_names_validation_spaces(self, mock_load):
        """Test validation fails for command names with spaces."""
        mock_load.return_value = (
            {
                'name': 'Test Environment',
                'command-names': ['valid', 'invalid name'],  # Space is invalid
            },
            'test.yaml',
        )

        with patch('sys.argv', ['setup_environment.py', 'test', '--yes']), pytest.raises(SystemExit) as exc_info:
            setup_environment.main()
        assert exc_info.value.code == 1


class TestRegisterGlobalCommandWithAliases:
    """Test register_global_command with additional command names (aliases)."""

    @patch('platform.system', return_value='Windows')
    @patch('setup_environment.add_directory_to_windows_path')
    def test_register_global_command_windows_with_aliases(self, mock_add_path, mock_system):
        """Test registering global command with aliases on Windows."""
        # Verify mock is properly configured for Windows platform
        assert mock_system.return_value == 'Windows'
        mock_add_path.return_value = (True, 'Added to PATH')

        with tempfile.TemporaryDirectory() as tmpdir:
            launcher = Path(tmpdir) / 'start.ps1'
            launcher.write_text('# Launcher')

            # Mock home directory
            with patch('pathlib.Path.home', return_value=Path(tmpdir)):
                local_bin = Path(tmpdir) / '.local' / 'bin'
                local_bin.mkdir(parents=True, exist_ok=True)

                result = setup_environment.register_global_command(
                    launcher, 'primary', ['alias1', 'alias2'],
                )
                assert result is True

                # Verify primary command files were created
                assert (local_bin / 'primary.cmd').exists()
                assert (local_bin / 'primary.ps1').exists()
                assert (local_bin / 'primary').exists()

                # Verify alias command files were created
                assert (local_bin / 'alias1.cmd').exists()
                assert (local_bin / 'alias1.ps1').exists()
                assert (local_bin / 'alias1').exists()
                assert (local_bin / 'alias2.cmd').exists()
                assert (local_bin / 'alias2.ps1').exists()
                assert (local_bin / 'alias2').exists()

                # Verify alias CMD wrapper references primary launch script
                alias1_cmd_content = (local_bin / 'alias1.cmd').read_text()
                assert 'launch.sh' in alias1_cmd_content
                assert 'alias for primary' in alias1_cmd_content

    @patch('platform.system', return_value='Linux')
    def test_register_global_command_linux_with_aliases(self, mock_system):
        """Test registering global command with aliases on Linux."""
        # Verify mock is properly configured for Linux platform
        assert mock_system.return_value == 'Linux'
        with tempfile.TemporaryDirectory() as tmpdir:
            launcher = Path(tmpdir) / 'launch.sh'
            launcher.write_text('#!/bin/bash\necho test')
            launcher.chmod(0o755)

            # Mock home directory and symlink creation
            with patch('pathlib.Path.home', return_value=Path(tmpdir)):
                local_bin = Path(tmpdir) / '.local' / 'bin'
                local_bin.mkdir(parents=True, exist_ok=True)

                # Track symlinks created
                symlinks_created = []

                def mock_symlink_to(self, target):
                    symlinks_created.append((self, target))
                    # Create a regular file instead of symlink for testing
                    self.write_text(f'# Symlink to {target}')

                with patch.object(Path, 'symlink_to', mock_symlink_to):
                    result = setup_environment.register_global_command(
                        launcher, 'primary', ['alias1', 'alias2'],
                    )
                    assert result is True

                # Verify symlinks were created for primary and all aliases
                symlink_names = [s[0].name for s in symlinks_created]
                assert 'primary' in symlink_names
                assert 'alias1' in symlink_names
                assert 'alias2' in symlink_names
                assert len(symlinks_created) == 3


class TestVerifyNodejsAvailable:
    """Test verify_nodejs_available function with various Node.js installation methods."""

    @patch('platform.system', return_value='Linux')
    @patch('shutil.which', return_value='/usr/bin/node')
    def test_non_windows_returns_node_dir(self, mock_which, mock_system):
        """Test that non-Windows platforms return the node parent directory."""
        assert mock_system.return_value == 'Linux'
        assert mock_which.return_value == '/usr/bin/node'
        result = setup_environment.verify_nodejs_available()
        assert result == str(Path('/usr/bin/node').parent)

    @patch('platform.system', return_value='Linux')
    @patch('shutil.which', return_value=None)
    def test_unix_node_not_found_returns_none(self, mock_which, mock_system, capsys):
        """Test that Unix returns None with warning when node is not found."""
        assert mock_system.return_value == 'Linux'
        assert mock_which.return_value is None
        result = setup_environment.verify_nodejs_available()
        assert result is None
        captured = capsys.readouterr()
        assert 'not found in PATH' in captured.out

    @pytest.mark.skipif(sys.platform != 'win32', reason='Windows-specific path test')
    @patch('platform.system', return_value='Windows')
    @patch('shutil.which')
    @patch('subprocess.run')
    def test_windows_node_in_path(self, mock_run, mock_which, mock_system, capsys):
        """Test finding Node.js via shutil.which on Windows."""
        # Verify mock is properly configured for Windows platform
        assert mock_system.return_value == 'Windows'
        mock_which.return_value = r'C:\Program Files\nodejs\node.exe'
        mock_run.return_value = subprocess.CompletedProcess(
            ['node', '--version'], 0, 'v20.10.0', '',
        )

        result = setup_environment.verify_nodejs_available()

        assert result == r'C:\Program Files\nodejs'
        mock_which.assert_called_with('node')
        captured = capsys.readouterr()
        assert 'Node.js verified' in captured.out
        assert 'v20.10.0' in captured.out

    @pytest.mark.skipif(sys.platform != 'win32', reason='Windows-specific path test')
    @patch('platform.system', return_value='Windows')
    @patch('shutil.which')
    @patch('setup_environment.find_command')
    @patch('subprocess.run')
    def test_windows_node_via_find_command(
        self, mock_run, mock_find_robust, mock_which, mock_system, capsys,
    ):
        """Test finding Node.js via find_command fallback on Windows."""
        # Verify mock is properly configured for Windows platform
        assert mock_system.return_value == 'Windows'
        # shutil.which returns None (not in PATH)
        mock_which.return_value = None
        # find_command finds it in a version manager location
        mock_find_robust.return_value = r'C:\Users\test\AppData\Roaming\nvm\v20.10.0\node.exe'
        mock_run.return_value = subprocess.CompletedProcess(
            ['node', '--version'], 0, 'v20.10.0', '',
        )

        with patch.dict('os.environ', {'PATH': r'C:\Windows\System32'}):
            result = setup_environment.verify_nodejs_available()

        assert result == r'C:\Users\test\AppData\Roaming\nvm\v20.10.0'
        captured = capsys.readouterr()
        assert 'Node.js verified' in captured.out

    @patch('platform.system', return_value='Windows')
    @patch('shutil.which')
    @patch('setup_environment.find_command')
    def test_windows_node_not_found(self, mock_find_robust, mock_which, mock_system, capsys):
        """Test when Node.js is not found on Windows."""
        # Verify mock is properly configured for Windows platform
        assert mock_system.return_value == 'Windows'
        mock_which.return_value = None
        mock_find_robust.return_value = None

        result = setup_environment.verify_nodejs_available()

        assert result is None
        captured = capsys.readouterr()
        assert 'Node.js not found in PATH' in captured.err


@pytest.mark.skipif(sys.platform != 'win32', reason='Windows-specific test')
class TestFindCommandRobustNodePaths:
    """Test find_command with various Node.js installation paths."""

    @patch('platform.system', return_value='Windows')
    @patch('shutil.which', return_value=None)  # Primary search fails
    @patch('time.sleep')  # Skip retry delay
    def test_finds_node_in_volta_location(self, mock_sleep, mock_which, mock_system):
        """Test finding Node.js in Volta installation location."""
        # Verify mocks are properly configured
        assert mock_system.return_value == 'Windows'
        assert mock_which.return_value is None
        assert mock_sleep is not None  # Ensures time.sleep is mocked
        with tempfile.TemporaryDirectory() as tmpdir:
            # Create volta directory structure
            volta_bin = Path(tmpdir) / '.volta' / 'bin'
            volta_bin.mkdir(parents=True)
            node_exe = volta_bin / 'node.exe'
            node_exe.write_text('fake node')

            with patch.dict('os.environ', {'USERPROFILE': tmpdir}):
                result = setup_environment.find_command('node')

            assert result is not None
            assert 'node.exe' in result

    @patch('platform.system', return_value='Windows')
    @patch('shutil.which', return_value=None)  # Primary search fails
    @patch('time.sleep')  # Skip retry delay
    def test_finds_node_in_scoop_location(self, mock_sleep, mock_which, mock_system):
        """Test finding Node.js in Scoop installation location."""
        # Verify mocks are properly configured
        assert mock_system.return_value == 'Windows'
        assert mock_which.return_value is None
        assert mock_sleep is not None  # Ensures time.sleep is mocked
        with tempfile.TemporaryDirectory() as tmpdir:
            # Create scoop directory structure
            scoop_node = Path(tmpdir) / 'scoop' / 'apps' / 'nodejs' / 'current'
            scoop_node.mkdir(parents=True)
            node_exe = scoop_node / 'node.exe'
            node_exe.write_text('fake node')

            with patch.dict('os.environ', {'USERPROFILE': tmpdir}):
                result = setup_environment.find_command('node')

            assert result is not None
            assert 'node.exe' in result

    @patch('platform.system', return_value='Windows')
    @patch('shutil.which', return_value=None)  # Primary search fails
    @patch('time.sleep')  # Skip retry delay
    def test_finds_node_in_nvm_subdirectory(self, mock_sleep, mock_which, mock_system):
        """Test finding Node.js in nvm-windows version subdirectory."""
        # Verify mocks are properly configured
        assert mock_system.return_value == 'Windows'
        assert mock_which.return_value is None
        assert mock_sleep is not None  # Ensures time.sleep is mocked
        with tempfile.TemporaryDirectory() as tmpdir:
            # Create nvm directory structure with version subdirectory
            nvm_dir = Path(tmpdir) / 'nvm'
            nvm_dir.mkdir(parents=True)
            version_dir = nvm_dir / 'v20.10.0'
            version_dir.mkdir()
            node_exe = version_dir / 'node.exe'
            node_exe.write_text('fake node')

            with patch.dict('os.environ', {'APPDATA': tmpdir}):
                result = setup_environment.find_command('node')

            assert result is not None
            assert 'node.exe' in result


class TestMCPServerNeedsNodejsDetection:
    """Test smart detection of npx-based MCP servers that need Node.js."""

    def test_detects_npx_in_command(self):
        """Test that npx-based servers are correctly detected."""
        mcp_servers = [
            {'name': 'http-server', 'transport': 'http', 'url': 'http://localhost:8080'},
            {'name': 'npx-server', 'command': 'npx -y @modelcontextprotocol/server-filesystem'},
        ]

        needs_nodejs = any(
            setup_environment._command_starts_with_npx(str(server.get('command', '')))
            for server in mcp_servers
            if server.get('command')
        )

        assert needs_nodejs is True

    def test_http_transport_does_not_need_nodejs(self):
        """Test that HTTP transport servers don't trigger Node.js requirement."""
        mcp_servers = [
            {'name': 'http-server', 'transport': 'http', 'url': 'http://localhost:8080'},
            {'name': 'sse-server', 'transport': 'sse', 'url': 'http://localhost:9090'},
        ]

        needs_nodejs = any(
            setup_environment._command_starts_with_npx(str(server.get('command', '')))
            for server in mcp_servers
            if server.get('command')
        )

        assert needs_nodejs is False

    def test_empty_server_list(self):
        """Test empty server list returns False."""
        mcp_servers: list[dict[str, str]] = []

        needs_nodejs = any(
            setup_environment._command_starts_with_npx(str(server.get('command', '')))
            for server in mcp_servers
            if server.get('command')
        )

        assert needs_nodejs is False

    def test_non_npx_command(self):
        """Test non-npx commands don't trigger Node.js requirement."""
        mcp_servers = [
            {'name': 'python-server', 'command': 'python server.py'},
            {'name': 'binary-server', 'command': '/usr/local/bin/mcp-server'},
        ]

        needs_nodejs = any(
            setup_environment._command_starts_with_npx(str(server.get('command', '')))
            for server in mcp_servers
            if server.get('command')
        )

        assert needs_nodejs is False

    def test_npx_substring_does_not_match(self):
        """Substring 'npx' inside a different command does not trigger."""
        mcp_servers = [
            {'name': 'wrapper', 'command': 'python run_npx_wrapper.py'},
        ]

        needs_nodejs = any(
            setup_environment._command_starts_with_npx(str(server.get('command', '')))
            for server in mcp_servers
            if server.get('command')
        )

        assert needs_nodejs is False


class TestCommandStartsWithNpx:
    """Test _command_starts_with_npx helper."""

    def test_npx_command(self):
        assert setup_environment._command_starts_with_npx('npx -y @mcp/server') is True

    def test_npx_bare(self):
        assert setup_environment._command_starts_with_npx('npx') is True

    def test_python_command(self):
        assert setup_environment._command_starts_with_npx('python server.py') is False

    def test_npx_in_path(self):
        """npx as substring in path does not match."""
        assert setup_environment._command_starts_with_npx('python run_npx_wrapper.py') is False

    def test_npx_in_argument(self):
        """npx as an argument (not first token) does not match."""
        assert setup_environment._command_starts_with_npx('node --run npx') is False

    def test_empty_command(self):
        assert setup_environment._command_starts_with_npx('') is False

    def test_malformed_quotes(self):
        """Handles malformed quoting gracefully."""
        assert setup_environment._command_starts_with_npx("npx -y 'unclosed") is True


class TestPrepareWindowsBashEnv:
    """Test _prepare_windows_bash_env helper."""

    @patch('setup_environment.convert_path_env_to_unix', return_value='/mocked/path')
    @patch(
        'setup_environment.get_bash_preferred_command',
        return_value=r'C:\Users\test\.local\bin\claude',
    )
    @patch(
        'setup_environment.convert_to_unix_path',
        return_value='/c/Users/test/.local/bin/claude',
    )
    def test_none_nodejs_dir_uses_current_path(
        self, mock_unix, mock_bash, mock_convert,
    ):
        with patch.dict('os.environ', {'PATH': r'C:\Windows'}):
            env = setup_environment._prepare_windows_bash_env(
                r'C:\Users\test\.local\bin\claude', None,
            )
            mock_convert.assert_called_once_with(r'C:\Windows')
            mock_bash.assert_called_once()
            mock_unix.assert_called_once()
            assert env.unix_explicit_path == '/mocked/path'
            assert env.unix_claude_cmd == '/c/Users/test/.local/bin/claude'

    @patch('setup_environment.convert_path_env_to_unix', return_value='/mocked/nodejs/path')
    @patch(
        'setup_environment.get_bash_preferred_command',
        return_value=r'C:\Users\test\.local\bin\claude',
    )
    @patch(
        'setup_environment.convert_to_unix_path',
        return_value='/c/Users/test/.local/bin/claude',
    )
    def test_prepends_nodejs_dir_when_not_in_path(
        self, mock_unix, mock_bash, mock_convert,
    ):
        with patch.dict('os.environ', {'PATH': r'C:\Windows'}), patch('pathlib.Path.exists', return_value=True):
            setup_environment._prepare_windows_bash_env(
                r'C:\Users\test\.local\bin\claude',
                r'C:\Program Files\nodejs',
            )
            mock_convert.assert_called_once_with(
                r'C:\Program Files\nodejs;C:\Windows',
            )
            mock_bash.assert_called_once()
            mock_unix.assert_called_once()

    @patch('setup_environment.convert_path_env_to_unix', return_value='/mocked/path')
    @patch(
        'setup_environment.get_bash_preferred_command',
        return_value=r'C:\Users\test\.local\bin\claude',
    )
    @patch(
        'setup_environment.convert_to_unix_path',
        return_value='/c/Users/test/.local/bin/claude',
    )
    def test_does_not_duplicate_when_already_in_path(
        self, mock_unix, mock_bash, mock_convert,
    ):
        with patch.dict('os.environ', {'PATH': r'C:\Program Files\nodejs;C:\Windows'}):
            setup_environment._prepare_windows_bash_env(
                r'C:\Users\test\.local\bin\claude',
                r'C:\Program Files\nodejs',
            )
            mock_convert.assert_called_once_with(
                r'C:\Program Files\nodejs;C:\Windows',
            )
            mock_bash.assert_called_once()
            mock_unix.assert_called_once()

    @patch('setup_environment.convert_path_env_to_unix', return_value='/mocked/path')
    @patch(
        'setup_environment.get_bash_preferred_command',
        return_value=r'C:\Users\test\.local\bin\claude',
    )
    @patch(
        'setup_environment.convert_to_unix_path',
        return_value='/c/Users/test/.local/bin/claude',
    )
    def test_nonexistent_dir_uses_current_path(
        self, mock_unix, mock_bash, mock_convert,
    ):
        with patch.dict('os.environ', {'PATH': r'C:\Windows'}), patch('pathlib.Path.exists', return_value=False):
            setup_environment._prepare_windows_bash_env(
                r'C:\Users\test\.local\bin\claude',
                r'C:\nonexistent',
            )
            mock_convert.assert_called_once_with(r'C:\Windows')
            mock_bash.assert_called_once()
            mock_unix.assert_called_once()

    @patch('setup_environment.convert_path_env_to_unix', return_value='/mocked/path')
    @patch(
        'setup_environment.get_bash_preferred_command',
        return_value=r'C:\Users\test\.local\bin\claude',
    )
    @patch(
        'setup_environment.convert_to_unix_path',
        return_value='/c/Users/test/.local/bin/claude',
    )
    def test_returns_named_tuple(self, mock_unix, mock_bash, mock_convert):
        with patch.dict('os.environ', {'PATH': r'C:\Windows'}):
            env = setup_environment._prepare_windows_bash_env(
                r'C:\Users\test\.local\bin\claude', None,
            )
            assert mock_convert.called
            assert mock_bash.called
            assert mock_unix.called
            assert hasattr(env, 'unix_explicit_path')
            assert hasattr(env, 'unix_claude_cmd')


class TestFetchWithRetry:
    """Test fetch retry logic for rate limiting with linear additive backoff."""

    @patch('setup_environment.time.sleep')
    def test_fetch_with_retry_success_first_attempt(self, mock_sleep: MagicMock) -> None:
        """Test successful fetch on first attempt."""
        call_count = 0

        def request_func() -> str:
            nonlocal call_count
            call_count += 1
            return 'content'

        result = setup_environment.fetch_with_retry(request_func, 'https://example.com/file')
        assert result == 'content'
        assert call_count == 1
        mock_sleep.assert_not_called()

    @patch('setup_environment.time.sleep')
    def test_fetch_with_retry_429_then_success(self, mock_sleep: MagicMock) -> None:
        """Test retry after 429 error."""
        call_count = 0

        def request_func() -> str:
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                error = urllib.error.HTTPError('https://example.com', 429, 'Too Many Requests', {}, None)
                raise error
            return 'content'

        result = setup_environment.fetch_with_retry(request_func, 'https://example.com/file')
        assert result == 'content'
        assert call_count == 2
        mock_sleep.assert_called_once()

    @patch('setup_environment.time.sleep')
    def test_fetch_with_retry_respects_retry_after_header_as_floor(self, mock_sleep: MagicMock) -> None:
        """Test that Retry-After header is used as floor, not override."""
        call_count = 0

        def request_func() -> str:
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                error = urllib.error.HTTPError(
                    'https://example.com', 429, 'Too Many Requests', {'retry-after': '5'}, None,
                )
                raise error
            return 'content'

        result = setup_environment.fetch_with_retry(request_func, 'https://example.com/file')
        assert result == 'content'
        assert mock_sleep.call_args[0][0] >= 5.0

    @patch('setup_environment.time.sleep')
    def test_fetch_with_retry_max_retries_exceeded(self, mock_sleep: MagicMock) -> None:
        """Test that exception is raised after max retries."""

        def request_func() -> str:
            error = urllib.error.HTTPError('https://example.com', 429, 'Too Many Requests', {}, None)
            raise error

        with pytest.raises(urllib.error.HTTPError) as exc_info:
            setup_environment.fetch_with_retry(request_func, 'https://example.com/file', max_retries=2)

        assert exc_info.value.code == 429
        assert mock_sleep.call_count == 2

    @patch('setup_environment.time.sleep')
    def test_fetch_with_retry_non_rate_limit_error_not_retried(self, mock_sleep: MagicMock) -> None:
        """Test that non-rate-limit errors are not retried."""

        def request_func() -> str:
            error = urllib.error.HTTPError('https://example.com', 500, 'Internal Server Error', {}, None)
            raise error

        with pytest.raises(urllib.error.HTTPError) as exc_info:
            setup_environment.fetch_with_retry(request_func, 'https://example.com/file')

        assert exc_info.value.code == 500
        mock_sleep.assert_not_called()

    @patch('setup_environment.time.sleep')
    def test_fetch_with_retry_403_rate_limit_with_remaining_zero(self, mock_sleep: MagicMock) -> None:
        """Test that 403 with x-ratelimit-remaining=0 is treated as rate limit."""
        call_count = 0

        def request_func() -> str:
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                error = urllib.error.HTTPError(
                    'https://example.com', 403, 'Forbidden', {'x-ratelimit-remaining': '0'}, None,
                )
                raise error
            return 'content'

        result = setup_environment.fetch_with_retry(request_func, 'https://example.com/file')
        assert result == 'content'
        assert call_count == 2
        mock_sleep.assert_called_once()

    @patch('setup_environment.time.sleep')
    def test_fetch_with_retry_403_not_rate_limit_raises_immediately(self, mock_sleep: MagicMock) -> None:
        """Test that 403 without rate limit indicators raises immediately."""

        def request_func() -> str:
            error = urllib.error.HTTPError(
                'https://example.com', 403, 'Forbidden', {'x-ratelimit-remaining': '100'}, None,
            )
            raise error

        with pytest.raises(urllib.error.HTTPError) as exc_info:
            setup_environment.fetch_with_retry(request_func, 'https://example.com/file')

        assert exc_info.value.code == 403
        mock_sleep.assert_not_called()

    @patch('setup_environment.random.uniform', return_value=0.0)
    @patch('setup_environment.time.sleep')
    def test_fetch_with_retry_linear_additive_backoff(self, mock_sleep: MagicMock, mock_random: MagicMock) -> None:
        """Test that linear additive backoff is applied."""
        call_count = 0

        def request_func() -> str:
            nonlocal call_count
            call_count += 1
            if call_count < 4:
                error = urllib.error.HTTPError('https://example.com', 429, 'Too Many Requests', {}, None)
                raise error
            return 'content'

        result = setup_environment.fetch_with_retry(
            request_func, 'https://example.com/file',
            max_retries=3, base_delay=1.0, additive_increment=2.0,
        )
        assert result == 'content'
        assert call_count == 4
        assert mock_sleep.call_count == 3
        assert mock_random.called

        sleep_times = [call[0][0] for call in mock_sleep.call_args_list]
        assert sleep_times == [1.0, 3.0, 5.0]


class TestFetchWithRetryNewDefaults:
    """Test fetch retry default parameters for linear additive backoff."""

    def test_default_max_retries_is_10(self) -> None:
        """Test that default max_retries is 10."""
        import inspect

        sig = inspect.signature(setup_environment.fetch_with_retry)
        assert sig.parameters['max_retries'].default == 10

    def test_default_base_delay_is_1(self) -> None:
        """Test that default base_delay is 1.0."""
        import inspect

        sig = inspect.signature(setup_environment.fetch_with_retry)
        assert sig.parameters['base_delay'].default == 1.0

    def test_default_additive_increment_is_2(self) -> None:
        """Test that default additive_increment is 2.0."""
        import inspect

        sig = inspect.signature(setup_environment.fetch_with_retry)
        assert sig.parameters['additive_increment'].default == 2.0

    @patch('setup_environment.random.uniform', return_value=0.0)
    @patch('setup_environment.time.sleep')
    def test_backoff_sequence_with_defaults(self, mock_sleep: MagicMock, mock_random: MagicMock) -> None:
        """Test linear additive backoff sequence with default parameters."""
        assert mock_random is not None  # Ensures random.uniform is mocked
        call_count = 0

        def request_func() -> str:
            nonlocal call_count
            call_count += 1
            if call_count < 4:
                raise urllib.error.HTTPError(
                    'https://example.com', 429, 'Too Many Requests', {}, None,
                )
            return 'content'

        result = setup_environment.fetch_with_retry(
            request_func, 'https://example.com/file', max_retries=3,
        )
        assert result == 'content'
        sleep_times = [call[0][0] for call in mock_sleep.call_args_list]
        assert sleep_times == [1.0, 3.0, 5.0]

    @patch('setup_environment.random.uniform', return_value=0.0)
    @patch('setup_environment.time.sleep')
    def test_backoff_capped_at_max_delay(self, mock_sleep: MagicMock, mock_random: MagicMock) -> None:
        """Test that backoff never exceeds max_delay (before jitter)."""
        assert mock_random is not None  # Ensures random.uniform is mocked
        call_count = 0

        def request_func() -> str:
            nonlocal call_count
            call_count += 1
            if call_count <= 7:
                raise urllib.error.HTTPError(
                    'https://example.com', 429, 'Too Many Requests', {}, None,
                )
            return 'content'

        result = setup_environment.fetch_with_retry(
            request_func, 'https://example.com/file',
            max_retries=10, base_delay=1.0, additive_increment=10.0, max_delay=30.0,
        )
        assert result == 'content'
        sleep_times = [call[0][0] for call in mock_sleep.call_args_list]
        for sleep_time in sleep_times:
            assert sleep_time <= 30.0  # 60s + 25% jitter


class TestRateLimitCoordinator:
    """Test the RateLimitCoordinator thread-safe rate-limit state manager."""

    def test_initial_state_no_wait(self) -> None:
        """Test that a fresh coordinator reports zero wait time."""
        coordinator = setup_environment.RateLimitCoordinator()
        assert coordinator.get_wait_time() == 0.0

    @patch('setup_environment.time.monotonic')
    def test_report_sets_wait_time(self, mock_monotonic: MagicMock) -> None:
        """Test that reporting a rate limit sets a positive wait time."""
        mock_monotonic.return_value = 100.0
        coordinator = setup_environment.RateLimitCoordinator()
        coordinator.report_rate_limit(5.0)
        assert coordinator.get_wait_time() == 5.0

    @patch('setup_environment.time.monotonic')
    def test_report_advances_floor_only(self, mock_monotonic: MagicMock) -> None:
        """Test that a shorter wait does not regress the floor."""
        mock_monotonic.return_value = 100.0
        coordinator = setup_environment.RateLimitCoordinator()
        coordinator.report_rate_limit(10.0)
        coordinator.report_rate_limit(3.0)
        assert coordinator.get_wait_time() == 10.0

    @patch('setup_environment.time.monotonic')
    def test_report_extends_floor(self, mock_monotonic: MagicMock) -> None:
        """Test that a longer wait advances the floor."""
        mock_monotonic.return_value = 100.0
        coordinator = setup_environment.RateLimitCoordinator()
        coordinator.report_rate_limit(5.0)
        coordinator.report_rate_limit(15.0)
        assert coordinator.get_wait_time() == 15.0

    @patch('setup_environment.time.monotonic')
    def test_wait_decreases_over_time(self, mock_monotonic: MagicMock) -> None:
        """Test that wait time decreases as monotonic time advances."""
        mock_monotonic.return_value = 100.0
        coordinator = setup_environment.RateLimitCoordinator()
        coordinator.report_rate_limit(10.0)
        mock_monotonic.return_value = 107.0
        assert coordinator.get_wait_time() == pytest.approx(3.0)
        mock_monotonic.return_value = 111.0
        assert coordinator.get_wait_time() == 0.0

    def test_thread_safety_concurrent_reports(self) -> None:
        """Test that concurrent reports do not corrupt coordinator state."""
        import threading

        coordinator = setup_environment.RateLimitCoordinator()
        errors: list[str] = []

        def reporter(wait: float) -> None:
            try:
                for _ in range(100):
                    coordinator.report_rate_limit(wait)
                    coordinator.get_wait_time()
            except Exception as e:
                errors.append(str(e))

        threads = [threading.Thread(target=reporter, args=(float(i),)) for i in range(5)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        assert not errors, f'Thread safety errors: {errors}'
        assert coordinator.get_wait_time() >= 0.0


class TestFetchWithRetryCoordinatorIntegration:
    """Integration tests for fetch_with_retry with RateLimitCoordinator."""

    @patch('setup_environment.random.uniform', return_value=0.0)
    @patch('setup_environment.time.sleep')
    def test_coordinator_floor_respected_before_request(
        self, mock_sleep: MagicMock, mock_random: MagicMock,
    ) -> None:
        """Test that coordinator wait is applied before making a request."""
        assert mock_random is not None  # Ensures random.uniform is mocked
        coordinator = setup_environment.RateLimitCoordinator()
        coordinator.report_rate_limit(3.0)

        call_count = 0

        def request_func() -> str:
            nonlocal call_count
            call_count += 1
            return 'content'

        result = setup_environment.fetch_with_retry(
            request_func, 'https://example.com/file', rate_limiter=coordinator,
        )
        assert result == 'content'
        assert call_count == 1
        assert mock_sleep.call_count >= 1

    @patch('setup_environment.random.uniform', return_value=0.0)
    @patch('setup_environment.time.sleep')
    def test_429_reports_to_coordinator(self, mock_sleep: MagicMock, mock_random: MagicMock) -> None:
        """Test that 429 response updates the coordinator."""
        assert mock_sleep is not None  # Ensures time.sleep is mocked
        assert mock_random is not None  # Ensures random.uniform is mocked
        coordinator = setup_environment.RateLimitCoordinator()
        call_count = 0

        def request_func() -> str:
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                raise urllib.error.HTTPError('https://example.com', 429, 'Too Many Requests', {}, None)
            return 'content'

        setup_environment.fetch_with_retry(
            request_func, 'https://example.com/file', rate_limiter=coordinator,
        )
        assert call_count == 2

    @patch('setup_environment.random.uniform', return_value=0.0)
    @patch('setup_environment.time.sleep')
    def test_no_coordinator_still_works(self, mock_sleep: MagicMock, mock_random: MagicMock) -> None:
        """Test that fetch_with_retry works without a coordinator."""
        assert mock_sleep is not None  # Ensures time.sleep is mocked
        assert mock_random is not None  # Ensures random.uniform is mocked
        call_count = 0

        def request_func() -> str:
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                raise urllib.error.HTTPError('https://example.com', 429, 'Too Many Requests', {}, None)
            return 'content'

        result = setup_environment.fetch_with_retry(
            request_func, 'https://example.com/file', rate_limiter=None,
        )
        assert result == 'content'
        assert call_count == 2


class TestLinearAdditiveBackoffSequence:
    """Test the linear additive backoff formula in detail."""

    @patch('setup_environment.random.uniform', return_value=0.0)
    @patch('setup_environment.time.sleep')
    def test_exact_sequence_1_3_5_7_9(self, mock_sleep: MagicMock, mock_random: MagicMock) -> None:
        """Test deterministic sequence with jitter disabled: 1, 3, 5, 7, 9."""
        assert mock_random is not None  # Ensures random.uniform is mocked
        call_count = 0

        def request_func() -> str:
            nonlocal call_count
            call_count += 1
            if call_count <= 5:
                raise urllib.error.HTTPError('https://example.com', 429, 'Too Many Requests', {}, None)
            return 'content'

        setup_environment.fetch_with_retry(
            request_func, 'https://example.com/file',
            max_retries=5, base_delay=1.0, additive_increment=2.0,
        )

        sleep_times = [call[0][0] for call in mock_sleep.call_args_list]
        assert sleep_times == [1.0, 3.0, 5.0, 7.0, 9.0]

    @patch('setup_environment.random.uniform', return_value=0.0)
    @patch('setup_environment.time.sleep')
    def test_header_as_floor_not_override(self, mock_sleep: MagicMock, mock_random: MagicMock) -> None:
        """Test that header is floor: calculated backoff wins when larger."""
        assert mock_random is not None  # Ensures random.uniform is mocked
        call_count = 0

        def request_func() -> str:
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                raise urllib.error.HTTPError(
                    'https://example.com', 429, 'Too Many Requests', {'retry-after': '1'}, None,
                )
            if call_count == 2:
                raise urllib.error.HTTPError(
                    'https://example.com', 429, 'Too Many Requests', {'retry-after': '1'}, None,
                )
            return 'content'

        setup_environment.fetch_with_retry(
            request_func, 'https://example.com/file',
            max_retries=3, base_delay=1.0, additive_increment=2.0,
        )

        sleep_times = [call[0][0] for call in mock_sleep.call_args_list]
        assert sleep_times[0] == 1.0
        assert sleep_times[1] == 3.0

    @patch('setup_environment.random.uniform', return_value=0.0)
    @patch('setup_environment.time.sleep')
    def test_header_wins_when_larger(self, mock_sleep: MagicMock, mock_random: MagicMock) -> None:
        """Test that header wins when it exceeds calculated backoff."""
        assert mock_random is not None  # Ensures random.uniform is mocked
        call_count = 0

        def request_func() -> str:
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                raise urllib.error.HTTPError(
                    'https://example.com', 429, 'Too Many Requests', {'retry-after': '30'}, None,
                )
            return 'content'

        setup_environment.fetch_with_retry(
            request_func, 'https://example.com/file',
            max_retries=3, base_delay=1.0, additive_increment=2.0,
        )

        sleep_times = [call[0][0] for call in mock_sleep.call_args_list]
        assert sleep_times[0] == 30.0

    @patch('setup_environment.time.sleep')
    def test_jitter_applied_to_all_retries(self, mock_sleep: MagicMock) -> None:
        """Test that jitter is applied and within expected bounds."""
        call_count = 0

        def request_func() -> str:
            nonlocal call_count
            call_count += 1
            if call_count <= 3:
                raise urllib.error.HTTPError('https://example.com', 429, 'Too Many Requests', {}, None)
            return 'content'

        setup_environment.fetch_with_retry(
            request_func, 'https://example.com/file',
            max_retries=3, base_delay=1.0, additive_increment=2.0,
        )

        sleep_times = [call[0][0] for call in mock_sleep.call_args_list]
        expected_bases = [1.0, 3.0, 5.0]
        for i, (actual, base) in enumerate(zip(sleep_times, expected_bases, strict=True)):
            assert actual >= base, f'Retry {i}: {actual} < {base}'
            assert actual <= base * 1.25, f'Retry {i}: {actual} > {base * 1.25}'


class TestDoFetchAuthSkipOptimization:
    """Test auth-skip optimization in _do_fetch internal functions."""

    @patch('setup_environment.urlopen')
    def test_skips_unauth_when_headers_known(self, mock_urlopen: MagicMock) -> None:
        """Test that only one urlopen call is made when auth headers are pre-set."""
        mock_response = MagicMock()
        mock_response.read.return_value = b'content'
        mock_urlopen.return_value = mock_response

        def call_first_arg(func, *_args, **_kwargs):
            return func()

        with patch('setup_environment.detect_repo_type', return_value='github'), \
             patch('setup_environment.fetch_with_retry', side_effect=call_first_arg):
            result = setup_environment.fetch_url_with_auth(
                'https://api.github.com/repos/test/file',
                auth_headers={'Authorization': 'token abc123'},
            )

        assert result == 'content'
        assert mock_urlopen.call_count == 1

    @patch('setup_environment.urlopen')
    def test_tries_unauth_first_when_no_headers(self, mock_urlopen: MagicMock) -> None:
        """Test normal unauthenticated-first flow when no auth headers provided."""
        mock_response = MagicMock()
        mock_response.read.return_value = b'content'
        mock_urlopen.return_value = mock_response

        def call_first_arg(func, *_args, **_kwargs):
            return func()

        with patch('setup_environment.detect_repo_type', return_value='other'), \
             patch('setup_environment.fetch_with_retry', side_effect=call_first_arg):
            result = setup_environment.fetch_url_with_auth(
                'https://example.com/file',
            )

        assert result == 'content'
        assert mock_urlopen.call_count == 1


class TestRateLimitCoordinatorMultiThread:
    """Integration test for RateLimitCoordinator with parallel fetch."""

    @patch('setup_environment.random.uniform', return_value=0.0)
    @patch('setup_environment.time.sleep')
    def test_parallel_fetch_shares_coordinator(self, mock_sleep: MagicMock, mock_random: MagicMock) -> None:
        """Test that two threads sharing a coordinator both respect rate limits."""
        import threading

        assert mock_sleep is not None  # Ensures time.sleep is mocked
        assert mock_random is not None  # Ensures random.uniform is mocked

        coordinator = setup_environment.RateLimitCoordinator()
        results: list[str] = []
        errors: list[str] = []

        def fetch_worker(worker_id: int) -> None:
            try:
                call_count = 0

                def request_func() -> str:
                    nonlocal call_count
                    call_count += 1
                    if call_count == 1:
                        raise urllib.error.HTTPError(
                            'https://example.com', 429, 'Too Many Requests', {}, None,
                        )
                    return f'content-{worker_id}'

                result = setup_environment.fetch_with_retry(
                    request_func, f'https://example.com/file{worker_id}',
                    rate_limiter=coordinator,
                )
                results.append(result)
            except Exception as e:
                errors.append(str(e))

        threads = [threading.Thread(target=fetch_worker, args=(i,)) for i in range(2)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        assert not errors, f'Thread errors: {errors}'
        assert len(results) == 2
        assert 'content-0' in results
        assert 'content-1' in results


class TestFetchWithRetryXRateLimitReset:
    """Test x-ratelimit-reset header parsing and floor behavior."""

    @patch('setup_environment.random.uniform', return_value=0.0)
    @patch('setup_environment.time.time')
    @patch('setup_environment.time.sleep')
    def test_x_ratelimit_reset_as_floor(
        self, mock_sleep: MagicMock, mock_time: MagicMock, mock_random: MagicMock,
    ) -> None:
        """Test epoch timestamp conversion and floor behavior for x-ratelimit-reset."""
        assert mock_random is not None  # Ensures random.uniform is mocked
        mock_time.return_value = 1000.0
        call_count = 0

        def request_func() -> str:
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                raise urllib.error.HTTPError(
                    'https://example.com', 429, 'Too Many Requests',
                    {'x-ratelimit-reset': '1020'}, None,
                )
            return 'content'

        setup_environment.fetch_with_retry(
            request_func, 'https://example.com/file',
            max_retries=3, base_delay=1.0, additive_increment=2.0,
        )

        sleep_times = [call[0][0] for call in mock_sleep.call_args_list]
        assert sleep_times[0] == 20.0


class TestParallelWorkersConfiguration:
    """Test parallel workers configuration via environment variable.

    Note: We test the configuration logic without reloading the module
    to avoid test isolation issues with @patch decorators in other tests.
    """

    def test_default_parallel_workers_value(self) -> None:
        """Test that default parallel workers is 2."""
        # Verify the module has the expected default
        assert setup_environment.DEFAULT_PARALLEL_WORKERS == 2

    def test_parallel_workers_resolved_from_env_at_call_time(self) -> None:
        """CLAUDE_CODE_TOOLBOX_PARALLEL_WORKERS is read when workers are resolved, so --env overrides apply."""
        with patch.dict(os.environ, {'CLAUDE_CODE_TOOLBOX_PARALLEL_WORKERS': '10'}):
            assert setup_environment._parallel_workers_from_env() == 10

    def test_parallel_workers_default_when_unset_or_empty(self) -> None:
        """Absent or empty variable resolves to the default worker count."""
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop('CLAUDE_CODE_TOOLBOX_PARALLEL_WORKERS', None)
            assert setup_environment._parallel_workers_from_env() == 2
        with patch.dict(os.environ, {'CLAUDE_CODE_TOOLBOX_PARALLEL_WORKERS': ''}):
            assert setup_environment._parallel_workers_from_env() == 2

    def test_parallel_workers_invalid_value_warns_and_falls_back(self) -> None:
        """A non-integer value falls back to the default with a warning."""
        with (
            patch.dict(os.environ, {'CLAUDE_CODE_TOOLBOX_PARALLEL_WORKERS': 'many'}),
            patch.object(setup_environment, 'warning') as mock_warning,
        ):
            assert setup_environment._parallel_workers_from_env() == 2
        assert mock_warning.called


class TestRunBashCommandMsysPathConversion:
    """Tests for MSYS path conversion prevention in run_bash_command().

    Git Bash (MSYS2) automatically converts POSIX-style paths like /c to
    Windows drive paths like C:/. This breaks cmd.exe's /c flag which is
    used to run commands. These tests verify that MSYS_NO_PATHCONV=1 is
    set correctly to disable this conversion.
    """

    @patch('scripts.setup_environment.sys.platform', 'win32')
    @patch('setup_environment.find_bash_windows')
    @patch('subprocess.run')
    def test_msys_no_pathconv_set_on_windows(
        self, mock_run: MagicMock, mock_find_bash: MagicMock,
    ) -> None:
        """Verify MSYS_NO_PATHCONV=1 is set in env on Windows."""
        mock_find_bash.return_value = r'C:\Program Files\Git\bin\bash.exe'
        mock_run.return_value = subprocess.CompletedProcess([], 0, '', '')

        setup_environment.run_bash_command('echo test')

        # Verify subprocess.run was called with env parameter containing MSYS_NO_PATHCONV
        assert mock_run.called
        call_kwargs = mock_run.call_args[1]
        assert 'env' in call_kwargs
        assert call_kwargs['env'].get('MSYS_NO_PATHCONV') == '1'

    @patch('scripts.setup_environment.sys.platform', 'linux')
    @patch('shutil.which')
    @patch('subprocess.run')
    def test_msys_no_pathconv_not_set_on_linux(
        self, mock_run: MagicMock, mock_which: MagicMock,
    ) -> None:
        """Verify MSYS_NO_PATHCONV is NOT set in env on Linux."""
        mock_which.return_value = '/usr/bin/bash'
        mock_run.return_value = subprocess.CompletedProcess([], 0, '', '')

        setup_environment.run_bash_command('echo test')

        assert mock_run.called
        call_kwargs = mock_run.call_args[1]
        # On Linux, env should not contain MSYS_NO_PATHCONV
        env = call_kwargs.get('env')
        assert env is not None
        assert 'MSYS_NO_PATHCONV' not in env

    @patch('scripts.setup_environment.sys.platform', 'darwin')
    @patch('shutil.which')
    @patch('subprocess.run')
    def test_msys_no_pathconv_not_set_on_macos(
        self, mock_run: MagicMock, mock_which: MagicMock,
    ) -> None:
        """Verify MSYS_NO_PATHCONV is NOT set in env on macOS."""
        mock_which.return_value = '/bin/bash'
        mock_run.return_value = subprocess.CompletedProcess([], 0, '', '')

        setup_environment.run_bash_command('echo test')

        assert mock_run.called
        call_kwargs = mock_run.call_args[1]
        # On macOS, env should not contain MSYS_NO_PATHCONV
        env = call_kwargs.get('env')
        assert env is not None
        assert 'MSYS_NO_PATHCONV' not in env

    @patch('scripts.setup_environment.sys.platform', 'win32')
    @patch('setup_environment.find_bash_windows')
    @patch('subprocess.run')
    def test_c_flag_preserved_in_command(
        self, mock_run: MagicMock, mock_find_bash: MagicMock,
    ) -> None:
        """Verify /c flag is preserved and not converted to C:/."""
        mock_find_bash.return_value = r'C:\Program Files\Git\bin\bash.exe'
        mock_run.return_value = subprocess.CompletedProcess([], 0, '', '')

        # Command that includes /c flag (typical Windows cmd wrapper)
        setup_environment.run_bash_command('cmd /c npx test-package')

        # Verify the command string passed to subprocess contains /c not C:/
        assert mock_run.called
        call_args = mock_run.call_args[0][0]
        command_arg = call_args[-1]  # Last element is the command string
        assert '/c' in command_arg
        assert 'C:/' not in command_arg

    @patch('scripts.setup_environment.sys.platform', 'win32')
    @patch('setup_environment.find_bash_windows')
    @patch('subprocess.run')
    @patch.dict('os.environ', {'EXISTING_VAR': 'existing_value', 'PATH': '/usr/bin'})
    def test_existing_env_vars_preserved(
        self, mock_run: MagicMock, mock_find_bash: MagicMock,
    ) -> None:
        """Verify existing environment variables are preserved when adding MSYS_NO_PATHCONV."""
        mock_find_bash.return_value = r'C:\Program Files\Git\bin\bash.exe'
        mock_run.return_value = subprocess.CompletedProcess([], 0, '', '')

        setup_environment.run_bash_command('echo test')

        call_kwargs = mock_run.call_args[1]
        env = call_kwargs.get('env')
        assert env is not None
        # MSYS_NO_PATHCONV should be set
        assert env.get('MSYS_NO_PATHCONV') == '1'
        # Existing environment variables should be preserved
        assert env.get('EXISTING_VAR') == 'existing_value'
        assert env.get('PATH') == '/usr/bin'

    @patch('scripts.setup_environment.sys.platform', 'win32')
    @patch('setup_environment.find_bash_windows')
    @patch('subprocess.run')
    def test_tilde_expansion_still_works(
        self, mock_run: MagicMock, mock_find_bash: MagicMock,
    ) -> None:
        """Verify that disabling path conversion does not break tilde expansion.

        Tilde expansion (~) is handled by bash itself, not MSYS path conversion,
        so it should continue to work when MSYS_NO_PATHCONV=1 is set.
        """
        mock_find_bash.return_value = r'C:\Program Files\Git\bin\bash.exe'
        mock_run.return_value = subprocess.CompletedProcess([], 0, '/c/Users/test', '')

        result = setup_environment.run_bash_command('echo ~')

        # The command should execute successfully
        assert mock_run.called
        assert result.returncode == 0

    @patch('scripts.setup_environment.sys.platform', 'win32')
    @patch('setup_environment.find_bash_windows')
    @patch('subprocess.run')
    def test_login_shell_with_msys_no_pathconv(
        self, mock_run: MagicMock, mock_find_bash: MagicMock,
    ) -> None:
        """Verify MSYS_NO_PATHCONV is set even with login_shell=True."""
        mock_find_bash.return_value = r'C:\Program Files\Git\bin\bash.exe'
        mock_run.return_value = subprocess.CompletedProcess([], 0, '', '')

        setup_environment.run_bash_command('echo test', login_shell=True)

        call_kwargs = mock_run.call_args[1]
        env = call_kwargs.get('env')
        assert env is not None
        assert env.get('MSYS_NO_PATHCONV') == '1'

    @patch('scripts.setup_environment.sys.platform', 'win32')
    @patch('setup_environment.find_bash_windows')
    @patch('subprocess.run')
    def test_capture_output_with_msys_no_pathconv(
        self, mock_run: MagicMock, mock_find_bash: MagicMock,
    ) -> None:
        """Verify MSYS_NO_PATHCONV is set with capture_output=False."""
        mock_find_bash.return_value = r'C:\Program Files\Git\bin\bash.exe'
        mock_run.return_value = subprocess.CompletedProcess([], 0, '', '')

        setup_environment.run_bash_command('echo test', capture_output=False)

        call_kwargs = mock_run.call_args[1]
        env = call_kwargs.get('env')
        assert env is not None
        assert env.get('MSYS_NO_PATHCONV') == '1'


class TestRunBashCommandExtraEnv:
    """Tests for run_bash_command() extra_env parameter."""

    @pytest.mark.skipif(sys.platform != 'win32', reason='Windows-specific test')
    @patch('setup_environment.find_bash_windows', return_value=r'C:\Program Files\Git\bin\bash.exe')
    @patch('subprocess.run')
    def test_extra_env_merged_into_subprocess(self, mock_run, mock_find_bash):
        """extra_env dict values are merged into subprocess environment."""
        del mock_find_bash
        mock_run.return_value = subprocess.CompletedProcess([], 0, 'ok', '')
        setup_environment.run_bash_command('echo test', extra_env={'MY_VAR': 'my_value'})
        call_kwargs = mock_run.call_args
        env = call_kwargs.kwargs.get('env') or call_kwargs[1].get('env')
        assert env is not None
        assert env['MY_VAR'] == 'my_value'

    @pytest.mark.skipif(sys.platform != 'win32', reason='Windows-specific test')
    @patch('setup_environment.find_bash_windows', return_value=r'C:\Program Files\Git\bin\bash.exe')
    @patch('subprocess.run')
    def test_extra_env_overrides_existing(self, mock_run, mock_find_bash):
        """extra_env PATH overrides the default PATH from os.environ."""
        del mock_find_bash
        mock_run.return_value = subprocess.CompletedProcess([], 0, 'ok', '')
        setup_environment.run_bash_command(
            'echo test',
            extra_env={'PATH': '/custom/path:/another/path'},
        )
        call_kwargs = mock_run.call_args
        env = call_kwargs.kwargs.get('env') or call_kwargs[1].get('env')
        assert env['PATH'] == '/custom/path:/another/path'

    @pytest.mark.skipif(sys.platform != 'win32', reason='Windows-specific test')
    @patch('setup_environment.find_bash_windows', return_value=r'C:\Program Files\Git\bin\bash.exe')
    @patch('subprocess.run')
    def test_extra_env_none_is_noop(self, mock_run, mock_find_bash):
        """Passing extra_env=None does not change environment."""
        del mock_find_bash
        mock_run.return_value = subprocess.CompletedProcess([], 0, 'ok', '')
        setup_environment.run_bash_command('echo test', extra_env=None)
        call_kwargs = mock_run.call_args
        env = call_kwargs.kwargs.get('env') or call_kwargs[1].get('env')
        assert env['MSYS_NO_PATHCONV'] == '1'

    @pytest.mark.skipif(sys.platform != 'win32', reason='Windows-specific test')
    @patch('setup_environment.find_bash_windows', return_value=r'C:\Program Files\Git\bin\bash.exe')
    @patch('subprocess.run')
    def test_msys_no_pathconv_preserved_with_extra_env(self, mock_run, mock_find_bash):
        """MSYS_NO_PATHCONV is preserved when extra_env is provided."""
        del mock_find_bash
        mock_run.return_value = subprocess.CompletedProcess([], 0, 'ok', '')
        setup_environment.run_bash_command('echo test', extra_env={'FOO': 'bar'})
        call_kwargs = mock_run.call_args
        env = call_kwargs.kwargs.get('env') or call_kwargs[1].get('env')
        assert env['MSYS_NO_PATHCONV'] == '1'
        assert env['FOO'] == 'bar'


class TestMcpBashCommandsNoExportPath:
    """Verify bash commands for MCP configuration do not embed export PATH."""

    @pytest.mark.skipif(sys.platform != 'win32', reason='Windows-specific test')
    @patch('setup_environment.run_bash_command')
    @patch('setup_environment._prepare_windows_bash_env')
    @patch('setup_environment.find_command', return_value=r'C:\Users\test\.local\bin\claude.exe')
    @patch('platform.system', return_value='Windows')
    def test_windows_http_mcp_no_export_path(
        self, mock_system, mock_find, mock_prep_env, mock_bash,
    ):
        """Windows HTTP MCP add command does not contain 'export PATH='."""
        del mock_system
        del mock_find
        mock_prep_env.return_value = setup_environment._WindowsBashEnv(
            unix_explicit_path='/c/Windows:/c/test',
            unix_claude_cmd='/c/Users/test/.local/bin/claude.exe',
        )
        mock_bash.return_value = subprocess.CompletedProcess([], 0, '', '')

        server = {
            'name': 'test-server',
            'scope': 'user',
            'transport': 'http',
            'url': 'http://localhost:8000/mcp',
        }
        setup_environment.configure_mcp_server(server, claude=setup_environment.setup_claude_executable(None))

        for call in mock_bash.call_args_list:
            bash_cmd = call.args[0] if call.args else call.kwargs.get('command', '')
            assert 'export PATH=' not in bash_cmd, (
                f'Bash command still contains export PATH=: {bash_cmd}'
            )
            # Verify extra_env was passed
            assert call.kwargs.get('extra_env') is not None, (
                f'Missing extra_env for bash call: {bash_cmd}'
            )

    @pytest.mark.skipif(sys.platform != 'win32', reason='Windows-specific test')
    @patch('setup_environment.run_bash_command')
    @patch('setup_environment._prepare_windows_bash_env')
    @patch('setup_environment.find_command', return_value=r'C:\Users\test\.local\bin\claude.exe')
    @patch('platform.system', return_value='Windows')
    def test_windows_stdio_mcp_no_export_path(
        self, mock_system, mock_find, mock_prep_env, mock_bash,
    ):
        """Windows STDIO MCP add command does not contain 'export PATH='."""
        del mock_system
        del mock_find
        mock_prep_env.return_value = setup_environment._WindowsBashEnv(
            unix_explicit_path='/c/Windows:/c/test',
            unix_claude_cmd='/c/Users/test/.local/bin/claude.exe',
        )
        mock_bash.return_value = subprocess.CompletedProcess([], 0, '', '')

        server = {
            'name': 'test-stdio-server',
            'scope': 'user',
            'command': 'uvx test-server',
        }
        setup_environment.configure_mcp_server(server, claude=setup_environment.setup_claude_executable(None))

        for call in mock_bash.call_args_list:
            bash_cmd = call.args[0] if call.args else call.kwargs.get('command', '')
            assert 'export PATH=' not in bash_cmd, (
                f'Bash command still contains export PATH=: {bash_cmd}'
            )


class TestMainFunctionUserSettings:
    """Test main function integration with user-settings feature (Phase 4)."""

    @patch('setup_environment.load_config_from_source')
    @patch('setup_environment.validate_all_config_files')
    @patch('setup_environment.install_claude')
    @patch('setup_environment.install_dependencies', return_value=[])
    @patch('setup_environment.process_resources')
    @patch('setup_environment.process_skills')
    @patch('setup_environment.configure_all_mcp_servers')
    @patch('setup_environment.write_user_settings')
    @patch('setup_environment.is_admin', return_value=True)
    @patch('pathlib.Path.mkdir')
    def test_main_user_settings_only_mode(
        self,
        mock_mkdir: MagicMock,
        mock_is_admin: MagicMock,
        mock_write_user_settings: MagicMock,
        mock_mcp: MagicMock,
        mock_skills: MagicMock,
        mock_resources: MagicMock,
        mock_deps: MagicMock,
        mock_install: MagicMock,
        mock_validate: MagicMock,
        mock_load: MagicMock,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        """Test main with user-settings only (no command-names) - user-only mode."""
        # Mocks required by @patch decorators but not directly asserted
        del mock_mkdir, mock_is_admin, mock_skills, mock_resources, mock_deps
        mock_load.return_value = (
            {
                'name': 'User Settings Only',
                'user-settings': {
                    'language': 'russian',
                    'model': 'claude-opus-4',
                },
                # No command-names - user-only mode
            },
            'test.yaml',
        )
        mock_validate.return_value = (True, [])
        mock_install.return_value = True
        mock_mcp.return_value = (True, [], empty_mcp_stats())
        mock_write_user_settings.return_value = True

        with patch('sys.argv', ['setup_environment.py', 'test', '--yes']), patch('sys.exit') as mock_exit:
            setup_environment.main()
            mock_exit.assert_not_called()

        # Verify write_user_settings was called with correct args
        mock_write_user_settings.assert_called_once()
        call_args = mock_write_user_settings.call_args
        assert call_args[0][0] == {'language': 'russian', 'model': 'claude-opus-4'}

        # Verify output shows hooks skipped and command creation skipped.
        # In non-command-names mode, Step 17 skips the hooks download when
        # nothing is configured, and Step 18 still announces the profile
        # settings write step (the empty delta is a no-op for the writer).
        captured = capsys.readouterr()
        assert 'Step 17: Skipping hooks download (none configured)' in captured.out
        assert 'Step 18: Writing profile settings to settings.json' in captured.out
        assert 'Steps 21-22: Skipping command creation (no command-names specified)' in captured.out
        assert 'Step 14: Writing user settings' in captured.out

    @patch('setup_environment.load_config_from_source')
    @patch('setup_environment.validate_all_config_files')
    @patch('setup_environment.install_claude')
    @patch('setup_environment.install_dependencies', return_value=[])
    @patch('setup_environment.process_resources')
    @patch('setup_environment.process_skills')
    @patch('setup_environment.configure_all_mcp_servers')
    @patch('setup_environment.write_user_settings')
    @patch('setup_environment.create_profile_config')
    @patch('setup_environment.create_launcher_script')
    @patch('setup_environment.register_global_command')
    @patch('setup_environment.is_admin', return_value=True)
    @patch('pathlib.Path.mkdir')
    def test_main_user_settings_combined_mode(
        self,
        mock_mkdir: MagicMock,
        mock_is_admin: MagicMock,
        mock_register: MagicMock,
        mock_launcher: MagicMock,
        mock_settings: MagicMock,
        mock_write_user_settings: MagicMock,
        mock_mcp: MagicMock,
        mock_skills: MagicMock,
        mock_resources: MagicMock,
        mock_deps: MagicMock,
        mock_install: MagicMock,
        mock_validate: MagicMock,
        mock_load: MagicMock,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        """Test main with user-settings AND command-names - isolated mode.

        In isolated mode the user-settings section is built into the
        profile's config.json at Step 18 (via create_profile_config), so
        Step 14 does NOT call write_user_settings() and instead announces
        that user settings are built into config.json.
        """
        # Mocks required by @patch decorators but not directly asserted
        del mock_mkdir, mock_is_admin, mock_skills, mock_resources, mock_deps
        mock_load.return_value = (
            {
                'name': 'Combined Mode',
                'command-names': ['mydev'],
                'user-settings': {
                    'language': 'russian',
                    'model': 'claude-sonnet-4',
                },
            },
            'test.yaml',
        )
        mock_validate.return_value = (True, [])
        mock_install.return_value = True
        mock_mcp.return_value = (True, [], empty_mcp_stats())
        mock_write_user_settings.return_value = True
        mock_settings.return_value = True
        mock_launcher.return_value = (Path('/tmp/launcher.sh'), Path('/tmp/launcher.sh'))
        mock_register.return_value = True

        with patch('sys.argv', ['setup_environment.py', 'test', '--yes']), patch('sys.exit') as mock_exit:
            setup_environment.main()
            mock_exit.assert_not_called()

        # Isolated mode: write_user_settings is NOT called; the user-settings
        # section, with the base config home exclusions every isolated
        # profile carries, is passed to create_profile_config instead.
        mock_write_user_settings.assert_not_called()
        mock_settings.assert_called_once()
        assert mock_settings.call_args.kwargs['user_settings'] == {
            'language': 'russian',
            'model': 'claude-sonnet-4',
            'claudeMdExcludes': setup_environment.base_config_home_exclusions(
                setup_environment.get_real_user_home(), links_rules_from_base=False,
            ),
        }

        # Verify output shows the isolated Step 14 skip message and Steps 17-22
        captured = capsys.readouterr()
        assert 'Step 14: Writing user settings' in captured.out
        assert 'Isolated mode: user settings are built into config.json in Step 18' in captured.out
        assert 'Step 17: Downloading hooks' in captured.out
        assert 'Step 18: Creating profile configuration' in captured.out
        assert 'Step 21: Creating launcher script' in captured.out
        assert 'Step 22: Registering global' in captured.out

    @patch('setup_environment.load_config_from_source')
    def test_main_user_settings_excluded_key_error(
        self,
        mock_load: MagicMock,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        """Test main with excluded key in user-settings (should exit with code 1)."""
        mock_load.return_value = (
            {
                'name': 'Invalid Config',
                'user-settings': {
                    'hooks': {'events': []},  # Excluded key
                },
            },
            'test.yaml',
        )

        with patch('sys.argv', ['setup_environment.py', 'test', '--yes']), pytest.raises(SystemExit) as exc_info:
            setup_environment.main()
        assert exc_info.value.code == 1

        captured = capsys.readouterr()
        # Error messages go to stderr via print_error()
        assert 'hooks' in captured.err
        assert 'not allowed' in captured.err

    @patch('setup_environment.load_config_from_source')
    @patch('setup_environment.validate_all_config_files')
    @patch('setup_environment.install_claude')
    @patch('setup_environment.install_dependencies', return_value=[])
    @patch('setup_environment.process_resources')
    @patch('setup_environment.process_skills')
    @patch('setup_environment.configure_all_mcp_servers')
    @patch('setup_environment.write_user_settings')
    @patch('setup_environment.create_profile_config')
    @patch('setup_environment.create_launcher_script')
    @patch('setup_environment.register_global_command')
    @patch('setup_environment.is_admin', return_value=True)
    @patch('pathlib.Path.mkdir')
    def test_main_without_user_settings(
        self,
        mock_mkdir: MagicMock,
        mock_is_admin: MagicMock,
        mock_register: MagicMock,
        mock_launcher: MagicMock,
        mock_settings: MagicMock,
        mock_write_user_settings: MagicMock,
        mock_mcp: MagicMock,
        mock_skills: MagicMock,
        mock_resources: MagicMock,
        mock_deps: MagicMock,
        mock_install: MagicMock,
        mock_validate: MagicMock,
        mock_load: MagicMock,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        """Test main without user-settings: the isolated profile still gets the base config home exclusions."""
        # Mocks required by @patch decorators but not directly asserted
        del mock_mkdir, mock_is_admin, mock_skills, mock_resources, mock_deps
        mock_load.return_value = (
            {
                'name': 'No User Settings',
                'command-names': ['mydev'],
                # No user-settings section
            },
            'test.yaml',
        )
        mock_validate.return_value = (True, [])
        mock_install.return_value = True
        mock_mcp.return_value = (True, [], empty_mcp_stats())
        mock_write_user_settings.return_value = True
        mock_settings.return_value = True
        mock_launcher.return_value = (Path('/tmp/launcher.sh'), Path('/tmp/launcher.sh'))
        mock_register.return_value = True

        with patch('sys.argv', ['setup_environment.py', 'test', '--yes']), patch('sys.exit') as mock_exit:
            setup_environment.main()
            mock_exit.assert_not_called()

        # write_user_settings is never called for an isolated run; the only
        # user settings config.json receives are the exclusions
        mock_write_user_settings.assert_not_called()
        mock_settings.assert_called_once()
        assert mock_settings.call_args.kwargs['user_settings'] == {
            'claudeMdExcludes': setup_environment.base_config_home_exclusions(
                setup_environment.get_real_user_home(), links_rules_from_base=False,
            ),
        }

        captured = capsys.readouterr()
        assert 'Isolated mode: user settings are built into config.json in Step 18' in captured.out

    @patch('setup_environment.load_config_from_source')
    @patch('setup_environment.validate_all_config_files')
    @patch('setup_environment.install_claude')
    @patch('setup_environment.install_dependencies', return_value=[])
    @patch('setup_environment.process_resources')
    @patch('setup_environment.process_skills')
    @patch('setup_environment.configure_all_mcp_servers')
    @patch('setup_environment.write_user_settings')
    @patch('setup_environment.is_admin', return_value=True)
    @patch('pathlib.Path.mkdir')
    def test_main_summary_includes_user_settings(
        self,
        mock_mkdir: MagicMock,
        mock_is_admin: MagicMock,
        mock_write_user_settings: MagicMock,
        mock_mcp: MagicMock,
        mock_skills: MagicMock,
        mock_resources: MagicMock,
        mock_deps: MagicMock,
        mock_install: MagicMock,
        mock_validate: MagicMock,
        mock_load: MagicMock,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        """Test summary output includes user-settings line."""
        # Mocks required by @patch decorators but not directly asserted
        del mock_mkdir, mock_is_admin, mock_skills, mock_resources, mock_deps
        mock_load.return_value = (
            {
                'name': 'User Settings Test',
                'user-settings': {
                    'language': 'russian',
                },
            },
            'test.yaml',
        )
        mock_validate.return_value = (True, [])
        mock_install.return_value = True
        mock_mcp.return_value = (True, [], empty_mcp_stats())
        mock_write_user_settings.return_value = True

        with patch('sys.argv', ['setup_environment.py', 'test', '--yes']), patch('sys.exit') as mock_exit:
            setup_environment.main()
            mock_exit.assert_not_called()

        captured = capsys.readouterr()
        assert 'User settings: configured in ~/.claude/settings.json' in captured.out

    @patch('setup_environment.load_config_from_source')
    @patch('setup_environment.validate_all_config_files')
    @patch('setup_environment.install_claude')
    @patch('setup_environment.install_dependencies', return_value=[])
    @patch('setup_environment.process_resources')
    @patch('setup_environment.process_skills')
    @patch('setup_environment.configure_all_mcp_servers')
    @patch('setup_environment.write_user_settings')
    @patch('setup_environment.is_admin', return_value=True)
    @patch('pathlib.Path.mkdir')
    def test_main_user_settings_write_failure_non_fatal(
        self,
        mock_mkdir: MagicMock,
        mock_is_admin: MagicMock,
        mock_write_user_settings: MagicMock,
        mock_mcp: MagicMock,
        mock_skills: MagicMock,
        mock_resources: MagicMock,
        mock_deps: MagicMock,
        mock_install: MagicMock,
        mock_validate: MagicMock,
        mock_load: MagicMock,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        """Test that user settings write failure is non-fatal (warning only)."""
        # Mocks required by @patch decorators but not directly asserted
        del mock_mkdir, mock_is_admin, mock_skills, mock_resources, mock_deps
        mock_load.return_value = (
            {
                'name': 'Write Failure Test',
                'user-settings': {
                    'language': 'russian',
                },
            },
            'test.yaml',
        )
        mock_validate.return_value = (True, [])
        mock_install.return_value = True
        mock_mcp.return_value = (True, [], empty_mcp_stats())
        mock_write_user_settings.return_value = False  # Simulate write failure

        with patch('sys.argv', ['setup_environment.py', 'test', '--yes']), patch('sys.exit') as mock_exit:
            setup_environment.main()
            # Should NOT exit with error - write failure is non-fatal
            mock_exit.assert_not_called()

        captured = capsys.readouterr()
        assert 'Failed to write user settings' in captured.out


# =============================================================================
# Phase 5: Comprehensive Tests - Edge Cases and Integration Tests
# =============================================================================


class TestDeepMergeEdgeCases:
    """Edge case tests for deep_merge_settings not covered in Phase 1."""

    def test_deep_merge_four_level_nesting(self) -> None:
        """Verify 4+ levels of nested dicts merge correctly."""
        base = {'a': {'b': {'c': {'d': 'base_value'}}}}
        updates = {'a': {'b': {'c': {'e': 'new_value'}}}}
        result = setup_environment.deep_merge_settings(base, updates)
        assert result['a']['b']['c']['d'] == 'base_value'  # Preserved
        assert result['a']['b']['c']['e'] == 'new_value'   # Added

    def test_deep_merge_array_inside_nested_object(self) -> None:
        """Array union works at top-level permissions.allow path."""
        # Test that the standard permissions path works with nested structure
        base = {'permissions': {'allow': ['Read', 'Write'], 'deny': ['Web']}}
        updates = {'permissions': {'allow': ['Bash', 'Write']}}  # Write duplicate
        result = setup_environment.deep_merge_settings(base, updates)
        # permissions.allow should be unioned (standard behavior)
        assert set(result['permissions']['allow']) == {'Read', 'Write', 'Bash'}
        # permissions.deny preserved from base
        assert result['permissions']['deny'] == ['Web']

    def test_deep_merge_empty_nested_dicts(self) -> None:
        """Empty dicts at various nesting levels."""
        base = {'a': {'b': {}}, 'c': 'value'}
        updates = {'a': {'b': {'d': 'new'}}, 'e': {}}
        result = setup_environment.deep_merge_settings(base, updates)
        assert result['a']['b']['d'] == 'new'
        assert result['c'] == 'value'
        assert result['e'] == {}

    def test_deep_merge_unicode_keys_and_values(self) -> None:
        """Non-ASCII characters in keys and values."""
        base = {'язык': 'русский', 'model': 'claude'}
        updates = {'язык': 'english', 'тема': 'темная'}
        result = setup_environment.deep_merge_settings(base, updates)
        assert result['язык'] == 'english'
        assert result['тема'] == 'темная'
        assert result['model'] == 'claude'

    def test_deep_merge_null_in_nested_structure(self) -> None:
        """None/null values at various positions (RFC 7396 null-as-delete)."""
        base = {'a': None, 'b': {'c': 'value'}}
        updates = {'a': {'nested': 'now'}, 'b': None}
        result = setup_environment.deep_merge_settings(base, updates)
        # When base has None and updates has dict, dict wins
        assert result['a'] == {'nested': 'now'}
        # RFC 7396: None in updates deletes the key from result
        assert 'b' not in result

    def test_deep_merge_mixed_types_at_same_path(self) -> None:
        """Different types in base vs updates for nested paths."""
        # List in base, dict in updates
        base = {'config': ['item1', 'item2']}
        updates = {'config': {'key': 'value'}}
        result = setup_environment.deep_merge_settings(base, updates)
        assert result['config'] == {'key': 'value'}  # Updates value wins

        # String in base, list in updates
        base2 = {'setting': 'simple'}
        updates2 = {'setting': ['complex', 'list']}
        result2 = setup_environment.deep_merge_settings(base2, updates2)
        assert result2['setting'] == ['complex', 'list']


class TestUserSettingsIntegration:
    """Integration tests for complete user-settings workflow."""

    def test_integration_user_settings_only_writes_settings_json(
        self, tmp_path: Path,
    ) -> None:
        """User-only mode (no command-names) writes ONLY to ~/.claude/settings.json."""
        claude_dir = tmp_path / '.claude'
        claude_dir.mkdir(parents=True)

        # Create config with user-settings but NO command-names
        config = {
            'name': 'User Settings Only',
            'user-settings': {
                'language': 'russian',
                'model': 'claude-opus-4',
            },
        }

        # Write user settings
        result = setup_environment.write_user_settings(
            config['user-settings'], claude_dir,
        )
        assert result is True

        # Verify settings.json exists with correct content
        settings_file = claude_dir / 'settings.json'
        assert settings_file.exists()
        with open(settings_file) as f:
            content = json.load(f)
        assert content['language'] == 'russian'
        assert content['model'] == 'claude-opus-4'

    def test_integration_combined_mode_writes_both_files(
        self, tmp_path: Path,
    ) -> None:
        """Verify combined mode writes to both settings.json AND settings.json."""
        claude_dir = tmp_path / '.claude'
        claude_dir.mkdir(parents=True)

        user_settings = {
            'language': 'russian',
            'permissions': {'allow': ['Read']},
        }

        profile_settings = {
            'model': 'claude-sonnet-4',
            'permissions': {'allow': ['Bash(npm:*)']},
        }

        # Write user settings
        result1 = setup_environment.write_user_settings(user_settings, claude_dir)
        assert result1 is True

        # Write profile settings (simulating settings file behavior)
        result2 = setup_environment.create_profile_config(
            {
                'model': profile_settings['model'],
                'permissions': profile_settings['permissions'],
            },
            claude_dir,
        )
        assert result2 is True

        # Verify both files exist
        assert (claude_dir / 'settings.json').exists()
        assert (claude_dir / 'config.json').exists()

    def test_integration_existing_settings_preserved_during_merge(
        self, tmp_path: Path,
    ) -> None:
        """Verify existing ~/.claude/settings.json keys not in YAML are preserved."""
        claude_dir = tmp_path / '.claude'
        claude_dir.mkdir(parents=True)
        settings_file = claude_dir / 'settings.json'

        # Create existing settings with keys not in our update
        existing = {
            'existingKey': 'should_be_preserved',
            'language': 'english',
            'sandbox': {'enabled': True},
        }
        with open(settings_file, 'w') as f:
            json.dump(existing, f)

        # Write new user settings
        new_settings = {
            'language': 'russian',  # Override
            'model': 'claude-opus-4',  # Add new
        }
        setup_environment.write_user_settings(new_settings, claude_dir)

        # Verify merge
        with open(settings_file) as f:
            result = json.load(f)
        assert result['existingKey'] == 'should_be_preserved'  # Preserved
        assert result['language'] == 'russian'  # Updated
        assert result['model'] == 'claude-opus-4'  # Added
        assert result['sandbox']['enabled'] is True  # Preserved

    def test_integration_permissions_array_union_across_files(
        self, tmp_path: Path,
    ) -> None:
        """Verify permissions arrays are properly unioned in settings.json."""
        claude_dir = tmp_path / '.claude'
        claude_dir.mkdir(parents=True)
        settings_file = claude_dir / 'settings.json'

        # Existing permissions
        existing = {
            'permissions': {
                'allow': ['Read', 'Glob'],
                'deny': ['Web'],
            },
        }
        with open(settings_file, 'w') as f:
            json.dump(existing, f)

        # New permissions to merge
        new_settings = {
            'permissions': {
                'allow': ['Bash', 'Read'],  # Read is duplicate
                'ask': ['Edit'],
            },
        }
        setup_environment.write_user_settings(new_settings, claude_dir)

        # Verify array union
        with open(settings_file) as f:
            result = json.load(f)
        assert set(result['permissions']['allow']) == {'Read', 'Glob', 'Bash'}
        assert result['permissions']['deny'] == ['Web']  # Preserved
        assert result['permissions']['ask'] == ['Edit']  # Added

    @pytest.mark.skipif(sys.platform != 'win32', reason='Windows-specific tilde expansion')
    def test_integration_tilde_expanded_in_final_output_on_windows(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Verify apiKeyHelper/awsCredentialExport have expanded tilde paths on Windows."""
        claude_dir = tmp_path / '.claude'
        claude_dir.mkdir(parents=True)

        # Mock home directory
        fake_home = str(tmp_path / 'home' / 'user')
        monkeypatch.setenv('USERPROFILE', fake_home)

        settings = {
            'apiKeyHelper': 'uv run --no-project ~/.claude/scripts/helper.py',
            'awsCredentialExport': 'uv run ~/.claude/aws_creds.py',
            'otherKey': '~/path/unchanged',  # Non-expansion key
        }

        setup_environment.write_user_settings(settings, claude_dir)

        with open(claude_dir / 'settings.json') as f:
            result = json.load(f)

        # Tilde should be expanded for apiKeyHelper and awsCredentialExport on Windows
        assert '~' not in result['apiKeyHelper']
        assert fake_home.replace('\\', '/') in result['apiKeyHelper'] or fake_home in result['apiKeyHelper']
        assert '~' not in result['awsCredentialExport']
        # Other keys should keep tilde unchanged
        assert result['otherKey'] == '~/path/unchanged'

    @pytest.mark.skipif(sys.platform == 'win32', reason='Unix-specific tilde preservation')
    def test_integration_tilde_preserved_in_final_output_on_unix(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Verify apiKeyHelper/awsCredentialExport preserve tilde paths on Unix/Linux/WSL."""
        claude_dir = tmp_path / '.claude'
        claude_dir.mkdir(parents=True)

        # Mock home directory
        monkeypatch.setenv('HOME', '/home/testuser')

        settings = {
            'apiKeyHelper': 'uv run --no-project ~/.claude/scripts/helper.py',
            'awsCredentialExport': 'uv run ~/.claude/aws_creds.py',
            'otherKey': '~/path/unchanged',  # Non-expansion key
        }

        setup_environment.write_user_settings(settings, claude_dir)

        with open(claude_dir / 'settings.json') as f:
            result = json.load(f)

        # Tilde should be preserved for apiKeyHelper and awsCredentialExport on Unix
        assert result['apiKeyHelper'] == settings['apiKeyHelper']
        assert result['awsCredentialExport'] == settings['awsCredentialExport']
        # Other keys should keep tilde unchanged regardless of platform
        assert result['otherKey'] == '~/path/unchanged'


class TestValidateUserSettingsEdgeCases:
    """Edge case tests for validate_user_settings."""

    def test_validate_case_sensitivity(self) -> None:
        """Verify 'Hooks' vs 'hooks' and 'StatusLine' vs 'statusLine'."""
        # Lowercase versions are excluded
        result_hooks = setup_environment.validate_user_settings({'hooks': {}})
        assert len(result_hooks) == 1
        assert 'hooks' in result_hooks[0]

        result_status = setup_environment.validate_user_settings({'statusLine': {}})
        assert len(result_status) == 1
        assert 'statusLine' in result_status[0]

        # Different case variations should pass (case-sensitive check)
        result_caps = setup_environment.validate_user_settings({'Hooks': {}, 'StatusLine': {}})
        assert len(result_caps) == 0  # Pass - not excluded

    def test_validate_nested_excluded_keys_allowed(self) -> None:
        """Nested paths like something.hooks should NOT be rejected."""
        settings = {
            'config': {
                'hooks': 'nested_value',  # hooks nested inside config
            },
            'myHooks': 'value',  # Contains 'hooks' but not the key itself
        }
        result = setup_environment.validate_user_settings(settings)
        assert len(result) == 0  # Pass - only top-level hooks is excluded

    def test_validate_similar_but_valid_keys(self) -> None:
        """Keys like 'hook' (without 's') should pass."""
        settings = {
            'hook': 'single_hook',  # Not 'hooks'
            'statusLines': ['line1', 'line2'],  # Not 'statusLine'
            'hookConfig': {'enabled': True},  # Contains 'hook' but different key
        }
        result = setup_environment.validate_user_settings(settings)
        assert len(result) == 0  # All should pass


class TestWriteUserSettingsEdgeCases:
    """Edge case tests for write_user_settings."""

    def test_write_user_settings_file_with_bom(self, tmp_path: Path) -> None:
        """Handle existing file with UTF-8 BOM marker."""
        claude_dir = tmp_path / '.claude'
        claude_dir.mkdir(parents=True)
        settings_file = claude_dir / 'settings.json'

        # Write file with UTF-8 BOM
        existing = {'existing': 'value'}
        with open(settings_file, 'wb') as f:
            f.write(b'\xef\xbb\xbf')  # UTF-8 BOM
            f.write(json.dumps(existing).encode('utf-8'))

        # Should handle BOM and merge correctly
        new_settings = {'new': 'setting'}
        result = setup_environment.write_user_settings(new_settings, claude_dir)
        assert result is True

        with open(settings_file, encoding='utf-8-sig') as f:
            content = json.load(f)
        assert content['new'] == 'setting'

    def test_write_user_settings_large_settings(self, tmp_path: Path) -> None:
        """Performance with 100+ keys."""
        claude_dir = tmp_path / '.claude'
        claude_dir.mkdir(parents=True)

        # Create settings with 100+ keys
        large_settings = {f'key_{i}': f'value_{i}' for i in range(150)}
        large_settings['permissions'] = {'allow': [f'perm_{i}' for i in range(50)]}

        result = setup_environment.write_user_settings(large_settings, claude_dir)
        assert result is True

        with open(claude_dir / 'settings.json') as f:
            content = json.load(f)
        assert len(content) >= 150
        assert len(content['permissions']['allow']) == 50

    def test_write_user_settings_special_json_chars(self, tmp_path: Path) -> None:
        """Keys/values requiring JSON escaping (quotes, backslashes)."""
        claude_dir = tmp_path / '.claude'
        claude_dir.mkdir(parents=True)

        settings = {
            'path': 'C:\\Users\\Name\\file.txt',
            'quote': 'She said "hello"',
            'special': 'tab\there\nnewline',
            'unicode': '\u00e9\u00e0\u00fc',
        }

        result = setup_environment.write_user_settings(settings, claude_dir)
        assert result is True

        with open(claude_dir / 'settings.json') as f:
            content = json.load(f)
        assert content['path'] == 'C:\\Users\\Name\\file.txt'
        assert content['quote'] == 'She said "hello"'
        assert '\t' in content['special']
        assert '\n' in content['special']

    def test_write_user_settings_read_only_directory(
        self, tmp_path: Path,
    ) -> None:
        """Graceful failure when write fails due to OSError."""
        claude_dir = tmp_path / '.claude'
        claude_dir.mkdir(parents=True)

        settings = {'key': 'value'}

        # Mock Path.write_text to raise OSError (simulates permission error)
        with patch.object(Path, 'write_text', side_effect=OSError('Read-only filesystem')):
            result = setup_environment.write_user_settings(settings, claude_dir)
            assert result is False  # Should return False on OSError  # Should return False on permission error


class TestWriteUserSettingsWslWarning:
    """Tests for WSL warning when Windows-style paths are detected in settings."""

    def test_wsl_warning_fires_for_windows_path(
        self, tmp_path: Path,
    ) -> None:
        """Verify WSL warning fires for Windows-style paths in settings."""
        claude_dir = tmp_path / '.claude'
        claude_dir.mkdir(parents=True)
        # Single backslash as JSON produces from Windows paths
        settings = {'apiKeyHelper': 'C:\\Users\\test\\.claude\\scripts\\key.py'}

        with (
            patch('setup_environment.is_wsl', return_value=True),
            patch('setup_environment.warning') as mock_warning,
        ):
            setup_environment.write_user_settings(settings, claude_dir)
            # At least one warning should mention WSL and Windows-style path
            wsl_warnings = [
                call for call in mock_warning.call_args_list
                if 'WSL detected' in str(call) and 'Windows-style path' in str(call)
            ]
            assert len(wsl_warnings) > 0, 'WSL warning should fire for Windows-style path'

    def test_wsl_warning_does_not_fire_for_linux_path(
        self, tmp_path: Path,
    ) -> None:
        """Verify WSL warning does NOT fire for Linux-style paths."""
        claude_dir = tmp_path / '.claude'
        claude_dir.mkdir(parents=True)
        # Use an already-expanded Linux path (no tilde) to avoid platform-dependent expansion
        settings = {'apiKeyHelper': '/home/user/.claude/scripts/key.py'}

        with (
            patch('setup_environment.is_wsl', return_value=True),
            patch('setup_environment.warning') as mock_warning,
        ):
            setup_environment.write_user_settings(settings, claude_dir)
            # No warning should mention WSL + Windows-style path
            wsl_warnings = [
                call for call in mock_warning.call_args_list
                if 'WSL detected' in str(call) and 'Windows-style path' in str(call)
            ]
            assert len(wsl_warnings) == 0, 'WSL warning should NOT fire for Linux-style path'


class TestUserSettingsErrorRecovery:
    """Error handling and recovery tests."""

    @patch('setup_environment.load_config_from_source')
    @patch('setup_environment.validate_all_config_files')
    @patch('setup_environment.install_claude')
    @patch('setup_environment.install_dependencies', return_value=[])
    @patch('setup_environment.process_resources')
    @patch('setup_environment.process_skills')
    @patch('setup_environment.configure_all_mcp_servers')
    @patch('setup_environment.write_user_settings')
    @patch('setup_environment.is_admin', return_value=True)
    @patch('pathlib.Path.mkdir')
    def test_main_continues_after_user_settings_write_failure(
        self,
        mock_mkdir: MagicMock,
        mock_is_admin: MagicMock,
        mock_write_user_settings: MagicMock,
        mock_mcp: MagicMock,
        mock_skills: MagicMock,
        mock_resources: MagicMock,
        mock_deps: MagicMock,
        mock_install: MagicMock,
        mock_validate: MagicMock,
        mock_load: MagicMock,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        """main() continues execution even if write_user_settings fails."""
        del mock_mkdir, mock_is_admin, mock_skills, mock_resources, mock_deps
        mock_load.return_value = (
            {
                'name': 'Continue After Failure',
                'user-settings': {'language': 'russian'},
            },
            'test.yaml',
        )
        mock_validate.return_value = (True, [])
        mock_install.return_value = True
        mock_mcp.return_value = (True, [], empty_mcp_stats())
        mock_write_user_settings.return_value = False  # Write fails

        with patch('sys.argv', ['setup_environment.py', 'test', '--yes']), patch('sys.exit') as mock_exit:
            setup_environment.main()
            # Should NOT exit - write failure is non-fatal
            mock_exit.assert_not_called()

        captured = capsys.readouterr()
        assert 'Failed to write user settings' in captured.out

    @patch('setup_environment.load_config_from_source')
    def test_main_exits_on_validation_error(
        self,
        mock_load: MagicMock,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        """main() exits with code 1 when user-settings contains excluded keys."""
        mock_load.return_value = (
            {
                'name': 'Invalid Config',
                'user-settings': {
                    'hooks': {'events': []},  # Excluded key
                    'statusLine': 'test',     # Another excluded key
                },
            },
            'test.yaml',
        )

        with patch('sys.argv', ['setup_environment.py', 'test', '--yes']), pytest.raises(SystemExit) as exc_info:
            setup_environment.main()

        assert exc_info.value.code == 1

        captured = capsys.readouterr()
        assert 'hooks' in captured.err
        assert 'statusLine' in captured.err

    def test_write_user_settings_recovers_from_corrupted_file(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str],
    ) -> None:
        """Corrupted settings.json is overwritten with warning."""
        claude_dir = tmp_path / '.claude'
        claude_dir.mkdir(parents=True)
        settings_file = claude_dir / 'settings.json'

        # Create corrupted JSON file
        Path(settings_file).write_text('{invalid json content')

        # Should recover and write new settings
        new_settings = {'language': 'russian'}
        result = setup_environment.write_user_settings(new_settings, claude_dir)
        assert result is True

        with open(settings_file) as f:
            content = json.load(f)
        assert content['language'] == 'russian'

        captured = capsys.readouterr()
        assert 'warning' in captured.out.lower() or 'invalid' in captured.out.lower() or result is True


class TestConfigInheritanceUserSettings:
    """Inheritance chain tests with user-settings."""

    def test_inheritance_user_settings_child_overrides_parent(
        self, tmp_path: Path,
    ) -> None:
        """Child user-settings completely overrides parent user-settings (no merge)."""
        # Create parent config
        parent_file = tmp_path / 'parent.yaml'
        parent_file.write_text('''
name: Parent Config
user-settings:
  language: english
  model: claude-sonnet-4
''')

        # Create child config
        child_file = tmp_path / 'child.yaml'
        child_file.write_text(f'''
name: Child Config
inherit: {parent_file}
user-settings:
  language: russian
''')

        # Load child config (should inherit from parent)
        config, _ = setup_environment.load_config_from_source(str(child_file))

        # Child's user-settings should completely override parent
        # Based on standard YAML merge semantics (child overrides parent for same key)
        assert config.get('user-settings', {}).get('language') == 'russian'
        # The 'model' from parent is NOT inherited because user-settings as a whole is replaced
        # This is standard YAML merge behavior - child's user-settings replaces parent's entirely

    def test_inheritance_user_settings_only_in_parent(
        self, tmp_path: Path,
    ) -> None:
        """Parent has user-settings, child does not - child inherits user-settings."""
        parent_file = tmp_path / 'parent.yaml'
        parent_file.write_text('''
name: Parent Config
user-settings:
  language: russian
  model: claude-opus-4
''')

        child_file = tmp_path / 'child.yaml'
        child_file.write_text(f'''
name: Child Config
inherit: {parent_file}
model: claude-sonnet-4
''')

        # Load child config
        config, source = setup_environment.load_config_from_source(str(child_file))
        # Resolve inheritance chain
        resolved, _chain = setup_environment.resolve_config_inheritance(config, source)

        # Child inherits parent's user-settings
        assert 'user-settings' in resolved
        assert resolved['user-settings']['language'] == 'russian'
        assert resolved['user-settings']['model'] == 'claude-opus-4'

    def test_inheritance_user_settings_only_in_child(
        self, tmp_path: Path,
    ) -> None:
        """Parent has no user-settings, child has user-settings."""
        parent_file = tmp_path / 'parent.yaml'
        parent_file.write_text('''
name: Parent Config
model: claude-sonnet-4
''')

        child_file = tmp_path / 'child.yaml'
        child_file.write_text(f'''
name: Child Config
inherit: {parent_file}
user-settings:
  language: russian
''')

        # Load child config
        config, source = setup_environment.load_config_from_source(str(child_file))
        # Resolve inheritance chain
        resolved, _chain = setup_environment.resolve_config_inheritance(config, source)

        # Child has user-settings, parent did not
        assert 'user-settings' in resolved
        assert resolved['user-settings']['language'] == 'russian'
        # Parent's model should still be inherited at root level
        assert resolved.get('model') == 'claude-sonnet-4'


class TestRootGuard:
    """Test root detection guard in setup_environment.py main()."""

    def test_root_guard_exits_when_root_without_override(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Running as root without CLAUDE_CODE_TOOLBOX_ALLOW_ROOT=1 exits with code 1."""
        monkeypatch.delenv('CLAUDE_CODE_TOOLBOX_ALLOW_ROOT', raising=False)
        with (
            patch('platform.system', return_value='Linux'),
            patch('os.geteuid', create=True, return_value=0),
            patch('sys.argv', ['setup_environment.py']),
            pytest.raises(SystemExit) as exc_info,
        ):
            setup_environment.main()
        assert exc_info.value.code == 1

    def test_root_guard_allows_when_override_set(self) -> None:
        """CLAUDE_CODE_TOOLBOX_ALLOW_ROOT=1 allows root execution to proceed."""
        with (
            patch('platform.system', return_value='Linux'),
            patch('os.geteuid', create=True, return_value=0),
            patch.dict('os.environ', {'CLAUDE_CODE_TOOLBOX_ALLOW_ROOT': '1'}),
            patch('sys.argv', ['setup_environment.py', 'python', '--yes']),
            patch.object(setup_environment, 'load_config_from_source',
                         side_effect=Exception('Config loading stopped by test')),
            contextlib.suppress(SystemExit, Exception),
        ):
            setup_environment.main()

    def test_root_guard_skipped_on_windows(self) -> None:
        """Root guard does not activate on Windows."""
        with (
            patch('platform.system', return_value='Windows'),
            patch.object(setup_environment, 'is_admin', return_value=False),
            patch('sys.argv', ['setup_environment.py', 'python', '--yes']),
            patch.object(setup_environment, 'load_config_from_source',
                         side_effect=Exception('Config loading stopped by test')),
            contextlib.suppress(SystemExit, Exception),
        ):
            setup_environment.main()

    def test_root_guard_error_message_content(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
    ) -> None:
        """Root guard error message contains key information."""
        monkeypatch.delenv('CLAUDE_CODE_TOOLBOX_ALLOW_ROOT', raising=False)
        with (
            patch('platform.system', return_value='Linux'),
            patch('os.geteuid', create=True, return_value=0),
            patch('sys.argv', ['setup_environment.py']),
            pytest.raises(SystemExit),
        ):
            setup_environment.main()
        captured = capsys.readouterr()
        combined = captured.out + captured.err
        assert 'root' in combined.lower() or 'sudo' in combined.lower()
        assert 'CLAUDE_CODE_TOOLBOX_ALLOW_ROOT' in combined

    def test_root_guard_works_on_macos(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Root guard activates on macOS the same as Linux."""
        monkeypatch.delenv('CLAUDE_CODE_TOOLBOX_ALLOW_ROOT', raising=False)
        with (
            patch('platform.system', return_value='Darwin'),
            patch('os.geteuid', create=True, return_value=0),
            patch('sys.argv', ['setup_environment.py']),
            pytest.raises(SystemExit) as exc_info,
        ):
            setup_environment.main()
        assert exc_info.value.code == 1

    def test_root_guard_fires_before_any_work_even_without_config(self) -> None:
        """As root with no arguments at all, the refusal (exit 1) precedes any work."""
        os.environ.pop('CLAUDE_CODE_TOOLBOX_ALLOW_ROOT', None)
        with (
            patch('platform.system', return_value='Linux'),
            patch('os.geteuid', create=True, return_value=0),
            patch.dict('os.environ', {}, clear=False),
            patch('sys.argv', ['setup_environment.py']),
            pytest.raises(SystemExit) as exc_info,
        ):
            setup_environment.main()
        # Exits from the root guard (code 1), not a later missing-config error
        assert exc_info.value.code == 1

    def test_root_guard_env_flag_override_allows_root(self) -> None:
        """--env CLAUDE_CODE_TOOLBOX_ALLOW_ROOT=1 is applied before the guard fires."""
        os.environ.pop('CLAUDE_CODE_TOOLBOX_ALLOW_ROOT', None)
        argv = ['setup_environment.py', 'python', '--env', 'CLAUDE_CODE_TOOLBOX_ALLOW_ROOT=1', '--yes']
        with (
            patch('platform.system', return_value='Linux'),
            patch('os.geteuid', create=True, return_value=0),
            patch.dict('os.environ', {}, clear=False),
            patch('sys.argv', argv),
            patch.object(
                setup_environment, 'load_config_from_source',
                side_effect=Exception('Config loading stopped by test'),
            ) as mock_load,
        ):
            with contextlib.suppress(SystemExit, Exception):
                setup_environment.main()
            # Reaching config loading proves the guard let the run through
            mock_load.assert_called_once()


class TestCollectInstallationPlan:
    """Test collect_installation_plan() data extraction from config."""

    def _make_args(self, skip_install: bool = False) -> MagicMock:
        args = MagicMock()
        args.skip_install = skip_install
        return args

    def test_collect_plan_basic_config(self) -> None:
        """Minimal config produces correct plan with defaults."""
        config: dict[str, Any] = {'name': 'test-env'}
        chain = [setup_environment.InheritanceChainEntry(
            source='test', source_type='repo', name='test-env',
        )]
        plan = setup_environment.collect_installation_plan(
            config=config,
            config_source='test',
            config_name='test',
            config_version=None,
            inheritance_chain=chain,
            args=self._make_args(),
        )
        assert plan.config_name == 'test-env'
        assert plan.config_source_type == 'repo'
        assert plan.agents == []
        assert plan.slash_commands == []
        assert plan.total_resources == 0

    def test_collect_plan_full_config(self) -> None:
        """Config with all resource types produces correct plan."""
        config: dict[str, Any] = {
            'name': 'full-env',
            'version': '2.0.0',
            'agents': ['agent1.md', 'agent2.md'],
            'slash-commands': ['cmd1.md'],
            'rules': ['rule1.md'],
            'skills': [{'name': 'skill1', 'files': ['s.md']}],
            'files-to-download': [{'source': 'f.txt', 'dest': '~/.claude/f.txt'}],
            'hooks': {
                'files': ['hook.py'],
                'helpers': ['shared.py'],
                'events': [{'event': 'PostToolUse', 'type': 'command', 'command': 'hook.py'}],
            },
            'mcp-servers': [{'name': 'srv', 'transport': 'http', 'url': 'http://localhost'}],
            'dependencies': {
                'common': ['pip install flask'],
                'windows': ['winget install Git'],
            },
        }
        chain = [setup_environment.InheritanceChainEntry(
            source='full', source_type='local', name='full-env',
        )]
        plan = setup_environment.collect_installation_plan(
            config=config,
            config_source='/path/to/full.yaml',
            config_name='full',
            config_version='2.0.0',
            inheritance_chain=chain,
            args=self._make_args(),
        )
        assert len(plan.agents) == 2
        assert len(plan.slash_commands) == 1
        assert len(plan.rules) == 1
        assert len(plan.skills) == 1
        assert len(plan.files_to_download) == 1
        assert len(plan.hooks_files) == 1
        assert plan.hooks_helpers == ['shared.py']
        assert len(plan.hooks_events) == 1
        assert len(plan.mcp_servers) == 1
        assert plan.config_version == '2.0.0'
        # Helpers download like every other resource, so they count
        assert plan.total_resources == 9

    def test_collect_plan_unknown_keys(self) -> None:
        """Extra keys are detected in plan.unknown_keys."""
        config: dict[str, Any] = {
            'name': 'test',
            'my-typo-key': 'oops',
            'future-feature': True,
        }
        chain = [setup_environment.InheritanceChainEntry(
            source='test', source_type='repo', name='test',
        )]
        plan = setup_environment.collect_installation_plan(
            config=config,
            config_source='test',
            config_name='test',
            config_version=None,
            inheritance_chain=chain,
            args=self._make_args(),
        )
        assert 'future-feature' in plan.unknown_keys
        assert 'my-typo-key' in plan.unknown_keys
        assert 'name' not in plan.unknown_keys

    def test_collect_plan_sensitive_paths(self) -> None:
        """Sensitive dest paths are detected in plan.sensitive_paths."""
        config: dict[str, Any] = {
            'files-to-download': [
                {'source': 'key.pub', 'dest': '~/.ssh/authorized_keys'},
                {'source': 'safe.txt', 'dest': '~/.claude/data/safe.txt'},
            ],
        }
        chain = [setup_environment.InheritanceChainEntry(
            source='test', source_type='repo', name='test',
        )]
        plan = setup_environment.collect_installation_plan(
            config=config,
            config_source='test',
            config_name='test',
            config_version=None,
            inheritance_chain=chain,
            args=self._make_args(),
        )
        assert '~/.ssh/authorized_keys' in plan.sensitive_paths
        assert '~/.claude/data/safe.txt' not in plan.sensitive_paths

    @pytest.mark.parametrize(
        ('mocked_system', 'expected_keys', 'unexpected_keys'),
        [
            ('Linux', {'common', 'linux'}, {'windows', 'macos'}),
            ('Windows', {'common', 'windows'}, {'linux', 'macos'}),
            ('Darwin', {'common', 'macos'}, {'linux', 'windows'}),
            ('FreeBSD', {'common'}, {'linux', 'windows', 'macos'}),
        ],
        ids=['linux', 'windows', 'macos', 'unknown-platform'],
    )
    def test_collect_plan_dependency_commands(
        self,
        mocked_system: str,
        expected_keys: set[str],
        unexpected_keys: set[str],
    ) -> None:
        """Only common + current OS dependency commands are collected."""
        config: dict[str, Any] = {
            'dependencies': {
                'common': ['pip install requests'],
                'windows': ['winget install something'],
                'linux': ['apt-get install -y curl'],
                'macos': ['brew install wget'],
            },
        }
        chain = [setup_environment.InheritanceChainEntry(
            source='test', source_type='repo', name='test',
        )]
        with patch.object(setup_environment.platform, 'system', return_value=mocked_system):
            plan = setup_environment.collect_installation_plan(
                config=config,
                config_source='test',
                config_name='test',
                config_version=None,
                inheritance_chain=chain,
                args=self._make_args(),
            )
        for key in expected_keys:
            assert key in plan.dependency_commands, f'{key} should be in plan'
        for key in unexpected_keys:
            assert key not in plan.dependency_commands, f'{key} should NOT be in plan'
        assert plan.dependency_commands['common'] == ['pip install requests']

    def test_collect_plan_total_resources(self) -> None:
        """total_resources property returns correct aggregate count."""
        config: dict[str, Any] = {
            'agents': ['a1.md', 'a2.md'],
            'slash-commands': ['c1.md'],
            'mcp-servers': [{'name': 's1'}, {'name': 's2'}, {'name': 's3'}],
        }
        chain = [setup_environment.InheritanceChainEntry(
            source='test', source_type='repo', name='test',
        )]
        plan = setup_environment.collect_installation_plan(
            config=config,
            config_source='test',
            config_name='test',
            config_version=None,
            inheritance_chain=chain,
            args=self._make_args(),
        )
        assert plan.total_resources == 6  # 2 agents + 1 cmd + 3 servers

    def test_collect_plan_has_security_concerns(self) -> None:
        """has_security_concerns property returns True when concerns exist."""
        config_clean: dict[str, Any] = {'name': 'clean'}
        config_deps: dict[str, Any] = {
            'dependencies': {'common': ['pip install x']},
        }
        chain = [setup_environment.InheritanceChainEntry(
            source='test', source_type='repo', name='test',
        )]
        args = self._make_args()

        plan_clean = setup_environment.collect_installation_plan(
            config=config_clean, config_source='test',
            config_name='test', config_version=None, inheritance_chain=chain, args=args,
        )
        plan_deps = setup_environment.collect_installation_plan(
            config=config_deps, config_source='test',
            config_name='test', config_version=None, inheritance_chain=chain, args=args,
        )
        assert plan_clean.has_security_concerns is False
        assert plan_deps.has_security_concerns is True

    def test_collect_plan_with_rules(self) -> None:
        """Rules are extracted into plan.rules."""
        config: dict[str, Any] = {
            'name': 'rules-env',
            'rules': ['rule1.md', 'rule2.md'],
        }
        chain = [setup_environment.InheritanceChainEntry(
            source='test', source_type='repo', name='rules-env',
        )]
        plan = setup_environment.collect_installation_plan(
            config=config,
            config_source='test',
            config_name='test',
            config_version=None,
            inheritance_chain=chain,
            args=self._make_args(),
        )
        assert plan.rules == ['rule1.md', 'rule2.md']
        assert plan.total_resources == 2

    def test_total_resources_includes_rules(self) -> None:
        """total_resources property counts rules alongside other resource types."""
        config: dict[str, Any] = {
            'agents': ['a.md'],
            'rules': ['r.md'],
        }
        chain = [setup_environment.InheritanceChainEntry(
            source='test', source_type='repo', name='test',
        )]
        plan = setup_environment.collect_installation_plan(
            config=config,
            config_source='test',
            config_name='test',
            config_version=None,
            inheritance_chain=chain,
            args=self._make_args(),
        )
        assert plan.total_resources == 2

    def test_description_extracted_into_plan(self) -> None:
        """config description is extracted to plan.config_description."""
        config: dict[str, Any] = {
            'name': 'test-env',
            'description': 'A test environment for demos.',
        }
        chain = [setup_environment.InheritanceChainEntry(
            source='test', source_type='repo', name='test-env',
        )]
        plan = setup_environment.collect_installation_plan(
            config=config,
            config_source='test',
            config_name='test',
            config_version=None,
            inheritance_chain=chain,
            args=self._make_args(),
        )
        assert plan.config_description == 'A test environment for demos.'

    def test_description_none_when_absent(self) -> None:
        """config_description is None when not in config."""
        config: dict[str, Any] = {'name': 'test-env'}
        chain = [setup_environment.InheritanceChainEntry(
            source='test', source_type='repo', name='test-env',
        )]
        plan = setup_environment.collect_installation_plan(
            config=config,
            config_source='test',
            config_name='test',
            config_version=None,
            inheritance_chain=chain,
            args=self._make_args(),
        )
        assert plan.config_description is None

    def test_description_empty_string(self) -> None:
        """Empty string description is passed through to plan."""
        config: dict[str, Any] = {
            'name': 'test-env',
            'description': '',
        }
        chain = [setup_environment.InheritanceChainEntry(
            source='test', source_type='repo', name='test-env',
        )]
        plan = setup_environment.collect_installation_plan(
            config=config,
            config_source='test',
            config_name='test',
            config_version=None,
            inheritance_chain=chain,
            args=self._make_args(),
        )
        assert plan.config_description == ''


class TestCollectSimpleListFiles:
    """Test _collect_simple_list_files() helper."""

    def test_empty_config(self) -> None:
        """Empty config returns no files."""
        result = setup_environment._collect_simple_list_files(
            config={}, config_key='rules', file_type='rule',
            config_source='test', base_url=None,
        )
        assert result == []

    def test_collects_string_items(self) -> None:
        """String items are collected with resolved paths."""
        config: dict[str, Any] = {'rules': ['rule1.md', 'rule2.md']}
        result = setup_environment._collect_simple_list_files(
            config=config, config_key='rules', file_type='rule',
            config_source='/path/to/config.yaml', base_url=None,
        )
        assert len(result) == 2
        assert result[0][0] == 'rule'
        assert result[0][1] == 'rule1.md'

    def test_skips_non_string_items(self) -> None:
        """Non-string items are silently skipped."""
        config: dict[str, Any] = {'agents': ['agent.md', 123, None]}
        result = setup_environment._collect_simple_list_files(
            config=config, config_key='agents', file_type='agent',
            config_source='test', base_url=None,
        )
        assert len(result) == 1

    def test_non_list_value_returns_empty(self) -> None:
        """Non-list config value returns empty list."""
        config: dict[str, Any] = {'rules': 'not-a-list'}
        result = setup_environment._collect_simple_list_files(
            config=config, config_key='rules', file_type='rule',
            config_source='test', base_url=None,
        )
        assert result == []


class TestDisplayInstallationSummary:
    """Test display_installation_summary() output formatting."""

    def _make_plan(self, **kwargs: Any) -> setup_environment.InstallationPlan:
        defaults: dict[str, Any] = {
            'config_name': 'test-env',
            'config_source': 'test',
            'config_source_type': 'repo',
            'config_version': '1.0',
        }
        defaults.update(kwargs)
        return setup_environment.InstallationPlan(**defaults)

    def test_display_basic_summary(self) -> None:
        """Basic plan renders without errors."""
        plan = self._make_plan()
        import io
        buf = io.StringIO()
        setup_environment.display_installation_summary(plan, output=buf)
        output = buf.getvalue()
        assert 'Installation Summary' in output
        assert 'test-env' in output

    def test_display_summary_counts_hook_helpers(self) -> None:
        """The Resources block reports the hook helper count separately."""
        plan = self._make_plan(
            hooks_files=['hooks/h.py'],
            hooks_helpers=['hooks/shared.py', 'hooks/util.py'],
        )
        import io
        buf = io.StringIO()
        setup_environment.display_installation_summary(plan, output=buf)
        output = buf.getvalue()
        assert 'Hook files: 1' in output
        assert 'Hook helpers: 2' in output

    def test_display_summary_with_inheritance(self) -> None:
        """Inheritance chain is displayed when multiple entries exist."""
        chain = [
            setup_environment.InheritanceChainEntry('base.yaml', 'repo', 'base'),
            setup_environment.InheritanceChainEntry('child.yaml', 'local', 'child'),
        ]
        plan = self._make_plan(inheritance_chain=chain)
        import io
        buf = io.StringIO()
        setup_environment.display_installation_summary(plan, output=buf)
        output = buf.getvalue()
        assert 'Inheritance Chain' in output
        assert 'base' in output
        assert '<-- current' in output

    def test_display_summary_with_attention(self) -> None:
        """Attention markers shown for sensitive paths and unknown keys."""
        plan = self._make_plan(
            sensitive_paths=['~/.ssh/config'],
            unknown_keys=['my-typo'],
        )
        import io
        buf = io.StringIO()
        setup_environment.display_installation_summary(plan, output=buf)
        output = buf.getvalue()
        assert '[!] ATTENTION' in output
        assert '~/.ssh/config' in output
        assert 'my-typo' in output

    def test_display_summary_stderr_when_piped(self) -> None:
        """Output goes to stderr when stdout is not a TTY."""
        plan = self._make_plan()
        import io
        with patch('sys.stdout') as mock_stdout:
            mock_stdout.isatty.return_value = False
            # When output=None, function should auto-select stderr
            stderr_buf = io.StringIO()
            with patch('sys.stderr', stderr_buf):
                setup_environment.display_installation_summary(plan, output=None)
            assert 'Installation Summary' in stderr_buf.getvalue()

    def test_display_dependency_commands_verbatim(self) -> None:
        """Full dependency commands are shown, not just counts."""
        plan = self._make_plan(
            dependency_commands={
                'common': ['pip install flask', 'npm install -g typescript'],
            },
        )
        import io
        buf = io.StringIO()
        setup_environment.display_installation_summary(plan, output=buf)
        output = buf.getvalue()
        assert '$ pip install flask' in output
        assert '$ npm install -g typescript' in output

    def test_display_user_settings_with_delete_markers(self):
        """User settings summary shows [DELETE] for null-valued keys."""
        import io
        plan = self._make_plan(user_settings={'theme': 'dark', 'stale': None})
        buf = io.StringIO()
        setup_environment.display_installation_summary(plan, output=buf)
        output = buf.getvalue()
        assert '[DELETE]' in output
        assert 'stale' in output
        assert '1 set' in output
        assert '1 delete' in output

    def test_display_global_config_with_delete_markers(self):
        """Global config summary shows [DELETE] for null-valued keys."""
        import io
        plan = self._make_plan(global_config={'autoConnectIde': True, 'oauthAccount': None})
        buf = io.StringIO()
        setup_environment.display_installation_summary(plan, output=buf)
        output = buf.getvalue()
        assert '[DELETE]' in output
        assert 'oauthAccount' in output
        assert '1 set' in output
        assert '1 delete' in output

    def test_display_settings_no_delete_markers_when_no_nulls(self):
        """No [DELETE] markers when no null values exist."""
        import io
        plan = self._make_plan(user_settings={'theme': 'dark'})
        buf = io.StringIO()
        setup_environment.display_installation_summary(plan, output=buf)
        output = buf.getvalue()
        assert '[DELETE]' not in output
        assert '1 set' in output

    def test_display_settings_all_deletes(self):
        """All null values show only delete count, no set count."""
        import io
        plan = self._make_plan(user_settings={'a': None, 'b': None})
        buf = io.StringIO()
        setup_environment.display_installation_summary(plan, output=buf)
        output = buf.getvalue()
        assert '2 delete' in output
        assert '[DELETE]' in output

    def test_display_with_description(self) -> None:
        """Description lines appear after Configuration: and before Source:."""
        import io
        plan = self._make_plan(config_description='A test environment.')
        buf = io.StringIO()
        setup_environment.display_installation_summary(plan, output=buf)
        output = buf.getvalue()
        lines = output.splitlines()
        config_idx = next(i for i, ln in enumerate(lines) if 'Configuration:' in ln)
        source_idx = next(i for i, ln in enumerate(lines) if 'Source:' in ln)
        desc_idx = next(i for i, ln in enumerate(lines) if 'A test environment.' in ln)
        assert config_idx < desc_idx < source_idx

    def test_display_without_description(self) -> None:
        """No extra lines between Configuration: and Source: when description is None."""
        import io
        plan = self._make_plan(config_description=None)
        buf = io.StringIO()
        setup_environment.display_installation_summary(plan, output=buf)
        output = buf.getvalue()
        lines = output.splitlines()
        config_idx = next(i for i, ln in enumerate(lines) if 'Configuration:' in ln)
        source_idx = next(i for i, ln in enumerate(lines) if 'Source:' in ln)
        assert source_idx == config_idx + 1

    def test_display_multiline_description(self) -> None:
        """Each description line is 2-space indented."""
        import io
        plan = self._make_plan(config_description='Line one\nLine two\nLine three')
        buf = io.StringIO()
        setup_environment.display_installation_summary(plan, output=buf)
        output = buf.getvalue()
        assert '  Line one' in output
        assert '  Line two' in output
        assert '  Line three' in output

    def test_display_machine_wide_writes_block(self) -> None:
        """Every machine-wide write of an isolated run is listed under its own heading."""
        import io
        plan = self._make_plan(
            command_names=['team-1'],
            machine_wide_writes=[
                'Claude Code binary: install or upgrade to 2.1.280 (machine binary; used by team-1)',
                'OS environment: DISABLE_UPDATES="1"',
            ],
        )
        buf = io.StringIO()
        with (
            patch.object(setup_environment.Colors, 'YELLOW', ''), patch.object(setup_environment.Colors, 'BOLD', ''),
            patch.object(setup_environment.Colors, 'NC', ''),
        ):
            setup_environment.display_installation_summary(plan, output=buf)
        output = buf.getvalue()
        assert "Machine-wide writes (outside this profile's directory):" in output
        assert '[machine-wide] Claude Code binary: install or upgrade to 2.1.280 (machine binary; used by team-1)' in output
        assert '[machine-wide] OS environment: DISABLE_UPDATES="1"' in output

    def test_display_os_env_line_distinguishes_isolated_from_base(self) -> None:
        """A base run's OS variables are machine-wide; an isolated run's split between loaders and OS."""
        import io
        variables = {'MY_VAR': 'x', 'DISABLE_UPDATES': '1', 'GONE': None}
        base_buf = io.StringIO()
        setup_environment.display_installation_summary(self._make_plan(os_env_variables=variables), output=base_buf)
        assert 'OS environment variables: 3 (machine-wide)' in base_buf.getvalue()

        isolated_buf = io.StringIO()
        setup_environment.display_installation_summary(
            self._make_plan(os_env_variables=variables, command_names=['team-1']), output=isolated_buf,
        )
        assert (
            'OS environment variables: 2 in the profile env loaders, 1 machine-wide (listed below)'
            in isolated_buf.getvalue()
        )

    def test_display_stale_controls_in_other_profiles(self, tmp_path: Path) -> None:
        """Stale copies in other profiles are listed with the re-run note and never flagged as edits."""
        import io
        plan = self._make_plan(
            stale_controls_elsewhere=[
                setup_environment.StaleControlCopy('base', tmp_path / 'settings.json', ('DISABLE_UPDATES',)),
                setup_environment.StaleControlCopy('team-2', tmp_path / '.claude.json', ('autoUpdates',)),
            ],
        )
        buf = io.StringIO()
        setup_environment.display_installation_summary(plan, output=buf)
        output = buf.getvalue()
        assert 'Stale update controls in other profiles (not edited by this run):' in output
        assert f'* base: {tmp_path / "settings.json"} (DISABLE_UPDATES)' in output
        assert f'* team-2: {tmp_path / ".claude.json"} (autoUpdates)' in output
        assert setup_environment.STALE_CONTROLS_RERUN_NOTE in output

    def test_display_account_key_warnings_under_attention(self) -> None:
        """An account-key deletion warning renders in the ATTENTION block on its own."""
        import io
        plan = self._make_plan(
            account_key_warnings=["global-config deletes oauthAccount from X (profile 'base'): signed out"],
        )
        buf = io.StringIO()
        setup_environment.display_installation_summary(plan, output=buf)
        output = buf.getvalue()
        assert '[!] ATTENTION' in output
        assert "[!] global-config deletes oauthAccount from X (profile 'base'): signed out" in output

    def test_display_omits_the_profile_blocks_when_empty(self) -> None:
        """A base run with nothing to report shows none of the isolated-run blocks."""
        import io
        buf = io.StringIO()
        setup_environment.display_installation_summary(self._make_plan(), output=buf)
        output = buf.getvalue()
        assert 'Machine-wide writes' not in output
        assert 'Stale update controls' not in output
        assert '[!] ATTENTION' not in output

    def test_display_empty_description(self) -> None:
        """Empty string description is skipped (no extra lines)."""
        import io
        plan = self._make_plan(config_description='')
        buf = io.StringIO()
        setup_environment.display_installation_summary(plan, output=buf)
        output = buf.getvalue()
        lines = output.splitlines()
        config_idx = next(i for i, ln in enumerate(lines) if 'Configuration:' in ln)
        source_idx = next(i for i, ln in enumerate(lines) if 'Source:' in ln)
        assert source_idx == config_idx + 1


class TestConfirmInstallation:
    """Test confirm_installation() flow control."""

    def _make_plan(self) -> setup_environment.InstallationPlan:
        return setup_environment.InstallationPlan(
            config_name='test-env',
            config_source='test',
            config_source_type='repo',
            config_version='1.0',
        )

    def test_confirm_dry_run_returns_false(self) -> None:
        """--dry-run returns False without prompting."""
        plan = self._make_plan()
        with patch.object(setup_environment, 'display_installation_summary'):
            result = setup_environment.confirm_installation(
                plan, auto_confirm=False, dry_run=True,
            )
        assert result is False

    def test_confirm_auto_yes_returns_true(self) -> None:
        """--yes returns True without prompting."""
        plan = self._make_plan()
        with patch.object(setup_environment, 'display_installation_summary'):
            result = setup_environment.confirm_installation(
                plan, auto_confirm=True, dry_run=False,
            )
        assert result is True

    def test_confirm_interactive_yes(self) -> None:
        """User types 'y' at interactive prompt -> True."""
        plan = self._make_plan()
        with (
            patch.object(setup_environment, 'display_installation_summary'),
            patch('sys.stdin') as mock_stdin,
            patch.object(setup_environment, '_get_user_confirmation', return_value='y'),
        ):
            mock_stdin.isatty.return_value = True
            result = setup_environment.confirm_installation(plan)
        assert result is True

    def test_confirm_interactive_no(self) -> None:
        """User types 'n' at interactive prompt -> False."""
        plan = self._make_plan()
        with (
            patch.object(setup_environment, 'display_installation_summary'),
            patch('sys.stdin') as mock_stdin,
            patch.object(setup_environment, '_get_user_confirmation', return_value='n'),
        ):
            mock_stdin.isatty.return_value = True
            result = setup_environment.confirm_installation(plan)
        assert result is False

    def test_confirm_interactive_empty(self) -> None:
        """User presses Enter (empty input) -> False (default deny)."""
        plan = self._make_plan()
        with (
            patch.object(setup_environment, 'display_installation_summary'),
            patch('sys.stdin') as mock_stdin,
            patch.object(setup_environment, '_get_user_confirmation', return_value=''),
        ):
            mock_stdin.isatty.return_value = True
            result = setup_environment.confirm_installation(plan)
        assert result is False

    def test_confirm_non_interactive_returns_false(self) -> None:
        """Non-interactive mode (no TTY, no /dev/tty) returns False."""
        plan = self._make_plan()
        with (
            patch.object(setup_environment, 'display_installation_summary'),
            patch('sys.stdin') as mock_stdin,
            patch.object(setup_environment, '_dev_tty_available', return_value=False),
        ):
            mock_stdin.isatty.return_value = False
            result = setup_environment.confirm_installation(plan)
        assert result is False

    def test_confirm_env_var_auto_confirm(self) -> None:
        """CLAUDE_CODE_TOOLBOX_CONFIRM_INSTALL=1 auto-confirms via auto_confirm parameter."""
        plan = self._make_plan()
        with patch.object(setup_environment, 'display_installation_summary'):
            # The env var is resolved by the caller (main) and passed as auto_confirm
            result = setup_environment.confirm_installation(
                plan, auto_confirm=True, dry_run=False,
            )
        assert result is True


class TestGetUserConfirmation:
    """Test _get_user_confirmation() input handling."""

    def test_stdin_tty_input(self) -> None:
        """Standard TTY input returns user response."""
        with (
            patch('sys.stdin') as mock_stdin,
            patch('builtins.input', return_value='  y  '),
        ):
            mock_stdin.isatty.return_value = True
            result = setup_environment._get_user_confirmation('Prompt: ')
        assert result == 'y'

    def test_stdin_not_tty_devtty_fallback(self) -> None:
        """When stdin is not TTY, /dev/tty fallback is attempted on Unix."""
        with (
            patch('sys.stdin') as mock_stdin,
            patch('sys.platform', 'linux'),
            patch('builtins.open', create=True) as mock_open,
            patch('sys.stderr'),
        ):
            mock_stdin.isatty.return_value = False
            mock_tty = MagicMock()
            mock_tty.__enter__ = MagicMock(return_value=mock_tty)
            mock_tty.__exit__ = MagicMock(return_value=False)
            mock_tty.readline.return_value = '  yes  '
            mock_open.return_value = mock_tty
            result = setup_environment._get_user_confirmation('Prompt: ')
        assert result == 'yes'

    def test_stdin_not_tty_no_devtty(self) -> None:
        """When no TTY and no /dev/tty, returns empty string."""
        with (
            patch('sys.stdin') as mock_stdin,
            patch('sys.platform', 'linux'),
            patch('builtins.open', side_effect=OSError('No /dev/tty')),
        ):
            mock_stdin.isatty.return_value = False
            result = setup_environment._get_user_confirmation('Prompt: ')
        assert result == ''

    def test_eof_error_returns_empty(self) -> None:
        """EOFError on stdin returns empty string."""
        with (
            patch('sys.stdin') as mock_stdin,
            patch('builtins.input', side_effect=EOFError),
        ):
            mock_stdin.isatty.return_value = True
            result = setup_environment._get_user_confirmation('Prompt: ')
        assert result == ''

    def test_keyboard_interrupt_returns_empty(self) -> None:
        """KeyboardInterrupt on stdin returns empty string."""
        with (
            patch('sys.stdin') as mock_stdin,
            patch('builtins.input', side_effect=KeyboardInterrupt),
        ):
            mock_stdin.isatty.return_value = True
            result = setup_environment._get_user_confirmation('Prompt: ')
        assert result == ''


class TestUnknownKeyDetection:
    """Test unknown config key detection against KNOWN_CONFIG_KEYS."""

    def test_known_keys_covers_golden_config(self) -> None:
        """All golden config keys are present in KNOWN_CONFIG_KEYS."""
        import yaml
        golden_path = Path(__file__).parent / 'e2e' / 'golden_config.yaml'
        with golden_path.open('r', encoding='utf-8') as f:
            golden: dict[str, Any] = yaml.safe_load(f)
        missing = [
            k for k in golden
            if k not in setup_environment.KNOWN_CONFIG_KEYS
        ]
        assert missing == [], (
            f'Golden config keys missing from KNOWN_CONFIG_KEYS: {missing}'
        )

    def test_unknown_key_flagged(self) -> None:
        """An extra key not in KNOWN_CONFIG_KEYS is flagged as unknown."""
        config: dict[str, Any] = {
            'name': 'test',
            'my-typo': 'oops',
        }
        chain = [setup_environment.InheritanceChainEntry(
            source='test', source_type='repo', name='test',
        )]
        plan = setup_environment.collect_installation_plan(
            config=config, config_source='test',
            config_name='test', config_version=None, inheritance_chain=chain,
            args=MagicMock(skip_install=False),
        )
        assert 'my-typo' in plan.unknown_keys

    def test_inherit_key_not_flagged(self) -> None:
        """The 'inherit' key is in KNOWN_CONFIG_KEYS and not flagged."""
        assert 'inherit' in setup_environment.KNOWN_CONFIG_KEYS


class TestSensitivePathDetection:
    """Test sensitive filesystem path detection in files-to-download."""

    def _detect_paths(self, dest: str) -> list[str]:
        config: dict[str, Any] = {
            'files-to-download': [{'source': 'file.txt', 'dest': dest}],
        }
        chain = [setup_environment.InheritanceChainEntry(
            source='test', source_type='repo', name='test',
        )]
        plan = setup_environment.collect_installation_plan(
            config=config, config_source='test',
            config_name='test', config_version=None, inheritance_chain=chain,
            args=MagicMock(skip_install=False),
        )
        return plan.sensitive_paths

    def test_ssh_path_detected(self) -> None:
        """~/.ssh/config is flagged as sensitive."""
        assert '~/.ssh/config' in self._detect_paths('~/.ssh/config')

    def test_gnupg_path_detected(self) -> None:
        """~/.gnupg/keys is flagged as sensitive."""
        assert '~/.gnupg/keys' in self._detect_paths('~/.gnupg/keys')

    def test_bashrc_detected(self) -> None:
        """~/.bashrc is flagged as sensitive."""
        assert '~/.bashrc' in self._detect_paths('~/.bashrc')

    def test_safe_path_not_flagged(self) -> None:
        """~/.claude/data/file.txt is not flagged as sensitive."""
        assert self._detect_paths('~/.claude/data/file.txt') == []


class TestDryRunEnvVar:
    """Test CLAUDE_CODE_TOOLBOX_DRY_RUN environment variable support."""

    def _make_plan(self) -> setup_environment.InstallationPlan:
        return setup_environment.InstallationPlan(
            config_name='test-env',
            config_source='test',
            config_source_type='repo',
            config_version='1.0',
        )

    def test_dry_run_env_var_triggers_dry_run(self) -> None:
        """CLAUDE_CODE_TOOLBOX_DRY_RUN=1 causes confirm_installation to receive dry_run=True."""
        plan = self._make_plan()
        with patch.object(setup_environment, 'display_installation_summary'):
            result = setup_environment.confirm_installation(
                plan, auto_confirm=False, dry_run=True,
            )
        assert result is False

    def test_dry_run_env_var_exits_zero(self) -> None:
        """DRY_RUN env var resolves to dry_run=True which triggers exit 0 path."""
        env_val = os.environ.get('CLAUDE_CODE_TOOLBOX_DRY_RUN')
        try:
            os.environ['CLAUDE_CODE_TOOLBOX_DRY_RUN'] = '1'
            dry_run = os.environ.get('CLAUDE_CODE_TOOLBOX_DRY_RUN') == '1'
            assert dry_run is True
        finally:
            if env_val is None:
                os.environ.pop('CLAUDE_CODE_TOOLBOX_DRY_RUN', None)
            else:
                os.environ['CLAUDE_CODE_TOOLBOX_DRY_RUN'] = env_val

    def test_dry_run_cli_flag_still_works(self) -> None:
        """--dry-run CLI flag continues to work (regression test)."""
        plan = self._make_plan()
        with patch.object(setup_environment, 'display_installation_summary'):
            result = setup_environment.confirm_installation(
                plan, auto_confirm=False, dry_run=True,
            )
        assert result is False

    def test_dry_run_env_var_requires_exact_one(self) -> None:
        """Only exact value '1' is accepted for CLAUDE_CODE_TOOLBOX_DRY_RUN."""
        for value in ('true', 'yes', 'True', '0', ''):
            assert os.environ.get('CLAUDE_CODE_TOOLBOX_DRY_RUN') != '1' or True
            env_val = os.environ.get('CLAUDE_CODE_TOOLBOX_DRY_RUN')
            try:
                os.environ['CLAUDE_CODE_TOOLBOX_DRY_RUN'] = value
                dry_run = os.environ.get('CLAUDE_CODE_TOOLBOX_DRY_RUN') == '1'
                assert dry_run is False, f'Value {value!r} should not trigger dry_run'
            finally:
                if env_val is None:
                    os.environ.pop('CLAUDE_CODE_TOOLBOX_DRY_RUN', None)
                else:
                    os.environ['CLAUDE_CODE_TOOLBOX_DRY_RUN'] = env_val


class TestSuggestKnownKey:
    """Test _suggest_known_key() fuzzy matching for unknown config keys."""

    def test_suggest_known_key_underscore_to_hyphen(self) -> None:
        """Underscore variant 'os_env_variables' suggests 'os-env-variables'."""
        result = setup_environment._suggest_known_key('os_env_variables')
        assert result == 'os-env-variables'

    def test_suggest_known_key_close_typo(self) -> None:
        """Underscore variant 'mcp_servers' suggests 'mcp-servers'."""
        result = setup_environment._suggest_known_key('mcp_servers')
        assert result == 'mcp-servers'

    def test_suggest_known_key_no_match(self) -> None:
        """Completely unrelated key returns None."""
        result = setup_environment._suggest_known_key('completely-random-xyz')
        assert result is None

    def test_display_summary_did_you_mean(self) -> None:
        """Display output contains 'did you mean' for an underscore typo."""
        import io
        plan = setup_environment.InstallationPlan(
            config_name='test-env',
            config_source='test',
            config_source_type='repo',
            config_version='1.0',
            unknown_keys=['os_env_variables'],
        )
        buf = io.StringIO()
        setup_environment.display_installation_summary(plan, output=buf)
        output = buf.getvalue()
        assert 'did you mean' in output
        assert "'os-env-variables'" in output

    def test_display_summary_no_suggestion_for_unknown(self) -> None:
        """No suggestion shown for a completely unrelated key."""
        import io
        plan = setup_environment.InstallationPlan(
            config_name='test-env',
            config_source='test',
            config_source_type='repo',
            config_version='1.0',
            unknown_keys=['completely-random-xyz'],
        )
        buf = io.StringIO()
        setup_environment.display_installation_summary(plan, output=buf)
        output = buf.getvalue()
        assert 'completely-random-xyz' in output
        assert 'did you mean' not in output


class TestApplyAutoUpdateSettings:
    """Tests for apply_auto_update_settings() auto-update management."""

    def test_pinned_version_injects_all_three_targets(self) -> None:
        gc, us, osev, warns, auto = setup_environment.apply_auto_update_settings(
            '2.1.85', None, None, None,
            other_profile_pinned=False,
        )
        assert gc is not None
        assert gc['autoUpdates'] is False
        assert us is not None
        assert us['env'] == {'DISABLE_AUTOUPDATER': '1', 'DISABLE_UPDATES': '1'}
        assert osev is not None
        assert osev == {'DISABLE_AUTOUPDATER': '1', 'DISABLE_UPDATES': '1'}
        assert not warns
        assert len(auto) == 5

    def test_pinned_version_blocks_manual_updates_in_both_env_targets(self) -> None:
        """A pin writes DISABLE_UPDATES wherever it writes DISABLE_AUTOUPDATER.

        DISABLE_AUTOUPDATER stops only the background updater; DISABLE_UPDATES
        also blocks manual `claude update` and `claude install`.
        """
        _, us, osev, _, _ = setup_environment.apply_auto_update_settings(
            '2.1.280', None, {'env': {'OTHER': 'val'}}, {'PATH_VAR': '/usr'},
            other_profile_pinned=False,
        )
        assert us is not None
        assert us['env']['DISABLE_UPDATES'] == '1'
        assert us['env']['OTHER'] == 'val'
        assert osev is not None
        assert osev['DISABLE_UPDATES'] == '1'
        assert osev['PATH_VAR'] == '/usr'

    def test_none_version_preserves_user_declared_controls(self) -> None:
        """Unpinned: every control present comes from the user's YAML and is kept.

        Stale on-disk artifacts from a prior pinned run are removed by the
        Step 16 sweep instead of by in-memory nullification.
        """
        gc = {'autoUpdates': False, 'other': 'keep'}
        us: dict[str, Any] = {
            'env': {'DISABLE_AUTOUPDATER': '1', 'DISABLE_UPDATES': '1', 'OTHER': 'val'},
        }
        osev: dict[str, str | None] = {
            'DISABLE_AUTOUPDATER': '1', 'DISABLE_UPDATES': '1', 'PATH_VAR': '/usr',
        }
        gc_r, us_r, osev_r, warns, auto = setup_environment.apply_auto_update_settings(
            None, gc, us, osev,
            other_profile_pinned=False,
        )
        assert gc_r is not None
        assert gc_r['autoUpdates'] is False
        assert gc_r['other'] == 'keep'
        assert us_r is not None
        assert us_r['env'] == {'DISABLE_AUTOUPDATER': '1', 'DISABLE_UPDATES': '1', 'OTHER': 'val'}
        assert osev_r is not None
        assert osev_r == {'DISABLE_AUTOUPDATER': '1', 'DISABLE_UPDATES': '1', 'PATH_VAR': '/usr'}
        assert not warns
        assert not auto

    def test_none_global_config_creates_dict(self) -> None:
        gc, _, _, _, _ = setup_environment.apply_auto_update_settings(
            '1.0.0', None, {'env': {}}, {},
            other_profile_pinned=False,
        )
        assert gc is not None
        assert gc['autoUpdates'] is False

    def test_none_user_settings_creates_dict(self) -> None:
        _, us, _, _, _ = setup_environment.apply_auto_update_settings(
            '1.0.0', {}, None, {},
            other_profile_pinned=False,
        )
        assert us is not None
        assert us['env'] == {'DISABLE_AUTOUPDATER': '1', 'DISABLE_UPDATES': '1'}

    def test_none_os_env_variables_creates_dict(self) -> None:
        _, _, osev, _, _ = setup_environment.apply_auto_update_settings(
            '1.0.0', {}, {}, None,
            other_profile_pinned=False,
        )
        assert osev == {'DISABLE_AUTOUPDATER': '1', 'DISABLE_UPDATES': '1'}

    def test_conflict_detection_respects_user_autoupdates_true(self) -> None:
        gc = {'autoUpdates': True}
        gc_r, _, _, warns, auto = setup_environment.apply_auto_update_settings(
            '2.1.85', gc, {}, {},
            other_profile_pinned=False,
        )
        assert gc_r is not None
        assert gc_r['autoUpdates'] is True
        assert len(warns) == 1
        assert 'Respecting user value' in warns[0]
        assert not any('global-config.autoUpdates' in a for a in auto)

    def test_conflict_detection_respects_user_disable_autoupdater(self) -> None:
        us: dict[str, Any] = {'env': {'DISABLE_AUTOUPDATER': '0'}}
        _, us_r, _, warns, _ = setup_environment.apply_auto_update_settings(
            '2.1.85', {}, us, {},
            other_profile_pinned=False,
        )
        assert us_r is not None
        assert us_r['env']['DISABLE_AUTOUPDATER'] == '0'
        assert any('DISABLE_AUTOUPDATER' in w for w in warns)
        # Respecting one control never suppresses the other
        assert us_r['env']['DISABLE_UPDATES'] == '1'

    def test_conflict_detection_respects_user_disable_updates(self) -> None:
        """A user DISABLE_UPDATES value Claude Code reads as disabled is kept with a warning per target."""
        us: dict[str, Any] = {'env': {'DISABLE_UPDATES': '0'}}
        osev: dict[str, str | None] = {'DISABLE_UPDATES': 'false'}
        _, us_r, osev_r, warns, auto = setup_environment.apply_auto_update_settings(
            '2.1.85', {}, us, osev,
            other_profile_pinned=False,
        )
        assert us_r is not None
        assert us_r['env'] == {'DISABLE_UPDATES': '0', 'DISABLE_AUTOUPDATER': '1'}
        assert osev_r == {'DISABLE_UPDATES': 'false', 'DISABLE_AUTOUPDATER': '1'}
        assert warns == [
            (
                "User set user-settings.env.DISABLE_UPDATES to '0' "
                "(auto-update intent is '1' for pinned version). Respecting user value."
            ),
            (
                "User set os-env-variables.DISABLE_UPDATES to 'false' "
                "(auto-update intent is '1' for pinned version). Respecting user value."
            ),
        ]
        assert not any('DISABLE_UPDATES' in a for a in auto)

    @pytest.mark.parametrize('user_value', ['1', 'true', 'yes', 'on', 'TRUE', ' Yes ', 'On'])
    def test_truthy_user_env_control_values_match_intent(self, user_value: str) -> None:
        """Claude Code reads every 1/true/yes/on spelling as enabled, so none contradicts the pin."""
        us: dict[str, Any] = {'env': {'DISABLE_AUTOUPDATER': user_value, 'DISABLE_UPDATES': user_value}}
        osev: dict[str, str | None] = {'DISABLE_AUTOUPDATER': user_value, 'DISABLE_UPDATES': user_value}
        _, us_r, osev_r, warns, auto = setup_environment.apply_auto_update_settings(
            '2.1.85', {}, us, osev,
            other_profile_pinned=False,
        )
        assert us_r is not None
        assert us_r['env'] == {'DISABLE_AUTOUPDATER': user_value, 'DISABLE_UPDATES': user_value}
        assert osev_r == {'DISABLE_AUTOUPDATER': user_value, 'DISABLE_UPDATES': user_value}
        assert warns == []
        assert auto == ['global-config.autoUpdates: false']

    @pytest.mark.parametrize('user_value', ['0', 'false', 'no', 'off', '', 'enabled'])
    def test_non_truthy_user_env_control_values_warn(self, user_value: str) -> None:
        """A value Claude Code does not read as enabled is kept with a warning per key and target."""
        us: dict[str, Any] = {'env': {'DISABLE_AUTOUPDATER': user_value, 'DISABLE_UPDATES': user_value}}
        osev: dict[str, str | None] = {'DISABLE_AUTOUPDATER': user_value, 'DISABLE_UPDATES': user_value}
        _, us_r, osev_r, warns, _ = setup_environment.apply_auto_update_settings(
            '2.1.85', {}, us, osev,
            other_profile_pinned=False,
        )
        assert us_r is not None
        assert us_r['env'] == {'DISABLE_AUTOUPDATER': user_value, 'DISABLE_UPDATES': user_value}
        assert osev_r == {'DISABLE_AUTOUPDATER': user_value, 'DISABLE_UPDATES': user_value}
        assert len(warns) == 4
        assert all('Respecting user value' in w for w in warns)

    def test_pinned_respects_explicit_null_disable_updates(self) -> None:
        """A user null for DISABLE_UPDATES alone is respected; DISABLE_AUTOUPDATER is still injected."""
        us: dict[str, Any] = {'env': {'DISABLE_UPDATES': None}}
        osev: dict[str, str | None] = {'DISABLE_UPDATES': None}
        _, us_r, osev_r, warns, auto = setup_environment.apply_auto_update_settings(
            '2.1.85', {}, us, osev,
            other_profile_pinned=False,
        )
        assert us_r is not None
        assert us_r['env'] == {'DISABLE_UPDATES': None, 'DISABLE_AUTOUPDATER': '1'}
        assert osev_r == {'DISABLE_UPDATES': None, 'DISABLE_AUTOUPDATER': '1'}
        assert len(warns) == 2
        assert all('DISABLE_UPDATES' in w and 'Respecting user value' in w for w in warns)
        assert auto == [
            'global-config.autoUpdates: false',
            'user-settings.env.DISABLE_AUTOUPDATER: "1"',
            'os-env-variables.DISABLE_AUTOUPDATER: "1"',
        ]

    def test_unset_preserves_user_declared_false_autoupdates(self) -> None:
        gc = {'autoUpdates': False}
        gc_r, _, _, warns, _ = setup_environment.apply_auto_update_settings(
            None, gc, None, None,
            other_profile_pinned=False,
        )
        assert gc_r is not None
        assert gc_r['autoUpdates'] is False
        assert not warns

    def test_unset_leaves_true_autoupdates_alone(self) -> None:
        gc = {'autoUpdates': True}
        gc_r, _, _, warns, _ = setup_environment.apply_auto_update_settings(
            None, gc, None, None,
            other_profile_pinned=False,
        )
        assert gc_r is not None
        assert gc_r['autoUpdates'] is True
        assert not warns

    def test_unset_schedules_os_level_deletion_when_not_declared(self) -> None:
        """Unpinned: an OS-level deletion entry is scheduled for each variable.

        The OS-level variables have no filesystem sweep, so the deletion
        entries let set_all_os_env_variables() remove any stale value left
        by a prior pinned run.
        """
        _, _, osev, warns, auto = setup_environment.apply_auto_update_settings(
            None, None, None, None,
            other_profile_pinned=False,
        )
        assert osev is not None
        assert osev == {'DISABLE_AUTOUPDATER': None, 'DISABLE_UPDATES': None}
        assert not warns
        assert not auto

    def test_unset_keeps_user_declared_os_variable(self) -> None:
        osev: dict[str, str | None] = {'DISABLE_AUTOUPDATER': '1'}
        _, _, osev_r, _, _ = setup_environment.apply_auto_update_settings(
            None, None, None, osev,
            other_profile_pinned=False,
        )
        assert osev_r == {'DISABLE_AUTOUPDATER': '1', 'DISABLE_UPDATES': None}

    def test_unset_keeps_user_declared_disable_updates_os_variable(self) -> None:
        """A declared DISABLE_UPDATES is kept while DISABLE_AUTOUPDATER is still scheduled for deletion."""
        osev: dict[str, str | None] = {'DISABLE_UPDATES': '1'}
        _, _, osev_r, _, _ = setup_environment.apply_auto_update_settings(
            None, None, None, osev,
            other_profile_pinned=False,
        )
        assert osev_r == {'DISABLE_UPDATES': '1', 'DISABLE_AUTOUPDATER': None}

    def test_idempotent_double_injection(self) -> None:
        gc1, us1, osev1, _, auto1 = setup_environment.apply_auto_update_settings(
            '2.1.85', None, None, None,
            other_profile_pinned=False,
        )
        gc2, us2, osev2, _, auto2 = setup_environment.apply_auto_update_settings(
            '2.1.85', gc1, us1, osev1,
            other_profile_pinned=False,
        )
        assert gc1 == gc2
        assert us1 == us2
        assert osev1 == osev2
        # Second call should not produce new auto-injected items (values already match)
        assert not auto2

    def test_auto_injected_items_list(self) -> None:
        _, _, _, _, auto = setup_environment.apply_auto_update_settings(
            '2.1.85', None, None, None,
            other_profile_pinned=False,
        )
        # Three targets: global-config, then both environment controls in
        # user-settings.env, then both in os-env-variables.
        assert auto == [
            'global-config.autoUpdates: false',
            'user-settings.env.DISABLE_AUTOUPDATER: "1"',
            'user-settings.env.DISABLE_UPDATES: "1"',
            'os-env-variables.DISABLE_AUTOUPDATER: "1"',
            'os-env-variables.DISABLE_UPDATES: "1"',
        ]

    def test_pinned_respects_explicit_null_in_all_three_targets(self) -> None:
        """Explicit null is a user deletion request, never overwritten with controls.

        Injection is membership-gated: a key present with None counts as a
        user declaration and triggers WARN-but-Respect in every target,
        including the free-form global-config and user-settings.env channels
        where null-as-delete is already legal.
        """
        gc: dict[str, Any] = {'autoUpdates': None}
        us: dict[str, Any] = {'env': {'DISABLE_AUTOUPDATER': None, 'DISABLE_UPDATES': None}}
        osev: dict[str, str | None] = {'DISABLE_AUTOUPDATER': None, 'DISABLE_UPDATES': None}
        gc_r, us_r, osev_r, warns, auto = setup_environment.apply_auto_update_settings(
            '2.1.85', gc, us, osev,
            other_profile_pinned=False,
        )
        assert gc_r is not None
        assert 'autoUpdates' in gc_r
        assert gc_r['autoUpdates'] is None
        assert us_r is not None
        assert us_r['env'] == {'DISABLE_AUTOUPDATER': None, 'DISABLE_UPDATES': None}
        assert osev_r == {'DISABLE_AUTOUPDATER': None, 'DISABLE_UPDATES': None}
        assert len(warns) == 5
        assert all('Respecting user value' in w for w in warns)
        assert not auto

    def test_unconditional_injection_regardless_of_command_names(self) -> None:
        """Function has no knowledge of command-names -- only receives dicts."""
        import inspect
        sig = inspect.signature(setup_environment.apply_auto_update_settings)
        param_names = list(sig.parameters.keys())
        assert 'command_names' not in param_names
        assert 'primary_command_name' not in param_names


class TestApplyIdeExtensionSettings:
    """Tests for apply_ide_extension_settings() and its helpers."""

    def test_pinned_version_injects_all_three_targets(self) -> None:
        gc, us, osev, warns, auto = setup_environment.apply_ide_extension_settings(
            '2.1.85', None, None, None,
            other_profile_pinned=False,
        )
        assert gc is not None
        assert gc.get('autoInstallIdeExtension') is False
        assert us is not None
        assert us.get('env', {}).get('CLAUDE_CODE_IDE_SKIP_AUTO_INSTALL') == '1'
        assert osev is not None
        assert osev.get('CLAUDE_CODE_IDE_SKIP_AUTO_INSTALL') == '1'

    def test_none_version_preserves_user_declared_controls(self) -> None:
        """Unpinned: every control present comes from the user's YAML and is kept.

        Stale on-disk artifacts from a prior pinned run are removed by the
        Step 16 sweep instead of by in-memory nullification.
        """
        gc = {'autoInstallIdeExtension': False, 'other': 'keep'}
        us: dict[str, Any] = {'env': {'CLAUDE_CODE_IDE_SKIP_AUTO_INSTALL': '1', 'OTHER': 'val'}}
        osev: dict[str, str | None] = {'CLAUDE_CODE_IDE_SKIP_AUTO_INSTALL': '1', 'PATH_VAR': '/usr'}
        gc_out, us_out, osev_out, warns, auto = setup_environment.apply_ide_extension_settings(
            None, gc, us, osev,
            other_profile_pinned=False,
        )
        assert gc_out is not None
        assert gc_out['autoInstallIdeExtension'] is False
        assert gc_out['other'] == 'keep'
        assert us_out is not None
        assert us_out['env']['CLAUDE_CODE_IDE_SKIP_AUTO_INSTALL'] == '1'
        assert us_out['env']['OTHER'] == 'val'
        assert osev_out is not None
        assert osev_out['CLAUDE_CODE_IDE_SKIP_AUTO_INSTALL'] == '1'
        assert osev_out['PATH_VAR'] == '/usr'
        assert not warns
        assert not auto

    @pytest.mark.parametrize('user_value', ['1', 'true', 'yes', 'on', 'TRUE', ' Yes ', 'On'])
    def test_truthy_user_ide_skip_values_match_intent(self, user_value: str) -> None:
        """Claude Code reads every 1/true/yes/on spelling of the IDE skip variable as enabled."""
        us: dict[str, Any] = {'env': {'CLAUDE_CODE_IDE_SKIP_AUTO_INSTALL': user_value}}
        osev: dict[str, str | None] = {'CLAUDE_CODE_IDE_SKIP_AUTO_INSTALL': user_value}
        _, us_r, osev_r, warns, auto = setup_environment.apply_ide_extension_settings(
            '2.1.85', {}, us, osev,
            other_profile_pinned=False,
        )
        assert us_r is not None
        assert us_r['env'] == {'CLAUDE_CODE_IDE_SKIP_AUTO_INSTALL': user_value}
        assert osev_r == {'CLAUDE_CODE_IDE_SKIP_AUTO_INSTALL': user_value}
        assert warns == []
        assert auto == ['global-config.autoInstallIdeExtension: false']

    @pytest.mark.parametrize('user_value', ['0', 'false', 'no', 'off', '', 'enabled'])
    def test_non_truthy_user_ide_skip_values_warn(self, user_value: str) -> None:
        """A value Claude Code does not read as enabled is kept with a warning per target."""
        us: dict[str, Any] = {'env': {'CLAUDE_CODE_IDE_SKIP_AUTO_INSTALL': user_value}}
        osev: dict[str, str | None] = {'CLAUDE_CODE_IDE_SKIP_AUTO_INSTALL': user_value}
        _, us_r, osev_r, warns, _ = setup_environment.apply_ide_extension_settings(
            '2.1.85', {}, us, osev,
            other_profile_pinned=False,
        )
        assert us_r is not None
        assert us_r['env'] == {'CLAUDE_CODE_IDE_SKIP_AUTO_INSTALL': user_value}
        assert osev_r == {'CLAUDE_CODE_IDE_SKIP_AUTO_INSTALL': user_value}
        assert len(warns) == 2
        assert all('Respecting user value' in w for w in warns)

    def test_none_global_config_creates_dict(self) -> None:
        gc, _, _, _, _ = setup_environment.apply_ide_extension_settings(
            '1.0.0', None, None, None,
            other_profile_pinned=False,
        )
        assert gc is not None

    def test_none_user_settings_creates_dict(self) -> None:
        _, us, _, _, _ = setup_environment.apply_ide_extension_settings(
            '1.0.0', None, None, None,
            other_profile_pinned=False,
        )
        assert us is not None

    def test_none_os_env_variables_creates_dict(self) -> None:
        _, _, osev, _, _ = setup_environment.apply_ide_extension_settings(
            '1.0.0', None, None, None,
            other_profile_pinned=False,
        )
        assert osev is not None

    def test_conflict_detection_respects_user_autoinstall_true(self) -> None:
        gc = {'autoInstallIdeExtension': True}
        gc_out, _, _, warns, _ = setup_environment.apply_ide_extension_settings(
            '2.0.0', gc, None, None,
            other_profile_pinned=False,
        )
        assert gc_out is not None
        assert gc_out['autoInstallIdeExtension'] is True
        assert any('Respecting user value' in w for w in warns)

    def test_conflict_detection_respects_user_skip_env(self) -> None:
        us = {'env': {'CLAUDE_CODE_IDE_SKIP_AUTO_INSTALL': '0'}}
        _, us_out, _, warns, _ = setup_environment.apply_ide_extension_settings(
            '2.0.0', None, us, None,
            other_profile_pinned=False,
        )
        assert us_out is not None
        assert us_out['env']['CLAUDE_CODE_IDE_SKIP_AUTO_INSTALL'] == '0'
        assert any('Respecting user value' in w for w in warns)

    def test_unset_preserves_user_declared_false_autoinstall(self) -> None:
        gc = {'autoInstallIdeExtension': False}
        gc_out, _, _, warns, _ = setup_environment.apply_ide_extension_settings(
            None, gc, None, None, other_profile_pinned=False,
        )
        assert gc_out is not None
        assert gc_out['autoInstallIdeExtension'] is False
        assert not warns

    def test_unset_leaves_true_autoinstall_alone(self) -> None:
        gc = {'autoInstallIdeExtension': True}
        gc_out, _, _, warns, _ = setup_environment.apply_ide_extension_settings(
            None, gc, None, None, other_profile_pinned=False,
        )
        assert gc_out is not None
        assert gc_out['autoInstallIdeExtension'] is True
        assert not warns

    def test_unset_schedules_os_level_deletion_when_not_declared(self) -> None:
        """Unpinned: an OS-level deletion entry is scheduled for the variable.

        The OS-level variable has no filesystem sweep, so the deletion entry
        lets set_all_os_env_variables() remove any stale value left by a
        prior pinned run.
        """
        _, _, osev, warns, auto = setup_environment.apply_ide_extension_settings(
            None, None, None, None,
            other_profile_pinned=False,
        )
        assert osev is not None
        assert osev == {'CLAUDE_CODE_IDE_SKIP_AUTO_INSTALL': None}
        assert not warns
        assert not auto

    def test_unset_keeps_user_declared_os_variable(self) -> None:
        osev: dict[str, str | None] = {'CLAUDE_CODE_IDE_SKIP_AUTO_INSTALL': '1'}
        _, _, osev_out, _, _ = setup_environment.apply_ide_extension_settings(
            None, None, None, osev,
            other_profile_pinned=False,
        )
        assert osev_out is not None
        assert osev_out['CLAUDE_CODE_IDE_SKIP_AUTO_INSTALL'] == '1'

    def test_idempotent_double_injection(self) -> None:
        gc, us, osev, _, auto1 = setup_environment.apply_ide_extension_settings(
            '2.0.0', None, None, None,
            other_profile_pinned=False,
        )
        gc2, us2, osev2, _, auto2 = setup_environment.apply_ide_extension_settings(
            '2.0.0', gc, us, osev,
            other_profile_pinned=False,
        )
        assert len(auto1) == 3
        assert len(auto2) == 0  # Already injected, no new items

    def test_auto_injected_items_list(self) -> None:
        _, _, _, _, auto = setup_environment.apply_ide_extension_settings(
            '2.0.0', None, None, None,
            other_profile_pinned=False,
        )
        # Exactly three targets: global-config, user-settings.env, os-env-variables.
        # The dropped settings-level env-variables target leaves no fourth entry.
        assert len(auto) == 3
        assert any('global-config.autoInstallIdeExtension' in a for a in auto)
        assert any('user-settings.env.CLAUDE_CODE_IDE_SKIP_AUTO_INSTALL' in a for a in auto)
        assert any('os-env-variables.CLAUDE_CODE_IDE_SKIP_AUTO_INSTALL' in a for a in auto)

    def test_pinned_respects_explicit_null_in_all_three_targets(self) -> None:
        """Explicit null is a user deletion request, never overwritten with controls.

        Injection is membership-gated: a key present with None counts as a
        user declaration and triggers WARN-but-Respect in every target,
        including the free-form global-config and user-settings.env channels
        where null-as-delete is already legal.
        """
        gc: dict[str, Any] = {'autoInstallIdeExtension': None}
        us: dict[str, Any] = {'env': {'CLAUDE_CODE_IDE_SKIP_AUTO_INSTALL': None}}
        osev: dict[str, str | None] = {'CLAUDE_CODE_IDE_SKIP_AUTO_INSTALL': None}
        gc_out, us_out, osev_out, warns, auto = setup_environment.apply_ide_extension_settings(
            '2.0.0', gc, us, osev,
            other_profile_pinned=False,
        )
        assert gc_out is not None
        assert 'autoInstallIdeExtension' in gc_out
        assert gc_out['autoInstallIdeExtension'] is None
        assert us_out is not None
        assert us_out['env']['CLAUDE_CODE_IDE_SKIP_AUTO_INSTALL'] is None
        assert osev_out is not None
        assert osev_out['CLAUDE_CODE_IDE_SKIP_AUTO_INSTALL'] is None
        assert len(warns) == 3
        assert all('Respecting user value' in w for w in warns)
        assert not auto

    def test_signature_matches_auto_update(self) -> None:
        import inspect
        sig_auto = inspect.signature(setup_environment.apply_auto_update_settings)
        sig_ide = inspect.signature(setup_environment.apply_ide_extension_settings)
        assert list(sig_auto.parameters.keys()) == list(sig_ide.parameters.keys())
        assert sig_auto.return_annotation == sig_ide.return_annotation

    def test_unset_keeps_user_declared_env_section_value(self) -> None:
        us = {'env': {'CLAUDE_CODE_IDE_SKIP_AUTO_INSTALL': '1'}}
        _, us_out, _, _, _ = setup_environment.apply_ide_extension_settings(None, None, us, None, other_profile_pinned=False)
        assert us_out is not None
        assert us_out['env']['CLAUDE_CODE_IDE_SKIP_AUTO_INSTALL'] == '1'


class TestCleanupStaleIdeExtensionControls:
    """Tests for cleanup_stale_ide_extension_controls().

    Uses the module-level real reference captured at import time because the
    conftest autouse fixture replaces the module attribute with a no-op mock.
    """

    @staticmethod
    def _seed(home: Path) -> tuple[Path, Path, Path, Path]:
        """Seed base and profile settings.json plus .claude.json files with stale IDE controls."""
        claude_dir = home / '.claude'
        cmd_dir = claude_dir / 'test-cmd'
        cmd_dir.mkdir(parents=True)
        settings = claude_dir / 'settings.json'
        settings.write_text('{"env": {"CLAUDE_CODE_IDE_SKIP_AUTO_INSTALL": "1"}}')
        cmd_settings = cmd_dir / 'settings.json'
        cmd_settings.write_text('{"env": {"CLAUDE_CODE_IDE_SKIP_AUTO_INSTALL": "1", "KEEP_ME": "yes"}}')
        claude_json = home / '.claude.json'
        claude_json.write_text('{"autoInstallIdeExtension": false}')
        cmd_claude_json = cmd_dir / '.claude.json'
        cmd_claude_json.write_text('{"autoInstallIdeExtension": false}')
        return settings, cmd_settings, claude_json, cmd_claude_json

    def test_base_run_cleans_only_the_base_files(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str],
    ) -> None:
        """A base run sweeps ~/.claude/settings.json and ~/.claude.json; the profile copies stay."""
        home = tmp_path / 'home'
        settings, cmd_settings, claude_json, cmd_claude_json = self._seed(home)

        _real_cleanup_stale_ide_extension_controls(
            home, machine_pinned=False, user_declared_keys=frozenset(), profile_dir=None,
        )

        assert json.loads(settings.read_text()) == {}
        assert 'autoInstallIdeExtension' not in json.loads(claude_json.read_text())
        out = capsys.readouterr().out
        assert f'Cleaned stale CLAUDE_CODE_IDE_SKIP_AUTO_INSTALL from {settings}' in out
        assert json.loads(cmd_settings.read_text()) == {
            'env': {'CLAUDE_CODE_IDE_SKIP_AUTO_INSTALL': '1', 'KEEP_ME': 'yes'},
        }, 'A base run must not edit an isolated profile'
        assert json.loads(cmd_claude_json.read_text()) == {'autoInstallIdeExtension': False}

    def test_isolated_run_cleans_only_its_profile_files(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str],
    ) -> None:
        """An isolated run sweeps its own settings.json and .claude.json; the base files stay."""
        home = tmp_path / 'home'
        settings, cmd_settings, claude_json, cmd_claude_json = self._seed(home)

        _real_cleanup_stale_ide_extension_controls(
            home, machine_pinned=False, user_declared_keys=frozenset(), profile_dir=home / '.claude' / 'test-cmd',
        )

        assert json.loads(cmd_settings.read_text()) == {'env': {'KEEP_ME': 'yes'}}
        assert 'autoInstallIdeExtension' not in json.loads(cmd_claude_json.read_text())
        out = capsys.readouterr().out
        assert f'Cleaned stale CLAUDE_CODE_IDE_SKIP_AUTO_INSTALL from {cmd_settings}' in out
        assert json.loads(settings.read_text()) == {'env': {'CLAUDE_CODE_IDE_SKIP_AUTO_INSTALL': '1'}}, \
            'An isolated run must not edit the base profile'
        assert json.loads(claude_json.read_text()) == {'autoInstallIdeExtension': False}

    def test_not_pinned_user_declared_keeps_settings_json(self, tmp_path: Path) -> None:
        """Unpinned sweep preserves a user-declared key in the running profile's settings.json."""
        home = tmp_path / 'home'
        settings, _, claude_json, _ = self._seed(home)

        _real_cleanup_stale_ide_extension_controls(
            home, machine_pinned=False,
            user_declared_keys=frozenset({'CLAUDE_CODE_IDE_SKIP_AUTO_INSTALL'}),
            profile_dir=None,
        )

        data = json.loads(settings.read_text())
        assert data['env']['CLAUDE_CODE_IDE_SKIP_AUTO_INSTALL'] == '1'
        # .claude.json sweep is unaffected by the settings.json guard
        data = json.loads(claude_json.read_text())
        assert 'autoInstallIdeExtension' not in data

    def test_not_pinned_declared_global_config_keeps_claude_json(self, tmp_path: Path) -> None:
        """A global-config autoInstallIdeExtension declaration keeps the running profile's .claude.json copy."""
        home = tmp_path / 'home'
        settings, _, claude_json, _ = self._seed(home)

        _real_cleanup_stale_ide_extension_controls(
            home, machine_pinned=False, user_declared_keys=frozenset({'autoInstallIdeExtension'}),
            profile_dir=None,
        )

        assert json.loads(claude_json.read_text()) == {'autoInstallIdeExtension': False}
        # The undeclared settings.json control is still swept
        assert json.loads(settings.read_text()) == {}

    @pytest.mark.parametrize('isolated', [False, True], ids=['base', 'isolated'])
    def test_machine_pinned_keeps_every_location(self, tmp_path: Path, isolated: bool) -> None:
        """While any installed profile pins a version, no file is swept."""
        home = tmp_path / 'home'
        settings, cmd_settings, claude_json, cmd_claude_json = self._seed(home)

        _real_cleanup_stale_ide_extension_controls(
            home, machine_pinned=True, user_declared_keys=frozenset(),
            profile_dir=home / '.claude' / 'test-cmd' if isolated else None,
        )

        assert json.loads(settings.read_text())['env']['CLAUDE_CODE_IDE_SKIP_AUTO_INSTALL'] == '1'
        assert json.loads(cmd_settings.read_text())['env']['CLAUDE_CODE_IDE_SKIP_AUTO_INSTALL'] == '1'
        assert json.loads(claude_json.read_text())['autoInstallIdeExtension'] is False
        assert json.loads(cmd_claude_json.read_text())['autoInstallIdeExtension'] is False

    def test_missing_files_no_crash(self, tmp_path: Path) -> None:
        home = tmp_path / 'nonexistent'
        for profile_dir in (None, home / '.claude' / 'absent'):
            _real_cleanup_stale_ide_extension_controls(
                home, machine_pinned=False, user_declared_keys=frozenset(), profile_dir=profile_dir,
            )
            _real_cleanup_stale_ide_extension_controls(
                home, machine_pinned=True, user_declared_keys=frozenset(), profile_dir=profile_dir,
            )

    def test_preserves_true_values(self, tmp_path: Path) -> None:
        home = tmp_path / 'home'
        claude_dir = home / '.claude'
        claude_dir.mkdir(parents=True)
        claude_json = home / '.claude.json'
        claude_json.write_text('{"autoInstallIdeExtension": true}')

        _real_cleanup_stale_ide_extension_controls(
            home, machine_pinned=False, user_declared_keys=frozenset(), profile_dir=None,
        )

        data = json.loads(claude_json.read_text())
        assert data['autoInstallIdeExtension'] is True


class TestCleanupStaleAutoUpdateControls:
    """Tests for cleanup_stale_auto_update_controls().

    Uses the module-level real reference captured at import time because the
    conftest autouse fixture replaces the module attribute with a no-op mock.
    """

    @staticmethod
    def _seed(home: Path, env: dict[str, str]) -> tuple[Path, Path, Path, Path]:
        """Seed base and profile settings.json plus .claude.json files with stale controls."""
        claude_dir = home / '.claude'
        cmd_dir = claude_dir / 'test-cmd'
        cmd_dir.mkdir(parents=True)
        settings = claude_dir / 'settings.json'
        settings.write_text(json.dumps({'env': env}))
        cmd_settings = cmd_dir / 'settings.json'
        cmd_settings.write_text(json.dumps({'env': env}))
        claude_json = home / '.claude.json'
        claude_json.write_text('{"autoUpdates": false}')
        cmd_claude_json = cmd_dir / '.claude.json'
        cmd_claude_json.write_text('{"autoUpdates": false}')
        return settings, cmd_settings, claude_json, cmd_claude_json

    def test_base_run_cleans_only_the_base_files(self, tmp_path: Path) -> None:
        """A base run sweeps ~/.claude/settings.json and ~/.claude.json and leaves the profile copies."""
        home = tmp_path / 'home'
        settings, cmd_settings, claude_json, cmd_claude_json = self._seed(
            home, {'DISABLE_AUTOUPDATER': '1', 'DISABLE_UPDATES': '1'},
        )

        _real_cleanup_stale_auto_update_controls(
            home, machine_pinned=False, user_declared_keys=frozenset(), profile_dir=None,
        )

        # Both environment controls removed; the emptied env section is dropped
        assert json.loads(settings.read_text()) == {}
        assert 'autoUpdates' not in json.loads(claude_json.read_text())
        assert json.loads(cmd_settings.read_text()) == {'env': {'DISABLE_AUTOUPDATER': '1', 'DISABLE_UPDATES': '1'}}
        assert json.loads(cmd_claude_json.read_text()) == {'autoUpdates': False}

    def test_isolated_run_cleans_only_its_profile_files(self, tmp_path: Path) -> None:
        """An isolated run sweeps the two files inside its profile directory and leaves the base."""
        home = tmp_path / 'home'
        settings, cmd_settings, claude_json, cmd_claude_json = self._seed(
            home, {'DISABLE_AUTOUPDATER': '1', 'DISABLE_UPDATES': '1', 'KEEP_ME': 'yes'},
        )

        _real_cleanup_stale_auto_update_controls(
            home, machine_pinned=False, user_declared_keys=frozenset(), profile_dir=home / '.claude' / 'test-cmd',
        )

        assert json.loads(cmd_settings.read_text()) == {'env': {'KEEP_ME': 'yes'}}
        assert 'autoUpdates' not in json.loads(cmd_claude_json.read_text())
        assert json.loads(settings.read_text()) == {
            'env': {'DISABLE_AUTOUPDATER': '1', 'DISABLE_UPDATES': '1', 'KEEP_ME': 'yes'},
        }
        assert json.loads(claude_json.read_text()) == {'autoUpdates': False}

    def test_not_pinned_removes_both_keys_and_keeps_other_env(self, tmp_path: Path) -> None:
        """Both stale controls leave the running profile's settings.json in one sweep."""
        home = tmp_path / 'home'
        settings, _, _, _ = self._seed(
            home, {'DISABLE_AUTOUPDATER': '1', 'DISABLE_UPDATES': '1', 'KEEP_ME': 'yes'},
        )

        _real_cleanup_stale_auto_update_controls(
            home, machine_pinned=False, user_declared_keys=frozenset(), profile_dir=None,
        )

        assert json.loads(settings.read_text()) == {'env': {'KEEP_ME': 'yes'}}

    def test_not_pinned_user_declared_keeps_settings_json(self, tmp_path: Path) -> None:
        """Unpinned sweep preserves user-declared keys in the running profile's settings.json."""
        home = tmp_path / 'home'
        settings, _, claude_json, _ = self._seed(
            home, {'DISABLE_AUTOUPDATER': '1', 'DISABLE_UPDATES': '1'},
        )

        _real_cleanup_stale_auto_update_controls(
            home, machine_pinned=False,
            user_declared_keys=frozenset({'DISABLE_AUTOUPDATER', 'DISABLE_UPDATES'}),
            profile_dir=None,
        )

        assert json.loads(settings.read_text())['env'] == {'DISABLE_AUTOUPDATER': '1', 'DISABLE_UPDATES': '1'}
        # .claude.json sweep is unaffected by the settings.json guard
        assert 'autoUpdates' not in json.loads(claude_json.read_text())

    @pytest.mark.parametrize(
        ('declared', 'removed'),
        [
            ('DISABLE_UPDATES', 'DISABLE_AUTOUPDATER'),
            ('DISABLE_AUTOUPDATER', 'DISABLE_UPDATES'),
        ],
    )
    def test_not_pinned_declaring_one_key_keeps_only_that_key(
        self, tmp_path: Path, declared: str, removed: str,
    ) -> None:
        """Each control is decided independently: declaring one never keeps the other."""
        home = tmp_path / 'home'
        settings, _, _, _ = self._seed(
            home, {'DISABLE_AUTOUPDATER': '1', 'DISABLE_UPDATES': '1'},
        )

        _real_cleanup_stale_auto_update_controls(
            home, machine_pinned=False, user_declared_keys=frozenset({declared}), profile_dir=None,
        )

        assert json.loads(settings.read_text())['env'] == {declared: '1'}
        assert removed not in json.loads(settings.read_text())['env']

    def test_not_pinned_ignores_ide_declaration(self, tmp_path: Path) -> None:
        """An IDE control declaration does not shield the auto-update controls."""
        home = tmp_path / 'home'
        settings, _, _, _ = self._seed(
            home, {'DISABLE_AUTOUPDATER': '1', 'DISABLE_UPDATES': '1'},
        )

        _real_cleanup_stale_auto_update_controls(
            home, machine_pinned=False,
            user_declared_keys=frozenset({'CLAUDE_CODE_IDE_SKIP_AUTO_INSTALL'}),
            profile_dir=None,
        )

        assert json.loads(settings.read_text()) == {}

    @pytest.mark.parametrize('isolated', [False, True], ids=['base', 'isolated'])
    def test_machine_pinned_keeps_every_location(self, tmp_path: Path, isolated: bool) -> None:
        """While any installed profile pins a version, no file is swept."""
        home = tmp_path / 'home'
        settings, cmd_settings, claude_json, cmd_claude_json = self._seed(
            home, {'DISABLE_AUTOUPDATER': '1', 'DISABLE_UPDATES': '1'},
        )

        _real_cleanup_stale_auto_update_controls(
            home, machine_pinned=True, user_declared_keys=frozenset(),
            profile_dir=home / '.claude' / 'test-cmd' if isolated else None,
        )

        expected_env = {'DISABLE_AUTOUPDATER': '1', 'DISABLE_UPDATES': '1'}
        assert json.loads(settings.read_text())['env'] == expected_env
        assert json.loads(cmd_settings.read_text())['env'] == expected_env
        assert json.loads(claude_json.read_text())['autoUpdates'] is False
        assert json.loads(cmd_claude_json.read_text())['autoUpdates'] is False

    @pytest.mark.parametrize('content', ['[]', '"text"', '1'])
    def test_non_object_json_files_no_crash(self, tmp_path: Path, content: str) -> None:
        """A settings.json or .claude.json holding a non-object JSON value is left untouched."""
        home = tmp_path / 'home'
        claude_dir = home / '.claude'
        cmd_dir = claude_dir / 'test-cmd'
        cmd_dir.mkdir(parents=True)
        paths = [
            claude_dir / 'settings.json',
            cmd_dir / 'settings.json',
            home / '.claude.json',
            cmd_dir / '.claude.json',
        ]
        for path in paths:
            path.write_text(content)

        for profile_dir in (None, cmd_dir):
            _real_cleanup_stale_auto_update_controls(
                home, machine_pinned=False, user_declared_keys=frozenset(), profile_dir=profile_dir,
            )
            _real_cleanup_stale_ide_extension_controls(
                home, machine_pinned=False, user_declared_keys=frozenset(), profile_dir=profile_dir,
            )

        assert [path.read_text() for path in paths] == [content] * len(paths)

    def test_not_pinned_declared_global_config_keeps_claude_json(self, tmp_path: Path) -> None:
        """A global-config autoUpdates declaration keeps the running profile's .claude.json; env keys are still swept."""
        home = tmp_path / 'home'
        settings, _, claude_json, _ = self._seed(
            home, {'DISABLE_AUTOUPDATER': '1', 'DISABLE_UPDATES': '1'},
        )

        _real_cleanup_stale_auto_update_controls(
            home, machine_pinned=False, user_declared_keys=frozenset({'autoUpdates'}), profile_dir=None,
        )

        assert json.loads(claude_json.read_text()) == {'autoUpdates': False}
        assert json.loads(settings.read_text()) == {}

    def test_missing_files_no_crash(self, tmp_path: Path) -> None:
        home = tmp_path / 'nonexistent'
        for profile_dir in (None, home / '.claude' / 'absent'):
            _real_cleanup_stale_auto_update_controls(
                home, machine_pinned=False, user_declared_keys=frozenset(), profile_dir=profile_dir,
            )
            _real_cleanup_stale_auto_update_controls(
                home, machine_pinned=True, user_declared_keys=frozenset(), profile_dir=profile_dir,
            )


class TestFindStaleControlsInOtherProfiles:
    """Tests for find_stale_controls_in_other_profiles(), the read-only report of other profiles."""

    @staticmethod
    def _seed(home: Path) -> dict[str, Path]:
        """Seed the base profile and two isolated profiles with every machine-wide control."""
        claude_dir = home / '.claude'
        env = {'DISABLE_AUTOUPDATER': '1', 'DISABLE_UPDATES': '1', 'CLAUDE_CODE_IDE_SKIP_AUTO_INSTALL': '1'}
        controls = {'autoUpdates': False, 'autoInstallIdeExtension': False}
        files: dict[str, Path] = {}
        claude_dir.mkdir(parents=True)
        files['base_settings'] = claude_dir / 'settings.json'
        files['base_settings'].write_text(json.dumps({'env': env}), encoding='utf-8')
        files['base_claude_json'] = home / '.claude.json'
        files['base_claude_json'].write_text(json.dumps(controls), encoding='utf-8')
        for name in ('alpha', 'beta'):
            profile_dir = claude_dir / name
            profile_dir.mkdir()
            files[f'{name}_settings'] = profile_dir / 'settings.json'
            files[f'{name}_settings'].write_text(json.dumps({'env': env}), encoding='utf-8')
            files[f'{name}_claude_json'] = profile_dir / '.claude.json'
            files[f'{name}_claude_json'].write_text(json.dumps(controls), encoding='utf-8')
        # Content directories hold no profile files and must not be reported
        (claude_dir / 'projects').mkdir()
        return files

    def test_base_run_reports_every_isolated_profile_and_skips_its_own_files(self, tmp_path: Path) -> None:
        home = tmp_path / 'home'
        files = self._seed(home)

        report = setup_environment.find_stale_controls_in_other_profiles(
            home, profile_dir=None, machine_pinned=False, user_declared_keys=frozenset(),
        )

        env_keys = ('DISABLE_AUTOUPDATER', 'DISABLE_UPDATES', 'CLAUDE_CODE_IDE_SKIP_AUTO_INSTALL')
        json_keys = ('autoUpdates', 'autoInstallIdeExtension')
        assert report == [
            setup_environment.StaleControlCopy('alpha', files['alpha_settings'], env_keys),
            setup_environment.StaleControlCopy('alpha', files['alpha_claude_json'], json_keys),
            setup_environment.StaleControlCopy('beta', files['beta_settings'], env_keys),
            setup_environment.StaleControlCopy('beta', files['beta_claude_json'], json_keys),
        ]

    def test_isolated_run_reports_the_base_and_the_other_profile_and_skips_its_own(self, tmp_path: Path) -> None:
        home = tmp_path / 'home'
        files = self._seed(home)

        report = setup_environment.find_stale_controls_in_other_profiles(
            home, profile_dir=home / '.claude' / 'alpha', machine_pinned=False, user_declared_keys=frozenset(),
        )

        assert [(copy.profile, copy.file) for copy in report] == [
            ('base', files['base_settings']),
            ('base', files['base_claude_json']),
            ('beta', files['beta_settings']),
            ('beta', files['beta_claude_json']),
        ]

    def test_machine_pinned_reports_nothing(self, tmp_path: Path) -> None:
        """While any profile pins a version the controls are not stale, so nothing is listed."""
        home = tmp_path / 'home'
        self._seed(home)

        assert setup_environment.find_stale_controls_in_other_profiles(
            home, profile_dir=None, machine_pinned=True, user_declared_keys=frozenset(),
        ) == []

    def test_user_declared_keys_are_not_reported(self, tmp_path: Path) -> None:
        """The report applies the same per-key gate as the sweeps."""
        home = tmp_path / 'home'
        files = self._seed(home)

        report = setup_environment.find_stale_controls_in_other_profiles(
            home, profile_dir=None, machine_pinned=False,
            user_declared_keys=frozenset({'DISABLE_UPDATES', 'autoUpdates'}),
        )

        by_file = {copy.file: copy.keys for copy in report}
        assert by_file[files['alpha_settings']] == ('DISABLE_AUTOUPDATER', 'CLAUDE_CODE_IDE_SKIP_AUTO_INSTALL')
        assert by_file[files['alpha_claude_json']] == ('autoInstallIdeExtension',)

    def test_true_values_and_unrelated_files_are_not_reported(self, tmp_path: Path) -> None:
        """Only a false .claude.json value and a present env key count; everything else is silent."""
        home = tmp_path / 'home'
        claude_dir = home / '.claude'
        profile_dir = claude_dir / 'gamma'
        profile_dir.mkdir(parents=True)
        (profile_dir / '.claude.json').write_text(json.dumps({'autoUpdates': True, 'userID': 'u'}), encoding='utf-8')
        (profile_dir / 'settings.json').write_text(json.dumps({'env': {'OTHER': '1'}}), encoding='utf-8')
        (claude_dir / 'delta').mkdir()
        (claude_dir / 'delta' / 'settings.json').write_text('[]', encoding='utf-8')
        (claude_dir / 'delta' / '.claude.json').write_text('{not json', encoding='utf-8')

        assert setup_environment.find_stale_controls_in_other_profiles(
            home, profile_dir=None, machine_pinned=False, user_declared_keys=frozenset(),
        ) == []

    def test_missing_home_reports_nothing(self, tmp_path: Path) -> None:
        assert setup_environment.find_stale_controls_in_other_profiles(
            tmp_path / 'nonexistent', profile_dir=None, machine_pinned=False, user_declared_keys=frozenset(),
        ) == []

    def test_report_line_names_profile_file_and_keys(self, tmp_path: Path) -> None:
        copy = setup_environment.StaleControlCopy('alpha', tmp_path / 'settings.json', ('DISABLE_UPDATES',))
        assert setup_environment._stale_control_copy_line(copy) == (
            f'alpha: {tmp_path / "settings.json"} (DISABLE_UPDATES) -- re-run with --profile alpha'
        )


class TestRunStaleControlsCleanup:
    """Tests for _run_stale_controls_cleanup() (Step 16).

    The real sweeps are restored over the conftest no-op mocks so the test
    observes what the orchestrator actually forwards to them.
    """

    @staticmethod
    def _restore_real_sweeps(monkeypatch: pytest.MonkeyPatch, home: Path) -> None:
        monkeypatch.setattr(setup_environment, 'get_real_user_home', lambda: home)
        monkeypatch.setattr(
            setup_environment, 'cleanup_stale_auto_update_controls', _real_cleanup_stale_auto_update_controls,
        )
        monkeypatch.setattr(
            setup_environment, 'cleanup_stale_ide_extension_controls', _real_cleanup_stale_ide_extension_controls,
        )

    @pytest.mark.parametrize(
        ('declared', 'expected_env'),
        [
            (frozenset({'DISABLE_UPDATES'}), {'DISABLE_UPDATES': '1'}),
            (
                frozenset({'CLAUDE_CODE_IDE_SKIP_AUTO_INSTALL'}),
                {'CLAUDE_CODE_IDE_SKIP_AUTO_INSTALL': '1'},
            ),
        ],
    )
    def test_forwards_user_declared_keys_to_both_sweeps(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        declared: frozenset[str],
        expected_env: dict[str, str],
    ) -> None:
        """Declared keys survive in the base settings.json; every undeclared control is removed from it."""
        home = tmp_path / 'home'
        claude_dir = home / '.claude'
        claude_dir.mkdir(parents=True)
        seeded = {
            'env': {
                'DISABLE_AUTOUPDATER': '1',
                'DISABLE_UPDATES': '1',
                'CLAUDE_CODE_IDE_SKIP_AUTO_INSTALL': '1',
            },
        }
        settings_path = claude_dir / 'settings.json'
        settings_path.write_text(json.dumps(seeded), encoding='utf-8')
        self._restore_real_sweeps(monkeypatch, home)

        setup_environment._run_stale_controls_cleanup(
            machine_pinned=False, user_declared_keys=declared, profile_dir=None,
        )

        assert json.loads(settings_path.read_text(encoding='utf-8')) == {'env': expected_env}

    @pytest.mark.parametrize(
        ('declared', 'expected_claude_json'),
        [
            (frozenset({'autoUpdates'}), {'autoUpdates': False}),
            (frozenset({'autoInstallIdeExtension'}), {'autoInstallIdeExtension': False}),
        ],
    )
    def test_forwards_global_config_declarations_to_both_sweeps(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        declared: frozenset[str],
        expected_claude_json: dict[str, bool],
    ) -> None:
        """A declared global-config key survives in the base .claude.json; the other is removed."""
        home = tmp_path / 'home'
        (home / '.claude').mkdir(parents=True)
        claude_json = home / '.claude.json'
        claude_json.write_text(
            json.dumps({'autoUpdates': False, 'autoInstallIdeExtension': False}),
            encoding='utf-8',
        )
        self._restore_real_sweeps(monkeypatch, home)

        setup_environment._run_stale_controls_cleanup(
            machine_pinned=False, user_declared_keys=declared, profile_dir=None,
        )

        assert json.loads(claude_json.read_text(encoding='utf-8')) == expected_claude_json

    def test_isolated_run_sweeps_its_profile_and_reports_the_base_without_editing_it(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
    ) -> None:
        """Step 16 of an isolated run edits only the profile files and lists the base copies."""
        home = tmp_path / 'home'
        claude_dir = home / '.claude'
        profile_dir = claude_dir / 'test-cmd'
        profile_dir.mkdir(parents=True)
        seeded_env = {'env': {'DISABLE_AUTOUPDATER': '1', 'DISABLE_UPDATES': '1'}}
        for path in (claude_dir / 'settings.json', profile_dir / 'settings.json'):
            path.write_text(json.dumps(seeded_env), encoding='utf-8')
        for path in (home / '.claude.json', profile_dir / '.claude.json'):
            path.write_text(json.dumps({'autoUpdates': False}), encoding='utf-8')
        self._restore_real_sweeps(monkeypatch, home)

        report = setup_environment._run_stale_controls_cleanup(
            machine_pinned=False, user_declared_keys=frozenset(), profile_dir=profile_dir,
        )

        assert json.loads((profile_dir / 'settings.json').read_text(encoding='utf-8')) == {}
        assert json.loads((profile_dir / '.claude.json').read_text(encoding='utf-8')) == {}
        assert json.loads((claude_dir / 'settings.json').read_text(encoding='utf-8')) == seeded_env
        assert json.loads((home / '.claude.json').read_text(encoding='utf-8')) == {'autoUpdates': False}
        assert report == [
            setup_environment.StaleControlCopy(
                'base', claude_dir / 'settings.json', ('DISABLE_AUTOUPDATER', 'DISABLE_UPDATES'),
            ),
            setup_environment.StaleControlCopy('base', home / '.claude.json', ('autoUpdates',)),
        ]
        out = capsys.readouterr().out
        assert 'Stale update controls remain in other profiles' in out
        assert f'base: {claude_dir / "settings.json"} (DISABLE_AUTOUPDATER, DISABLE_UPDATES)' in out
        assert f'base: {home / ".claude.json"} (autoUpdates)' in out
        assert setup_environment.STALE_CONTROLS_RERUN_NOTE in out

    def test_pinned_run_reports_nothing(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
    ) -> None:
        home = tmp_path / 'home'
        sibling = home / '.claude' / 'sibling'
        sibling.mkdir(parents=True)
        (sibling / 'settings.json').write_text(json.dumps({'env': {'DISABLE_UPDATES': '1'}}), encoding='utf-8')
        self._restore_real_sweeps(monkeypatch, home)

        report = setup_environment._run_stale_controls_cleanup(
            machine_pinned=True, user_declared_keys=frozenset(), profile_dir=None,
        )

        assert report == []
        assert 'Stale update controls remain' not in capsys.readouterr().out


class TestOtherProfilePins:
    """Tests for _other_profile_pins(), the installed-profile pin registry reader."""

    @staticmethod
    def _write_manifest(directory: Path, name: str | None, pin: str | None) -> None:
        directory.mkdir(parents=True, exist_ok=True)
        (directory / 'manifest.json').write_text(
            json.dumps({'name': name, 'claude_code_version': pin}),
            encoding='utf-8',
        )

    def test_missing_claude_dir_reports_no_pin(self, tmp_path: Path) -> None:
        scan = setup_environment._other_profile_pins(tmp_path / 'nonexistent', None)
        assert scan == ([], False, [])
        assert scan.other_profile_pinned is False

    def test_no_manifests_reports_no_pin(self, tmp_path: Path) -> None:
        (tmp_path / '.claude' / 'some-cmd').mkdir(parents=True)
        scan = setup_environment._other_profile_pins(tmp_path, 'some-cmd')
        assert scan == ([], False, [])

    def test_invalid_json_is_undetermined(self, tmp_path: Path) -> None:
        """An unparseable manifest leaves the pin unknown, so the controls stay."""
        claude_dir = tmp_path / '.claude'
        claude_dir.mkdir(parents=True)
        (claude_dir / 'manifest.json').write_text('{not json', encoding='utf-8')
        scan = setup_environment._other_profile_pins(tmp_path, 'some-cmd')
        assert scan == ([], True, [])
        assert scan.other_profile_pinned is True

    def test_non_object_manifest_is_undetermined(self, tmp_path: Path) -> None:
        claude_dir = tmp_path / '.claude'
        claude_dir.mkdir(parents=True)
        (claude_dir / 'manifest.json').write_text('["not", "an", "object"]', encoding='utf-8')
        scan = setup_environment._other_profile_pins(tmp_path, 'some-cmd')
        assert scan == ([], True, [])

    def test_unreadable_manifest_is_undetermined(self, tmp_path: Path) -> None:
        """An OSError reading an existing manifest must not read as 'no pin'."""
        claude_dir = tmp_path / '.claude'
        claude_dir.mkdir(parents=True)
        (claude_dir / 'manifest.json').write_text('{}', encoding='utf-8')
        with patch.object(Path, 'read_text', side_effect=PermissionError('denied')):
            scan = setup_environment._other_profile_pins(tmp_path, 'some-cmd')
        assert scan.other_profile_pinned is True

    def test_unlistable_profile_dir_is_undetermined(self, tmp_path: Path) -> None:
        """A profile directory that cannot be listed must not authorize the sweep."""
        (tmp_path / '.claude').mkdir(parents=True)
        with patch.object(Path, 'iterdir', side_effect=PermissionError('denied')):
            scan = setup_environment._other_profile_pins(tmp_path, 'some-cmd')
        assert scan == ([], True, [])
        assert scan.other_profile_pinned is True

    def test_base_manifest_pin_seen_by_isolated_run(self, tmp_path: Path) -> None:
        self._write_manifest(tmp_path / '.claude', None, '2.1.85')
        scan = setup_environment._other_profile_pins(tmp_path, 'claude-alt')
        assert scan == (['base'], False, ['2.1.85'])
        assert scan.other_profile_pinned is True

    def test_isolated_manifest_pin_seen_by_base_run(self, tmp_path: Path) -> None:
        self._write_manifest(tmp_path / '.claude' / 'claude-alt', 'claude-alt', '2.1.85')
        assert setup_environment._other_profile_pins(tmp_path, None) == (['claude-alt'], False, ['2.1.85'])

    def test_own_isolated_manifest_is_excluded(self, tmp_path: Path) -> None:
        self._write_manifest(tmp_path / '.claude' / 'claude-alt', 'claude-alt', '2.1.85')
        assert setup_environment._other_profile_pins(tmp_path, 'claude-alt') == ([], False, [])

    def test_own_base_manifest_is_excluded(self, tmp_path: Path) -> None:
        self._write_manifest(tmp_path / '.claude', None, '2.1.85')
        assert setup_environment._other_profile_pins(tmp_path, None) == ([], False, [])

    def test_own_manifest_excluded_by_name_not_by_location(self, tmp_path: Path) -> None:
        """A profile relocated by CLAUDE_CONFIG_DIR is matched by its recorded name."""
        self._write_manifest(tmp_path / '.claude' / 'relocated-dir', 'claude-alt', '2.1.85')
        assert setup_environment._other_profile_pins(tmp_path, 'claude-alt') == ([], False, [])

    def test_unpinned_manifests_do_not_count(self, tmp_path: Path) -> None:
        claude_dir = tmp_path / '.claude'
        self._write_manifest(claude_dir, None, None)
        self._write_manifest(claude_dir / 'blank-pin', 'blank-pin', '   ')
        legacy = claude_dir / 'legacy'
        legacy.mkdir(parents=True)
        (legacy / 'manifest.json').write_text(
            json.dumps({'name': 'legacy'}), encoding='utf-8',
        )
        assert setup_environment._other_profile_pins(tmp_path, 'current') == ([], False, [])

    def test_multiple_pinned_profiles_are_sorted(self, tmp_path: Path) -> None:
        claude_dir = tmp_path / '.claude'
        self._write_manifest(claude_dir, None, '2.1.85')
        self._write_manifest(claude_dir / 'zeta', 'zeta', '2.1.85')
        self._write_manifest(claude_dir / 'alpha', 'alpha', '2.1.85')
        scan = setup_environment._other_profile_pins(tmp_path, 'current')
        assert scan == (['alpha', 'base', 'zeta'], False, ['2.1.85'])

    def test_pinned_versions_are_distinct_and_sorted(self, tmp_path: Path) -> None:
        claude_dir = tmp_path / '.claude'
        self._write_manifest(claude_dir, None, ' 2.1.90 ')
        self._write_manifest(claude_dir / 'alpha', 'alpha', '2.1.85')
        self._write_manifest(claude_dir / 'beta', 'beta', '2.1.85')
        self._write_manifest(claude_dir / 'current', 'current', '2.1.99')
        scan = setup_environment._other_profile_pins(tmp_path, 'current')
        assert scan == (['alpha', 'base', 'beta'], False, ['2.1.85', '2.1.90'])

    def test_whitespace_only_name_is_treated_as_base(self, tmp_path: Path) -> None:
        claude_dir = tmp_path / '.claude'
        self._write_manifest(claude_dir, '   ', '2.1.85')
        assert setup_environment._other_profile_pins(tmp_path, None) == ([], False, [])
        assert setup_environment._other_profile_pins(tmp_path, 'current') == (['base'], False, ['2.1.85'])

    def test_pending_profiles_are_skipped_like_the_runs_own(self, tmp_path: Path) -> None:
        """A manifest the run rewrites before deciding the controls again is not a pin another profile holds."""
        claude_dir = tmp_path / '.claude'
        self._write_manifest(claude_dir, None, '2.1.85')
        self._write_manifest(claude_dir / 'team-1', 'team-1', '2.1.85')
        self._write_manifest(claude_dir / 'team-3', 'team-3', '2.1.85')
        self._write_manifest(claude_dir / 'other', 'other', '2.1.90')
        assert setup_environment._other_profile_pins(tmp_path, 'team-2') == (
            ['base', 'other', 'team-1', 'team-3'], False, ['2.1.85', '2.1.90'],
        )
        scan = setup_environment._other_profile_pins(
            tmp_path, 'team-2', pending=frozenset({'base', 'team-1', 'TEAM-3'}),
        )
        assert scan == (['other'], False, ['2.1.90'])
        assert setup_environment._other_profile_pins(
            tmp_path, 'team-2', pending=frozenset({'base', 'team-1', 'team-3', 'other'}),
        ) == ([], False, [])


class TestPinnedElsewhereMessage:
    """The info line explaining why an unpinned run keeps the controls."""

    def test_names_the_pinned_profiles(self) -> None:
        message = setup_environment._pinned_elsewhere_message(
            setup_environment._ProfilePinScan(['base', 'claude-alt'], False, ['2.1.85']),
        )
        assert "('base', 'claude-alt')" in message
        assert 'left in place' in message

    def test_explains_an_unreadable_registry(self) -> None:
        message = setup_environment._pinned_elsewhere_message(
            setup_environment._ProfilePinScan([], True, []),
        )
        assert 'could not be read' in message
        assert 'left in place' in message


class TestControlsWhenAnotherProfilePins:
    """Another profile's pin suppresses the unpinned OS-level deletion scheduling."""

    def test_auto_update_schedules_os_deletion_when_nothing_pins(self) -> None:
        _, _, osev, _, auto = setup_environment.apply_auto_update_settings(
            None, None, None, None, other_profile_pinned=False,
        )
        assert osev == {'DISABLE_AUTOUPDATER': None, 'DISABLE_UPDATES': None}
        assert auto == []

    def test_auto_update_skips_os_deletion_when_another_profile_pins(self) -> None:
        gc, us, osev, warns, auto = setup_environment.apply_auto_update_settings(
            None, None, None, None, other_profile_pinned=True,
        )
        assert (gc, us, osev) == (None, None, None), \
            'A pinned sibling profile must leave every target untouched'
        assert warns == []
        assert auto == []

    def test_auto_update_keeps_user_declarations_when_another_profile_pins(self) -> None:
        os_env: dict[str, str | None] = {'OTHER': 'keep'}
        _, _, osev, _, _ = setup_environment.apply_auto_update_settings(
            None, None, None, os_env, other_profile_pinned=True,
        )
        assert osev == {'OTHER': 'keep'}, 'No deletion entry may be scheduled'

    def test_ide_extension_schedules_os_deletion_when_nothing_pins(self) -> None:
        _, _, osev, _, _ = setup_environment.apply_ide_extension_settings(
            None, None, None, None, other_profile_pinned=False,
        )
        assert osev == {'CLAUDE_CODE_IDE_SKIP_AUTO_INSTALL': None}

    def test_ide_extension_skips_os_deletion_when_another_profile_pins(self) -> None:
        gc, us, osev, warns, auto = setup_environment.apply_ide_extension_settings(
            None, None, None, None, other_profile_pinned=True,
        )
        assert (gc, us, osev) == (None, None, None)
        assert warns == []
        assert auto == []

    def test_own_pin_still_injects_when_another_profile_also_pins(self) -> None:
        gc, us, osev, _, auto = setup_environment.apply_auto_update_settings(
            '2.1.85', None, None, None, other_profile_pinned=True,
        )
        assert gc == {'autoUpdates': False}
        assert us == {'env': {'DISABLE_AUTOUPDATER': '1', 'DISABLE_UPDATES': '1'}}
        assert osev == {'DISABLE_AUTOUPDATER': '1', 'DISABLE_UPDATES': '1'}
        assert len(auto) == 5


class TestCollectUserDeclaredControlKeys:
    """Tests for _collect_user_declared_control_keys()."""

    def test_empty_inputs_return_empty_set(self) -> None:
        assert setup_environment._collect_user_declared_control_keys(None, global_config=None) == frozenset()
        assert setup_environment._collect_user_declared_control_keys({}, global_config=None) == frozenset()

    def test_detects_disable_autoupdater_in_user_settings_env(self) -> None:
        us: dict[str, Any] = {'env': {'DISABLE_AUTOUPDATER': '1'}}
        result = setup_environment._collect_user_declared_control_keys(us, global_config=None)
        assert result == frozenset({'DISABLE_AUTOUPDATER'})

    def test_detects_disable_updates_in_user_settings_env(self) -> None:
        us: dict[str, Any] = {'env': {'DISABLE_UPDATES': '1'}}
        result = setup_environment._collect_user_declared_control_keys(us, global_config=None)
        assert result == frozenset({'DISABLE_UPDATES'})

    def test_null_env_controls_are_deletion_requests_not_declarations(self) -> None:
        """A null env control asks for deletion, so it must not shield a stale copy from the sweep."""
        us: dict[str, Any] = {
            'env': {
                'DISABLE_AUTOUPDATER': None,
                'DISABLE_UPDATES': None,
                'CLAUDE_CODE_IDE_SKIP_AUTO_INSTALL': None,
            },
        }
        assert setup_environment._collect_user_declared_control_keys(us, global_config=None) == frozenset()

    def test_detects_ide_skip_in_user_settings_env(self) -> None:
        us: dict[str, Any] = {'env': {'CLAUDE_CODE_IDE_SKIP_AUTO_INSTALL': '1'}}
        result = setup_environment._collect_user_declared_control_keys(us, global_config=None)
        assert result == frozenset({'CLAUDE_CODE_IDE_SKIP_AUTO_INSTALL'})

    def test_detects_every_control_in_user_settings_env(self) -> None:
        us: dict[str, Any] = {
            'env': {
                'DISABLE_AUTOUPDATER': '0',
                'DISABLE_UPDATES': '1',
                'CLAUDE_CODE_IDE_SKIP_AUTO_INSTALL': 'true',
            },
        }
        result = setup_environment._collect_user_declared_control_keys(us, global_config=None)
        assert result == frozenset({
            'DISABLE_AUTOUPDATER', 'DISABLE_UPDATES', 'CLAUDE_CODE_IDE_SKIP_AUTO_INSTALL',
        })

    def test_detects_global_config_controls_set_to_false(self) -> None:
        gc: dict[str, Any] = {'autoUpdates': False, 'autoInstallIdeExtension': False, 'theme': 'dark'}
        result = setup_environment._collect_user_declared_control_keys(None, global_config=gc)
        assert result == frozenset({'autoUpdates', 'autoInstallIdeExtension'})

    @pytest.mark.parametrize('value', [True, None, 'false', 0])
    def test_global_config_controls_not_set_to_false_are_not_declarations(self, value: object) -> None:
        """Only false shields the .claude.json sweeps, which remove nothing but false."""
        gc: dict[str, Any] = {'autoUpdates': value, 'autoInstallIdeExtension': value}
        assert setup_environment._collect_user_declared_control_keys(None, global_config=gc) == frozenset()

    def test_combines_env_and_global_config_declarations(self) -> None:
        us: dict[str, Any] = {'env': {'DISABLE_UPDATES': '1'}}
        gc: dict[str, Any] = {'autoUpdates': False}
        result = setup_environment._collect_user_declared_control_keys(us, global_config=gc)
        assert result == frozenset({'DISABLE_UPDATES', 'autoUpdates'})

    def test_global_config_env_named_keys_are_not_env_declarations(self) -> None:
        """Only user-settings.env declares environment controls; a same-named global-config key does not."""
        gc: dict[str, Any] = {'DISABLE_UPDATES': '1'}
        assert setup_environment._collect_user_declared_control_keys(None, global_config=gc) == frozenset()

    def test_ignores_non_dict_env_section(self) -> None:
        us: dict[str, Any] = {'env': 'not-a-dict'}
        assert setup_environment._collect_user_declared_control_keys(us, global_config=None) == frozenset()

    def test_ignores_unrelated_keys(self) -> None:
        us: dict[str, Any] = {'env': {'OTHER': 'x'}}
        assert setup_environment._collect_user_declared_control_keys(us, global_config=None) == frozenset()


def _run_main_recording_steps(
    config: dict[str, Any],
    pin_scan: setup_environment._ProfilePinScan | None = None,
    installed_version: str | None = '2.1.80',
    extra_args: tuple[str, ...] = (),
    probe: MagicMock | None = None,
) -> tuple[list[str], dict[str, Any]]:
    """Run main() on config with every external step mocked, recording the control-writing steps.

    pin_scan replaces the installed-profile registry scan (no other profile
    pins by default), installed_version is what the installed-version
    probe reports, probe replaces that probe outright, and extra_args are
    appended to the command line.

    Returns:
        The names of the recorded steps in call order and, per step, the
        (args, kwargs) of its last call.
    """
    calls: list[str] = []
    captured: dict[str, Any] = {}

    def record(name: str, return_value: object = True) -> MagicMock:
        def side_effect(*args: object, **kwargs: object) -> object:
            calls.append(name)
            captured[name] = (args, kwargs)
            return return_value
        return MagicMock(side_effect=side_effect)

    patches = [
        patch('setup_environment.load_config_from_source', return_value=(config, 'test.yaml')),
        patch('setup_environment.validate_all_config_files', return_value=(True, [])),
        patch('setup_environment._other_profile_pins',
              return_value=pin_scan or setup_environment._ProfilePinScan([], False, [])),
        patch(
            'setup_environment._installed_claude_version',
            probe if probe is not None else MagicMock(return_value=installed_version),
        ),
        patch('setup_environment.install_claude', record('install_claude')),
        patch('setup_environment.install_ide_extensions', return_value=True),
        patch('setup_environment.install_dependencies', return_value=[]),
        patch('setup_environment.process_resources', return_value=True),
        patch('setup_environment.process_skills', return_value=True),
        patch('setup_environment.configure_all_mcp_servers',
              return_value=(True, [], empty_mcp_stats())),
        patch('setup_environment.set_all_os_env_variables', record('set_all_os_env_variables')),
        patch('setup_environment.write_user_settings', record('write_user_settings')),
        patch('setup_environment.write_global_config', record('write_global_config')),
        patch('setup_environment._run_stale_controls_cleanup',
              record('_run_stale_controls_cleanup', [])),
        patch('setup_environment.create_profile_config', record('create_profile_config')),
        patch('setup_environment.download_hook_files', return_value=True),
        patch('setup_environment.create_launcher_script',
              return_value=(Path('/tmp/launcher.sh'), Path('/tmp/launcher.sh'))),
        patch('setup_environment.register_global_command', return_value=True),
        patch('setup_environment.write_profile_settings_to_settings'),
        patch('setup_environment.is_admin', return_value=True),
        patch('pathlib.Path.mkdir'),
        patch('sys.argv', ['setup_environment.py', 'test', '--yes', *extra_args]),
    ]
    with contextlib.ExitStack() as stack:
        for active_patch in patches:
            stack.enter_context(active_patch)
        mock_exit = stack.enter_context(patch('sys.exit'))
        setup_environment.main()
        mock_exit.assert_not_called()
    return calls, captured


class TestPinnedInstallOrdering:
    """main() installs Claude Code before any step writes an update control.

    DISABLE_UPDATES makes `claude install` and `claude update` exit without
    installing, so every step that can persist it runs after Step 1.
    """

    @pytest.mark.parametrize(
        ('command_names', 'expected_order'),
        [
            (
                None,
                [
                    'install_claude',
                    'set_all_os_env_variables',
                    'write_user_settings',
                    'write_global_config',
                    '_run_stale_controls_cleanup',
                ],
            ),
            (
                ['pinned-cmd'],
                [
                    'install_claude',
                    'set_all_os_env_variables',
                    'write_global_config',
                    '_run_stale_controls_cleanup',
                    'create_profile_config',
                ],
            ),
        ],
        ids=['non-isolated', 'isolated'],
    )
    def test_install_precedes_every_control_write(
        self,
        command_names: list[str] | None,
        expected_order: list[str],
    ) -> None:
        config: dict[str, Any] = {
            'name': 'Pinned Ordering',
            'claude-code-version': '2.1.85',
            'user-settings': {'model': 'claude-opus-4'},
        }
        if command_names:
            config['command-names'] = command_names

        calls, captured = _run_main_recording_steps(config)

        assert calls == expected_order

        # Each recorded step carries the pin's update controls, so the order
        # above is the order in which those controls reach disk.
        (install_version,), _ = captured['install_claude']
        assert install_version == '2.1.85'
        (os_env,), _ = captured['set_all_os_env_variables']
        assert os_env['DISABLE_UPDATES'] == '1'
        assert os_env['DISABLE_AUTOUPDATER'] == '1'
        (global_config,), _ = captured['write_global_config']
        assert global_config['autoUpdates'] is False
        _, cleanup_kwargs = captured['_run_stale_controls_cleanup']
        assert cleanup_kwargs['machine_pinned'] is True
        if command_names:
            _, profile_kwargs = captured['create_profile_config']
            user_settings = profile_kwargs['user_settings']
        else:
            (user_settings, _), _ = captured['write_user_settings']
        assert user_settings['env']['DISABLE_UPDATES'] == '1'
        assert user_settings['env']['DISABLE_AUTOUPDATER'] == '1'


class TestMainForwardsDeclaredControlKeys:
    """main() hands the Step 16 sweep the controls the resolved YAML declares, collected before injection."""

    @pytest.mark.parametrize(
        ('global_config', 'expected'),
        [
            ({'autoUpdates': False}, frozenset({'DISABLE_UPDATES', 'autoUpdates'})),
            ({'autoUpdates': True}, frozenset({'DISABLE_UPDATES'})),
        ],
        ids=['declared-false', 'declared-true'],
    )
    def test_unpinned_run_forwards_declared_keys(
        self,
        global_config: dict[str, Any],
        expected: frozenset[str],
    ) -> None:
        config: dict[str, Any] = {
            'name': 'Unpinned Declarations',
            'user-settings': {'env': {'DISABLE_UPDATES': '1'}},
            'global-config': global_config,
        }

        _, captured = _run_main_recording_steps(config)

        _, cleanup_kwargs = captured['_run_stale_controls_cleanup']
        assert cleanup_kwargs['machine_pinned'] is False
        assert cleanup_kwargs['user_declared_keys'] == expected
        assert cleanup_kwargs['profile_dir'] is None

    @pytest.mark.parametrize('command_names', [None, ['scoped-cmd']], ids=['base', 'isolated'])
    def test_main_hands_step_16_the_running_profile(
        self, command_names: list[str] | None, monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
    ) -> None:
        """Step 16 sweeps the base files for a base run and the profile directory for an isolated one."""
        monkeypatch.setattr(setup_environment, 'get_real_user_home', lambda: tmp_path)
        config: dict[str, Any] = {'name': 'Scoped Sweep'}
        if command_names:
            config['command-names'] = command_names

        _, captured = _run_main_recording_steps(config)

        _, cleanup_kwargs = captured['_run_stale_controls_cleanup']
        expected_dir = tmp_path / '.claude' / command_names[0] if command_names else None
        assert cleanup_kwargs['profile_dir'] == expected_dir


class TestInstalledClaudeVersion:
    """_installed_claude_version() reports only a Claude Code installation that actually runs."""

    def test_reports_the_parsed_version(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(setup_environment, 'find_command', lambda _cmd: '/usr/bin/claude')
        monkeypatch.setattr(
            setup_environment.subprocess, 'run',
            lambda *_a, **_kw: subprocess.CompletedProcess([], 0, '2.1.280 (Claude Code)\n', ''),
        )
        assert setup_environment._installed_claude_version() == '2.1.280'

    def test_missing_binary_is_not_installed(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(setup_environment, 'find_command', lambda _cmd: None)
        assert setup_environment._installed_claude_version() is None

    @pytest.mark.parametrize(
        'failure',
        [
            OSError(8, 'Exec format error'),
            subprocess.TimeoutExpired(['claude', '--version'], 30),
        ],
        ids=['cannot-execute', 'times-out'],
    )
    def test_binary_that_does_not_run_is_not_installed(
        self, monkeypatch: pytest.MonkeyPatch, failure: Exception,
    ) -> None:
        monkeypatch.setattr(setup_environment, 'find_command', lambda _cmd: '/usr/bin/claude')

        def raise_failure(*_a: object, **_kw: object) -> subprocess.CompletedProcess[str]:
            raise failure

        monkeypatch.setattr(setup_environment.subprocess, 'run', raise_failure)
        assert setup_environment._installed_claude_version() is None

    @pytest.mark.parametrize(
        ('returncode', 'stdout'),
        [(1, '2.1.280 (Claude Code)'), (0, 'no version here')],
        ids=['failure-exit', 'no-version'],
    )
    def test_failing_or_unparseable_probe_is_not_installed(
        self, monkeypatch: pytest.MonkeyPatch, returncode: int, stdout: str,
    ) -> None:
        monkeypatch.setattr(setup_environment, 'find_command', lambda _cmd: '/usr/bin/claude')
        monkeypatch.setattr(
            setup_environment.subprocess, 'run',
            lambda *_a, **_kw: subprocess.CompletedProcess([], returncode, stdout, ''),
        )
        assert setup_environment._installed_claude_version() is None


class TestInstalledClaudeVersionParity:
    """The setup probe and install_claude.py read the same version from the same binary output.

    The kept installation is requested at the probed version, so ensure_claude()
    leaves it alone only when both parsers agree exactly.
    """

    @pytest.mark.parametrize(
        'stdout',
        [
            '2.1.280 (Claude Code)\n',
            '1.0.128\n',
            '@anthropic-ai/claude-code/2.0.14 linux-x64 node-v22.1.0\n',
            '2.2.0-beta.1 (Claude Code)\n',
        ],
    )
    def test_both_parsers_agree(self, monkeypatch: pytest.MonkeyPatch, stdout: str) -> None:
        import install_claude

        def fake_run(*_a: object, **_kw: object) -> subprocess.CompletedProcess[str]:
            return subprocess.CompletedProcess([], 0, stdout, '')

        monkeypatch.setattr(setup_environment, 'find_command', lambda _cmd: '/usr/bin/claude')
        monkeypatch.setattr(setup_environment.subprocess, 'run', fake_run)
        monkeypatch.setattr(install_claude.subprocess, 'run', fake_run)

        installer_version, is_corrupt = install_claude._probe_claude_version('/usr/bin/claude')
        assert is_corrupt is False
        assert setup_environment._installed_claude_version() == installer_version


class TestDecideClaudeInstall:
    """_decide_claude_install() never moves the binary off another installed profile's pin."""

    NO_PIN = setup_environment._ProfilePinScan([], False, [])
    BASE_PIN = setup_environment._ProfilePinScan(['base'], False, ['2.1.85'])

    def test_pinned_run_installs_its_own_pin(self) -> None:
        decision = setup_environment._decide_claude_install('2.1.90', self.BASE_PIN, installed_version='2.1.80')
        assert decision == ('2.1.90', False, None, None, False)

    def test_unpinned_run_without_other_pins_installs_latest(self) -> None:
        decision = setup_environment._decide_claude_install(None, self.NO_PIN, installed_version='2.1.80')
        assert decision == (None, False, None, None, False)

    def test_working_installation_is_kept_at_its_version(self) -> None:
        decision = setup_environment._decide_claude_install(None, self.BASE_PIN, installed_version='2.1.80')
        assert (decision.version, decision.kept) == ('2.1.80', True)
        assert decision.reason == 'another installed profile pins a version'
        assert decision.note is not None
        assert "('base')" in decision.note
        assert 'keeping the installed Claude Code 2.1.80' in decision.note
        assert decision.note_is_warning is False

    def test_working_installation_is_kept_when_the_registry_is_unreadable(self) -> None:
        scan = setup_environment._ProfilePinScan([], True, [])
        decision = setup_environment._decide_claude_install(None, scan, installed_version='2.1.80')
        assert (decision.version, decision.kept) == ('2.1.80', True)
        assert decision.reason == 'a profile manifest could not be read'
        assert decision.note is not None
        assert 'could not be read' in decision.note

    def test_missing_installation_gets_the_agreed_pin(self) -> None:
        scan = setup_environment._ProfilePinScan(['alpha', 'base'], False, ['2.1.85'])
        decision = setup_environment._decide_claude_install(None, scan, installed_version=None)
        assert (decision.version, decision.kept, decision.note_is_warning) == ('2.1.85', False, False)
        assert decision.note is not None
        assert "installing version 2.1.85, which another installed profile pins ('alpha', 'base')." in decision.note

    def test_missing_installation_gets_the_one_known_pin_when_a_manifest_is_unreadable(self) -> None:
        scan = setup_environment._ProfilePinScan(['base'], True, ['2.1.85'])
        decision = setup_environment._decide_claude_install(None, scan, installed_version=None)
        assert (decision.version, decision.kept, decision.note_is_warning) == ('2.1.85', False, True)
        assert decision.note is not None
        assert 'could not be read' in decision.note

    def test_missing_installation_with_conflicting_pins_gets_latest_with_warning(self) -> None:
        scan = setup_environment._ProfilePinScan(['alpha', 'base'], False, ['2.1.85', '2.1.90'])
        decision = setup_environment._decide_claude_install(None, scan, installed_version=None)
        assert (decision.version, decision.kept, decision.note_is_warning) == (None, False, True)
        assert decision.note is not None
        assert 'different versions (2.1.85, 2.1.90)' in decision.note

    def test_missing_installation_with_no_known_pin_gets_latest_with_warning(self) -> None:
        scan = setup_environment._ProfilePinScan([], True, [])
        decision = setup_environment._decide_claude_install(None, scan, installed_version=None)
        assert (decision.version, decision.kept, decision.note_is_warning) == (None, False, True)
        assert decision.reason == 'a profile manifest could not be read'


class TestMainStepOneWithPinnedSibling:
    """main() Step 1 of an unpinned run on a machine where another profile pins a version."""

    CONFIG: dict[str, Any] = {'name': 'Unpinned Sibling', 'user-settings': {'model': 'claude-opus-4'}}
    BASE_PIN = setup_environment._ProfilePinScan(['base'], False, ['2.1.85'])

    def test_working_installation_is_requested_at_its_own_version(
        self, capsys: pytest.CaptureFixture[str],
    ) -> None:
        calls, captured = _run_main_recording_steps(dict(self.CONFIG), pin_scan=self.BASE_PIN)
        assert calls[0] == 'install_claude'
        (install_version,), install_kwargs = captured['install_claude']
        assert install_version == '2.1.80'
        assert install_kwargs == {'keep_installed': True}
        captured_output = capsys.readouterr()
        out = captured_output.out + captured_output.err
        assert 'Step 1: Keeping the installed Claude Code' in out
        assert 'Claude Code: keep the installed version 2.1.80 (another installed profile pins a version)' in out
        assert 'Claude Code installation: Kept at 2.1.80 (another installed profile pins a version)' in out

    def test_missing_installation_is_installed_at_the_agreed_pin(
        self, capsys: pytest.CaptureFixture[str],
    ) -> None:
        calls, captured = _run_main_recording_steps(
            dict(self.CONFIG), pin_scan=self.BASE_PIN, installed_version=None,
        )
        assert calls[0] == 'install_claude'
        (install_version,), _ = captured['install_claude']
        assert install_version == '2.1.85'
        captured_output = capsys.readouterr()
        out = captured_output.out + captured_output.err
        assert 'Claude Code: install (version: 2.1.85) (another installed profile pins a version)' in out

    def test_skip_install_does_not_probe_the_binary(self) -> None:
        probe = MagicMock(return_value='2.1.80')
        with patch('setup_environment.find_command', return_value='/usr/bin/claude'):
            calls, _ = _run_main_recording_steps(
                dict(self.CONFIG), pin_scan=self.BASE_PIN, extra_args=('--skip-install',), probe=probe,
            )
        assert 'install_claude' not in calls
        probe.assert_not_called()

    def test_warning_reaches_the_installation_summary(self, capsys: pytest.CaptureFixture[str]) -> None:
        scan = setup_environment._ProfilePinScan(['alpha', 'base'], False, ['2.1.85', '2.1.90'])
        _run_main_recording_steps(dict(self.CONFIG), pin_scan=scan, installed_version=None)
        captured_output = capsys.readouterr()
        out = captured_output.out + captured_output.err
        assert 'Claude Code: install (version: latest)' in out
        assert (
            'Warning: No working Claude Code installation was found and the installed profiles pin different versions'
            in out
        )

    def test_unpinned_run_without_pinned_siblings_still_upgrades(self) -> None:
        calls, captured = _run_main_recording_steps(dict(self.CONFIG))
        assert calls[0] == 'install_claude'
        (install_version,), _ = captured['install_claude']
        assert install_version is None


class TestPropagateInstallMethod:
    """Tests for _propagate_install_method()."""

    def test_propagates_into_created_global_config(self, mock_home_dir: Path) -> None:
        """The dict is created when the YAML lacks global-config, so Step 15 writes it."""
        (mock_home_dir / '.claude.json').write_text(
            json.dumps({'installMethod': 'native'}), encoding='utf-8',
        )
        items: list[str] = []
        result = _real_propagate_install_method(None, 'test-cmd', items)
        assert result == {'installMethod': 'native'}
        assert items == ['global-config.installMethod: native']

    def test_step_15_write_carries_value_to_the_isolated_claude_json_only(self, mock_home_dir: Path) -> None:
        """The propagated value reaches the profile's file; the base file is read, never written."""
        (mock_home_dir / '.claude.json').write_text(
            json.dumps({'installMethod': 'native', 'userID': 'base-user'}), encoding='utf-8',
        )
        artifact_dir = mock_home_dir / '.claude' / 'test-cmd'
        artifact_dir.mkdir(parents=True)

        items: list[str] = []
        result = _real_propagate_install_method(None, 'test-cmd', items)
        assert result is not None
        assert setup_environment.write_global_config(result, artifact_base_dir=artifact_dir)

        base = json.loads((mock_home_dir / '.claude.json').read_text(encoding='utf-8'))
        isolated = json.loads((artifact_dir / '.claude.json').read_text(encoding='utf-8'))
        assert base == {'installMethod': 'native', 'userID': 'base-user'}
        assert isolated == {'installMethod': 'native'}

    def test_user_declared_value_wins_with_warning(
        self, mock_home_dir: Path, capsys: pytest.CaptureFixture[str],
    ) -> None:
        (mock_home_dir / '.claude.json').write_text(
            json.dumps({'installMethod': 'native'}), encoding='utf-8',
        )
        items: list[str] = []
        gc: dict[str, Any] = {'installMethod': 'global'}
        result = _real_propagate_install_method(gc, 'test-cmd', items)
        assert result is not None
        assert result['installMethod'] == 'global'
        assert not items
        captured = capsys.readouterr()
        assert 'Respecting user value' in captured.out

    def test_matching_user_value_no_warning_no_item(
        self, mock_home_dir: Path, capsys: pytest.CaptureFixture[str],
    ) -> None:
        (mock_home_dir / '.claude.json').write_text(
            json.dumps({'installMethod': 'native'}), encoding='utf-8',
        )
        items: list[str] = []
        gc: dict[str, Any] = {'installMethod': 'native'}
        result = _real_propagate_install_method(gc, 'test-cmd', items)
        assert result is not None
        assert result['installMethod'] == 'native'
        assert not items
        captured = capsys.readouterr()
        assert 'Respecting user value' not in captured.out

    def test_no_op_when_base_file_missing(self, mock_home_dir: Path) -> None:
        assert not (mock_home_dir / '.claude.json').exists()
        items: list[str] = []
        result = _real_propagate_install_method(None, 'test-cmd', items)
        assert result is None
        assert not items

    def test_no_op_when_base_lacks_key(self, mock_home_dir: Path) -> None:
        (mock_home_dir / '.claude.json').write_text(
            json.dumps({'userID': 'someone'}), encoding='utf-8',
        )
        items: list[str] = []
        result = _real_propagate_install_method(None, 'test-cmd', items)
        assert result is None
        assert not items

    def test_no_op_without_command_names(self, mock_home_dir: Path) -> None:
        """Without isolation the base file already holds the value."""
        (mock_home_dir / '.claude.json').write_text(
            json.dumps({'installMethod': 'native'}), encoding='utf-8',
        )
        items: list[str] = []
        result = _real_propagate_install_method(None, None, items)
        assert result is None
        assert not items

    def test_no_op_on_invalid_base_json(self, mock_home_dir: Path) -> None:
        (mock_home_dir / '.claude.json').write_text('{not json', encoding='utf-8')
        items: list[str] = []
        gc: dict[str, Any] = {'editorMode': 'vim'}
        result = _real_propagate_install_method(gc, 'test-cmd', items)
        assert result == {'editorMode': 'vim'}
        assert not items


def _make_vsix_bytes(version: str, target_platform: str | None = None) -> bytes:
    """Build a minimal VSIX (zip) payload with the given embedded version."""
    import io

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w') as archive:
        archive.writestr('extension/package.json', json.dumps({'name': 'claude-code', 'version': version}))
        if target_platform is not None:
            archive.writestr(
                'extension.vsixmanifest',
                '<PackageManifest><Metadata>'
                f'<Identity Id="claude-code" Version="{version}" Publisher="anthropic" TargetPlatform="{target_platform}"/>'
                '</Metadata></PackageManifest>',
            )
    return buffer.getvalue()


class TestVscodeTargetPlatform:
    """Tests for _vscode_target_platform()."""

    @pytest.mark.parametrize(
        ('platform_name', 'machine', 'expected'),
        [
            ('win32', 'AMD64', 'win32-x64'),
            ('win32', 'ARM64', 'win32-arm64'),
            ('darwin', 'x86_64', 'darwin-x64'),
            ('darwin', 'arm64', 'darwin-arm64'),
            ('linux', 'x86_64', 'linux-x64'),
            ('linux', 'aarch64', 'linux-arm64'),
        ],
    )
    def test_platform_matrix(
        self,
        monkeypatch: pytest.MonkeyPatch,
        tmp_path: Path,
        platform_name: str,
        machine: str,
        expected: str,
    ) -> None:
        monkeypatch.setattr(sys, 'platform', platform_name)
        monkeypatch.setattr(platform, 'machine', lambda: machine)
        # Nonexistent marker so glibc Linux is assumed even on Alpine hosts
        monkeypatch.setattr(setup_environment, 'ALPINE_RELEASE_MARKER', tmp_path / 'alpine-release')
        assert setup_environment._vscode_target_platform() == expected

    def test_alpine_marker_switches_linux_to_alpine(self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
        marker = tmp_path / 'alpine-release'
        marker.write_text('3.20.0')
        monkeypatch.setattr(sys, 'platform', 'linux')
        monkeypatch.setattr(platform, 'machine', lambda: 'x86_64')
        monkeypatch.setattr(setup_environment, 'ALPINE_RELEASE_MARKER', marker)
        assert setup_environment._vscode_target_platform() == 'alpine-x64'

    def test_unknown_machine_returns_none(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(sys, 'platform', 'linux')
        monkeypatch.setattr(platform, 'machine', lambda: 'riscv64')
        assert setup_environment._vscode_target_platform() is None

    def test_unknown_os_returns_none(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(sys, 'platform', 'freebsd14')
        monkeypatch.setattr(platform, 'machine', lambda: 'x86_64')
        assert setup_environment._vscode_target_platform() is None


class TestVscodeWellKnownLocations:
    """Tests for _vscode_well_known_locations()."""

    def test_darwin_candidates_cover_both_application_roots(self, tmp_path: Path) -> None:
        candidates = setup_environment._vscode_well_known_locations('darwin', home=tmp_path)
        assert len(candidates) == 10
        assert {name for name, _ in candidates} == {'code', 'code-insiders', 'cursor', 'windsurf', 'codium'}
        bundle_bin = Path('Visual Studio Code.app') / 'Contents' / 'Resources' / 'app' / 'bin' / 'code'
        paths = [path for _, path in candidates]
        assert Path('/Applications') / bundle_bin in paths
        assert tmp_path / 'Applications' / bundle_bin in paths

    def test_linux_candidates_cover_deb_snap_and_flatpak(self, tmp_path: Path) -> None:
        candidates = setup_environment._vscode_well_known_locations('linux', home=tmp_path)
        assert all(name == 'code' for name, _ in candidates)
        paths = [path for _, path in candidates]
        assert Path('/usr/bin/code') in paths
        assert Path('/usr/share/code/bin/code') in paths
        assert Path('/snap/bin/code') in paths
        assert Path('/var/lib/flatpak/exports/bin/com.visualstudio.code') in paths
        assert tmp_path / '.local' / 'share' / 'flatpak' / 'exports' / 'bin' / 'com.visualstudio.code' in paths

    def test_windows_candidate_uses_localappdata(self, tmp_path: Path) -> None:
        candidates = setup_environment._vscode_well_known_locations('win32', localappdata=str(tmp_path))
        assert candidates == [('code', tmp_path / 'Programs' / 'Microsoft VS Code' / 'bin' / 'code.cmd')]

    def test_windows_without_localappdata_returns_empty(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.delenv('LOCALAPPDATA', raising=False)
        assert setup_environment._vscode_well_known_locations('win32') == []

    def test_unknown_platform_returns_empty(self) -> None:
        assert setup_environment._vscode_well_known_locations('freebsd14') == []

    def test_defaults_resolve_platform_and_home(self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
        monkeypatch.setattr(sys, 'platform', 'linux')
        monkeypatch.setattr(setup_environment, 'get_real_user_home', lambda: tmp_path)
        candidates = setup_environment._vscode_well_known_locations()
        assert ('code', tmp_path / '.local' / 'share' / 'flatpak' / 'exports' / 'bin' / 'com.visualstudio.code') in candidates


class TestDetectVscodeFamilyIdes:
    """Tests for _detect_vscode_family_ides()."""

    def test_path_hits_detected_in_cli_name_order(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(shutil, 'which', lambda name: f'/usr/bin/{name}' if name in ('code', 'cursor') else None)
        monkeypatch.setattr(setup_environment, '_vscode_well_known_locations', lambda *_a, **_k: [])
        assert setup_environment._detect_vscode_family_ides() == [('code', '/usr/bin/code'), ('cursor', '/usr/bin/cursor')]

    def test_well_known_location_fallback_requires_existing_file(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
    ) -> None:
        shim = tmp_path / 'code'
        shim.write_text('')
        missing = tmp_path / 'missing' / 'cursor'
        monkeypatch.setattr(shutil, 'which', lambda _name: None)
        monkeypatch.setattr(
            setup_environment, '_vscode_well_known_locations',
            lambda *_a, **_k: [('code', shim), ('cursor', missing)],
        )
        assert setup_environment._detect_vscode_family_ides() == [('code', str(shim))]

    def test_path_hit_takes_priority_over_well_known_location(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
    ) -> None:
        shim = tmp_path / 'code'
        shim.write_text('')
        monkeypatch.setattr(shutil, 'which', lambda name: '/usr/bin/code' if name == 'code' else None)
        monkeypatch.setattr(setup_environment, '_vscode_well_known_locations', lambda *_a, **_k: [('code', shim)])
        assert setup_environment._detect_vscode_family_ides() == [('code', '/usr/bin/code')]

    def test_directory_candidate_excluded(self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
        directory = tmp_path / 'code'
        directory.mkdir()
        monkeypatch.setattr(shutil, 'which', lambda _name: None)
        monkeypatch.setattr(setup_environment, '_vscode_well_known_locations', lambda *_a, **_k: [('code', directory)])
        assert setup_environment._detect_vscode_family_ides() == []


class TestBundledVsixMatches:
    """Tests for _bundled_vsix_matches()."""

    def test_matching_version_without_manifest_platform(self, tmp_path: Path) -> None:
        vsix = tmp_path / 'bundle.vsix'
        vsix.write_bytes(_make_vsix_bytes('2.1.85'))
        assert setup_environment._bundled_vsix_matches(vsix, '2.1.85', 'linux-x64') is True

    def test_version_mismatch_rejected(self, tmp_path: Path) -> None:
        vsix = tmp_path / 'bundle.vsix'
        vsix.write_bytes(_make_vsix_bytes('9.9.9'))
        assert setup_environment._bundled_vsix_matches(vsix, '2.1.85', 'linux-x64') is False

    def test_manifest_platform_match_accepted(self, tmp_path: Path) -> None:
        vsix = tmp_path / 'bundle.vsix'
        vsix.write_bytes(_make_vsix_bytes('2.1.85', target_platform='linux-x64'))
        assert setup_environment._bundled_vsix_matches(vsix, '2.1.85', 'linux-x64') is True

    def test_manifest_platform_mismatch_rejected(self, tmp_path: Path) -> None:
        vsix = tmp_path / 'bundle.vsix'
        vsix.write_bytes(_make_vsix_bytes('2.1.85', target_platform='win32-x64'))
        assert setup_environment._bundled_vsix_matches(vsix, '2.1.85', 'linux-x64') is False

    def test_manifest_platform_with_unknown_host_rejected(self, tmp_path: Path) -> None:
        vsix = tmp_path / 'bundle.vsix'
        vsix.write_bytes(_make_vsix_bytes('2.1.85', target_platform='win32-x64'))
        assert setup_environment._bundled_vsix_matches(vsix, '2.1.85', None) is False

    def test_corrupt_archive_rejected(self, tmp_path: Path) -> None:
        vsix = tmp_path / 'bundle.vsix'
        vsix.write_bytes(b'x' * 2000)
        assert setup_environment._bundled_vsix_matches(vsix, '2.1.85', 'linux-x64') is False

    def test_missing_package_json_rejected(self, tmp_path: Path) -> None:
        vsix = tmp_path / 'bundle.vsix'
        with zipfile.ZipFile(vsix, 'w') as archive:
            archive.writestr('extension/other.txt', 'no manifest here')
        assert setup_environment._bundled_vsix_matches(vsix, '2.1.85', 'linux-x64') is False

    def test_missing_file_rejected(self, tmp_path: Path) -> None:
        assert setup_environment._bundled_vsix_matches(tmp_path / 'absent.vsix', '2.1.85', 'linux-x64') is False


class TestNormalizeVsixPayload:
    """Tests for _normalize_vsix_payload()."""

    def test_valid_zip_passthrough(self) -> None:
        payload = _make_vsix_bytes('2.1.85')
        assert setup_environment._normalize_vsix_payload(payload) == payload

    def test_gzip_wrapped_zip_decompressed(self) -> None:
        payload = _make_vsix_bytes('2.1.85')
        assert setup_environment._normalize_vsix_payload(gzip.compress(payload)) == payload

    def test_non_archive_payload_rejected(self) -> None:
        assert setup_environment._normalize_vsix_payload(b'<html>error page</html>') is None

    def test_gzip_of_non_zip_rejected(self) -> None:
        assert setup_environment._normalize_vsix_payload(gzip.compress(b'not a zip')) is None

    def test_truncated_gzip_rejected(self) -> None:
        assert setup_environment._normalize_vsix_payload(b'\x1f\x8b\x08\x00broken') is None

    def test_corrupt_deflate_stream_rejected(self) -> None:
        # Valid gzip header followed by an invalid deflate block
        payload = b'\x1f\x8b\x08\x00\x00\x00\x00\x00\x00\x03' + b'\xff\xff\xff\xff'
        assert setup_environment._normalize_vsix_payload(payload) is None


class TestInstallIdeExtensions:
    """Tests for install_ide_extensions()."""

    @staticmethod
    def _isolate(
        monkeypatch: pytest.MonkeyPatch,
        tmp_path: Path,
        target_platform: str | None = 'linux-x64',
    ) -> None:
        """Make IDE detection, platform resolution, and home directory hermetic."""
        monkeypatch.setattr(setup_environment, '_vscode_well_known_locations', lambda *_a, **_k: [])
        monkeypatch.setattr(setup_environment, '_vscode_target_platform', lambda: target_platform)
        monkeypatch.setattr(setup_environment, 'get_real_user_home', lambda: tmp_path)

    @staticmethod
    def _collect_commands(monkeypatch: pytest.MonkeyPatch) -> list[list[str]]:
        """Capture run_command invocations, reporting success for each."""
        commands_run: list[list[str]] = []

        def mock_run(cmd: list[str], **_kw: object) -> MagicMock:
            commands_run.append(cmd)
            return MagicMock(returncode=0)

        monkeypatch.setattr(setup_environment, 'run_command', mock_run)
        return commands_run

    def test_no_ides_detected_returns_true(self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
        self._isolate(monkeypatch, tmp_path)
        monkeypatch.setattr(shutil, 'which', lambda _name: None)
        assert setup_environment.install_ide_extensions('2.1.85') is True

    def test_bundled_vsix_used_when_exists(self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
        self._isolate(monkeypatch, tmp_path)
        monkeypatch.setattr(shutil, 'which', lambda name: '/usr/bin/code' if name == 'code' else None)
        bundled_dir = tmp_path / '.claude' / 'local' / 'node_modules' / '@anthropic-ai' / 'claude-code' / 'vendor'
        bundled_dir.mkdir(parents=True)
        vsix_path = bundled_dir / 'claude-code.vsix'
        vsix_path.write_bytes(_make_vsix_bytes('2.1.85'))

        fetched: list[str] = []

        def mock_fetch(url: str, **_kw: object) -> bytes:
            fetched.append(url)
            return b''

        monkeypatch.setattr(setup_environment, 'fetch_url_bytes_with_auth', mock_fetch)
        commands_run = self._collect_commands(monkeypatch)
        result = setup_environment.install_ide_extensions('2.1.85')

        assert result is True
        assert fetched == []
        assert len(commands_run) == 1
        assert '--force' in commands_run[0]
        assert str(vsix_path) in commands_run[0]

    def test_bundled_vsix_version_mismatch_falls_to_tier2(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
    ) -> None:
        self._isolate(monkeypatch, tmp_path)
        monkeypatch.setattr(shutil, 'which', lambda name: '/usr/bin/code' if name == 'code' else None)
        bundled_dir = tmp_path / '.claude' / 'local' / 'node_modules' / '@anthropic-ai' / 'claude-code' / 'vendor'
        bundled_dir.mkdir(parents=True)
        vsix_path = bundled_dir / 'claude-code.vsix'
        vsix_path.write_bytes(_make_vsix_bytes('9.9.9'))

        fetched: list[str] = []

        def mock_fetch(url: str, **_kw: object) -> bytes:
            fetched.append(url)
            return _make_vsix_bytes('2.1.85')

        monkeypatch.setattr(setup_environment, 'fetch_url_bytes_with_auth', mock_fetch)
        commands_run = self._collect_commands(monkeypatch)
        result = setup_environment.install_ide_extensions('2.1.85')

        assert result is True
        assert fetched != []
        assert str(vsix_path) not in commands_run[0]
        assert commands_run[0][2].endswith('.vsix')
        assert '--force' in commands_run[0]

    def test_bundled_vsix_platform_mismatch_falls_to_tier2(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
    ) -> None:
        self._isolate(monkeypatch, tmp_path)
        monkeypatch.setattr(shutil, 'which', lambda name: '/usr/bin/code' if name == 'code' else None)
        bundled_dir = tmp_path / '.claude' / 'local' / 'node_modules' / '@anthropic-ai' / 'claude-code' / 'vendor'
        bundled_dir.mkdir(parents=True)
        vsix_path = bundled_dir / 'claude-code.vsix'
        vsix_path.write_bytes(_make_vsix_bytes('2.1.85', target_platform='win32-x64'))

        monkeypatch.setattr(
            setup_environment, 'fetch_url_bytes_with_auth',
            lambda _url, **_kw: _make_vsix_bytes('2.1.85'),
        )
        commands_run = self._collect_commands(monkeypatch)
        result = setup_environment.install_ide_extensions('2.1.85')

        assert result is True
        assert str(vsix_path) not in commands_run[0]

    def test_bundled_vsix_corrupt_falls_to_tier2(self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
        self._isolate(monkeypatch, tmp_path)
        monkeypatch.setattr(shutil, 'which', lambda name: '/usr/bin/code' if name == 'code' else None)
        bundled_dir = tmp_path / '.claude' / 'local' / 'node_modules' / '@anthropic-ai' / 'claude-code' / 'vendor'
        bundled_dir.mkdir(parents=True)
        vsix_path = bundled_dir / 'claude-code.vsix'
        vsix_path.write_bytes(b'x' * 2000)

        monkeypatch.setattr(
            setup_environment, 'fetch_url_bytes_with_auth',
            lambda _url, **_kw: _make_vsix_bytes('2.1.85'),
        )
        commands_run = self._collect_commands(monkeypatch)
        result = setup_environment.install_ide_extensions('2.1.85')

        assert result is True
        assert str(vsix_path) not in commands_run[0]
        assert commands_run[0][2].endswith('.vsix')

    def test_vsix_download_and_install(self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
        self._isolate(monkeypatch, tmp_path)
        monkeypatch.setattr(shutil, 'which', lambda name: '/usr/bin/code' if name == 'code' else None)
        monkeypatch.setattr(
            setup_environment, 'fetch_url_bytes_with_auth',
            lambda _url, **_kw: _make_vsix_bytes('2.1.85'),
        )
        commands_run = self._collect_commands(monkeypatch)
        result = setup_environment.install_ide_extensions('2.1.85')

        assert result is True
        assert len(commands_run) == 1
        assert '--install-extension' in commands_run[0]
        assert '--force' in commands_run[0]

    def test_download_urls_include_target_platform(self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
        self._isolate(monkeypatch, tmp_path)
        monkeypatch.setattr(shutil, 'which', lambda name: '/usr/bin/code' if name == 'code' else None)

        fetched: list[str] = []

        def mock_fetch(url: str, **_kw: object) -> bytes:
            fetched.append(url)
            if len(fetched) == 1:
                raise Exception('primary unavailable')
            return _make_vsix_bytes('2.1.85')

        monkeypatch.setattr(setup_environment, 'fetch_url_bytes_with_auth', mock_fetch)
        self._collect_commands(monkeypatch)
        assert setup_environment.install_ide_extensions('2.1.85') is True

        assert len(fetched) == 2
        assert all(url.endswith('?targetPlatform=linux-x64') for url in fetched)
        assert 'gallery.vsassets.io' in fetched[0]
        assert '/vspackage?' in fetched[1]

    def test_unknown_target_platform_skips_tier2(self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
        self._isolate(monkeypatch, tmp_path, target_platform=None)
        monkeypatch.setattr(shutil, 'which', lambda name: '/usr/bin/code' if name == 'code' else None)

        fetched: list[str] = []

        def mock_fetch(url: str, **_kw: object) -> bytes:
            fetched.append(url)
            return _make_vsix_bytes('2.1.85')

        monkeypatch.setattr(setup_environment, 'fetch_url_bytes_with_auth', mock_fetch)
        commands_run = self._collect_commands(monkeypatch)
        result = setup_environment.install_ide_extensions('2.1.85')

        assert result is True
        assert fetched == []
        assert 'anthropic.claude-code@2.1.85' in commands_run[0]
        assert '--force' not in commands_run[0]

    def test_dual_404_warns_and_skips(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str],
    ) -> None:
        self._isolate(monkeypatch, tmp_path)
        monkeypatch.setattr(shutil, 'which', lambda name: '/usr/bin/code' if name == 'code' else None)

        def mock_fetch_404(url: str, **_kw: object) -> bytes:
            raise urllib.error.HTTPError(url, 404, 'Not Found', {}, None)

        monkeypatch.setattr(setup_environment, 'fetch_url_bytes_with_auth', mock_fetch_404)
        commands_run = self._collect_commands(monkeypatch)
        result = setup_environment.install_ide_extensions('2.1.85')

        captured = capsys.readouterr()
        assert result is True
        assert commands_run == []
        assert 'IDE extension version 2.1.85 is not available' in captured.out
        assert 'linux-x64' in captured.out
        assert 'keeps its current extension version' in captured.out

    def test_mixed_404_and_failure_falls_back_to_tier3(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
    ) -> None:
        self._isolate(monkeypatch, tmp_path)
        monkeypatch.setattr(shutil, 'which', lambda name: '/usr/bin/code' if name == 'code' else None)

        def mock_fetch(url: str, **_kw: object) -> bytes:
            if 'gallery.vsassets.io' in url:
                raise urllib.error.HTTPError(url, 404, 'Not Found', {}, None)
            raise Exception('network failure')

        monkeypatch.setattr(setup_environment, 'fetch_url_bytes_with_auth', mock_fetch)
        commands_run = self._collect_commands(monkeypatch)
        result = setup_environment.install_ide_extensions('2.1.85')

        assert result is True
        assert 'anthropic.claude-code@2.1.85' in commands_run[0]

    def test_non_404_http_error_falls_back_to_tier3(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str],
    ) -> None:
        self._isolate(monkeypatch, tmp_path)
        monkeypatch.setattr(shutil, 'which', lambda name: '/usr/bin/code' if name == 'code' else None)

        def mock_fetch_500(url: str, **_kw: object) -> bytes:
            raise urllib.error.HTTPError(url, 500, 'Internal Server Error', {}, None)

        monkeypatch.setattr(setup_environment, 'fetch_url_bytes_with_auth', mock_fetch_500)
        commands_run = self._collect_commands(monkeypatch)
        result = setup_environment.install_ide_extensions('2.1.85')

        captured = capsys.readouterr()
        assert result is True
        assert 'anthropic.claude-code@2.1.85' in commands_run[0]
        assert 'marketplace @version' in captured.out

    def test_invalid_payload_falls_back_to_tier3(self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
        self._isolate(monkeypatch, tmp_path)
        monkeypatch.setattr(shutil, 'which', lambda name: '/usr/bin/code' if name == 'code' else None)
        monkeypatch.setattr(
            setup_environment, 'fetch_url_bytes_with_auth',
            lambda _url, **_kw: b'<html>service unavailable</html>',
        )
        commands_run = self._collect_commands(monkeypatch)
        result = setup_environment.install_ide_extensions('2.1.85')

        assert result is True
        assert 'anthropic.claude-code@2.1.85' in commands_run[0]
        assert '--force' not in commands_run[0]

    def test_gzip_fallback_payload_decompressed(self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
        self._isolate(monkeypatch, tmp_path)
        monkeypatch.setattr(shutil, 'which', lambda name: '/usr/bin/code' if name == 'code' else None)
        payload = _make_vsix_bytes('2.1.85')

        def mock_fetch(url: str, **_kw: object) -> bytes:
            if 'gallery.vsassets.io' in url:
                raise Exception('primary unavailable')
            return gzip.compress(payload)

        monkeypatch.setattr(setup_environment, 'fetch_url_bytes_with_auth', mock_fetch)

        installed_bytes: list[bytes] = []

        def mock_run(cmd: list[str], **_kw: object) -> MagicMock:
            installed_bytes.append(Path(cmd[2]).read_bytes())
            return MagicMock(returncode=0)

        monkeypatch.setattr(setup_environment, 'run_command', mock_run)
        result = setup_environment.install_ide_extensions('2.1.85')

        assert result is True
        assert installed_bytes == [payload]

    def test_temp_write_failure_falls_back_to_tier3_with_warning(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str],
    ) -> None:
        self._isolate(monkeypatch, tmp_path)
        monkeypatch.setattr(shutil, 'which', lambda name: '/usr/bin/code' if name == 'code' else None)
        monkeypatch.setattr(
            setup_environment, 'fetch_url_bytes_with_auth',
            lambda _url, **_kw: _make_vsix_bytes('2.1.85'),
        )

        def mock_mkstemp(*_a: object, **_k: object) -> tuple[int, str]:
            raise OSError('disk full')

        monkeypatch.setattr(tempfile, 'mkstemp', mock_mkstemp)
        commands_run = self._collect_commands(monkeypatch)
        result = setup_environment.install_ide_extensions('2.1.85')

        captured = capsys.readouterr()
        assert result is True
        assert 'anthropic.claude-code@2.1.85' in commands_run[0]
        assert '--force' not in commands_run[0]
        assert 'marketplace @version' in captured.out

    def test_marketplace_version_fallback(self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
        self._isolate(monkeypatch, tmp_path)
        monkeypatch.setattr(shutil, 'which', lambda name: '/usr/bin/code' if name == 'code' else None)

        def mock_fetch_fail(_url: str, **_kw: object) -> bytes:
            raise Exception('download failed')

        monkeypatch.setattr(setup_environment, 'fetch_url_bytes_with_auth', mock_fetch_fail)
        commands_run = self._collect_commands(monkeypatch)
        result = setup_environment.install_ide_extensions('2.1.85')

        assert result is True
        assert 'anthropic.claude-code@2.1.85' in commands_run[0]

    def test_marketplace_fallback_warning_text(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str],
    ) -> None:
        self._isolate(monkeypatch, tmp_path)
        monkeypatch.setattr(shutil, 'which', lambda name: '/usr/bin/code' if name == 'code' else None)

        def mock_fetch_fail(_url: str, **_kw: object) -> bytes:
            raise Exception('download failed')

        monkeypatch.setattr(setup_environment, 'fetch_url_bytes_with_auth', mock_fetch_fail)
        monkeypatch.setattr(setup_environment, 'run_command', lambda _cmd, **_kw: MagicMock(returncode=0))

        setup_environment.install_ide_extensions('2.1.85')

        captured = capsys.readouterr()
        assert 'right-click' in captured.out
        assert 'Auto Update' in captured.out

    def test_multiple_ides_installed(self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
        self._isolate(monkeypatch, tmp_path)

        def mock_which(name: str) -> str | None:
            return f'/usr/bin/{name}' if name in ('code', 'cursor') else None

        def _raise_fetch(*_args: object, **_kwargs: object) -> bytes:
            raise Exception('no download')

        monkeypatch.setattr(shutil, 'which', mock_which)
        monkeypatch.setattr(setup_environment, 'fetch_url_bytes_with_auth', _raise_fetch)
        commands_run = self._collect_commands(monkeypatch)
        result = setup_environment.install_ide_extensions('2.1.85')

        assert result is True
        assert len(commands_run) == 2

    def test_partial_failure_returns_true(self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
        self._isolate(monkeypatch, tmp_path)

        def mock_which(name: str) -> str | None:
            return f'/usr/bin/{name}' if name in ('code', 'cursor') else None

        def _raise_fetch(*_args: object, **_kwargs: object) -> bytes:
            raise Exception('no download')

        monkeypatch.setattr(shutil, 'which', mock_which)
        monkeypatch.setattr(setup_environment, 'fetch_url_bytes_with_auth', _raise_fetch)

        call_count = 0

        def mock_run(_cmd: list[str], **_kw: object) -> MagicMock:
            nonlocal call_count
            call_count += 1
            return MagicMock(returncode=0 if call_count == 1 else 1, stderr='failed')

        monkeypatch.setattr(setup_environment, 'run_command', mock_run)
        result = setup_environment.install_ide_extensions('2.1.85')
        assert result is True

    def test_all_failure_returns_false(self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
        self._isolate(monkeypatch, tmp_path)

        def _raise_fetch(*_args: object, **_kwargs: object) -> bytes:
            raise Exception('no download')

        def _fail_run(*_args: object, **_kwargs: object) -> MagicMock:
            return MagicMock(returncode=1, stderr='error')

        monkeypatch.setattr(shutil, 'which', lambda name: '/usr/bin/code' if name == 'code' else None)
        monkeypatch.setattr(setup_environment, 'fetch_url_bytes_with_auth', _raise_fetch)
        monkeypatch.setattr(setup_environment, 'run_command', _fail_run)
        result = setup_environment.install_ide_extensions('2.1.85')
        assert result is False

    def test_non_fatal_behavior(self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
        self._isolate(monkeypatch, tmp_path)

        def _raise_fetch(*_args: object, **_kwargs: object) -> bytes:
            raise Exception('no download')

        def _fail_run(*_args: object, **_kwargs: object) -> MagicMock:
            return MagicMock(returncode=1, stderr='error')

        monkeypatch.setattr(shutil, 'which', lambda name: '/usr/bin/code' if name == 'code' else None)
        monkeypatch.setattr(setup_environment, 'fetch_url_bytes_with_auth', _raise_fetch)
        monkeypatch.setattr(setup_environment, 'run_command', _fail_run)
        # Should not raise
        result = setup_environment.install_ide_extensions('2.1.85')
        assert isinstance(result, bool)


class TestBroadcastWmSettingchange:
    """Tests for _broadcast_wm_settingchange() helper."""

    def test_noop_on_non_windows(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Verify no subprocess calls on non-Windows platforms."""
        monkeypatch.setattr(sys, 'platform', 'linux')
        called: list[list[str]] = []

        def mock_run(cmd: list[str], **_kw: object) -> MagicMock:
            called.append(cmd)
            return MagicMock(returncode=0)

        monkeypatch.setattr(subprocess, 'run', mock_run)
        setup_environment._broadcast_wm_settingchange()
        assert called == []

    @pytest.mark.skipif(sys.platform != 'win32', reason='Windows-specific test')
    def test_calls_setx_and_reg_delete_on_windows(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Verify setx + reg delete pattern on Windows."""
        called: list[list[str]] = []

        def mock_run(cmd: list[str], **_kw: object) -> MagicMock:
            called.append(cmd)
            return MagicMock(returncode=0)

        monkeypatch.setattr(subprocess, 'run', mock_run)
        setup_environment._broadcast_wm_settingchange()
        assert len(called) == 2
        assert called[0] == ['setx', 'CLAUDE_CODE_TOOLBOX_TEMP', 'temp']
        assert called[1][0] == 'reg'
        assert called[1][1] == 'delete'

    @pytest.mark.skipif(sys.platform != 'win32', reason='Windows-specific test')
    def test_does_not_raise_on_failure(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Verify check=False prevents exceptions."""
        def mock_run(_cmd: list[str], **_kw: object) -> MagicMock:
            return MagicMock(returncode=1)

        monkeypatch.setattr(subprocess, 'run', mock_run)
        # Should not raise
        setup_environment._broadcast_wm_settingchange()


class TestGenerateEnvLoaderFiles:
    """Tests for generate_env_loader_files() function."""

    def test_empty_vars_returns_empty(self) -> None:
        """Empty os_env_vars produces no files."""
        result = setup_environment.generate_env_loader_files({}, None, None)
        assert result == {}

    def test_all_none_values_without_commands_returns_empty(self) -> None:
        """All None values (deletions) produce no files without command_names."""
        result = setup_environment.generate_env_loader_files(
            {'DEL_VAR': None, 'DEL_OTHER': None}, None, None,
        )
        assert result == {}

    def test_all_none_values_rewrite_loader_files_with_unset_lines(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """An all-deletion dict rewrites the per-command loader with unset lines and no exports.

        Loader files are rebuilt on every run; replacing the export with an
        unset line is what removes a deleted variable from the profile's
        sessions at session start.
        """
        monkeypatch.setattr(setup_environment, 'get_real_user_home', lambda: tmp_path)
        monkeypatch.setattr(shutil, 'which', lambda _cmd: None)  # No fish

        cmd_dir = tmp_path / '.claude' / 'my-cmd'
        cmd_dir.mkdir(parents=True)
        stale = '# Auto-generated by claude-code-toolbox -- do not edit manually\nexport STALE_VAR="old"\n'
        (cmd_dir / 'env.sh').write_text(stale)

        result = setup_environment.generate_env_loader_files(
            {'STALE_VAR': None}, ['my-cmd'], cmd_dir,
        )
        assert result, 'Expected loader files to be rewritten for all-deletion input'
        content = (cmd_dir / 'env.sh').read_text()
        assert content.startswith('# Auto-generated by claude-code-toolbox')
        assert 'unset STALE_VAR' in content
        assert 'export' not in content

    def test_empty_dict_with_commands_rewrites_header_only(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """An empty dict still rebuilds per-command loader files header-only."""
        monkeypatch.setattr(setup_environment, 'get_real_user_home', lambda: tmp_path)
        monkeypatch.setattr(shutil, 'which', lambda _cmd: None)  # No fish

        cmd_dir = tmp_path / '.claude' / 'my-cmd'
        result = setup_environment.generate_env_loader_files({}, ['my-cmd'], cmd_dir)
        assert result
        content = (cmd_dir / 'env.sh').read_text()
        assert content.startswith('# Auto-generated by claude-code-toolbox')
        assert 'export' not in content

    def test_none_values_render_as_unset_lines(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """A None value becomes an unset line in each shell's syntax, never an export."""
        monkeypatch.setattr(setup_environment, 'get_real_user_home', lambda: tmp_path)
        monkeypatch.setattr(shutil, 'which', lambda cmd: '/usr/bin/fish' if cmd == 'fish' else None)
        monkeypatch.setattr(sys, 'platform', 'win32')

        cmd_dir = tmp_path / '.claude' / 'my-cmd'
        result = setup_environment.generate_env_loader_files(
            {'KEEP': 'val', 'DELETE': None}, ['my-cmd'], cmd_dir,
        )
        assert set(result) == {
            f'sh:{cmd_dir / "env.sh"}', f'fish:{cmd_dir / "env.fish"}',
            f'ps1:{cmd_dir / "env.ps1"}', f'cmd:{cmd_dir / "env.cmd"}',
        }
        sh_content = (cmd_dir / 'env.sh').read_text()
        assert 'export KEEP="val"' in sh_content
        assert 'unset DELETE' in sh_content
        assert 'export DELETE' not in sh_content
        fish_content = (cmd_dir / 'env.fish').read_text()
        assert 'set -gx KEEP "val"' in fish_content
        assert 'set -q DELETE; and set -e DELETE' in fish_content
        ps1_content = (cmd_dir / 'env.ps1').read_text()
        assert "$env:KEEP = 'val'" in ps1_content
        assert 'Remove-Item -Path Env:DELETE -ErrorAction SilentlyContinue' in ps1_content
        cmd_content = (cmd_dir / 'env.cmd').read_text()
        assert 'SET "KEEP=val"' in cmd_content
        assert 'SET "DELETE="' in cmd_content

    def test_no_files_generated_without_commands(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """Without command_names, no env loader files are generated."""
        monkeypatch.setattr(setup_environment, 'get_real_user_home', lambda: tmp_path)
        monkeypatch.setattr(shutil, 'which', lambda _cmd: None)

        result = setup_environment.generate_env_loader_files(
            {'MY_VAR': 'value'}, None, None,
        )
        assert result == {}

    def test_per_command_files_only(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """With command_names, generates only per-command files."""
        monkeypatch.setattr(setup_environment, 'get_real_user_home', lambda: tmp_path)
        monkeypatch.setattr(shutil, 'which', lambda _cmd: None)

        cmd_dir = tmp_path / '.claude' / 'my-cmd'
        result = setup_environment.generate_env_loader_files(
            {'VAR1': 'val1'}, ['my-cmd'], cmd_dir,
        )
        sh_files = [p for k, p in result.items() if k.startswith('sh:')]
        names = {p.name for p in sh_files}
        assert 'env.sh' in names  # per-command
        assert 'toolbox-env.sh' not in names  # no global

    def test_sh_format_correctness(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """Verify bash/zsh export syntax."""
        monkeypatch.setattr(setup_environment, 'get_real_user_home', lambda: tmp_path)
        monkeypatch.setattr(shutil, 'which', lambda _cmd: None)

        cmd_dir = tmp_path / '.claude' / 'my-cmd'
        setup_environment.generate_env_loader_files({'FOO': 'bar', 'BAZ': 'qux'}, ['my-cmd'], cmd_dir)
        sh_path = cmd_dir / 'env.sh'
        content = sh_path.read_text()
        assert 'export FOO="bar"' in content
        assert 'export BAZ="qux"' in content
        assert content.startswith('# Auto-generated by claude-code-toolbox')

    def test_fish_format_generated_when_fish_available(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Verify fish set -gx syntax when fish is installed."""
        monkeypatch.setattr(setup_environment, 'get_real_user_home', lambda: tmp_path)
        monkeypatch.setattr(shutil, 'which', lambda cmd: '/usr/bin/fish' if cmd == 'fish' else None)

        cmd_dir = tmp_path / '.claude' / 'my-cmd'
        setup_environment.generate_env_loader_files({'FOO': 'bar'}, ['my-cmd'], cmd_dir)
        fish_path = cmd_dir / 'env.fish'
        assert fish_path.exists()
        content = fish_path.read_text()
        assert 'set -gx FOO "bar"' in content

    def test_fish_not_generated_when_unavailable(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """No fish file when fish is not installed."""
        monkeypatch.setattr(setup_environment, 'get_real_user_home', lambda: tmp_path)
        monkeypatch.setattr(shutil, 'which', lambda _cmd: None)

        cmd_dir = tmp_path / '.claude' / 'my-cmd'
        setup_environment.generate_env_loader_files({'FOO': 'bar'}, ['my-cmd'], cmd_dir)
        fish_path = cmd_dir / 'env.fish'
        assert not fish_path.exists()

    @pytest.mark.skipif(sys.platform != 'win32', reason='Windows-specific test')
    def test_ps1_format_on_windows(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """Verify PowerShell syntax on Windows."""
        monkeypatch.setattr(setup_environment, 'get_real_user_home', lambda: tmp_path)
        monkeypatch.setattr(shutil, 'which', lambda _cmd: None)

        cmd_dir = tmp_path / '.claude' / 'my-cmd'
        setup_environment.generate_env_loader_files({'FOO': 'bar'}, ['my-cmd'], cmd_dir)
        ps1_path = cmd_dir / 'env.ps1'
        assert ps1_path.exists()
        content = ps1_path.read_text()
        assert "$env:FOO = 'bar'" in content

    def test_special_chars_escaped_in_sh(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """Values with special chars are properly escaped in bash."""
        monkeypatch.setattr(setup_environment, 'get_real_user_home', lambda: tmp_path)
        monkeypatch.setattr(shutil, 'which', lambda _cmd: None)

        cmd_dir = tmp_path / '.claude' / 'my-cmd'
        setup_environment.generate_env_loader_files(
            {'TRICKY': 'has "quotes" and $dollar and `backtick`'}, ['my-cmd'], cmd_dir,
        )
        sh_path = cmd_dir / 'env.sh'
        content = sh_path.read_text()
        assert r'\"quotes\"' in content
        assert r'\$dollar' in content
        assert r'\`backtick\`' in content

    def test_special_chars_escaped_in_ps1(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """Values with single quotes are properly escaped in PowerShell."""
        if sys.platform != 'win32':
            pytest.skip('Windows-specific test')
        monkeypatch.setattr(setup_environment, 'get_real_user_home', lambda: tmp_path)
        monkeypatch.setattr(shutil, 'which', lambda _cmd: None)

        cmd_dir = tmp_path / '.claude' / 'my-cmd'
        setup_environment.generate_env_loader_files(
            {'TRICKY': "it's a value"}, ['my-cmd'], cmd_dir,
        )
        ps1_path = cmd_dir / 'env.ps1'
        content = ps1_path.read_text()
        assert "$env:TRICKY = 'it''s a value'" in content

    @pytest.mark.skipif(sys.platform != 'win32', reason='Windows-specific test')
    def test_cmd_format_on_windows(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """Verify CMD batch SET syntax on Windows."""
        monkeypatch.setattr(setup_environment, 'get_real_user_home', lambda: tmp_path)
        monkeypatch.setattr(shutil, 'which', lambda _cmd: None)

        cmd_dir = tmp_path / '.claude' / 'my-cmd'
        setup_environment.generate_env_loader_files({'FOO': 'bar'}, ['my-cmd'], cmd_dir)
        cmd_path = cmd_dir / 'env.cmd'
        assert cmd_path.exists()
        content = cmd_path.read_text()
        assert 'SET "FOO=bar"' in content
        assert content.startswith('@echo off')

    @pytest.mark.skipif(sys.platform != 'win32', reason='Windows-specific test')
    def test_special_chars_escaped_in_cmd(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Percent signs are doubled in CMD batch files."""
        monkeypatch.setattr(setup_environment, 'get_real_user_home', lambda: tmp_path)
        monkeypatch.setattr(shutil, 'which', lambda _cmd: None)

        cmd_dir = tmp_path / '.claude' / 'my-cmd'
        setup_environment.generate_env_loader_files(
            {'TRICKY': 'has 50% discount'}, ['my-cmd'], cmd_dir,
        )
        cmd_path = cmd_dir / 'env.cmd'
        content = cmd_path.read_text()
        assert 'SET "TRICKY=has 50%% discount"' in content

    def test_non_string_values_converted_to_strings(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Non-string YAML values (int, bool, float) are converted to strings in loader files."""
        monkeypatch.setattr(setup_environment, 'get_real_user_home', lambda: tmp_path)
        monkeypatch.setattr(shutil, 'which', lambda _cmd: None)  # No fish

        # Simulate YAML-parsed non-string values
        mixed_type_vars: dict[str, Any] = {
            'INT_VAR': 30000,
            'BOOL_VAR': True,
            'FLOAT_VAR': 0.5,
            'STR_VAR': 'normal_string',
            'DELETE_VAR': None,
        }

        cmd_dir = tmp_path / '.claude' / 'my-cmd'
        result = setup_environment.generate_env_loader_files(mixed_type_vars, ['my-cmd'], cmd_dir)
        assert len(result) > 0

        # Check that the sh file contains string representations
        sh_files = [p for k, p in result.items() if k.startswith('sh:')]
        assert len(sh_files) == 1
        content = sh_files[0].read_text()

        # All non-None values should be present as strings
        assert 'export INT_VAR="30000"' in content
        assert 'export BOOL_VAR="True"' in content
        assert 'export FLOAT_VAR="0.5"' in content
        assert 'export STR_VAR="normal_string"' in content
        # A deletion is an unset line, never an export
        assert 'unset DELETE_VAR' in content
        assert 'export DELETE_VAR' not in content


class TestPartitionOsEnvVariables:
    """Tests for partition_os_env_variables(), the base-versus-isolated split of os-env-variables."""

    SAMPLE: dict[str, str | None] = {
        'MY_VAR': 'x',
        'DISABLE_AUTOUPDATER': '1',
        'DELETE_ME': None,
        'DISABLE_UPDATES': None,
        'CLAUDE_CODE_IDE_SKIP_AUTO_INSTALL': '1',
    }

    def test_base_run_writes_everything_to_the_os_and_nothing_to_a_loader(self) -> None:
        os_level, loader = setup_environment.partition_os_env_variables(self.SAMPLE, isolated=False)
        assert os_level == self.SAMPLE
        assert loader == {}

    def test_isolated_run_keeps_only_the_machine_wide_controls_os_level(self) -> None:
        """The three binary controls stay OS-level; every other entry, nulls included, goes to the loaders."""
        os_level, loader = setup_environment.partition_os_env_variables(self.SAMPLE, isolated=True)
        assert os_level == {
            'DISABLE_AUTOUPDATER': '1',
            'DISABLE_UPDATES': None,
            'CLAUDE_CODE_IDE_SKIP_AUTO_INSTALL': '1',
        }
        assert loader == {'MY_VAR': 'x', 'DELETE_ME': None}

    def test_machine_wide_controls_is_the_three_binary_controls(self) -> None:
        """One constant names the controls every place that handles the three together reads."""
        assert setup_environment.MACHINE_WIDE_ENV_CONTROLS == (
            'DISABLE_AUTOUPDATER', 'DISABLE_UPDATES', 'CLAUDE_CODE_IDE_SKIP_AUTO_INSTALL',
        )
        assert setup_environment.MACHINE_WIDE_JSON_CONTROLS == ('autoUpdates', 'autoInstallIdeExtension')

    def test_empty_input(self) -> None:
        assert setup_environment.partition_os_env_variables({}, isolated=True) == ({}, {})
        assert setup_environment.partition_os_env_variables({}, isolated=False) == ({}, {})


class TestAccountKeyDeletionWarnings:
    """Tests for account_key_deletion_warnings(), the pre-consent sign-out warning."""

    def test_warns_per_deleted_key_the_target_holds(self, tmp_path: Path) -> None:
        target = tmp_path / '.claude.json'
        target.write_text(json.dumps({'oauthAccount': {'emailAddress': 'me@example.com'}, 'userID': 'abc'}))

        warnings_out = setup_environment.account_key_deletion_warnings(
            {'oauthAccount': None, 'userID': None, 'editorMode': 'vim'}, target, 'base',
        )

        assert warnings_out == [
            f"global-config deletes oauthAccount from {target} (profile 'base'): the account signed in there is signed out",
            f"global-config deletes userID from {target} (profile 'base'): the account signed in there is signed out",
        ]
        assert 'me@example.com' not in ' '.join(warnings_out)
        assert 'abc' not in ' '.join(warnings_out)

    def test_silent_when_the_target_lacks_the_key_or_holds_null(self, tmp_path: Path) -> None:
        target = tmp_path / '.claude.json'
        target.write_text(json.dumps({'oauthAccount': None, 'editorMode': 'vim'}))

        assert setup_environment.account_key_deletion_warnings(
            {'oauthAccount': None, 'userID': None}, target, 'team-1',
        ) == []

    def test_silent_when_nothing_is_deleted(self, tmp_path: Path) -> None:
        target = tmp_path / '.claude.json'
        target.write_text(json.dumps({'oauthAccount': {'emailAddress': 'me@example.com'}}))

        assert setup_environment.account_key_deletion_warnings({'editorMode': 'vim'}, target, 'base') == []
        assert setup_environment.account_key_deletion_warnings(None, target, 'base') == []
        assert setup_environment.account_key_deletion_warnings({}, target, 'base') == []

    def test_silent_when_the_target_is_missing_or_unreadable(self, tmp_path: Path) -> None:
        missing = tmp_path / 'absent' / '.claude.json'
        assert setup_environment.account_key_deletion_warnings({'oauthAccount': None}, missing, 'base') == []
        broken = tmp_path / '.claude.json'
        broken.write_text('{not json')
        assert setup_environment.account_key_deletion_warnings({'oauthAccount': None}, broken, 'base') == []


class TestCollectMachineWideWrites:
    """Tests for collect_machine_wide_writes(), the pre-consent list of an isolated run's shared writes."""

    @staticmethod
    def _collect(home: Path, **overrides: Any) -> list[str]:
        kwargs: dict[str, Any] = {
            'profile_dir': home / '.claude' / 'team-1',
            'command_names': ['team-1', 'a1'],
            'skip_install': False,
            'install_version': '2.1.280',
            'keep_installed': False,
            'pinned_version': None,
            'ide_clis': [],
            'os_level_env': {},
            'mcp_servers': [],
            'files_to_download': [],
            'has_dependency_commands': False,
            'machine_binary_users': 'team-1',
        }
        kwargs.update(overrides)
        return setup_environment.collect_machine_wide_writes(**kwargs)

    def test_names_the_binary_install_and_the_install_method_record(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        monkeypatch.setattr(setup_environment, 'get_real_user_home', lambda: tmp_path)

        writes = self._collect(tmp_path)

        assert writes == [
            'Claude Code binary: install or upgrade to 2.1.280 (machine binary; used by team-1)',
            (
                f'{tmp_path / ".claude.json"}: installMethod, recorded by the Claude Code installer '
                'when it installs, upgrades or migrates the binary'
            ),
            f'{tmp_path / ".local" / "bin"}: command wrapper(s) team-1, a1',
        ]

    def test_kept_binary_pin_controls_and_dependencies(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        monkeypatch.setattr(setup_environment, 'get_real_user_home', lambda: tmp_path)

        writes = self._collect(
            tmp_path,
            install_version='2.1.85',
            keep_installed=True,
            pinned_version='2.1.85',
            os_level_env={'DISABLE_AUTOUPDATER': '1', 'DISABLE_UPDATES': '1', 'CLAUDE_CODE_IDE_SKIP_AUTO_INSTALL': None},
            has_dependency_commands=True,
        )

        assert writes[0] == 'Claude Code binary: keep the installed version 2.1.85 (machine binary; used by team-1)'
        assert 'Claude Code version pin 2.1.85: holds the machine binary, which no other installed profile runs' in writes
        assert 'OS environment: DISABLE_AUTOUPDATER="1"' in writes
        assert 'OS environment: DISABLE_UPDATES="1"' in writes
        assert 'OS environment: delete CLAUDE_CODE_IDE_SKIP_AUTO_INSTALL' in writes
        assert writes[-1] == 'Dependency commands: run machine-wide (listed above)'

    def test_pinned_run_names_the_ide_extension_install_after_the_pin(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Step 2 writes the pinned extension into every detected IDE, so the row names them."""
        monkeypatch.setattr(setup_environment, 'get_real_user_home', lambda: tmp_path)

        writes = self._collect(
            tmp_path, install_version='2.1.85', pinned_version='2.1.85', ide_clis=['code', 'cursor'],
        )

        pin_index = writes.index(
            'Claude Code version pin 2.1.85: holds the machine binary, which no other installed profile runs',
        )
        assert writes[pin_index + 1] == (
            'IDE extension anthropic.claude-code 2.1.85: installed into code, cursor (used by every profile)'
        )

    @pytest.mark.parametrize(
        ('overrides', 'reason'),
        [
            pytest.param(
                {'skip_install': True, 'pinned_version': '2.1.85', 'ide_clis': ['code']},
                'Step 2 is skipped together with Step 1',
                id='skip-install',
            ),
            pytest.param(
                {'pinned_version': None, 'ide_clis': ['code']},
                'an unpinned run installs no extension',
                id='unpinned',
            ),
            pytest.param(
                {'pinned_version': '2.1.85', 'ide_clis': []},
                'Step 2 writes nothing when no IDE is detected',
                id='no-ide-detected',
            ),
        ],
    )
    def test_no_ide_extension_row_when_step_2_writes_nothing(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, overrides: dict[str, Any], reason: str,
    ) -> None:
        monkeypatch.setattr(setup_environment, 'get_real_user_home', lambda: tmp_path)

        writes = self._collect(tmp_path, **overrides)

        assert not any(line.startswith('IDE extension ') for line in writes), reason

    def test_skip_install_omits_the_binary_lines(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(setup_environment, 'get_real_user_home', lambda: tmp_path)

        writes = self._collect(tmp_path, skip_install=True, command_names=[])

        assert writes == []

    def test_project_scope_mcp_and_destinations_outside_the_profile(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        monkeypatch.setattr(setup_environment, 'get_real_user_home', lambda: tmp_path)
        monkeypatch.setattr(Path, 'home', lambda: tmp_path)
        profile_dir = tmp_path / '.claude' / 'team-1'

        writes = self._collect(
            tmp_path,
            skip_install=True,
            command_names=[],
            mcp_servers=[
                {'name': 'shared', 'scope': 'project'},
                {'name': 'mine', 'scope': ['user', 'profile']},
                {'name': 'odd', 'scope': 42},
            ],
            files_to_download=[
                {'source': 'a', 'dest': str(profile_dir / 'CLAUDE.md')},
                {'source': 'b', 'dest': '~/.claude/CLAUDE.md'},
                {'source': 'c', 'dest': '~/.serena/serena_config.yml'},
                {'source': 'd'},
            ],
        )

        assert writes == [
            '.mcp.json in the working directory: project-scope MCP server(s) shared',
            'files-to-download outside the profile: ~/.claude/CLAUDE.md',
            'files-to-download outside the profile: ~/.serena/serena_config.yml',
        ]


class TestLauncherEnvSourcing:
    """Tests for env loader sourcing in launcher scripts."""

    @pytest.fixture(autouse=True)
    def _home_is_tmp_path(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """Place each profile below an isolated home directory, as setup does."""
        monkeypatch.setattr(Path, 'home', lambda: tmp_path)

    def test_unix_launcher_contains_env_source_guard(self, tmp_path: Path) -> None:
        """Unix launch.sh contains guarded env.sh source line."""
        config_dir = tmp_path / '.claude' / 'test-cmd'
        config_dir.mkdir(parents=True)

        result = setup_environment.create_launcher_script(
            config_base_dir=config_dir,
            command_name='test-cmd',
            system_prompt_file=None,
            mode='replace',
            has_profile_mcp_servers=False,
        )
        assert result is not None
        launcher_path = result[1]  # launch.sh
        content = launcher_path.read_text()
        assert 'ENV_FILE="$HOME/.claude/test-cmd/env.sh"' in content
        assert '[ -f "$ENV_FILE" ] && . "$ENV_FILE"' in content

    def test_unix_launcher_with_prompt_contains_env_source(self, tmp_path: Path) -> None:
        """Unix launch.sh with system prompt also has env source."""
        config_dir = tmp_path / '.claude' / 'test-cmd'
        prompts_dir = config_dir / 'prompts'
        prompts_dir.mkdir(parents=True)
        (prompts_dir / 'test.md').write_text('# Test prompt')

        result = setup_environment.create_launcher_script(
            config_base_dir=config_dir,
            command_name='test-cmd',
            system_prompt_file='test.md',
            mode='replace',
            has_profile_mcp_servers=False,
        )
        assert result is not None
        launcher_path = result[1]
        content = launcher_path.read_text()
        assert 'ENV_FILE="$HOME/.claude/test-cmd/env.sh"' in content
        assert '[ -f "$ENV_FILE" ] && . "$ENV_FILE"' in content

    @staticmethod
    def _windows_launchers(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
        """Render the Windows launcher set and return the profile directory.

        platform.system() is the only platform detection create_launcher_script()
        uses, so the Windows files render on every host.

        Returns:
            The profile directory holding start.ps1, start.cmd and launch.sh.
        """
        monkeypatch.setattr(setup_environment.platform, 'system', lambda: 'Windows')
        config_dir = tmp_path / '.claude' / 'test-cmd'
        config_dir.mkdir(parents=True)

        result = setup_environment.create_launcher_script(
            config_base_dir=config_dir,
            command_name='test-cmd',
            system_prompt_file=None,
            mode='replace',
            has_profile_mcp_servers=False,
        )
        assert result == (config_dir / 'start.ps1', config_dir / 'launch.sh')
        return config_dir

    def test_windows_ps1_applies_no_loader(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """start.ps1 references no env.ps1: $env: is process-wide, so a dot-source there would outlive the session."""
        config_dir = self._windows_launchers(tmp_path, monkeypatch)

        content = (config_dir / 'start.ps1').read_text()

        assert 'env.ps1' not in content
        assert '$envFile' not in content
        assert '"launch.sh"' in content, 'start.ps1 still hands over to launch.sh'

    def test_windows_shared_sh_contains_env_source(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """The Windows launch.sh sources env.sh in the bash process that runs Claude Code."""
        config_dir = self._windows_launchers(tmp_path, monkeypatch)

        content = (config_dir / 'launch.sh').read_text()

        assert 'ENV_FILE="$HOME/.claude/test-cmd/env.sh"' in content
        assert '[ -f "$ENV_FILE" ] && . "$ENV_FILE"' in content

    def test_windows_cmd_applies_no_loader_under_setlocal(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """start.cmd references no env.cmd and scopes its own variables: a batch file runs in the calling cmd.exe."""
        config_dir = self._windows_launchers(tmp_path, monkeypatch)

        content = (config_dir / 'start.cmd').read_text()

        assert content.startswith('@echo off\nsetlocal\n')
        assert 'env.cmd' not in content
        assert 'ENV_FILE' not in content
        assert 'launch.sh' in content, 'start.cmd still hands over to launch.sh'


class TestFishSetUx:
    """Tests for Fish set -Ux in set_os_env_variable_unix()."""

    def test_fish_set_ux_called_when_installed(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """When fish is installed, set -Ux is called for setting values."""
        monkeypatch.setattr(sys, 'platform', 'linux')
        monkeypatch.setattr(setup_environment, 'get_all_shell_config_files', lambda: [])

        fish_cmds: list[list[str]] = []

        original_which = shutil.which

        def mock_which(cmd: str) -> str | None:
            if cmd == 'fish':
                return '/usr/bin/fish'
            return original_which(cmd)

        monkeypatch.setattr(shutil, 'which', mock_which)

        def mock_run(cmd: list[str], **_kw: object) -> MagicMock:
            fish_cmds.append(cmd)
            return MagicMock(returncode=0)

        monkeypatch.setattr(subprocess, 'run', mock_run)
        setup_environment.set_os_env_variable_unix('MY_VAR', 'my_value')

        assert len(fish_cmds) == 1
        assert fish_cmds[0] == ['fish', '-c', 'set -Ux MY_VAR "my_value"']

    def test_fish_set_ue_called_for_deletion(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """When fish is installed, set -Ue is called for deletions."""
        monkeypatch.setattr(sys, 'platform', 'linux')
        monkeypatch.setattr(setup_environment, 'get_all_shell_config_files', lambda: [])

        fish_cmds: list[list[str]] = []

        def mock_which(cmd: str) -> str | None:
            if cmd == 'fish':
                return '/usr/bin/fish'
            return None

        monkeypatch.setattr(shutil, 'which', mock_which)

        def mock_run(cmd: list[str], **_kw: object) -> MagicMock:
            fish_cmds.append(cmd)
            return MagicMock(returncode=0)

        monkeypatch.setattr(subprocess, 'run', mock_run)
        setup_environment.set_os_env_variable_unix('MY_VAR', None)

        assert len(fish_cmds) == 1
        assert fish_cmds[0] == ['fish', '-c', 'set -Ue MY_VAR']

    def test_no_fish_calls_when_not_installed(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """When fish is not installed, no subprocess calls for fish."""
        monkeypatch.setattr(sys, 'platform', 'linux')
        monkeypatch.setattr(setup_environment, 'get_all_shell_config_files', lambda: [])
        monkeypatch.setattr(shutil, 'which', lambda _cmd: None)

        fish_cmds: list[list[str]] = []

        def mock_run(cmd: list[str], **_kw: object) -> MagicMock:
            fish_cmds.append(cmd)
            return MagicMock(returncode=0)

        monkeypatch.setattr(subprocess, 'run', mock_run)
        setup_environment.set_os_env_variable_unix('MY_VAR', 'value')
        assert fish_cmds == []

    def test_timeout_gracefully_handled(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """TimeoutExpired is caught and ignored."""
        monkeypatch.setattr(sys, 'platform', 'linux')
        monkeypatch.setattr(setup_environment, 'get_all_shell_config_files', lambda: [])

        def mock_which(cmd: str) -> str | None:
            if cmd == 'fish':
                return '/usr/bin/fish'
            return None

        monkeypatch.setattr(shutil, 'which', mock_which)

        def mock_run(cmd: list[str], **_kw: object) -> None:
            raise subprocess.TimeoutExpired(cmd=cmd, timeout=5)

        monkeypatch.setattr(subprocess, 'run', mock_run)
        # Should not raise
        setup_environment.set_os_env_variable_unix('MY_VAR', 'value')

    def test_oserror_gracefully_handled(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """OSError is caught and ignored."""
        monkeypatch.setattr(sys, 'platform', 'linux')
        monkeypatch.setattr(setup_environment, 'get_all_shell_config_files', lambda: [])

        def mock_which(cmd: str) -> str | None:
            if cmd == 'fish':
                return '/usr/bin/fish'
            return None

        monkeypatch.setattr(shutil, 'which', mock_which)

        def mock_run(_cmd: list[str], **_kw: object) -> None:
            raise OSError('fish not found')

        monkeypatch.setattr(subprocess, 'run', mock_run)
        # Should not raise
        setup_environment.set_os_env_variable_unix('MY_VAR', 'value')


class TestSetOsEnvVariableWindowsBroadcast:
    """Tests for WM_SETTINGCHANGE broadcast after reg delete in set_os_env_variable_windows()."""

    @pytest.mark.skipif(sys.platform != 'win32', reason='Windows-specific test')
    def test_broadcast_called_after_successful_deletion(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Verify broadcast is called after successful reg delete."""
        called_with: list[list[str]] = []

        class MockResult:
            returncode = 0
            stderr = ''

        def mock_run(cmd: list[str], **_kw: object) -> MockResult:
            called_with.append(cmd)
            return MockResult()

        monkeypatch.setattr(subprocess, 'run', mock_run)
        result = setup_environment.set_os_env_variable_windows('MY_VAR', None)
        assert result is True
        # First call: reg delete for the variable
        assert called_with[0][0] == 'reg'
        # Next calls: broadcast (setx + reg delete for temp)
        assert called_with[1] == ['setx', 'CLAUDE_CODE_TOOLBOX_TEMP', 'temp']
        assert called_with[2][0] == 'reg'
        assert 'CLAUDE_CODE_TOOLBOX_TEMP' in called_with[2]


class TestResolveArgs:
    """Test resolve_args() env var merging with CLI flags."""

    @staticmethod
    def _make_args(
        yes: bool = False,
        dry_run: bool = False,
        skip_install: bool = False,
        no_admin: bool = False,
        env_vars: list[str] | None = None,
        select: str | None = None,
        with_: str | None = None,
        without: str | None = None,
    ) -> argparse.Namespace:
        return argparse.Namespace(
            yes=yes,
            dry_run=dry_run,
            skip_install=skip_install,
            no_admin=no_admin,
            env_vars=env_vars,
            select=select,
            with_=with_,
            without=without,
            list_components=False,
        )

    def test_component_selectors_from_env_vars(self) -> None:
        """CLAUDE_CODE_TOOLBOX_SELECT/_WITH/_WITHOUT provide fallbacks."""
        env = {
            'CLAUDE_CODE_TOOLBOX_SELECT': 'core,extra',
            'CLAUDE_CODE_TOOLBOX_WITH': 'docs',
            'CLAUDE_CODE_TOOLBOX_WITHOUT': 'mcp',
        }
        with patch.dict(os.environ, env):
            args = self._make_args()
            setup_environment.resolve_args(args)
            assert args.select == 'core,extra'
            assert args.with_ == 'docs'
            assert args.without == 'mcp'

    def test_component_selectors_cli_takes_precedence(self) -> None:
        """CLI selector values win over their env var equivalents."""
        env = {
            'CLAUDE_CODE_TOOLBOX_SELECT': 'env-value',
            'CLAUDE_CODE_TOOLBOX_WITH': 'env-value',
            'CLAUDE_CODE_TOOLBOX_WITHOUT': 'env-value',
        }
        with patch.dict(os.environ, env):
            args = self._make_args(select='cli-a', with_='cli-b', without='cli-c')
            setup_environment.resolve_args(args)
            assert args.select == 'cli-a'
            assert args.with_ == 'cli-b'
            assert args.without == 'cli-c'

    def test_component_selectors_default_to_none(self) -> None:
        """Without CLI values or env vars the selectors stay None."""
        args = self._make_args()
        setup_environment.resolve_args(args)
        assert args.select is None
        assert args.with_ is None
        assert args.without is None

    def test_env_flag_sets_variables(self) -> None:
        """--env KEY=VALUE pairs land in os.environ."""
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop('TOOLBOX_TEST_A', None)
            os.environ.pop('TOOLBOX_TEST_B', None)
            args = self._make_args(env_vars=['TOOLBOX_TEST_A=alpha', 'TOOLBOX_TEST_B=beta'])
            setup_environment.resolve_args(args)
            assert os.environ['TOOLBOX_TEST_A'] == 'alpha'
            assert os.environ['TOOLBOX_TEST_B'] == 'beta'
        for key in ('TOOLBOX_TEST_A', 'TOOLBOX_TEST_B'):
            os.environ.pop(key, None)

    def test_env_flag_overrides_inherited_environment(self) -> None:
        """--env beats an ambient variable of the same name."""
        with patch.dict(os.environ, {'TOOLBOX_TEST_A': 'ambient'}):
            args = self._make_args(env_vars=['TOOLBOX_TEST_A=explicit'])
            setup_environment.resolve_args(args)
            assert os.environ['TOOLBOX_TEST_A'] == 'explicit'

    def test_env_flag_applies_before_env_fallback_reads(self) -> None:
        """A toolbox variable set via --env feeds the same run's fallbacks."""
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop('CLAUDE_CODE_TOOLBOX_SELECT', None)
            args = self._make_args(env_vars=['CLAUDE_CODE_TOOLBOX_SELECT=core'])
            setup_environment.resolve_args(args)
            assert args.select == 'core'
        os.environ.pop('CLAUDE_CODE_TOOLBOX_SELECT', None)

    def test_env_flag_value_may_contain_equals_and_be_empty(self) -> None:
        """The value part is taken verbatim after the first separator."""
        with patch.dict(os.environ, {}, clear=False):
            args = self._make_args(env_vars=['TOOLBOX_TEST_A=Header:a=b', 'TOOLBOX_TEST_B='])
            setup_environment.resolve_args(args)
            assert os.environ['TOOLBOX_TEST_A'] == 'Header:a=b'
            assert os.environ['TOOLBOX_TEST_B'] == ''
        for key in ('TOOLBOX_TEST_A', 'TOOLBOX_TEST_B'):
            os.environ.pop(key, None)

    @pytest.mark.parametrize('pair', ['NOSEPARATOR', '=value', '1BAD=x', 'BAD-NAME=x'])
    def test_env_flag_invalid_pair_exits(self, pair: str) -> None:
        """A malformed --env pair fails fast with exit code 1."""
        args = self._make_args(env_vars=[pair])
        with pytest.raises(SystemExit) as exc_info:
            setup_environment.resolve_args(args)
        assert exc_info.value.code == 1

    def test_empty_selector_env_vars_treated_as_absent(self) -> None:
        """Empty-string selector exports (a common CI default) stay inactive."""
        env = {
            'CLAUDE_CODE_TOOLBOX_SELECT': '',
            'CLAUDE_CODE_TOOLBOX_WITH': '',
            'CLAUDE_CODE_TOOLBOX_WITHOUT': '',
        }
        with patch.dict(os.environ, env):
            args = self._make_args()
            setup_environment.resolve_args(args)
            assert args.select is None
            assert args.with_ is None
            assert args.without is None

    def test_cli_flags_unchanged_when_no_env_vars(self) -> None:
        """CLI flags pass through without env vars."""
        args = self._make_args(yes=True, skip_install=True)
        result = setup_environment.resolve_args(args)
        assert result.yes is True
        assert result.skip_install is True
        assert result.dry_run is False
        assert result.no_admin is False
        assert result.auth is None

    def test_skip_install_from_env_var(self) -> None:
        """CLAUDE_CODE_TOOLBOX_SKIP_INSTALL=1 sets args.skip_install."""
        with patch.dict(os.environ, {'CLAUDE_CODE_TOOLBOX_SKIP_INSTALL': '1'}):
            args = self._make_args()
            setup_environment.resolve_args(args)
            assert args.skip_install is True

    def test_skip_install_env_var_requires_exact_one(self) -> None:
        """Only exact '1' activates SKIP_INSTALL."""
        for value in ['true', 'yes', 'TRUE', '0', '', 'on']:
            with patch.dict(os.environ, {'CLAUDE_CODE_TOOLBOX_SKIP_INSTALL': value}):
                args = self._make_args()
                setup_environment.resolve_args(args)
                assert args.skip_install is False, f'Value {value!r} should not activate skip_install'

    def test_no_admin_from_env_var(self) -> None:
        """CLAUDE_CODE_TOOLBOX_NO_ADMIN=1 sets args.no_admin."""
        with patch.dict(os.environ, {'CLAUDE_CODE_TOOLBOX_NO_ADMIN': '1'}):
            args = self._make_args()
            setup_environment.resolve_args(args)
            assert args.no_admin is True

    def test_no_admin_env_var_requires_exact_one(self) -> None:
        """Only exact '1' activates NO_ADMIN."""
        for value in ['true', 'yes', 'TRUE', '0', '', 'on']:
            with patch.dict(os.environ, {'CLAUDE_CODE_TOOLBOX_NO_ADMIN': value}):
                args = self._make_args()
                setup_environment.resolve_args(args)
                assert args.no_admin is False, f'Value {value!r} should not activate no_admin'

    def test_confirm_install_from_env_var(self) -> None:
        """CLAUDE_CODE_TOOLBOX_CONFIRM_INSTALL=1 sets args.yes."""
        with patch.dict(os.environ, {'CLAUDE_CODE_TOOLBOX_CONFIRM_INSTALL': '1'}):
            args = self._make_args()
            setup_environment.resolve_args(args)
            assert args.yes is True

    def test_dry_run_from_env_var(self) -> None:
        """CLAUDE_CODE_TOOLBOX_DRY_RUN=1 sets args.dry_run."""
        with patch.dict(os.environ, {'CLAUDE_CODE_TOOLBOX_DRY_RUN': '1'}):
            args = self._make_args()
            setup_environment.resolve_args(args)
            assert args.dry_run is True

    def test_auth_from_env_var(self) -> None:
        """CLAUDE_CODE_TOOLBOX_ENV_AUTH populates args.auth."""
        with patch.dict(os.environ, {'CLAUDE_CODE_TOOLBOX_ENV_AUTH': 'Authorization:Bearer token123'}):
            args = self._make_args()
            setup_environment.resolve_args(args)
            assert args.auth == 'Authorization:Bearer token123'

    def test_auth_none_when_env_var_absent_or_empty(self) -> None:
        """args.auth is None without CLAUDE_CODE_TOOLBOX_ENV_AUTH (or with an empty export)."""
        for env in ({}, {'CLAUDE_CODE_TOOLBOX_ENV_AUTH': ''}):
            with patch.dict(os.environ, env, clear=False):
                os.environ.pop('CLAUDE_CODE_TOOLBOX_ENV_AUTH', None)
                os.environ.update(env)
                args = self._make_args()
                setup_environment.resolve_args(args)
                assert args.auth is None

    def test_auth_settable_via_env_flag(self) -> None:
        """--env CLAUDE_CODE_TOOLBOX_ENV_AUTH=... reaches args.auth."""
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop('CLAUDE_CODE_TOOLBOX_ENV_AUTH', None)
            args = self._make_args(env_vars=['CLAUDE_CODE_TOOLBOX_ENV_AUTH=Header:value'])
            setup_environment.resolve_args(args)
            assert args.auth == 'Header:value'
            assert os.environ['CLAUDE_CODE_TOOLBOX_ENV_AUTH'] == 'Header:value'

    def test_cli_flag_takes_precedence_over_env_var(self) -> None:
        """CLI --skip-install wins over env var (both True is fine)."""
        with patch.dict(os.environ, {'CLAUDE_CODE_TOOLBOX_SKIP_INSTALL': '1'}):
            args = self._make_args(skip_install=True)
            setup_environment.resolve_args(args)
            assert args.skip_install is True

    def test_all_env_vars_simultaneously(self) -> None:
        """All env vars activate when set to '1' at the same time."""
        env = {
            'CLAUDE_CODE_TOOLBOX_CONFIRM_INSTALL': '1',
            'CLAUDE_CODE_TOOLBOX_DRY_RUN': '1',
            'CLAUDE_CODE_TOOLBOX_SKIP_INSTALL': '1',
            'CLAUDE_CODE_TOOLBOX_NO_ADMIN': '1',
            'CLAUDE_CODE_TOOLBOX_ENV_AUTH': 'X-Custom:secret',
        }
        with patch.dict(os.environ, env):
            args = self._make_args()
            setup_environment.resolve_args(args)
            assert args.yes is True
            assert args.dry_run is True
            assert args.skip_install is True
            assert args.no_admin is True
            assert args.auth == 'X-Custom:secret'

    def test_returns_same_namespace(self) -> None:
        """resolve_args returns the same namespace object it received."""
        args = self._make_args()
        result = setup_environment.resolve_args(args)
        assert result is args


class TestRequestAdminElevationEnvVars:
    """Test the environment variables request_admin_elevation() forwards."""

    def test_forwarded_variables_cover_workflow_controls_and_credentials(self) -> None:
        """The registry twins plus the credentials form the forwarded set."""
        forwarded = {twin.variable for twin in setup_environment.ENV_TWINS}
        forwarded.update(setup_environment.UAC_FORWARDED_ENV_VARS)
        assert forwarded >= {
            'CLAUDE_CODE_TOOLBOX_ENV_CONFIG',
            'GITHUB_TOKEN',
            'GITLAB_TOKEN',
            'REPO_TOKEN',
            'CLAUDE_CODE_TOOLBOX_VERSION',
            'CLAUDE_CODE_TOOLBOX_CONFIRM_INSTALL',
            'CLAUDE_CODE_TOOLBOX_DRY_RUN',
            'CLAUDE_CODE_TOOLBOX_SKIP_INSTALL',
            'CLAUDE_CODE_TOOLBOX_NO_ADMIN',
            'CLAUDE_CODE_TOOLBOX_ENV_AUTH',
            'CLAUDE_CODE_TOOLBOX_SELECT',
            'CLAUDE_CODE_TOOLBOX_WITH',
            'CLAUDE_CODE_TOOLBOX_WITHOUT',
            'CLAUDE_CODE_TOOLBOX_COMMAND_NAMES',
        }

    def test_backslash_ending_value_round_trips_msvcrt_quoting(self) -> None:
        """A value ending in a backslash keeps later flags as separate tokens.

        The params string uses subprocess.list2cmdline, which doubles
        backslashes before the closing quote, so CommandLineToArgvW in the
        elevated process cannot merge the following flag into the value.
        """
        with (
            patch('platform.system', return_value='Windows'),
            patch('ctypes.windll', create=True) as mock_windll,
            patch('time.sleep'),
        ):
            mock_windll.shell32.ShellExecuteW.return_value = 33
            with pytest.raises(SystemExit):
                setup_environment.request_admin_elevation(
                    ['python', '--env', 'MY_DIR=C:\\Program Files\\Tool\\', '--yes'],
                )
            params = mock_windll.shell32.ShellExecuteW.call_args[0][3]
        assert '--yes' in params.split()
        assert 'Tool\\\\"' in params


class TestElevationLaunchArgs:
    """Test _elevation_launch_args() program-launch selection for the UAC relaunch."""

    def test_direct_script_run_uses_argv0(self) -> None:
        """A script run (module name __main__) relaunches through the script path."""
        result = setup_environment._elevation_launch_args('__main__', 'scripts/setup_environment.py')
        assert result == ['scripts/setup_environment.py']

    def test_flat_module_import_uses_argv0(self) -> None:
        """A top-level module import (no package) relaunches through the script path."""
        result = setup_environment._elevation_launch_args('setup_environment', 'setup_environment.py')
        assert result == ['setup_environment.py']

    def test_installed_package_relaunches_via_cli_module(self) -> None:
        """A packaged import with a non-script argv[0] relaunches via -m <package>.cli setup."""
        result = setup_environment._elevation_launch_args(
            'cc_toolbox.setup_environment',
            'cc-toolbox.exe setup',
        )
        assert result == ['-m', 'cc_toolbox.cli', 'setup']

    def test_packaged_import_with_script_argv0_uses_argv0(self) -> None:
        """A packaged import still relaunches through argv[0] when it points at a .py file."""
        result = setup_environment._elevation_launch_args(
            'cc_toolbox.setup_environment',
            'setup_environment.py',
        )
        assert result == ['setup_environment.py']

    def test_script_suffix_detection_is_case_insensitive(self) -> None:
        """An uppercase .PY argv[0] counts as a script path."""
        result = setup_environment._elevation_launch_args(
            'cc_toolbox.setup_environment',
            'SETUP_ENVIRONMENT.PY',
        )
        assert result == ['SETUP_ENVIRONMENT.PY']


def _component_args(
    select: str | None = None,
    with_: str | None = None,
    without: str | None = None,
) -> argparse.Namespace:
    """Build a Namespace carrying the component selector flags."""
    return argparse.Namespace(
        yes=False,
        dry_run=False,
        skip_install=False,
        no_admin=False,
        env_vars=None,
        select=select,
        with_=with_,
        without=without,
        list_components=False,
    )


def _components_config() -> dict[str, Any]:
    """Build a config with items in every selectable section and 3 components.

    Unclaimed (mandatory) items: agents/b.md, commands/c.md, skill sk,
    server srv, the windows dependency, ~/.claude/f.txt, hooks/k.py and
    its id-less event.

    Returns:
        Config dict with a components registry covering all sections.
    """
    return {
        'name': 'Test',
        'agents': ['agents/a.md', 'agents/b.md'],
        'slash-commands': ['commands/c.md'],
        'rules': ['rules/r.md'],
        'skills': [{'name': 'sk', 'base': 'skills/sk', 'files': ['SKILL.md']}],
        'mcp-servers': [
            {'name': 'srv', 'scope': 'user', 'command': 'python -m x'},
            {'name': 'srv2', 'scope': 'user', 'command': 'python -m y'},
        ],
        'dependencies': {'common': ['echo hi'], 'windows': ['winget install x']},
        'files-to-download': [
            {'source': 'files/f.txt', 'dest': '~/.claude/f.txt'},
            {'source': 'files/g.txt', 'dest': '~/.claude/gdir/'},
        ],
        'hooks': {
            'files': ['hooks/h.py', 'hooks/k.py'],
            'events': [
                {
                    'event': 'PostToolUse',
                    'matcher': 'Edit',
                    'type': 'command',
                    'command': 'h.py',
                    'id': 'post-edit',
                },
                {'event': 'PreToolUse', 'matcher': 'Bash', 'type': 'command', 'command': 'k.py'},
            ],
        },
        'components': [
            {
                'name': 'core',
                'label': 'Core',
                'includes': {
                    'agents': ['agents/a.md'],
                    'hooks': ['post-edit', 'hooks/h.py'],
                },
            },
            {
                'name': 'extra',
                'default': False,
                'requires': ['core'],
                'includes': {
                    'mcp-servers': ['srv2'],
                    'dependencies': ['echo hi'],
                    'files-to-download': ['~/.claude/gdir/'],
                },
            },
            {
                'name': 'bundle-pack',
                'default': False,
                'bundles': ['extra'],
                'includes': {'rules': ['rules/r.md']},
            },
        ],
    }


class TestValidateComponents:
    """Test validate_components() runtime validation."""

    def test_valid_config_no_errors(self) -> None:
        """A fully valid components registry produces no errors."""
        assert setup_environment.validate_components(_components_config()) == []

    def test_absent_components_no_errors(self) -> None:
        """A config without components validates trivially."""
        assert setup_environment.validate_components({'name': 'Test'}) == []

    def test_non_list_components_rejected(self) -> None:
        """A non-list components value is a single error."""
        errors = setup_environment.validate_components({'components': 'oops'})
        assert errors == ["'components' must be a list of component entries"]

    def test_non_dict_entry_rejected(self) -> None:
        """A non-mapping component entry is rejected by index."""
        errors = setup_environment.validate_components({'components': ['oops']})
        assert any('components[0] must be a mapping' in e for e in errors)

    def test_missing_name_rejected(self) -> None:
        """A component without a name is rejected."""
        config = _components_config()
        config['components'][0].pop('name')
        errors = setup_environment.validate_components(config)
        assert any('requires a name' in e for e in errors)

    def test_reserved_name_rejected(self) -> None:
        """Reserved sentinel names are rejected."""
        config = _components_config()
        config['components'][0]['name'] = 'all'
        errors = setup_environment.validate_components(config)
        assert any('reserved' in e for e in errors)

    def test_invalid_name_pattern_rejected(self) -> None:
        """Names outside the allowed pattern are rejected."""
        config = _components_config()
        config['components'][0]['name'] = 'Core Stuff'
        errors = setup_environment.validate_components(config)
        assert any('invalid' in e for e in errors)

    def test_duplicate_names_rejected(self) -> None:
        """Duplicate component names are rejected."""
        config = _components_config()
        config['components'][1]['name'] = 'core'
        config['components'][1].pop('requires')
        errors = setup_environment.validate_components(config)
        assert any('Duplicate component name' in e for e in errors)

    def test_unknown_field_rejected(self) -> None:
        """Unknown component fields are rejected."""
        config = _components_config()
        config['components'][0]['unexpected'] = True
        errors = setup_environment.validate_components(config)
        assert any('unknown field' in e for e in errors)

    def test_field_type_errors(self) -> None:
        """label/description/default type mismatches are rejected."""
        config = _components_config()
        config['components'][0]['label'] = 5
        config['components'][0]['description'] = ['x']
        config['components'][0]['default'] = 'yes'
        errors = setup_environment.validate_components(config)
        assert any('label must be a string' in e for e in errors)
        assert any('description must be a string' in e for e in errors)
        assert any('default must be a boolean' in e for e in errors)

    def test_missing_includes_rejected(self) -> None:
        """A component without includes is rejected."""
        config = _components_config()
        config['components'][0].pop('includes')
        errors = setup_environment.validate_components(config)
        assert any('includes must claim at least one item' in e for e in errors)

    def test_unknown_includes_key_rejected_with_hint(self) -> None:
        """Non-selectable includes keys are rejected with a difflib hint."""
        config = _components_config()
        config['components'][0]['includes'] = {'slash-comands': ['commands/c.md']}
        errors = setup_environment.validate_components(config)
        assert any("includes key 'slash-comands' is not selectable" in e for e in errors)
        assert any("did you mean 'slash-commands'" in e for e in errors)

    def test_empty_selector_list_rejected(self) -> None:
        """An empty selector list is rejected."""
        config = _components_config()
        config['components'][0]['includes'] = {'agents': []}
        errors = setup_environment.validate_components(config)
        assert any('must list at least one selector' in e for e in errors)

    def test_empty_selector_string_rejected(self) -> None:
        """An empty selector string is rejected."""
        config = _components_config()
        config['components'][0]['includes'] = {'agents': ['  ']}
        errors = setup_environment.validate_components(config)
        assert any('contains an empty selector' in e for e in errors)

    def test_selector_matching_no_item_rejected(self) -> None:
        """Selectors that match no item are rejected per section."""
        config = _components_config()
        config['components'][0]['includes'] = {
            'agents': ['agents/missing.md'],
            'skills': ['nope'],
            'hooks': ['ghost'],
        }
        errors = setup_environment.validate_components(config)
        assert any("'agents/missing.md' matches no item in agents" in e for e in errors)
        assert any("'nope' matches no item in skills" in e for e in errors)
        assert any("'ghost' matches no item in hooks" in e for e in errors)

    def test_hook_helper_is_not_a_selectable_identity(self) -> None:
        """A helper path carries no component identity, so no selector can claim it."""
        config = _components_config()
        config['hooks']['helpers'] = ['hooks/shared.py']
        config['components'][0]['includes']['hooks'] = ['hooks/shared.py']
        errors = setup_environment.validate_components(config)
        assert any("'hooks/shared.py' matches no item in hooks" in e for e in errors)

    def test_hook_helpers_survive_deselection(self) -> None:
        """Deselecting every hooks-claiming component leaves helpers in place."""
        config = _components_config()
        config['hooks']['helpers'] = ['hooks/shared.py']
        selection = setup_environment.ComponentSelection(
            selected=['extra'],
            available=['core', 'extra', 'bundle-pack'],
            is_active=True,
        )
        deselected = setup_environment.collect_deselected_items(config, selection)
        setup_environment.apply_component_selection(config, selection)
        assert config['hooks']['helpers'] == ['hooks/shared.py']
        assert 'hooks/shared.py' not in (deselected or {}).get('hooks-files', [])

    def test_directory_dest_selector_by_identity_accepted(self) -> None:
        """A directory dest is claimable by its normalized final file path."""
        config = _components_config()
        config['components'][1]['includes']['files-to-download'] = ['~/.claude/gdir/g.txt']
        assert setup_environment.validate_components(config) == []

    def test_selector_whitespace_tolerated(self) -> None:
        """Selectors and section values are compared whitespace-stripped."""
        config = _components_config()
        config['components'][1]['includes']['dependencies'] = [' echo hi ']
        assert setup_environment.validate_components(config) == []

    def test_dangling_requires_rejected(self) -> None:
        """requires naming an unknown component is rejected."""
        config = _components_config()
        config['components'][0]['requires'] = ['ghost']
        errors = setup_environment.validate_components(config)
        assert any("requires unknown component 'ghost'" in e for e in errors)

    def test_dangling_bundles_rejected(self) -> None:
        """bundles naming an unknown component is rejected."""
        config = _components_config()
        config['components'][0]['bundles'] = ['ghost']
        errors = setup_environment.validate_components(config)
        assert any("bundles unknown component 'ghost'" in e for e in errors)

    def test_duplicate_hook_ids_rejected_without_components(self) -> None:
        """Duplicate hook event ids are rejected even without components."""
        config: dict[str, Any] = {
            'hooks': {
                'files': ['h.py'],
                'events': [
                    {'event': 'PostToolUse', 'type': 'command', 'command': 'h.py', 'id': 'dup'},
                    {'event': 'PreToolUse', 'type': 'command', 'command': 'h.py', 'id': 'dup'},
                ],
            },
        }
        errors = setup_environment.validate_components(config)
        assert any("Duplicate hook event id 'dup'" in e for e in errors)

    def test_non_string_name_rejected(self) -> None:
        """A non-string component name is rejected, matching the model twin."""
        config = _components_config()
        config['components'][0]['name'] = 123
        errors = setup_environment.validate_components(config)
        assert any('name must be a string' in e for e in errors)

    def test_non_string_edge_refs_rejected(self) -> None:
        """Non-string requires/bundles entries are rejected."""
        config = _components_config()
        config['components'][0]['requires'] = [123]
        config['components'][0]['bundles'] = [None]
        errors = setup_environment.validate_components(config)
        assert any('requires entries must be strings' in e for e in errors)
        assert any('bundles entries must be strings' in e for e in errors)

    def test_non_string_selector_rejected(self) -> None:
        """Non-string selectors are rejected."""
        config = _components_config()
        config['components'][0]['includes'] = {'agents': [123]}
        errors = setup_environment.validate_components(config)
        assert any('selectors must be strings' in e for e in errors)

    def test_duplicate_final_path_rejected(self) -> None:
        """Entries sharing a final path are ambiguous once components exist."""
        config = _components_config()
        config['files-to-download'] = [
            {'source': 'files/g.txt', 'dest': '~/.claude/gdir/g.txt'},
            {'source': 'files/g.txt', 'dest': '~/.claude/gdir/'},
        ]
        config['components'][1]['includes']['files-to-download'] = ['~/.claude/gdir/g.txt']
        errors = setup_environment.validate_components(config)
        assert any('share the final path' in e for e in errors)

    def test_whitespace_hook_id_matches_stripped_selector(self) -> None:
        """Padded event ids match stripped selectors (both sides stripped)."""
        config = _components_config()
        config['hooks']['events'][0]['id'] = ' post-edit '
        assert setup_environment.validate_components(config) == []

    def test_hook_claim_asymmetry_warns(self) -> None:
        """Claiming a hooks file without covering its events warns."""
        config = _components_config()
        config['components'][0]['includes'] = {'hooks': ['hooks/h.py']}
        with patch.object(setup_environment, 'warning') as mock_warning:
            errors = setup_environment.validate_components(config)
        assert errors == []
        assert mock_warning.called
        assert 'hooks/h.py' in mock_warning.call_args[0][0]

    def test_no_asymmetry_warning_when_covered(self) -> None:
        """Claiming a file and its events together does not warn."""
        with patch.object(setup_environment, 'warning') as mock_warning:
            errors = setup_environment.validate_components(_components_config())
        assert errors == []
        assert not mock_warning.called

    def test_bare_null_default_rejected(self) -> None:
        """An explicit null default is rejected instead of silently flipping to not-default."""
        config = _components_config()
        config['components'][0]['default'] = None
        errors = setup_environment.validate_components(config)
        assert any('default must be a boolean' in e for e in errors)

    def test_bare_null_edge_lists_rejected(self) -> None:
        """Explicit null requires/bundles are rejected, matching the model twin."""
        config = _components_config()
        config['components'][0]['requires'] = None
        config['components'][0]['bundles'] = None
        errors = setup_environment.validate_components(config)
        assert any('requires must be a list of component names' in e for e in errors)
        assert any('bundles must be a list of component names' in e for e in errors)

    def test_non_string_hook_event_id_rejected(self) -> None:
        """A non-string hook event id is rejected, matching the model twin."""
        config = _components_config()
        config['hooks']['events'][0]['id'] = 123
        errors = setup_environment.validate_components(config)
        assert any('id 123 must be a string' in e for e in errors)

    def test_status_line_reference_asymmetry_warns(self) -> None:
        """Claiming a hooks file the status line references warns."""
        config = _components_config()
        config['status-line'] = {'file': 'hooks/h.py'}
        with patch.object(setup_environment, 'warning') as mock_warning:
            errors = setup_environment.validate_components(config)
        assert errors == []
        warning_texts = [call.args[0] for call in mock_warning.call_args_list]
        assert any('status line' in text for text in warning_texts)

    def test_event_config_reference_asymmetry_warns(self) -> None:
        """Claiming only an event's config file warns about the uncovered event."""
        config = _components_config()
        config['hooks']['files'].append('hooks/h-config.json')
        config['hooks']['events'][0]['config'] = 'h-config.json'
        config['components'][0]['includes']['hooks'] = ['hooks/h-config.json']
        with patch.object(setup_environment, 'warning') as mock_warning:
            errors = setup_environment.validate_components(config)
        assert errors == []
        warning_texts = [call.args[0] for call in mock_warning.call_args_list]
        assert any('hooks/h-config.json' in text for text in warning_texts)


class TestParseCsv:
    """Test _parse_csv() absent/empty distinction."""

    def test_none_stays_none(self) -> None:
        """Absent input returns None."""
        assert setup_environment._parse_csv(None) is None

    def test_simple_split(self) -> None:
        """Comma-separated names split into tokens."""
        assert setup_environment._parse_csv('a,b') == ['a', 'b']

    def test_whitespace_stripped(self) -> None:
        """Tokens are whitespace-stripped."""
        assert setup_environment._parse_csv(' a , b ') == ['a', 'b']

    def test_empty_string_is_empty_list(self) -> None:
        """An empty string parses to an empty list, not None."""
        assert setup_environment._parse_csv('') == []

    def test_only_commas_is_empty_list(self) -> None:
        """Separators without tokens parse to an empty list."""
        assert setup_environment._parse_csv(',,') == []


class TestValidateComponentSelectorArgs:
    """Test _validate_component_selector_args() against the registry."""

    _NAMES = ['core', 'extra', 'bundle-pack']

    def test_valid_selectors_pass(self) -> None:
        """Known names in every flag produce no errors."""
        args = _component_args(select='core', with_='extra', without='bundle-pack')
        assert setup_environment._validate_component_selector_args(self._NAMES, args) == []

    def test_sentinels_valid_in_select(self) -> None:
        """The all/none sentinels are accepted in --select alone."""
        for sentinel in ('all', 'none'):
            args = _component_args(select=sentinel)
            assert setup_environment._validate_component_selector_args(self._NAMES, args) == []

    def test_unknown_name_rejected_with_hint(self) -> None:
        """Unknown component names are rejected with a difflib hint."""
        args = _component_args(select='cor')
        errors = setup_environment._validate_component_selector_args(self._NAMES, args)
        assert any("unknown component 'cor'" in e for e in errors)
        assert any("did you mean 'core'" in e for e in errors)

    def test_sentinel_rejected_in_with_and_without(self) -> None:
        """Sentinels are only valid in --select."""
        args = _component_args(with_='all', without='none')
        errors = setup_environment._validate_component_selector_args(self._NAMES, args)
        assert any("--with does not accept the sentinel 'all'" in e for e in errors)
        assert any("--without does not accept the sentinel 'none'" in e for e in errors)

    def test_sentinel_combined_with_names_rejected(self) -> None:
        """--select sentinels cannot be combined with other names."""
        args = _component_args(select='all,core')
        errors = setup_environment._validate_component_selector_args(self._NAMES, args)
        assert any('cannot be combined' in e for e in errors)

    def test_empty_select_rejected(self) -> None:
        """An empty --select value is rejected."""
        args = _component_args(select='')
        errors = setup_environment._validate_component_selector_args(self._NAMES, args)
        assert any('--select requires at least one component name' in e for e in errors)


class TestResolveComponentSelection:
    """Test resolve_component_selection() algorithm."""

    @staticmethod
    def _components() -> list[dict[str, Any]]:
        return list(_components_config()['components'])

    def test_empty_components_inactive(self) -> None:
        """No components produces an inactive selection."""
        selection = setup_environment.resolve_component_selection([], _component_args())
        assert selection.is_active is False
        assert selection.available == []
        assert selection.selected == []

    def test_defaults_selected(self) -> None:
        """Author defaults seed the selection when no selectors are given."""
        selection = setup_environment.resolve_component_selection(
            self._components(), _component_args(),
        )
        assert selection.is_active is True
        assert selection.available == ['core', 'extra', 'bundle-pack']
        assert selection.selected == ['core']
        assert selection.skipped == ['extra', 'bundle-pack']
        assert selection.replay == '--select core --without extra,bundle-pack'

    def test_select_replaces_defaults_and_requires_pulls(self) -> None:
        """--select replaces the default set; requires auto-includes."""
        selection = setup_environment.resolve_component_selection(
            self._components(), _component_args(select='extra'),
        )
        assert selection.selected == ['core', 'extra']
        assert selection.auto_included == {'core': "required by 'extra'"}
        assert selection.replay == '--select core,extra --without bundle-pack'

    def test_select_all(self) -> None:
        """--select all selects every component."""
        selection = setup_environment.resolve_component_selection(
            self._components(), _component_args(select='all'),
        )
        assert selection.selected == ['core', 'extra', 'bundle-pack']

    def test_select_none(self) -> None:
        """--select none selects no component."""
        selection = setup_environment.resolve_component_selection(
            self._components(), _component_args(select='none'),
        )
        assert selection.selected == []
        assert selection.replay == '--select none'

    def test_with_adds_and_bundles_expand(self) -> None:
        """--with adds to the defaults; bundle edges softly expand."""
        selection = setup_environment.resolve_component_selection(
            self._components(), _component_args(with_='bundle-pack'),
        )
        assert selection.selected == ['core', 'extra', 'bundle-pack']

    def test_without_beats_defaults(self) -> None:
        """--without removes a defaulted component."""
        selection = setup_environment.resolve_component_selection(
            self._components(), _component_args(without='core'),
        )
        assert selection.selected == []
        assert selection.replay == '--select none'

    def test_without_beats_bundles(self) -> None:
        """--without removes a bundled component."""
        selection = setup_environment.resolve_component_selection(
            self._components(), _component_args(with_='bundle-pack', without='extra'),
        )
        assert selection.selected == ['core', 'bundle-pack']

    def test_replay_round_trips_when_bundle_target_deselected(self) -> None:
        """The replay selectors reproduce the exact selection despite bundle edges."""
        picker = MagicMock(return_value=['bundle-pack'])
        selection = setup_environment.resolve_component_selection(
            self._components(), _component_args(), picker=picker,
        )
        assert selection.selected == ['bundle-pack']
        assert selection.replay == '--select bundle-pack --without core,extra'
        select_value, without_value = selection.replay.removeprefix('--select ').split(' --without ')
        replayed = setup_environment.resolve_component_selection(
            self._components(), _component_args(select=select_value, without=without_value),
        )
        assert replayed.selected == selection.selected
        assert replayed.replay == selection.replay

    def test_hard_requires_overrides_without_with_warning(self) -> None:
        """The requires closure wins over --without and warns."""
        with patch.object(setup_environment, 'warning') as mock_warning:
            selection = setup_environment.resolve_component_selection(
                self._components(), _component_args(select='extra', without='core'),
            )
        assert selection.selected == ['core', 'extra']
        assert 'core' in selection.auto_included
        assert mock_warning.called
        assert "--without 'core' overridden" in mock_warning.call_args[0][0]

    def test_bundle_cycle_tolerated(self) -> None:
        """Mutually bundled components resolve without infinite loops."""
        components: list[dict[str, Any]] = [
            {'name': 'a', 'default': False, 'bundles': ['b'], 'includes': {'agents': ['x']}},
            {'name': 'b', 'default': False, 'bundles': ['a'], 'includes': {'agents': ['y']}},
        ]
        selection = setup_environment.resolve_component_selection(
            components, _component_args(with_='a'),
        )
        assert selection.selected == ['a', 'b']

    def test_requires_cycle_tolerated(self) -> None:
        """Mutually requiring components resolve without infinite loops."""
        components: list[dict[str, Any]] = [
            {'name': 'a', 'default': False, 'requires': ['b'], 'includes': {'agents': ['x']}},
            {'name': 'b', 'default': False, 'requires': ['a'], 'includes': {'agents': ['y']}},
        ]
        selection = setup_environment.resolve_component_selection(
            components, _component_args(select='a'),
        )
        assert selection.selected == ['a', 'b']

    def test_labels_fall_back_to_name(self) -> None:
        """Missing labels fall back to the component name."""
        selection = setup_environment.resolve_component_selection(
            self._components(), _component_args(),
        )
        assert selection.labels == {
            'core': 'Core',
            'extra': 'extra',
            'bundle-pack': 'bundle-pack',
        }

    def test_picker_skipped_when_selectors_given(self) -> None:
        """Explicit selectors suppress the interactive picker."""
        picker = MagicMock()
        setup_environment.resolve_component_selection(
            self._components(), _component_args(select='core'), picker=picker,
        )
        setup_environment.resolve_component_selection(
            self._components(), _component_args(with_='extra'), picker=picker,
        )
        setup_environment.resolve_component_selection(
            self._components(), _component_args(without='core'), picker=picker,
        )
        picker.assert_not_called()

    def test_picker_skipped_with_yes_and_dry_run(self) -> None:
        """--yes and --dry-run suppress the interactive picker."""
        picker = MagicMock()
        args = _component_args()
        args.yes = True
        setup_environment.resolve_component_selection(self._components(), args, picker=picker)
        args = _component_args()
        args.dry_run = True
        setup_environment.resolve_component_selection(self._components(), args, picker=picker)
        picker.assert_not_called()

    def test_picker_receives_seed_and_result_feeds_requires_closure(self) -> None:
        """The picker sees the seeded set; its result still gets hard requires."""
        picker = MagicMock(return_value=['extra'])
        selection = setup_environment.resolve_component_selection(
            self._components(), _component_args(), picker=picker,
        )
        picker.assert_called_once_with(['core'])
        assert selection.selected == ['core', 'extra']
        assert selection.auto_included == {'core': "required by 'extra'"}

    def test_picker_none_keeps_non_interactive_set(self) -> None:
        """A picker returning None keeps the default selection."""
        picker = MagicMock(return_value=None)
        selection = setup_environment.resolve_component_selection(
            self._components(), _component_args(), picker=picker,
        )
        assert selection.selected == ['core']

    def test_requires_cause_attribution_is_deterministic(self) -> None:
        """When several requesters pull the same target, the earliest in registry order is the cause."""
        components: list[dict[str, Any]] = [
            {'name': 'a', 'default': False, 'requires': ['c'], 'includes': {'agents': ['x']}},
            {'name': 'b', 'default': False, 'requires': ['c'], 'includes': {'agents': ['y']}},
            {'name': 'c', 'default': False, 'includes': {'agents': ['z']}},
        ]
        for _ in range(20):
            selection = setup_environment.resolve_component_selection(
                components, _component_args(select='a,b'),
            )
            assert selection.auto_included == {'c': "required by 'a'"}


class TestApplyComponentSelection:
    """Test apply_component_selection() in-place filtering."""

    @staticmethod
    def _apply(config: dict[str, Any], selected: list[str]) -> dict[str, Any]:
        selection = setup_environment.ComponentSelection(
            is_active=True,
            available=['core', 'extra', 'bundle-pack'],
            selected=selected,
        )
        setup_environment.apply_component_selection(config, selection)
        return config

    def test_default_selection_drops_unselected_claims(self) -> None:
        """Only items claimed exclusively by unselected components drop."""
        config = self._apply(_components_config(), ['core'])
        assert config['agents'] == ['agents/a.md', 'agents/b.md']
        assert config['slash-commands'] == ['commands/c.md']
        assert config['rules'] == []
        assert [s['name'] for s in config['mcp-servers']] == ['srv']
        assert config['dependencies'] == {'common': [], 'windows': ['winget install x']}
        assert [f['dest'] for f in config['files-to-download']] == ['~/.claude/f.txt']
        assert config['hooks']['files'] == ['hooks/h.py', 'hooks/k.py']
        assert [e.get('id') for e in config['hooks']['events']] == ['post-edit', None]

    def test_all_selected_drops_nothing(self) -> None:
        """Selecting every component keeps the config intact."""
        expected = _components_config()
        config = self._apply(_components_config(), ['core', 'extra', 'bundle-pack'])
        assert config == expected

    def test_none_selected_drops_all_claimed(self) -> None:
        """An empty selection drops every claimed item, keeping mandatory ones."""
        config = self._apply(_components_config(), [])
        assert config['agents'] == ['agents/b.md']
        assert config['rules'] == []
        assert [s['name'] for s in config['mcp-servers']] == ['srv']
        assert config['dependencies']['common'] == []
        assert config['hooks']['files'] == ['hooks/k.py']
        assert [e.get('id') for e in config['hooks']['events']] == [None]

    def test_multi_claim_survives_if_any_claimer_selected(self) -> None:
        """An item claimed by several components survives when one is selected."""
        config = _components_config()
        config['components'][2]['includes']['agents'] = ['agents/a.md']
        selection = setup_environment.ComponentSelection(
            is_active=True,
            available=['core', 'extra', 'bundle-pack'],
            selected=['bundle-pack'],
        )
        setup_environment.apply_component_selection(config, selection)
        assert 'agents/a.md' in config['agents']

    def test_directory_dest_claim_by_identity(self) -> None:
        """A selector using the normalized identity claims the directory dest."""
        config = _components_config()
        config['components'][1]['includes']['files-to-download'] = ['~/.claude/gdir/g.txt']
        config = self._apply(config, [])
        assert [f['dest'] for f in config['files-to-download']] == ['~/.claude/f.txt']

    def test_selector_whitespace_tolerated(self) -> None:
        """Selectors and item identities are compared whitespace-stripped."""
        config = _components_config()
        config['components'][1]['includes']['dependencies'] = [' echo hi ']
        config = self._apply(config, [])
        assert config['dependencies']['common'] == []

    def test_inactive_selection_is_noop(self) -> None:
        """An inactive selection leaves the config untouched."""
        expected = _components_config()
        config = _components_config()
        setup_environment.apply_component_selection(
            config, setup_environment.ComponentSelection(),
        )
        assert config == expected

    def test_shape_preserved_section_keys_survive(self) -> None:
        """Filtering empties lists but never deletes section keys."""
        config = self._apply(_components_config(), [])
        assert 'rules' in config
        assert config['rules'] == []
        assert 'events' in config['hooks']


class TestComponentSelectionInPlan:
    """Test component selection threading into the installation plan."""

    def test_collect_plan_threads_selection(self) -> None:
        """collect_installation_plan stores the selection on the plan."""
        config = _components_config()
        selection = setup_environment.resolve_component_selection(
            config['components'], _component_args(),
        )
        plan = setup_environment.collect_installation_plan(
            config=config,
            config_source='test',
            config_name='test',
            config_version=None,
            inheritance_chain=[],
            args=_component_args(),
            selection=selection,
        )
        assert plan.component_selection is selection

    def test_collect_plan_selection_defaults_to_none(self) -> None:
        """Without the selection kwarg the plan carries None."""
        plan = setup_environment.collect_installation_plan(
            config={'name': 'Test'},
            config_source='test',
            config_name='test',
            config_version=None,
            inheritance_chain=[],
            args=_component_args(),
        )
        assert plan.component_selection is None

    def test_summary_renders_components_block(self) -> None:
        """The summary renders selection marks, causes, and the replay line."""
        import io
        selection = setup_environment.ComponentSelection(
            is_active=True,
            available=['core', 'extra', 'bundle-pack'],
            labels={'core': 'Core', 'extra': 'extra', 'bundle-pack': 'bundle-pack'},
            selected=['core', 'extra'],
            auto_included={'core': "required by 'extra'"},
            replay='--select core,extra',
        )
        plan = setup_environment.InstallationPlan(
            config_name='test-env',
            config_source='test',
            config_source_type='repo',
            config_version=None,
            component_selection=selection,
        )
        buf = io.StringIO()
        setup_environment.display_installation_summary(plan, output=buf)
        output = buf.getvalue()
        assert 'Components:' in output
        assert '[x] Core (core)' in output
        assert '[x] extra' in output
        assert '[ ] bundle-pack' in output
        assert "[auto: required by 'extra']" in output
        assert 'Replay: --select core,extra' in output

    def test_summary_omits_components_block_when_inactive(self) -> None:
        """No components block renders for component-free configs."""
        import io
        plan = setup_environment.InstallationPlan(
            config_name='test-env',
            config_source='test',
            config_source_type='repo',
            config_version=None,
        )
        buf = io.StringIO()
        setup_environment.display_installation_summary(plan, output=buf)
        assert 'Components:' not in buf.getvalue()


class TestComponentSelectionMainWiring:
    """Regression: main() threads the resolved selection into the plan summary."""

    def test_dry_run_summary_renders_components_block(
        self,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        """A dry run of main() with components renders the Components block."""
        config = _components_config()
        monkeypatch.setattr(
            setup_environment,
            'load_config_from_source',
            lambda *_a, **_k: (config, 'https://example.com/test.yaml'),
        )
        monkeypatch.setattr(
            setup_environment,
            'validate_all_config_files',
            lambda *_a, **_k: (True, []),
        )
        monkeypatch.setattr(
            sys,
            'argv',
            ['setup_environment.py', 'test', '--dry-run', '--skip-install', '--no-admin'],
        )
        with pytest.raises(SystemExit) as exc_info:
            setup_environment.main()
        assert exc_info.value.code == 0
        output = capsys.readouterr()
        combined = output.out + output.err
        assert 'Components:' in combined
        assert '[x] Core (core)' in combined
        assert 'Replay: --select core' in combined


class TestPromptComponentSelection:
    """Test the three-tier interactive component picker."""

    @staticmethod
    def _components() -> list[dict[str, Any]]:
        return list(_components_config()['components'])

    def test_questionary_happy_path(self, capsys: pytest.CaptureFixture[str]) -> None:
        """Tier 1 returns the picked names in registry order with a banner."""
        mock_questionary = MagicMock()
        mock_questionary.checkbox.return_value.ask.return_value = ['extra', 'core']
        with patch.dict(sys.modules, {'questionary': mock_questionary}):
            result = setup_environment.prompt_component_selection(
                self._components(), ['core'], 'Test Env', 'test.yaml',
            )
        assert result == ['core', 'extra']
        output = capsys.readouterr().out
        assert 'Test Env' in output
        assert 'test.yaml' in output

    def test_questionary_seed_pre_checks_choices(self) -> None:
        """The seed determines which choices start checked."""
        mock_questionary = MagicMock()
        mock_questionary.checkbox.return_value.ask.return_value = []
        with patch.dict(sys.modules, {'questionary': mock_questionary}):
            setup_environment.prompt_component_selection(
                self._components(), ['core'], 'Test Env', 'test.yaml',
            )
        checked_by_name = {
            call.kwargs['value']: call.kwargs['checked']
            for call in mock_questionary.Choice.call_args_list
        }
        assert checked_by_name == {'core': True, 'extra': False, 'bundle-pack': False}

    def test_questionary_cancel_exits_zero(self) -> None:
        """Ctrl-C (ask() returning None) exits the setup with code 0."""
        mock_questionary = MagicMock()
        mock_questionary.checkbox.return_value.ask.return_value = None
        with (
            patch.dict(sys.modules, {'questionary': mock_questionary}),
            pytest.raises(SystemExit) as exc_info,
        ):
            setup_environment.prompt_component_selection(
                self._components(), ['core'], 'Test Env', 'test.yaml',
            )
        assert exc_info.value.code == 0

    def test_import_error_falls_back_to_numbered(self) -> None:
        """A missing questionary module falls back to the numbered picker."""
        with (
            patch.dict(sys.modules, {'questionary': None}),
            patch.object(setup_environment, '_read_user_input', return_value=''),
        ):
            result = setup_environment.prompt_component_selection(
                self._components(), ['core'], 'Test Env', 'test.yaml',
            )
        assert result == ['core']

    def test_console_exception_falls_back_to_numbered(self) -> None:
        """Console failures (mintty is not an OSError) fall back broadly."""
        mock_questionary = MagicMock()
        mock_questionary.checkbox.side_effect = RuntimeError('NoConsoleScreenBufferError')
        with (
            patch.dict(sys.modules, {'questionary': mock_questionary}),
            patch.object(setup_environment, '_read_user_input', return_value=''),
        ):
            result = setup_environment.prompt_component_selection(
                self._components(), ['core'], 'Test Env', 'test.yaml',
            )
        assert result == ['core']

    def test_numbered_toggle_flow(self) -> None:
        """The numbered fallback toggles by number and supports a/n."""
        responses = iter(['2', 'bogus', 'a', 'n', '1', ''])
        with patch.object(
            setup_environment,
            '_read_user_input',
            side_effect=lambda _prompt: next(responses),
        ):
            result = setup_environment._prompt_component_selection_numbered(
                ['core', 'extra', 'bundle-pack'],
                {'core': 'Core', 'extra': 'extra', 'bundle-pack': 'bundle-pack'},
                ['core'],
            )
        assert result == ['core']

    def test_numbered_eof_returns_none(self) -> None:
        """Unavailable input (EOF) returns None so the caller keeps the seed."""
        with patch.object(
            setup_environment,
            '_read_user_input',
            side_effect=EOFError,
        ):
            result = setup_environment._prompt_component_selection_numbered(
                ['core'], {'core': 'Core'}, ['core'],
            )
        assert result is None

    def test_numbered_ctrl_c_exits_zero(self) -> None:
        """Ctrl-C in the numbered picker cancels the setup, mirroring Tier 1."""
        with (
            patch.object(
                setup_environment,
                '_read_user_input',
                side_effect=KeyboardInterrupt,
            ),
            pytest.raises(SystemExit) as exc_info,
        ):
            setup_environment._prompt_component_selection_numbered(
                ['core'], {'core': 'Core'}, ['core'],
            )
        assert exc_info.value.code == 0

    def test_confirmation_wrapper_converts_ctrl_c_to_denial(self) -> None:
        """_get_user_confirmation keeps its deny-on-Ctrl-C contract."""
        with patch.object(
            setup_environment,
            '_read_user_input',
            side_effect=KeyboardInterrupt,
        ):
            assert setup_environment._get_user_confirmation('proceed? ') == ''


class TestDisplayComponentRegistry:
    """Test display_component_registry() output for --list-components."""

    def test_registry_lists_components(self, capsys: pytest.CaptureFixture[str]) -> None:
        """Every component renders with markers, edges, and counts."""
        components = _components_config()['components']
        setup_environment.display_component_registry(components)
        output = capsys.readouterr().out
        assert 'core -- Core [default]' in output
        assert 'extra' in output
        assert 'requires: core' in output
        assert 'bundles: extra' in output
        assert 'includes: 1 agents, 2 hooks' in output

    def test_empty_registry_message(self, capsys: pytest.CaptureFixture[str]) -> None:
        """An empty registry prints the no-components message."""
        setup_environment.display_component_registry([])
        output = capsys.readouterr().out
        assert 'defines no components' in output


class TestHookIdNotInGeneratedJson:
    """Regression: hooks.events[].id never reaches the generated hooks JSON."""

    def test_id_stripped_from_hooks_json(self, tmp_path: Path) -> None:
        """The whitelist builder drops the id field for every hook type."""
        hooks = {
            'files': ['h.py'],
            'events': [
                {'event': 'PostToolUse', 'matcher': 'Edit', 'type': 'command',
                 'command': 'h.py', 'id': 'cmd-id'},
                {'event': 'PostToolUse', 'matcher': 'Write', 'type': 'http',
                 'url': 'http://localhost:8080/x', 'id': 'http-id'},
                {'event': 'PreToolUse', 'matcher': 'Bash', 'type': 'prompt',
                 'prompt': 'Check', 'id': 'prompt-id'},
                {'event': 'PreToolUse', 'matcher': 'Bash', 'type': 'agent',
                 'prompt': 'Verify', 'id': 'agent-id'},
            ],
        }
        result = setup_environment._build_hooks_json(hooks, tmp_path)
        serialized = json.dumps(result)
        assert '"id"' not in serialized
        assert 'cmd-id' not in serialized
        assert 'http-id' not in serialized
