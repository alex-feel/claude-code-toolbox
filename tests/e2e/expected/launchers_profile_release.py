"""Default-layout renderings of launch.sh for a profile that runs its own Claude Code release.

The profile is ``golden-cmd`` in ``~/.claude/golden-cmd`` with its release at
``~/.claude/golden-cmd/bin/claude`` (``claude.exe`` on Windows). Its launch.sh
is the default rendering of the same variant (``DEFAULT_RENDERINGS``) with
PROFILE_RELEASE_BLOCKS in place of MACHINE_BINARY_BLOCK: the release's path,
the check that the file is there, its directory first on PATH (and on
ORIGINAL_PATH on Windows) and the exported update controls.
"""

from tests.e2e.expected.launchers import DEFAULT_RENDERINGS

# The block every launch.sh of a profile that runs the machine's Claude Code
# carries right after the env loader.
MACHINE_BINARY_BLOCK = '''# Start Claude Code from PATH
CLAUDE_BIN=claude

'''

# The block in its place for a profile that runs its own release, per
# platform prefix of the DEFAULT_RENDERINGS keys.
PROFILE_RELEASE_BLOCKS: dict[str, str] = {
    'unix': r'''# This profile runs its own Claude Code release: start it by its path, put
# its directory first on PATH for every claude the session starts, and switch
# off Claude Code's updates and its IDE extension install.
CLAUDE_BIN="$HOME/.claude/golden-cmd/bin/claude"
if [ ! -x "$CLAUDE_BIN" ]; then
  echo "Claude Code for profile golden-cmd is missing; run the setup with --profile golden-cmd" >&2
  exit 1
fi
export PATH="$HOME/.claude/golden-cmd/bin:$PATH"
export DISABLE_AUTOUPDATER=1 DISABLE_UPDATES=1 CLAUDE_CODE_IDE_SKIP_AUTO_INSTALL=1

''',
    'windows': r'''# This profile runs its own Claude Code release: start it by its path, put
# its directory first on PATH for every claude the session starts, and switch
# off Claude Code's updates and its IDE extension install.
CLAUDE_BIN="$HOME/.claude/golden-cmd/bin/claude.exe"
if [ ! -f "$CLAUDE_BIN" ]; then
  echo "Claude Code for profile golden-cmd is missing; run the setup with --profile golden-cmd" >&2
  exit 1
fi
# A login shell, such as the one the session's Bash tool starts, rebuilds PATH
# from ORIGINAL_PATH, so the directory goes first in both, spelled for PATH.
CLAUDE_BIN_DIR="$(cygpath -u "$HOME/.claude/golden-cmd/bin" 2>/dev/null || echo "$HOME/.claude/golden-cmd/bin")"
export PATH="$CLAUDE_BIN_DIR:$PATH"
if [ -n "${ORIGINAL_PATH:-}" ]; then
  export ORIGINAL_PATH="$CLAUDE_BIN_DIR:$ORIGINAL_PATH"
fi
export DISABLE_AUTOUPDATER=1 DISABLE_UPDATES=1 CLAUDE_CODE_IDE_SKIP_AUTO_INSTALL=1

''',
}


def profile_release_rendering(key: str) -> str:
    """Return the launch.sh text of a profile that runs its own release.

    Args:
        key: A ``<platform>/launch.sh/<variant>`` key of DEFAULT_RENDERINGS.

    Returns:
        The default rendering of that variant with the machine-binary block
        replaced by the profile-release block of its platform.
    """
    default = DEFAULT_RENDERINGS[key]
    assert default.count(MACHINE_BINARY_BLOCK) == 1, f'{key} lacks the machine-binary block'
    return default.replace(MACHINE_BINARY_BLOCK, PROFILE_RELEASE_BLOCKS[key.split('/', 1)[0]])
