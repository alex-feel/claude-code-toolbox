"""E2E tests for the attention line on profiles that share their session history across Claude Code releases.

A ``projects`` link makes two profiles share their sessions and auto-memory,
so ``/resume`` in each lists the sessions the other wrote. When either end of
such a link runs a release of its own (``claude-code-binary: profile``), the
two ends can run different releases, and a session a newer release wrote may
not resume in an older one. The installation summary and ``--dry-run`` of a
run at either end name the link and the Claude Code each end runs in one
ATTENTION line. Two ends on the machine binary get none, and neither does a
profile that links content from its source: it runs the source's release
file, so both ends always run one release. Every run goes through main() in
an isolated home; the profiles with a release of their own are installed
from a stub release already in place, with ``--skip-install``.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from tests.e2e.profile_release_support import INSTALL
from tests.e2e.profile_release_support import profile_config
from tests.e2e.profile_release_support import release_binary
from tests.e2e.profile_support import run_main
from tests.e2e.profile_support import write_config
from tests.e2e.release_channel_support import StubReleases

SKIP = ['--skip-install', *INSTALL]
ATTENTION = '[!] ATTENTION:'
MACHINE = "the machine's Claude Code binary"
OWN = 'its own Claude Code release'
_ANSI = re.compile(r'\x1b\[[0-9;]*m')
CAVEAT = (
    ': /resume in either lists the sessions of both, and a session a newer Claude Code release wrote may not '
    'resume in an older one'
)


@pytest.fixture
def configs(tmp_path: Path) -> Path:
    """A directory for the configurations of a test, outside the isolated home."""
    directory = tmp_path / 'configs'
    directory.mkdir()
    return directory


def _text(captured: tuple[str, str]) -> str:
    """Everything a run printed (capfd's out and err), without color codes or Windows line endings."""
    out, err = captured
    return _ANSI.sub('', out + err).replace('\r\n', '\n')


def _line(linker: str, linker_runs: str, source: str, source_runs: str) -> str:
    """The attention line for a projects link from ``source`` into ``linker``."""
    return (
        f'Shared session history: profile "{linker}" links projects from profile "{source}"; '
        f'"{linker}" runs {linker_runs}, "{source}" runs {source_runs}{CAVEAT}'
    )


def _install_own(claude_dir: Path, stub_releases: StubReleases, configs: Path, name: str, *args: str) -> Path:
    """Install the profile ``name`` on its own release 2.1.900 from a stub release; return its configuration."""
    stub_releases.write(release_binary(claude_dir, name), '2.1.900')
    cfg = write_config(configs, f'{name}.yaml', profile_config('2.1.900', name=name))
    assert run_main([str(cfg), *SKIP, *args]) == 0
    return cfg


@pytest.mark.usefixtures('e2e_isolated_home')
class TestSharedHistoryAttention:
    """Either end of a projects link that runs a release of its own makes both ends' runs name the link."""

    def test_machine_profile_sharing_the_history_of_a_profile_with_its_own_release(
        self, e2e_isolated_home: dict[str, Path], stub_releases: StubReleases, configs: Path,
        capfd: pytest.CaptureFixture[str],
    ) -> None:
        """The linking run names it before consent and in --dry-run, and so does the run of the profile linked from."""
        _install_own(e2e_isolated_home['claude_dir'], stub_releases, configs, 'own')
        hist = write_config(configs, 'hist.yaml', {'name': 'History', 'command-names': ['hist']})
        link = ['--link-dirs', 'projects', '--link-from', 'own']
        expected = _line('hist', MACHINE, 'own', OWN)
        capfd.readouterr()

        assert run_main([str(hist), *link, '--skip-install', '--dry-run']) == 0

        printed = _text(capfd.readouterr())
        assert ATTENTION in printed
        assert expected in printed

        assert run_main([str(hist), *link, *SKIP]) == 0
        assert expected in _text(capfd.readouterr())

        assert run_main(['--profile', 'own', '--skip-install', '--dry-run']) == 0

        assert expected in _text(capfd.readouterr())

    def test_profile_with_its_own_release_sharing_the_history_of_the_base_profile(
        self, e2e_isolated_home: dict[str, Path], stub_releases: StubReleases, configs: Path,
        capfd: pytest.CaptureFixture[str],
    ) -> None:
        """The base profile, the default source of a projects link, is named on the machine binary at both ends."""
        base = write_config(configs, 'base.yaml', {'name': 'Base'})
        assert run_main([str(base), *SKIP]) == 0
        _install_own(e2e_isolated_home['claude_dir'], stub_releases, configs, 'own', '--link-dirs', 'projects')
        expected = _line('own', OWN, 'base', MACHINE)
        assert expected in _text(capfd.readouterr())

        assert run_main(['--profile', 'base', '--skip-install', '--dry-run']) == 0

        assert expected in _text(capfd.readouterr())

    def test_two_profiles_on_the_machine_binary_get_no_line(
        self, configs: Path, capfd: pytest.CaptureFixture[str],
    ) -> None:
        """Profiles that both run the machine binary run one release, so sharing their history needs no warning."""
        source = write_config(configs, 'm2.yaml', {'name': 'Machine Two', 'command-names': ['m2']})
        assert run_main([str(source), *SKIP]) == 0
        linker = write_config(configs, 'm1.yaml', {'name': 'Machine One', 'command-names': ['m1']})
        assert run_main([str(linker), '--link-dirs', 'projects', '--link-from', 'm2', *SKIP]) == 0
        assert run_main(['--profile', 'm2', '--skip-install', '--dry-run']) == 0

        printed = _text(capfd.readouterr())
        assert 'Shared session history' not in printed
        assert ATTENTION not in printed

    def test_profile_linking_every_entry_from_a_source_with_its_own_release_gets_no_line(
        self, e2e_isolated_home: dict[str, Path], stub_releases: StubReleases, configs: Path,
        capfd: pytest.CaptureFixture[str],
    ) -> None:
        """A dependent runs its source's release file, so neither end's run names the pair; a projects link still is."""
        cfg = _install_own(e2e_isolated_home['claude_dir'], stub_releases, configs, 'src')
        hist = write_config(configs, 'hist.yaml', {'name': 'History', 'command-names': ['hist']})
        assert run_main([str(hist), '--link-dirs', 'projects', '--link-from', 'src', *SKIP]) == 0
        capfd.readouterr()

        assert run_main([str(cfg), '--command-names', 'dep', '--link-dirs', 'all', '--link-from', 'src', *SKIP]) == 0

        printed = _text(capfd.readouterr())
        assert 'Links (from profile "src"):' in printed
        assert 'Shared session history' not in printed

        assert run_main(['--profile', 'src', '--skip-install', '--dry-run']) == 0

        history = [line.strip() for line in _text(capfd.readouterr()).splitlines() if 'Shared session history' in line]
        assert history == [f'[!] {_line("hist", MACHINE, "src", OWN)}'], history
