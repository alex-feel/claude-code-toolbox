# Installing Claude Code

This guide covers installing Claude Code using the Claude Code Toolbox installer. The installer uses the official native Anthropic installer by default and automatically falls back to npm if needed. All dependencies (uv, Python, Node.js) are handled automatically -- you do not need to install anything beforehand.

## Quick Install

### Windows

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -Command "iex (irm 'https://raw.githubusercontent.com/alex-feel/claude-code-toolbox/main/scripts/windows/install-claude-windows.ps1')"
```

### macOS

```bash
curl -fsSL https://raw.githubusercontent.com/alex-feel/claude-code-toolbox/main/scripts/macos/install-claude-macos.sh | bash
```

### Linux

```bash
curl -fsSL https://raw.githubusercontent.com/alex-feel/claude-code-toolbox/main/scripts/linux/install-claude-linux.sh | bash
```

### PyPI (uvx or pipx)

On any platform with [uv](https://docs.astral.sh/uv/) already installed, the same installer is available from PyPI:

```bash
uvx cc-toolbox install
```

For a persistent command, run `uv tool install cc-toolbox` (or `pipx install cc-toolbox`) once and then use `cc-toolbox install`. The PyPI path runs the identical installer and honors the same `CLAUDE_CODE_TOOLBOX_*` environment variables documented under [Environment Variables](#environment-variables).

The installer automatically handles all dependencies (uv, Python, Node.js if needed) and installs Claude Code using the native Anthropic installer with npm fallback.

## Installation Methods

### Native Installation (Default)

The native method uses official Anthropic installers (`https://claude.ai/install.ps1` on Windows, `https://claude.ai/install.sh` on macOS and Linux) with platform-specific fallback chains. On Windows, if the native installer fails (including HTTP retry for transient 403/429/5xx errors), the installer tries GCS direct binary download before falling back to npm. On macOS and Linux, the fallback is GCS direct binary download. This is the default and recommended approach because it does not require Node.js, provides more reliable auto-updates via the official update mechanism, and supports specific version installation via direct binary download from Google Cloud Storage. On Windows, winget is used for specific version requests (CASE 2) and the winget upgrade branch.

The official installer scripts download the binary and run its `claude install` step. When `DISABLE_UPDATES` is set -- in the environment or in the `env` block of a Claude Code settings file, for example by a setup configuration that pins `claude-code-version` -- Claude Code refuses that step with `Updates are disabled by your administrator` and the script still exits successfully, having installed nothing. The installer recognizes this refusal, prints a warning, treats that run as failed, and continues with the methods that remain in its fallback chain (GCS direct download, which `DISABLE_UPDATES` does not gate, and npm in `auto` mode). When every remaining method fails as well, the outcome depends on the starting point: a fresh installation, or a request for a specific version (`CLAUDE_CODE_TOOLBOX_VERSION`) that differs from the installed one, is reported as failed; an upgrade to the latest release or a migration from npm to native keeps the current installation and prints a warning.

### npm Installation (Fallback)

The npm method installs via the `@anthropic-ai/claude-code` npm package. It requires Node.js 18+ (auto-installed if needed) and is used automatically if native installation fails in `auto` mode. You can force npm installation by setting `CLAUDE_CODE_TOOLBOX_INSTALL_METHOD=npm`.

### Auto Mode (Default Behavior)

In `auto` mode (the default), the installer tries the full native fallback chain first: native installer (with HTTP retry for transient errors), then GCS direct binary download on all platforms. If all native methods fail, it automatically falls back to npm. This is the recommended approach for most users and requires no additional configuration.

### GCS Direct Download: Platform Selection and Integrity Verification

The GCS direct download selects the binary matching the host platform and architecture: `win32-x64` or `win32-arm64` on Windows, `darwin-x64` or `darwin-arm64` on macOS, and `linux-x64` or `linux-arm64` on Linux, with the musl variants (`linux-x64-musl`, `linux-arm64-musl`) selected automatically on Alpine Linux (detected via `/etc/alpine-release`). On an unrecognized architecture, the installer reports an explicit error and aborts the GCS download instead of fetching a binary that cannot execute on the machine.

Every GCS download is verified against the release manifest (`{version}/manifest.json` in the same GCS bucket), which lists the expected SHA-256 checksum and exact byte size for each platform binary. Verification fails closed: if the manifest cannot be fetched, or the downloaded file's size or checksum does not match, the download is rejected and the temporary file is deleted. After installation, the installer additionally runs `claude --version` on the installed binary (on the native-installer and GCS paths across all platforms); a binary that exists but cannot execute fails verification and triggers the recovery chain or the next fallback method.

On Windows a running Claude Code session keeps its binary from being replaced. The installer then renames that binary to `claude.exe.old` (`claude.exe.old.1` and so on while an earlier copy still runs), moves the new binary in under its name, and the session keeps running from the renamed file; the next installation into the same directory deletes the renamed copies once nothing runs from them. The installer tells this case apart by the Windows error code of the refused replace, so it works whatever language Windows displays its messages in.

## Environment Variables

The installer takes no command-line arguments; behavior is controlled entirely by the environment variables below. Running `install_claude.py` with `-h` or `--help` prints a usage summary of these variables and exits without installing anything (the same applies to `cc-toolbox install --help`).

### `CLAUDE_CODE_TOOLBOX_INSTALL_METHOD`

Controls which installation method the installer uses.

| Value            | Behavior                                                                                            |
|------------------|-----------------------------------------------------------------------------------------------------|
| `auto` (default) | Try native installation first (including GCS direct download), fall back to npm if needed           |
| `native`         | Use only native methods (native installer, GCS direct download), no npm fallback                    |
| `npm`            | Use only npm installer, requires Node.js 18+                                                        |

Invalid values default to `auto` with a warning.

**Linux/macOS example:**

```bash
curl -fsSL https://raw.githubusercontent.com/alex-feel/claude-code-toolbox/main/scripts/linux/install-claude-linux.sh | CLAUDE_CODE_TOOLBOX_INSTALL_METHOD=native bash
```

**Windows example:**

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -Command "`$env:CLAUDE_CODE_TOOLBOX_INSTALL_METHOD='npm'; iex (irm 'https://raw.githubusercontent.com/alex-feel/claude-code-toolbox/main/scripts/windows/install-claude-windows.ps1')"
```

### `CLAUDE_CODE_TOOLBOX_VERSION`

Specify a particular version to install (e.g., `2.0.76`). All installation methods support version pinning: native via direct binary download from Google Cloud Storage and npm. On Windows, winget is used for specific version requests (CASE 2) and the winget upgrade branch. Auto-update management is handled by `setup_environment.py` when used; see the [Environment Configuration Guide](environment-configuration-guide.md) for details. If the requested version is not available via one method, the installer cascades through the fallback chain (e.g., GCS → winget with --version → native installer "latest" → npm on Windows for specific version requests).

**Linux/macOS example:**

```bash
curl -fsSL https://raw.githubusercontent.com/alex-feel/claude-code-toolbox/main/scripts/linux/install-claude-linux.sh | CLAUDE_CODE_TOOLBOX_VERSION=2.0.76 bash
```

**Windows example:**

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -Command "`$env:CLAUDE_CODE_TOOLBOX_VERSION='2.0.76'; iex (irm 'https://raw.githubusercontent.com/alex-feel/claude-code-toolbox/main/scripts/windows/install-claude-windows.ps1')"
```

### `CLAUDE_CODE_TOOLBOX_INSTALL_DIR`

Installs one Claude Code release into the named directory and nowhere else. `CLAUDE_CODE_TOOLBOX_VERSION` must name an exact release such as `2.1.332`: the installer refuses `latest`, `stable`, an unset or empty version and any other shape, and it refuses `CLAUDE_CODE_TOOLBOX_INSTALL_METHOD=npm`, in every case before it downloads or changes anything.

The installer first prepares the machine as a regular install does: on Windows it checks Git Bash (installing it when absent) and the PowerShell execution policy, and on every platform it puts `~/.local/bin` on PATH. It then downloads the release binary from Google Cloud Storage, verifies it against the release manifest (SHA-256 checksum and size) and moves it into the directory, which it creates when needed, as `claude.exe` on Windows or `claude` elsewhere. A binary there that already reports the requested version stays, and nothing is downloaded. Any other binary there is replaced by a new file under the same name; on Windows a binary that a running session uses is renamed to `claude.exe.old` first, and the session keeps running from it. The run succeeds only when the installed binary reports the requested version. Every run also deletes the `claude.exe.old` files that earlier replacements left in the directory once nothing runs from them.

This mode never installs or changes `~/.local/bin/claude`, never records an installation method in `~/.claude.json`, and never uses npm, winget or the official installer. A failed download, or a size or checksum that differs from the release manifest, leaves the directory's binary as it was, and the installer exits 1. A downloaded binary that passes that check but does not report the requested version has already replaced the previous one; the installer exits 1 then too.

It keeps a second release beside the one on your PATH, for example to compare two releases while tracking down a regression; run the release from its directory (`~/claude-releases/2.1.326/claude`). The environment setup installs the release of a profile with [`claude-code-binary: profile`](environment-configuration-guide.md#claude-code-binary) the same way, into the profile's `bin` directory.

**Linux/macOS example:**

```bash
curl -fsSL https://raw.githubusercontent.com/alex-feel/claude-code-toolbox/main/scripts/linux/install-claude-linux.sh | CLAUDE_CODE_TOOLBOX_INSTALL_DIR="$HOME/claude-releases/2.1.326" CLAUDE_CODE_TOOLBOX_VERSION=2.1.326 bash
```

**Windows example:**

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -Command "`$env:CLAUDE_CODE_TOOLBOX_INSTALL_DIR=(Join-Path `$env:USERPROFILE 'claude-releases\2.1.326'); `$env:CLAUDE_CODE_TOOLBOX_VERSION='2.1.326'; iex (irm 'https://raw.githubusercontent.com/alex-feel/claude-code-toolbox/main/scripts/windows/install-claude-windows.ps1')"
```

**PyPI example (any platform with uv):**

```bash
CLAUDE_CODE_TOOLBOX_INSTALL_DIR="$HOME/claude-releases/2.1.326" CLAUDE_CODE_TOOLBOX_VERSION=2.1.326 uvx cc-toolbox install
```

### `CLAUDE_CODE_TOOLBOX_ALLOW_ROOT`

Set to exactly `1` to allow running as root on Linux/macOS. Only the exact string `1` is accepted -- `true`, `yes`, and empty strings do NOT work. By default, the installer refuses to run as root because running as root creates configuration under `/root/` instead of the regular user's home directory. Use this for Docker containers, CI/CD pipelines, or other legitimate root execution environments.

```bash
curl -fsSL https://raw.githubusercontent.com/alex-feel/claude-code-toolbox/main/scripts/linux/install-claude-linux.sh | CLAUDE_CODE_TOOLBOX_ALLOW_ROOT=1 bash
```

## What the Installer Does

The bootstrap scripts install `uv` (Astral's Python package manager) and Python 3.12 automatically before running the main installer. The bootstrap scripts download the main installer (`install_claude.py`) to a temporary file before execution. This avoids the Linux kernel `MAX_ARG_STRLEN` limit (128 KiB per argument) that prevents large scripts from being passed via stdin pipe. The main installer then performs the following steps.

The environment setup (`setup_environment.py`, `cc-toolbox setup`) reaches the same installer in its first step. When `install_claude.py` sits beside `setup_environment.py` -- the PyPI wheel ships both, and every bootstrap wrapper stages both together -- the setup runs it under the interpreter already executing the setup, on every platform; the installer needs only the standard library, so no second `uv` environment is involved (under `uvx` the bundled copy lives inside uv's cache, from which `uv run` refuses to launch scripts). Without a bundled copy, the setup downloads and runs the platform bootstrap script listed above.

**Windows (4 steps):**

1. Checks and installs Git Bash if not present (required for scripts that need `bash.exe`)
2. Checks Node.js availability (only installs Node.js if the npm method will be used)
3. Configures the environment (PowerShell execution policy, PATH updates)
4. Installs Claude Code CLI (native-first, npm fallback)

**macOS and Linux (3 steps):**

1. Checks Node.js availability (only installs Node.js if the npm method will be used)
2. Skips Git Bash and environment configuration (not needed on Unix platforms)
3. Installs Claude Code CLI (native-first, npm fallback)

With `CLAUDE_CODE_TOOLBOX_INSTALL_DIR` set, the installer runs its own steps instead (see [`CLAUDE_CODE_TOOLBOX_INSTALL_DIR`](#claude_code_toolbox_install_dir)): on Windows it checks Git Bash, configures the environment (PowerShell execution policy, `~/.local/bin` on PATH) and installs the release into the directory; on macOS and Linux it puts `~/.local/bin` on PATH and installs the release into the directory. Node.js is never needed.

## Upgrades and Switching Methods

### Automatic Upgrades

When Claude Code is already installed, the installer checks for updates against the npm registry and upgrades using the same method that was originally used (source-matching). Native installations are upgraded via the native installer, npm installations are upgraded via npm, winget installations try `winget upgrade` first with npm fallback, and unknown-source installations try native first with npm fallback.

### Upgrade Version Verification

After each upgrade attempt, the installer verifies that the binary was actually updated to the expected version. If a version mismatch is detected (the installer reported success but the binary remains at the old version), a recovery cascade activates:

1. **Versions cache recovery** -- The Anthropic native installer downloads binaries to `~/.local/share/claude/versions/` before promotion. If the promotion step fails silently, the installer copies the correct binary from this cache to `~/.local/bin/`.
2. **GCS direct download** -- Downloads the correct version directly from Google Cloud Storage, bypassing the native installer entirely.
3. **npm fallback** (`auto` mode only) -- Installs the correct version via npm as a last resort. Skipped in `native` mode.
4. **Graceful degradation** -- If all recovery methods fail, the installer continues with the current version and displays a warning. The installation is never blocked by an upgrade failure.

The npm upgrade branch does not use the recovery cascade (versions cache and GCS are native-specific mechanisms). Instead, it verifies the version and logs a warning on mismatch.

This verification addresses a known issue where the Anthropic native installer may report a successful upgrade but fail to replace the binary ([#14942](https://github.com/anthropics/claude-code/issues/14942)).

### Auto-Migration from npm to Native

In `auto` mode, when an npm installation is detected, the installer automatically attempts to migrate to the native installer for better stability. On successful migration, the old npm installation is removed to prevent PATH conflicts. If npm removal fails (due to permission issues in non-interactive mode), the installer displays a prominent warning with manual removal instructions but does not block the native installation.

When the npm installation is already at the requested version (`CLAUDE_CODE_TOOLBOX_VERSION`), the migration keeps that exact version: it uses only the direct download of exactly that version, never winget or the official installer's latest-release fallback. When that download fails, the npm installation stays in place at its version and the installer prints a warning.

### Source Detection

The installer classifies the existing installation by examining the binary path. It never takes the Claude Code release of a profile with [`claude-code-binary: profile`](environment-configuration-guide.md#claude-code-binary) for the installation: a session of such a profile puts the profile's `bin` directory first on PATH, and the installer looks past every PATH directory whose `claude` the manifest of the profile above it records as that profile's own release, so an installer started from such a session finds the machine's binary, or installs one, instead of keeping the profile's release.

| Path Pattern                                      | Detected Source      | Upgrade Method                        |
|---------------------------------------------------|----------------------|---------------------------------------|
| Contains `npm` or `.npm-global`                   | npm                  | npm directly                          |
| Contains `.local/bin` or `.claude/bin`            | native               | Native installer                      |
| Contains `/usr/local/bin`                         | unknown              | Native-first, npm fallback            |
| Windows: `Programs\claude` (legacy winget/native) | winget or native     | Via `_classify_localappdata_claude()` |
| Windows: `WinGet\Links` or `WinGet\Packages`      | winget               | winget upgrade, then npm fallback     |
| Any other path                                    | unknown              | Native-first, npm fallback            |
| Not found                                         | none                 | Fresh install                         |

### Install Method Recording

After a successful installation or upgrade, the installer records the method in `~/.claude.json` under the `installMethod` key so that Claude Code's own tooling (such as `claude doctor`) reports the installation type correctly. The values written are `native` (native installer or GCS direct download), `global` (npm global installs), and `winget` (Windows package manager installs). Claude Code itself recognizes `native`, `global`, and `local`, and reports a missing value as `unknown`. When `setup_environment.py` creates an isolated environment (`command-names` in YAML), it propagates this recorded value into the isolated `.claude.json` so isolated sessions report the same installation type -- see [`global-config`](environment-configuration-guide.md#global-config) in the Environment Configuration Guide.

### Switching from npm to Native

To switch manually, uninstall the npm version with `npm uninstall -g @anthropic-ai/claude-code`, then run the installer again. It will use the native method by default. All Claude Code configurations are preserved since both installation methods use the same configuration directory.

## Auto-Update Management

Auto-update management is handled by `setup_environment.py` via YAML configuration, not by the standalone installer. When `claude-code-version` is specified in a YAML environment configuration, `setup_environment.py` automatically manages update controls across three targets. A pin blocks both the background auto-updater (`DISABLE_AUTOUPDATER`, plus `autoUpdates: false` in `~/.claude.json`) and manual updates (`DISABLE_UPDATES`, recognized from Claude Code 2.1.118 on): under `DISABLE_UPDATES`, `claude update` and `claude install` print `Updates are disabled by your administrator` and change nothing. To move a pinned machine to another release, change `claude-code-version` and re-run the setup: its installer downloads the binary directly from Google Cloud Storage, which `DISABLE_UPDATES` does not gate.

For version pinning with auto-update protection, use `setup_environment.py` with a YAML configuration specifying `claude-code-version`. See [Automatic Auto-Update Management](environment-configuration-guide.md#automatic-auto-update-management) in the Environment Configuration Guide. By default the key pins the machine binary, which every profile without a release of its own runs; a configuration that adds `claude-code-binary: profile` gives one isolated profile a release of its own instead, whose update controls live in that profile's own files and launcher (see [`claude-code-binary`](environment-configuration-guide.md#claude-code-binary)).

### Known Issues

The Claude Code auto-updater may ignore disable settings in some versions:

- [#10764](https://github.com/anthropics/claude-code/issues/10764) -- Auto-updater runs despite `DISABLE_AUTOUPDATER`
- [#11263](https://github.com/anthropics/claude-code/issues/11263) -- Auto-update still triggers in some scenarios
- [#12564](https://github.com/anthropics/claude-code/issues/12564) -- Auto-updater bypass in certain conditions

## Troubleshooting

### uv cannot provide Python 3.12

The Windows, macOS and Linux [Quick Install](#quick-install) commands run the installer with `uv run --python 3.12`. When that fails, they run `uv python find 3.12`, which never downloads, to learn whether uv can provide that interpreter now. When it cannot, they print these lines below uv's own error (for example `Python interpreter not found at <path>\python.exe`):

```text
[FAIL] uv cannot provide Python 3.12, which the installer runs on.
[FAIL] Install it with: uv python install --reinstall 3.12
[FAIL] This installs Python 3.12, or replaces a uv-managed copy whose files are missing; then run this install command again.
```

Run `uv python install --reinstall 3.12`, then the install command again. The repair installs Python 3.12, or replaces a uv-managed copy whose files are missing, such as one whose interpreter executable was deleted; a plain `uv python install 3.12` leaves such a copy as it is, because uv counts an installation as present while its directory exists. With `UV_PYTHON_DOWNLOADS=never` in your environment, uv refuses the install and names the setting to change. When uv can provide the interpreter, the install command adds nothing, and the output above names the cause of the failure. Either way it exits with the code `uv run` returned; on macOS and Linux it also prints `[FAIL] Installation failed` whenever the run fails. The environment setup's bootstrap commands name the same repair (see [uv cannot provide Python 3.12](environment-configuration-guide.md#uv-cannot-provide-python-312) in the Environment Configuration Guide).

### Native Installation Fails

The installer automatically tries GCS direct download before falling back to npm in `auto` mode, so most users do not need to take any action. To isolate the issue, use `CLAUDE_CODE_TOOLBOX_INSTALL_METHOD=native` to see only native method output without the npm fallback. You can also try the native installer directly:

- **Windows:** `irm https://claude.ai/install.ps1 | iex`
- **macOS/Linux:** `curl -fsSL https://claude.ai/install.sh | bash`

While `DISABLE_UPDATES` is set in the environment or in a Claude Code settings file, the official installer prints `Updates are disabled by your administrator` and installs nothing. On a machine where a setup configuration pins `claude-code-version`, change the pin and re-run the setup instead. After such a refusal, the installer's own troubleshooting output replaces the recommendation to run the official installer directly with this advice, plus the alternative for a machine without a pinning setup configuration: remove `DISABLE_UPDATES` first, then run the official installer.

### Corrupt or Incompatible Binary Detected

If the existing `claude` binary exists but cannot be launched -- Windows reports `WinError 193` (bad executable format) or `WinError 216` (architecture mismatch), and Unix-like systems report `ENOEXEC` -- the installer's version probe classifies the condition as a recoverable corrupt installation. It prints a warning that the binary "cannot execute on this machine (corrupt or architecture mismatch)" and quarantines the native binary before reinstalling: on Windows the file is renamed to `claude.exe.old` (cleaned up automatically on the next run), and on Linux/macOS it is removed. Quarantining happens before any installation method runs, so a broken native binary can no longer shadow a working npm installation. No manual action is needed -- the normal installation flow then installs a fresh binary and verifies that it executes.

### Winget Version Not Available (Windows)

When requesting a specific version via `CLAUDE_CODE_TOOLBOX_VERSION`, winget may fail if the version has not yet been published to the winget manifest repository (`microsoft/winget-pkgs`). Winget manifests typically lag official releases by hours to days. The installer detects this condition and automatically falls through to the next available method (native installer with "latest", then npm). A warning message indicates when this manifest lag is the likely cause.

### Node.js v25+ Compatibility

Node.js v25+ removed the SlowBuffer API that Claude Code's npm package depends on. This does NOT affect native installations, which do not require Node.js. If you must use the npm method, downgrade to Node.js v22 or v20 LTS:

- **macOS:** `brew uninstall node && brew install node@22 && brew link --force --overwrite node@22`
- **Linux:** `nvm install 22 && nvm use 22`
- **Windows:** Download Node.js 22 LTS from <https://nodejs.org/>

### Root Guard

The installer refuses to run as root by default because running as root creates configuration under `/root/` instead of your home directory. Run as your regular user -- the installer requests sudo only when needed (for npm global installs). Override with `CLAUDE_CODE_TOOLBOX_ALLOW_ROOT=1` for Docker or CI environments.

### npm Version Still Runs After Native Install

If you installed the native version but `claude --version` still shows the old npm version, you may have both installations present and PATH ordering causes the npm binary to take precedence. The installer attempts automatic npm removal during native installation but it can fail silently in non-interactive environments (such as `curl | bash` without cached sudo credentials).

**Symptoms:** A prominent boxed warning during installation stating "npm Claude Code installation was NOT removed", or `which claude` pointing to a path containing `npm` or `/usr/local/bin` instead of `~/.local/bin`.

**Fix:** Remove the npm installation files directly and restart your terminal:

```bash
# Determine your npm global prefix
npm config get prefix
# Output is typically /usr or /usr/local

# Remove using the prefix (replace /usr with your prefix if different)
sudo rm -rf /usr/lib/node_modules/@anthropic-ai/.claude-code-* /usr/lib/node_modules/@anthropic-ai/claude-code
sudo rm -f /usr/bin/claude
```

On Windows (run as Administrator):

```powershell
npm uninstall -g @anthropic-ai/claude-code
```

After removal, restart your terminal session so that `claude` resolves to the native binary at `~/.local/bin/claude`.

### npm Removal Fails with ENOTEMPTY

If removing the npm installation fails with an error like `ENOTEMPTY: directory not empty, rename ... -> .../.claude-code-ZjqcDZyQ`, this is a [known npm bug](https://github.com/npm/cli/issues/5825). The npm package manager creates temporary directories during uninstall, and if a stale temporary directory from a prior interrupted operation already exists, the rename fails.

This issue is more common in WSL2 environments due to cross-filesystem interactions and VS Code Remote WSL file watchers holding handles on `node_modules` directories, but it can occur on any platform.

**Fix:** Remove the files directly instead of using `npm uninstall`:

```bash
# Determine your npm global prefix
npm config get prefix
# Output is typically /usr or /usr/local

# Remove using the prefix (replace /usr with your prefix if different)
sudo rm -rf /usr/lib/node_modules/@anthropic-ai/.claude-code-* /usr/lib/node_modules/@anthropic-ai/claude-code
sudo rm -f /usr/bin/claude
# Optionally clean up the empty parent directory
sudo rmdir /usr/lib/node_modules/@anthropic-ai 2>/dev/null || true
```

The `.claude-code-*` glob pattern removes stale temporary directories that prevent npm from operating. After removal, restart your terminal.

**Note:** The installer automatically attempts this direct removal when `npm uninstall` fails. This manual procedure is only needed if the automatic fallback also fails (e.g., in non-interactive environments without cached sudo credentials).

### Upgrade Reports Wrong Version

If the installer reports upgrading to a new version but `claude --version` still shows the old version, the post-upgrade verification should detect this automatically and attempt recovery. If automatic recovery also fails, the installer logs a warning with the expected and actual versions. To resolve manually:

1. Set `CLAUDE_CODE_TOOLBOX_VERSION=<desired_version>` and re-run the installer to force a specific version
2. Check if the correct binary exists in `~/.local/share/claude/versions/<version>/` -- if present, copy it manually to `~/.local/bin/claude` (or `claude.exe` on Windows)
3. As a last resort, use `CLAUDE_CODE_TOOLBOX_INSTALL_METHOD=npm` to install via npm instead

### Claude Command Not Found After Install

If `claude` is not available after installation, open a new terminal session. The installer updates PATH but the current session may not reflect the change.

### Corporate Proxy or Firewall

The installer includes SSL fallback for corporate environments with custom certificates. If downloads fail, check your firewall rules for access to `claude.ai`, `storage.googleapis.com`, and `registry.npmjs.org`.
