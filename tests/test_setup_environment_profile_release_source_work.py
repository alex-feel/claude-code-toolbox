"""Unit tests for the work a dependent of a source with its own Claude Code release leaves to that source.

A profile that links every content entry from a source whose configuration
says ``claude-code-binary: profile`` runs the source's release file, which
the source's run installs into the source's own directory. The dependent
therefore leaves its source no machine binary and no IDE extension, only the
Node.js installation and the shared commands it leaves any source, and a
dependent with nothing left to its source shows no block of such work.
"""

from __future__ import annotations

import contextlib
import io
from typing import Any
from unittest.mock import patch

from scripts import setup_environment
from scripts.setup_environment import SourceWork


class TestSourceWorkRows:
    """A dependent of a source that runs its own release leaves it no machine binary and no IDE extension."""

    def test_machine_binary_dependent_leaves_the_binary_and_the_extension(self) -> None:
        work = SourceWork('team-1', ('npm install -g x',), machine_binary=True, pinned_version='1.2.3', install_nodejs=True)

        assert setup_environment.source_work_rows(work) == [
            'Claude Code install or upgrade',
            f'IDE extension {setup_environment.IDE_EXTENSION_ID} v1.2.3',
            'Node.js installation',
            'npm install -g x',
        ]

    def test_own_release_dependent_leaves_only_nodejs_and_the_commands(self) -> None:
        work = SourceWork('src', ('npm install -g x',), machine_binary=False, pinned_version=None, install_nodejs=True)

        assert setup_environment.source_work_rows(work) == ['Node.js installation', 'npm install -g x']

    def test_own_release_dependent_with_a_version_names_no_extension(self) -> None:
        work = SourceWork('src', (), machine_binary=False, pinned_version='2.1.900', install_nodejs=False)

        assert setup_environment.source_work_rows(work) == []


class TestSummaryBlocks:
    """A dependent that leaves its source nothing shows no block of work left to it."""

    def _plan(self, work: SourceWork, **fields: Any) -> setup_environment.InstallationPlan:
        return setup_environment.InstallationPlan(
            config_name='Team', config_source='team.yaml', config_source_type='local', config_version=None,
            command_names=['dep'], source_work=work, **fields,
        )

    def _render(self, plan: setup_environment.InstallationPlan) -> str:
        output = io.StringIO()
        with contextlib.ExitStack() as stack:
            for name in ('CYAN', 'NC', 'BOLD', 'YELLOW', 'GREEN', 'RED'):
                stack.enter_context(patch.object(setup_environment.Colors, name, ''))
            setup_environment.display_installation_summary(plan, output=output)
        return output.getvalue()

    def test_empty_work_has_no_block(self) -> None:
        text = self._render(self._plan(
            SourceWork('src', (), machine_binary=False, pinned_version='2.1.900', install_nodejs=False),
        ))

        assert 'Left to source profile' not in text
        assert 'from source' not in text

    def test_shared_command_is_the_only_row(self) -> None:
        text = self._render(self._plan(
            SourceWork('src', ('uv tool install ruff',), machine_binary=False, pinned_version='2.1.900',
                       install_nodejs=False),
        ))

        assert 'Left to source profile "src" (its run does this work for the machine;' in text
        assert '  [from source src] uv tool install ruff' in text
        assert 'Claude Code install or upgrade' not in text
        assert 'IDE extension' not in text
