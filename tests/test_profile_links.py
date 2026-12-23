"""Unit tests for the link layer of setup_environment.py.

Covers the link-dirs parser, the per-key precedence of the link values, the
manifest record, the on-disk plan of Step 3, the link rules, the dependent
registry, and the helpers a dependent run uses.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any
from typing import cast
from unittest.mock import patch

import pytest

from scripts import setup_environment
from scripts.setup_environment import LINKABLE_PROFILE_DIRS
from scripts.setup_environment import LinkSource
from scripts.setup_environment import LinkSpec
from scripts.setup_environment import content_dependents
from scripts.setup_environment import link_request_errors
from scripts.setup_environment import parse_link_dirs
from scripts.setup_environment import plan_profile_links
from scripts.setup_environment import resolve_link_spec

_REAL_INSTALLED_PROFILES = setup_environment.installed_profiles


def _args(
    *,
    config: str | None = None,
    link_dirs: str | None = None,
    link_from: str | None = None,
    env: dict[str, str] | None = None,
    select: str | None = None,
    skip_install: bool = True,
    run_all_commands: bool = False,
    remove_leftovers: bool = False,
) -> argparse.Namespace:
    """Build resolved arguments the way main() does."""
    namespace = argparse.Namespace(
        config=config, yes=True, dry_run=False, skip_install=skip_install, no_admin=True, env_vars=None,
        select=select, with_=None, without=None, list_components=False, command_names=None, profile=None,
        switch_config=False, child_run=False, for_dependent=None, link_dirs=link_dirs, link_from=link_from,
        run_all_commands=run_all_commands, remove_leftovers=remove_leftovers,
    )
    cleared = {twin.variable: '' for twin in setup_environment.ENV_TWINS}
    with patch.dict(os.environ, {**cleared, **(env or {})}, clear=False):
        return setup_environment.resolve_args(namespace)


def _manifest(
    directory: Path,
    name: str | None,
    *,
    link: dict[str, Any] | None = None,
    config_source: str = 'https://example.com/team.yaml',
    yaml_values: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Write a manifest with a link record and return it."""
    directory.mkdir(parents=True, exist_ok=True)
    manifest: dict[str, Any] = {
        'name': name,
        'version': None,
        'claude_code_version': None,
        'config_source': config_source,
        'config_source_url': config_source,
        'config_source_type': 'url',
        'config_identity': setup_environment.config_identity_of(config_source),
        'config_digest': None,
        'installed_at': '2026-01-01T00:00:00+00:00',
        'command_names': [name] if name else [],
        'components': None,
        'link': link,
        'origins': {'command_names': 'cli' if name else None, 'components': 'yaml'},
        'yaml_values': yaml_values if yaml_values is not None else {'command_names': [], 'components': []},
        'machine_wide_destinations': [],
        'os_env_written': [],
        'settings_written': [],
        'mcp_servers': [],
        'files_written': [],
    }
    (directory / 'manifest.json').write_text(json.dumps(manifest), encoding='utf-8')
    return manifest


def _record(dirs: list[str], source: str = 'base', dirs_origin: str = 'cli', source_origin: str = 'cli') -> dict[str, Any]:
    return {'dirs': dirs, 'source': source, 'origins': {'dirs': dirs_origin, 'source': source_origin}}


class TestParseLinkDirs:
    """parse_link_dirs() accepts entries, all and none, in either value shape."""

    def test_all_expands_to_every_entry_in_display_order(self) -> None:
        assert parse_link_dirs('ALL', '--link-dirs') == (list(LINKABLE_PROFILE_DIRS), [])

    def test_none_is_no_entry(self) -> None:
        assert parse_link_dirs(['none'], 'link-dirs') == ([], [])

    def test_entries_are_ordered_and_case_insensitive(self) -> None:
        assert parse_link_dirs('projects, Skills ,hooks', '--link-dirs') == (['skills', 'hooks', 'projects'], [])

    @pytest.mark.parametrize(
        ('value', 'message'),
        [
            ('settings', 'names unknown entries: settings'),
            ('all,skills', '"all" stands alone'),
            ('skills,skills', 'lists an entry twice'),
            ('skills,', 'lists an empty entry'),
            (3, 'expected a comma-separated list'),
        ],
    )
    def test_invalid_values_name_the_source(self, value: object, message: str) -> None:
        entries, errors = parse_link_dirs(value, 'CLAUDE_CODE_TOOLBOX_LINK_DIRS')
        assert entries == []
        assert len(errors) == 1
        assert message in errors[0]
        assert 'CLAUDE_CODE_TOOLBOX_LINK_DIRS' in errors[0]


class TestResolveLinkSpec:
    """Per key: typed, environment, remembered, configuration, default."""

    def test_default_links_nothing_from_base(self) -> None:
        spec, errors = resolve_link_spec(_args(), {}, None)
        assert errors == []
        assert spec == LinkSpec([], 'base', 'default', 'default')
        assert spec.record() is None

    def test_typed_values_win_and_are_recorded(self) -> None:
        spec, errors = resolve_link_spec(
            _args(link_dirs='all', link_from='team-1', env={'CLAUDE_CODE_TOOLBOX_LINK_DIRS': 'projects'}),
            {'link-dirs': ['projects'], 'link-from': 'other'},
            None,
        )
        assert errors == []
        assert spec.dirs == list(LINKABLE_PROFILE_DIRS)
        assert spec.source == 'team-1'
        assert (spec.dirs_origin, spec.source_origin) == ('cli', 'cli')
        assert spec.typed
        assert spec.record() == _record(list(LINKABLE_PROFILE_DIRS), 'team-1')

    def test_environment_values_rank_second(self) -> None:
        spec, errors = resolve_link_spec(
            _args(env={'CLAUDE_CODE_TOOLBOX_LINK_DIRS': 'projects', 'CLAUDE_CODE_TOOLBOX_LINK_FROM': 'team-1'}),
            {'link-dirs': ['all']},
            None,
        )
        assert errors == []
        assert spec.dirs == ['projects']
        assert spec.source == 'team-1'
        assert (spec.dirs_origin, spec.source_origin) == ('env', 'env')
        assert spec.typed

    def test_remembered_content_link_beats_the_configuration_whatever_its_origin(self, tmp_path: Path) -> None:
        manifest = _manifest(tmp_path, 'dep', link=_record(['skills', 'projects'], 'team-1', 'yaml', 'yaml'))
        spec, errors = resolve_link_spec(_args(), {'link-dirs': ['projects']}, manifest)
        assert errors == []
        assert spec.dirs == ['skills', 'projects']
        assert spec.source == 'team-1'
        assert spec.dirs_remembered
        assert spec.source_remembered
        assert (spec.dirs_origin, spec.source_origin) == ('yaml', 'yaml')
        assert not spec.typed

    def test_remembered_projects_link_is_kept_only_when_typed_or_from_the_environment(self, tmp_path: Path) -> None:
        typed = _manifest(tmp_path / 'a', 'dep', link=_record(['projects'], 'base', 'env', 'default'))
        spec, _ = resolve_link_spec(_args(), {}, typed)
        assert spec.dirs == ['projects']
        assert spec.dirs_remembered
        assert spec.dirs_origin == 'env'
        assert spec.source == 'base'
        assert not spec.source_remembered
        declared = _manifest(tmp_path / 'b', 'dep', link=_record(['projects'], 'base', 'yaml', 'default'))
        spec, _ = resolve_link_spec(_args(), {}, declared)
        assert spec.dirs == [], 'a configuration value is re-read on every run'
        assert not spec.dirs_remembered
        spec, _ = resolve_link_spec(_args(), {'link-dirs': ['projects']}, declared)
        assert spec.dirs == ['projects']
        assert spec.dirs_origin == 'yaml'

    def test_configuration_values_rank_fourth(self) -> None:
        spec, errors = resolve_link_spec(_args(), {'link-dirs': ['hooks', 'skills'], 'link-from': 'team-1'}, None)
        assert errors == []
        assert spec.dirs == ['skills', 'hooks']
        assert spec.source == 'team-1'
        assert (spec.dirs_origin, spec.source_origin) == ('yaml', 'yaml')
        assert not spec.typed

    def test_typed_none_links_nothing_and_is_recorded_as_typed(self, tmp_path: Path) -> None:
        manifest = _manifest(tmp_path, 'dep', link=_record(list(LINKABLE_PROFILE_DIRS), 'team-1'))
        spec, errors = resolve_link_spec(_args(link_dirs='none'), {'link-dirs': ['projects']}, manifest)
        assert errors == []
        assert spec.dirs == []
        assert spec.typed
        assert spec.record() == _record([], 'team-1', 'cli', 'cli'), 'the remembered source keeps its origin'
        from_environment, _ = resolve_link_spec(_args(env={'CLAUDE_CODE_TOOLBOX_LINK_DIRS': 'none'}), {}, None)
        assert from_environment.record() == _record([], 'base', 'env', 'default')

    def test_configuration_none_is_not_recorded(self) -> None:
        spec, errors = resolve_link_spec(_args(), {'link-dirs': ['none'], 'link-from': 'team-1'}, None)
        assert errors == []
        assert spec.dirs == []
        assert not spec.typed
        assert spec.record() is None, 'a configuration value is re-read on every run, never remembered'

    def test_remembered_none_beats_the_configuration(self, tmp_path: Path) -> None:
        """A typed or environment none is remembered ahead of the YAML link-dirs, whatever the YAML declares."""
        for origin in ('cli', 'env'):
            manifest = _manifest(tmp_path / origin, 'dep', link=_record([], 'base', origin, 'default'))
            spec, errors = resolve_link_spec(_args(), {'link-dirs': ['all'], 'link-from': 'team-1'}, manifest)
            assert errors == [], origin
            assert spec.dirs == [], origin
            assert spec.dirs_remembered, origin
            assert spec.dirs_origin == origin
            assert not spec.typed, 'a remembered none never converts or unlinks anything'
            assert spec.source == 'team-1', 'the source falls through to the configuration'
            assert spec.source_origin == 'yaml'
            assert spec.record() == _record([], 'team-1', origin, 'yaml'), 'the re-run records the none again'
        remembered = _manifest(tmp_path / 'again', 'dep', link=_record([], 'base'))
        typed_again, errors = resolve_link_spec(_args(link_dirs='projects'), {'link-dirs': ['all']}, remembered)
        assert errors == []
        assert typed_again.dirs == ['projects']
        assert typed_again.typed

    def test_remembered_none_with_a_typed_source_still_needs_entries(self, tmp_path: Path) -> None:
        manifest = _manifest(tmp_path, 'dep', link=_record([], 'base'))
        _spec, errors = resolve_link_spec(_args(link_from='team-1'), {}, manifest)
        assert errors == [
            (
                '--link-from names the profile "team-1", but no entry is linked; pass --link-dirs ENTRIES '
                '(or set CLAUDE_CODE_TOOLBOX_LINK_DIRS) to link from it, or clear --link-from.'
            ),
        ]

    def test_recorded_none_with_a_configuration_origin_is_not_remembered(self, tmp_path: Path) -> None:
        manifest = _manifest(tmp_path, 'dep', link=_record([], 'base', 'yaml', 'default'))
        spec, _ = resolve_link_spec(_args(), {'link-dirs': ['projects']}, manifest)
        assert spec.dirs == ['projects']
        assert spec.dirs_origin == 'yaml'
        assert not spec.dirs_remembered

    def test_source_without_entries_is_an_error_only_when_typed_or_from_the_environment(self) -> None:
        _spec, errors = resolve_link_spec(_args(link_from='team-1'), {}, None)
        assert errors == [
            (
                '--link-from names the profile "team-1", but no entry is linked; pass --link-dirs ENTRIES '
                '(or set CLAUDE_CODE_TOOLBOX_LINK_DIRS) to link from it, or clear --link-from.'
            ),
        ]
        _spec, errors = resolve_link_spec(_args(), {'link-from': 'team-1'}, None)
        assert errors == []

    @pytest.mark.parametrize('value', ['two words', 'all', 'bad/name', ''])
    def test_invalid_source_is_an_error(self, value: str) -> None:
        _spec, errors = resolve_link_spec(_args(link_dirs='projects', link_from=value), {}, None)
        assert errors
        assert '--link-from' in errors[0]

    def test_base_is_matched_without_regard_to_case(self) -> None:
        spec, errors = resolve_link_spec(_args(link_dirs='projects', link_from='Base'), {}, None)
        assert errors == []
        assert spec.source == 'base'

    def test_invalid_configuration_values_are_errors(self) -> None:
        _spec, errors = resolve_link_spec(_args(), {'link-dirs': 'projects,bogus', 'link-from': 3}, None)
        assert any('link-dirs names unknown entries: bogus' in err for err in errors)
        assert any('Invalid link-from value' in err for err in errors)


class TestPlanProfileLinks:
    """plan_profile_links() decides create, keep, repair, convert, unlink or report per entry."""

    @pytest.fixture
    def layout(self, tmp_path: Path) -> tuple[Path, Path]:
        source = tmp_path / '.claude' / 'team-1'
        for entry in LINKABLE_PROFILE_DIRS:
            (source / entry).mkdir(parents=True)
        profile = tmp_path / '.claude' / 'team-2'
        profile.mkdir()
        return profile, source

    def test_absent_entries_are_created_and_the_rest_reported(self, layout: tuple[Path, Path]) -> None:
        profile, source = layout
        plan = plan_profile_links(
            profile, ['skills', 'projects'], source, source_name='team-1', typed=False, timestamp='T',
        )
        assert plan.errors == []
        assert [(a.entry, a.kind) for a in plan.actions] == [('skills', 'create'), ('projects', 'create')]
        assert plan.actions[0].target == source / 'skills'
        assert plan.linked_entries == ['skills', 'projects']
        assert plan.rows() == [
            f'skills -> {source / "skills"} [create]', f'projects -> {source / "projects"} [create]',
        ]
        assert plan.move_aside_rows() == []

    def test_existing_links_are_kept_or_repaired(self, layout: tuple[Path, Path], tmp_path: Path) -> None:
        profile, source = layout
        setup_environment.link_profile_directory(profile / 'skills', source / 'skills')
        elsewhere = tmp_path / 'elsewhere'
        elsewhere.mkdir()
        setup_environment.link_profile_directory(profile / 'agents', elsewhere)
        plan = plan_profile_links(
            profile, ['skills', 'agents'], source, source_name='team-1', typed=False, timestamp='T',
        )
        assert [(a.entry, a.kind) for a in plan.actions] == [('skills', 'keep'), ('agents', 'repair')]
        assert plan.rows()[1] == f'agents -> {source / "agents"} [repair: the link points elsewhere]'

    def test_projects_targets_the_final_real_directory(self, layout: tuple[Path, Path], tmp_path: Path) -> None:
        profile, source = layout
        real = tmp_path / '.claude' / 'projects'
        real.mkdir()
        (source / 'projects').rmdir()
        setup_environment.link_profile_directory(source / 'projects', real)
        plan = plan_profile_links(
            profile, ['projects', 'skills'], source, source_name='team-1', typed=True, timestamp='T',
        )
        by_entry = {a.entry: a for a in plan.actions}
        projects_target = by_entry['projects'].target
        assert projects_target is not None
        assert os.path.normcase(os.path.realpath(projects_target)) == os.path.normcase(os.path.realpath(real))
        assert by_entry['skills'].target == source / 'skills', 'content links point at the source itself'

    def test_real_directory_converts_only_under_a_typed_value(self, layout: tuple[Path, Path]) -> None:
        profile, source = layout
        (profile / 'projects').mkdir()
        (profile / 'projects' / 'a.jsonl').write_text('', encoding='utf-8')
        (profile / 'projects' / 'b.jsonl').write_text('', encoding='utf-8')
        (profile / 'agents').mkdir()
        remembered = plan_profile_links(
            profile, ['projects', 'agents'], source, source_name='team-1', typed=False, timestamp='T',
        )
        assert len(remembered.errors) == 1
        assert (
            f'{profile / "projects"} is a real directory with 2 item(s), and only a typed value converts it'
        ) in remembered.errors[0]
        assert 'pass --link-dirs projects,agents' in remembered.errors[0]
        assert [(a.entry, a.kind) for a in remembered.actions] == [('agents', 'create')], 'an empty directory is replaced'
        typed = plan_profile_links(
            profile, ['projects', 'agents'], source, source_name='team-1', typed=True, timestamp='T',
        )
        assert typed.errors == []
        convert = next(a for a in typed.actions if a.entry == 'projects')
        assert convert.kind == 'convert'
        assert convert.moved_to == profile / 'projects.unlinked-T'
        assert convert.item_count == 2
        assert typed.move_aside_rows() == [
            (
                f'projects: {profile / "projects"} (2 items) -> {profile / "projects.unlinked-T"}; '
                'those sessions and auto-memory stop appearing in this profile'
            ),
        ]
        assert typed.rows()[-1] == f'projects -> {source / "projects"} [create after moving the real directory aside]'

    def test_a_file_at_an_entry_path_is_an_error(self, layout: tuple[Path, Path]) -> None:
        profile, source = layout
        (profile / 'rules').write_text('', encoding='utf-8')
        plan = plan_profile_links(profile, ['rules'], source, source_name='team-1', typed=True, timestamp='T')
        assert plan.errors == [f'{profile / "rules"} is a file, so rules cannot be linked; move the file away first.']

    def test_undeclared_links_are_reported_and_unlinked_only_when_typed(self, layout: tuple[Path, Path]) -> None:
        profile, source = layout
        setup_environment.link_profile_directory(profile / 'hooks', source / 'hooks')
        reported = plan_profile_links(profile, [], source, source_name='base', typed=False, timestamp='T')
        assert [(a.entry, a.kind) for a in reported.actions] == [('hooks', 'undeclared')]
        assert reported.rows() == ['hooks: [on disk, not declared] the link is left alone']
        assert reported.linked_entries == []
        removed = plan_profile_links(profile, [], source, source_name='base', typed=True, timestamp='T')
        assert [(a.entry, a.kind) for a in removed.actions] == [('hooks', 'unlink')]
        assert removed.rows() == ['hooks: [unlink] the link is removed; this run installs the real directory']

    def test_apply_and_verify(self, layout: tuple[Path, Path], tmp_path: Path) -> None:
        profile, source = layout
        (profile / 'agents').mkdir()
        (profile / 'agents' / 'x.md').write_text('', encoding='utf-8')
        setup_environment.link_profile_directory(profile / 'hooks', source / 'hooks')
        elsewhere = tmp_path / 'elsewhere'
        elsewhere.mkdir()
        setup_environment.link_profile_directory(profile / 'rules', elsewhere)
        plan = plan_profile_links(
            profile, ['agents', 'rules', 'skills'], source, source_name='team-1', typed=True, timestamp='T',
        )

        setup_environment.apply_link_plan(plan)

        assert (profile / 'agents.unlinked-T' / 'x.md').is_file()
        for entry in ('agents', 'rules', 'skills'):
            assert setup_environment._is_directory_link(profile / entry)
            assert setup_environment._link_points_to(profile / entry, source / entry), entry
        assert not setup_environment._is_directory_link(profile / 'hooks'), 'the typed value unlinked hooks'
        assert (source / 'hooks').is_dir(), 'unlinking leaves the target alone'
        assert setup_environment.verify_profile_links(profile, plan) == []
        setup_environment._remove_directory_link(profile / 'skills')
        (profile / 'skills').mkdir()
        setup_environment._remove_directory_link(profile / 'rules')
        setup_environment.link_profile_directory(profile / 'rules', elsewhere)
        broken = setup_environment.verify_profile_links(profile, plan)
        assert broken == [
            f'{profile / "skills"} is no longer a link (it was linked to {source / "skills"})',
            f'{profile / "rules"} no longer points at {source / "rules"}',
        ]

    def test_missing_source_entry_is_created_when_linked(self, tmp_path: Path) -> None:
        source = tmp_path / 'src'
        source.mkdir()
        profile = tmp_path / 'dep'
        profile.mkdir()
        plan = plan_profile_links(profile, ['output-styles'], source, source_name='src', typed=True, timestamp='T')
        setup_environment.apply_link_plan(plan)
        assert (source / 'output-styles').is_dir()
        assert setup_environment._link_points_to(profile / 'output-styles', source / 'output-styles')


class TestLinkRules:
    """link_request_errors() checks every rule before any write."""

    def _source(self, tmp_path: Path, *, link: dict[str, Any] | None = None, manifest: bool = True) -> LinkSource:
        directory = tmp_path / '.claude' / 'team-1'
        record = _manifest(directory, 'team-1', link=link) if manifest else None
        if not manifest:
            directory.mkdir(parents=True, exist_ok=True)
        return LinkSource('team-1', directory, record)

    def test_no_links_no_errors(self) -> None:
        assert link_request_errors(
            LinkSpec([], 'base', 'default', 'default'), None, primary_command_name=None, this_identity='x',
            typed_selectors=True,
        ) == []

    def test_base_profile_cannot_link(self) -> None:
        errors = link_request_errors(
            LinkSpec(['projects'], 'base', 'cli', 'default'), None, primary_command_name=None, this_identity='x',
            typed_selectors=False,
        )
        assert errors == [
            (
                '--link-dirs projects needs an isolated profile: pass --command-names NAME (or set '
                'CLAUDE_CODE_TOOLBOX_COMMAND_NAMES) so the links are created inside ~/.claude/NAME; the base '
                'profile cannot link.'
            ),
        ]

    def test_base_profile_refusal_names_the_configuration_key_and_the_variable(self) -> None:
        """The message names the value the way it was given, with the remedy that undoes that source."""
        from_yaml = link_request_errors(
            LinkSpec(['projects'], 'base', 'yaml', 'default'), None, primary_command_name=None, this_identity='x',
            typed_selectors=False,
        )
        assert from_yaml == [
            (
                'link-dirs [projects] needs an isolated profile: pass --command-names NAME (or set '
                'CLAUDE_CODE_TOOLBOX_COMMAND_NAMES) so the links are created inside ~/.claude/NAME, or remove '
                'link-dirs from the configuration; the base profile cannot link.'
            ),
        ]
        from_environment = link_request_errors(
            LinkSpec(['skills', 'projects'], 'team-1', 'env', 'env'), None, primary_command_name=None,
            this_identity='x', typed_selectors=False,
        )
        assert from_environment == [
            (
                'CLAUDE_CODE_TOOLBOX_LINK_DIRS=skills,projects needs an isolated profile: pass --command-names NAME '
                '(or set CLAUDE_CODE_TOOLBOX_COMMAND_NAMES) so the links are created inside ~/.claude/NAME, or clear '
                'CLAUDE_CODE_TOOLBOX_LINK_DIRS and CLAUDE_CODE_TOOLBOX_LINK_FROM (unset CLAUDE_CODE_TOOLBOX_LINK_DIRS '
                'CLAUDE_CODE_TOOLBOX_LINK_FROM, or Remove-Item Env:CLAUDE_CODE_TOOLBOX_LINK_DIRS, '
                'Env:CLAUDE_CODE_TOOLBOX_LINK_FROM in PowerShell) to run the base profile without links; the base '
                'profile cannot link.'
            ),
        ]

    def test_profile_cannot_link_from_itself(self, tmp_path: Path) -> None:
        errors = link_request_errors(
            LinkSpec(['projects'], 'team-1', 'cli', 'cli'), self._source(tmp_path), primary_command_name='Team-1',
            this_identity='x', typed_selectors=False,
        )
        assert errors == [
            (
                'Profile "Team-1" cannot link from itself: --link-from team-1 names the profile this run installs; '
                'name another profile in --link-from.'
            ),
        ]

    def test_self_link_refusal_names_the_variable_or_the_configuration_key(self, tmp_path: Path) -> None:
        """A leftover variable gets the clear remedy; a configuration meant for the dependents gets --link-dirs none."""
        from_environment = link_request_errors(
            LinkSpec(list(LINKABLE_PROFILE_DIRS), 'team-1', 'env', 'env'), self._source(tmp_path),
            primary_command_name='team-1', this_identity='x', typed_selectors=False,
        )
        assert from_environment == [
            (
                'Profile "team-1" cannot link from itself: CLAUDE_CODE_TOOLBOX_LINK_FROM=team-1 names the profile '
                'this run installs; clear CLAUDE_CODE_TOOLBOX_LINK_DIRS and CLAUDE_CODE_TOOLBOX_LINK_FROM (unset '
                'CLAUDE_CODE_TOOLBOX_LINK_DIRS CLAUDE_CODE_TOOLBOX_LINK_FROM, or Remove-Item '
                'Env:CLAUDE_CODE_TOOLBOX_LINK_DIRS, Env:CLAUDE_CODE_TOOLBOX_LINK_FROM in PowerShell) to re-run '
                '"team-1" as installed, or name another profile in --link-from.'
            ),
        ]
        from_yaml = link_request_errors(
            LinkSpec(list(LINKABLE_PROFILE_DIRS), 'team-1', 'yaml', 'yaml'), self._source(tmp_path),
            primary_command_name='team-1', this_identity='x', typed_selectors=False,
        )
        assert from_yaml == [
            (
                'Profile "team-1" cannot link from itself: link-from team-1 names the profile this run installs; '
                'pass --link-dirs none to install "team-1" without links, as the source the configuration\'s other '
                'profiles link from, or name another profile in --link-from.'
            ),
        ]

    def test_content_rule_refusals_add_the_clear_remedy_for_environment_values(self, tmp_path: Path) -> None:
        """Every content-rule message ends with how to clear a variable the value came from."""
        errors = link_request_errors(
            LinkSpec(['skills'], 'team-1', 'cli', 'env'), self._source(tmp_path), primary_command_name='p1',
            this_identity='other', typed_selectors=True,
        )
        assert len(errors) == 2
        suffix = (
            ' Or clear CLAUDE_CODE_TOOLBOX_LINK_FROM (unset CLAUDE_CODE_TOOLBOX_LINK_FROM, or Remove-Item '
            'Env:CLAUDE_CODE_TOOLBOX_LINK_FROM in PowerShell) to run without links.'
        )
        assert all(err.endswith(suffix) for err in errors), errors
        assert 'link only between installs of one configuration' in errors[0]
        assert 'drop --select, --with and --without' in errors[1]

    def test_unknown_source_names_the_value_and_its_variable(self, tmp_path: Path) -> None:
        (tmp_path / '.claude').mkdir()
        typed, typed_errors = setup_environment.resolve_link_source(LinkSpec(['projects'], 'nobody', 'cli', 'cli'), tmp_path)
        assert typed is None
        assert typed_errors == [
            (
                f'--link-from nobody names the profile "nobody", but no profile of that name is installed '
                f'({tmp_path / ".claude" / "nobody"} does not exist); install it first, or name an installed profile.'
            ),
        ]
        _, env_errors = setup_environment.resolve_link_source(LinkSpec(['projects'], 'nobody', 'cli', 'env'), tmp_path)
        assert env_errors == [
            (
                f'CLAUDE_CODE_TOOLBOX_LINK_FROM=nobody names the profile "nobody", but no profile of that name is '
                f'installed ({tmp_path / ".claude" / "nobody"} does not exist); install it first, name an installed '
                'profile, or clear CLAUDE_CODE_TOOLBOX_LINK_FROM (unset CLAUDE_CODE_TOOLBOX_LINK_FROM, or Remove-Item '
                'Env:CLAUDE_CODE_TOOLBOX_LINK_FROM in PowerShell) to run without links.'
            ),
        ]

    def test_clear_variables_text(self) -> None:
        assert setup_environment.clear_variables_text(['A']) == 'A (unset A, or Remove-Item Env:A in PowerShell)'
        assert setup_environment.clear_variables_text(['A', 'B', 'C']) == (
            'A, B and C (unset A B C, or Remove-Item Env:A, Env:B, Env:C in PowerShell)'
        )

    def test_projects_needs_no_manifest_and_no_identity(self, tmp_path: Path) -> None:
        source = self._source(tmp_path, manifest=False)
        assert link_request_errors(
            LinkSpec(['projects'], 'team-1', 'cli', 'cli'), source, primary_command_name='p1', this_identity=None,
            typed_selectors=True,
        ) == []

    def test_content_needs_a_manifest_the_same_identity_and_a_real_holder(self, tmp_path: Path) -> None:
        identity = setup_environment.config_identity_of('https://example.com/team.yaml')
        no_manifest = link_request_errors(
            LinkSpec(['skills'], 'team-1', 'cli', 'cli'), self._source(tmp_path / 'a', manifest=False),
            primary_command_name='p1', this_identity=identity, typed_selectors=False,
        )
        assert len(no_manifest) == 1
        assert 'has no manifest' in no_manifest[0]
        other_identity = link_request_errors(
            LinkSpec(['skills'], 'team-1', 'cli', 'cli'), self._source(tmp_path / 'b'),
            primary_command_name='p1', this_identity='other', typed_selectors=False,
        )
        assert other_identity == [
            (
                'Content entries (skills) link only between installs of one configuration: profile "team-1" was '
                'installed from https://example.com/team.yaml, and this run was given a different configuration. '
                'Install one full profile of the configuration this run was given first (--command-names SOURCE '
                'with no link keys), then link the others from it with --link-from SOURCE; or run the setup with '
                'the configuration profile "team-1" was installed from (the identity is its resolved path or URL); '
                'or link only projects.'
            ),
        ]
        remembered = link_request_errors(
            LinkSpec(['skills'], 'team-1', 'cli', 'cli', dirs_remembered=True, source_remembered=True),
            self._source(tmp_path / 'b'), primary_command_name='p1', this_identity='other', typed_selectors=False,
        )
        assert remembered == [
            (
                'Content entries (skills) link only between installs of one configuration: profile "team-1" was '
                'installed from https://example.com/team.yaml, and this run was given a different configuration. '
                'Pass --link-dirs none, or --link-from naming a profile installed from the configuration this run '
                'was given, so profile "p1" stops following "team-1"; or link only projects.'
            ),
        ]
        chained = link_request_errors(
            LinkSpec(['skills'], 'team-1', 'cli', 'cli'), self._source(tmp_path / 'c', link=_record(['hooks'], 'base')),
            primary_command_name='p1', this_identity=identity, typed_selectors=False,
        )
        assert chained == [
            (
                'Profile "team-1" links content from profile "base" itself, and content links go only to a '
                'profile that holds its entries for real; use --link-from base.'
            ),
        ]
        projects_only_source = link_request_errors(
            LinkSpec(['skills'], 'team-1', 'cli', 'cli'),
            self._source(tmp_path / 'd', link=_record(['projects'], 'base')),
            primary_command_name='p1', this_identity=identity, typed_selectors=False,
        )
        assert projects_only_source == [], 'a projects-only link does not make a profile a dependent'
        unlinked_source = link_request_errors(
            LinkSpec(['skills'], 'team-1', 'cli', 'cli'),
            self._source(tmp_path / 'e', link=_record([], 'team-1', 'cli', 'yaml')),
            primary_command_name='p1', this_identity=identity, typed_selectors=False,
        )
        assert unlinked_source == [], 'a source installed with --link-dirs none holds every entry for real'

    def test_remembered_none_links_nothing_and_breaks_no_rule(self, tmp_path: Path) -> None:
        """A source re-run under a remembered none never trips the self-link rule its YAML link-from would."""
        assert link_request_errors(
            LinkSpec([], 'team-1', 'cli', 'yaml', dirs_remembered=True), self._source(tmp_path),
            primary_command_name='team-1', this_identity='x', typed_selectors=False,
        ) == []

    def test_content_links_refuse_typed_selectors(self, tmp_path: Path) -> None:
        identity = setup_environment.config_identity_of('https://example.com/team.yaml')
        errors = link_request_errors(
            LinkSpec(['skills', 'projects'], 'team-1', 'cli', 'cli'), self._source(tmp_path),
            primary_command_name='p1', this_identity=identity, typed_selectors=True,
        )
        assert errors == [
            (
                'A profile that links content (skills) takes the component selection of profile "team-1"; '
                'drop --select, --with and --without (and their variables).'
            ),
        ]


class TestContentDependents:
    """content_dependents() lists the profiles that link content from a source."""

    def test_sorted_dependents_with_content_links_only(self, tmp_path: Path) -> None:
        claude = tmp_path / '.claude'
        _manifest(claude, None)
        _manifest(claude / 'zeta', 'zeta', link=_record(['skills'], 'team-1'))
        _manifest(claude / 'alpha', 'alpha', link=_record(list(LINKABLE_PROFILE_DIRS), 'team-1'))
        _manifest(claude / 'sessions', 'sessions', link=_record(['projects'], 'team-1'))
        _manifest(claude / 'other', 'other', link=_record(['hooks'], 'base'))
        _manifest(claude / 'unlinked', 'unlinked', link=_record([], 'team-1', 'cli', 'yaml'))
        _manifest(claude / 'team-1', 'team-1', link=_record([], 'team-1', 'cli', 'yaml'))
        with patch.object(setup_environment, 'installed_profiles', _REAL_INSTALLED_PROFILES):
            assert [p.name for p in content_dependents(tmp_path, 'team-1')] == ['alpha', 'zeta'], (
                'a recorded none is not a dependency, whichever source it names'
            )
            assert [p.name for p in content_dependents(tmp_path, 'base')] == ['other']
            assert content_dependents(tmp_path, 'sessions') == []
            assert setup_environment.manifest_link(setup_environment.read_profile_manifest(
                claude / 'unlinked' / 'manifest.json',
            )) is None
            assert setup_environment.manifest_link_record(setup_environment.read_profile_manifest(
                claude / 'unlinked' / 'manifest.json',
            )) == _record([], 'team-1', 'cli', 'yaml')
        alpha = setup_environment.InstalledProfile('alpha', claude / 'alpha', claude / 'alpha' / 'manifest.json', None)
        assert setup_environment.dependents_remedy([alpha]) == [
            '  --profile alpha --link-from <other profile>   (re-point), or --profile alpha --link-dirs none   (unlink)',
        ]


class TestDependentHelpers:
    """The helpers of a run that links content."""

    def test_identity_of_a_spec_without_loading(self, tmp_path: Path) -> None:
        local = tmp_path / 'a.yaml'
        assert setup_environment.config_identity_of_spec('https://x/y.yaml') == 'https://x/y.yaml'
        expected_local = setup_environment.config_identity_of(str(local.resolve()))
        assert setup_environment.config_identity_of_spec(str(local)) == expected_local
        assert setup_environment.config_identity_of_spec('python') == setup_environment.config_identity_of(
            'https://raw.githubusercontent.com/alex-feel/claude-code-artifacts-public/main/python.yaml',
        )

    def test_dependent_config_is_the_snapshot_without_components(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str],
    ) -> None:
        source_dir = tmp_path / '.claude' / 'team-1'
        manifest = _manifest(source_dir, 'team-1', config_source='https://example.com/team.yaml')
        manifest['version'] = '2.0.0'
        (source_dir / 'manifest.json').write_text(json.dumps(manifest), encoding='utf-8')
        (source_dir / 'resolved-config.yaml').write_text(
            'name: Team\nagents:\n- agents/core.md\ncomponents:\n- name: core\n', encoding='utf-8',
        )
        config, source, version = setup_environment.load_dependent_config(
            LinkSource('team-1', source_dir, manifest), 'team-2',
        )
        assert config == {'name': 'Team', 'agents': ['agents/core.md']}
        assert source == 'https://example.com/team.yaml'
        assert version == '2.0.0'
        assert 'Applying the configuration profile "team-1" installed' in capsys.readouterr().out

    def test_dependent_without_a_readable_snapshot_exits(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str],
    ) -> None:
        source_dir = tmp_path / '.claude' / 'team-1'
        manifest = _manifest(source_dir, 'team-1')
        with pytest.raises(SystemExit) as exc_info:
            setup_environment.load_dependent_config(LinkSource('team-1', source_dir, manifest), 'team-2')
        assert exc_info.value.code == 1
        captured = capsys.readouterr()
        assert 'resolved-config.yaml is missing or unreadable; re-run the source first: --profile team-1' in captured.err

    def test_config_without_linked_sections(self) -> None:
        config = {
            'agents': ['a.md'], 'slash-commands': ['c.md'], 'rules': ['r.md'], 'skills': [{'name': 's'}],
            'hooks': {'files': ['h.py'], 'helpers': ['x.py'], 'events': [{'event': 'Stop'}]},
            'command-defaults': {'system-prompt': 'p.md', 'mode': 'append'},
            'files-to-download': [{'source': 'f', 'dest': '~/x'}],
        }
        filtered = setup_environment.config_without_linked_sections(
            config, frozenset({'agents', 'hooks', 'prompts', 'commands'}),
        )
        assert filtered['agents'] == []
        assert filtered['slash-commands'] == []
        assert filtered['rules'] == ['r.md']
        assert filtered['skills'] == [{'name': 's'}]
        assert filtered['hooks'] == {'files': [], 'helpers': [], 'events': [{'event': 'Stop'}]}
        assert filtered['command-defaults'] == {'mode': 'append'}
        assert filtered['files-to-download'] == config['files-to-download']
        assert config['agents'] == ['a.md'], 'the original is untouched'

    def test_split_downloads_by_linked_entries(self, tmp_path: Path) -> None:
        profile = tmp_path / 'dep'
        files = [
            {'source': 'a.txt', 'dest': str(profile / 'skills' / 'a.txt')},
            {'source': 'b.txt', 'dest': str(profile / 'notes' / 'b.txt')},
            {'source': 'c.txt', 'dest': str(tmp_path / 'elsewhere' / 'c.txt')},
            'not-a-dict',
        ]
        kept, skipped = setup_environment.split_downloads_by_linked_entries(files, profile, frozenset({'skills'}))
        assert kept == files[1:]
        assert skipped == [(str(profile / 'skills' / 'a.txt'), 'skills')]


TEAM_URL = 'https://example.com/team.yaml'
SNAPSHOT_TEXT = 'name: Team\nagents:\n- agents/core.md\n'


def _probe_release_file(binary: Path) -> str | None:
    """Stand in for probe_profile_release(): a release file that is there runs."""
    return '2.1.900' if binary.is_file() else None


def _loaded(config: dict[str, Any], version: str | None = '1.1.0') -> setup_environment.LoadedConfiguration:
    """A configuration as fetch_configuration() returns it."""
    return setup_environment.LoadedConfiguration(config, TEAM_URL, version, [])


def _digest_of(config: dict[str, Any]) -> str:
    """The digest a source's run records for a configuration."""
    return setup_environment.config_digest_of(setup_environment.render_resolved_config(config))


def _source(
    tmp_path: Path,
    *,
    digest: str | None,
    components: dict[str, str | None] | None = None,
    components_origin: str = 'yaml',
) -> LinkSource:
    """Install the manifest and the snapshot of a source profile and return it as a link source."""
    source_dir = tmp_path / '.claude' / 'team-1'
    manifest = _manifest(source_dir, 'team-1', config_source=TEAM_URL)
    manifest['config_digest'] = digest
    manifest['version'] = '1.0.0'
    manifest['installed_at'] = '2026-10-01T10:00:00+00:00'
    manifest['components'] = components
    manifest['origins']['components'] = components_origin
    (source_dir / 'manifest.json').write_text(json.dumps(manifest), encoding='utf-8')
    (source_dir / 'resolved-config.yaml').write_text(SNAPSHOT_TEXT, encoding='utf-8')
    return LinkSource('team-1', source_dir, manifest)


def _resolve(
    source: LinkSource, args: argparse.Namespace, tmp_path: Path, **kwargs: Any,
) -> setup_environment.DependentConfiguration:
    """Resolve the configuration of a run installing team-2 from the source."""
    return setup_environment.resolve_dependent_configuration(
        source, 'team-2', args=args, config_name=TEAM_URL, home_dir=tmp_path, **kwargs,
    )


class TestDependentConfiguration:
    """resolve_dependent_configuration() applies the source's snapshot or refreshes the source first."""

    def test_profile_rerun_without_a_configuration_applies_the_snapshot_without_fetching(self, tmp_path: Path) -> None:
        source = _source(tmp_path, digest='stale')
        with patch.object(setup_environment, 'fetch_configuration') as fetch:
            result = _resolve(source, _args(), tmp_path)
        fetch.assert_not_called()
        assert result.config == {'name': 'Team', 'agents': ['agents/core.md']}
        assert result.config_source == TEAM_URL
        assert result.config_version == '1.0.0'
        assert result.inheritance_chain == []
        assert result.refresh is None

    def test_matching_configuration_applies_the_snapshot_after_one_fetch(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str],
    ) -> None:
        fetched = {'name': 'Team', 'agents': ['agents/core.md']}
        source = _source(tmp_path, digest=_digest_of(fetched))
        with patch.object(setup_environment, 'fetch_configuration', return_value=_loaded(fetched)) as fetch:
            result = _resolve(source, _args(config=TEAM_URL), tmp_path)
        fetch.assert_called_once_with(TEAM_URL, None)
        assert result.refresh is None
        assert result.config == {'name': 'Team', 'agents': ['agents/core.md']}
        assert result.config_version == '1.0.0', 'the snapshot run records the source manifest version'
        output = capsys.readouterr().out
        assert 'The configuration matches the resolved-config.yaml of profile "team-1"; applying the snapshot' in output
        assert 'Applying the configuration profile "team-1" installed' in output

    def test_configuration_that_differs_refreshes_the_source_first(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str],
    ) -> None:
        claude = tmp_path / '.claude'
        _manifest(claude / 'team-2', 'team-2', link=_record(list(LINKABLE_PROFILE_DIRS), 'team-1'))
        _manifest(claude / 'team-3', 'team-3', link=_record(['skills'], 'team-1'))
        _manifest(claude / 'sessions', 'sessions', link=_record(['projects'], 'team-1'))
        fetched = {'name': 'Team', 'agents': ['agents/core.md', 'agents/extra.md']}
        source = _source(tmp_path, digest=_digest_of({'name': 'Team', 'agents': ['agents/core.md']}))
        chain = [
            setup_environment.InheritanceChainEntry(source='https://example.com/base.yaml', source_type='url', name='Base'),
        ]
        loaded = setup_environment.LoadedConfiguration(fetched, TEAM_URL, '1.1.0', chain)
        with (
            patch.object(setup_environment, 'fetch_configuration', return_value=loaded),
            patch.object(setup_environment, 'installed_profiles', _REAL_INSTALLED_PROFILES),
        ):
            result = _resolve(source, _args(config=TEAM_URL, skip_install=False), tmp_path)
        assert result.config == fetched
        assert result.config is not fetched, 'the run gets its own copy'
        assert result.config_source == TEAM_URL
        assert result.config_version == '1.1.0'
        assert result.inheritance_chain == chain
        assert result.refresh == setup_environment.SourceRefresh(
            'team-1', source.directory, 'differs', _digest_of(fetched), ['team-3'], False, False, False, fetched,
        )
        output = capsys.readouterr().out
        assert (
            'Profile "team-1" is stale: the configuration this run was given differs from the snapshot it installed; '
            'it is refreshed before this profile installs'
        ) in output
        assert 'Applying the configuration profile' not in output

    @pytest.mark.parametrize(
        ('environment', 'variable'),
        [({'CLAUDE_CODE_TOOLBOX_SKIP_INSTALL': '1'}, 'CLAUDE_CODE_TOOLBOX_SKIP_INSTALL'), ({}, None)],
        ids=['variable', 'flag'],
    )
    def test_skip_install_variable_reaches_the_source_run(
        self, tmp_path: Path, environment: dict[str, str], variable: str | None,
    ) -> None:
        """The source's run keeps the variable beside --skip-install, so its own remedy can name the clearing."""
        fetched = {'name': 'Team', 'agents': ['agents/core.md']}
        source = _source(tmp_path, digest=None)
        with (
            patch.object(setup_environment, 'fetch_configuration', return_value=_loaded(fetched)),
            patch.dict(os.environ, environment),
        ):
            refresh = _resolve(source, _args(config=TEAM_URL, skip_install=True), tmp_path).refresh
            assert refresh is not None
            child_environment = setup_environment.child_run_environment(skip_install=refresh.skip_install)
        assert refresh.skip_install_variable == variable
        assert child_environment.get('CLAUDE_CODE_TOOLBOX_SKIP_INSTALL') == environment.get(
            'CLAUDE_CODE_TOOLBOX_SKIP_INSTALL',
        )

    @pytest.mark.parametrize(
        ('variable', 'clearing'),
        [
            (
                'CLAUDE_CODE_TOOLBOX_SKIP_INSTALL',
                (
                    ', after clearing CLAUDE_CODE_TOOLBOX_SKIP_INSTALL (unset CLAUDE_CODE_TOOLBOX_SKIP_INSTALL, '
                    'or Remove-Item Env:CLAUDE_CODE_TOOLBOX_SKIP_INSTALL in PowerShell)'
                ),
            ),
            (None, ''),
        ],
        ids=['variable', 'flag'],
    )
    def test_a_source_whose_release_is_missing_is_retried_by_the_run_that_installs_it(
        self, tmp_path: Path, variable: str | None, clearing: str,
    ) -> None:
        """The source's retry drops --skip-install and clears the variable; a sibling's retry does neither."""
        refresh = self._refresh(tmp_path, variable, {'claude-code-binary': 'profile'})

        with patch.object(setup_environment, 'probe_profile_release', _probe_release_file):
            retry = refresh.source_retry_command()

        assert retry == f'--profile team-1 --remove-leftovers{clearing}'
        assert refresh.retry_command('team-3') == '--profile team-3 --remove-leftovers'

    @pytest.mark.parametrize(
        ('snapshot', 'release_runs'),
        [({'claude-code-binary': 'profile'}, True), ({}, False)],
        ids=['release-runs', 'machine-binary'],
    )
    @pytest.mark.parametrize('variable', ['CLAUDE_CODE_TOOLBOX_SKIP_INSTALL', None], ids=['variable', 'flag'])
    def test_a_source_that_failed_for_another_reason_is_retried_as_the_refresh_ran_it(
        self, tmp_path: Path, snapshot: dict[str, Any], release_runs: bool, variable: str | None,
    ) -> None:
        """The source's retry keeps --skip-install and names no clearing; neither does a sibling's."""
        refresh = self._refresh(tmp_path, variable, snapshot)
        if release_runs:
            binary = setup_environment.profile_release_binary(refresh.directory)
            binary.parent.mkdir(parents=True)
            binary.write_bytes(b'release')

        with patch.object(setup_environment, 'probe_profile_release', _probe_release_file):
            retry = refresh.source_retry_command()

        assert retry == '--profile team-1 --skip-install --remove-leftovers'
        assert refresh.retry_command('team-3') == '--profile team-3 --remove-leftovers'

    def _refresh(
        self, tmp_path: Path, variable: str | None, snapshot: dict[str, Any],
    ) -> setup_environment.SourceRefresh:
        """A refresh of team-1 under --skip-install and --remove-leftovers, its release file not installed."""
        source = _source(tmp_path, digest=None)
        return setup_environment.SourceRefresh(
            'team-1', source.directory, 'missing', 'digest', ['team-3'], True, False, True, snapshot, variable,
        )

    def test_missing_digest_refreshes_the_source(self, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
        fetched = {'name': 'Team', 'agents': ['agents/core.md']}
        source = _source(tmp_path, digest=None)
        with patch.object(setup_environment, 'fetch_configuration', return_value=_loaded(fetched)):
            result = _resolve(source, _args(config=TEAM_URL), tmp_path)
        assert result.refresh is not None
        assert result.refresh.reason == 'missing'
        assert result.refresh.digest == _digest_of(fetched)
        assert result.refresh.dependents == []
        assert result.refresh.skip_install is True
        output = capsys.readouterr().out
        assert 'Profile "team-1" is stale: its manifest records no configuration digest; it is refreshed' in output

    def test_already_loaded_configuration_is_compared_without_a_second_fetch(self, tmp_path: Path) -> None:
        fetched = {'name': 'Team', 'agents': ['agents/core.md', 'agents/extra.md']}
        source = _source(tmp_path, digest='stale')
        with patch.object(setup_environment, 'fetch_configuration') as fetch:
            result = _resolve(source, _args(config=TEAM_URL), tmp_path, loaded=_loaded(fetched))
        fetch.assert_not_called()
        assert result.refresh is not None
        assert result.refresh.reason == 'differs'

    def test_environment_configuration_counts_as_given(self, tmp_path: Path) -> None:
        fetched = {'name': 'Team', 'agents': ['agents/core.md']}
        source = _source(tmp_path, digest='stale')
        args = _args(env={'CLAUDE_CODE_TOOLBOX_ENV_CONFIG': TEAM_URL})
        assert args.origins['config'] == 'env'
        with patch.object(setup_environment, 'fetch_configuration', return_value=_loaded(fetched)) as fetch:
            result = _resolve(source, args, tmp_path)
        fetch.assert_called_once()
        assert result.refresh is not None

    def test_source_component_selection_is_replayed_before_the_digest(self, tmp_path: Path) -> None:
        """The digest is taken from the configuration as the source's remembered --with filters it."""
        def _fetched() -> dict[str, Any]:
            return {
                'name': 'Components',
                'agents': ['agents/core.md', 'agents/extra.md'],
                'components': [
                    {'name': 'core', 'includes': {'agents': ['agents/core.md']}},
                    {'name': 'extra', 'default': False, 'includes': {'agents': ['agents/extra.md']}},
                ],
            }

        with_extra = _digest_of(_fetched())
        defaults_only = _digest_of({**_fetched(), 'agents': ['agents/core.md']})
        assert with_extra != defaults_only
        delta: dict[str, str | None] = {'select': None, 'with': 'extra', 'without': None}

        remembered = _source(tmp_path, digest=with_extra, components=delta, components_origin='cli')
        with patch.object(setup_environment, 'fetch_configuration', return_value=_loaded(_fetched())):
            assert _resolve(remembered, _args(config=TEAM_URL), tmp_path).refresh is None

        unremembered = _source(tmp_path, digest=with_extra, components=delta, components_origin='yaml')
        with patch.object(setup_environment, 'fetch_configuration', return_value=_loaded(_fetched())):
            result = _resolve(unremembered, _args(config=TEAM_URL), tmp_path)
        assert result.refresh is not None
        assert result.refresh.digest == defaults_only, 'a delta recorded with a yaml origin is not replayed'
        assert result.config == {'name': 'Components', 'agents': ['agents/core.md']}, 'components popped, extra dropped'

    def test_remembered_selection_the_configuration_no_longer_declares_stops_the_run(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str],
    ) -> None:
        fetched = {
            'name': 'Components', 'agents': ['agents/core.md'],
            'components': [{'name': 'core', 'includes': {'agents': ['agents/core.md']}}],
        }
        source = _source(
            tmp_path, digest='stale', components={'select': None, 'with': 'gone', 'without': None}, components_origin='cli',
        )
        with (
            patch.object(setup_environment, 'fetch_configuration', return_value=_loaded(fetched)),
            pytest.raises(SystemExit) as exc_info,
        ):
            _resolve(source, _args(config=TEAM_URL), tmp_path)
        assert exc_info.value.code == 1
        err = capsys.readouterr().err
        assert f"recorded in {source.directory / 'manifest.json'}) names 'gone' in --with" in err
        assert 'Profile "team-1" cannot be refreshed from this configuration until its remembered selection is replaced' in err

    def test_invalid_fetched_configuration_stops_the_run(self, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
        fetched = {
            'name': 'Components', 'agents': ['agents/core.md'],
            'components': [{'name': 'core', 'includes': {'agents': ['agents/missing.md']}}],
        }
        source = _source(tmp_path, digest='stale')
        with (
            patch.object(setup_environment, 'fetch_configuration', return_value=_loaded(fetched)),
            pytest.raises(SystemExit) as exc_info,
        ):
            _resolve(source, _args(config=TEAM_URL), tmp_path)
        assert exc_info.value.code == 1
        assert 'agents/missing.md' in capsys.readouterr().err

    def test_stale_path_installs_the_snapshot_the_refreshed_source_records(self, tmp_path: Path) -> None:
        """The configuration installed after a refresh has the shape of a run by name: no profile identity keys."""
        registry = [
            {'name': 'core', 'includes': {'agents': ['agents/core.md']}},
            {'name': 'extra', 'default': False, 'includes': {'agents': ['agents/extra.md']}},
        ]
        fetched = {
            'name': 'Team', 'command-names': ['team-1', 't1'], 'link-dirs': ['projects'], 'link-from': 'base',
            'agents': ['agents/core.md', 'agents/extra.md'], 'components': registry,
        }
        source = _source(tmp_path, digest='stale')
        with patch.object(setup_environment, 'fetch_configuration', return_value=_loaded(fetched)):
            result = _resolve(source, _args(config=TEAM_URL), tmp_path)
        assert result.refresh is not None
        assert result.config == {'name': 'Team', 'agents': ['agents/core.md']}
        for key in setup_environment.PROFILE_IDENTITY_CONFIG_KEYS:
            assert key not in result.config, key
        snapshot = {'name': 'Team', 'agents': ['agents/core.md'], 'components': registry}
        assert result.refresh.digest == _digest_of(snapshot), 'the digest is that of the snapshot the source records'
        assert result.refresh.snapshot == snapshot, 'the refresh carries the snapshot whose digest it records'
        assert result.config == setup_environment.dependent_configuration_of(snapshot)
        assert 'components' not in result.config

    @pytest.mark.parametrize('given', ['flag', 'environment'])
    def test_run_all_commands_reaches_the_refresh(self, tmp_path: Path, given: str) -> None:
        """--run-all-commands, typed or from its environment twin, travels to the source's run."""
        fetched = {'name': 'Team', 'agents': ['agents/core.md', 'agents/extra.md']}
        source = _source(tmp_path, digest='stale')
        args = (
            _args(config=TEAM_URL, run_all_commands=True) if given == 'flag'
            else _args(config=TEAM_URL, env={'CLAUDE_CODE_TOOLBOX_RUN_ALL_COMMANDS': '1'})
        )
        with patch.object(setup_environment, 'fetch_configuration', return_value=_loaded(fetched)):
            result = _resolve(source, args, tmp_path)
        assert result.refresh is not None
        assert result.refresh.run_all_commands is True
        assert result.refresh.child_arguments('team-2')[-1] == '--run-all-commands'
        with patch.object(setup_environment, 'fetch_configuration', return_value=_loaded(fetched)):
            plain = _resolve(source, _args(config=TEAM_URL), tmp_path)
        assert plain.refresh is not None
        assert plain.refresh.run_all_commands is False
        assert '--run-all-commands' not in plain.refresh.child_arguments('team-2')

    @pytest.mark.parametrize('given', ['flag', 'environment'])
    def test_remove_leftovers_reaches_the_refresh(self, tmp_path: Path, given: str) -> None:
        """--remove-leftovers, typed or from its environment twin, travels to the source's run."""
        fetched = {'name': 'Team', 'agents': ['agents/core.md', 'agents/extra.md']}
        source = _source(tmp_path, digest='stale')
        args = (
            _args(config=TEAM_URL, remove_leftovers=True) if given == 'flag'
            else _args(config=TEAM_URL, env={'CLAUDE_CODE_TOOLBOX_REMOVE_LEFTOVERS': '1'})
        )
        with patch.object(setup_environment, 'fetch_configuration', return_value=_loaded(fetched)):
            result = _resolve(source, args, tmp_path)
        assert result.refresh is not None
        assert result.refresh.remove_leftovers is True
        assert result.refresh.child_arguments('team-2')[-1] == '--remove-leftovers'
        with patch.object(setup_environment, 'fetch_configuration', return_value=_loaded(fetched)):
            plain = _resolve(source, _args(config=TEAM_URL), tmp_path)
        assert plain.refresh is not None
        assert plain.refresh.remove_leftovers is False
        assert '--remove-leftovers' not in plain.refresh.child_arguments('team-2')

    def test_base_source_is_refreshed_like_an_isolated_one(self, tmp_path: Path) -> None:
        """A dependent of the base profile refreshes it as --profile base and leaves itself out of its Step 24."""
        claude = tmp_path / '.claude'
        manifest = _manifest(claude, None, config_source=TEAM_URL)
        manifest['config_digest'] = 'stale'
        (claude / 'manifest.json').write_text(json.dumps(manifest), encoding='utf-8')
        (claude / 'resolved-config.yaml').write_text(SNAPSHOT_TEXT, encoding='utf-8')
        _manifest(claude / 'team-2', 'team-2', link=_record(list(LINKABLE_PROFILE_DIRS), 'base'))
        _manifest(claude / 'team-3', 'team-3', link=_record(list(LINKABLE_PROFILE_DIRS), 'base'))
        base = LinkSource('base', claude, manifest)
        fetched = {'name': 'Team', 'agents': ['agents/core.md', 'agents/extra.md']}
        with (
            patch.object(setup_environment, 'fetch_configuration', return_value=_loaded(fetched)),
            patch.object(setup_environment, 'installed_profiles', _REAL_INSTALLED_PROFILES),
        ):
            result = _resolve(base, _args(config=TEAM_URL), tmp_path)
        assert result.refresh == setup_environment.SourceRefresh(
            'base', claude, 'differs', _digest_of(fetched), ['team-3'], True, False, False, fetched,
        )
        assert result.refresh is not None
        assert result.refresh.child_arguments('team-2') == [
            '--profile', 'base', '--yes', '--child-run', '--for-dependent', 'team-2', '--skip-install', '--no-admin',
        ]
        assert result.refresh.covered_profiles() == ['base', 'team-3']
        assert result.config == fetched


class TestSourceRefreshOutcome:
    """source_refresh_recorded() and unrefreshed_siblings() read what the source's run left behind."""

    @staticmethod
    def _refreshed_source(tmp_path: Path, snapshot: dict[str, Any]) -> setup_environment.SourceRefresh:
        """Write a source whose manifest and resolved-config.yaml record the snapshot, and the refresh that asked for it."""
        source_dir = tmp_path / '.claude' / 'team-1'
        manifest = _manifest(source_dir, 'team-1', config_source=TEAM_URL)
        text = setup_environment.render_resolved_config(snapshot)
        manifest['config_digest'] = setup_environment.config_digest_of(text)
        (source_dir / 'manifest.json').write_text(json.dumps(manifest), encoding='utf-8')
        (source_dir / 'resolved-config.yaml').write_text(text, encoding='utf-8')
        return setup_environment.SourceRefresh(
            'team-1', source_dir, 'differs', manifest['config_digest'], ['team-3', 'team-4'], True, False, False,
            snapshot,
        )

    @staticmethod
    def _dependent(tmp_path: Path, name: str, digest: str) -> Path:
        """Write a dependent of team-1 recording a digest and return its manifest path."""
        directory = tmp_path / '.claude' / name
        manifest = _manifest(directory, name, link=_record(list(LINKABLE_PROFILE_DIRS), 'team-1'))
        manifest['config_digest'] = digest
        path = directory / 'manifest.json'
        path.write_text(json.dumps(manifest), encoding='utf-8')
        return path

    def test_recorded_when_the_manifest_holds_the_digest_the_refresh_asked_for(self, tmp_path: Path) -> None:
        refresh = self._refreshed_source(tmp_path, {'name': 'Team', 'agents': ['agents/core.md']})
        assert setup_environment.source_refresh_recorded(refresh)
        assert not setup_environment.source_refresh_recorded(refresh._replace(digest='other'))
        (refresh.directory / 'manifest.json').write_text('{not json', encoding='utf-8')
        assert not setup_environment.source_refresh_recorded(refresh)
        (refresh.directory / 'manifest.json').unlink()
        assert not setup_environment.source_refresh_recorded(refresh)

    def test_siblings_are_compared_with_the_digest_a_dependent_records(self, tmp_path: Path) -> None:
        """A dependent records the snapshot without the components registry, so that digest is the expected one."""
        snapshot = {
            'name': 'Components', 'agents': ['agents/core.md'],
            'components': [{'name': 'core', 'includes': {'agents': ['agents/core.md']}}],
        }
        refresh = self._refreshed_source(tmp_path, snapshot)
        dependent_digest = _digest_of(setup_environment.dependent_configuration_of(snapshot))
        assert dependent_digest != refresh.digest
        self._dependent(tmp_path, 'team-3', dependent_digest)
        stale = self._dependent(tmp_path, 'team-4', 'stale')
        assert setup_environment.unrefreshed_siblings(refresh, tmp_path) == ['team-4']
        stale.write_text('{not json', encoding='utf-8')
        assert setup_environment.unrefreshed_siblings(refresh, tmp_path) == ['team-4']
        (tmp_path / '.claude' / 'team-3' / 'manifest.json').unlink()
        assert setup_environment.unrefreshed_siblings(refresh, tmp_path) == ['team-3', 'team-4']

    def test_every_sibling_counts_as_left_behind_without_the_refreshed_snapshot(self, tmp_path: Path) -> None:
        snapshot = {'name': 'Team', 'agents': ['agents/core.md']}
        refresh = self._refreshed_source(tmp_path, snapshot)
        self._dependent(tmp_path, 'team-3', refresh.digest)
        self._dependent(tmp_path, 'team-4', refresh.digest)
        assert setup_environment.unrefreshed_siblings(refresh, tmp_path) == []
        (refresh.directory / 'resolved-config.yaml').unlink()
        assert setup_environment.unrefreshed_siblings(refresh, tmp_path) == ['team-3', 'team-4']


class TestSourceRefresh:
    """SourceRefresh renders the summary rows and starts the source's run."""

    def _refresh(
        self,
        tmp_path: Path,
        *,
        reason: str = 'differs',
        dependents: list[str] | None = None,
        skip_install: bool = True,
        run_all_commands: bool = False,
        snapshot: dict[str, Any] | None = None,
    ) -> setup_environment.SourceRefresh:
        return setup_environment.SourceRefresh(
            'team-1', tmp_path / '.claude' / 'team-1', reason, 'abc', dependents or [], skip_install, run_all_commands,
            False, snapshot or {},
        )

    def test_child_arguments_carry_both_hidden_flags_and_the_parents_skip_install(self, tmp_path: Path) -> None:
        assert self._refresh(tmp_path).child_arguments('team-2') == [
            '--profile', 'team-1', '--yes', '--child-run', '--for-dependent', 'team-2', '--skip-install', '--no-admin',
        ]
        assert self._refresh(tmp_path, skip_install=False).child_arguments('team-2') == [
            '--profile', 'team-1', '--yes', '--child-run', '--for-dependent', 'team-2', '--no-admin',
        ]

    def test_child_arguments_and_the_command_row_carry_the_parents_run_all_commands(self, tmp_path: Path) -> None:
        """The child's environment loses the twin, so the flag travels in argv and the summary names it."""
        refresh = self._refresh(tmp_path, run_all_commands=True)
        assert refresh.child_arguments('team-2') == [
            '--profile', 'team-1', '--yes', '--child-run', '--for-dependent', 'team-2', '--skip-install', '--no-admin',
            '--run-all-commands',
        ]
        assert refresh.rows()[1] == 'command: --profile team-1 --yes --skip-install --no-admin --run-all-commands'

    def test_elevation_reasons_name_the_sources_install_and_its_commands_as_its_run_spells_them(
        self, tmp_path: Path,
    ) -> None:
        """The source's run starts with --no-admin, so the dependent's run decides elevation from its work."""
        home = tmp_path / 'home'
        snapshot = {'dependencies': {
            'windows': ['npm install -g x --prefix ~/.claude/tools', 'winget install y --scope machine'],
            'common': ['uv tool install z'],
        }}
        isolated = setup_environment.SourceRefresh(
            'team-1', home / '.claude' / 'team-1', 'differs', 'abc', [], False, False, False, snapshot,
        )
        with patch.object(setup_environment.platform, 'system', return_value='Windows'):
            assert isolated.elevation_reasons(home, ['team-1']) == [
                'Installing Claude Code (includes Node.js and Git)',
                'Global npm package: npm install -g x --prefix ~/.claude/team-1/tools',
                'System-wide installation: winget install y --scope machine',
            ]
            assert isolated._replace(skip_install=True).elevation_reasons(home, ['team-1']) == [
                'Global npm package: npm install -g x --prefix ~/.claude/team-1/tools',
                'System-wide installation: winget install y --scope machine',
            ]
            base = isolated._replace(source='base', directory=home / '.claude', skip_install=True)
            assert base.elevation_reasons(home, ['base']) == [
                'Global npm package: npm install -g x --prefix ~/.claude/tools',
                'System-wide installation: winget install y --scope machine',
            ]
        assert snapshot['dependencies']['windows'][0] == 'npm install -g x --prefix ~/.claude/tools', 'left as authored'
        with patch.object(setup_environment.platform, 'system', return_value='Linux'):
            assert isolated.elevation_reasons(home, ['team-1']) == []

    def test_base_source_runs_as_profile_base(self, tmp_path: Path) -> None:
        """The base profile is refreshed by its own --profile base run, like any isolated source."""
        refresh = setup_environment.SourceRefresh(
            'base', tmp_path / '.claude', 'differs', 'abc', ['team-3'], True, False, False, {},
        )
        assert refresh.child_arguments('team-2') == [
            '--profile', 'base', '--yes', '--child-run', '--for-dependent', 'team-2', '--skip-install', '--no-admin',
        ]
        assert refresh.rows()[1] == 'command: --profile base --yes --skip-install --no-admin'
        assert refresh.rows()[2] == 'other profiles its run refreshes: team-3'
        assert refresh.covered_profiles() == ['base', 'team-3']

    def test_rows_name_the_reason_the_command_and_the_other_dependents(self, tmp_path: Path) -> None:
        assert self._refresh(tmp_path, dependents=['team-3', 'team-4']).rows() == [
            'reason: the configuration this run was given differs from the snapshot it installed',
            'command: --profile team-1 --yes --skip-install --no-admin',
            'other profiles its run refreshes: team-3, team-4',
            'this profile then installs from the fresh resolved-config.yaml',
        ]
        assert self._refresh(tmp_path, reason='missing', skip_install=False).rows() == [
            'reason: its manifest records no configuration digest',
            'command: --profile team-1 --yes --no-admin',
            'no other installed profile links content from it',
            'this profile then installs from the fresh resolved-config.yaml',
        ]

    def test_refresh_source_profile_runs_the_child_with_a_clean_environment(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str],
    ) -> None:
        calls: list[tuple[list[str], dict[str, str]]] = []

        def _run(argv: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
            calls.append((argv, cast(dict[str, str], kwargs['env'])))
            return subprocess.CompletedProcess(argv, 4)

        with (
            patch.object(setup_environment.subprocess, 'run', side_effect=_run),
            patch.dict(os.environ, {
                'CLAUDE_CODE_TOOLBOX_COMMAND_NAMES': 'leak', 'CLAUDE_CODE_TOOLBOX_ENV_CONFIG': 'leak',
                'CLAUDE_CONFIG_DIR': '/x', 'GITHUB_TOKEN': 't', 'CLAUDE_CODE_TOOLBOX_ENV_AUTH': 'h:v',
            }),
            patch('sys.argv', ['/repo/scripts/setup_environment.py', 'team.yaml', '--yes', '--command-names', 'team-2']),
        ):
            code = setup_environment.refresh_source_profile(self._refresh(tmp_path), 'team-2')

        assert code == 4
        assert [argv for argv, _ in calls] == [[
            sys.executable, '/repo/scripts/setup_environment.py', '--profile', 'team-1', '--yes', '--child-run',
            '--for-dependent', 'team-2', '--skip-install', '--no-admin',
        ]]
        env = calls[0][1]
        for variable in ('CLAUDE_CODE_TOOLBOX_COMMAND_NAMES', 'CLAUDE_CODE_TOOLBOX_ENV_CONFIG', 'CLAUDE_CONFIG_DIR'):
            assert variable not in env, variable
        assert env['GITHUB_TOKEN'] == 't'
        assert env['CLAUDE_CODE_TOOLBOX_ENV_AUTH'] == 'h:v'
        assert '=== Source profile team-1 ===' in capsys.readouterr().out

    def test_packaged_entry_point_starts_the_source_through_the_cli_module(self, tmp_path: Path) -> None:
        calls: list[list[str]] = []

        def _run(argv: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
            calls.append(argv)
            return subprocess.CompletedProcess(argv, 0)

        with (
            patch.object(setup_environment.subprocess, 'run', side_effect=_run),
            patch.object(setup_environment, '__name__', 'cc_toolbox.setup_environment'),
            patch('sys.argv', ['/venv/bin/cc-toolbox', 'setup', 'team.yaml', '--command-names', 'team-2']),
        ):
            assert setup_environment.refresh_source_profile(self._refresh(tmp_path, skip_install=False), 'team-2') == 0
        assert calls == [[
            sys.executable, '-m', 'cc_toolbox.cli', 'setup', '--profile', 'team-1', '--yes', '--child-run',
            '--for-dependent', 'team-2', '--no-admin',
        ]]

    def test_refresh_source_profile_hands_on_run_all_commands(self, tmp_path: Path) -> None:
        """The flag reaches the source's run in argv, because its environment twin is stripped."""
        calls: list[tuple[list[str], dict[str, str]]] = []

        def _run(argv: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
            calls.append((argv, cast(dict[str, str], kwargs['env'])))
            return subprocess.CompletedProcess(argv, 0)

        with (
            patch.object(setup_environment.subprocess, 'run', side_effect=_run),
            patch.dict(os.environ, {'CLAUDE_CODE_TOOLBOX_RUN_ALL_COMMANDS': '1'}),
            patch('sys.argv', ['/repo/scripts/setup_environment.py']),
        ):
            refresh = self._refresh(tmp_path, run_all_commands=True)
            assert setup_environment.refresh_source_profile(refresh, 'team-2') == 0
        assert [argv for argv, _ in calls] == [[
            sys.executable, '/repo/scripts/setup_environment.py', '--profile', 'team-1', '--yes', '--child-run',
            '--for-dependent', 'team-2', '--skip-install', '--no-admin', '--run-all-commands',
        ]]
        assert 'CLAUDE_CODE_TOOLBOX_RUN_ALL_COMMANDS' not in calls[0][1]

    def test_unstartable_child_is_a_failure(self, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
        with (
            patch.object(setup_environment.subprocess, 'run', side_effect=OSError('no interpreter')),
            patch('sys.argv', ['/repo/scripts/setup_environment.py']),
        ):
            assert setup_environment.refresh_source_profile(self._refresh(tmp_path), 'team-2') == 1
        assert 'Cannot start the run of profile "team-1": no interpreter' in capsys.readouterr().err


class TestSnapshotOriginLines:
    """snapshot_origin_lines() attributes a dependent's file list to its source's snapshot."""

    def test_lines_name_the_snapshot_its_install_time_and_the_remedy(self, tmp_path: Path) -> None:
        source = _source(tmp_path, digest='x')
        snapshot = source.directory / 'resolved-config.yaml'
        origin = (
            f'The file list comes from profile "team-1": this run applies its resolved-config.yaml ({snapshot}), '
            'installed 2026-10-01T10:00:00+00:00, not the configuration itself.'
        )
        remedy = (
            'Re-run the source first (--profile team-1; a source run also refreshes every profile already linking content '
            'from it), then run this command again.'
        )
        assert setup_environment.snapshot_origin_lines(source) == [origin, remedy]

    def test_unknown_install_time(self, tmp_path: Path) -> None:
        source = LinkSource('team-1', tmp_path / '.claude' / 'team-1', None)
        first_line = setup_environment.snapshot_origin_lines(source)[0]
        assert 'installed at an unknown time, not the configuration itself.' in first_line


class TestEnvironmentLinkGuard:
    """guard_environment_link_change() holds back a variable that would change a profile's links."""

    def test_typed_and_unchanged_values_pass(self, tmp_path: Path) -> None:
        manifest = _manifest(tmp_path, 'dep', link=_record(['projects'], 'base'))
        typed = LinkSpec(list(LINKABLE_PROFILE_DIRS), 'base', 'cli', 'default')
        setup_environment.guard_environment_link_change(_args(link_dirs='all'), typed, manifest, 'dep')
        unchanged = LinkSpec(['projects'], 'base', 'env', 'default')
        setup_environment.guard_environment_link_change(_args(), unchanged, manifest, 'dep')

    def test_environment_change_refuses_under_yes(self, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
        manifest = _manifest(tmp_path, 'dep', link=_record(['projects'], 'base'))
        args = _args(env={'CLAUDE_CODE_TOOLBOX_LINK_DIRS': 'all', 'CLAUDE_CODE_TOOLBOX_LINK_FROM': 'team-1'})
        spec, _ = resolve_link_spec(args, {}, manifest)
        with pytest.raises(SystemExit) as exc_info:
            setup_environment.guard_environment_link_change(args, spec, manifest, 'dep')
        assert exc_info.value.code == 1
        captured = capsys.readouterr()
        output = captured.out + captured.err
        assert 'CLAUDE_CODE_TOOLBOX_LINK_DIRS changes the linked entries of profile "dep" from projects to' in output
        assert 'CLAUDE_CODE_TOOLBOX_LINK_FROM changes the link source of profile "dep" from base to team-1' in output
        assert 'Refusing to continue without consent.' in output
        assert (
            'Pass --link-dirs skills,agents,commands,rules,hooks,output-styles,prompts,projects --link-from team-1'
        ) in output


class TestRememberedLinkWarnings:
    """A remembered link value that overrides a changed configuration value is reported."""

    def test_changed_configuration_values_are_named(self, tmp_path: Path) -> None:
        manifest = _manifest(
            tmp_path, 'dep', link=_record(['projects'], 'base', 'env', 'env'),
            yaml_values={'command_names': [], 'components': [], 'link_dirs': ['projects'], 'link_from': 'base'},
        )
        changed = {'link-dirs': ['skills'], 'link-from': 'team-1'}
        spec, _ = resolve_link_spec(_args(), changed, manifest)
        warnings = setup_environment.remembered_link_warnings(spec, changed, manifest)
        assert warnings == [
            (
                "link-dirs: using the remembered value projects [remembered]; the configuration's link-dirs changed "
                'from projects to skills since the profile was installed. Pass --link-dirs to replace the remembered '
                'value.'
            ),
            (
                "link-from: using the remembered value base [remembered]; the configuration's link-from changed from "
                'base to team-1 since the profile was installed. Pass --link-from to replace the remembered value.'
            ),
        ]
        unchanged = {'link-dirs': ['projects'], 'link-from': 'base'}
        assert setup_environment.remembered_link_warnings(spec, unchanged, manifest) == []

    def test_remembered_none_is_named_as_none(self, tmp_path: Path) -> None:
        manifest = _manifest(
            tmp_path, 'dep', link=_record([], 'base', 'cli', 'default'),
            yaml_values={'command_names': [], 'components': [], 'link_dirs': ['projects'], 'link_from': None},
        )
        changed = {'link-dirs': ['all']}
        spec, _ = resolve_link_spec(_args(), changed, manifest)
        assert setup_environment.remembered_link_warnings(spec, changed, manifest) == [
            (
                "link-dirs: using the remembered value none [remembered]; the configuration's link-dirs changed "
                f'from projects to {", ".join(LINKABLE_PROFILE_DIRS)} since the profile was installed. Pass '
                '--link-dirs to replace the remembered value.'
            ),
        ]
        assert setup_environment.remembered_link_warnings(spec, {'link-dirs': ['projects']}, manifest) == []
        assert setup_environment.link_dirs_value_text(spec) == 'the remembered link-dirs value (none)'


class TestRefreshAllConflicts:
    """--profile all refuses the link flags like every other per-run flag."""

    def test_link_flags_are_named(self, capsys: pytest.CaptureFixture[str]) -> None:
        args = _args(link_dirs='all', link_from='team-1')
        args.profile = 'all'
        assert setup_environment.refresh_all_profiles(args) == 1
        assert 'cannot be combined with --link-dirs, --link-from; drop them from the command line.' in capsys.readouterr().err

    def test_link_variables_are_named_with_the_clear_remedy(self, capsys: pytest.CaptureFixture[str]) -> None:
        args = _args(link_from='team-1', env={'CLAUDE_CODE_TOOLBOX_LINK_DIRS': 'all'})
        args.profile = 'all'
        assert setup_environment.refresh_all_profiles(args) == 1
        assert (
            'cannot be combined with CLAUDE_CODE_TOOLBOX_LINK_DIRS, --link-from; drop them from the command line and clear '
            'CLAUDE_CODE_TOOLBOX_LINK_DIRS (unset CLAUDE_CODE_TOOLBOX_LINK_DIRS, or Remove-Item '
            'Env:CLAUDE_CODE_TOOLBOX_LINK_DIRS in PowerShell).'
        ) in capsys.readouterr().err


class TestWiredHookFiles:
    """wired_hook_file_names() lists what a profile's config.json wires into hooks/."""

    def test_commands_configs_and_status_line_once_each(self) -> None:
        config = {
            'hooks': {
                'files': ['hooks/lint.py', 'configs/lint.yaml', 'hooks/status.py'],
                'events': [
                    {'event': 'PostToolUse', 'type': 'command', 'command': 'lint.py', 'config': 'lint.yaml?x=1'},
                    {'event': 'Stop', 'type': 'command', 'command': 'lint.py'},
                    {'event': 'Stop', 'type': 'command', 'command': '/usr/bin/notify'},
                    {'event': 'PreToolUse', 'type': 'prompt', 'prompt': 'check'},
                ],
            },
            'status-line': {'file': 'status.py', 'config': 'status.yaml'},
        }
        assert setup_environment.wired_hook_file_names(config) == ['lint.py', 'lint.yaml', 'status.py', 'status.yaml']

    def test_missing_files_are_named_by_path(self, tmp_path: Path) -> None:
        config = {'hooks': {'files': ['hooks/lint.py'], 'events': [{'event': 'Stop', 'command': 'lint.py'}]}}
        (tmp_path / 'lint.py').write_text('', encoding='utf-8')
        assert setup_environment.missing_wired_hook_files(config, tmp_path) == []
        (tmp_path / 'lint.py').unlink()
        assert setup_environment.missing_wired_hook_files(config, tmp_path) == [str(tmp_path / 'lint.py')]


class TestSourceFirstOrder:
    """order_profiles_source_first() runs every source before its content dependents."""

    def test_dependents_move_after_every_other_profile(self, tmp_path: Path) -> None:
        claude = tmp_path / '.claude'
        _manifest(claude, None)
        _manifest(claude / 'alpha-dep', 'alpha-dep', link=_record(['skills'], 'zeta'))
        _manifest(claude / 'mid', 'mid', link=_record(['projects'], 'base'))
        _manifest(claude / 'zeta', 'zeta')
        with patch.object(setup_environment, 'installed_profiles', _REAL_INSTALLED_PROFILES):
            ordered = setup_environment.order_profiles_source_first(setup_environment.installed_profiles(tmp_path))
        assert [p.name for p in ordered] == ['base', 'mid', 'zeta', 'alpha-dep']


class TestRefreshAllPendingProfiles:
    """--profile all names to each content dependent the other dependents of its source."""

    def test_each_dependent_is_told_the_other_dependents_of_its_source(self, tmp_path: Path) -> None:
        """Every dependent of one source takes its configuration in the same command, so none reads another's pin.

        A projects-only link, a dependent of another source and a profile
        whose manifest cannot be read share no configuration with them, so
        they neither receive nor give a name.
        """
        claude = tmp_path / '.claude'
        _manifest(claude, None)
        for name in ('src', 'other-src'):
            _manifest(claude / name, name)
        for name in ('dep1', 'dep2', 'dep3'):
            _manifest(claude / name, name, link=_record(list(LINKABLE_PROFILE_DIRS), 'src'))
        _manifest(claude / 'lone', 'lone', link=_record(['skills'], 'OTHER-SRC'))
        _manifest(claude / 'proj', 'proj', link=_record(['projects'], 'src'))
        (claude / 'broken').mkdir()
        (claude / 'broken' / 'manifest.json').write_text('{', encoding='utf-8')
        args = _args()
        args.profile = 'all'
        calls: list[list[str]] = []

        def _run(argv: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
            calls.append(argv)
            return subprocess.CompletedProcess(argv, 0)

        with (
            patch.object(setup_environment, 'get_real_user_home', return_value=tmp_path),
            patch.object(setup_environment, 'installed_profiles', _REAL_INSTALLED_PROFILES),
            patch.object(setup_environment.subprocess, 'run', side_effect=_run),
            patch('sys.argv', ['/repo/scripts/setup_environment.py']),
        ):
            assert setup_environment.refresh_all_profiles(args) == 0

        def _pending(*names: str) -> list[str]:
            return [part for name in names for part in ('--pending-profile', name)]

        assert {argv[argv.index('--profile') + 1]: argv[argv.index('--profile') + 2:] for argv in calls} == {
            name: ['--yes', '--child-run', *_pending(*pending), '--skip-install', '--no-admin']
            for name, pending in (
                ('base', ()), ('broken', ()), ('other-src', ()), ('proj', ()), ('src', ()),
                ('dep1', ('dep2', 'dep3')), ('dep2', ('dep1', 'dep3')), ('dep3', ('dep1', 'dep2')), ('lone', ()),
            )
        }
        assert [argv[argv.index('--profile') + 1] for argv in calls] == [
            'base', 'broken', 'other-src', 'proj', 'src', 'dep1', 'dep2', 'dep3', 'lone',
        ]


class TestRefreshDependents:
    """refresh_dependents() runs each dependent through the program this run started from."""

    def _dependents(self, tmp_path: Path) -> list[setup_environment.InstalledProfile]:
        claude = tmp_path / '.claude'
        profiles = []
        for name in ('team-2', 'team-3'):
            manifest = _manifest(claude / name, name, link=_record(list(LINKABLE_PROFILE_DIRS), 'team-1'))
            profiles.append(setup_environment.InstalledProfile(name, claude / name, claude / name / 'manifest.json', manifest))
        return profiles

    def test_script_argv_shape_environment_and_results(self, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
        calls: list[tuple[list[str], dict[str, str]]] = []

        def _run(argv: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
            calls.append((argv, cast(dict[str, str], kwargs['env'])))
            return subprocess.CompletedProcess(argv, 1 if argv[argv.index('--profile') + 1] == 'team-3' else 0)

        with (
            patch.object(setup_environment.subprocess, 'run', side_effect=_run),
            patch.dict(os.environ, {
                'CLAUDE_CODE_TOOLBOX_LINK_DIRS': 'leak', 'CLAUDE_CODE_TOOLBOX_ENV_CONFIG': 'leak',
                'CLAUDE_CONFIG_DIR': '/x', 'GITHUB_TOKEN': 't', 'CLAUDE_CODE_TOOLBOX_ENV_AUTH': 'h:v',
            }),
            patch('sys.argv', ['/repo/scripts/setup_environment.py', 'team.yaml', '--yes']),
            patch.object(setup_environment.platform, 'system', return_value='Linux'),
        ):
            results = setup_environment.refresh_dependents(self._dependents(tmp_path))

        script = '/repo/scripts/setup_environment.py'
        # Each child is told the other dependent this command reinstalls
        assert [argv for argv, _ in calls] == [
            [sys.executable, script, '--profile', 'team-2', '--yes', '--child-run', '--pending-profile', 'team-3',
             '--skip-install', '--no-admin'],
            [sys.executable, script, '--profile', 'team-3', '--yes', '--child-run', '--pending-profile', 'team-2',
             '--skip-install', '--no-admin'],
        ]
        for _, env in calls:
            assert 'CLAUDE_CODE_TOOLBOX_LINK_DIRS' not in env
            assert 'CLAUDE_CODE_TOOLBOX_ENV_CONFIG' not in env
            assert 'CLAUDE_CONFIG_DIR' not in env
            assert env['GITHUB_TOKEN'] == 't'
            assert env['CLAUDE_CODE_TOOLBOX_ENV_AUTH'] == 'h:v'
        assert results == [
            setup_environment.DependentResult('team-2', 0, False),
            setup_environment.DependentResult('team-3', 1, False),
        ]
        assert [result.line() for result in results] == [
            'team-2: ok',
            'team-3: failed (exit code 1); retry with --profile team-3',
        ]
        output = capsys.readouterr().out
        assert '=== Dependent profile team-2 ===' in output

    def test_packaged_entry_point_starts_dependents_through_the_cli_module(self, tmp_path: Path) -> None:
        calls: list[list[str]] = []

        def _run(argv: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
            calls.append(argv)
            return subprocess.CompletedProcess(argv, 0)

        with (
            patch.object(setup_environment.subprocess, 'run', side_effect=_run),
            patch.object(setup_environment, '__name__', 'cc_toolbox.setup_environment'),
            patch('sys.argv', ['/venv/bin/cc-toolbox', 'setup', '--profile', 'team-1']),
        ):
            setup_environment.refresh_dependents(self._dependents(tmp_path)[:1])
        assert calls == [[
            sys.executable, '-m', 'cc_toolbox.cli', 'setup', '--profile', 'team-2', '--yes', '--child-run',
            '--skip-install', '--no-admin',
        ]]

    def test_run_all_commands_is_forwarded_to_every_child(self, tmp_path: Path) -> None:
        """A source run given --run-all-commands hands it to each dependent, whose environment lost the twin."""
        calls: list[list[str]] = []

        def _run(argv: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
            calls.append(argv)
            return subprocess.CompletedProcess(argv, 0)

        with (
            patch.object(setup_environment.subprocess, 'run', side_effect=_run),
            patch('sys.argv', ['/repo/scripts/setup_environment.py', '--profile', 'team-1', '--run-all-commands']),
        ):
            setup_environment.refresh_dependents(self._dependents(tmp_path), run_all_commands=True)
        script = '/repo/scripts/setup_environment.py'
        assert calls == [
            [sys.executable, script, '--profile', name, '--yes', '--child-run', '--pending-profile', other,
             '--skip-install', '--no-admin', '--run-all-commands']
            for name, other in (('team-2', 'team-3'), ('team-3', 'team-2'))
        ]

    def test_the_dependent_that_installs_afterwards_is_named_to_every_child(self, tmp_path: Path) -> None:
        """A source refreshed for a dependent names that dependent, and every other dependent, to each child.

        Every one of them takes the source's configuration in the same
        command, so no child reads the pin another one still records.
        """
        calls: list[list[str]] = []

        def _run(argv: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
            calls.append(argv)
            return subprocess.CompletedProcess(argv, 0)

        with (
            patch.object(setup_environment.subprocess, 'run', side_effect=_run),
            patch('sys.argv', ['/repo/scripts/setup_environment.py', '--profile', 'team-1', '--for-dependent', 'team-4']),
        ):
            setup_environment.refresh_dependents(
                self._dependents(tmp_path), pending_profile='team-4', remove_leftovers=True,
            )
        script = '/repo/scripts/setup_environment.py'
        assert calls == [
            [sys.executable, script, '--profile', name, '--yes', '--child-run', '--pending-profile', 'team-4',
             '--pending-profile', other, '--skip-install', '--no-admin', '--remove-leftovers']
            for name, other in (('team-2', 'team-3'), ('team-3', 'team-2'))
        ]

    def test_unstartable_child_and_elevation_remedy(self, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
        """The remedy names the elevated terminal only for a global npm install the dependent's run itself executes."""
        dependents = self._dependents(tmp_path)[:1]
        (dependents[0].directory / 'resolved-config.yaml').write_text(
            'name: Team\ndependencies:\n  common:\n  - npm install -g some-cli\n', encoding='utf-8',
        )
        remedy = (
            'team-2: failed (exit code 1); retry with --profile team-2 from an elevated terminal '
            '(a global npm install needs administrator rights the run could not request)'
        )
        with (
            patch.object(setup_environment.subprocess, 'run', side_effect=OSError('no interpreter')),
            patch.object(setup_environment.platform, 'system', return_value='Windows'),
            patch.object(setup_environment, 'is_admin', return_value=False),
            patch.object(setup_environment, 'get_real_user_home', return_value=tmp_path),
            patch('sys.argv', ['/repo/scripts/setup_environment.py']),
        ):
            # The source runs the same command, so the dependent leaves it out and needs no elevation for it
            left_to_source = setup_environment.refresh_dependents(
                dependents, source_commands=frozenset({'npm install -g some-cli'}),
            )
            # The source runs something else: the dependent runs the install itself
            own_install = setup_environment.refresh_dependents(dependents, source_commands=frozenset({'uv tool install x'}))
            # --run-all-commands makes the dependent run every command, the shared one included
            forced = setup_environment.refresh_dependents(
                dependents, source_commands=frozenset({'npm install -g some-cli'}), run_all_commands=True,
            )
        assert left_to_source == [setup_environment.DependentResult('team-2', 1, False)]
        assert left_to_source[0].line() == 'team-2: failed (exit code 1); retry with --profile team-2'
        assert own_install == [setup_environment.DependentResult('team-2', 1, True)]
        assert own_install[0].line() == remedy
        assert forced == [setup_environment.DependentResult('team-2', 1, True)]
        assert 'Cannot start the run of profile "team-2": no interpreter' in capsys.readouterr().err


class TestDependentRefreshStep:
    """run_dependent_refresh_step() prints Step 24 and runs only when there is something to run."""

    def test_no_dependents_and_child_run(self, capsys: pytest.CaptureFixture[str]) -> None:
        """A child run -- of --profile all, or a dependent a source refreshes -- leaves the step to its parent."""
        with patch.object(setup_environment, 'refresh_dependents') as refresh:
            assert setup_environment.run_dependent_refresh_step([], source_name='team-1', child_run=False) == []
            dep = setup_environment.InstalledProfile('d', Path('/d'), Path('/d/manifest.json'), None)
            assert setup_environment.run_dependent_refresh_step([dep], source_name='team-1', child_run=True) == []
            assert setup_environment.run_dependent_refresh_step([], source_name='team-2', child_run=True) == []
        refresh.assert_not_called()
        output = capsys.readouterr().out
        assert output.count('Step 24: No installed profile links content from "team-1"') == 1
        assert output.count('Step 24: Dependent profiles are refreshed by the run that started this one') == 2
        assert '--profile all' not in output
        assert 'team-2' not in output

    def test_dependents_are_refreshed(self, capsys: pytest.CaptureFixture[str]) -> None:
        dep = setup_environment.InstalledProfile('d', Path('/d'), Path('/d/manifest.json'), None)
        expected = [setup_environment.DependentResult('d', 0, False)]
        with patch.object(setup_environment, 'refresh_dependents', return_value=expected) as refresh:
            assert setup_environment.run_dependent_refresh_step([dep], source_name='s', child_run=False) == expected
        refresh.assert_called_once_with(
            [dep], source_commands=frozenset(), run_all_commands=False, remove_leftovers=False,
        )
        assert 'Step 24: Refreshing 1 dependent profile(s): d...' in capsys.readouterr().out

    def test_source_commands_and_the_flags_reach_the_children(self) -> None:
        """The source's own commands, --run-all-commands and --remove-leftovers travel to refresh_dependents()."""
        dep = setup_environment.InstalledProfile('d', Path('/d'), Path('/d/manifest.json'), None)
        with patch.object(setup_environment, 'refresh_dependents', return_value=[]) as refresh:
            setup_environment.run_dependent_refresh_step(
                [dep], source_name='s', child_run=False,
                source_commands=frozenset({'npm install -g x'}), run_all_commands=True, remove_leftovers=True,
            )
        refresh.assert_called_once_with(
            [dep], source_commands=frozenset({'npm install -g x'}), run_all_commands=True, remove_leftovers=True,
        )

    def test_run_started_by_a_dependent_refreshes_the_others_and_leaves_that_dependent_out(
        self, capsys: pytest.CaptureFixture[str],
    ) -> None:
        """A source run a dependent started refreshes every other dependent, whatever --child-run says.

        Each of them is told the name of the dependent that installs itself
        once this run returns.
        """
        dep = setup_environment.InstalledProfile('Dep', Path('/dep'), Path('/dep/manifest.json'), None)
        other = setup_environment.InstalledProfile('other', Path('/o'), Path('/o/manifest.json'), None)
        expected = [setup_environment.DependentResult('other', 0, False)]
        assert setup_environment.dependents_except([dep, other], 'dep') == [other]
        assert setup_environment.dependents_except([dep, other], None) == [dep, other]
        with patch.object(setup_environment, 'refresh_dependents', return_value=expected) as refresh:
            assert setup_environment.run_dependent_refresh_step(
                [dep, other], source_name='s', child_run=True, for_dependent='dep',
            ) == expected
            assert setup_environment.run_dependent_refresh_step(
                [dep], source_name='s', child_run=True, for_dependent='dep',
            ) == []
        refresh.assert_called_once_with(
            [other], source_commands=frozenset(), run_all_commands=False, remove_leftovers=False,
            pending_profile='dep',
        )
        output = capsys.readouterr().out
        assert (
            'Step 24: Refreshing 1 other dependent profile(s): other (profile "dep" installs itself after this run)...'
        ) in output
        assert (
            'Step 24: No other installed profile links content from "s" (profile "dep" installs itself after this run)'
        ) in output
        assert 'refreshed by the run that started this one' not in output

    def test_run_started_by_a_dependent_hands_the_source_commands_and_the_flags_to_the_others(self) -> None:
        """The other dependents a dependent's source refresh reaches get the source's commands and the flags too."""
        dep = setup_environment.InstalledProfile('dep', Path('/dep'), Path('/dep/manifest.json'), None)
        other = setup_environment.InstalledProfile('other', Path('/o'), Path('/o/manifest.json'), None)
        with patch.object(setup_environment, 'refresh_dependents', return_value=[]) as refresh:
            setup_environment.run_dependent_refresh_step(
                [dep, other], source_name='s', child_run=True, for_dependent='dep',
                source_commands=frozenset({'npm install -g x'}), run_all_commands=True, remove_leftovers=True,
            )
        refresh.assert_called_once_with(
            [other], source_commands=frozenset({'npm install -g x'}), run_all_commands=True, remove_leftovers=True,
            pending_profile='dep',
        )


class TestUnrefreshedLines:
    """unrefreshed_profile_lines() leaves the refreshed dependents out."""

    def test_refreshed_dependents_are_omitted(self, tmp_path: Path) -> None:
        claude = tmp_path / '.claude'
        _manifest(claude, None)
        _manifest(claude / 'a', 'a')
        _manifest(claude / 'b', 'b')
        with patch.object(setup_environment, 'installed_profiles', _REAL_INSTALLED_PROFILES):
            assert setup_environment.unrefreshed_profile_lines(tmp_path, 'a') == ['base (--profile base)', 'b (--profile b)']
            assert setup_environment.unrefreshed_profile_lines(tmp_path, 'a', frozenset({'b'})) == ['base (--profile base)']


class TestSkillsSyncSettings:
    """apply_skills_sync_settings() keeps the claude.ai skill sync out of a linked skills/ directory."""

    def test_linked_skills_inject_the_disable(self) -> None:
        settings, warnings, auto = setup_environment.apply_skills_sync_settings({'theme': 'dark'}, links_skills=True)
        assert settings == {'theme': 'dark', 'syncClaudeAiSkills': False}
        assert warnings == []
        assert auto == ['user-settings.syncClaudeAiSkills: false']

    def test_absent_user_settings_become_the_disable_alone(self) -> None:
        settings, warnings, auto = setup_environment.apply_skills_sync_settings(None, links_skills=True)
        assert settings == {'syncClaudeAiSkills': False}
        assert warnings == []
        assert auto == ['user-settings.syncClaudeAiSkills: false']

    def test_user_value_is_kept_with_a_warning(self) -> None:
        settings, warnings, auto = setup_environment.apply_skills_sync_settings(
            {'syncClaudeAiSkills': True}, links_skills=True,
        )
        assert settings == {'syncClaudeAiSkills': True}
        assert warnings == [
            'User set user-settings.syncClaudeAiSkills to True (linked skills intent is False). Respecting user value.',
        ]
        assert auto == []

    def test_user_null_is_kept_with_a_warning(self) -> None:
        settings, warnings, auto = setup_environment.apply_skills_sync_settings(
            {'syncClaudeAiSkills': None}, links_skills=True,
        )
        assert settings == {'syncClaudeAiSkills': None}
        assert len(warnings) == 1
        assert auto == []

    def test_matching_user_value_is_silent(self) -> None:
        settings, warnings, auto = setup_environment.apply_skills_sync_settings(
            {'syncClaudeAiSkills': False}, links_skills=True,
        )
        assert settings == {'syncClaudeAiSkills': False}
        assert warnings == []
        assert auto == []

    def test_without_linked_skills_nothing_changes(self) -> None:
        assert setup_environment.apply_skills_sync_settings(None, links_skills=False) == (None, [], [])
        assert setup_environment.apply_skills_sync_settings({'theme': 'dark'}, links_skills=False) == (
            {'theme': 'dark'}, [], [],
        )
