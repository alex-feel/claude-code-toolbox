"""Unit tests for the Windows elevation reasons of a configuration that gives a profile its own release.

Installing the machine's Claude Code binary needs administrator rights on
Windows. A configuration with ``claude-code-binary: profile`` installs a
release into the profile's own bin directory, which needs them only for Git
for Windows while Git Bash is missing; the refresh of a stale source reads
which binary the refreshed snapshot runs.
"""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any

import pytest

from scripts import setup_environment
from scripts.setup_environment import SourceRefresh

INSTALL_REASON = setup_environment.CLAUDE_CODE_INSTALL_ELEVATION_REASON
GIT_REASON = setup_environment.GIT_FOR_WINDOWS_ELEVATION_REASON
GIT_BASH = r'C:\Program Files\Git\bin\bash.exe'
OWN = {'claude-code-binary': 'profile', 'claude-code-version': '2.1.900'}


@pytest.fixture
def windows(monkeypatch: pytest.MonkeyPatch) -> None:
    """Report the platform as Windows while the reasons are decided."""
    monkeypatch.setattr(setup_environment.platform, 'system', lambda: 'Windows')


def _git(monkeypatch: pytest.MonkeyPatch, bash: str | None) -> None:
    monkeypatch.setattr(setup_environment, 'find_bash_windows', lambda: bash)


@pytest.mark.usefixtures('windows')
class TestAdminElevationReasons:
    """The install reason of Step 1 follows which Claude Code the configuration runs."""

    def test_machine_binary_install_needs_elevation(self, monkeypatch: pytest.MonkeyPatch) -> None:
        _git(monkeypatch, GIT_BASH)

        reasons = setup_environment.admin_elevation_reasons({}, argparse.Namespace(skip_install=False))

        assert reasons == [INSTALL_REASON]

    @pytest.mark.parametrize(('bash', 'expected'), [(None, [GIT_REASON]), (GIT_BASH, [])], ids=['no-git', 'git'])
    def test_own_release_needs_elevation_only_for_a_missing_git(
        self, monkeypatch: pytest.MonkeyPatch, bash: str | None, expected: list[str],
    ) -> None:
        _git(monkeypatch, bash)

        assert setup_environment.admin_elevation_reasons(dict(OWN), argparse.Namespace(skip_install=False)) == expected

    @pytest.mark.parametrize('config', [{}, OWN], ids=['machine', 'own'])
    def test_no_installer_no_install_reason(self, monkeypatch: pytest.MonkeyPatch, config: dict[str, Any]) -> None:
        _git(monkeypatch, None)

        reasons = setup_environment.admin_elevation_reasons(
            dict(config), argparse.Namespace(skip_install=False), skip_install=True,
        )

        assert reasons == []


def _refresh(snapshot: dict[str, Any], *, skip_install: bool = False) -> SourceRefresh:
    return SourceRefresh(
        source='src', directory=Path('/home/you/.claude/src'), reason='differs', digest='d', dependents=[],
        skip_install=skip_install, run_all_commands=False, remove_leftovers=False, snapshot=snapshot,
    )


@pytest.mark.usefixtures('windows')
class TestSourceRefreshReasons:
    """The refresh of a stale source lists the install its refreshed snapshot runs."""

    @pytest.mark.parametrize(
        ('snapshot', 'bash', 'expected'),
        [({}, GIT_BASH, [INSTALL_REASON]), (OWN, None, [GIT_REASON]), (OWN, GIT_BASH, [])],
        ids=['machine', 'own-no-git', 'own-git'],
    )
    def test_reasons_follow_the_snapshot(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, snapshot: dict[str, Any], bash: str | None,
        expected: list[str],
    ) -> None:
        _git(monkeypatch, bash)

        assert _refresh(dict(snapshot)).elevation_reasons(tmp_path, ['src']) == expected

    def test_skip_install_lists_no_install(self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
        _git(monkeypatch, None)

        assert _refresh(dict(OWN), skip_install=True).elevation_reasons(tmp_path, ['src']) == []
