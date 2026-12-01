"""Unit tests for the launch.sh blocks that keep a profile's own release off the PATH of a machine-binary profile.

The block of a profile that runs its own release puts the release's
directory first on PATH and appends it to PROFILE_RELEASE_DIRS_VARIABLE. The
block of a profile that runs the machine's binary removes one PATH entry
(and, on Windows, one ORIGINAL_PATH entry) per listed directory, so a
directory a user put there as well stays once, and then unsets the list. On
Windows both blocks read a list a native process handed on, in the spelling
Git Bash converted it to (``C:/a`` or ``C:\\a;C:\\b``). Each block runs here
under bash with ``set -euo pipefail`` and a PATH set inside the script.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

from scripts import setup_environment
from scripts.setup_environment import PROFILE_RELEASE_DIRS_VARIABLE
from scripts.setup_environment import ProfileBinary
from scripts.setup_environment import _claude_binary_block
from tests.e2e.shells import find_bash

UNSET = '<unset>'
TAIL = '/usr/bin:/bin'

# The blocks each host runs: the Windows block under Git Bash on Windows and
# under bash elsewhere, where cygpath is missing and the list is read as it
# is; the Linux and macOS block where it is used.
BLOCK_PLATFORMS = [
    pytest.param(True, id='windows'),
    pytest.param(
        False, id='unix',
        marks=pytest.mark.skipif(sys.platform == 'win32', reason='the Linux and macOS block runs under their bash'),
    ),
]
WINDOWS_HOST = pytest.mark.skipif(sys.platform != 'win32', reason='cygpath converts the list only under Git Bash')


@pytest.fixture
def bash() -> str:
    """Return the bash generated launchers run under, or skip."""
    found = find_bash()
    if found is None:
        pytest.skip('bash unavailable')
    return found


def _run(
    bash: str, block: str, *, path: str, release_dirs: str | None = None, original_path: str | None = None,
) -> tuple[str, str, str]:
    """Run a block with PATH, the list and ORIGINAL_PATH set inside the script; return what it left of each.

    The values reach bash in variables of their own, which Git Bash neither
    converts nor expands, and the script assigns them before the block.

    Returns:
        PATH, ORIGINAL_PATH and the list after the block, UNSET for an unset
        variable.
    """
    env = {
        key: value for key, value in os.environ.items()
        if key.upper() not in {PROFILE_RELEASE_DIRS_VARIABLE, 'ORIGINAL_PATH'}
    }
    env['TEST_PATH'] = path
    script = ['set -euo pipefail', 'PATH="$TEST_PATH"']
    if release_dirs is not None:
        env['TEST_RELEASE_DIRS'] = release_dirs
        script.append(f'export {PROFILE_RELEASE_DIRS_VARIABLE}="$TEST_RELEASE_DIRS"')
    if original_path is not None:
        env['TEST_ORIGINAL_PATH'] = original_path
        script.append('export ORIGINAL_PATH="$TEST_ORIGINAL_PATH"')
    script.extend([
        block,
        f'printf "%s\\n" "$PATH" "${{ORIGINAL_PATH-{UNSET}}}" "${{{PROFILE_RELEASE_DIRS_VARIABLE}-{UNSET}}}"',
    ])
    completed = subprocess.run(
        [bash, '-c', '\n'.join(script)], capture_output=True, text=True, encoding='utf-8', check=False,
        timeout=60, env=env,
    )
    assert completed.returncode == 0, completed.stderr
    found_path, found_original, found_list = completed.stdout.split('\n')[:3]
    return found_path, found_original, found_list


def _machine(windows: bool) -> str:
    return _claude_binary_block(None, windows=windows)


class TestMachineBinaryBlock:
    """The machine-binary block drops the listed directories once each and forgets the list."""

    @pytest.mark.parametrize('windows', BLOCK_PLATFORMS)
    def test_without_a_list_path_stays_as_it_was(self, bash: str, windows: bool) -> None:
        path = f'/r/own/bin:/m/bin::{TAIL}'

        assert _run(bash, _machine(windows), path=path) == (path, UNSET, UNSET)

    @pytest.mark.parametrize('windows', BLOCK_PLATFORMS)
    def test_listed_directory_leaves_path_and_the_list_goes(self, bash: str, windows: bool) -> None:
        found = _run(bash, _machine(windows), path=f'/r/own/bin:/m/bin:{TAIL}', release_dirs='/r/own/bin')

        assert found == (f'/m/bin:{TAIL}', UNSET, UNSET)

    @pytest.mark.parametrize('windows', BLOCK_PLATFORMS)
    def test_every_listed_directory_leaves_path(self, bash: str, windows: bool) -> None:
        found = _run(
            bash, _machine(windows), path=f'/r/two/bin:/r/own/bin:/m/bin:{TAIL}', release_dirs='/r/own/bin:/r/two/bin',
        )

        assert found[0] == f'/m/bin:{TAIL}'

    @pytest.mark.parametrize('windows', BLOCK_PLATFORMS)
    def test_users_own_entry_of_a_listed_directory_stays_once(self, bash: str, windows: bool) -> None:
        found = _run(bash, _machine(windows), path=f'/r/own/bin:/m/bin:/r/own/bin:{TAIL}', release_dirs='/r/own/bin')

        assert found[0] == f'/m/bin:/r/own/bin:{TAIL}'

    @pytest.mark.parametrize('windows', BLOCK_PLATFORMS)
    def test_directory_listed_twice_leaves_twice(self, bash: str, windows: bool) -> None:
        """A profile started from its own session puts its directory on PATH twice and lists it twice."""
        found = _run(
            bash, _machine(windows), path=f'/r/own/bin:/r/own/bin:/m/bin:{TAIL}', release_dirs='/r/own/bin:/r/own/bin',
        )

        assert found[0] == f'/m/bin:{TAIL}'

    @pytest.mark.parametrize('windows', BLOCK_PLATFORMS)
    @pytest.mark.parametrize(
        ('path', 'expected'),
        [
            (f':/r/own/bin:/m/bin:{TAIL}', f':/m/bin:{TAIL}'),
            (f'/r/own/bin::/m/bin:{TAIL}', f':/m/bin:{TAIL}'),
            (f'/m/bin:{TAIL}:/r/own/bin:', f'/m/bin:{TAIL}:'),
        ],
        ids=['leading-empty', 'inner-empty', 'trailing-empty'],
    )
    def test_empty_entries_survive(self, bash: str, windows: bool, path: str, expected: str) -> None:
        """An empty entry names the working directory; dropping a listed directory keeps it."""
        assert _run(bash, _machine(windows), path=path, release_dirs='/r/own/bin')[0] == expected

    @pytest.mark.parametrize('windows', BLOCK_PLATFORMS)
    def test_listed_name_matches_only_itself(self, bash: str, windows: bool) -> None:
        """Characters a shell pattern treats specially are matched literally, and a longer name is another entry."""
        path = f'/r/a/bin:/r/own/binx:/r/*/bin:/r/[o]wn/bin:{TAIL}'

        assert _run(bash, _machine(windows), path=path, release_dirs='/r/*/bin:/r/[o]wn/bin:/r/own/bin')[0] == (
            f'/r/a/bin:/r/own/binx:{TAIL}'
        )

    def test_windows_block_drops_one_original_path_entry_per_listed_directory(self, bash: str) -> None:
        found = _run(
            bash, _machine(True), path=f'/r/own/bin:/m/bin:{TAIL}', release_dirs='/r/own/bin',
            original_path='/r/own/bin:/m/bin:/r/own/bin',
        )

        assert found == (f'/m/bin:{TAIL}', '/m/bin:/r/own/bin', UNSET)

    @pytest.mark.skipif(sys.platform == 'win32', reason='the Linux and macOS block runs under their bash')
    def test_unix_block_leaves_original_path_alone(self, bash: str) -> None:
        found = _run(bash, _machine(False), path=f'/r/own/bin:{TAIL}', release_dirs='/r/own/bin', original_path='/r/own/bin')

        assert found == (TAIL, '/r/own/bin', UNSET)

    @WINDOWS_HOST
    @pytest.mark.parametrize(
        'listed', ['C:/r/own/bin', 'C:\\r\\own\\bin;C:\\r\\two words\\bin'], ids=['one-converted', 'two-converted'],
    )
    def test_windows_block_reads_the_list_a_native_process_handed_on(self, bash: str, listed: str) -> None:
        path = f'/c/r/two words/bin:/c/r/own/bin:/m/bin:{TAIL}'

        assert _run(bash, _machine(True), path=path, release_dirs=listed)[0] == (
            f'/m/bin:{TAIL}' if ';' in listed else f'/c/r/two words/bin:/m/bin:{TAIL}'
        )


class TestOwnReleaseBlockList:
    """The own-release block appends its release's directory to the list a machine-binary launcher reads."""

    @staticmethod
    def _block(tmp_path: Path, *, windows: bool) -> tuple[str, Path]:
        home = tmp_path / 'home'
        binary = home / '.claude' / 'own' / 'bin' / ('claude.exe' if windows else 'claude')
        binary.parent.mkdir(parents=True)
        binary.write_text('#!/bin/sh\n', encoding='utf-8', newline='\n')
        binary.chmod(0o755)
        with patch.object(setup_environment, 'get_real_user_home', return_value=home):
            block = _claude_binary_block(ProfileBinary(path=binary, owner='own'), windows=windows)
        return f'HOME="{home.as_posix()}"\n{block}', binary.parent

    @pytest.mark.parametrize('windows', BLOCK_PLATFORMS)
    def test_first_release_starts_the_list(self, bash: str, tmp_path: Path, windows: bool) -> None:
        block, directory = self._block(tmp_path, windows=windows)

        found_path, _, found_list = _run(bash, block, path=TAIL)

        assert found_list == found_path.split(':')[0]
        assert _same(bash, found_list, directory)

    @pytest.mark.parametrize('windows', BLOCK_PLATFORMS)
    def test_nested_release_appends_to_the_list(self, bash: str, tmp_path: Path, windows: bool) -> None:
        block, _ = self._block(tmp_path, windows=windows)

        found_path, _, found_list = _run(bash, block, path=f'/r/outer/bin:{TAIL}', release_dirs='/r/outer/bin')

        assert found_list == f'/r/outer/bin:{found_path.split(":")[0]}'

    @WINDOWS_HOST
    def test_windows_block_converts_a_list_a_native_process_handed_on(self, bash: str, tmp_path: Path) -> None:
        block, _ = self._block(tmp_path, windows=True)

        found_path, _, found_list = _run(bash, block, path=TAIL, release_dirs='C:\\r\\a\\bin;C:\\r\\b c\\bin')

        assert found_list == f'/c/r/a/bin:/c/r/b c/bin:{found_path.split(":")[0]}'


CONTROLS = tuple(name for name, _ in setup_environment.PROFILE_RELEASE_CONTROLS)
RECORDS = tuple(f'CLAUDE_CODE_TOOLBOX_CALLER_{name}' for name in CONTROLS)


def _run_controls(bash: str, blocks: list[str], caller: dict[str, str]) -> dict[str, str]:
    """Run blocks in order from a caller holding the given update controls; return each control and record after them.

    Returns:
        Every update control and every record variable, UNSET for an unset
        one.
    """
    env = {
        key: value for key, value in os.environ.items()
        if key.upper() not in {PROFILE_RELEASE_DIRS_VARIABLE, 'ORIGINAL_PATH', *CONTROLS, *RECORDS}
    }
    env.update(caller)
    names = [*CONTROLS, *RECORDS]
    script = [
        'set -euo pipefail', f'PATH="/m/bin:{TAIL}"', *blocks,
        'printf "%s\\n" ' + ' '.join(f'"${{{name}-{UNSET}}}"' for name in names),
    ]
    completed = subprocess.run(
        [bash, '-c', '\n'.join(script)], capture_output=True, text=True, encoding='utf-8', check=False,
        timeout=60, env=env,
    )
    assert completed.returncode == 0, completed.stderr
    return dict(zip(names, completed.stdout.split('\n')[: len(names)], strict=True))


class TestCallerUpdateControls:
    """The outermost own-release block records the caller's update controls, and the machine-binary block restores them."""

    @pytest.mark.parametrize('windows', BLOCK_PLATFORMS)
    def test_machine_block_restores_the_callers_values(self, bash: str, tmp_path: Path, windows: bool) -> None:
        """A set value comes back as it was, an empty one stays set, an unset one is unset again, and the record goes."""
        own, _ = TestOwnReleaseBlockList._block(tmp_path, windows=windows)
        caller = {'DISABLE_UPDATES': 'true', 'CLAUDE_CODE_IDE_SKIP_AUTO_INSTALL': ''}

        found = _run_controls(bash, [own, _machine(windows)], caller)

        assert found == {
            'DISABLE_AUTOUPDATER': UNSET, 'DISABLE_UPDATES': 'true', 'CLAUDE_CODE_IDE_SKIP_AUTO_INSTALL': '',
            **dict.fromkeys(RECORDS, UNSET),
        }

    @pytest.mark.parametrize('windows', BLOCK_PLATFORMS)
    def test_nested_own_block_keeps_the_outermost_record(self, bash: str, tmp_path: Path, windows: bool) -> None:
        own, _ = TestOwnReleaseBlockList._block(tmp_path, windows=windows)

        inside = _run_controls(bash, [own, own], {})
        restored = _run_controls(bash, [own, own, _machine(windows)], {})

        assert inside == {**dict.fromkeys(CONTROLS, '1'), **dict.fromkeys(RECORDS, '-')}
        assert restored == dict.fromkeys([*CONTROLS, *RECORDS], UNSET)

    @pytest.mark.parametrize('windows', BLOCK_PLATFORMS)
    def test_machine_block_without_a_record_keeps_the_controls(self, bash: str, windows: bool) -> None:
        """Started from a terminal, the block leaves a control a machine pin set in the OS environment alone."""
        found = _run_controls(bash, [_machine(windows)], {'DISABLE_UPDATES': '1'})

        assert found == {
            'DISABLE_AUTOUPDATER': UNSET, 'DISABLE_UPDATES': '1', 'CLAUDE_CODE_IDE_SKIP_AUTO_INSTALL': UNSET,
            **dict.fromkeys(RECORDS, UNSET),
        }


# The bash a Mac starts for a launch.sh's ``#!/usr/bin/env bash`` when no
# newer bash comes first on PATH: version 3.2 there.
SYSTEM_BASH = Path('/bin/bash')


@pytest.mark.skipif(
    sys.platform == 'win32' or not SYSTEM_BASH.is_file(), reason='the Linux and macOS blocks run under /bin/bash there',
)
class TestUnixBlocksUnderTheSystemBash:
    """The Unix blocks behave the same under the system bash, whatever bash the suite found first on PATH."""

    def test_machine_block_drops_each_listed_directory_once(self) -> None:
        path = f':/r/two/bin:/r/own/bin:/r/*/bin:/m/bin:/r/own/bin:{TAIL}'

        found = _run(str(SYSTEM_BASH), _machine(False), path=path, release_dirs='/r/own/bin:/r/two/bin')

        assert found == (f':/r/*/bin:/m/bin:/r/own/bin:{TAIL}', UNSET, UNSET)

    def test_own_block_appends_to_the_list(self, tmp_path: Path) -> None:
        block, _ = TestOwnReleaseBlockList._block(tmp_path, windows=False)

        found_path, _, found_list = _run(
            str(SYSTEM_BASH), block, path=f'/r/outer/bin:{TAIL}', release_dirs='/r/outer/bin',
        )

        assert found_list == f'/r/outer/bin:{found_path.split(":")[0]}'

    def test_machine_block_restores_what_the_own_block_recorded(self, tmp_path: Path) -> None:
        own, _ = TestOwnReleaseBlockList._block(tmp_path, windows=False)

        found = _run_controls(str(SYSTEM_BASH), [own, own, _machine(False)], {'DISABLE_UPDATES': '1'})

        assert found == {
            'DISABLE_AUTOUPDATER': UNSET, 'DISABLE_UPDATES': '1', 'CLAUDE_CODE_IDE_SKIP_AUTO_INSTALL': UNSET,
            **dict.fromkeys(RECORDS, UNSET),
        }


def _same(bash: str, first: str, second: Path) -> bool:
    """Return whether bash finds both spellings name one directory."""
    completed = subprocess.run(
        [bash, '-c', '[ "$1" -ef "$2" ]', 'same', first, second.as_posix()], check=False, timeout=60,
    )
    return completed.returncode == 0
