"""Default-layout renderings of launch.sh for a profile that runs its own Claude Code release.

The profile is ``golden-cmd`` in ``~/.claude/golden-cmd`` with its release at
``~/.claude/golden-cmd/bin/claude`` (``claude.exe`` on Windows). Its launch.sh
is the default rendering of the same variant (``DEFAULT_RENDERINGS``) with
PROFILE_RELEASE_BLOCKS in place of MACHINE_BINARY_BLOCKS: the release's path,
the check that the file is there, its directory first on PATH (and on
ORIGINAL_PATH on Windows), the record of the caller's update controls and
the exported update controls.
"""

from tests.e2e.expected.launchers import DEFAULT_RENDERINGS

# The block every launch.sh of a profile that runs the machine's Claude Code
# carries right after the env loader, per platform prefix of the
# DEFAULT_RENDERINGS keys.
MACHINE_BINARY_BLOCKS: dict[str, str] = {
    'unix': r'''# Start Claude Code from PATH: the machine's binary. Started from the session of
# a profile that runs its own release, leave out of PATH each directory that
# launcher put first on it and listed in CLAUDE_CODE_TOOLBOX_PROFILE_RELEASE_DIRS,
# so this session finds the machine's binary too; an entry you put there stays.
CLAUDE_BIN=claude
if [ -n "${CLAUDE_CODE_TOOLBOX_PROFILE_RELEASE_DIRS:-}" ]; then
  RELEASE_DIRS="$CLAUDE_CODE_TOOLBOX_PROFILE_RELEASE_DIRS:"
  while [ -n "$RELEASE_DIRS" ]; do
    RELEASE_DIR="${RELEASE_DIRS%%:*}"
    RELEASE_DIRS="${RELEASE_DIRS#*:}"
    if [ -n "$RELEASE_DIR" ]; then
      KEPT_PATH=":$PATH:"
      KEPT_PATH=${KEPT_PATH/":$RELEASE_DIR:"/:}
      KEPT_PATH="${KEPT_PATH#:}"
      export PATH="${KEPT_PATH%:}"
    fi
  done
  unset CLAUDE_CODE_TOOLBOX_PROFILE_RELEASE_DIRS
fi
# Give the update controls back the values they had for the terminal that
# started the outermost of those sessions, which its launcher recorded.
case "${CLAUDE_CODE_TOOLBOX_CALLER_DISABLE_AUTOUPDATER-}" in
  +*) export DISABLE_AUTOUPDATER="${CLAUDE_CODE_TOOLBOX_CALLER_DISABLE_AUTOUPDATER#+}" ;;
  -) unset DISABLE_AUTOUPDATER ;;
esac
unset CLAUDE_CODE_TOOLBOX_CALLER_DISABLE_AUTOUPDATER
case "${CLAUDE_CODE_TOOLBOX_CALLER_DISABLE_UPDATES-}" in
  +*) export DISABLE_UPDATES="${CLAUDE_CODE_TOOLBOX_CALLER_DISABLE_UPDATES#+}" ;;
  -) unset DISABLE_UPDATES ;;
esac
unset CLAUDE_CODE_TOOLBOX_CALLER_DISABLE_UPDATES
case "${CLAUDE_CODE_TOOLBOX_CALLER_CLAUDE_CODE_IDE_SKIP_AUTO_INSTALL-}" in
  +*) export CLAUDE_CODE_IDE_SKIP_AUTO_INSTALL="${CLAUDE_CODE_TOOLBOX_CALLER_CLAUDE_CODE_IDE_SKIP_AUTO_INSTALL#+}" ;;
  -) unset CLAUDE_CODE_IDE_SKIP_AUTO_INSTALL ;;
esac
unset CLAUDE_CODE_TOOLBOX_CALLER_CLAUDE_CODE_IDE_SKIP_AUTO_INSTALL

''',
    'windows': r'''# Start Claude Code from PATH: the machine's binary. Started from the session of
# a profile that runs its own release, leave out of PATH each directory that
# launcher put first on it and listed in CLAUDE_CODE_TOOLBOX_PROFILE_RELEASE_DIRS,
# so this session finds the machine's binary too; an entry you put there stays.
CLAUDE_BIN=claude
if [ -n "${CLAUDE_CODE_TOOLBOX_PROFILE_RELEASE_DIRS:-}" ]; then
  RELEASE_DIRS="$(cygpath -u -p "$CLAUDE_CODE_TOOLBOX_PROFILE_RELEASE_DIRS" 2>/dev/null ||
    printf '%s' "$CLAUDE_CODE_TOOLBOX_PROFILE_RELEASE_DIRS"):"
  while [ -n "$RELEASE_DIRS" ]; do
    RELEASE_DIR="${RELEASE_DIRS%%:*}"
    RELEASE_DIRS="${RELEASE_DIRS#*:}"
    if [ -n "$RELEASE_DIR" ]; then
      KEPT_PATH=":$PATH:"
      KEPT_PATH=${KEPT_PATH/":$RELEASE_DIR:"/:}
      KEPT_PATH="${KEPT_PATH#:}"
      export PATH="${KEPT_PATH%:}"
      if [ -n "${ORIGINAL_PATH:-}" ]; then
        KEPT_PATH=":$ORIGINAL_PATH:"
        KEPT_PATH=${KEPT_PATH/":$RELEASE_DIR:"/:}
        KEPT_PATH="${KEPT_PATH#:}"
        export ORIGINAL_PATH="${KEPT_PATH%:}"
      fi
    fi
  done
  unset CLAUDE_CODE_TOOLBOX_PROFILE_RELEASE_DIRS
fi
# Give the update controls back the values they had for the terminal that
# started the outermost of those sessions, which its launcher recorded.
case "${CLAUDE_CODE_TOOLBOX_CALLER_DISABLE_AUTOUPDATER-}" in
  +*) export DISABLE_AUTOUPDATER="${CLAUDE_CODE_TOOLBOX_CALLER_DISABLE_AUTOUPDATER#+}" ;;
  -) unset DISABLE_AUTOUPDATER ;;
esac
unset CLAUDE_CODE_TOOLBOX_CALLER_DISABLE_AUTOUPDATER
case "${CLAUDE_CODE_TOOLBOX_CALLER_DISABLE_UPDATES-}" in
  +*) export DISABLE_UPDATES="${CLAUDE_CODE_TOOLBOX_CALLER_DISABLE_UPDATES#+}" ;;
  -) unset DISABLE_UPDATES ;;
esac
unset CLAUDE_CODE_TOOLBOX_CALLER_DISABLE_UPDATES
case "${CLAUDE_CODE_TOOLBOX_CALLER_CLAUDE_CODE_IDE_SKIP_AUTO_INSTALL-}" in
  +*) export CLAUDE_CODE_IDE_SKIP_AUTO_INSTALL="${CLAUDE_CODE_TOOLBOX_CALLER_CLAUDE_CODE_IDE_SKIP_AUTO_INSTALL#+}" ;;
  -) unset CLAUDE_CODE_IDE_SKIP_AUTO_INSTALL ;;
esac
unset CLAUDE_CODE_TOOLBOX_CALLER_CLAUDE_CODE_IDE_SKIP_AUTO_INSTALL

''',
}

# The block in its place for a profile that runs its own release, per
# platform prefix of the DEFAULT_RENDERINGS keys.
PROFILE_RELEASE_BLOCKS: dict[str, str] = {
    'unix': r'''# This profile runs a Claude Code release of its own or its source's: start
# it by its path, put its directory first on PATH for every claude the session
# starts, and switch off Claude Code's updates and its IDE extension install.
CLAUDE_BIN="$HOME/.claude/golden-cmd/bin/claude"
if [ ! -x "$CLAUDE_BIN" ]; then
  echo "Claude Code for profile golden-cmd is missing; run the setup with --profile golden-cmd" >&2
  exit 1
fi
export PATH="$HOME/.claude/golden-cmd/bin:$PATH"
# List the directory, so a profile of the machine's binary started from
# this session leaves it out of PATH again.
RELEASE_DIRS="${CLAUDE_CODE_TOOLBOX_PROFILE_RELEASE_DIRS:-}"
export CLAUDE_CODE_TOOLBOX_PROFILE_RELEASE_DIRS="${RELEASE_DIRS:+$RELEASE_DIRS:}$HOME/.claude/golden-cmd/bin"
# Record, unless a launcher further out did, the controls' values before the
# export, so a profile of the machine's binary started from this session
# gives them back.
if [ -z "${CLAUDE_CODE_TOOLBOX_CALLER_DISABLE_AUTOUPDATER+x}" ]; then
  if [ -n "${DISABLE_AUTOUPDATER+x}" ]; then
    export CLAUDE_CODE_TOOLBOX_CALLER_DISABLE_AUTOUPDATER="+$DISABLE_AUTOUPDATER"
  else
    export CLAUDE_CODE_TOOLBOX_CALLER_DISABLE_AUTOUPDATER=-
  fi
fi
if [ -z "${CLAUDE_CODE_TOOLBOX_CALLER_DISABLE_UPDATES+x}" ]; then
  if [ -n "${DISABLE_UPDATES+x}" ]; then
    export CLAUDE_CODE_TOOLBOX_CALLER_DISABLE_UPDATES="+$DISABLE_UPDATES"
  else
    export CLAUDE_CODE_TOOLBOX_CALLER_DISABLE_UPDATES=-
  fi
fi
if [ -z "${CLAUDE_CODE_TOOLBOX_CALLER_CLAUDE_CODE_IDE_SKIP_AUTO_INSTALL+x}" ]; then
  if [ -n "${CLAUDE_CODE_IDE_SKIP_AUTO_INSTALL+x}" ]; then
    export CLAUDE_CODE_TOOLBOX_CALLER_CLAUDE_CODE_IDE_SKIP_AUTO_INSTALL="+$CLAUDE_CODE_IDE_SKIP_AUTO_INSTALL"
  else
    export CLAUDE_CODE_TOOLBOX_CALLER_CLAUDE_CODE_IDE_SKIP_AUTO_INSTALL=-
  fi
fi
export DISABLE_AUTOUPDATER=1 DISABLE_UPDATES=1 CLAUDE_CODE_IDE_SKIP_AUTO_INSTALL=1

''',
    'windows': r'''# This profile runs a Claude Code release of its own or its source's: start
# it by its path, put its directory first on PATH for every claude the session
# starts, and switch off Claude Code's updates and its IDE extension install.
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
# List the directory, so a profile of the machine's binary started from
# this session leaves it out of PATH again.
RELEASE_DIRS="${CLAUDE_CODE_TOOLBOX_PROFILE_RELEASE_DIRS:-}"
if [ -n "$RELEASE_DIRS" ]; then
  RELEASE_DIRS="$(cygpath -u -p "$RELEASE_DIRS" 2>/dev/null || printf '%s' "$RELEASE_DIRS")"
fi
export CLAUDE_CODE_TOOLBOX_PROFILE_RELEASE_DIRS="${RELEASE_DIRS:+$RELEASE_DIRS:}$CLAUDE_BIN_DIR"
# Record, unless a launcher further out did, the controls' values before the
# export, so a profile of the machine's binary started from this session
# gives them back.
if [ -z "${CLAUDE_CODE_TOOLBOX_CALLER_DISABLE_AUTOUPDATER+x}" ]; then
  if [ -n "${DISABLE_AUTOUPDATER+x}" ]; then
    export CLAUDE_CODE_TOOLBOX_CALLER_DISABLE_AUTOUPDATER="+$DISABLE_AUTOUPDATER"
  else
    export CLAUDE_CODE_TOOLBOX_CALLER_DISABLE_AUTOUPDATER=-
  fi
fi
if [ -z "${CLAUDE_CODE_TOOLBOX_CALLER_DISABLE_UPDATES+x}" ]; then
  if [ -n "${DISABLE_UPDATES+x}" ]; then
    export CLAUDE_CODE_TOOLBOX_CALLER_DISABLE_UPDATES="+$DISABLE_UPDATES"
  else
    export CLAUDE_CODE_TOOLBOX_CALLER_DISABLE_UPDATES=-
  fi
fi
if [ -z "${CLAUDE_CODE_TOOLBOX_CALLER_CLAUDE_CODE_IDE_SKIP_AUTO_INSTALL+x}" ]; then
  if [ -n "${CLAUDE_CODE_IDE_SKIP_AUTO_INSTALL+x}" ]; then
    export CLAUDE_CODE_TOOLBOX_CALLER_CLAUDE_CODE_IDE_SKIP_AUTO_INSTALL="+$CLAUDE_CODE_IDE_SKIP_AUTO_INSTALL"
  else
    export CLAUDE_CODE_TOOLBOX_CALLER_CLAUDE_CODE_IDE_SKIP_AUTO_INSTALL=-
  fi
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
    platform_key = key.split('/', 1)[0]
    assert default.count(MACHINE_BINARY_BLOCKS[platform_key]) == 1, f'{key} lacks the machine-binary block'
    return default.replace(MACHINE_BINARY_BLOCKS[platform_key], PROFILE_RELEASE_BLOCKS[platform_key])
