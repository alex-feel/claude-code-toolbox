"""Tests enforcing standalone script policy and code identity between scripts.

Verifies that install_claude.py and setup_environment.py are fully standalone
(no cross-imports) and that designated shared code elements remain identical.
"""

import ast
import re
import textwrap
from pathlib import Path

import pytest

SCRIPTS_DIR = Path(__file__).parent.parent / 'scripts'
INSTALL_CLAUDE = SCRIPTS_DIR / 'install_claude.py'
SETUP_ENVIRONMENT = SCRIPTS_DIR / 'setup_environment.py'


def _read_source(path: Path) -> str:
    return path.read_text(encoding='utf-8')


def _extract_function_source(source: str, func_name: str) -> str:
    """Extract function body source using AST for reliable boundary detection."""
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == func_name:
            # Top-level function only (not nested)
            lines = source.splitlines()
            func_lines = lines[node.lineno - 1 : node.end_lineno]
            return textwrap.dedent('\n'.join(func_lines))
    msg = f'Function {func_name!r} not found'
    raise ValueError(msg)


def _extract_class_source(source: str, class_name: str) -> str:
    """Extract class body source using AST for reliable boundary detection."""
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef) and node.name == class_name:
            lines = source.splitlines()
            class_lines = lines[node.lineno - 1 : node.end_lineno]
            return textwrap.dedent('\n'.join(class_lines))
    msg = f'Class {class_name!r} not found'
    raise ValueError(msg)


class TestNoCrossImports:
    """Enforce that scripts never import from each other."""

    def test_install_claude_does_not_import_setup_environment(self) -> None:
        source = _read_source(INSTALL_CLAUDE)
        # Check for any form of import from setup_environment
        assert 'from setup_environment' not in source, (
            'install_claude.py imports from setup_environment -- violates standalone policy'
        )
        assert 'import setup_environment' not in source, (
            'install_claude.py imports setup_environment -- violates standalone policy'
        )

    def test_setup_environment_does_not_import_install_claude(self) -> None:
        source = _read_source(SETUP_ENVIRONMENT)
        # Use regex to find actual import statements (not comments or strings)
        import_pattern = re.compile(
            r'^\s*(?:from\s+install_claude\s+import|import\s+install_claude)',
            re.MULTILINE,
        )
        matches = import_pattern.findall(source)
        assert not matches, (
            f'setup_environment.py imports from install_claude -- violates standalone policy: {matches}'
        )


class TestFindCommandIdentity:
    """Enforce that find_command() is identical in both scripts."""

    def test_find_command_bodies_identical(self) -> None:
        ic_source = _read_source(INSTALL_CLAUDE)
        se_source = _read_source(SETUP_ENVIRONMENT)

        ic_func = _extract_function_source(ic_source, 'find_command')
        se_func = _extract_function_source(se_source, 'find_command')

        # Normalize whitespace for comparison
        ic_normalized = '\n'.join(line.rstrip() for line in ic_func.splitlines())
        se_normalized = '\n'.join(line.rstrip() for line in se_func.splitlines())

        assert ic_normalized == se_normalized, (
            'find_command() has diverged between install_claude.py and setup_environment.py. '
            'Both copies must remain identical.'
        )


class TestPreferWindowsExecutableIdentity:
    """Enforce that _prefer_windows_executable() is identical in both scripts."""

    def test_prefer_windows_executable_bodies_identical(self) -> None:
        ic_source = _read_source(INSTALL_CLAUDE)
        se_source = _read_source(SETUP_ENVIRONMENT)

        ic_func = _extract_function_source(ic_source, '_prefer_windows_executable')
        se_func = _extract_function_source(se_source, '_prefer_windows_executable')

        # Normalize whitespace for comparison
        ic_normalized = '\n'.join(line.rstrip() for line in ic_func.splitlines())
        se_normalized = '\n'.join(line.rstrip() for line in se_func.splitlines())

        assert ic_normalized == se_normalized, (
            '_prefer_windows_executable() has diverged between install_claude.py '
            'and setup_environment.py. Both copies must remain identical.'
        )


class TestMachineClaudeLookupIdentity:
    """Enforce that the helpers keeping a profile's own release out of the machine lookup are identical."""

    @pytest.mark.parametrize('func_name', ['_is_profile_release_file', '_machine_claude_search_path'])
    def test_function_bodies_identical(self, func_name: str) -> None:
        TestSudoFallbackHelpersIdentity._assert_function_bodies_identical(func_name)

    def test_release_check_reads_the_manifest_the_setup_writes(self) -> None:
        """The check names the manifest file and the record field the setup itself writes the release into."""
        se_source = _read_source(SETUP_ENVIRONMENT)
        literals = {
            node.value
            for node in ast.walk(ast.parse(textwrap.dedent(_extract_function_source(se_source, '_is_profile_release_file'))))
            if isinstance(node, ast.Constant) and isinstance(node.value, str)
        }

        assert _module_constant(se_source, 'MANIFEST_FILENAME') in literals
        assert _module_constant(se_source, 'PROFILE_RELEASE_RECORD_KEY') in literals
        assert _module_constant(se_source, 'PROFILE_RELEASE_DIR') == 'bin'


class TestLineBufferOutputStreamsIdentity:
    """Enforce that _line_buffer_output_streams() is identical in both scripts."""

    def test_line_buffer_output_streams_bodies_identical(self) -> None:
        ic_func = _extract_function_source(_read_source(INSTALL_CLAUDE), '_line_buffer_output_streams')
        se_func = _extract_function_source(_read_source(SETUP_ENVIRONMENT), '_line_buffer_output_streams')

        ic_normalized = '\n'.join(line.rstrip() for line in ic_func.splitlines())
        se_normalized = '\n'.join(line.rstrip() for line in se_func.splitlines())

        assert ic_normalized == se_normalized, (
            '_line_buffer_output_streams() has diverged between install_claude.py '
            'and setup_environment.py. Both copies must remain identical.'
        )


class TestColorsClassIdentity:
    """Enforce that Colors class is identical in both scripts."""

    def test_colors_class_bodies_identical(self) -> None:
        ic_source = _read_source(INSTALL_CLAUDE)
        se_source = _read_source(SETUP_ENVIRONMENT)

        ic_class = _extract_class_source(ic_source, 'Colors')
        se_class = _extract_class_source(se_source, 'Colors')

        # Normalize whitespace for comparison
        ic_normalized = '\n'.join(line.rstrip() for line in ic_class.splitlines())
        se_normalized = '\n'.join(line.rstrip() for line in se_class.splitlines())

        assert ic_normalized == se_normalized, (
            'Colors class has diverged between install_claude.py and setup_environment.py. '
            'Both copies must remain identical.'
        )


class TestGetRealUserHomeIdentity:
    """Enforce that get_real_user_home() is identical in both scripts."""

    def test_get_real_user_home_identical(self) -> None:
        """get_real_user_home() must have identical body in both scripts."""
        ic_source = _read_source(INSTALL_CLAUDE)
        se_source = _read_source(SETUP_ENVIRONMENT)

        ic_func = _extract_function_source(ic_source, 'get_real_user_home')
        se_func = _extract_function_source(se_source, 'get_real_user_home')

        # Normalize whitespace for comparison
        ic_normalized = '\n'.join(line.rstrip() for line in ic_func.splitlines())
        se_normalized = '\n'.join(line.rstrip() for line in se_func.splitlines())

        assert ic_normalized == se_normalized, (
            'get_real_user_home() has diverged between install_claude.py '
            'and setup_environment.py. Both copies must remain identical.'
        )


class TestSudoFallbackHelpersIdentity:
    """Enforce that the npm sudo fallback helpers are identical in both scripts."""

    @staticmethod
    def _assert_function_bodies_identical(func_name: str) -> None:
        ic_source = _read_source(INSTALL_CLAUDE)
        se_source = _read_source(SETUP_ENVIRONMENT)

        ic_func = _extract_function_source(ic_source, func_name)
        se_func = _extract_function_source(se_source, func_name)

        # Normalize whitespace for comparison
        ic_normalized = '\n'.join(line.rstrip() for line in ic_func.splitlines())
        se_normalized = '\n'.join(line.rstrip() for line in se_func.splitlines())

        assert ic_normalized == se_normalized, (
            f'{func_name}() has diverged between install_claude.py and '
            f'setup_environment.py. Both copies must remain identical.'
        )

    def test_dev_tty_sudo_available_bodies_identical(self) -> None:
        self._assert_function_bodies_identical('_dev_tty_sudo_available')

    def test_run_with_sudo_fallback_bodies_identical(self) -> None:
        self._assert_function_bodies_identical('_run_with_sudo_fallback')

    def test_needs_sudo_for_npm_bodies_identical(self) -> None:
        self._assert_function_bodies_identical('needs_sudo_for_npm')


def _module_assignment_value(source: str, name: str) -> ast.expr:
    """Return the expression a module-level assignment gives ``name``."""
    for node in ast.parse(source).body:
        if isinstance(node, ast.Assign) and any(
            isinstance(target, ast.Name) and target.id == name for target in node.targets
        ):
            return node.value
    msg = f'Module constant {name!r} not found'
    raise ValueError(msg)


def _module_constant(source: str, name: str) -> object:
    """Return the literal value a module-level assignment gives ``name``."""
    return ast.literal_eval(_module_assignment_value(source, name))


def _module_assignment(source: str, name: str) -> str:
    """Return the expression a module-level assignment gives ``name``, as normalized source text."""
    return ast.unparse(_module_assignment_value(source, name))


class TestReleaseInstallHelpersIdentity:
    """Enforce that the release-bucket and running-binary helpers are identical in both scripts."""

    @pytest.mark.parametrize(
        'func_name',
        ['_get_gcs_platform_path', '_cleanup_old_file_before_rename', '_get_unique_old_path', '_rename_running_file_aside'],
    )
    def test_function_bodies_identical(self, func_name: str) -> None:
        TestSudoFallbackHelpersIdentity._assert_function_bodies_identical(func_name)

    def test_releases_base_url_identical(self) -> None:
        ic_value = _module_constant(_read_source(INSTALL_CLAUDE), 'CLAUDE_RELEASES_BASE_URL')
        se_value = _module_constant(_read_source(SETUP_ENVIRONMENT), 'CLAUDE_RELEASES_BASE_URL')

        assert ic_value == se_value, (
            f'CLAUDE_RELEASES_BASE_URL diverged: install_claude={ic_value!r} vs setup_environment={se_value!r}'
        )

    def test_exact_release_version_pattern_identical(self) -> None:
        ic_value = _module_assignment(_read_source(INSTALL_CLAUDE), 'EXACT_RELEASE_VERSION_PATTERN')
        se_value = _module_assignment(_read_source(SETUP_ENVIRONMENT), 'EXACT_RELEASE_VERSION_PATTERN')

        assert ic_value == se_value, (
            f'EXACT_RELEASE_VERSION_PATTERN diverged: install_claude={ic_value} vs setup_environment={se_value}'
        )
        assert ic_value == "re.compile('\\\\d+\\\\.\\\\d+\\\\.\\\\d+')"


class TestShellConfigFilesIdentity:
    """Enforce that shell config file lists are identical in both scripts."""

    def test_get_shell_config_files_structural_match(self) -> None:
        """Both scripts must produce the same 7 shell config files with
        identical conditional filtering logic."""
        ic_source = _read_source(INSTALL_CLAUDE)
        se_source = _read_source(SETUP_ENVIRONMENT)

        ic_func = _extract_function_source(ic_source, '_get_shell_config_files')
        se_func = _extract_function_source(se_source, 'get_all_shell_config_files')

        # Both must contain the same set of 7 shell config file paths
        shell_files = [
            '.bashrc', '.bash_profile', '.profile',
            '.zshenv', '.zprofile', '.zshrc',
            'config.fish',
        ]
        for filename in shell_files:
            assert filename in ic_func, (
                f'{filename!r} missing from _get_shell_config_files() in install_claude.py'
            )
            assert filename in se_func, (
                f'{filename!r} missing from get_all_shell_config_files() in setup_environment.py'
            )

        # Both must use get_real_user_home() for home directory
        assert 'get_real_user_home()' in ic_func, (
            '_get_shell_config_files() must use get_real_user_home()'
        )
        assert 'get_real_user_home()' in se_func, (
            'get_all_shell_config_files() must use get_real_user_home()'
        )

        # Both must have Linux conditional zsh check
        assert "shutil.which('zsh')" in ic_func, (
            '_get_shell_config_files() missing Linux zsh conditional check'
        )
        assert "shutil.which('zsh')" in se_func, (
            'get_all_shell_config_files() missing Linux zsh conditional check'
        )

        # Both must have fish conditional check (cross-platform)
        assert "shutil.which('fish')" in ic_func, (
            '_get_shell_config_files() missing fish conditional check'
        )
        assert "shutil.which('fish')" in se_func, (
            'get_all_shell_config_files() missing fish conditional check'
        )


class TestFishConfigDetectionIdentity:
    """Enforce that Fish config detection uses the same pattern in both scripts."""

    def test_fish_detection_pattern_identical(self) -> None:
        """Both scripts must detect Fish config files using the same string check."""
        ic_source = _read_source(INSTALL_CLAUDE)
        se_source = _read_source(SETUP_ENVIRONMENT)

        ic_func = _extract_function_source(ic_source, '_is_fish_config')
        se_func_export = _extract_function_source(se_source, '_get_export_line')

        # install_claude.py uses _is_fish_config with 'fish' in str(config_file)
        assert "'fish' in str(" in ic_func, (
            '_is_fish_config() must use "fish" in str() pattern'
        )
        # setup_environment.py uses the same pattern inline
        assert "'fish' in str(" in se_func_export, (
            '_get_export_line() must use "fish" in str() pattern'
        )


class TestMarkerBlockConstantsIdentity:
    """Enforce that marker block constants are identical in both scripts."""

    def test_marker_start_constants_identical(self) -> None:
        """Marker block START string values must be identical across both scripts."""
        ic_source = _read_source(INSTALL_CLAUDE)
        se_source = _read_source(SETUP_ENVIRONMENT)

        ic_start = re.search(
            r"SHELL_CONFIG_MARKER_START\s*=\s*['\"](.+?)['\"]", ic_source,
        )
        se_start = re.search(
            r"ENV_VAR_MARKER_START\s*=\s*['\"](.+?)['\"]", se_source,
        )

        assert ic_start is not None, 'install_claude.py must define SHELL_CONFIG_MARKER_START'
        assert se_start is not None, 'setup_environment.py must define ENV_VAR_MARKER_START'
        assert ic_start.group(1) == se_start.group(1), (
            f'Marker START diverged: install_claude={ic_start.group(1)!r} '
            f'vs setup_environment={se_start.group(1)!r}'
        )

    def test_marker_end_constants_identical(self) -> None:
        """Marker block END string values must be identical across both scripts."""
        ic_source = _read_source(INSTALL_CLAUDE)
        se_source = _read_source(SETUP_ENVIRONMENT)

        ic_end = re.search(
            r"SHELL_CONFIG_MARKER_END\s*=\s*['\"](.+?)['\"]", ic_source,
        )
        se_end = re.search(
            r"ENV_VAR_MARKER_END\s*=\s*['\"](.+?)['\"]", se_source,
        )

        assert ic_end is not None, 'install_claude.py must define SHELL_CONFIG_MARKER_END'
        assert se_end is not None, 'setup_environment.py must define ENV_VAR_MARKER_END'
        assert ic_end.group(1) == se_end.group(1), (
            f'Marker END diverged: install_claude={ic_end.group(1)!r} '
            f'vs setup_environment={se_end.group(1)!r}'
        )


class TestGlobalConfigExcludedKeysParity:
    """Enforce GLOBAL_CONFIG_EXCLUDED_KEYS parity between setup_environment.py and environment_config.py."""

    def test_keys_match(self) -> None:
        """GLOBAL_CONFIG_EXCLUDED_KEYS must be identical in both files."""
        from scripts.models.environment_config import GLOBAL_CONFIG_EXCLUDED_KEYS as MODEL_EXCLUDED_KEYS
        from scripts.setup_environment import GLOBAL_CONFIG_EXCLUDED_KEYS as SETUP_EXCLUDED_KEYS

        assert SETUP_EXCLUDED_KEYS == MODEL_EXCLUDED_KEYS, (
            f'GLOBAL_CONFIG_EXCLUDED_KEYS mismatch: '
            f'setup_environment.py has {sorted(SETUP_EXCLUDED_KEYS)}, '
            f'environment_config.py has {sorted(MODEL_EXCLUDED_KEYS)}'
        )


class TestNoCliImports:
    """Enforce that neither standalone script imports the cli dispatcher module.

    The check is import-statement-shaped (AST) rather than a substring scan,
    because setup_environment.py legitimately builds a ``<package>.cli`` module
    path as a runtime string for its UAC relaunch command line.
    """

    @staticmethod
    def _imported_module_names(source: str) -> set[str]:
        # ImportFrom records both the module path and the full dotted path of
        # every imported alias, so 'from scripts import cli' yields
        # 'scripts.cli' and 'from . import cli' yields '.cli' -- recording
        # only node.module would miss both forms of importing the dispatcher
        names: set[str] = set()
        for node in ast.walk(ast.parse(source)):
            if isinstance(node, ast.Import):
                names.update(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom):
                prefix = '.' * node.level + (node.module or '')
                if node.module:
                    names.add(prefix)
                names.update(
                    f'{prefix}.{alias.name}' if node.module else f'{prefix}{alias.name}'
                    for alias in node.names
                )
        return names

    @pytest.mark.parametrize(
        'snippet',
        [
            'import cli',
            'import scripts.cli',
            'from cli import main',
            'from scripts import cli',
            'from scripts.cli import main',
            'from . import cli',
            'from .cli import main',
        ],
    )
    def test_helper_flags_every_cli_import_form(self, snippet: str) -> None:
        imported = self._imported_module_names(snippet)
        assert any(name == 'cli' or name.endswith('.cli') for name in imported), (
            f'helper missed the cli import in {snippet!r}: {sorted(imported)}'
        )

    @pytest.mark.parametrize(
        'snippet',
        [
            "module_path = f'{package}.cli'",
            'import client',
            'from scripts import client',
        ],
    )
    def test_helper_ignores_non_cli_forms(self, snippet: str) -> None:
        imported = self._imported_module_names(snippet)
        assert not any(name == 'cli' or name.endswith('.cli') for name in imported), (
            f'helper false-positived on {snippet!r}: {sorted(imported)}'
        )

    @pytest.mark.parametrize('script_path', [INSTALL_CLAUDE, SETUP_ENVIRONMENT])
    def test_standalone_script_does_not_import_cli(self, script_path: Path) -> None:
        imported = self._imported_module_names(_read_source(script_path))
        cli_imports = {name for name in imported if name == 'cli' or name.endswith('.cli')}
        assert not cli_imports, (
            f'{script_path.name} imports the cli dispatcher -- violates standalone policy: {sorted(cli_imports)}'
        )
