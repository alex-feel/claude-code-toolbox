"""Unit tests for the block launch.sh runs to start a profile's own Claude Code release.

Every launch.sh names the Claude Code it starts in CLAUDE_BIN, right after
the env loader: claude from PATH for a profile that runs the machine's
binary, or the release file of a profile that runs its own. For an own
release the block also stops with the remedy when the file is missing, puts
the file's directory first on PATH (on Windows also on ORIGINAL_PATH) and
exports the update controls. The block is run under bash here, with the
file's path spelled below the home and outside it, through directory names
holding spaces, dollar signs and backquotes.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

from scripts import setup_environment
from scripts.setup_environment import AUTO_UPDATE_ENV_CONTROLS
from scripts.setup_environment import IDE_SKIP_AUTO_INSTALL_KEY
from scripts.setup_environment import ProfileBinary
from scripts.setup_environment import _claude_binary_block
from tests.e2e.shells import find_bash

OWNER = 'own-cmd'
CONTROL_NAMES = (*(name for name, _ in AUTO_UPDATE_ENV_CONTROLS), IDE_SKIP_AUTO_INSTALL_KEY)

# Profile directories as (id, anchor, parts below it), anchored in the home
# or beside it, each holding a character the bash spelling must escape.
LAYOUTS = [
    pytest.param('home', ('.claude', OWNER), id='default-layout'),
    pytest.param('home', ('my profiles', 'co$t `x`', OWNER), id='below-home-escaped'),
    pytest.param('outside', ('elsewhere', OWNER), id='outside-home'),
    pytest.param('outside', ('My Profiles (w)', 'co$t `x`', OWNER), id='outside-home-escaped'),
]


# The blocks each host runs: the Windows block under Git Bash on Windows and
# under bash elsewhere; the Linux and macOS block where it is used.
BLOCK_PLATFORMS = [
    pytest.param(True, id='windows'),
    pytest.param(
        False, id='unix',
        marks=pytest.mark.skipif(sys.platform == 'win32', reason='the Linux and macOS block runs under their bash'),
    ),
]


@pytest.fixture
def bash() -> str:
    """Return the bash generated launchers run under, or skip."""
    found = find_bash()
    if found is None:
        pytest.skip('bash unavailable')
    return found


def _release(tmp_path: Path, anchor: str, parts: tuple[str, ...], *, windows: bool) -> tuple[Path, Path]:
    """Create a home and a release file in a profile directory below it or beside it.

    Returns:
        The home directory and the release file.
    """
    home = tmp_path / 'home'
    home.mkdir()
    base = home if anchor == 'home' else tmp_path
    binary = base.joinpath(*parts, 'bin', 'claude.exe' if windows else 'claude')
    binary.parent.mkdir(parents=True)
    binary.write_text('#!/bin/sh\necho release-ran\n', encoding='utf-8', newline='\n')
    binary.chmod(0o755)
    return home, binary


def _run_block(
    bash: str, block: str, home: Path, *, extra_env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    """Run the block under bash with HOME set, then print what it left for the launcher.

    Returns:
        The completed bash, whose output is CLAUDE_BIN, the first PATH entry,
        the value of each update control and ORIGINAL_PATH, one per line.
    """
    env = {key: value for key, value in os.environ.items() if key.upper() not in {*CONTROL_NAMES, 'ORIGINAL_PATH'}}
    env['HOME'] = str(home)
    env.update(extra_env or {})
    controls = ' '.join(f'"${{{name}-unset}}"' for name in CONTROL_NAMES)
    script = (
        'set -euo pipefail\n'
        + block
        + 'printf "%s\\n" "$CLAUDE_BIN" "${PATH%%:*}" ' + controls + ' "${ORIGINAL_PATH-unset}"\n'
    )
    return subprocess.run(
        [bash, '-c', script, 'launch.sh'], capture_output=True, text=True, encoding='utf-8', check=False,
        timeout=60, env=env,
    )


def _block(binary: Path, home: Path, *, windows: bool) -> str:
    with patch.object(setup_environment, 'get_real_user_home', return_value=home):
        return _claude_binary_block(ProfileBinary(path=binary, owner=OWNER), windows=windows)


def _same(bash: str, first: str, second: Path) -> bool:
    """Return whether bash finds both spellings name one file or directory."""
    completed = subprocess.run(
        [bash, '-c', '[ "$1" -ef "$2" ]', 'same', first, second.as_posix()], check=False, timeout=60,
    )
    return completed.returncode == 0


class TestOwnReleaseBlockUnderBash:
    """The block finds the release at its spelled path, puts its directory first on PATH and sets the controls."""

    @pytest.mark.parametrize('windows', BLOCK_PLATFORMS)
    @pytest.mark.parametrize(('anchor', 'parts'), LAYOUTS)
    def test_block_names_the_release_and_its_directory(
        self, bash: str, tmp_path: Path, windows: bool, anchor: str, parts: tuple[str, ...],
    ) -> None:
        home, binary = _release(tmp_path, anchor, parts, windows=windows)

        completed = _run_block(bash, _block(binary, home, windows=windows), home)

        assert completed.returncode == 0, completed.stderr
        claude_bin, first_path, *controls, original_path = completed.stdout.splitlines()
        assert _same(bash, claude_bin, binary), claude_bin
        assert _same(bash, first_path, binary.parent), first_path
        assert controls == ['1'] * len(CONTROL_NAMES)
        assert original_path == 'unset'

    @pytest.mark.parametrize(('anchor', 'parts'), LAYOUTS)
    def test_windows_block_puts_the_directory_first_on_an_inherited_original_path(
        self, bash: str, tmp_path: Path, anchor: str, parts: tuple[str, ...],
    ) -> None:
        home, binary = _release(tmp_path, anchor, parts, windows=True)

        completed = _run_block(bash, _block(binary, home, windows=True), home, extra_env={'ORIGINAL_PATH': '/usr/bin:/bin'})

        assert completed.returncode == 0, completed.stderr
        original_path = completed.stdout.splitlines()[-1]
        first, _, rest = original_path.partition(':')
        assert _same(bash, first, binary.parent), original_path
        assert rest == '/usr/bin:/bin', original_path

    def test_unix_block_leaves_original_path_alone(self, bash: str, tmp_path: Path) -> None:
        home, binary = _release(tmp_path, 'home', ('.claude', OWNER), windows=False)

        completed = _run_block(bash, _block(binary, home, windows=False), home, extra_env={'ORIGINAL_PATH': '/usr/bin'})

        assert completed.returncode == 0, completed.stderr
        assert completed.stdout.splitlines()[-1] == '/usr/bin'

    @pytest.mark.parametrize('windows', BLOCK_PLATFORMS)
    @pytest.mark.parametrize(('anchor', 'parts'), LAYOUTS)
    def test_missing_release_stops_with_the_remedy(
        self, bash: str, tmp_path: Path, windows: bool, anchor: str, parts: tuple[str, ...],
    ) -> None:
        home, binary = _release(tmp_path, anchor, parts, windows=windows)
        block = _block(binary, home, windows=windows)
        binary.unlink()

        completed = _run_block(bash, block, home)

        assert completed.returncode == 1, completed
        assert completed.stderr == (
            f'Claude Code for profile {OWNER} is missing; run the setup with --profile {OWNER}\n'
        )
        assert completed.stdout == ''


class TestBlockText:
    """What each block holds and leaves out."""

    @pytest.mark.parametrize('windows', [True, False], ids=['windows', 'unix'])
    def test_machine_binary_block_names_claude_from_path_and_sets_controls_only_from_the_record(
        self, windows: bool,
    ) -> None:
        block = _claude_binary_block(None, windows=windows)

        assert block.splitlines().count('CLAUDE_BIN=claude') == 1
        assert block.count('CLAUDE_BIN=') == 1
        assert block.endswith('\n\n')
        assert ('ORIGINAL_PATH' in block) is windows
        assert ('cygpath' in block) is windows
        for name in CONTROL_NAMES:
            record = f'{setup_environment.CALLER_CONTROL_PREFIX}{name}'
            setting = [line.strip() for line in block.splitlines() if name in line.replace(record, '')]
            assert setting == [f'+*) export {name}="${{{record}#+}}" ;;', f'-) unset {name} ;;']
            assert f'unset {record}' in block.splitlines()

    @pytest.mark.parametrize('windows', [True, False], ids=['windows', 'unix'])
    def test_own_release_block_exports_every_update_control_and_nothing_for_plugins(
        self, tmp_path: Path, windows: bool,
    ) -> None:
        home, binary = _release(tmp_path, 'home', ('.claude', OWNER), windows=windows)

        block = _block(binary, home, windows=windows)

        exports = [line for line in block.splitlines() if line.startswith('export ') and '=1' in line]
        assert exports == [f'export {" ".join(f"{name}=1" for name in CONTROL_NAMES)}']
        assert 'FORCE_AUTOUPDATE_PLUGINS' not in block
        assert block.count('CLAUDE_BIN=') == 1
        assert ('ORIGINAL_PATH' in block) is windows
        assert ('cygpath' in block) is windows
        assert block.count('[ ! -f "$CLAUDE_BIN" ]' if windows else '[ ! -x "$CLAUDE_BIN" ]') == 1
