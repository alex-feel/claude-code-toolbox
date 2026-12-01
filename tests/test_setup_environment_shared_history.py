"""Unit tests for the attention line of profiles that share their session history across Claude Code releases.

A ``projects`` link shares the sessions and auto-memory of two profiles.
When either end runs a release of its own (``claude-code-binary: profile``),
the two can run different releases, so the installation summary names the
link and the Claude Code each end runs, as the run itself installs it or as
the partner's manifest records it. A partner that also links content runs
the release file of its source, so its pair runs one release and gets no
line.
"""

from __future__ import annotations

import contextlib
import io
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest

from scripts import setup_environment
from scripts.setup_environment import InstalledProfile
from scripts.setup_environment import LinkSource
from scripts.setup_environment import LinkSpec

OWN = 'its own Claude Code release'
MACHINE = setup_environment.MACHINE_BINARY_RUN
EVERY_ENTRY = list(setup_environment.LINKABLE_PROFILE_DIRS)
SOME_CONTENT = ['skills', 'projects']


def _record(owner: str) -> dict[str, str]:
    return {
        'version': '2.1.900', 'requested': '2.1.900', 'path': str(Path.cwd() / owner / 'bin' / 'claude'),
        'owner': owner, 'identity': 'id',
    }


def _profile(name: str, manifest: dict[str, Any] | None) -> InstalledProfile:
    directory = Path.cwd() / name
    return InstalledProfile(name, directory, directory / 'manifest.json', manifest)


def _manifest(*, link: dict[str, Any] | None = None, release: object = None) -> dict[str, Any]:
    return {'name': 'x', 'link': link, 'claude_code_binary': release}


def _spec(dirs: list[str], source: str) -> LinkSpec:
    return LinkSpec(dirs, source, 'cli', 'cli')


def _line(linker: str, linker_runs: str, source: str, source_runs: str) -> str:
    line = setup_environment.shared_history_line(linker, linker_runs, source, source_runs)
    assert line is not None
    return line


class TestClaudeCodeRuns:
    """What a profile runs is named from the owner of its release, or from its manifest."""

    def test_owner_names_the_release(self) -> None:
        assert setup_environment.claude_code_run_text('own', 'own') == OWN
        assert setup_environment.claude_code_run_text('Own', 'own') == OWN
        assert setup_environment.claude_code_run_text('dep', 'src') == 'the Claude Code release of profile "src"'

    @pytest.mark.parametrize('manifest', [None, {}, {'claude_code_binary': None}], ids=['none', 'absent', 'null'])
    def test_manifest_without_a_record_runs_the_machine_binary(self, manifest: dict[str, Any] | None) -> None:
        assert setup_environment.manifest_claude_code_run('base', manifest) is None

    def test_manifest_record_names_its_owner(self) -> None:
        assert setup_environment.manifest_claude_code_run('own', {'claude_code_binary': _record('own')}) == OWN
        assert setup_environment.manifest_claude_code_run('dep', {'claude_code_binary': _record('src')}) == (
            'the Claude Code release of profile "src"'
        )

    @pytest.mark.parametrize('record', [{'version': '2.1.900'}, 'own', 7], ids=['fields', 'text', 'int'])
    def test_record_of_another_shape_is_named_as_such(self, record: object) -> None:
        assert setup_environment.manifest_claude_code_run('own', {'claude_code_binary': record}) == (
            setup_environment.UNREADABLE_RELEASE_RUN
        )


class TestSharedHistoryLine:
    """Either end of a projects link that runs a release of its own makes the line."""

    def test_both_ends_on_the_machine_binary_make_none(self) -> None:
        assert setup_environment.shared_history_line('a', None, 'b', None) is None

    @pytest.mark.parametrize(('linker_runs', 'source_runs'), [(OWN, None), (None, OWN), (OWN, OWN)])
    def test_either_end_with_its_own_release_makes_one(self, linker_runs: str | None, source_runs: str | None) -> None:
        line = setup_environment.shared_history_line('a', linker_runs, 'b', source_runs)

        assert line == (
            f'Shared session history: profile "a" links projects from profile "b"; '
            f'"a" runs {linker_runs or MACHINE}, "b" runs {source_runs or MACHINE}: /resume in either lists the '
            'sessions of both, and a session a newer Claude Code release wrote may not resume in an older one'
        )

    def test_summary_lists_the_line_under_attention(self) -> None:
        line = _line('hist', MACHINE, 'own', OWN)
        plan = setup_environment.InstallationPlan(
            config_name='Team', config_source='team.yaml', config_source_type='local', config_version=None,
            command_names=['hist'], shared_history_warnings=[line],
        )
        output = io.StringIO()
        with contextlib.ExitStack() as stack:
            for name in ('CYAN', 'NC', 'BOLD', 'YELLOW', 'GREEN', 'RED'):
                stack.enter_context(patch.object(setup_environment.Colors, name, ''))
            setup_environment.display_installation_summary(plan, output=output)

        text = output.getvalue()
        assert '[!] ATTENTION:' in text
        assert f'  [!] {line}' in text


class TestSharedHistoryWarnings:
    """The partners of a run's projects links are found in both directions."""

    def test_projects_link_from_a_profile_with_its_own_release(self) -> None:
        source = LinkSource('own', Path.cwd() / 'own', _manifest(release=_record('own')))

        warnings = setup_environment.shared_history_warnings(
            'hist', None, link_spec=_spec(['projects'], 'own'), link_source=source, installed=[],
        )

        assert warnings == [_line('hist', MACHINE, 'own', OWN)]

    def test_projects_link_between_machine_binary_profiles(self) -> None:
        source = LinkSource('m2', Path.cwd() / 'm2', _manifest())

        assert setup_environment.shared_history_warnings(
            'm1', None, link_spec=_spec(['projects'], 'm2'), link_source=source, installed=[],
        ) == []

    def test_projects_link_from_a_profile_without_a_manifest(self) -> None:
        source = LinkSource('base', Path.cwd(), None)

        assert setup_environment.shared_history_warnings(
            'own', 'own', link_spec=_spec(['projects'], 'base'), link_source=source, installed=[],
        ) == [_line('own', OWN, 'base', MACHINE)]

    @pytest.mark.parametrize('dirs', [EVERY_ENTRY, SOME_CONTENT], ids=['every-entry', 'some-content'])
    @pytest.mark.parametrize('release_owner', ['src', None], ids=['source-release', 'machine-binary'])
    def test_content_source_runs_the_release_this_run_runs(self, dirs: list[str], release_owner: str | None) -> None:
        source = LinkSource('src', Path.cwd() / 'src', _manifest(release=_record('src')))

        assert setup_environment.shared_history_warnings(
            'dep', release_owner, link_spec=_spec(dirs, 'src'), link_source=source, installed=[],
        ) == []

    def test_link_without_projects_shares_no_history(self) -> None:
        source = LinkSource('src', Path.cwd() / 'src', _manifest(release=_record('src')))

        assert setup_environment.shared_history_warnings(
            'dep', 'src', link_spec=_spec(['skills'], 'src'), link_source=source, installed=[],
        ) == []

    def test_profiles_linking_projects_from_this_one(self) -> None:
        installed = [
            _profile('base', _manifest()),
            _profile('hist', _manifest(link={'dirs': ['projects'], 'source': 'own'})),
            _profile('canary', _manifest(link={'dirs': ['projects'], 'source': 'OWN'}, release=_record('canary'))),
            _profile('dep', _manifest(link={'dirs': EVERY_ENTRY, 'source': 'own'}, release=_record('own'))),
            _profile('part', _manifest(link={'dirs': SOME_CONTENT, 'source': 'own'}, release=_record('own'))),
            _profile('other', _manifest(link={'dirs': ['projects'], 'source': 'base'})),
            _profile('broken', None),
            _profile('own', _manifest(release=_record('own'))),
        ]

        warnings = setup_environment.shared_history_warnings(
            'own', 'own', link_spec=_spec([], 'base'), link_source=None, installed=installed,
        )

        assert warnings == [_line('hist', MACHINE, 'own', OWN), _line('canary', OWN, 'own', OWN)]

    @pytest.mark.parametrize('release_owner', ['src', None], ids=['own-release', 'machine-binary'])
    def test_content_dependent_runs_the_release_this_run_runs(self, release_owner: str | None) -> None:
        installed = [_profile('dep', _manifest(link={'dirs': EVERY_ENTRY, 'source': 'src'}, release=_record('src')))]

        assert setup_environment.shared_history_warnings(
            'src', release_owner, link_spec=_spec([], 'base'), link_source=None, installed=installed,
        ) == []

    def test_base_profile_names_the_profiles_linking_projects_from_it(self) -> None:
        installed = [
            _profile('own', _manifest(link={'dirs': ['projects']}, release=_record('own'))),
            _profile('mach', _manifest(link={'dirs': ['projects'], 'source': 'base'})),
        ]

        assert setup_environment.shared_history_warnings(
            'base', None, link_spec=_spec([], 'base'), link_source=None, installed=installed,
        ) == [_line('own', OWN, 'base', MACHINE)]

    def test_partner_record_of_another_shape_is_named(self) -> None:
        installed = [_profile('hist', _manifest(link={'dirs': ['projects'], 'source': 'm'}, release={'version': 1}))]

        assert setup_environment.shared_history_warnings(
            'm', None, link_spec=_spec([], 'base'), link_source=None, installed=installed,
        ) == [_line('hist', setup_environment.UNREADABLE_RELEASE_RUN, 'm', MACHINE)]
