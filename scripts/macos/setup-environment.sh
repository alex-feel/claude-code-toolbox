#!/usr/bin/env bash

# Setup-Environment-macOS.sh
# Purpose: Bootstrap uv and run the cross-platform environment setup
# Usage: curl -fsSL https://raw.githubusercontent.com/alex-feel/claude-code-toolbox/main/scripts/macos/setup-environment.sh | bash
# To specify configuration:
#   export CLAUDE_CODE_TOOLBOX_ENV_CONFIG=python
#   curl -fsSL https://raw.githubusercontent.com/alex-feel/claude-code-toolbox/main/scripts/macos/setup-environment.sh | bash
# To install it as the isolated profile ~/.claude/<name> (same as --command-names):
#   export CLAUDE_CODE_TOOLBOX_COMMAND_NAMES=<name>[,<alias>...]
# To link entries of that profile from another profile (same as --link-dirs and --link-from):
#   export CLAUDE_CODE_TOOLBOX_LINK_DIRS=all
#   export CLAUDE_CODE_TOOLBOX_LINK_FROM=<source profile>
# To re-run an installed profile from its manifest, no configuration needed (same as --profile):
#   export CLAUDE_CODE_TOOLBOX_PROFILE=<name>
# To make a profile that links content from another profile do its source's machine-wide work itself (same as
# --run-all-commands): install Node.js, run every dependency command, and install Claude Code and the IDE extension,
# except when the source runs a Claude Code release of its own (claude-code-binary: profile), whose file it keeps running:
#   export CLAUDE_CODE_TOOLBOX_RUN_ALL_COMMANDS=1
# To remove what earlier runs installed and the configuration no longer installs (same as --remove-leftovers):
#   export CLAUDE_CODE_TOOLBOX_REMOVE_LEFTOVERS=1

set -euo pipefail

# Colors for output
CYAN='\033[0;36m'
GREEN='\033[0;32m'
RED='\033[0;31m'
YELLOW='\033[1;33m'
NC='\033[0m' # No Color

# The Python version the setup runs on, named once for the install, the run,
# the interpreter check and the repair hint
PYTHON_VERSION="3.12"

echo ""
echo -e "${CYAN}============================================${NC}"
echo -e "${CYAN}  Claude Code Environment Setup (Bootstrap)${NC}"
echo -e "${CYAN}============================================${NC}"
echo ""

# Check if running on macOS
if [[ "$OSTYPE" != "darwin"* ]]; then
    echo -e "${RED}[FAIL]${NC} This script is for macOS only"
    exit 1
fi

# Refuse to run as root unless explicitly allowed
if [ "$(id -u)" -eq 0 ] && [ "${CLAUDE_CODE_TOOLBOX_ALLOW_ROOT:-}" != "1" ]; then
    echo -e "${RED}[FAIL]${NC} This script should NOT be run as root or with sudo"
    echo ""
    echo -e "${YELLOW}[WARN]${NC} Running as root creates configuration under /root/,"
    echo -e "${YELLOW}[WARN]${NC} not for the regular user you intend to configure."
    echo ""
    echo -e "${CYAN}[INFO]${NC} Instead, run as your regular user:"
    echo -e "${CYAN}[INFO]${NC}   curl -fsSL https://raw.githubusercontent.com/alex-feel/claude-code-toolbox/main/scripts/macos/setup-environment.sh | bash"
    echo ""
    echo -e "${CYAN}[INFO]${NC} The installer will request sudo only when needed (e.g., npm)."
    echo -e "${CYAN}[INFO]${NC} To force root execution: CLAUDE_CODE_TOOLBOX_ALLOW_ROOT=1 bash <script>"
    exit 1
fi

# Check if uv is installed
if ! command -v uv >/dev/null 2>&1; then
    echo -e "${CYAN}[INFO]${NC} Installing uv (Python package manager)..."

    # Install uv using the official installer
    if curl -LsSf https://astral.sh/uv/install.sh | sh; then
        # Add uv to PATH for current session
        export PATH="$HOME/.local/bin:$PATH"
        echo -e "${GREEN}[OK]${NC}   uv installed successfully"
    else
        echo -e "${RED}[FAIL]${NC} Failed to install uv"
        echo ""
        echo -e "${YELLOW}Please install uv manually from: https://docs.astral.sh/uv/${NC}"
        exit 1
    fi
else
    echo -e "${GREEN}[OK]${NC}   uv is already installed"
fi

# Install the Python version via uv (always ensure uv manages its own copy)
echo -e "${CYAN}[INFO]${NC} Ensuring Python ${PYTHON_VERSION} is available via uv..."
uv python install "$PYTHON_VERSION"

# Ensure ~/.local/bin is in PATH for current session
export PATH="$HOME/.local/bin:$PATH"

# Run the setup script
echo -e "${CYAN}[INFO]${NC} Running environment setup..."
echo ""

SETUP_SCRIPT_URL="https://raw.githubusercontent.com/alex-feel/claude-code-toolbox/main/scripts/setup_environment.py"
INSTALL_SCRIPT_URL="https://raw.githubusercontent.com/alex-feel/claude-code-toolbox/main/scripts/install_claude.py"

# Check that a configuration is present the way the Python script resolves
# it: a non-flag first argument, else CLAUDE_CODE_TOOLBOX_ENV_CONFIG. The
# check only decides whether to go on; the arguments reach the Python
# script exactly as typed, and the variable stays a variable, which is how
# the script tells a typed configuration from one set in the environment.
if [ "$#" -gt 0 ] && [ "${1#-}" = "$1" ]; then
    CONFIG="$1"
else
    CONFIG="${CLAUDE_CODE_TOOLBOX_ENV_CONFIG:-}"
fi

# A --profile re-run needs no configuration: the Python script reads it
# from the profile's manifest
PROFILE_REQUESTED=0
if [ -n "${CLAUDE_CODE_TOOLBOX_PROFILE:-}" ]; then
    PROFILE_REQUESTED=1
fi
for arg in "$@"; do
    case "$arg" in
        --profile|--profile=*) PROFILE_REQUESTED=1 ;;
    esac
done

if [ -z "$CONFIG" ] && [ "$PROFILE_REQUESTED" -eq 0 ]; then
    echo -e "${RED}[ERROR]${NC} No configuration specified!"
    echo -e "${YELLOW}Usage: setup-environment.sh <config_name>${NC}"
    echo -e "${YELLOW}   or: CLAUDE_CODE_TOOLBOX_ENV_CONFIG=python ./setup-environment.sh${NC}"
    echo -e "${YELLOW}   or: setup-environment.sh --profile <name>   (re-run an installed profile)${NC}"
    exit 1
fi

# Every user argument passes through to the Python script verbatim, so the
# wrapper and the Python interface stay identical. The configuration
# variable and the authentication env vars (GITHUB_TOKEN, GITLAB_TOKEN,
# REPO_TOKEN, CLAUDE_CODE_TOOLBOX_ENV_AUTH) are read directly by the Python
# script.

# Download and run the Python scripts with uv
# Create temp directory to hold both scripts (required for module imports)
TEMP_DIR=$(mktemp -d /tmp/claude_setup.XXXXXX)
trap 'rm -rf "$TEMP_DIR"' EXIT

echo -e "${CYAN}[INFO]${NC} Downloading setup scripts..."
if curl -fsSL "$SETUP_SCRIPT_URL" -o "$TEMP_DIR/setup_environment.py" && \
   curl -fsSL "$INSTALL_SCRIPT_URL" -o "$TEMP_DIR/install_claude.py"; then
    # Change to temp directory so Python can resolve imports
    cd "$TEMP_DIR"
    EXIT_CODE=0
    uv run --no-project --python "$PYTHON_VERSION" setup_environment.py "$@" || EXIT_CODE=$?
    # uv python find never downloads, so after a failed run it tells whether uv
    # can provide the interpreter now; only its exit status is read, and the
    # wrapper still exits with the code uv run returned
    if [ "$EXIT_CODE" -ne 0 ] && ! uv python find "$PYTHON_VERSION" >/dev/null 2>&1; then
        echo ""
        echo -e "${RED}[FAIL]${NC} uv cannot provide Python ${PYTHON_VERSION}, which the setup runs on."
        echo -e "${RED}[FAIL]${NC} Install it with: uv python install --reinstall ${PYTHON_VERSION}"
        echo -e "${RED}[FAIL]${NC} This installs Python ${PYTHON_VERSION}, or replaces a uv-managed copy whose files are missing; then run this setup command again."
    fi
else
    echo -e "${RED}[FAIL]${NC} Failed to download setup scripts"
    EXIT_CODE=1
fi

exit $EXIT_CODE
