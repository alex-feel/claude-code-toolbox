"""E2E tests for the Windows elevation a profile that runs its own Claude Code release asks for.

Installing the machine's binary needs administrator rights on Windows, so a
run of the machine's binary lists that install among the reasons for the
UAC prompt. A profile that runs its own release installs into its own bin
directory instead: only Git for Windows, which the installer installs when
Git Bash is missing, can need the rights then. The same rule holds at the
three places that decide elevation: a run's own gate, the parent of
``--profile all`` (which counts the Claude Code install only for profiles
of the machine's binary), and a dependent that refreshes a stale source
first (whose reasons follow the source's refreshed snapshot). The tests run
main() in an isolated home on every platform, with the platform reported as
Windows and the Git Bash lookup answered while the reasons are decided.
"""

from __future__ import annotations

import re
import subprocess
from collections.abc import Callable
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest

from scripts import setup_environment
from tests.e2e.profile_release_support import output
from tests.e2e.profile_release_support import profile_config
from tests.e2e.profile_release_support import release_binary
from tests.e2e.profile_support import run_main
from tests.e2e.profile_support import write_child_runner
from tests.e2e.profile_support import write_config
from tests.e2e.release_channel_support import FakeReleaseChannel
from tests.e2e.release_channel_support import StubReleases

INSTALL_REASON = 'Installing Claude Code (includes Node.js and Git)'
GIT_REASON = 'Installing Git for Windows (needed by Claude Code)'
DRY_RUN_HEADLINE = 'Dry run: administrator elevation is not requested.'
GIT_BASH = r'C:\Program Files\Git\bin\bash.exe'
SKIP = ['--skip-install', '--yes', '--no-admin']
_ANSI = re.compile(r'\x1b\[[0-9;]*m')
_INSTALL_REASON = re.compile(r'^.*  - (Installing .*)$', re.MULTILINE)


@pytest.fixture
def configs(tmp_path: Path) -> Path:
    """A directory for the configurations of a test, outside the isolated home."""
    directory = tmp_path / 'configs'
    directory.mkdir()
    return directory


@contextmanager
def windows_elevation(git_bash: str | None) -> Generator[None]:
    """Decide every elevation reason as a non-administrator Windows run would, with Git Bash where given."""
    real_reasons = setup_environment.admin_elevation_reasons
    real_all = setup_environment.refresh_all_elevation_reasons

    def _as_windows(call: Callable[..., list[str]]) -> Callable[..., list[str]]:
        def _call(*args: Any, **kwargs: Any) -> list[str]:
            with (
                patch.object(setup_environment.platform, 'system', return_value='Windows'),
                patch.object(setup_environment, 'find_bash_windows', return_value=git_bash),
            ):
                return call(*args, **kwargs)

        return _call

    with (
        patch.object(setup_environment, 'is_admin', return_value=False),
        patch.object(setup_environment, 'admin_elevation_reasons', side_effect=_as_windows(real_reasons)),
        patch.object(setup_environment, 'refresh_all_elevation_reasons', side_effect=_as_windows(real_all)),
    ):
        yield


def _install_own(claude_dir: Path, stub_releases: StubReleases, configs: Path, name: str) -> Path:
    """Install the full profile ``name`` on its own release 2.1.900, from a file already in place."""
    stub_releases.write(release_binary(claude_dir, name), '2.1.900')
    cfg = write_config(configs, 'own.yaml', profile_config('2.1.900', name=None))
    assert run_main([str(cfg), '--command-names', name, *SKIP]) == 0
    return cfg


def _reason_lines(printed: str) -> list[str]:
    """Return the installations a run or its dry run listed among the reasons for elevation."""
    return _INSTALL_REASON.findall(_ANSI.sub('', printed))


@pytest.mark.usefixtures('e2e_isolated_home')
class TestOwnRun:
    """A run's own gate asks for elevation for Git for Windows alone, and only when Git Bash is missing."""

    @pytest.mark.parametrize(('git_bash', 'expected'), [(None, [GIT_REASON]), (GIT_BASH, [])], ids=['no-git', 'git'])
    def test_own_release_needs_elevation_only_for_a_missing_git(
        self, setup_release_channel: FakeReleaseChannel, stub_releases: StubReleases, configs: Path,
        capsys: pytest.CaptureFixture[str], git_bash: str | None, expected: list[str],
    ) -> None:
        """The release lands in the profile, so the machine-wide Claude Code install is never a reason."""
        setup_release_channel.add_release('2.1.900', stub_releases.payload('2.1.900'))
        cfg = write_config(configs, 'own.yaml', profile_config('2.1.900'))

        with windows_elevation(git_bash):
            assert run_main([str(cfg), '--dry-run']) == 0

        printed = output(capsys)
        assert _reason_lines(printed) == expected
        assert (DRY_RUN_HEADLINE in printed) == bool(expected)

    def test_dependent_starts_no_installer_with_run_all_commands(
        self, e2e_isolated_home: dict[str, Path], stub_releases: StubReleases, configs: Path,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        """A dependent runs its source's release and starts no installer, so a missing Git is no reason."""
        cfg = _install_own(e2e_isolated_home['claude_dir'], stub_releases, configs, 'src')
        dependent = [str(cfg), '--command-names', 'dep', '--link-dirs', 'all', '--link-from', 'src']

        with windows_elevation(None):
            assert run_main([*dependent, '--run-all-commands', '--dry-run']) == 0

        assert _reason_lines(output(capsys)) == []

    def test_machine_binary_run_still_needs_elevation_for_its_install(
        self, configs: Path, capsys: pytest.CaptureFixture[str],
    ) -> None:
        cfg = write_config(configs, 'mach.yaml', {'name': 'Machine', 'command-names': ['mach']})

        with windows_elevation(GIT_BASH):
            assert run_main([str(cfg), '--dry-run']) == 0

        assert _reason_lines(output(capsys)) == [INSTALL_REASON]


@pytest.mark.usefixtures('e2e_isolated_home')
class TestProfileAll:
    """The --profile all parent counts the Claude Code install only for profiles of the machine's binary."""

    def _refresh_all(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, git_bash: str | None,
    ) -> tuple[int, list[list[str] | None]]:
        runner = write_child_runner(tmp_path, monkeypatch)
        elevations: list[list[str] | None] = []

        def _elevate(script_args: list[str] | None = None) -> None:
            elevations.append(script_args)
            raise SystemExit(0)

        def _child(argv: list[str], **_kwargs: Any) -> subprocess.CompletedProcess[bytes]:
            return subprocess.CompletedProcess(argv, 0)

        with (
            windows_elevation(git_bash),
            patch.object(setup_environment, 'request_admin_elevation', side_effect=_elevate),
            patch.object(setup_environment.subprocess, 'run', side_effect=_child),
        ):
            code = run_main(['--profile', 'all', '--yes'], argv0=str(runner))
        return code, elevations

    @pytest.mark.parametrize(('git_bash', 'expected'), [(None, [GIT_REASON]), (GIT_BASH, [])], ids=['no-git', 'git'])
    def test_profiles_on_their_own_releases(
        self, e2e_isolated_home: dict[str, Path], stub_releases: StubReleases, configs: Path, tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], git_bash: str | None,
        expected: list[str],
    ) -> None:
        """Every profile installs into its own bin directory: only a missing Git asks for elevation."""
        claude_dir = e2e_isolated_home['claude_dir']
        _install_own(claude_dir, stub_releases, configs, 'first')
        _install_own(claude_dir, stub_releases, configs, 'second')
        capsys.readouterr()

        code, elevations = self._refresh_all(tmp_path, monkeypatch, git_bash)

        printed = output(capsys)
        assert code == 0, printed
        assert _reason_lines(printed) == expected
        assert elevations == ([None] if expected else [])

    @pytest.mark.parametrize('profile', ['machine', 'unreadable'])
    def test_profile_of_the_machine_binary_needs_the_install(
        self, e2e_isolated_home: dict[str, Path], stub_releases: StubReleases, configs: Path, tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], profile: str,
    ) -> None:
        """A profile of the machine's binary, or one whose snapshot cannot be read, counts the install."""
        claude_dir = e2e_isolated_home['claude_dir']
        _install_own(claude_dir, stub_releases, configs, 'first')
        if profile == 'machine':
            cfg = write_config(configs, 'mach.yaml', {'name': 'Machine', 'command-names': ['mach']})
            assert run_main([str(cfg), *SKIP]) == 0
        else:
            (claude_dir / 'first' / 'resolved-config.yaml').unlink()
        capsys.readouterr()

        code, elevations = self._refresh_all(tmp_path, monkeypatch, GIT_BASH)

        printed = output(capsys)
        assert code == 0, printed
        assert _reason_lines(printed) == [INSTALL_REASON]
        assert elevations == [None]


@pytest.mark.usefixtures('e2e_isolated_home')
class TestStaleSourceRefresh:
    """A dependent that refreshes a stale source first lists the install only for a source of the machine's binary."""

    @pytest.mark.parametrize(
        ('source', 'git_bash', 'expected'),
        [('own', None, [GIT_REASON]), ('own', GIT_BASH, []), ('machine', GIT_BASH, [INSTALL_REASON])],
        ids=['own-no-git', 'own-git', 'machine'],
    )
    def test_reasons_follow_the_refreshed_snapshot(
        self, e2e_isolated_home: dict[str, Path], stub_releases: StubReleases, configs: Path,
        capsys: pytest.CaptureFixture[str], source: str, git_bash: str | None, expected: list[str],
    ) -> None:
        config: dict[str, Any] = (
            profile_config('2.1.900', name=None) if source == 'own' else {'name': 'Machine Source'}
        )
        if source == 'own':
            stub_releases.write(release_binary(e2e_isolated_home['claude_dir'], 'src'), '2.1.900')
        cfg = write_config(configs, 'team.yaml', config)
        assert run_main([str(cfg), '--command-names', 'src', *SKIP]) == 0
        dependent = [str(cfg), '--command-names', 'dep', '--link-dirs', 'all', '--link-from', 'src']
        assert run_main([*dependent, *SKIP]) == 0
        write_config(configs, 'team.yaml', {**config, 'user-settings': {'theme': 'light'}})
        capsys.readouterr()

        with windows_elevation(git_bash):
            assert run_main([*dependent, '--dry-run']) == 0

        printed = output(capsys)
        assert 'Source refresh' in printed, 'the source is stale, so the run refreshes it first'
        assert _reason_lines(printed) == expected
