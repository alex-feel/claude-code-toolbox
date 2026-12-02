"""Tests for deselection reconciliation: a re-run that deselects a component
removes what an earlier run installed.

The removal plan derives entirely from the unfiltered config
(collect_deselected_items), execution mirrors each installer's target-path
resolution (execute_deselection_cleanup), and the shared settings.json hook
union is reconciled by exact-entry stripping (_strip_hooks_from_settings).
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent / 'scripts'))

import setup_environment
from tests.test_setup_environment import _component_args
from tests.test_setup_environment import _components_config


def _resolve(config: dict[str, Any], **kw: Any) -> setup_environment.ComponentSelection:
    return setup_environment.resolve_component_selection(
        config['components'], _component_args(**kw),
    )


class TestCollectDeselectedItems:
    """Inverse-filter semantics of the removal plan."""

    def test_full_selection_collects_nothing(self) -> None:
        """When every component is selected the plan is empty."""
        config = _components_config()
        deselected = setup_environment.collect_deselected_items(
            config, _resolve(config, select='all'),
        )
        assert not setup_environment.has_deselected_items(deselected)

    def test_inactive_selection_collects_nothing(self) -> None:
        """A config without components produces an empty plan."""
        deselected = setup_environment.collect_deselected_items(
            {'name': 'Test'}, setup_environment.ComponentSelection(),
        )
        assert not setup_environment.has_deselected_items(deselected)

    def test_deselected_component_items_are_collected(self) -> None:
        """Items claimed only by deselected components enter the plan."""
        config = _components_config()
        deselected = setup_environment.collect_deselected_items(
            config, _resolve(config, select='none'),
        )
        assert deselected['agents'] == ['agents/a.md']
        assert [s['name'] for s in deselected['mcp-servers']] == ['srv2']
        assert deselected['hooks-files'] == ['hooks/h.py']
        assert [e['id'] for e in deselected['hooks-events']] == ['post-edit']

    def test_unclaimed_and_kept_items_stay_out_of_the_plan(self) -> None:
        """Mandatory items and items kept by a selected component never enter."""
        config = _components_config()
        deselected = setup_environment.collect_deselected_items(
            config, _resolve(config, select='all'),
        )
        assert deselected == {
            'agents': [], 'slash-commands': [], 'rules': [], 'skills': [],
            'mcp-servers': [], 'files-to-download': [],
            'hooks-files': [], 'hooks-events': [],
        }

    def test_plan_is_computed_from_the_unfiltered_config(self) -> None:
        """Filtering the config first would lose the dropped items."""
        config = _components_config()
        selection = _resolve(config, select='none')
        deselected = setup_environment.collect_deselected_items(config, selection)
        setup_environment.apply_component_selection(config, selection)
        after_filter = setup_environment.collect_deselected_items(config, selection)
        assert setup_environment.has_deselected_items(deselected)
        assert not setup_environment.has_deselected_items(after_filter)


class TestSelectorPathResolution:
    """Component selectors follow their items through inheritance resolution."""

    @staticmethod
    def _write(base: Path, name: str, config: dict[str, Any]) -> Path:
        import yaml
        path = base / name
        path.write_text(yaml.safe_dump(config, sort_keys=False), encoding='utf-8')
        return path

    def test_selectors_track_resolved_items_through_inherit(self, tmp_path: Path) -> None:
        """Path selectors resolve with their items; event ids stay untouched."""
        import yaml
        self._write(tmp_path, 'parent.yaml', {
            'name': 'Parent',
            'agents': ['agents/a.md'],
            'hooks': {
                'files': ['hooks/h.py'],
                'events': [{
                    'event': 'PostToolUse', 'matcher': 'Edit', 'type': 'command',
                    'command': 'h.py', 'id': 'steer',
                }],
            },
            'components': [{
                'name': 'core',
                'includes': {'agents': ['agents/a.md'], 'hooks': ['hooks/h.py', 'steer']},
            }],
        })
        leaf = self._write(tmp_path, 'leaf.yaml', {
            'name': 'Leaf', 'inherit': str(tmp_path / 'parent.yaml'),
        })
        resolved, _ = setup_environment.resolve_config_inheritance(
            yaml.safe_load(leaf.read_text(encoding='utf-8')), str(leaf),
        )
        with patch.object(setup_environment, 'warning'):
            errors = setup_environment.validate_components(resolved)
        assert errors == []
        includes = resolved['components'][0]['includes']
        assert includes['agents'][0] == resolved['agents'][0]
        assert includes['hooks'][0] == resolved['hooks']['files'][0]
        assert includes['hooks'][1] == 'steer'

    def test_merged_registry_resolves_across_list_inherit(self, tmp_path: Path) -> None:
        """A parent registry surviving a merge-keys composition still validates."""
        import yaml
        self._write(tmp_path, 'parent_a.yaml', {
            'name': 'A',
            'agents': ['agents/a.md'],
            'components': [{'name': 'core', 'includes': {'agents': ['agents/a.md']}}],
        })
        self._write(tmp_path, 'parent_b.yaml', {'name': 'B', 'agents': ['agents/b.md']})
        leaf = self._write(tmp_path, 'leaf.yaml', {
            'name': 'Leaf',
            'inherit': [
                str(tmp_path / 'parent_a.yaml'),
                {'config': str(tmp_path / 'parent_b.yaml'), 'merge-keys': ['agents', 'components']},
            ],
        })
        resolved, _ = setup_environment.resolve_config_inheritance(
            yaml.safe_load(leaf.read_text(encoding='utf-8')), str(leaf),
        )
        with patch.object(setup_environment, 'warning'):
            errors = setup_environment.validate_components(resolved)
        assert errors == []
        assert len(resolved['agents']) == 2


class TestExecuteDeselectionCleanup:
    """Removal execution against a simulated prior installation."""

    @staticmethod
    def _dirs(base: Path) -> dict[str, Path]:
        dirs = {name: base / name for name in ('agents', 'commands', 'rules', 'skills', 'hookfiles')}
        for d in dirs.values():
            d.mkdir()
        return dirs

    def test_removes_installed_artifacts_and_spares_the_rest(self, tmp_path: Path) -> None:
        """Deselected files, skill dirs, and servers are removed; others survive."""
        dirs = self._dirs(tmp_path)
        (dirs['agents'] / 'a.md').write_text('x')
        (dirs['agents'] / 'b.md').write_text('x')
        (dirs['hookfiles'] / 'h.py').write_text('x')
        (dirs['hookfiles'] / 'k.py').write_text('x')
        (dirs['skills'] / 'sk').mkdir()
        (dirs['skills'] / 'sk' / 'SKILL.md').write_text('x')
        expanded = tmp_path / 'expanded'
        expanded.mkdir()
        dest_file = expanded / 'gdir_g.txt'
        dest_file.write_text('x')

        deselected: dict[str, list[Any]] = {
            'agents': ['agents/a.md'],
            'slash-commands': [], 'rules': [],
            'skills': [{'name': 'sk'}],
            'mcp-servers': [{'name': 'srv2', 'scope': 'user'}],
            'files-to-download': [{'source': 'files/g.txt', 'dest': '~/gdir/g.txt'}],
            'hooks-files': ['hooks/h.py'],
            'hooks-events': [],
        }
        calls: list[list[str]] = []

        def fake_run(cmd: list[str], **_: Any) -> subprocess.CompletedProcess[str]:
            calls.append(cmd)
            return subprocess.CompletedProcess(cmd, 0, '', '')

        def fake_tilde(path: str, resolve: bool = False) -> str:
            del resolve
            return str(expanded / path.replace('~/', '').replace('/', '_'))

        with (
            patch.object(setup_environment, 'normalize_tilde_path', side_effect=fake_tilde),
            patch.object(setup_environment, 'find_command', return_value='claude'),
            patch.object(setup_environment, 'run_command', side_effect=fake_run),
        ):
            setup_environment.execute_deselection_cleanup(
                deselected,
                {},
                agents_dir=dirs['agents'],
                commands_dir=dirs['commands'],
                rules_dir=dirs['rules'],
                skills_dir=dirs['skills'],
                hooks_dir=dirs['hookfiles'],
                is_isolated=True,
                claude=setup_environment.setup_claude_executable(None),
                config_dir=None,
            )

        assert not (dirs['agents'] / 'a.md').exists()
        assert (dirs['agents'] / 'b.md').exists()
        assert not (dirs['hookfiles'] / 'h.py').exists()
        assert (dirs['hookfiles'] / 'k.py').exists()
        assert not (dirs['skills'] / 'sk').exists()
        assert not dest_file.exists()
        assert calls == [['claude', 'mcp', 'remove', 'srv2', '--scope', 'user']]

    def test_absent_targets_are_skipped_silently(self, tmp_path: Path) -> None:
        """A first run has nothing to remove; cleanup is a quiet no-op."""
        dirs = self._dirs(tmp_path)
        deselected: dict[str, list[Any]] = {
            'agents': ['agents/a.md'], 'slash-commands': [], 'rules': [],
            'skills': [{'name': 'sk'}], 'mcp-servers': [],
            'files-to-download': [], 'hooks-files': [], 'hooks-events': [],
        }
        with patch.object(setup_environment, 'success') as mock_success:
            setup_environment.execute_deselection_cleanup(
                deselected,
                {},
                agents_dir=dirs['agents'],
                commands_dir=dirs['commands'],
                rules_dir=dirs['rules'],
                skills_dir=dirs['skills'],
                hooks_dir=dirs['hookfiles'],
                is_isolated=True,
                claude=setup_environment.setup_claude_executable(None),
                config_dir=None,
            )
        assert not mock_success.called

    def test_basename_collision_with_surviving_item_is_skipped(self, tmp_path: Path) -> None:
        """A deselected item sharing its basename with a kept item is never deleted."""
        dirs = self._dirs(tmp_path)
        (dirs['agents'] / 'reviewer.md').write_text('kept content')
        deselected: dict[str, list[Any]] = {
            'agents': ['team-a/reviewer.md'], 'slash-commands': [], 'rules': [],
            'skills': [], 'mcp-servers': [], 'files-to-download': [],
            'hooks-files': [], 'hooks-events': [],
        }
        surviving = {'agents': ['team-b/reviewer.md']}
        setup_environment.execute_deselection_cleanup(
            deselected, surviving,
            agents_dir=dirs['agents'], commands_dir=dirs['commands'],
            rules_dir=dirs['rules'], skills_dir=dirs['skills'],
            hooks_dir=dirs['hookfiles'], is_isolated=True,
            claude=setup_environment.setup_claude_executable(None),
            config_dir=None,
        )
        assert (dirs['agents'] / 'reviewer.md').read_text() == 'kept content'

    def test_removal_name_mirrors_installer_not_source_filename(self, tmp_path: Path) -> None:
        """GitLab API raw URLs remove the literal installed basename, like the installer."""
        dirs = self._dirs(tmp_path)
        url = 'https://gitlab.com/api/v4/projects/1/repository/files/agents%2Ffoo%2Emd/raw?ref=main'
        (dirs['agents'] / 'raw').write_text('x')
        deselected: dict[str, list[Any]] = {
            'agents': [url], 'slash-commands': [], 'rules': [], 'skills': [],
            'mcp-servers': [], 'files-to-download': [], 'hooks-files': [], 'hooks-events': [],
        }
        setup_environment.execute_deselection_cleanup(
            deselected, {},
            agents_dir=dirs['agents'], commands_dir=dirs['commands'],
            rules_dir=dirs['rules'], skills_dir=dirs['skills'],
            hooks_dir=dirs['hookfiles'], is_isolated=True,
            claude=setup_environment.setup_claude_executable(None),
            config_dir=None,
        )
        assert not (dirs['agents'] / 'raw').exists()

    def test_existing_directory_dest_removes_the_contained_file(self, tmp_path: Path) -> None:
        """An is-dir dest without a trailing separator mirrors the installer's append."""
        dirs = self._dirs(tmp_path)
        dest_dir = tmp_path / 'dropzone'
        dest_dir.mkdir()
        (dest_dir / 'report.txt').write_text('x')
        deselected: dict[str, list[Any]] = {
            'agents': [], 'slash-commands': [], 'rules': [], 'skills': [],
            'mcp-servers': [],
            'files-to-download': [{'source': 'files/report.txt', 'dest': str(dest_dir)}],
            'hooks-files': [], 'hooks-events': [],
        }
        with patch.object(setup_environment, 'normalize_tilde_path', side_effect=lambda p, **_: p):
            setup_environment.execute_deselection_cleanup(
                deselected, {},
                agents_dir=dirs['agents'], commands_dir=dirs['commands'],
                rules_dir=dirs['rules'], skills_dir=dirs['skills'],
                hooks_dir=dirs['hookfiles'], is_isolated=True,
                claude=setup_environment.setup_claude_executable(None),
                config_dir=None,
            )
        assert not (dest_dir / 'report.txt').exists()
        assert dest_dir.is_dir()

    def test_surviving_download_target_is_never_deleted(self, tmp_path: Path) -> None:
        """A deselected entry resolving to a surviving entry's final path is skipped."""
        dirs = self._dirs(tmp_path)
        drop = tmp_path / 'dropzone'
        drop.mkdir()
        deployed = drop / 'config.txt'
        deployed.write_text('kept')
        deselected: dict[str, list[Any]] = {
            'agents': [], 'slash-commands': [], 'rules': [], 'skills': [],
            'mcp-servers': [],
            'files-to-download': [{'source': 'a/config.txt', 'dest': str(deployed)}],
            'hooks-files': [], 'hooks-events': [],
        }
        surviving = {
            'files-to-download': [{'source': 'b/config.txt', 'dest': str(drop) + '/'}],
        }
        with patch.object(setup_environment, 'normalize_tilde_path', side_effect=lambda p, **_: p):
            setup_environment.execute_deselection_cleanup(
                deselected, surviving,
                agents_dir=dirs['agents'], commands_dir=dirs['commands'],
                rules_dir=dirs['rules'], skills_dir=dirs['skills'],
                hooks_dir=dirs['hookfiles'], is_isolated=True,
                claude=setup_environment.setup_claude_executable(None),
                config_dir=None,
            )
        assert deployed.read_text() == 'kept'

    def test_missing_server_stderr_wording_does_not_warn(self, tmp_path: Path) -> None:
        """The real claude CLI missing-server wording is tolerated silently."""
        dirs = self._dirs(tmp_path)
        deselected: dict[str, list[Any]] = {
            'agents': [], 'slash-commands': [], 'rules': [], 'skills': [],
            'mcp-servers': [{'name': 'srv', 'scope': 'user'}],
            'files-to-download': [], 'hooks-files': [], 'hooks-events': [],
        }
        stderr = 'No user-scoped MCP server found with name: srv\n'
        with (
            patch.object(setup_environment, 'find_command', return_value='claude'),
            patch.object(
                setup_environment, 'run_command',
                return_value=subprocess.CompletedProcess([], 1, '', stderr),
            ),
            patch.object(setup_environment, 'warning') as mock_warning,
        ):
            setup_environment.execute_deselection_cleanup(
                deselected, {},
                agents_dir=dirs['agents'], commands_dir=dirs['commands'],
                rules_dir=dirs['rules'], skills_dir=dirs['skills'],
                hooks_dir=dirs['hookfiles'], is_isolated=True,
                claude=setup_environment.setup_claude_executable(None),
                config_dir=None,
            )
        assert not mock_warning.called

    def test_failed_mcp_remove_warns(self, tmp_path: Path) -> None:
        """A non-zero claude mcp remove exit surfaces as a warning."""
        dirs = self._dirs(tmp_path)
        deselected: dict[str, list[Any]] = {
            'agents': [], 'slash-commands': [], 'rules': [], 'skills': [],
            'mcp-servers': [{'name': 'srv', 'scope': 'user'}],
            'files-to-download': [], 'hooks-files': [], 'hooks-events': [],
        }
        with (
            patch.object(setup_environment, 'find_command', return_value='claude'),
            patch.object(
                setup_environment, 'run_command',
                return_value=subprocess.CompletedProcess([], 1, '', 'permission denied'),
            ),
            patch.object(setup_environment, 'warning') as mock_warning,
        ):
            setup_environment.execute_deselection_cleanup(
                deselected, {},
                agents_dir=dirs['agents'], commands_dir=dirs['commands'],
                rules_dir=dirs['rules'], skills_dir=dirs['skills'],
                hooks_dir=dirs['hookfiles'], is_isolated=True,
                claude=setup_environment.setup_claude_executable(None),
                config_dir=None,
            )
        assert any('permission denied' in str(c.args[0]) for c in mock_warning.call_args_list)

    def test_non_isolated_run_strips_hooks_from_shared_settings(self, tmp_path: Path) -> None:
        """The is_isolated gate routes hook reconciliation to the shared settings.json."""
        dirs = self._dirs(tmp_path)
        events = [{'event': 'PreToolUse', 'matcher': 'Bash', 'type': 'prompt', 'prompt': 'g', 'id': 'x'}]
        fake_home = tmp_path / 'home'
        cl_dir = fake_home / ('.cla' + 'ude')
        cl_dir.mkdir(parents=True)
        hooks_json = setup_environment._build_hooks_json({'events': events}, dirs['hookfiles'])
        (cl_dir / 'settings.json').write_text(json.dumps({'hooks': hooks_json}))
        deselected: dict[str, list[Any]] = {
            'agents': [], 'slash-commands': [], 'rules': [], 'skills': [],
            'mcp-servers': [], 'files-to-download': [], 'hooks-files': [],
            'hooks-events': events,
        }
        with patch.object(setup_environment, 'get_real_user_home', return_value=fake_home):
            setup_environment.execute_deselection_cleanup(
                deselected, {},
                agents_dir=dirs['agents'], commands_dir=dirs['commands'],
                rules_dir=dirs['rules'], skills_dir=dirs['skills'],
                hooks_dir=dirs['hookfiles'], is_isolated=False,
                claude=setup_environment.setup_claude_executable(None),
                config_dir=None,
            )
        final = json.loads((cl_dir / 'settings.json').read_text())
        assert final.get('hooks') in (None, {})

    @pytest.mark.parametrize('script_deselected', [True, False], ids=['script-deselected', 'script-kept'])
    def test_non_isolated_run_strips_exec_form_script_hook(self, tmp_path: Path, script_deselected: bool) -> None:
        """An exec-form hook naming a hooks.files script is stripped from the shared settings.json.

        The writer folds a listed script into the launcher's argument list, so
        the reconciliation builds the deselected events against every
        hooks.files entry of the configuration, whether the script leaves with
        its event or another component keeps it.
        """
        dirs = self._dirs(tmp_path)
        events = [{
            'event': 'PostToolUse', 'matcher': 'Edit', 'type': 'command',
            'command': 'linter.py', 'args': ['--fix'], 'id': 'lint-exec',
        }]
        files = ['hooks/linter.py']
        fake_home = tmp_path / 'home'
        cl_dir = fake_home / ('.cla' + 'ude')
        cl_dir.mkdir(parents=True)
        written = setup_environment._build_hooks_json({'files': files, 'events': events}, dirs['hookfiles'])
        assert written != setup_environment._build_hooks_json({'events': events}, dirs['hookfiles'])
        (cl_dir / 'settings.json').write_text(json.dumps({'hooks': written, 'model': 'opus'}))
        deselected: dict[str, list[Any]] = {
            'agents': [], 'slash-commands': [], 'rules': [], 'skills': [],
            'mcp-servers': [], 'files-to-download': [],
            'hooks-files': files if script_deselected else [],
            'hooks-events': events,
        }
        surviving = {'hooks': {'files': [] if script_deselected else files, 'events': []}}
        with patch.object(setup_environment, 'get_real_user_home', return_value=fake_home):
            setup_environment.execute_deselection_cleanup(
                deselected, surviving,
                agents_dir=dirs['agents'], commands_dir=dirs['commands'],
                rules_dir=dirs['rules'], skills_dir=dirs['skills'],
                hooks_dir=dirs['hookfiles'], is_isolated=False,
                claude=setup_environment.setup_claude_executable(None),
                config_dir=None,
            )
        assert json.loads((cl_dir / 'settings.json').read_text()) == {'hooks': {}, 'model': 'opus'}

    def test_profile_scope_needs_no_explicit_removal(self, tmp_path: Path) -> None:
        """Profile-scoped servers are reconciled by the mcp.json rebuild."""
        dirs = self._dirs(tmp_path)
        deselected: dict[str, list[Any]] = {
            'agents': [], 'slash-commands': [], 'rules': [], 'skills': [],
            'mcp-servers': [{'name': 'p', 'scope': 'profile'}],
            'files-to-download': [], 'hooks-files': [], 'hooks-events': [],
        }
        with (
            patch.object(setup_environment, 'find_command', return_value='claude'),
            patch.object(setup_environment, 'run_command') as mock_run,
        ):
            setup_environment.execute_deselection_cleanup(
                deselected,
                {},
                agents_dir=dirs['agents'],
                commands_dir=dirs['commands'],
                rules_dir=dirs['rules'],
                skills_dir=dirs['skills'],
                hooks_dir=dirs['hookfiles'],
                is_isolated=True,
                claude=setup_environment.setup_claude_executable(None),
                config_dir=None,
            )
        assert not mock_run.called


class TestStripHooksFromSettings:
    """Exact-entry reconciliation of the shared settings.json hook union."""

    def test_deselected_entries_are_stripped_and_others_kept(self, tmp_path: Path) -> None:
        """Only the deselected events' generated entries are removed."""
        hooks_dir = tmp_path / 'hookfiles'
        hooks_dir.mkdir()
        deselected_events = [
            {'event': 'PreToolUse', 'matcher': 'Bash', 'type': 'prompt', 'prompt': 'gate', 'id': 'x'},
        ]
        kept_events = [
            {'event': 'PreToolUse', 'matcher': 'Bash', 'type': 'prompt', 'prompt': 'other'},
        ]
        hooks_json = setup_environment._build_hooks_json(
            {'events': deselected_events + kept_events}, hooks_dir,
        )
        settings_path = tmp_path / 'settings.json'
        settings_path.write_text(json.dumps({'hooks': hooks_json, 'model': 'opus'}))

        removed = setup_environment._strip_hooks_from_settings(
            settings_path, deselected_events, hooks_dir, hook_files=[],
        )

        assert removed == 1
        final = json.loads(settings_path.read_text())
        assert final['model'] == 'opus'
        remaining = final['hooks']['PreToolUse']
        assert len(remaining) == 1
        assert remaining[0]['hooks'][0]['prompt'] == 'other'

    def test_missing_file_and_empty_plan_are_noops(self, tmp_path: Path) -> None:
        """No file or no deselected events means nothing to reconcile."""
        hooks_dir = tmp_path
        assert setup_environment._strip_hooks_from_settings(
            tmp_path / 'absent.json', [{'event': 'Stop'}], hooks_dir, hook_files=[],
        ) == 0
        settings_path = tmp_path / 'settings.json'
        settings_path.write_text('{}')
        assert setup_environment._strip_hooks_from_settings(settings_path, [], hooks_dir, hook_files=[]) == 0

    def test_pre_quoting_entries_still_match(self, tmp_path: Path) -> None:
        """Entries written before path quoting existed are still stripped.

        Earlier toolbox versions wrote hook commands with unquoted built
        paths; the current builder quotes them. The reconciliation matches
        the command quote-insensitively so upgraded installs still strip
        deselected hooks instead of orphaning an entry whose file the
        cleanup deletes.
        """
        hooks_dir = tmp_path / 'hookfiles'
        hooks_dir.mkdir()
        deselected_events = [
            {'event': 'PostToolUse', 'matcher': 'Edit', 'type': 'command',
             'command': 'linter.py', 'id': 'lint'},
        ]
        script = (hooks_dir / 'linter.py').as_posix()
        legacy_entry = {
            'type': 'command',
            'command': f'uv run --no-project --python 3.12 {script}',
        }
        settings_path = tmp_path / 'settings.json'
        settings_path.write_text(json.dumps({
            'hooks': {'PostToolUse': [{'matcher': 'Edit', 'hooks': [legacy_entry]}]},
        }))

        removed = setup_environment._strip_hooks_from_settings(
            settings_path, deselected_events, hooks_dir, hook_files=['hooks/linter.py'],
        )

        assert removed == 1
        final = json.loads(settings_path.read_text())
        assert final['hooks'] == {}

    def test_genuinely_different_command_is_kept(self, tmp_path: Path) -> None:
        """A command differing beyond quoting never matches."""
        hooks_dir = tmp_path / 'hookfiles'
        hooks_dir.mkdir()
        deselected_events = [
            {'event': 'PostToolUse', 'matcher': 'Edit', 'type': 'command',
             'command': 'linter.py', 'id': 'lint'},
        ]
        other_script = (hooks_dir / 'other.py').as_posix()
        settings_path = tmp_path / 'settings.json'
        settings_path.write_text(json.dumps({
            'hooks': {'PostToolUse': [{'matcher': 'Edit', 'hooks': [
                {'type': 'command', 'command': f'uv run --no-project --python 3.12 {other_script}'},
            ]}]},
        }))

        removed = setup_environment._strip_hooks_from_settings(
            settings_path, deselected_events, hooks_dir, hook_files=['hooks/linter.py'],
        )

        assert removed == 0
        final = json.loads(settings_path.read_text())
        assert len(final['hooks']['PostToolUse'][0]['hooks']) == 1

    def test_program_command_quote_variant_is_never_matched(self, tmp_path: Path) -> None:
        """A program command is compared exactly, never quote-insensitively.

        Quote-insensitive matching applies only to built script commands; in
        any other command quotes are literal content, so deselecting the
        program my-tool must not remove a kept hook whose command is
        '"my-tool"'.
        """
        hooks_dir = tmp_path / 'hookfiles'
        hooks_dir.mkdir()
        deselected_events = [
            {'event': 'Stop', 'type': 'command', 'command': 'my-tool',
             'args': ['hook', 'stop'], 'id': 'tool-stop'},
        ]
        settings_path = tmp_path / 'settings.json'
        settings_path.write_text(json.dumps({
            'hooks': {'Stop': [{'matcher': '', 'hooks': [
                {'type': 'command', 'command': '"my-tool"', 'args': ['hook', 'stop']},
            ]}]},
        }))

        removed = setup_environment._strip_hooks_from_settings(
            settings_path, deselected_events, hooks_dir, hook_files=[],
        )

        assert removed == 0
        final = json.loads(settings_path.read_text())
        assert len(final['hooks']['Stop'][0]['hooks']) == 1

    def test_deselected_program_command_strips_its_entry(self, tmp_path: Path) -> None:
        """A deselected program on PATH strips the exact entry the writer wrote."""
        hooks_dir = tmp_path / 'hookfiles'
        hooks_dir.mkdir()
        deselected_events = [
            {'event': 'Stop', 'type': 'command', 'command': 'my-tool',
             'args': ['hook', 'stop'], 'async-rewake': True, 'timeout': 86400, 'id': 'tool-stop'},
        ]
        settings_path = tmp_path / 'settings.json'
        settings_path.write_text(json.dumps({
            'hooks': {'Stop': [{'matcher': '', 'hooks': [
                {'type': 'command', 'command': 'my-tool', 'args': ['hook', 'stop'],
                 'asyncRewake': True, 'timeout': 86400},
            ]}]},
        }))

        removed = setup_environment._strip_hooks_from_settings(
            settings_path, deselected_events, hooks_dir, hook_files=[],
        )

        assert removed == 1
        assert json.loads(settings_path.read_text()) == {'hooks': {}}

    def test_built_file_command_pattern_locks_builder_grammar(self, tmp_path: Path) -> None:
        """The quote-normalization gate matches exactly the builder's output shapes."""
        pattern = setup_environment._BUILT_FILE_COMMAND_PATTERN
        for reference, config in [
            ('a.py', None),
            ('a.py', 'c.yaml'),
            ('a.js', None),
            ('a.mjs', 'c.json'),
            ('a.sh', None),
            ('a.sh', 'c.yaml'),
        ]:
            built = setup_environment._build_file_command(reference, config, tmp_path)
            assert pattern.fullmatch(built), built
        for direct in ['echo "test"', 'echo test', 'bash -c "run me"']:
            assert not pattern.fullmatch(direct), direct

    def test_non_command_field_difference_is_kept(self, tmp_path: Path) -> None:
        """Quote-insensitive matching still requires every other field to be equal."""
        hooks_dir = tmp_path / 'hookfiles'
        hooks_dir.mkdir()
        deselected_events = [
            {'event': 'PostToolUse', 'matcher': 'Edit', 'type': 'command',
             'command': 'linter.py', 'id': 'lint'},
        ]
        script = (hooks_dir / 'linter.py').as_posix()
        settings_path = tmp_path / 'settings.json'
        settings_path.write_text(json.dumps({
            'hooks': {'PostToolUse': [{'matcher': 'Edit', 'hooks': [
                {'type': 'command',
                 'command': f'uv run --no-project --python 3.12 {script}',
                 'async': True},
            ]}]},
        }))

        removed = setup_environment._strip_hooks_from_settings(
            settings_path, deselected_events, hooks_dir, hook_files=['hooks/linter.py'],
        )

        assert removed == 0
