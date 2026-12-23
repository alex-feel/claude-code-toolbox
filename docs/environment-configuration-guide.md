# Environment Configuration Guide

This guide covers how to create YAML configuration files for setting up complete Claude Code environments using the Claude Code Toolbox. Environment configurations let you define custom development setups with agents, MCP servers, slash commands, hooks, skills, and more -- all installable with a single command.

The setup script handles everything automatically -- it installs Claude Code, creates the necessary directories, downloads all configured resources, and registers global commands. No prior installation is required.

**Supported platforms:** Windows, macOS, and Linux.

## Quick Start

### Minimal Configuration

A working configuration needs just a few keys:

```yaml
name: "My Environment"

command-names:
  - "my-env"

base-url: "https://raw.githubusercontent.com/my-org/my-claude-configs/main"

command-defaults:
  system-prompt: "prompts/my-prompt.md"
  mode: "append"
```

This creates a global command `my-env` that launches Claude Code with a custom system prompt appended to the default development prompt. The `base-url` tells the setup where to find resources. The `system-prompt` path `prompts/my-prompt.md` resolves to `https://raw.githubusercontent.com/my-org/my-claude-configs/main/prompts/my-prompt.md`. To use this config, host it in your repository and run the one-liner command below.

### How to Run

Run a single command that sets your configuration source and executes the setup. The CLI and the platform bootstrap commands accept the same configuration sources, environment variables, and flags -- pick whichever fits, the behavior is identical.

### CLI (Any Platform)

With [uv](https://docs.astral.sh/uv/) installed, `uvx cc-toolbox setup` runs the setup on every platform with one identical syntax. The config is the positional argument; every documented environment variable can also be set inline with the repeatable `--env` flag:

```bash
# Public config URL
uvx cc-toolbox setup https://raw.githubusercontent.com/org/repo/main/config.yaml

# Local file
uvx cc-toolbox setup ./my-env.yaml

# Private GitLab repository
uvx cc-toolbox setup https://gitlab.company.com/namespace/project/-/raw/main/config.yaml --env GITLAB_TOKEN=glpat-<your-token>

# Private GitHub repository
uvx cc-toolbox setup https://raw.githubusercontent.com/org/repo/main/config.yaml --env GITHUB_TOKEN=ghp_<your-token>

# Config pulling from both hosts, fully non-interactive
uvx cc-toolbox setup https://raw.githubusercontent.com/org/repo/main/config.yaml --env GITHUB_TOKEN=ghp_<your-token> --env GITLAB_TOKEN=glpat-<your-token> --yes
```

Regular environment variables (`export GITHUB_TOKEN=...`, `$env:GITHUB_TOKEN='...'`) work with the CLI exactly as they do with the bootstrap scripts, including `CLAUDE_CODE_TOOLBOX_ENV_CONFIG` in place of the positional argument. Values passed with `--env` appear in shell history and the process list; prefer regular environment variables for secrets when that matters.

### Windows

#### Public config URL

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -Command "`$env:CLAUDE_CODE_TOOLBOX_ENV_CONFIG='https://raw.githubusercontent.com/org/repo/main/config.yaml'; iex (irm 'https://raw.githubusercontent.com/alex-feel/claude-code-toolbox/main/scripts/windows/setup-environment.ps1')"
```

#### Local file

```powershell
$env:CLAUDE_CODE_TOOLBOX_ENV_CONFIG='./my-env.yaml'
iex (irm 'https://raw.githubusercontent.com/alex-feel/claude-code-toolbox/main/scripts/windows/setup-environment.ps1')
```

#### Private GitLab repository

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -Command "`$env:CLAUDE_CODE_TOOLBOX_ENV_CONFIG='https://gitlab.company.com/namespace/project/-/raw/main/config.yaml'; `$env:GITLAB_TOKEN='glpat-<your-token>'; iex (irm 'https://raw.githubusercontent.com/alex-feel/claude-code-toolbox/main/scripts/windows/setup-environment.ps1')"
```

#### Private GitHub repository

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -Command "`$env:CLAUDE_CODE_TOOLBOX_ENV_CONFIG='https://raw.githubusercontent.com/org/repo/main/config.yaml'; `$env:GITHUB_TOKEN='ghp_<your-token>'; iex (irm 'https://raw.githubusercontent.com/alex-feel/claude-code-toolbox/main/scripts/windows/setup-environment.ps1')"
```

### macOS

```bash
# Public config URL
export CLAUDE_CODE_TOOLBOX_ENV_CONFIG='https://raw.githubusercontent.com/org/repo/main/config.yaml' && curl -fsSL https://raw.githubusercontent.com/alex-feel/claude-code-toolbox/main/scripts/macos/setup-environment.sh | bash

# Local file
export CLAUDE_CODE_TOOLBOX_ENV_CONFIG=./my-env.yaml && curl -fsSL https://raw.githubusercontent.com/alex-feel/claude-code-toolbox/main/scripts/macos/setup-environment.sh | bash

# Private GitLab
export CLAUDE_CODE_TOOLBOX_ENV_CONFIG='https://gitlab.company.com/namespace/project/-/raw/main/config.yaml' && export GITLAB_TOKEN='glpat-<your-token>' && curl -fsSL https://raw.githubusercontent.com/alex-feel/claude-code-toolbox/main/scripts/macos/setup-environment.sh | bash

# Private GitHub
export CLAUDE_CODE_TOOLBOX_ENV_CONFIG='https://raw.githubusercontent.com/org/repo/main/config.yaml' && export GITHUB_TOKEN='ghp_<your-token>' && curl -fsSL https://raw.githubusercontent.com/alex-feel/claude-code-toolbox/main/scripts/macos/setup-environment.sh | bash
```

### Linux

```bash
# Public config URL
export CLAUDE_CODE_TOOLBOX_ENV_CONFIG='https://raw.githubusercontent.com/org/repo/main/config.yaml' && curl -fsSL https://raw.githubusercontent.com/alex-feel/claude-code-toolbox/main/scripts/linux/setup-environment.sh | bash

# Local file
export CLAUDE_CODE_TOOLBOX_ENV_CONFIG=./my-env.yaml && curl -fsSL https://raw.githubusercontent.com/alex-feel/claude-code-toolbox/main/scripts/linux/setup-environment.sh | bash

# Private GitLab
export CLAUDE_CODE_TOOLBOX_ENV_CONFIG='https://gitlab.company.com/namespace/project/-/raw/main/config.yaml' && export GITLAB_TOKEN='glpat-<your-token>' && curl -fsSL https://raw.githubusercontent.com/alex-feel/claude-code-toolbox/main/scripts/linux/setup-environment.sh | bash

# Private GitHub
export CLAUDE_CODE_TOOLBOX_ENV_CONFIG='https://raw.githubusercontent.com/org/repo/main/config.yaml' && export GITHUB_TOKEN='ghp_<your-token>' && curl -fsSL https://raw.githubusercontent.com/alex-feel/claude-code-toolbox/main/scripts/linux/setup-environment.sh | bash
```

> **Important:** Do not run the setup scripts as root or with `sudo`. The scripts will request elevated permissions only when needed. For Docker or CI environments, set `CLAUDE_CODE_TOOLBOX_ALLOW_ROOT=1`.

### CLI Flags

The full flag reference lives in [CLI Flags and Environment Variable Equivalents](#cli-flags-and-environment-variable-equivalents). Flags work identically for `uvx cc-toolbox setup`, direct script runs, and the bootstrap wrappers, which forward all arguments to the setup script verbatim.

> **Important:** `iex (irm ...)` on Windows accepts no arguments, so with that invocation pass options via environment variables (or use the CLI). On Linux/macOS, `curl ... | bash -s -- <config> --yes` passes flags through the pipe.

## Ready-Made Configurations

The [claude-code-artifacts-public](https://github.com/alex-feel/claude-code-artifacts-public) repository contains ready-made environment configurations that you can use directly.

To install a configuration from that repository, use its full raw URL as the config source:

### CLI (Any Platform)

```bash
uvx cc-toolbox setup https://raw.githubusercontent.com/alex-feel/claude-code-artifacts-public/main/environments/templates/basic-template.yaml
```

### Linux

```bash
export CLAUDE_CODE_TOOLBOX_ENV_CONFIG='https://raw.githubusercontent.com/alex-feel/claude-code-artifacts-public/main/environments/templates/basic-template.yaml' && curl -fsSL https://raw.githubusercontent.com/alex-feel/claude-code-toolbox/main/scripts/linux/setup-environment.sh | bash
```

### macOS

```bash
export CLAUDE_CODE_TOOLBOX_ENV_CONFIG='https://raw.githubusercontent.com/alex-feel/claude-code-artifacts-public/main/environments/templates/basic-template.yaml' && curl -fsSL https://raw.githubusercontent.com/alex-feel/claude-code-toolbox/main/scripts/macos/setup-environment.sh | bash
```

### Windows

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -Command "`$env:CLAUDE_CODE_TOOLBOX_ENV_CONFIG='https://raw.githubusercontent.com/alex-feel/claude-code-artifacts-public/main/environments/templates/basic-template.yaml'; iex (irm 'https://raw.githubusercontent.com/alex-feel/claude-code-toolbox/main/scripts/windows/setup-environment.ps1')"
```

Browse the [repository](https://github.com/alex-feel/claude-code-artifacts-public/tree/main/environments/templates) to discover available configurations and use them as starting points for your own.

## Configuration Reference

Quick-reference table of all configuration keys. Each key links to its detailed documentation in the [Configuration Keys](#configuration-keys) section below.

| YAML Key                                              | Type                   | Required | Default | Brief Description                                          |
|-------------------------------------------------------|------------------------|----------|---------|------------------------------------------------------------|
| [`name`](#name)                                       | `str`                  | **Yes**  | --      | Display name for the environment                           |
| [`description`](#description)                         | `str`                  | No       | `None`  | Config description (shown in summary)                      |
| [`post-install-notes`](#post-install-notes)           | `str`                  | No       | `None`  | Notes shown after successful installation                  |
| [`version`](#version)                                 | `str`                  | No       | `None`  | Config version (semver)                                    |
| [`inherit`](#inherit)                                 | `str \| list`          | No       | `None`  | Parent config URL/path/name or list for composition chains |
| [`merge-keys`](#merge-keys)                           | `list[str]`            | No       | `None`  | Keys to merge instead of replace                           |
| [`command-names`](#command-names)                     | `list[str]`            | No       | `[]`    | Command names and aliases                                  |
| [`base-url`](#base-url)                               | `str`                  | No       | `None`  | Base URL for relative resource paths                       |
| [`claude-code-version`](#claude-code-version)         | `str`                  | No       | `None`  | Specific Claude Code version or `"latest"`                 |
| [`claude-code-binary`](#claude-code-binary)           | `str`                  | No       | `None`  | `machine` binary or the profile's own release (`profile`)  |
| [`install-nodejs`](#install-nodejs)                   | `bool`                 | No       | `None`  | Install Node.js LTS; keep it on its line's newest release  |
| [`link-dirs`](#link-dirs)                             | `list[str]`            | No       | `None`  | Profile entries taken through a link from another profile  |
| [`link-from`](#link-from)                             | `str`                  | No       | `base`  | The profile the linked entries come from                   |
| [`auto-update`](#auto-update)                         | `AutoUpdate`           | No       | `None`  | Daily job that re-runs the profile's setup at a local time |
| [`dependencies`](#dependencies)                       | `dict`                 | No       | `{}`    | Platform-specific dependency commands                      |
| [`agents`](#agents)                                   | `list[str]`            | No       | `[]`    | Agent markdown file paths                                  |
| [`slash-commands`](#slash-commands)                   | `list[str]`            | No       | `[]`    | Slash command file paths                                   |
| [`rules`](#rules)                                     | `list[str]`            | No       | `[]`    | Rule markdown file paths (user-scope)                      |
| [`skills`](#skills)                                   | `list[Skill]`          | No       | `[]`    | Skill configurations                                       |
| [`files-to-download`](#files-to-download)             | `list[FileToDownload]` | No       | `[]`    | Files to download during setup                             |
| [`global-config`](#global-config)                     | `GlobalConfig`         | No       | `None`  | Raw `~/.claude.json` content (camelCase keys)              |
| [`hooks`](#hooks)                                     | `Hooks`                | No       | `None`  | Hook configurations (files, helpers, and events)           |
| [`mcp-servers`](#mcp-servers)                         | `list[dict]`           | No       | `[]`    | MCP server configurations                                  |
| [`components`](#components)                           | `list[Component]`      | No       | `[]`    | Author-defined selectable component groups                 |
| [`os-env-variables`](#os-env-variables)               | `dict`                 | No       | `None`  | OS-level persistent environment variables                  |
| [`command-defaults`](#command-defaults)               | `CommandDefaults`      | No       | `None`  | System prompt and mode                                     |
| [`user-settings`](#user-settings)                     | `UserSettings`         | No       | `None`  | Raw `settings.json` content (camelCase keys)               |
| [`status-line`](#status-line)                         | `StatusLine`           | No       | `None`  | Status line script configuration                           |

> `link-dirs` needs an isolated profile: links live inside `~/.claude/NAME`, so a run without `command-names` (or `--command-names`) that declares `link-dirs` stops with an error naming the flag to add. `link-from` is read only together with `link-dirs`.

### Configuration key naming

All configuration keys use **kebab-case** (hyphenated lowercase), for example `mcp-servers`, `os-env-variables`, `files-to-download`. Using underscores (`os_env_variables`, `mcp_servers`) will cause the key to be flagged as unknown during installation.

**Sub-key naming conventions:**

- **Top-level keys** (`hooks`, `mcp-servers`, `status-line`, etc.): MUST be kebab-case (validated by `KNOWN_CONFIG_KEYS`)
- **Sub-keys in structured sections** (`hooks.events[]`, `status-line`): MUST be kebab-case (the toolbox translates to camelCase for Claude Code JSON output)
- **Sub-keys in free-form sections** (`user-settings`, `global-config`): MUST match Claude Code's native camelCase (pass-through, no translation)

> **Note:** The Pydantic validation model (`EnvironmentConfig`) uses `populate_by_name=True` for testing convenience, which means CI validation accepts both `os_env_variables` and `os-env-variables`. However, the runtime setup script (`setup_environment.py`) uses `config.get('os-env-variables')` and will not recognize underscore variants. Always use kebab-case in your configuration files.

## Configuration Keys

### Core Settings

#### `name`

Display name for the environment, shown in the setup header and summary.

- **Type:** `str` (required)
- **Inheritance:** Standard override (child replaces parent)
- **Example:** `name: "Python Development"`

#### `description`

Description of the environment configuration. Shown in the installation summary immediately after the configuration name, providing context about the environment's purpose.

- **Type:** `str | None`
- **Default:** `None`
- **Multiline:** Supported via YAML `|` (literal block) or `>` (folded block) scalars
- **Display:** In installation summary, after "Configuration:" and before "Source:", with 2-space indent per line. No "Description:" label prefix.
- **Inheritance:** Standard override (child replaces parent)
- **Example:**

```yaml
description: |
  A comprehensive development environment for AI-powered coding
  with pre-configured MCP servers, custom agents, and debugging tools.
```

#### `post-install-notes`

Notes displayed after successful installation. Use for next steps, setup instructions, API key configuration, or any guidance the configuration author wants to communicate after the environment is installed.

- **Type:** `str | None`
- **Default:** `None`
- **Multiline:** Supported via YAML `|` (literal block) or `>` (folded block) scalars
- **Display:** After successful installation only (not on failure, not in dry-run). Rendered after the "Documentation:" section with a yellow header "Notes from the configuration author:" and 2-space indent per line.
- **Inheritance:** Standard override (child replaces parent)
- **Example:**

```yaml
post-install-notes: |
  Next steps:
  1. Set your API key: export ANTHROPIC_API_KEY=sk-...
  2. Start the environment: my-env
  3. Run /help to see available commands

  Documentation: https://docs.example.com/my-env
```

#### `version`

Configuration version. Setup records it as `version` in the manifest of the profile it installs: `~/.claude/manifest.json` for a base install and `~/.claude/{cmd}/manifest.json` for an isolated one.

- **Type:** `str | None`
- **Default:** `None`
- **Validation:** Must be valid semver (`X.Y.Z` format, with optional pre-release and build metadata). Valid with or without `command-names`.
- **Inheritance:** Not inherited. Extracted from the root config before inheritance resolution.
- **Example:** `version: "1.0.0"` or `version: "2.1.0-beta.1"`

#### `command-names`

Creates global shell commands that launch Claude Code with this environment configuration. The first name is the primary command and names the isolated profile directory `~/.claude/<primary>`; the remaining entries are aliases.

- **Type:** `list[str] | None`
- **Default:** `[]`
- **Validation:**
  - Cannot be empty or whitespace-only
  - Cannot contain spaces
  - Must be alphanumeric, hyphens, and underscores only
  - Cannot be a reserved name, compared without regard to case: `none`, `base`, `all`, `skills`, `agents`, `commands`, `rules`, `hooks`, `output-styles`, `prompts`, `projects`
- **Inheritance:** Standard override (child replaces parent)
- **Note:** If no command names are given (neither here nor through `--command-names`), hooks are written to `~/.claude/settings.json` (global scope) instead of a per-environment `config.json`. Step 20 still writes the base profile's manifest, `~/.claude/manifest.json`, with `name` as `null` and an empty `command_names` list (see [Profile manifests](#profile-manifests)); setup skips only launcher creation and command registration (Steps 21-22). The setup still processes other resources (agents, MCP servers, dependencies, and so on) but does not create a launchable command.
- **Example:**

```yaml
command-names:
  - "my-env"       # Primary (used for file names)
  - "my-env-alias" # Alias
```

##### Choosing the command names at install time

`--command-names NAME[,ALIAS...]` (environment variable `CLAUDE_CODE_TOOLBOX_COMMAND_NAMES`) sets the command names of one run, and it works with every configuration. A configuration without `command-names` becomes the isolated profile `~/.claude/NAME` instead of a base install. A configuration with `command-names` installs under the names you give in place of its own. The value replaces the configuration's list whole and never merges with it: `NAME,ALIAS...` sets the aliases, `NAME,none` drops every alias, and a single `NAME` on a new profile is the complete list, with none of the configuration's aliases. A single `NAME` on a profile that is already installed selects that profile and leaves its aliases to the ranking in [Re-running a profile](#re-running-a-profile). The flag wins over the variable, and the variable wins over the configuration. Every source goes through the same validation and reserved names, and setup stops before writing anything when a name fails.

```bash
# One configuration, several isolated profiles
uvx cc-toolbox setup my-env.yaml --command-names my-env-1
uvx cc-toolbox setup my-env.yaml --command-names my-env-2

# A second profile from a configuration that declares its own names: one command, my-profile-2
uvx cc-toolbox setup my-profile.yaml --command-names my-profile-2
```

```powershell
# Windows one-liner: iex (irm ...) takes no arguments, so use the variable
$env:CLAUDE_CODE_TOOLBOX_ENV_CONFIG='https://raw.githubusercontent.com/org/repo/main/config.yaml'; $env:CLAUDE_CODE_TOOLBOX_COMMAND_NAMES='my-env-2'; iex (irm 'https://raw.githubusercontent.com/alex-feel/claude-code-toolbox/main/scripts/windows/setup-environment.ps1')
```

Setup places these sections into `~/.claude/NAME` itself: agents, slash commands, rules, skills, the system prompt, hook files and their [`hooks.helpers`](#hook-helpers), the launchers, `config.json`, and the profile manifest. A [`files-to-download`](#files-to-download) destination, a [`dependencies`](#dependencies) command, an `apiKeyHelper`, or an MCP server's [`headers-helper`](#the-headers-helper-field) that names the base `~/.claude` is re-rooted into the profile as well; see [Paths that name the base config home](#paths-that-name-the-base-config-home). Dependency commands also see `CLAUDE_CONFIG_DIR` set to the profile directory. A module that hook scripts import from their own directory belongs in `hooks.helpers`, which follows the scripts into the profile in both modes.

##### Paths that name the base config home

A configuration written for the base profile spells its paths against `~/.claude`: it downloads `CLAUDE.md` or a `scripts/` helper to `~/.claude/...`, runs a cleanup line such as `rm -rf "$HOME/.claude/statsig"` or `Remove-Item "$env:USERPROFILE\.claude\statsig"`, and points `apiKeyHelper` at `~/.claude/scripts/...`. Installed with `--command-names`, every such path moves into the profile directory, so the same file installs as the base profile and as any number of isolated profiles without a second copy of the configuration. In an isolated run setup rewrites:

- every `files-to-download` destination,
- every `dependencies` command, in every platform list,
- the `apiKeyHelper` and `awsCredentialExport` values of `user-settings`, before the Windows tilde expansion,
- the [`headers-helper`](#the-headers-helper-field) of every `mcp-servers` entry, before the Windows tilde expansion,

whenever the path names the base config home in any spelling (`~/.claude`, `$HOME/.claude`, `${HOME}/.claude`, `"$HOME"/.claude`, `$env:USERPROFILE\.claude`, `%USERPROFILE%\.claude`, with forward or back slashes) or one of the `~/.claude.json` siblings (`~/.claude.json`, `~/.claude.json.backup`, `~/.claude.json.corrupted.*`). The rewrite keeps the author's home token and separator and inserts the profile below `.claude`: `~/.claude/CLAUDE.md` becomes `~/.claude/NAME/CLAUDE.md`, `rm -rf "$HOME/.claude/statsig"` becomes `rm -rf "$HOME/.claude/NAME/statsig"`, `$env:USERPROFILE\.claude\statsig` becomes `$env:USERPROFILE\.claude\NAME\statsig`, and `~/.claude.json.backup` becomes `~/.claude/NAME/.claude.json.backup`. A profile relocated by a [`CLAUDE_CONFIG_DIR` override](#claude_config_dir-override-isolated-mode) receives the same paths under its own directory, spelled relative to the home when it lies below the home and absolute otherwise.

Three kinds of path stay as written: one that names another installed profile's directory (`~/.claude/other-profile/...`), one that already names this profile's directory, and one outside the config home (`~/.serena/...`, `~/.config/...`). A base run rewrites nothing.

The installation summary and `--dry-run` list every rewritten item under `Re-rooted into the profile`, one `[re-rooted]` row per destination, command or settings value with its original and its rewritten path, and the `Dependencies (shell commands)` block marks each rewritten command the same way. A re-rooted destination lies inside the profile, so it is recorded in the manifest's `files_written`, never in `machine_wide_destinations`, and it has no `Machine-wide writes` row; a re-rooted dependency command keeps the `Dependency commands` row there, because it runs on the machine and can write anywhere. Deselecting a component removes the file at its re-rooted path, so the base profile's copy of the same file survives; the `[REMOVE]` row names the re-rooted path. `resolved-config.yaml` keeps the paths as the configuration spells them, so a re-run of the profile, by configuration or by `--profile`, rewrites them again for that profile.

A profile that links content from a source (see [Linked Profiles](#linked-profiles)) re-roots the same paths, and a destination that then lies inside a linked entry is provided by the link: `~/.claude/hooks/project-overrides/x.yaml` becomes `~/.claude/NAME/hooks/project-overrides/x.yaml`, which is the source's `hooks/` seen through the link, and the source's run wrote the file there. The dependent's run downloads nothing for it, leaves it out of its manifest's `files_written`, keeps its `[re-rooted]` row, and lists it under `Provided by links`, one `[linked]` row per destination naming the entry and the source profile (`~/.claude/NAME/hooks/project-overrides/x.yaml: hooks/ is linked from profile "SOURCE"`), in the installation summary and in `--dry-run`; Step 4 prints `Skipping` with the same text, and `Files to download` counts only the files the run writes. A destination outside every linked entry (`~/.claude/x.txt`) lands in the dependent's own profile, a re-rooted dependency command runs in the dependent's own run, and a profile that links only `projects` writes everything it re-roots into its own directories. A deselected entry inside a linked entry is left alone the same way, and the Step 24 refresh a source run starts applies all of this to each dependent again.

The installation summary and the completion summary both mark where the names came from: `Command names: my-env-1 [cli]` before the run and `Global command: my-env-1 registered [cli]` after it for the flag, `[env]` for the variable, `[yaml]` for the configuration. Under `--yes` nobody reviews the installation summary, so the completion summary is where a leftover `CLAUDE_CODE_TOOLBOX_COMMAND_NAMES` shows up. When the configuration defines components, the installation summary's `Replay:` line carries `--command-names` for names from the flag or the variable, so a replay installs the same profile.

##### Names another profile or program holds

Setup registers each command name as a wrapper in `~/.local/bin`, so before it writes anything (and in `--dry-run` too) it refuses a name that is already taken, whatever source the name came from:

- **Another profile's name.** Every isolated profile lists its names in `~/.claude/<primary>/manifest.json`. A name another profile lists is refused with the owning profile and its manifest in the message. To move an alias to a new profile, re-run the owning profile with a `--command-names` list that leaves the alias out (or `NAME,none` to drop every alias), then install the new profile. A re-run of the profile that owns the names keeps working, and a re-run that drops some of its aliases removes their wrappers from `~/.local/bin`, so the names are free again.
- **A program in `~/.local/bin`.** A file there under the name that setup did not create, such as the native Claude Code link `claude`, is refused with its path. On Windows, `name.exe`, `name.bat` and `name.com` count too, because the shells run them for the bare name. Choose another name, or move the file away if you no longer need it.

Setup compares a name with other profiles' names without regard to case, because Windows and macOS map both spellings onto the same wrapper files.

##### Re-running a profile

An update is the install command run again, and the primary name alone is enough. Three forms re-run an installed profile, and all three perform the whole install: the Claude Code binary (upgraded unless an installed profile pins a version), the dependency commands, the profile's content, its MCP registrations and settings:

```bash
uvx cc-toolbox setup my-env.yaml --command-names my-env-1   # by configuration plus the primary name
uvx cc-toolbox setup --profile my-env-1                      # by name alone: the configuration comes from the manifest
uvx cc-toolbox setup --profile base                          # the base profile
uvx cc-toolbox setup --profile all                           # every installed profile, the base first, each in its own run
```

```powershell
# Windows one-liner: iex (irm ...) takes no arguments, so use the variable; no configuration is needed
$env:CLAUDE_CODE_TOOLBOX_PROFILE='my-env-1'; iex (irm 'https://raw.githubusercontent.com/alex-feel/claude-code-toolbox/main/scripts/windows/setup-environment.ps1')
```

Each profile's manifest remembers the command names, the links (`link-dirs` and `link-from`, see [`link-dirs`](#link-dirs)) and the component choice (`--select`, `--with`, `--without`, or a picker choice) the install typed or took from the environment, and the configuration it was installed from. A profile that links content re-runs from its source's `resolved-config.yaml` rather than from a configuration of its own, and every run of the source re-runs it (see [Linked Profiles](#linked-profiles)). Per key, a re-run ranks its sources: a value typed for this run, an environment value for this run, the remembered value when its recorded origin is the flag or the variable, the configuration's own value, then the default. Values the configuration declares are therefore re-read on every run, and values you typed survive until you type them again. The installation summary and the completion summary mark each value `[cli]`, `[env]`, `[remembered]` or `[yaml]` (`[default]` for a profile selected by name whose configuration lists no names), and a remembered value that overrides a configuration value which changed since the install produces a warning naming both. A remembered component choice counts as supplied selectors, so the picker does not run; pass a selector to change it. The choice is checked against the components the configuration declares today: a remembered `--without` naming a component the configuration dropped is dropped itself, with a warning, and the manifest records the cleaned choice; a remembered `--select` or `--with` naming one stops the run with an error naming the manifest, because applying it would change what gets installed, and `--select` or `--with` passed explicitly (or `--select all`) replaces it.

`--profile NAME` takes no configuration, but accepts one: a configuration whose identity equals the manifest's (the same URL, or the same local file by resolved path) proceeds, any other goes through the switch guard below, whose message names the argument or `CLAUDE_CODE_TOOLBOX_ENV_CONFIG`. A `--command-names` value beside `--profile NAME` must start with `NAME`; it then sets the aliases. `--profile base` re-runs the base install and refuses a configuration that now declares `command-names`. `--profile all` lists every installed profile and, on Windows, decides administrator elevation once before anything else: when a profile's run needs it and the terminal is not elevated, the parent relaunches itself through UAC (without `--skip-install` the install of the machine binary counts as soon as one profile runs that binary or has no readable `resolved-config.yaml`, because every such profile that follows no source installs Claude Code, while a profile that links content leaves the install and its shared commands to its source unless `--run-all-commands`; with `--skip-install`, or when every profile runs a release of its own, which installs without administrator rights and needs them only for a missing Git for Windows, each profile's recorded configuration decides, a profile without a readable `resolved-config.yaml` counts as needing it, and the upgrade of a machine-wide Node.js installation counts once when a profile's run has the Node.js step), so no child opens a window of its own; `--no-admin` and `--dry-run` skip the decision. It then asks once (or takes `--yes`) and runs each profile -- the base first, then by name, every source before the profiles that link content from it -- as its own child process with `--yes`, this run's `--dry-run` and `--skip-install`, `--no-admin` (a dry run forwards only this run's `--no-admin`, so each child still reports what a real run would elevate for), and `--run-all-commands` and `--remove-leftovers` when this run was given them, with every `CLAUDE_CODE_TOOLBOX_*` argument twin except `CLAUDE_CODE_TOOLBOX_ENV_AUTH` and `CLAUDE_CONFIG_DIR` removed from the child's environment. Each child settles the Claude Code of its own profile: a profile with a [release of its own](#claude-code-binary) reads the release channel again (a `latest` profile moves to the release the pointer names now) and installs into its own `bin`, a profile that links content from it records the release its source's child just installed, and only a profile of the machine binary installs or upgrades the machine binary. No child asks again, so with `--remove-leftovers` the one question reads `Refresh these N profile(s) and remove their leftovers? [y/N]` and follows a line that names `--profile all --remove-leftovers --dry-run` as the preview. The children list no unrefreshed profiles and refresh no dependents, which the parent runs itself; the report at the end names each profile, its result and the `--profile` command that retries a failed one as its run ran (with `--skip-install` and `--remove-leftovers` when the run was given them; a profile whose run stopped because the Claude Code it runs is missing or does not run, whether its own release, its source's or the machine binary, gets the run that installs it: its own `--profile NAME`, or `--profile SOURCE` for a profile that leaves the install to its source, without `--skip-install` and, while `CLAUDE_CODE_TOOLBOX_SKIP_INSTALL` is set, after clearing it; see [`claude-code-binary`](#claude-code-binary)), and under each profile what its manifest records about its leftovers (see [Leftovers of earlier runs](#leftovers-of-earlier-runs)); in the window a UAC relaunch opened the run then waits for Enter under the same success or errors banner a single run shows, so the report stays on screen. It cannot be combined with a configuration (positional or `CLAUDE_CODE_TOOLBOX_ENV_CONFIG`) or a selector flag.

##### Guards before any write

Two guards hold a re-run back before anything is written, and `--dry-run` reports them with exit code 1 instead of a plan the real run would not execute:

- **An environment value that would rename a profile.** A `CLAUDE_CODE_TOOLBOX_COMMAND_NAMES` value that differs from the names an installed profile records needs consent: the run stops under `--yes` or without a terminal, and asks when a terminal is available. A typed `--command-names` value proceeds. A variable holding only the primary name selects the profile and changes nothing.
- **An environment value that would change a profile's links.** A `CLAUDE_CODE_TOOLBOX_LINK_DIRS` or `CLAUDE_CODE_TOOLBOX_LINK_FROM` value that differs from the links an installed profile records needs the same consent; a typed `--link-dirs` or `--link-from` value proceeds.
- **A different configuration for an existing profile.** The run lists the profile's [leftovers](#leftovers-of-earlier-runs) under `The previous configuration leaves behind:`, with the rows and notes of a run given `--remove-leftovers` (`[remove]`, or `[would be removed in Step 23]` under `--dry-run`, and why each other item stays), and names a daily update job the new configuration drops as `scheduled update job: <name> (removed in Step 25)`. It stops under `--yes` or without a terminal, or asks when a terminal is available. The message names what to undo: clear `CLAUDE_CODE_TOOLBOX_ENV_CONFIG` when the configuration came from the variable, drop the configuration argument when it was typed, then re-run with `--profile NAME`. `--switch-config` (`CLAUDE_CODE_TOOLBOX_SWITCH_CONFIG=1`) accepts the switch, and the run then removes the leftovers in Step 23 exactly as `--remove-leftovers` does: the ones earlier runs carried as well, each only while it still holds what the setup wrote, so a file you edited by hand stays and is no longer tracked, a `settings.json` item leaves on its own and never with its whole key, and a destination another profile records stays. The installation summary lists them the same way, and an isolated profile names a destination outside `~/.claude` it removes among its machine-wide writes. A run whose content download failed removes none of them; they stay recorded for the next run with `--remove-leftovers`. On a profile already installed from the configuration it is given, `--switch-config` accepts nothing and removes nothing. A relative local path and its absolute spelling are the same configuration.

After a run, the completion summary lists every other installed profile with its `--profile` command, because one run refreshes one profile and the dependents it refreshed itself. A child run (one `--profile all` starts, or a dependent a source's run refreshes) leaves that list to the run that started it, whose summary covers every installed profile. A version pin names the other installed profiles whose binary it holds or moves, and a `files-to-download` destination outside `~/.claude` that a profile of another configuration recorded from a different source is named before consent; an identical file on disk is left untouched.

##### Leftovers of earlier runs

When you edit a configuration in place (rename or drop an agent, a rule or a hook file, remove a `files-to-download` destination), the next run of each profile installed from it no longer writes some files an earlier run wrote. Every run of a profile that has a manifest compares what its earlier runs recorded with what the configuration installs now, and lists the difference as leftovers: profile files (agents, slash commands, rules, hook files and helpers, skill files, the system prompt, `files-to-download` destinations inside the profile), `files-to-download` destinations outside `~/.claude`, the MCP servers Step 13 registered, the top-level entries of the content directories that dependency commands installed (see [Dependency entries](#dependency-entries)), the Claude Code release file a profile ran as its own (see [Claude Code release files](#claude-code-release-files)), and, for the base profile, the values, list elements and hook groups Steps 14 and 18 wrote into `~/.claude/settings.json` (see [Base settings.json](#base-settingsjson)) and the OS environment variables Step 7 set (see [OS environment variables and MCP servers](#os-environment-variables-and-mcp-servers)). The installation summary and `--dry-run` show them under `Leftovers of earlier runs (this configuration no longer installs them):`, one row per item, marked with what the run finds there:

| Row                                                                   | What the run finds                                                                                                                                      |
|-----------------------------------------------------------------------|---------------------------------------------------------------------------------------------------------------------------------------------------------|
| `[leftover]`                                                          | The file, settings item, variable, MCP server, dependency entry or release file still holds what the setup wrote                                        |
| `[remove]`                                                            | The same, in a run given `--remove-leftovers`: Step 23 removes it (`[would be removed in Step 23]` under `--dry-run`)                                   |
| `[kept: still wired in <file> hooks.<Event>]`                         | A hook file that a settings file a session reads still runs, other than through a leftover listed here (`statusLine` for the status line)               |
| `[kept: stays with hooks/NAME, which is still wired]`                 | A dropped `hooks.helpers` module while a wired hook file under `hooks/` is one the run does not install, because it may import the module               |
| `[kept: recorded by profile X]`                                       | A destination outside `~/.claude` whose file another installed profile records too                                                                      |
| `[kept: still run by profile X until that profile is refreshed; ...]` | A Claude Code release file that profile X, which links content from this one, still runs (`profiles X, Y` for several)                                  |
| `[kept: in use by a running session]`                                 | A Claude Code release file a running process executes, or a copy of it a replace moved aside                                                            |
| `[cannot check: <why>]`                                               | A file, a shell file, the user environment, an MCP configuration file or another profile's manifest it cannot read, or running processes it cannot list |
| `[changed since written: left in place, no longer tracked]`           | Other bytes or something other than a file at the path, another value, entry or identity, disagreeing shell files                                       |
| `[already gone: no longer tracked]`                                   | Nothing at the path, a settings item no longer in the file, a variable no longer set, a server no longer registered                                     |
| `[now linked from profile X: no longer tracked]`                      | A file or dependency entry inside an entry this run links from profile X, so the path belongs to X                                                      |

Without the flag the run removes nothing: the block ends with `They stay in place.` and names `--remove-leftovers` (`CLAUDE_CODE_TOOLBOX_REMOVE_LEFTOVERS=1`), and the completion summary repeats the leftovers under `Leftovers left in place (N; --remove-leftovers removes them):` and `No longer tracked:`. With the flag, Step 23 removes them once the new configuration is in place and its settings files are written. Step 23 first looks at every leftover again, as the files and manifests stand at that moment: a link, a holder, a wiring, an edit or a removal that appeared after the summary decides. It drops a leftover this run wrote again, then removes the `settings.json` items that still hold what the setup wrote, with one write of the file (when `~/.claude/settings.json` is a symlink, such as one a dotfiles manager creates, the write edits the file it points to and the link stays, as every other settings write of the setup does), then each file and destination that still holds the bytes the setup wrote, and a skill directory the removal empties, then the OS environment variables with one call of the setup's OS environment writer, then the MCP servers, one `claude mcp remove` per scope, then the dependency entries an earlier run listed, and last the Claude Code release file the profile no longer runs. It reads each variable and server again after its removal, so a deletion that did not take counts as a failed removal. The completion summary lists `Leftovers removed (N):`, `Leftovers left in place (N):` and `No longer tracked:`. When a removal fails, the leftover stays recorded, the errors block names it under `The following leftovers could not be removed (they stay recorded):` with the `--profile NAME --remove-leftovers` retry, and the run exits with code 1. When a content download of the run failed, Step 23 removes no leftover, because the files the configuration installs in their place may be missing: the run prints `Leftovers not removed: content downloads failed`, and the next run with the flag removes them.

Step 23 removes a hook file under `hooks/` only when no settings file a session reads names it in a hook `command`, an element of a hook's `args` or the `statusLine` command, by its absolute path or below a home token: `~`, `$HOME`, `${HOME}`, `"$HOME"`, `$env:USERPROFILE` or `%USERPROFILE%`, followed by `/` or `\`, so a hook you wired by hand as `uv run ~/.claude/hooks/old.py` keeps `old.py`. Those files are `~/.claude/settings.json` and `settings.local.json` for the base profile, `config.json` and `settings.json` for an isolated one, and the `config.json` and `settings.json` of every profile that links `hooks/` from this one, which spell the path below their own directory. Before you confirm, the summary reads an isolated profile's `config.json` as Step 18 rebuilds it from the configuration and the selected components. A dropped `hooks.helpers` module is wired nowhere, because the scripts beside it import it, so it stays while a settings file still wires a file under `hooks/` that this run does not install: a leftover script, also one you edited since the setup wrote it or one that only a profile linking `hooks/` from this one still runs, or a file you put there yourself. A script the configuration installs holds nothing, because Step 17 writes it as the configuration ships it, over your edit too, and that script imports no helper the configuration dropped. The manifest marks each helper (`hook_helper: true` in `files_written` and in the leftovers it carries), and the summary, `--dry-run` and Step 23 read the folder alike, the hook files this run installs and the scripts of components the run deselects left out, because Step 17 writes the first and Step 23 deletes the others before it looks at the leftovers; a dropped helper leaves with the first run with the flag whose settings files wire no other file of the folder. A dropped hook script that nothing wires leaves on its own. A profile that links `hooks/` wires the old script until Step 24 refreshes it, so the next run with `--remove-leftovers` removes it. The base `settings.json` keeps every hook group an earlier configuration wrote, because Step 18 merges the new groups beside the old ones, so the group that runs a hook file the configuration renamed is itself a leftover: with the flag Step 23 removes the group before it looks at the hook files, so the group and the file leave in the same step. Every run, with the flag or without it, checks a hook file against the base `settings.json` as a run with the flag leaves it: with what the configuration writes now merged in, so a status line the configuration points at another file no longer keeps the old one, and without the settings leftovers the flag removes (a hook group, the hooks the setup wrote inside a group you changed since, the status line), so a hook file only such a leftover runs is a leftover too, and so is a dropped helper beside it while no file the run does not install is wired. The summary marks the group and the file `[leftover]` without the flag and `[remove]` with it, so the rows a run without the flag marks `[leftover]` are exactly what the flag removes. Without the flag nothing leaves: the group keeps running the file, and no session meets a missing script. A hook group you added yourself, a status line you changed that still runs the file, and a profile that links `hooks/` from this one keep the file.

###### Base settings.json

The base `settings.json` is shared: Claude Code, you and the setup all write into it, and Steps 14 and 18 merge what the configuration declares into it rather than replacing it. So the manifest records each item the setup wrote, with the sha256 of its JSON and never the value itself: each value (a string, number, boolean or empty object, such as `model` or `env.FOO`), each element of a list (such as one `permissions.allow` rule), each hook group (one matcher group of a `hooks.<Event>` list, with the sha256 of its matcher and of each of its hooks), and the status line, recorded whole as one value (its `type`, `command`, `padding` and `refreshInterval` together, without a member the configuration declares `null`). Step 18 writes the status line whole too: the object the configuration builds replaces the one in the file instead of merging into it, so a member a later configuration leaves out is gone after the next run, and a member you or `/statusline` changed or added is replaced on every run that declares `status-line`. An item the configuration no longer writes is a leftover; a value it still writes at the same path, whatever the value, is not. Nothing the configuration declares `null`, and nothing below such a key, is a leftover either, because Step 14 (for `user-settings`) or Step 18 (for `status-line` and `hooks`) deletes it: `env: {FOO: null}` deletes that value, `availableModels: null` and `permissions: {ask: null}` delete the whole list, `env: null` deletes every variable, `status-line: null` deletes the whole status line, `padding: null` or `refresh-interval: null` inside `status-line` deletes that one member of a status line the configuration still writes, and `hooks: null` deletes every hook group, so no group keeps a hook file the configuration no longer installs and `--remove-leftovers` removes that file in the same run. A configuration that pins `claude-code-version` writes the update controls into `env` in place of an `env: null`, so that `null` deletes no variable, and each variable an earlier run wrote there stays a leftover. Rows name the file and the item, a list element with its JSON and a hook group with its matcher and the number of its hooks, never a value: `<home>/.claude/settings.json: model`, `... permissions.allow element "Bash(rm *)"`, `... hooks.PreToolUse group matcher "*" (2 hooks)`.

A value is removed while it equals what the setup wrote and reported as changed otherwise; the status line leaves whole while every member still holds what the setup wrote, and once you or Claude Code (`/statusline`) changed any member since the last run that wrote it, the whole status line stays, reported as changed and no longer tracked; a list element is removed while the list holds it; a hook group is removed whole while the event holds it unchanged. When you or Claude Code changed the group since, Step 23 removes from the groups with its matcher only the hooks the setup wrote and leaves the rest (`(1 hook inside a group changed since written)`), and never touches a group this run writes. A container that a removal empties is removed with it; any other key stays. An item that equals what the setup wrote counts as the setup's even when you also hold it in the same form, so it leaves with the flag. The three Claude Code update controls (`DISABLE_AUTOUPDATER`, `DISABLE_UPDATES`, `CLAUDE_CODE_IDE_SKIP_AUTO_INSTALL` in the `env` object) are never recorded and never leftovers: the version pins decide them. A selection that splits a matcher group (a remembered `--without` that drops one of two hooks on the same matcher) writes a group of its own, which is no leftover. An isolated profile's `config.json` is rebuilt each run and leaves nothing behind.

###### OS environment variables and MCP servers

A base run records each OS environment variable Step 7 sets, with the sha256 of its value. Step 7 writes a variable to the Windows user environment (`HKCU\Environment`), or to the toolbox block of every shell configuration file the setup writes on Linux and macOS (`~/.bashrc`, `~/.zshenv`, `~/.config/fish/config.fish` and the others), and a re-run reads it back from the same place. Once the configuration no longer declares a variable, the run lists it while it holds the value the setup wrote, as `OS environment variable: NAME`; another value, or shell files that disagree, count as changed. A variable the configuration declares with `null` is no leftover, because Step 7 deletes it. Step 23 removes a variable only where Step 7 wrote it: the Windows user environment, or on Linux and macOS the variable's line in the toolbox block of each shell file and the Fish universal variable. A line you wrote yourself outside the toolbox block stays, unlike a `null` entry, which deletes every line that sets the variable. An isolated profile sets only the three update controls in the OS environment, which are never recorded, so it records no variable.

Every run records each MCP server Step 13 registers at a CLI scope (`user`, `local` or `project`), with the sha256 of the entry the CLI stored there, and only when that entry equals what the configuration declares: a registration that failed, or an entry you made by hand under the same name, never counts as the setup's. A server the configuration no longer declares at any scope is listed per scope while that scope holds the recorded entry, as `MCP server: NAME (scope: user)`; a `profile`-scope server lives in the profile's `mcp.json`, which Step 13 rebuilds each run. Step 23 removes one with `claude mcp remove --scope SCOPE NAME`, in an isolated profile's `CLAUDE_CONFIG_DIR`, and reads the scope again; without a `claude` command the removal fails and the server stays recorded. Removing an `http` or `sse` server also deletes the OAuth tokens the CLI keeps for it. The `local` and `project` scopes belong to the directory the run starts in, so a run started in another directory finds them gone and stops tracking them. An isolated run given the flag names a `project`-scope removal under `Machine-wide writes`, because it edits the working directory's `.mcp.json`.

###### Claude Code release files

A profile that runs a Claude Code release of its own ([`claude-code-binary: profile`](#claude-code-binary)) keeps it at `<profile>/bin/claude` (`claude.exe` on Windows), and its manifest records the file with its identity: the device and file ID the file system gives it, its size and its modification time, never a digest of its bytes. Once the profile no longer runs that file as its own, because its configuration runs the machine binary, because it now links content from a source and runs the source's release, or because another configuration takes it over, the file is a leftover, listed as `Claude Code release <version>: <path>`. A configuration that runs the profile's own release again takes the file back, so it is no leftover. A profile that links content from another one never lists the source's file: it runs that file, and the source owns it.

The file stays, with the reason in its row, while another installed profile's manifest records it as the release it runs (`kept: still run by profile X until that profile is refreshed; a later run with --remove-leftovers removes it`): a profile that links content from this one runs this file until Step 24 refreshes it from the new configuration. Step 23 looks at the file before Step 24 runs, so the run that refreshes X keeps the file, and your next run with `--remove-leftovers` removes it. The completion summary, the manifest and the `--profile all` report give the same reason. It stays while a running process executes the file or a copy of it a replace moved aside (`kept: in use by a running session`), so a session started from the profile keeps its release, and the next run with the flag after the session ended removes it. The setup lists the file each running process was started from to tell: `/proc` on Linux, the path the kernel records when a process starts (`KERN_PROCARGS2`) on macOS, `Win32_Process` through PowerShell on Windows. A process counts only for the name it was started from, so a session of another profile that shares the same release through a hard link does not hold this profile's file. When that listing fails, or the setup cannot read another installed profile's manifest, the file stays (`cannot check: ...`). A file kept for any of these reasons is no failed removal, and the run exits 0. The run reports a file whose identity changed, because something wrote or replaced it since, as changed and stops tracking it.

With the flag, Step 23 removes the file last: first the copies a replace moved aside beside it (`claude.exe.old`, `claude.exe.old.1` and so on, which only Windows leaves), then the file, then the `bin` directory when the removal left it empty; a `bin` directory that holds anything else stays. When Step 23 cannot remove a copy, it leaves the file in place and recorded, and the run reports a failed removal and exits with code 1. Two full profiles that share one release through a hard link each remove only their own name of the file: the other profile keeps its file, and its identity stays what its manifest records.

###### Dependency entries

A dependency command can install into the profile's content directories, as `npx skills add <source> -g -a claude-code --copy` does into `skills/`. Step 6 lists the top-level entries of each content directory (`skills`, `agents`, `commands`, `rules`, `hooks`, `output-styles`, `prompts`) before and after each command, and credits the command with the entries it created and with the existing ones it changed: a new file ID or birth time, a file written again, or a direct child added, removed or written. It skips a content directory that is a link, from this run's `link-dirs` or on disk, because a command writing there writes into the link's target. The manifest records the entries under `dependency_entries`, per command as the configuration spells it, each with its identity: the sha256 of its device, file ID and birth time, or of its inode change time on Linux, where Python reads no birth time.

A command that failed, or that changed no entry that existed before it ran, keeps the entries an earlier run recorded for it, because it may install only what is missing. A command that changed an existing entry installs everything it installs anew, as a skills installer in copy mode does, so the earlier entries it left alone are no longer its own. An earlier entry that no command of this run credits and that still holds its recorded identity is a leftover: Step 6 lists it, and the completion summary shows it under `Dependency entries listed now (N; --remove-leftovers removes them on a later run):`. The run never records or lists an entry that holds a file the configuration installs itself, or one a link reaches. In the other direction, a profile file an earlier run installed that lies inside an entry a command of this run is credited with, or at its path, belongs to that command now, as when a skill moves from `skills:` to a dependency command: the run stops tracking it (`installed again by a dependency command`) and never removes it.

The run that lists an entry never removes it, even with `--remove-leftovers`, because you confirmed a summary printed before Step 6 found it. The next run lists it before you confirm, as `dependency entry: <path> (from: <command>)`, and with the flag Step 23 removes it last, after the MCP servers, while it keeps its identity: a link goes without its target, a directory with its content, a file alone. That run keeps the entry (`kept: its dependency command failed in this run`) when the command that installed it failed, and stops tracking it when a command of this run installed it again (`installed again by a dependency command`), when its identity changed, or when it is gone.

The run sees what changed around each command, not what the command meant to do, which sets four limits. `--dry-run` runs no command, so it cannot preview the entries Step 6 would list. An installer that updates some of its entries and leaves the unchanged ones alone counts as recreating everything, so the ones it left alone are listed, and a later run with the flag removes them, until the installer creates them again. On Linux, adding, removing or renaming a file directly inside a listed entry, or changing its permissions, changes the inode change time, so the entry drops out of tracking and stays; on Windows and macOS a file edited inside a listed entry leaves its identity alone, and the entry still leaves with the flag. Where the file system keeps no birth time, an entry deleted and created again within one timestamp tick under a reused file ID, with the same direct children, counts as untouched.

A run that starts other runs hands the flag to each of them in its arguments, because a child's environment carries no argument twin: `--profile all` passes it to every profile, a source's Step 24 to every profile that links content from it, and a dependent's refresh of its stale source to that source, whose Step 24 passes it on. Each profile then removes its own leftovers in its own Step 23, and the `Dependents` and `Source refresh` blocks of the installation summary show the flag in the command each child runs. A child that fails is named with a retry command that carries the flag too (`retry with --profile NAME --remove-leftovers`), whether `--profile all`, a source's Step 24 or the refresh of a stale source started it. The report at the end of `--profile all` reads each profile's manifest after its run exits. With the flag it lists `- leftovers removed (N):` and `- leftovers left (N):` under the profile, each left item with why it stays (`kept: ...`, `cannot check: ...`, `could not be removed`), and its headline names a skipped removal (`not removed: content downloads failed`). A record older than the `--profile all` run comes from a profile whose run stopped before Step 20, so the report shows only the leftovers it still records (`recorded by an earlier run`). Without the flag, a profile gets the line `- N leftover(s); remove them with --profile NAME --remove-leftovers` when its run recorded leftovers that command removes: those with no reason to stay (a renamed base hook file and the `settings.json` hook group that still runs it among them, counted as two), a removal that failed, and the dependency entries Step 6 listed. The leftovers its run kept follow under `- leftovers kept (N):`, each with why it stays (`kept: ...`, `cannot check: ...`), so a profile whose only leftovers are kept, such as a dropped hook helper while a script you put beside it is still wired, gets no command. After `--dry-run` the report reads no manifest, because the children wrote nothing; each child's own summary shows what it would remove.

A [scheduled run](#scheduled-profile-updates) only lists leftovers, in its log. When the environment the scheduler hands the job sets `CLAUDE_CODE_TOOLBOX_REMOVE_LEFTOVERS=1`, the run switches it off with the warning `Leftovers are only listed in a scheduled run; remove them with --profile NAME --remove-leftovers.`, and its leftovers block ends with the same advice. A `command` the `auto-update` key names runs as you wrote it, in the job's environment, so a setup that command starts honors `CLAUDE_CODE_TOOLBOX_REMOVE_LEFTOVERS=1` like a run you start by hand.

The manifest keeps every leftover of the first eight rows, and every later run lists it again until Step 23 removes it, the configuration installs it again, or the item changes, disappears or comes under a link; the run reports the last three once and drops them. A file of a component you deselect in the same run is no leftover: it shows as a `[REMOVE]` row of the deselection plan, and Step 23 removes it. A configuration switch accepted with `--switch-config` removes the leftovers as the flag does (see [Guards before any write](#guards-before-any-write)).

The setup tracks a file only when it wrote the bytes itself. After a failed content download, a run records a file's digest only when it equals the digest the previous run recorded, because the bytes at that path may be what the failure left. For a manifest without a `leftovers` field the run prints one note: `Profile "NAME" was installed by a release that recorded no leftovers; they are tracked from this run on.` A `files_written` entry that is not a `path` and `sha256` record, or whose `sha256` is `null`, is never a leftover, so for a manifest whose profile files carry no digest the run lists only the destinations outside `~/.claude` its records name.

##### Profile manifests

Every toolbox-managed profile records its install in `manifest.json` (`~/.claude/manifest.json` for the base profile, `~/.claude/<primary>/manifest.json` for an isolated one) and the configuration it installed in `resolved-config.yaml` beside it: the resolved, component-selected configuration without `command-names`, so the same configuration renders the same bytes whichever profile installed it. The manifest fields: `name` (the primary command name, `null` for the base profile), `version`, `claude_code_version` (the pin), `config_source` (the resolved absolute path or URL), `config_source_url`, `config_source_type`, `config_identity` (the source as compared across runs), `config_digest` (the sha256 of `resolved-config.yaml`), `installed_at`, `command_names`, `components` (the `select`, `with` and `without` values as typed, or `null`), `link` (the linked entries, the source and the origin of each; an empty entry list for a `--link-dirs none` typed or taken from the environment, which later runs remember; `null` for a profile that links nothing without such a value), `origins` (per key: `cli`, `env`, `yaml` or `default`), `yaml_values` (the configuration's own `command_names`, `link_dirs`, `link_from` and default `components` at install time), `machine_wide_destinations` (`files-to-download` destinations outside `~/.claude`, each with its source and sha256), `os_env_written` (each OS environment variable a base run set, a `name` with the `sha256` of its value; empty for an isolated profile), `settings_written` (what Steps 14 and 18 wrote into the base `settings.json`: one record per value, list element and hook group, each with its `kind` (`setting`, `setting-element` or `hook-group`), its `path` as the list of keys and its `sha256`, a hook group also with the sha256 of its `matcher` and of each of its hooks in `entries`; empty for an isolated profile), `mcp_servers` (each server's `name`, its `scopes`, and in `sha256` per CLI scope the sha256 of the entry the CLI stored, `null` when the scope holds no entry equal to the declaration), `files_written` (each profile file with its profile-relative `path` and the `sha256` of the bytes the run wrote, `null` when the run cannot vouch for them), `dependency_entries` (each dependency command that installed into the content directories, as its `command` with its `entries`, each a profile-relative `path` such as `skills/foo` with its `identity`), `auto_update` (the daily update job, or `null`), and `leftovers` (see [Leftovers of earlier runs](#leftovers-of-earlier-runs): `run_at`, the `items` the next run lists again, each with its `kind`, `path` and `sha256` (a `settings.json` item in the shape of `settings_written`, a variable with its `name` in place of a `path`, a server with its `name` and `scope`, a dependency entry with its `command` and its `identity` in place of a `sha256`), the `dropped` labels with the reason each was dropped, the `kept` labels, each with the `reason` the item stays (`kept: ...` or `cannot check: ...`), and what Step 23 did: the `removed` and `failed` labels, and `skipped` with the reason it removed nothing, else `null`; Step 20 writes the field before Step 23, which then replaces it). A manifest written without `config_identity` is matched by its `config_source_url` when present and otherwise by its resolved `config_source`; when a relative local source cannot be resolved from another directory, the first re-run records the identity of the configuration it is given, with an info line, instead of refusing.

#### `base-url`

Base URL for resolving relative resource paths (agents, commands, skills, hooks, and other files).

- **Type:** `str | None`
- **Default:** `None`
- **Validation:** Must start with `http://` or `https://`
- **Inheritance:** Standard override (child replaces parent). Each level's `base-url` applies to that level's own resource paths during inheritance resolution. A child `base-url` does **not** retroactively affect parent resource paths -- see [Resource Path Resolution in Inheritance](#resource-path-resolution-in-inheritance).
- **Example:** `base-url: "https://raw.githubusercontent.com/org/repo/main"`

#### `inherit`

URL, local path, or repository config name to inherit from. Accepts a single string or a list of strings/structured objects for composition chains.

- **Type:** `str | list[str | {config: str, merge-keys: list[str]}] | None`
- **Default:** `None`
- **Single string:** Standard recursive inheritance (child overrides parent). Use `merge-keys` to selectively merge.
- **List of strings/objects:** Flat composition chain (left-to-right). Each entry's own `inherit` and `merge-keys` are stripped. Per-entry merge-keys specified via structured `{config: ..., merge-keys: [...]}` entries in the leaf. See [List Inherit (Composition Chains)](#list-inherit-composition-chains).
- **Validation:** Cannot be empty, no null bytes. Lists must be non-empty with all entries as non-empty strings or valid structured objects.
- **Max depth:** 10 levels
- **Circular dependency detection:** Automatic
- **Inheritance:** Not applicable (structural meta-key consumed during resolution)
- **Example:**

```yaml
# Single string (standard recursive inheritance)
inherit: "https://raw.githubusercontent.com/org/repo/main/base.yaml"
# or
inherit: "./base-config.yaml"
# or
inherit: "base-config"  # fetched from artifacts-public repo

# List (composition chain)
inherit:
  - base.yaml
  - extensions.yaml

# List with per-entry merge-keys (structured entries)
inherit:
  - base.yaml
  - config: extensions.yaml
    merge-keys:
      - agents
      - rules
```

See [Configuration Inheritance](#configuration-inheritance) for details.

#### `merge-keys`

List of top-level keys that should be merged (extended from parent) rather than replaced during inheritance resolution. Only effective when `inherit` is also specified.

- **Type:** `list[str] | None`
- **Default:** `None`
- **Valid values:** `dependencies`, `agents`, `slash-commands`, `rules`, `skills`, `files-to-download`, `hooks`, `mcp-servers`, `global-config`, `user-settings`, `os-env-variables`, `components`
- **Validation:** Non-eligible keys produce an error. Non-empty `merge-keys` without `inherit` produces a validation error because `merge-keys` controls merge semantics during inheritance resolution and has no effect without a parent configuration to merge from. An empty `merge-keys` list without `inherit` is permitted (treated as a no-op).
- **Stripped from output:** Yes (like `inherit`)
- **Inheritance:** Not applicable. Evaluated at each inheritance level independently; not inherited or accumulated across levels.
- **Example:**

```yaml
inherit: base.yaml
merge-keys:
  - agents
  - mcp-servers
  - dependencies
  - hooks
```

See [Selective Merge (merge-keys)](#selective-merge-merge-keys) for details.

### Installation Control

#### `claude-code-version`

The Claude Code release to install. [`claude-code-binary`](#claude-code-binary) decides what it pins: with `machine` (the default), the machine binary the bullets below describe; with `profile`, the isolated profile's own release.

- **Type:** `str | None`
- **Default:** `None`
- **Special value:** `"latest"` (case-insensitive) installs the latest available version (same as the default behavior) -- except while another installed profile pins a version (or a profile manifest cannot be read), when the installed Claude Code is kept at its version (see [Several Profiles on One Machine](#several-profiles-on-one-machine)). With `claude-code-binary: profile`, `"latest"` (or no value) means the release the release channel's `latest` pointer names, and the setup reads the pointer again at every run of the profile.
- **Validation:** Must be `"latest"` or valid semver (`X.Y.Z` with optional pre-release and build metadata). With `claude-code-binary: profile`, only `"latest"` or an exact release `X.Y.Z` from `2.1.118` on: the setup refuses any other value before it asks the release channel or writes anything, also under `--dry-run`.
- **Note:** Works with both native (via direct binary download from Google Cloud Storage) and npm installation methods. If the requested version is not found via GCS, the installer falls back to the native installer with the latest version
- **Auto-update management:** When a specific version is set, update controls are automatically injected into multiple targets so that neither the background auto-updater nor a manual `claude update` or `claude install` moves Claude Code off the pinned version. When `"latest"` is used or the key is absent, the controls are removed -- including `DISABLE_AUTOUPDATER` and `DISABLE_UPDATES` set by hand outside the toolbox -- while controls the YAML declares are preserved, unless another installed profile still pins a version, in which case the machine-global controls stay in force. With `claude-code-binary: profile`, the profile's own `.claude.json` and `config.json` hold its release, whatever the version names, and the run removes the OS-level controls as an unpinned run does. See [Automatic Auto-Update Management](#automatic-auto-update-management) for details.
- **IDE extension management:** When a specific version is set, IDE extension auto-install is disabled and the matching extension version is installed into detected VS Code family IDEs. A profile with `claude-code-binary: profile` installs no extension. See [Automatic IDE Extension Version Management](#automatic-ide-extension-version-management) for details.
- **Inheritance:** Standard override (child replaces parent)
- **Example:** `claude-code-version: "1.0.128"` or `claude-code-version: "latest"`

#### `claude-code-binary`

Which Claude Code an isolated profile runs: the machine's one Claude Code binary (normally `~/.local/bin/claude`, or an npm or winget installation), or a release of its own.

- **Type:** `str | None`
- **Default:** `None`, which runs the machine binary
- **Values:** `machine` runs the machine binary, as a configuration without the key does. `profile` gives the profile its own release at `<profile>/bin/claude` (`claude.exe` on Windows): the release `claude-code-version` names, or the release channel's latest release when `claude-code-version` is `"latest"` or absent.
- **Validation:** The setup stops with an error on any other value. With `profile`, it also stops before it asks the release channel or writes anything, under `--dry-run` too, when:
  - the run installs the base profile, which has no launcher to start a release of its own: add `--command-names` (or `command-names`), or set `claude-code-binary: machine`
  - `claude-code-version` is neither `"latest"` nor an exact release `X.Y.Z`, the only shape the release channel names
  - `claude-code-version` names a release older than `2.1.118`, the first release that honors `DISABLE_UPDATES`, which keeps the profile's release from updating itself
  - `user-settings.env` sets `DISABLE_UPDATES` or `DISABLE_AUTOUPDATER` to a value that switches the control off (`"0"`, `"false"`; a null deletes the entry and passes): remove the entry, or set `claude-code-binary: machine`
- **Release resolution:** Before the installation summary, the setup runs the profile's binary with `--version` to learn which release it holds, then asks the release channel only what the run needs: the `latest` pointer for `"latest"`, and the manifest of a release the profile does not hold yet. When the setup cannot read the latest release, a profile that holds a release keeps it and the setup prints a warning; for a profile that holds none, the setup stops before the summary. For an exact release the profile does not hold, the setup stops before the summary when the channel answers that the release does not exist or has no build for this machine. When the channel cannot be read at all (a network failure, any answer other than "not found"), a profile that holds a release that runs goes on: the summary names a download of unknown size with a warning, and Step 1 tries the download; a profile that holds none stops before the summary. A certificate that fails verification leaves the channel readable: the setup prints `SSL certificate verification failed, trying with unverified context`, reads the channel over an unverified connection, and plans as usual. A profile that links content from another profile asks the channel nothing, and neither does a run with `--skip-install`.
- **Installation:** Step 1 runs the Claude Code installer for the profile alone. The installer prepares the machine as it does for every install (Git for Windows and the PowerShell execution policy on Windows, `~/.local/bin` on your PATH) and puts the release into `<profile>/bin`, downloading it only when the file does not hold that release yet. When another full profile already runs that release from a file whose size and sha256 match the release channel's manifest, Step 1 makes the profile's file a hard link to that file instead of downloading the release again, so both profiles share one copy on disk; when the file system cannot make the link (another volume, or a file system without hard links), the release is downloaded. The machine binary stays exactly as it was, and Step 2 installs no IDE extension. When the download fails while the profile holds a release that runs, the profile keeps running that release: the run finishes, lists the failure with the `--profile NAME` command that retries it, and exits 1. A failed first install stops the run at Step 1. With `--skip-install`, Step 1 only checks the profile's file. When the file is missing or does not run, Step 1 stops the run and names the command that installs the release: the same command without `--skip-install`. That command is `--profile NAME` only for a profile already installed from this configuration, because a first install has no manifest yet and, after `--switch-config`, `--profile NAME` runs the previous configuration. When `CLAUDE_CODE_TOOLBOX_SKIP_INSTALL` turned `--skip-install` on, the message also tells you to clear that variable first, because the command it names skips the installation too when you run it from the same shell; the same holds for the run of a profile that `--profile all` or the refresh of a stale source starts with the variable set. When such a parent run reports a profile whose run stopped because the release it runs is missing or does not run, a profile whose configuration has just switched to its own release included, it names the run that installs that release (the profile's own `--profile NAME`, or `--profile SOURCE` for a profile that links its content) with the child's `--run-all-commands` and `--remove-leftovers` but without `--skip-install` and, while the variable is set, after clearing it. It retries a profile that failed for any other reason as the child ran, `--skip-install`, `--run-all-commands` and `--remove-leftovers` included, so the retry does no work the failed run skipped and leaves no work to a source that the failed run did itself. The profile's manifest records the release it runs in its `claude_code_binary` field (the release, the request, the file and the profile that installs it), and its `launch.sh` starts that file.
- **Launcher:** The profile's `launch.sh` starts the release by its path and puts its `bin` directory first on `PATH` (on Windows also on `ORIGINAL_PATH`, from which the Git Bash login shell of the session's Bash tool rebuilds `PATH`), so a `claude` that a hook, a script or the Bash tool starts is the same release. It also lists the directory in `CLAUDE_CODE_TOOLBOX_PROFILE_RELEASE_DIRS`. The launcher of a profile that runs the machine binary, started inside such a session, even through several nested ones, leaves every listed directory out of `PATH` before it starts Claude Code, so it runs the machine binary and its own session finds no release of another profile; an entry you put on `PATH` yourself stays. It also gives `DISABLE_AUTOUPDATER`, `DISABLE_UPDATES` and `CLAUDE_CODE_IDE_SKIP_AUTO_INSTALL` back the values they had in the terminal that started the outermost own-release session, whose launcher records them in `CLAUDE_CODE_TOOLBOX_CALLER_<NAME>` before it exports its own, so the machine-binary session updates as it does when you start it from that terminal: a control the terminal did not have is unset, and one a machine pin set in the OS environment keeps its value.
- **Profiles that link content:** A profile that links content (any content entry) from a source with `claude-code-binary: profile` runs the source's file, in every run, `--run-all-commands` included: it asks the release channel nothing and installs no release of its own, and its launcher names the source in the remedy for a missing file. When the source's file is missing, or the source's manifest records no release the setup can read, the run stops and names `--profile SOURCE`; when the source's file is missing and `CLAUDE_CODE_TOOLBOX_SKIP_INSTALL` is set, it also tells you to clear that variable first, because the source's run would skip the install too.
- **Summary:** The installation summary and `--dry-run` name the release, its download size (`installed`, `hard link from profile "NAME"` for a release another full profile already holds, or `download of unknown size` when the channel could not be read) and its path, for example `Claude Code: 2.1.332 for this profile only (claude-code-binary: profile; latest resolves to 2.1.332; download 403.1 MB) -> /home/you/.claude/canary/bin/claude`, followed by `Machine Claude Code binary: left unchanged`. A profile that links content shows `Claude Code: 2.1.332, the release of profile "canary" (claude-code-binary: profile) -> /home/you/.claude/canary/bin/claude`. Under machine-wide writes, a profile that owns its release lists the installer's machine preparation instead of a machine binary install.
- **Shared session history:** A `projects` link (see [`link-dirs`](#link-dirs)) shares a profile's sessions and auto-memory with another profile, so `/resume` in each lists the sessions of both. A profile that links content from its source as well runs the Claude Code its source runs, its release file when it has one, so the two ends always run one release. A profile that links `projects` alone runs its own Claude Code: when either end runs a release of its own, the two can run different releases, and a session a newer release wrote may not resume in an older one. The installation summary and `--dry-run` of a run at either end then name the link and the Claude Code each end runs under `ATTENTION`, for example `Shared session history: profile "canary" links projects from profile "base"; "canary" runs its own Claude Code release, "base" runs the machine's Claude Code binary: /resume in either lists the sessions of both, and a session a newer Claude Code release wrote may not resume in an older one`. Two ends that both run the machine binary get no line, and neither does a profile that links content from its source.
- **Inheritance:** Standard override (child replaces parent). A profile that links content from another profile applies that profile's configuration, this key included.
- **Example:** `claude-code-binary: profile` with `claude-code-version: "latest"`

#### `install-nodejs`

Install Node.js LTS before processing dependencies, and keep an installed Node.js on the newest release of its LTS line. Used when MCP servers or tools need Node.js but Claude Code itself was installed natively (without Node.js).

- **Type:** `bool | None`
- **Default:** `None`
- **Installation:** Without a Node.js 18.0.0 or newer, Step 5 installs Node.js, and the installation summary, `--dry-run` and the machine-wide writes of an isolated run name what it installs on the platform. On Windows, it installs winget's `OpenJS.NodeJS.LTS` package, falling back to the official installer of the newest LTS release. On macOS, it installs Homebrew's formula of the newest supported LTS line that Homebrew carries, `node@<major>` (Homebrew publishes a line's formula some time after the line becomes LTS, and its unversioned `node` formula follows the newest release rather than an LTS line): the setup reads the release schedule and Homebrew's formula of each supported line (`https://formulae.brew.sh/api/formula/node@<major>.json`), newest first, installs Homebrew first when `brew` is missing, installs and links the keg-only formula, and falls back to the official installer package of the newest LTS release; when the schedule or a formula cannot be read, or Homebrew carries none of the supported lines, it installs only that package and the summary says why. On Debian and Ubuntu, it installs the `nodejs` package of the NodeSource LTS repository. Other Linux distributions get no installation, so the setup stops at Step 5. The check does not cover Claude Code npm compatibility.
- **Upgrade within the LTS line:** With a Node.js already installed, the setup reads the Node.js release index (`https://nodejs.org/dist/index.json`) and release schedule (`https://raw.githubusercontent.com/nodejs/Release/main/schedule.json`) before the installation summary. When the installed release line is a supported LTS line (its LTS date has passed and its end-of-life date has not) and a newer release of that line exists, Step 5 upgrades Node.js to that exact release through the channel that owns the installation, then checks the release `node --version` reports:
  - Windows, the official installer in `%ProgramFiles%\nodejs` (the installer winget's `OpenJS.NodeJS.LTS` runs too): `winget upgrade --id OpenJS.NodeJS.LTS -e --version <release> --source winget --accept-package-agreements --accept-source-agreements --silent --disable-interactivity`, pinned to the release so winget never moves to another line, falling back to the release's official MSI.
  - macOS, Homebrew's `node@<major>`: `brew upgrade node@<major>`; the official installer package (`/usr/local/bin/node`): the release's `.pkg` through `sudo installer`.
  - Debian and Ubuntu, the NodeSource `nodejs` package: `sudo apt-get update`, then `sudo apt-get install --only-upgrade -y nodejs`.
- **Elevation and sudo:** The Windows installation is machine-wide, so the setup lists its upgrade among the reasons for the UAC prompt and in the `--dry-run` report of those reasons. A run without administrator rights (`--no-admin` from a non-elevated terminal) skips the upgrade and warns with the command to run from an elevated terminal; its installation summary and `--dry-run` name the skip and the command on the Node.js row, and an isolated run lists no machine-wide write for the skipped upgrade. Where a command needs sudo and sudo cannot prompt (no terminal, no cached credentials), the setup skips it and warns with the command. Neither skip changes the exit status.
- **Channels that trail nodejs.org:** Homebrew and the NodeSource repository install the newest release they hold, which can trail the release index for a while; the setup reports what they installed and does not count that as a failure.
- **Left unchanged, with a warning:** a Node.js a version manager manages (nvm, nvm-windows, fnm, Volta, asdf, mise; the warning names the manager's own command for the newest release of the line), an installation the setup does not recognize (any other location, a distribution's own `nodejs` package, Homebrew's unversioned `node` formula), an odd-numbered or end-of-life release line or a line that is not LTS yet (the warning names the active LTS line), and any run that cannot read the release index or schedule. None of these changes the exit status.
- **Newer LTS line:** When a newer LTS line is active, the installation summary and Step 5 name it in one line, such as `Node.js 26 is the active LTS line; 24 is supported until 2028-04-30`; the setup never moves Node.js to another line.
- **Reporting:** The installation summary and `--dry-run` show `Node.js: X -> Y through <channel>` or why nothing changes, an isolated run also lists the installation, or the upgrade Step 5 performs, among its machine-wide writes, and the completion summary repeats the outcome. When an upgrade fails and the previous Node.js still runs, the run continues, the error block lists the upgrade under `The Node.js upgrade failed:` with the command that retries it, and the run exits 1. When Node.js no longer runs after the attempt, the setup stops as it does after a failed installation.
- **Note:** A profile that links content from a source leaves the installation and the upgrade to that source's run unless `--run-all-commands` (see [Linked Profiles](#linked-profiles))
- **npm check:** After this step, on every run whether or not `install-nodejs` is set, setup compares the version `npm --version` reports with the npm bundled beside the Node.js on PATH. When an older npm in the npm global prefix runs instead, Step 5 prints a warning with both versions, both paths and the commands that remove or update that copy, and the completion summary repeats it; setup changes neither copy. See [npm in the global prefix runs instead of the bundled npm](#npm-in-the-global-prefix-runs-instead-of-the-bundled-npm).
- **Inheritance:** Standard override (child replaces parent)
- **Example:** `install-nodejs: true`

#### `link-dirs`

Entries of the isolated profile's directory that the profile takes through a directory link from another profile instead of installing its own copy: any of `skills`, `agents`, `commands`, `rules`, `hooks`, `output-styles`, `prompts` and `projects`, or `all` for every entry and `none` for no entry. Each link is a symbolic link on Linux and macOS and a directory junction on Windows (made without elevation through `_winapi.CreateJunction`, with `mklink /J` as the fallback), created at Step 3 before any content step, so the profile's sessions, the skills CLI and the setup itself all write through the link into the source.

- **Type:** `list[str] | None`
- **Default:** `None` (no links). `--link-dirs ENTRIES` and `CLAUDE_CODE_TOOLBOX_LINK_DIRS` give the value for one run; a typed or environment value replaces the configuration's list whole.
- **Needs an isolated profile:** links live inside `~/.claude/NAME`, so a run without `command-names` (or `--command-names`) that declares `link-dirs` stops with an error naming the flag to add. The base profile never links.
- **`projects`:** holds sessions and auto-memory rather than installed content. It links to any profile -- the source needs no manifest -- and leaves the component selection to the profile, so a profile that links only `projects` installs its own content and shares the conversation history of its source, the base `~/.claude/projects/` by default. When either profile runs a [release of its own](#claude-code-binary), the two can run different releases, and the installation summary of a run at either end names the link under `ATTENTION` (see Shared session history there); a profile that links content as well runs its source's Claude Code, so its link gets no such line.
- **Content entries** (every entry but `projects`): the linked profile shows the source's installed content, so it is held to the source's installation. The source must be a profile this setup installed from the same configuration (the identity is the resolved path or URL, compared with the source's manifest before anything is fetched); a profile that links content itself cannot be a source (the error names the profile that holds the entries for real); and the profile takes the source's `resolved-config.yaml` and component selection, so `--select`, `--with` and `--without` are refused, the steps that would install a linked section report that it is linked and install nothing, and a `files-to-download` destination inside a linked entry is provided by the link (see [Paths that name the base config home](#paths-that-name-the-base-config-home)). When the configuration given to such a run has moved on since the source's last run, the source is refreshed first, so the profile never installs a configuration its source has left behind. Such a profile is a dependent of its source: every run of the source refreshes it, and the source refuses to change its own links or configuration while a dependent points at it. See [Linked Profiles](#linked-profiles).
- **Existing directories:** a link that already points at the right place is kept, a link that points elsewhere is repaired, and an empty real directory is replaced. A real directory with content is converted only by a value typed for this run (`--link-dirs` or the variable): it is moved aside to `<entry>.unlinked-<timestamp>` inside the profile, and the installation summary (and `--dry-run`) lists each such directory with its path and item count before you confirm; for `projects` the row adds that those sessions and auto-memory stop appearing in the profile. A remembered or configuration value never moves a directory aside; the run stops and names the flag that would. A link on disk that no value declares is listed as `[on disk, not declared]` and left alone; `--link-dirs none` typed for the run removes the links, installs real directories, and is remembered like any typed value (see below).
- **Remembered:** the manifest records the links, so `--profile NAME` recreates them. A content link is remembered whatever source it came from (the profile reads no `link-dirs` of its own once it follows a source); a `projects`-only link is remembered when it was typed or came from the environment, and the configuration's own value is re-read otherwise. A `none` typed for a run or taken from `CLAUDE_CODE_TOOLBOX_LINK_DIRS` is remembered the same way, ahead of the configuration's `link-dirs`: a profile converted back with `--profile NAME --link-dirs none` stays unlinked on every later run although its configuration still declares `link-dirs`, and so does a source installed with `--link-dirs none` under a configuration whose link keys serve the profiles that link from it. The installation summary then shows `Links: none [remembered]` with the configuration's `link-dirs` it sets aside; pass `--link-dirs` to replace the remembered value. A `link-dirs: [none]` declared in the configuration is re-read like every configuration value and remembered by nothing. A `CLAUDE_CODE_TOOLBOX_LINK_DIRS` or `CLAUDE_CODE_TOOLBOX_LINK_FROM` value that differs from the recorded links is held back like a renaming variable (see [Guards before any write](#guards-before-any-write)).
- **Skills sync:** a profile that links `skills` gets `syncClaudeAiSkills: false` in its `user-settings`, marked `[auto]` in the installation summary, because the claude.ai skill sync would write into the source; a value the configuration declares is kept, with a warning when it differs.
- **Inheritance:** Standard override (child replaces parent)
- **Example:**

```yaml
command-names:
  - "team-2"

# Share sessions and auto-memory with the default Claude
link-dirs:
  - projects
```

```bash
# The same for one run, then a second command on the content of an installed profile
uvx cc-toolbox setup team.yaml --command-names team-2 --link-dirs projects
uvx cc-toolbox setup team.yaml --command-names team-3 --link-dirs all --link-from team-2
```

#### `link-from`

The profile the linked entries come from: `base` for `~/.claude`, or the primary command name of an installed isolated profile (`~/.claude/NAME`). Read only together with `link-dirs`: a `--link-from` or `CLAUDE_CODE_TOOLBOX_LINK_FROM` value with no linked entry is an error naming what to add or clear.

- **Type:** `str | None`
- **Default:** `base`
- **Rules:** a profile cannot link from itself, a content source must hold its entries for real, and the value is validated like a command name (see [`link-dirs`](#link-dirs)).
- **Inheritance:** Standard override (child replaces parent)
- **Example:** `link-from: team-1`

#### `auto-update`

A daily re-run of the profile's setup, scheduled in the operating system's own scheduler: Task Scheduler on Windows, launchd on macOS, the systemd user manager on Linux (a crontab entry where none runs). Each profile installed from the configuration gets one job of its own, `cc-toolbox-update-<profile>` (`cc-toolbox-update-base` for the base profile), which runs `uvx cc-toolbox@latest setup --profile <profile> --yes --no-admin --scheduled-run` at the given local time, so the profile follows every change of its configuration and every toolbox release without anyone running the setup by hand. See [Scheduled Profile Updates](#scheduled-profile-updates) for the state directory, the lock, the logs, the credentials of an unattended run and the Windows rights the job needs.

- **Type:** `AutoUpdate | None`, a mapping with the keys `time` (required) and `command` (optional)
- **Default:** `None` (no job)
- **`time`:** the daily run time as `HH:MM` in 24-hour local time (`00:00` to `23:59`)
- **`command`:** a command line the job runs instead of the profile's setup, under the same lock and with the same log; a non-empty string when given
- **Validation:** a value that is not a mapping, an unknown key, a missing or malformed `time`, or an empty `command` stops the run before the installation summary
- **Linked profiles:** a profile that links content from another profile gets no job; the source's job refreshes it (see [Linked Profiles](#linked-profiles))
- **Removal:** a run of a configuration that no longer declares the key removes the profile's job, and so does `--switch-config` to a configuration without it
- **Inheritance:** Standard override (child replaces parent)
- **Example:**

```yaml
auto-update:
  time: "03:30"
```

#### `dependencies`

Platform-specific shell commands to execute during setup.

- **Type:** `dict[str, list[str]]`
- **Default:** `{}`
- **Valid platform keys:** `common`, `windows`, `macos`, `linux`
- **Behavior:**
  - `common` runs on all platforms
  - Platform-specific keys run only on the matching platform
  - Invalid keys raise a `ValueError`
- **Global npm sudo fallback (Linux/macOS/WSL):** When a `npm install -g ...` dependency fails and the npm global prefix is not writable by the current user (probed via `npm config get prefix` plus a write-access check on `{prefix}/lib/node_modules`), the setup automatically retries the command with sudo using a three-tier fallback: interactive TTY prompt, then cached credentials (`sudo -n true`), then a `/dev/tty` prompt that works even in piped `curl | bash` runs. An informational note that sudo may be requested prints before the first attempt. The retry runs the parsed command arguments with a 600-second timeout. Dependencies containing shell control characters (`;`, `&`, `|`, `<`, `>`, `$`, backquote, newline) are never escalated -- compound user-authored shell strings do not run as root. When no sudo mechanism is available or the retry fails, the setup prints guidance (the manual sudo command, `npm config set prefix ~/.npm-global` plus a PATH export, or reinstalling Node.js with a version manager) and records the dependency as failed.
- **Failure handling:** Dependency execution continues after a failure (remaining dependencies still run), but every failed command is collected and listed in a dedicated "The following dependencies failed to install:" section of the "Setup Completed with Errors" block at the end of the run, and the setup exits with code 1. CI consumers see a nonzero exit code when any dependency fails.
- **Tilde paths:** On Linux and macOS setup runs every command through bash. On Windows it runs a command through PowerShell, except one whose first word is `winget`, `npm`, `pip` or `pipx`, or that starts with `uv tool install`: setup starts that program directly, with the command split at its spaces and no shell, so a `~` in it stays unresolved and a double quote reaches the program as a literal character. Before setup runs a command through a shell, it expands each `~` path in it to the absolute path under your home folder and adds no quotes. If your home folder's name contains a space, put the `~` path in double quotes yourself (`python "~/.claude/scripts/setup.py"`): the quotes survive the expansion and keep the path one argument. In PowerShell a quoted path at the start of a command is a string rather than a call, so start such a command with the call operator: `& "~/.local/bin/tool.exe" install`.
- **Isolated profiles:** When the configuration installs with `command-names`, a command that names the base config home (`~/.claude`, `$HOME/.claude`, `$env:USERPROFILE\.claude`, and the other spellings) or a `~/.claude.json` sibling runs against the profile directory instead, and the installation summary marks it `[re-rooted]`; see [Paths that name the base config home](#paths-that-name-the-base-config-home).
- **Linked profiles:** A profile that links every content entry from another profile (`all`, or each content entry listed) runs a command only when its text, after that re-rooting, differs from every command the source's run executes; the rest is left to the source's run, which installs the shared tools once for the machine. A profile that links only some content entries runs every command, because a tool that reads `CLAUDE_CONFIG_DIR` (the skills CLI, for one) writes into the profile that runs it, and that profile holds the directory for real. `--run-all-commands` makes either profile run everything itself. See [Linked Profiles](#linked-profiles).
- **Inheritance:** Standard override (child replaces parent) by default. When listed in `merge-keys`: per-platform sub-key list concatenation with deduplication. Parent platform commands appear first; child commands are appended. Duplicates are removed by string equality.
- **Hook environments:** A Python hook that declares its packages in PEP 723 inline metadata needs no dependency command to install them: Step 19 builds its uv environment after the hooks land (see [Hook Environments](#hook-environments)).
- **Example:**

```yaml
dependencies:
  common:
    - "uv tool install ruff"
    - "uv tool install ty"
  windows:
    - "winget install --id Git.Git --scope machine --accept-package-agreements --accept-source-agreements"
  macos:
    - "brew install shellcheck"
  linux:
    - "sudo apt-get install -y shellcheck"
```

### Claude Code Resources

#### `agents`

Markdown files placed in `~/.claude/agents/` during setup. Values are URLs or relative paths resolved against the configuration source or `base-url`.

- **Type:** `list[str] | None`
- **Default:** `[]`
- **Inheritance:** Standard override (child replaces parent) by default. When listed in `merge-keys`: parent and child lists are concatenated with deduplication by string equality. Parent items appear first; new child items are appended.
- **Example:**

```yaml
agents:
  - "agents/code-reviewer.md"
  - "https://example.com/agents/security-auditor.md"
```

#### `slash-commands`

Command files placed in `~/.claude/commands/` during setup. Uses the same path resolution as `agents`.

- **Type:** `list[str] | None`
- **Default:** `[]`
- **Inheritance:** Standard override (child replaces parent) by default. When listed in `merge-keys`: parent and child lists are concatenated with deduplication by string equality. Parent items appear first; new child items are appended.
- **Example:**

```yaml
slash-commands:
  - "commands/review.md"
  - "commands/deploy.md"
```

#### `rules`

Rule files placed in `~/.claude/rules/` during setup. Claude Code loads `.md` files from this directory recursively as user-scope rules that apply across all projects.

- **Type:** `list[str] | None`
- **Default:** `[]`
- **Scope:** User-scope only (`~/.claude/rules/`). Project-scope rules (`.claude/rules/` in the repository) should be committed directly to version control.
- **Note:** Only `.md` files are recognized by Claude Code. Rules support optional YAML frontmatter with `description:` and `paths:` for path-scoped rules (glob patterns).
- **Inheritance:** Standard override (child replaces parent) by default. When listed in `merge-keys`: parent and child lists are concatenated with deduplication by string equality. Parent items appear first; new child items are appended.
- **Example:**

```yaml
rules:
  - "rules/coding-standards.md"
  - "rules/security-policy.md"
```

#### `skills`

Skill configurations. Each skill is a set of files placed in `~/.claude/skills/{name}/`.

- **Type:** `list[Skill] | None`
- **Default:** `[]`
- **Inheritance:** Standard override (child replaces parent) by default. When listed in `merge-keys`: identity-based merge by `name` field. Child skills with the same name replace the parent skill in-position (at the parent's original index). New child skills are appended at the end. Duplicate names within one list are collapsed to the last entry with a warning.
- **Skill fields:**
  - `name` (str, required): Skill identifier
  - `base` (str, required): Base URL or local path for skill files
  - `files` (list[str], required): List of files to download. **Must include `SKILL.md`.**
- **Example:**

```yaml
skills:
  - name: "code-review"
    base: "skills/"
    files:
      - "SKILL.md"
      - "review-checklist.md"
```

#### `files-to-download`

Arbitrary files to download during setup. Each entry specifies a source and a destination path.

- **Type:** `list[FileToDownload] | None`
- **Default:** `[]`
- **Fields:**
  - `source` (str, required): URL or path to the source file
  - `dest` (str, required): Destination path (supports `~` expansion)
- **Validation:** Paths cannot be empty or contain null bytes
- **Security:** Destinations matching sensitive path prefixes (for example, `~/.ssh/`, `~/.bashrc`) are flagged with `[!]` in the installation summary
- **Isolated profiles:** When the configuration installs with `command-names`, a destination that names the base config home (`~/.claude/...` in any spelling) lands at the same path inside the profile directory and is marked `[re-rooted]` in the installation summary; a destination inside another installed profile or outside the config home stays as written. In a profile that links content from a source, a destination inside a linked entry is provided by the link and not written again; the summary lists it under `Provided by links`. See [Paths that name the base config home](#paths-that-name-the-base-config-home).
- **Inheritance:** Standard override (child replaces parent) by default. When listed in `merge-keys`: identity-based merge by the normalized final file path. A `dest` ending with `/` or `\` is a directory destination, so its identity is `dest` plus the source filename (query parameters stripped; for GitLab API raw-file URLs the real filename is decoded from the URL-encoded path segment) -- the trailing-separator form is the only directory form the merge identity recognizes, and the normalization is purely lexical (no filesystem checks). The filename derivation is stable across source resolution, so a parent whose sources were already resolved to absolute URLs matches a child entry written with a relative source. Distinct files sharing a directory dest therefore keep distinct identities and all survive the merge. Child entries whose final file path matches a parent entry replace it in-position; new child entries are appended at the end. Duplicate identities within one list are collapsed to the last entry with a warning.
- **Download deduplication:** After merging, entries that still resolve to the same final file (for example, a directory-form dest and an explicit file dest naming the same path) are deduplicated before the parallel download phase: the last entry wins and each skipped entry is reported with a warning. Files are written atomically (temp file plus rename), so an interrupted or concurrent write never leaves a partially-written destination.
- **Example:**

```yaml
files-to-download:
  - source: "configs/api-key-helper.py"
    dest: "~/.claude/scripts/api-key-helper.py"
```

### MCP Servers

MCP (Model Context Protocol) servers extend Claude Code with additional capabilities. The setup supports three transport types.

- **Type:** `list[dict] | None`
- **Default:** `[]`
- **Note:** Each server must have a `name` field
- **Inheritance:** Standard override (child replaces parent) by default. When listed in `merge-keys`: identity-based merge by `name` field. Child servers with the same name replace the parent server in-position (at the parent's original index). New child servers are appended at the end. Duplicate names within one list are collapsed to the last entry with a warning.

#### HTTP Transport

- **Required fields:** `name`, `transport: "http"`, `url`
- **Optional fields:** `scope`, `header`, [`headers-helper`](#the-headers-helper-field)

```yaml
mcp-servers:
  - name: "my-api"
    transport: "http"
    url: "http://localhost:3000/api"
    header: "Authorization: Bearer ${MY_TOKEN}"
```

**Environment-variable header values (`${VAR}`):** A `${VAR}` (or `${VAR:-default}`) reference inside `header` is preserved literally in the Claude Code configuration and expanded from the environment by Claude Code **at runtime**, when a session starts -- the secret itself is never written into any configuration file, only the placeholder is stored. The setup script preserves the placeholder verbatim when it registers the server (it does not expand it at install time), so the behavior is identical on every operating system and shell. This is the recommended way to configure an authenticated remote MCP server: each user sets the variable (for example `MY_TOKEN`) as a real environment variable on their own machine, and only this placeholder configuration is shared.

> **The variable must be set when Claude Code launches.** If a `${VAR}` reference has no value and no default, Claude Code fails to parse the MCP configuration. Ensure the variable is exported before launching Claude Code, or provide a fallback with `${VAR:-default}`.

#### SSE Transport

Uses the same fields as HTTP transport with `transport: "sse"`.

```yaml
mcp-servers:
  - name: "my-events"
    transport: "sse"
    url: "http://localhost:3001/events"
    header: "X-API-Key: my-secret"
```

#### Stdio Transport

- **Required fields:** `name`, `command`
- **Optional fields:** `scope`, `env`, `args`
- **Note:** On Windows, commands starting with `npx` get automatic `cmd /c` wrapping

The `args` field provides an optional argument list for the command. When `args` is specified, the `command` field is treated as just the executable and `args` provides the arguments separately. This maps directly to the `args` array in the generated MCP configuration JSON, matching the Claude Code MCP server configuration format. When `args` is absent, the `command` string is parsed into command and arguments automatically.

```yaml
mcp-servers:
  # Without args (command string is parsed automatically)
  - name: "memory-server"
    command: "npx @modelcontextprotocol/server-memory"
    env:
      - "DEBUG=1"

  # With explicit args (command + args kept separate)
  - name: "python-server"
    command: "python"
    args: ["-m", "my_mcp_server"]
```

#### Scope Options

Controls where the MCP server configuration is written.

- **Valid values:** `user`, `local`, `project`, `profile`
- **Default:** `user`
- **Combined scopes:** Use a list format. Combined scopes must include `profile` for meaningful combination.

```yaml
mcp-servers:
  - name: "dual-scope-server"
    scope:
      - "user"
      - "profile"
    transport: "http"
    url: "http://localhost:3000/api"
```

> **Isolated environments:** When `command-names` creates an isolated environment, `scope: user` MCP servers are configured with `CLAUDE_CONFIG_DIR` pointing to the isolated directory. This ensures `claude mcp add --scope user` writes to the isolated `.claude.json` instead of the home-directory one. This per-call injection is one of the two `CLAUDE_CONFIG_DIR` channels described in [Setup-Time `CLAUDE_CONFIG_DIR` Export](#setup-time-claude_config_dir-export).
>
> **Strict mode hides non-profile servers from the isolated commands:** As soon as one server declares `profile`, the generated launcher starts Claude Code with `--strict-mcp-config --mcp-config=<profile>/mcp.json`, and that session loads **only** the servers in that file. What happens to a server declared without `profile` depends on its scope. A `user`- or `local`-scope server is registered by `claude mcp add` under the isolated profile's own `.claude.json` (the per-call `CLAUDE_CONFIG_DIR` injection described above), a file no session outside those commands reads -- so while strict mode is on it loads nowhere. A `project`-scope server keeps its entry in the `.mcp.json` of the directory the setup ran in, which sessions opened there outside the isolated commands still load. The setup reports each hidden server by name, names the commands that will not load it and where its registration ended up, and the completion summary counts them. To serve a server to the isolated commands, combine its scope with `profile` -- `scope: [user, profile]` instead of `scope: user`.

#### Idempotent Reconfiguration

The setup compares every declared server with the configuration already stored at its target scope (the isolated `.claude.json` when `command-names` is set, otherwise the base one) and skips the `claude mcp remove`/`claude mcp add` cycle when they match. This matters because `claude mcp remove` deletes the stored MCP OAuth tokens of `http`/`sse` servers (they are keyed by server name plus a hash of the type/url/headers triple), and re-adding restores only the connection settings, never the tokens: without the comparison, every setup run would silently de-authenticate every authenticated remote server.

- A server is skipped only when the live entry at its **declared scope** matches the declared configuration exactly (type, command, args, env, url, headers, headersHelper; a same-name match at a different scope is not a match). Skipped servers appear in the completion summary as `MCP servers unchanged (skipped, tokens preserved)`.
- A same-name leftover at another scope (which would shadow the declared entry) is still removed, without touching the matching entry or its tokens.
- When the declared configuration **changed**, the server is removed and re-added. For `http`/`sse` servers this clears the stored OAuth tokens -- unavoidably, because the token key is derived from the changed configuration itself -- and the setup prints a warning to re-authenticate via `/mcp`.
- When the live state cannot be read (for example a corrupt `.claude.json`), the setup falls back to the full remove-and-add cycle so the declared configuration always wins.
- Per-project enable/disable choices made in the `/mcp` panel (`disabledMcpServers`/`enabledMcpServers` in the `projects` section) live outside the server entries and are never touched by the setup.

#### The `env` Field

Defines environment variables for the process of a **stdio** MCP server. Claude Code spawns stdio servers itself, so the declared variables reach the child process; a `${VAR}` reference in a value is expanded from the environment at session start, like in `header`.

- **String format:** Single `KEY=VALUE` assignment
- **List format:** Multiple `KEY=VALUE` pairs

```yaml
# Single variable
env: "API_TOKEN=${API_TOKEN}"

# Multiple variables
env:
  - "DEBUG=1"
  - "LOG_LEVEL=debug"
```

#### The `header` Field

Sets an HTTP header for both `http` and `sse` transports.

- **Format:** `"Header-Name: value"`
- **Example:** `header: "Authorization: Bearer token123"`

#### The `headers-helper` Field

Sets a command that computes the request headers of an `http` or `sse` server each time Claude Code connects to it. Use it when the credential has to be built, rotated, or fetched at connect time: HTTP Basic auth built from two variables, a short-lived token, a Kerberos or SSO ticket. Setup stores the value as the server's `headersHelper` at every scope it writes (`user`, `local`, `project`, `profile`), alone or beside `header`.

- **Format:** a shell command, kept as written
- **Output:** the command prints one JSON object of string values; Claude Code merges it into the request headers, and a header it prints overrides a `header` of the same name
- **When it runs:** on every connection and reconnect, with a 10-second limit; after a `401` or `403` Claude Code runs it again and retries the call once
- **Variables it receives:** `CLAUDE_CODE_MCP_SERVER_NAME` and `CLAUDE_CODE_MCP_SERVER_URL`, so one helper can serve several servers
- **Shell:** `cmd.exe` on Windows, `sh` elsewhere. On Windows setup expands each `~` path of the value to an absolute path and double-quotes it, exactly as it does for an `apiKeyHelper` in [`user-settings`](#user-settings); elsewhere the shell resolves `~` itself
- **Working directory:** the configuration directory for a `user` server (the profile directory in an isolated profile), the project directory for a `local` or `project` server, and the session's working directory for a `profile` server, so give the script as a `~` path, an absolute path, or a command on `PATH`
- **Trust and credentials:** Claude Code runs the helper of a `local` or `project` server only in a folder you trusted, and runs a `project` server's helper without your variables whose names look like credentials (`TOKEN`, `SECRET`, `PASSWORD`, `KEY`, `AUTH`), so such a helper reads its credential from a file

`claude mcp add` has no option for the helper, so setup registers a server that declares one with `claude mcp add-json`, which stores the entry setup builds. The helper takes part in [Idempotent Reconfiguration](#idempotent-reconfiguration): an unchanged helper keeps the stored server and its tokens, and a changed one registers the server again.

Several servers at one URL, one per account, can share one helper. This one builds HTTP Basic auth from two variables named after the server, `METRICS_TEAM_A_PUBLIC_KEY` and `METRICS_TEAM_A_SECRET_KEY` for `metrics-team-a`:

```yaml
files-to-download:
  - source: "scripts/basic-auth-headers.py"
    dest: "~/.claude/scripts/basic-auth-headers.py"

mcp-servers:
  - name: "metrics-team-a"
    transport: "http"
    url: "https://metrics.example.com/api/mcp"
    headers-helper: "uv run --no-project --python 3.12 ~/.claude/scripts/basic-auth-headers.py"
  - name: "metrics-team-b"
    transport: "http"
    url: "https://metrics.example.com/api/mcp"
    headers-helper: "uv run --no-project --python 3.12 ~/.claude/scripts/basic-auth-headers.py"
```

```python
import base64
import json
import os

prefix = os.environ['CLAUDE_CODE_MCP_SERVER_NAME'].upper().replace('-', '_')
pair = f'{os.environ[prefix + "_PUBLIC_KEY"]}:{os.environ[prefix + "_SECRET_KEY"]}'
print(json.dumps({'Authorization': 'Basic ' + base64.b64encode(pair.encode()).decode()}))
```

Each user sets the variables once, and a rotated key changes in its variable alone, because no configuration file holds a copy. In an isolated profile the downloaded script and the helper's path both move into the profile directory (see [Paths that name the base config home](#paths-that-name-the-base-config-home)).

#### MCP Server Permissions

MCP servers are registered with Claude Code via `claude mcp add`, or `claude mcp add-json` for a server with a `headers-helper` (with scope-based routing). To pre-allow specific MCP tools without a per-use confirmation prompt, add `mcp__servername` (or `mcp__servername__toolname`) entries to `permissions.allow` under [`user-settings`](#user-settings).

### Environment Variables

#### `os-env-variables`

Persistent environment variables for the sessions the configuration installs. A base run (no `command-names`) writes them to the shell profile (Linux/macOS) or Windows registry, where every process sees them. An isolated run (`command-names` present) writes them to the profile's own env loader files, and `launch.sh` sources `env.sh` for every session the profile's commands start, so the variables reach that profile's sessions and nothing else on the machine; the three machine-wide binary controls (`DISABLE_AUTOUPDATER`, `DISABLE_UPDATES`, `CLAUDE_CODE_IDE_SKIP_AUTO_INSTALL`) are the exception and go to the OS environment from any run, because they hold the machine binary that every profile running neither a release of its own nor its source's runs. A profile with [`claude-code-binary: profile`](#claude-code-binary) holds its release with its own files and never sets them there itself; a value you declare for them here still goes to the OS environment. See [Environment Variable Loading](#environment-variable-loading).

- **Type:** `dict[str, str | None] | None`
- **Default:** `None`
- **Special value:** Set a value to `null` to delete an existing variable (a base run deletes it from the OS environment; an isolated run writes an unset line into its loaders, so the profile's sessions drop a value inherited from the OS environment)
- **Validation:** Variable names must match `^[A-Za-z_][A-Za-z0-9_]*$`
- **Inheritance:** Standard override (child replaces parent) by default. When listed in `merge-keys`: shallow dictionary merge. Child keys override matching parent keys. A child `null` is carried into the resolved configuration as a deletion request rather than consumed by the parent's value, so the OS-level variable is deleted at setup time even when the parent declared it.
- **Example:**

```yaml
os-env-variables:
  MY_TOOL_PATH: "/opt/my-tool/bin"
  OLD_UNUSED_VAR: null  # Deletes this variable
```

- **Automatic string conversion:** Non-string YAML values (integers, booleans, floats) in `os-env-variables` are automatically converted to strings by the setup script. For example, `MY_TIMEOUT: 30000` (YAML integer) becomes `"30000"` (string), and `ENABLE_FEATURE: true` (YAML boolean) becomes `"True"` (string). To preserve exact string representation, quote values in YAML: `ENABLE_FEATURE: "true"`. A `null` value is never stringified -- it is a deletion request (see the `null` special value above).
- **Current session guidance (Linux/macOS):** When variables are deleted via `null`, the setup script outputs shell-specific `unset` commands so the user can remove those variables from the running session without opening a new terminal:
  - **Bash/Zsh:** `unset VARNAME` for each deleted variable
  - **Fish** (when installed): `set -e VARNAME` for each deleted variable

#### Environment Variable Loading

The setup script supports two distinct kinds of environment variables, each serving a different scope:

| Source                            | Scope                | Storage                                                              | Available In                                        |
|-----------------------------------|----------------------|----------------------------------------------------------------------|-----------------------------------------------------|
| `user-settings.env`               | Claude Code internal | `settings.json` `env` key (or profile `config.json`)                 | Claude Code sessions only                           |
| `os-env-variables` (base run)     | OS-level persistent  | Shell profiles + Windows registry                                    | All processes (terminals, programs)                 |
| `os-env-variables` (isolated run) | Profile sessions     | `~/.claude/{cmd}/env.*` loaders; `launch.sh` sources `env.sh`        | Sessions started through the profile's commands     |
| machine-wide binary controls      | OS-level persistent  | Shell profiles + Windows registry, from base and isolated runs alike | All processes; they hold the machine binary         |

Claude-session variables are declared under [`user-settings.env`](#user-settings) (raw `settings.json` content). See the [`user-settings`](#user-settings) section for the `env` value rules (string-only values, `null` as delete).

##### Env Loader Files

When `os-env-variables` are configured, the setup generates Rustup-style env loader files that can be sourced to load the variables into the current shell session. These files contain **only** `os-env-variables` (not `user-settings.env`, which Claude Code reads from `settings.json`/`config.json`).

**Per-command files** (generated when `command-names` is specified) live in the profile directory: `~/.claude/{cmd}/` by default, or the directory a [`CLAUDE_CONFIG_DIR` override](#claude_config_dir-override-isolated-mode) names.

| File       | Shell      | Generated When |
|------------|------------|----------------|
| `env.sh`   | Bash/Zsh   | Always         |
| `env.fish` | Fish       | Fish installed |
| `env.ps1`  | PowerShell | Windows only   |
| `env.cmd`  | CMD batch  | Windows only   |

Loader files are toolbox-owned and rebuilt on every run. A variable set to `null` (a deletion) becomes an unset line in each shell's syntax -- `unset NAME` (Bash/Zsh), `set -q NAME; and set -e NAME` (Fish), `Remove-Item -Path Env:NAME -ErrorAction SilentlyContinue` (PowerShell), `SET "NAME="` (CMD) -- so a value the profile's sessions inherit from the OS environment is removed when `launch.sh` sources `env.sh` at session start. When the configuration declares no profile variable, the files are rewritten header-only so stale lines from a prior run stop being applied at session start. The machine-wide binary controls never appear in a loader file: an unset line there would strip a control from the profile's sessions after another profile pinned a version.

##### Automatic Loading via Launchers

When `command-names` is specified, `launch.sh` sources the profile's `env.sh` before starting Claude Code, inside the bash process that becomes the session. No manual action is required: running the command (for example, `claude-python`) loads the profile's environment variables. The source line is guarded by a file-existence check, so launchers work normally even when no `os-env-variables` are configured.

On Windows, every entry point (`start.cmd`, `start.ps1`, and the `.cmd` and `.ps1` commands in `~/.local/bin`) hands over to `launch.sh` through Git Bash and applies no loader itself. A batch file executes in the cmd.exe that calls it, and `$env:` is process-wide in PowerShell, so a loader applied at that level would stay in your window after the session ends and reach a plain `claude` started next. The `.cmd` files also run under `setlocal`, so the shell you ran the command from keeps its environment exactly as it was.

`env.cmd`, `env.ps1` and `env.fish` are generated for your own shell: source one by hand when you want the profile's variables there, with `call "%USERPROFILE%\.claude\{cmd}\env.cmd"` in cmd.exe, `. "$env:USERPROFILE\.claude\{cmd}\env.ps1"` in PowerShell, or `source ~/.claude/{cmd}/env.fish` in Fish.

##### Applying OS Environment Variables

A base run writes `os-env-variables` to the shell profile files (`.bashrc`, `.zshrc`, `.profile`, `config.fish` on Unix; Windows Registry on Windows). Open a new terminal to load the updated variables automatically. An isolated run writes only the machine-wide binary controls there (its other variables live in its loaders), and the installation summary names each such write as `[machine-wide]` before you confirm.

##### Fish Dual-Mechanism

On systems with Fish shell installed, the setup uses two complementary mechanisms for OS environment variables:

- **`set -gx` in `config.fish`**: Durable persistence. Variables are loaded when Fish starts. This is the primary mechanism.
- **`set -Ux` (Universal Exported)**: Instant propagation. Variables are immediately visible in all running Fish sessions without requiring `source` or a new terminal. For deletions, `set -Ue` removes the universal variable.

The `config.fish` write is always the authoritative source. The `set -Ux` call is a complementary enhancement that provides immediate availability.

### User Interface

#### `command-defaults`

System prompt configuration for the commands an isolated profile installs.

- **Type:** `CommandDefaults | None`
- **Default:** `None`
- **Fields:**
  - `system-prompt` (str) -- Path to the system prompt file (downloaded to the profile's `prompts/` directory)
  - `mode` (str, default: `"replace"`) -- How the prompt is applied:
    - `replace` -- Completely replaces the default system prompt (`--system-prompt` flag, added in Claude Code v2.0.14)
    - `append` -- Appends to Claude's default development prompt (`--append-system-prompt` flag, added in Claude Code v1.0.55)
- **Isolated install** (the run has command names, from `command-names`, `--command-names`, or `CLAUDE_CODE_TOOLBOX_COMMAND_NAMES`): the profile's launcher passes the prompt file from `~/.claude/{cmd}/prompts/` to Claude Code in the configured mode.
- **Base install** (none of them gives the run any names): the prompt file is still downloaded to `~/.claude/prompts/`, but a base install has no launcher, so the prompt does not reach Claude Code. The run is not refused: the installation summary and `--dry-run` state that `command-defaults` applies only to isolated installs, and the closing summary reports the system prompt as not applied. See [`command-defaults` Without Command Names](#command-defaults-without-command-names).
- **Validation:** Valid with or without `command-names`.
- **Inheritance:** Standard override (child replaces parent)
- **Example:**

```yaml
base-url: "https://raw.githubusercontent.com/my-org/my-configs/main"

command-defaults:
  system-prompt: "prompts/my-prompt.md"
  mode: "append"
```

#### `user-settings`

Raw `settings.json` content, using Claude Code's native camelCase key names exactly as they appear on disk. This is the single surface for every Claude Code `settings.json` setting -- `model`, `permissions`, `env`, `effortLevel`, and everything else. In non-isolated mode (`command-names` absent) it is deep-merged into `~/.claude/settings.json`; in isolated mode (`command-names` present) it is built into the isolated profile's `config.json` and delivered via `--settings`. See [Profile-Level Settings Routing](#profile-level-settings-routing) for the end-to-end write contract.

In non-isolated mode the write uses deep merge with universal array union: every list at every depth is unioned with the list `~/.claude/settings.json` already holds (structural dedupe), matching [Claude Code CLI's cross-scope merge semantics](https://code.claude.com/docs/en/settings) ("arrays are concatenated and deduplicated, not replaced"). In isolated mode `config.json` is rebuilt from the resolved configuration each run, so its arrays are exactly the resolved ones.

- **Type:** `UserSettings | None`
- **Default:** `None`
- **Excluded keys:** `hooks` and `statusLine` (these require dedicated write logic with file download, path resolution, and type processing, and must be configured at the YAML root level via the [`hooks`](#hooks) and [`status-line`](#status-line) keys)
- **Command paths (`apiKeyHelper`, `awsCredentialExport`):** Claude Code runs both values through the shell, which is cmd.exe on Windows. On Linux and macOS setup writes the value as you authored it, and the shell resolves `~` when Claude Code runs it. cmd.exe resolves no `~`, so on Windows setup expands every `~` path to the absolute path under your home folder and writes it in double quotes: `uv run --no-project --python 3.12 ~/.claude/scripts/api-key-helper.py` becomes `uv run --no-project --python 3.12 "C:\Users\First Last\.claude\scripts\api-key-helper.py"`, which cmd.exe hands to the program as one argument even when your home folder's name contains a space. A path you already put in double quotes keeps your quotes and gains none, a quoted path that starts with `~` expands whole with any spaces in it, and every run writes the value again from the configuration.
- **Isolated profiles:** An `apiKeyHelper` or `awsCredentialExport` value that names the base config home (`~/.claude/scripts/...`) is re-rooted into the profile directory when the configuration installs with `command-names`, together with the `files-to-download` entry that delivers the script; see [Paths that name the base config home](#paths-that-name-the-base-config-home). On Windows the rewrite runs before the tilde expansion and puts double quotes around each argument that holds a re-rooted path, as the `[re-rooted]` row of the installation summary shows, so the expanded path lies inside the profile and reaches cmd.exe as one argument also for a profile [relocated](#claude_config_dir-override-isolated-mode) into a folder whose name contains a space, below your home (`~/My Profiles/my-env`) or outside it, where the path is spelled absolute.
- **Inheritance:** Standard override (child replaces parent) by default. When listed in `merge-keys`: deep recursive merge using `deep_merge_settings()` with `DEFAULT_ARRAY_UNION_KEYS` (`permissions.allow`, `permissions.deny`, `permissions.ask` arrays are unioned with deduplication; other arrays use child-replaces-parent semantics in the YAML inheritance layer). Child keys override matching parent keys; a child `null` is carried into the resolved configuration as a deletion request rather than consumed by the parent's value, so `write_user_settings()` deletes the key from `~/.claude/settings.json` -- applying the resolved configuration equals applying the parent and then the child. **Note:** YAML inheritance semantics are intentionally separate from on-disk write semantics. The on-disk writer (`write_user_settings()` -> `_write_merged_json()`) uses universal array union at every depth for all keys and never stores a `null`; `DEFAULT_ARRAY_UNION_KEYS` and null preservation apply only inside the YAML composition layer.
- **Example:**

```yaml
user-settings:
  model: "opus"
  effortLevel: "high"
  alwaysThinkingEnabled: true
  language: "english"
  theme: "dark"
  apiKeyHelper: "uv run --no-project --python 3.12 ~/.claude/scripts/api-key-helper.py"
  permissions:
    defaultMode: "default"
    allow:
      - "Read"
      - "Glob"
      - "Grep"
    deny:
      - "Bash(rm -rf)"
    additionalDirectories:
      - "/opt/project-data"
  env:
    PROJECT_TYPE: "python"
    DISABLE_AUTOUPDATER: "1"
    OLD_UNUSED_VAR: null  # Deletes this variable
```

##### Built-in Key Reference (camelCase)

`user-settings` accepts any `settings.json` key. The keys below are the common ones and use Claude Code's native camelCase spelling. Because a misplaced or misspelled built-in key is silently ignored by Claude Code at runtime, the toolbox validates these keys fail-fast (setup exits with an error). Unknown keys pass through untouched for forward compatibility.

- **`model`** -- Model alias or custom model name. Any non-empty string: Anthropic model names (`claude-sonnet-4-20250514`), built-in aliases (`default`, `sonnet`, `opus`, `haiku`, `opus[1m]`, `sonnet[1m]`, `opusplan`, `best`), or third-party / provider-prefixed identifiers (`gpt-4o`, `openrouter/anthropic/claude-3.5-sonnet`). Empty or whitespace-only strings are rejected.
- **`permissions`** -- Permission rules controlling which tools and actions are allowed, denied, or require confirmation. Sub-keys use camelCase: `defaultMode`, `allow`, `deny`, `ask`, `additionalDirectories`. `defaultMode` must be one of `acceptEdits`, `auto`, `bypassPermissions`, `default`, `delegate`, `dontAsk`, `plan`; `allow`, `deny`, `ask`, and `additionalDirectories` must be lists of strings. The kebab-case spellings `default-mode` and `additional-directories` are rejected with the camelCase correction. To pre-allow an MCP server's tools, add `mcp__servername` entries to `permissions.allow` (see [MCP Server Permissions](#mcp-server-permissions)).
- **`env`** -- Claude-level environment variables available within Claude Code sessions. A mapping of variable names (matching `^[A-Za-z_][A-Za-z0-9_]*$`) to **string** values. A non-string value is rejected (`user-settings.env.NAME must be a string (quote the value in YAML) or null to delete the variable.`) -- quote the value in YAML to keep it a string. A `null` value deletes the variable (see [Key Deletion](#key-deletion-null-as-delete)).
- **`attribution`** -- Commit and pull-request attribution. A mapping with `commit` and `pr` string sub-keys; set a sub-key to an empty string to hide that attribution.
- **`alwaysThinkingEnabled`** -- Boolean enabling always-on extended thinking mode.
- **`companyAnnouncements`** -- List of announcement strings displayed to users.
- **`effortLevel`** -- Adaptive reasoning effort, one of `high`, `low`, `max`, `medium`, `xhigh`. The `xhigh` level requires `model` to be an Opus or Fable variant (the model name must contain `opus` or `fable`, case-insensitive) or the exact alias `best`; `max` additionally accepts a Sonnet variant. When `model` is absent or outside the required families, the effort level is rejected. See [effortLevel model requirements](#effortlevel-model-requirements) below.

###### effortLevel model requirements

The model gate matches family substrings because the free-form `model` value cannot resolve which version an alias points to; Claude Code gracefully downgrades an unsupported level to the highest supported level at runtime, but declaring an unsupported combination in the profile is almost always a mistake, so it is rejected. The alias `best` is accepted by **exact match only** (it always resolves to Fable 5 or the latest Opus model), so arbitrary model names that merely contain `best` are rejected.

```yaml
# xhigh requires an Opus or Fable model
user-settings:
  model: "claude-fable-5"   # or "opus", "fable", "best"
  effortLevel: "xhigh"
```

```yaml
# max requires an Opus, Sonnet, or Fable model
user-settings:
  model: "opus"             # or "sonnet", "fable", "best"
  effortLevel: "max"
```

```yaml
# low, medium, and high work with any model
user-settings:
  effortLevel: "high"
```

> **`max` persistence caveat:** Per the official Claude Code documentation, persisted `settings.json` files accept only `low`, `medium`, `high`, and `xhigh` for `effortLevel`; `max` (like `ultracode`) is session-only and, in a plain `settings.json`, persists across sessions only via the `CLAUDE_CODE_EFFORT_LEVEL` environment variable. The toolbox still accepts `max` because, for isolated profiles, it delivers `config.json` through the `--settings` flag on every launch, where the value applies per-session. The setup emits a warning when `user-settings.effortLevel` is `max`. `ultracode` is intentionally **not** an accepted `effortLevel` value.

##### Fail-Fast Validation Rules

The toolbox validates `user-settings` against Claude Code's `settings.json` schema and rejects (exit 1) misconfigurations that Claude Code would otherwise ignore silently. A `null` value for any key is always allowed (a deletion request). Unknown keys not covered below pass through untouched. The rules are:

- **`hooks` and `statusLine` are forbidden.** They must be configured at the YAML root level via [`hooks`](#hooks) and [`status-line`](#status-line). Blocked by `check_excluded_keys` in the `UserSettings` Pydantic model (`USER_SETTINGS_EXCLUDED_KEYS = {'hooks', 'statusLine'}`).
- **Root-level YAML keys are forbidden.** `status-line` and `os-env-variables` are YAML root keys, not `settings.json` keys, and are rejected with the message `Key '{key}' is not allowed in user-settings. It is a root-level YAML key, not a settings.json key.`
- **Kebab-case spellings of built-in keys are rejected** with the camelCase correction: `always-thinking-enabled` -> `alwaysThinkingEnabled`, `company-announcements` -> `companyAnnouncements`, `effort-level` -> `effortLevel`, `env-variables` -> `env`; and inside `permissions`, `default-mode` -> `defaultMode` and `additional-directories` -> `additionalDirectories`.
- **Global-only keys are rejected.** Keys that live in `~/.claude.json` (`autoUpdates`, `installMethod`, `autoConnectIde`, `autoInstallIdeExtension`, `externalEditorContext`, `teammateDefaultModel`, `oauthAccount`) belong in [`global-config`](#global-config), not `user-settings`, and are rejected with the message `Key '{key}' belongs in global-config (~/.claude.json), not in user-settings (settings.json).`

##### `CLAUDE_CONFIG_DIR` override (isolated mode)

To override the auto-computed isolation directory, set `CLAUDE_CONFIG_DIR` under `user-settings.env` (only meaningful when `command-names` is present). The setup reads and then removes it before writing config.json -- the launcher's `export CLAUDE_CONFIG_DIR` remains the sole authoritative runtime source, so the value is not left in the profile's `env` block.

The setup writes the whole profile into that directory, and the generated launchers and global commands start Claude Code with it: they export it as `CLAUDE_CONFIG_DIR` and read `config.json`, `mcp.json`, the system prompt and `env.sh` from it. A directory below your home directory appears in the launchers (`launch.sh`, `start.ps1`, `start.cmd`) and in the CMD and Git Bash global commands relative to your home (`$HOME/...` in bash, `%USERPROFILE%\...` in CMD, `$env:USERPROFILE` in PowerShell), so they follow the home directory each shell resolves when you run them. A directory anywhere else appears as its absolute path. The PowerShell global commands (`~/.local/bin/my-env.ps1` and one per alias) name `start.ps1` by its absolute path, and on Linux and macOS every global command is a symlink to the absolute path of `launch.sh`. Spaces and parentheses in the path work in every shell.

```yaml
command-names:
  - "my-env"

user-settings:
  env:
    CLAUDE_CONFIG_DIR: "~/.claude/my-custom-dir"
```

##### Preservation contract for `user-settings`

Keys that you put under `user-settings:` stay in `~/.claude/settings.json` when you re-run the setup with a YAML that omits them, because in non-isolated mode `write_user_settings()` uses deep-merge semantics and deletes a key only when you set it to `null`. List-valued keys (at any depth) accumulate additively across runs under the universal array-union contract, so the write itself deletes no element written in an earlier run. This is the deliberate shared-file semantics: the toolbox does NOT surprise-delete the keys you manage from the shared `~/.claude/settings.json`. Two cases remove more. A run given `--remove-leftovers`, or a configuration switch accepted with `--switch-config`, removes in Step 23 each value and list element that an earlier run recorded in the profile's manifest and the configuration no longer writes, while it still holds what the setup wrote; the installation summary lists each one as a leftover before you confirm (see [Leftovers of earlier runs](#leftovers-of-earlier-runs)). And an unpinned run removes the update controls a version pin manages (`DISABLE_AUTOUPDATER`, `DISABLE_UPDATES`, and `CLAUDE_CODE_IDE_SKIP_AUTO_INSTALL` in `env`) unless the current YAML sets them to a non-null value -- see [Deferred Stale-Key Behavior](#deferred-stale-key-behavior-user-facing-contract). In isolated mode the profile's `config.json` is rebuilt atomically each run, so removing a key from YAML cleanly removes it from `config.json` on the next run. See [Profile-Level Settings Routing](#profile-level-settings-routing) below for the full write semantics contract and the deferred stale-key behavior.

#### `global-config`

Raw `~/.claude.json` content, merged into the one global configuration file the run owns: `~/.claude.json` for a base run, `~/.claude/{cmd}/.claude.json` for an isolated run (Claude Code CLI resolves `getGlobalClaudeFile()` via `CLAUDE_CONFIG_DIR` with no fallback to the home directory, and the base file belongs to the base profile). The `global-config` write of an isolated run never touches the base `~/.claude.json` (the only thing an isolated run records there is the `installMethod` the Claude Code installer writes when Step 1 installs, upgrades, or migrates the binary), so installing a configuration that sets `oauthAccount: null` and `userID: null` as an isolated profile signs out only that profile and leaves the base profile's account in place. Uses deep merge with universal array union: every list at every depth is unioned with the list the target file already holds (existing elements first, new elements appended, duplicates removed), matching [Claude Code CLI's cross-scope merge semantics](https://code.claude.com/docs/en/settings) and preserving CLI-managed state at runtime (OAuth tokens, per-project trust decisions, user-scoped MCP server approvals via `/mcp approve`, `enabledPlugins`, `enabledMcpjsonServers`/`disabledMcpjsonServers`). A YAML array therefore only adds elements: declaring a shorter list leaves the file's other elements in place, and setting the key to `null` deletes the whole array.

When `command-names` is present, the setup also propagates the machine's recorded `installMethod` from the base `~/.claude.json` into the `global-config` write (auto-injected, even when the YAML has no `global-config` section; a user-declared `installMethod` in YAML wins with a warning when it differs; nothing is propagated when the base file or key is absent). The base file is read for this, never written; the write carries the correct installation type into the isolated `.claude.json`, so isolated sessions report it correctly. A profile with [`claude-code-binary: profile`](#claude-code-binary) does not run the machine binary, so it gets `installMethod: native` instead, the type Claude Code gives a binary in the profile's `bin` directory, marked `[auto]` in the installation summary; a different value in the YAML wins with a warning.

When the resolved `global-config` sets `oauthAccount` or `userID` to `null` and the `.claude.json` this run writes holds a value for that key, the installation summary (and `--dry-run`) prints a warning in its `[!] ATTENTION` block naming the profile and the file, because the write signs the account recorded there out. The values are never printed and nothing is blocked: deleting the keys is the configuration author's choice.

- **Type:** `GlobalConfig | None`
- **Default:** `None`
- **Excluded keys:** `oauthAccount` cannot be set to non-null values (OAuth credentials must not appear in YAML configuration files). Set `oauthAccount: null` to clear authentication state.
- **Settings-only keys rejected:** Keys that live in `settings.json` (`model`, `permissions`, `env`, `attribution`, `alwaysThinkingEnabled`, `effortLevel`, `companyAnnouncements`, `statusLine`, `hooks`, `availableModels`, `enforceAvailableModels`) are rejected in `global-config` because `~/.claude.json` is not a settings file and Claude Code would silently ignore them at runtime. `model` and the other `settings.json` keys are rejected with the message `Key '{key}' is a settings.json key and is not valid in global-config (~/.claude.json). Move it to user-settings.`; `statusLine` and `hooks` are instead directed to the root-level `status-line` and `hooks` YAML keys. A `null` value is always allowed (a deletion request).
- **Inheritance:** Standard override (the child's `global-config` section replaces the parent's whole) by default. When listed in `merge-keys`: deep recursive merge using `deep_merge_settings()` with `array_union_keys=set()`: objects merge member by member, and a child array replaces the parent's array at every depth (unlike `user-settings`, whose `permissions.allow`, `permissions.deny`, and `permissions.ask` arrays are unioned). Child keys override matching parent keys; a child `null` is carried into the resolved configuration as a deletion request rather than consumed by the parent's value, so `write_global_config()` deletes the key from `~/.claude.json` (RFC 7396). **Note:** YAML inheritance semantics are intentionally separate from on-disk write semantics. The on-disk writer (`write_global_config()` -> `_write_merged_json()`) uses universal array union at every depth and never stores a `null`; the `set()` form and null preservation apply only inside the YAML composition layer.
- **Example:**

```yaml
global-config:
  autoConnectIde: true
  editorMode: "vim"
  showTurnDuration: true
```

How an array passes through both layers, with `merge-keys: [global-config]` in the child:

```text
parent.yaml        enabledMcpjsonServers: [parent-server]
child.yaml         enabledMcpjsonServers: [child-server]
resolved config    enabledMcpjsonServers: [child-server]               (child replaces parent)
~/.claude.json     enabledMcpjsonServers: [cli-server]                 (before the run)
~/.claude.json     enabledMcpjsonServers: [cli-server, child-server]   (after the run: union)
```

#### Key Deletion (Null-as-Delete)

Both `user-settings` and `global-config` support key deletion via RFC 7396 JSON Merge Patch semantics. Set a key to `null` to remove it from the target JSON file.

```yaml
user-settings:
  theme: "dark"
  staleKey: null  # Removes staleKey from settings.json

global-config:
  autoConnectIde: true
  oldSetting: null  # Removes oldSetting from ~/.claude.json
  oauthAccount: null  # Clears OAuth authentication state
```

**Behavior:**

- Setting a key to `null` removes it from the target file
- Setting a nonexistent key to `null` is a silent no-op
- Nested deletion: `section: {key: null}` removes only `key`, preserving `section`
- Top-level deletion: `section: null` removes the entire section
- A `null` member of a section the target file does not hold yet (or holds as a non-object value) is dropped as well: the section is applied onto an empty object per RFC 7396, so a literal JSON `null` is never written. This matters for `env`, because Claude Code copies a null member into the process environment as the string `'null'` rather than unsetting the variable
- Under `inherit`, a child `null` survives composition as a deletion request even when the parent declared a value for the same key, so the deletion still happens on disk
- Null inside arrays is NOT treated as deletion
- The `--dry-run` summary shows `[DELETE]` markers for null-valued keys

> **Warning:** Bare YAML keys with no value (`key:`) are equivalent to `key: null`. This means accidentally omitting a value will DELETE that key rather than set it to an empty string. Always use explicit values: `key: ""` for empty strings, `key: null` for intentional deletion.

**Profile-owned keys (`status-line`, `hooks`) in non-command-names mode:** The two profile-owned keys support null-as-delete at the YAML root level via the deep-merge writer -- see [Profile-Level Settings Routing](#profile-level-settings-routing). Both top-level and nested nulls are covered end-to-end:

- **Top-level null** (for example, `status-line: null`, `hooks: null`): deletes the entire on-disk key from `~/.claude/settings.json`.
- **Nested null** (for example, `hooks: {PreToolUse: null}`, or `padding: null` or `refresh-interval: null` under `status-line`): deletes only the nested sub-key while preserving the rest of the block (other hook event names, the rest of the status line entry). Under `status-line` an omitted member is deleted too, because Step 18 writes the status line whole.

The dict-membership construction in the data flow from YAML root to the writer preserves the distinction between "declared with explicit null" and "absent from YAML" -- only the former makes Step 18 delete the key. Leaving a profile-owned key out of a later configuration deletes nothing in Step 18 (see [Deferred Stale-Key Behavior](#deferred-stale-key-behavior-user-facing-contract) for the preservation contract): the hook groups or the status line an earlier run wrote under it stay in the file, and a run without `--remove-leftovers` lists as a leftover each one that an earlier run recorded in the profile's manifest and that still holds what the setup wrote. A run given `--remove-leftovers`, or a configuration switch accepted with `--switch-config`, removes those in Step 23; [Leftovers of earlier runs](#leftovers-of-earlier-runs) also covers the hook files they ran.

**Per-variable nulls in `user-settings.env` and `os-env-variables`:** a `null` value deletes the variable instead of setting a literal string. In non-isolated mode, `user-settings: {env: {VAR: null}}` deletes `env.VAR` from `~/.claude/settings.json` via the deep-merge writer (this also cleans up any stale literal value a prior run may have written). In isolated mode, `create_profile_config()` strips null-valued members recursively before the atomic `config.json` write -- absence equals deletion under atomic rebuild -- so a JSON `null` is never written for an `env` entry. `os-env-variables: {VAR: null}` deletes the OS-level variable from shell profiles or the Windows registry and excludes it from the env loader files.

#### `status-line`

Status line script configuration. The script file and optional config file are `hooks.files` entries, downloaded with the hook scripts to `~/.claude/{cmd}/hooks/` (with `command-names`) or `~/.claude/hooks/` (without).

- **Type:** `StatusLine | None`
- **Default:** `None`
- **Inheritance:** Standard override (child replaces parent)
- **Fields:**
  - `file` (str, required) -- Script filename; must exactly match the basename of a `hooks.files` entry (a path form like `hooks/statusline.py` fails validation)
  - `padding` (int, optional) -- Padding value
  - `refresh-interval` (int, optional, minimum 1) -- Re-runs the status line command every N seconds in addition to the event-driven updates; written as `settings.statusLine.refreshInterval`. Leave it unset to run the command only on events; set it when the status line shows time-based text or data that changes while the session is idle. Omitting the key or setting `refresh-interval: null` removes an interval an earlier run wrote, in a base install too, because Step 18 writes the status line in `~/.claude/settings.json` whole on every run, and `status-line: null` removes the whole entry. An isolated profile rebuilds its `config.json` on every run
  - `config` (str, optional) -- Config file reference (appended as command argument); matched against `hooks.files` basenames after query-parameter stripping and basename extraction
- **Note:** Both `file` and `config` (if specified) must exist in `hooks.files`. If `status-line` is configured, the `hooks` key must also be present. Keys other than `file`, `config`, `padding`, and `refresh-interval` fail model validation, and the setup ignores them with a warning.
- **Example:**

```yaml
hooks:
  files:
    - "hooks/statusline.py"
    - "configs/statusline-config.yaml"
  # events may reference other hooks.files entries; the status-line
  # references below already count as usage for these two files

status-line:
  file: "statusline.py"
  config: "statusline-config.yaml"
  padding: 0
  refresh-interval: 60
```

### Hooks

Event-driven hooks that run automatically during Claude Code sessions. Five hook types are supported: `command`, `http`, `prompt`, `agent`, and `mcp_tool`.

- **Type:** `Hooks | None`
- **Default:** `None`
- **Inheritance:** Standard override (child replaces parent) by default. When listed in `merge-keys`: composite merge. `files` and `helpers` lists are concatenated with deduplication by full file path string equality. `events` lists are concatenated without deduplication (each event is unique by its field combination).
- **Fields:**
  - `files` (list[str]) -- Script files to download to the hooks directory. Only used by command hooks and `status-line`.
  - `helpers` (list[str]) -- Shared modules to download to the same hooks directory, imported by the hook scripts (see [Hook Helpers](#hook-helpers))
  - `events` (list[HookEvent]) -- Event configurations

#### Hook Types

| Type       | Description                                                                | Required Fields  |
|------------|----------------------------------------------------------------------------|------------------|
| `command`  | Runs a `hooks.files` script, or a program on `PATH` in exec form (default) | `command`        |
| `http`     | Sends an HTTP POST request to a URL                                        | `url`            |
| `prompt`   | Single-turn LLM evaluation with no tool access                             | `prompt`         |
| `agent`    | Spawns a subagent with tool access for evaluation                          | `prompt`         |
| `mcp_tool` | Calls a tool on an already-configured MCP server                           | `server`, `tool` |

#### Common Fields (All Hook Types)

These fields apply to all five hook types:

| Field            | YAML Key         | Type   | Required | Description                                                                                                                                                          |
|------------------|------------------|--------|----------|----------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| `event`          | `event`          | `str`  | Yes      | Event name (for example, `PreToolUse`, `PostToolUse`, `Notification`); see [Recognized Event Names](#recognized-event-names)                                         |
| `matcher`        | `matcher`        | `str`  | No       | Regex pattern for matching (default: `""`)                                                                                                                           |
| `type`           | `type`           | `str`  | No       | Hook type: `command`, `http`, `prompt`, `agent`, or `mcp_tool` (default: `command`)                                                                                  |
| `if`             | `if`             | `str`  | No       | Permission rule syntax filter (for example, `"Bash(git *)"`, `"Edit(*.ts)"`)                                                                                         |
| `status-message` | `status-message` | `str`  | No       | Custom spinner message displayed while the hook runs                                                                                                                 |
| `once`           | `once`           | `bool` | No       | If true, runs only once per session then is removed (skills only)                                                                                                    |
| `timeout`        | `timeout`        | `int`  | No       | Timeout in seconds; must be positive (defaults vary by type: 600 for command, 30 for prompt, 60 for agent)                                                           |
| `id`             | `id`             | `str`  | No       | Stable identifier used solely as a [`components`](#components) selector for this event; unique across events when present, never written to the generated hooks JSON |

#### Type-Specific Fields

##### Command Hook Fields

| Field          | YAML Key       | Type        | Required | Description                                                                                                                                      |
|----------------|----------------|-------------|----------|--------------------------------------------------------------------------------------------------------------------------------------------------|
| `command`      | `command`      | `str`       | Yes      | Script filename listed in `hooks.files`, or, with `args`, a program on `PATH` or an absolute path (see [Programs on PATH](#programs-on-path))    |
| `config`       | `config`       | `str`       | No       | Config file reference (must exist in `hooks.files`). Toolbox-specific: appended as an argument to the script; never beside a program             |
| `args`         | `args`         | `list[str]` | No       | Argument list switching the command to exec form; `[]` for none (see [Command Hooks](#command-hooks))                                            |
| `async`        | `async`        | `bool`      | No       | If true, runs the command in the background without blocking                                                                                     |
| `async-rewake` | `async-rewake` | `bool`      | No       | If true, wakes the model on exit code 2; runs in the background in interactive or streaming-input sessions (see [Command Hooks](#command-hooks)) |
| `shell`        | `shell`        | `str`       | No       | Shell to use: `"bash"` (default) or `"powershell"`; cannot be combined with `args`                                                               |

##### HTTP Hook Fields

| Field              | YAML Key           | Type            | Required | Description                                                               |
|--------------------|--------------------|-----------------|----------|---------------------------------------------------------------------------|
| `url`              | `url`              | `str`           | Yes      | URL to send the HTTP POST request to                                      |
| `headers`          | `headers`          | `dict[str,str]` | No       | Additional HTTP headers. Values support `$VAR_NAME` env var interpolation |
| `allowed-env-vars` | `allowed-env-vars` | `list[str]`     | No       | Environment variable names permitted for interpolation into header values |

##### Prompt and Agent Hook Fields

| Field               | YAML Key            | Type   | Required | Description                                                                                     |
|---------------------|---------------------|--------|----------|-------------------------------------------------------------------------------------------------|
| `prompt`            | `prompt`            | `str`  | Yes      | Prompt text for LLM evaluation                                                                  |
| `model`             | `model`             | `str`  | No       | Model to use for the evaluation                                                                 |
| `continue-on-block` | `continue-on-block` | `bool` | No       | Prompt hooks only: a deny feeds its reason back to the agent and the turn continues (see below) |

##### MCP Tool Hook Fields

| Field    | YAML Key | Type   | Required | Description                                                                                    |
|----------|----------|--------|----------|------------------------------------------------------------------------------------------------|
| `server` | `server` | `str`  | Yes      | Name of an already-configured MCP server to invoke                                             |
| `tool`   | `tool`   | `str`  | Yes      | Name of the tool on that server to call                                                        |
| `input`  | `input`  | `dict` | No       | Arguments passed to the tool; string values support `${path}` interpolation from the hook JSON |

#### Field Matrix

Complete required/forbidden field matrix across all hook types:

| Field               | `command` | `http`    | `prompt`  | `agent`   | `mcp_tool` |
|---------------------|-----------|-----------|-----------|-----------|------------|
| `command`           | REQUIRED  | FORBIDDEN | FORBIDDEN | FORBIDDEN | FORBIDDEN  |
| `config`            | Optional  | FORBIDDEN | FORBIDDEN | FORBIDDEN | FORBIDDEN  |
| `args`              | Optional  | FORBIDDEN | FORBIDDEN | FORBIDDEN | FORBIDDEN  |
| `async`             | Optional  | FORBIDDEN | FORBIDDEN | FORBIDDEN | FORBIDDEN  |
| `async-rewake`      | Optional  | FORBIDDEN | FORBIDDEN | FORBIDDEN | FORBIDDEN  |
| `shell`             | Optional  | FORBIDDEN | FORBIDDEN | FORBIDDEN | FORBIDDEN  |
| `url`               | FORBIDDEN | REQUIRED  | FORBIDDEN | FORBIDDEN | FORBIDDEN  |
| `headers`           | FORBIDDEN | Optional  | FORBIDDEN | FORBIDDEN | FORBIDDEN  |
| `allowed-env-vars`  | FORBIDDEN | Optional  | FORBIDDEN | FORBIDDEN | FORBIDDEN  |
| `prompt`            | FORBIDDEN | FORBIDDEN | REQUIRED  | REQUIRED  | FORBIDDEN  |
| `model`             | FORBIDDEN | FORBIDDEN | Optional  | Optional  | FORBIDDEN  |
| `continue-on-block` | FORBIDDEN | FORBIDDEN | Optional  | FORBIDDEN | FORBIDDEN  |
| `server`            | FORBIDDEN | FORBIDDEN | FORBIDDEN | FORBIDDEN | REQUIRED   |
| `tool`              | FORBIDDEN | FORBIDDEN | FORBIDDEN | FORBIDDEN | REQUIRED   |
| `input`             | FORBIDDEN | FORBIDDEN | FORBIDDEN | FORBIDDEN | Optional   |
| `if`                | Optional  | Optional  | Optional  | Optional  | Optional   |
| `status-message`    | Optional  | Optional  | Optional  | Optional  | Optional   |
| `once`              | Optional  | Optional  | Optional  | Optional  | Optional   |
| `timeout`           | Optional  | Optional  | Optional  | Optional  | Optional   |

Setting a field marked FORBIDDEN on a hook type produces a validation error. Two combinations are additionally rejected on command hooks: `shell` together with `args` (exec form spawns the executable without a shell), and a non-positive `timeout` on any hook type.

#### Recognized Event Names

Claude Code 2.1.238 recognizes exactly these hook event names and rejects any other name at configuration load time:

`ConfigChange`, `CwdChanged`, `DirectoryAdded`, `Elicitation`, `ElicitationResult`, `FileChanged`, `InstructionsLoaded`, `MessageDisplay`, `Notification`, `PermissionDenied`, `PermissionRequest`, `PostCompact`, `PostToolBatch`, `PostToolUse`, `PostToolUseFailure`, `PreCompact`, `PreToolUse`, `SessionEnd`, `SessionStart`, `Setup`, `Stop`, `StopFailure`, `SubagentStart`, `SubagentStop`, `TaskCompleted`, `TaskCreated`, `TeammateIdle`, `UserPromptExpansion`, `UserPromptSubmit`, `WorktreeCreate`, `WorktreeRemove`

The toolbox warns about an event name outside this set but still writes it, so a configuration written for a newer Claude Code release keeps installing; a typo surfaces as the warning at setup time and as a load-time rejection by Claude Code.

#### Command Hooks

A command hook runs a hook script listed in `hooks.files` when the event fires, or, in exec form, a program installed on the machine (see [Programs on PATH](#programs-on-path)). For a script, `command` names its filename as listed in `hooks.files`. The toolbox processes command paths by prepending the appropriate runtime (`uv run --no-project --python 3.12` for `.py`, `node` for `.js`/`.mjs`/`.cjs`); for a Python script that declares PEP 723 inline metadata, the setup also builds the uv environment that command uses, so the hook's first launch installs nothing (see [Hook Environments](#hook-environments)). Built file paths are double-quoted in the generated command, so hooks directories containing spaces (for example a Windows home like `C:/Users/John Smith`) work in every shell.

The `config` field is a toolbox-specific extension: when set, the config file path is appended as an argument to the script. This field is not part of the official Claude Code hooks specification, and only a hook that runs a `hooks.files` script takes one.

Setting `args` switches the hook to exec form: Claude Code resolves `command` as an executable and spawns it directly with the argument list, without any shell; `args: []` selects exec form with no arguments. The toolbox folds the launcher into that shape -- for a Python script it emits `command: "uv"` with `run --no-project --python 3.12`, the resolved script path, the config path (when set), and your `args` entries as the argument list; for a JavaScript script it emits `command: "node"` the same way. No element is quoted, because there is no shell to word-split, so spaced hooks directories are safe in exec form too. `shell` cannot be combined with `args`.

`async: true` runs the hook in the background. `async-rewake: true` also runs it in the background and wakes the model when the command exits with code 2. Claude Code 2.1.280 puts an `async-rewake` hook in the background only in an interactive session or in one that streams its input, so a `claude -p` run with plain input waits for the hook to finish unless `async` is also true.

```yaml
hooks:
  files:
    - "hooks/linter.py"
    - "configs/linter-config.yaml"
  events:
    - event: "PostToolUse"
      matcher: "Edit|MultiEdit|Write"
      type: "command"
      command: "linter.py"
      config: "linter-config.yaml"
    - event: "PostToolUse"
      matcher: "Write"
      type: "command"
      command: "linter.py"
      args: ["--fix", "--level", "2"]
    - event: "Notification"
      type: "command"
      command: "linter.py"
      async: true
      async-rewake: true
      shell: "bash"
      status-message: "Running notification handler..."
```

##### Programs on PATH

An installed tool can ship hook commands of its own, such as a CLI that answers `my-tool hook session-start`. Wire such a command as an exec-form command hook: `command` names the program, on `PATH` or by absolute path, and `args` holds its arguments, with `args: []` for a program that takes none.

```yaml
hooks:
  events:
    - event: "SessionStart"
      type: "command"
      command: "my-tool"
      args: ["hook", "session-start"]
    - event: "Stop"
      type: "command"
      command: "my-tool"
      args: ["hook", "stop"]
      async-rewake: true
      timeout: 86400
    - event: "UserPromptSubmit"
      type: "command"
      command: "my-tool"
      args: ["hook", "prompt-submit"]
      async: true
```

The toolbox writes each hook as declared into the profile's `config.json` with `command-names`, or into `~/.claude/settings.json` without (see [Hooks Routing](#hooks-routing)). An event without a `matcher` lands in the `""` matcher group:

```json
{
  "SessionStart": [
    {"matcher": "", "hooks": [{"type": "command", "command": "my-tool", "args": ["hook", "session-start"]}]}
  ],
  "Stop": [
    {"matcher": "", "hooks": [{"type": "command", "command": "my-tool", "args": ["hook", "stop"], "asyncRewake": true, "timeout": 86400}]}
  ],
  "UserPromptSubmit": [
    {"matcher": "", "hooks": [{"type": "command", "command": "my-tool", "args": ["hook", "prompt-submit"], "async": true}]}
  ]
}
```

Claude Code spawns the program without a shell: it looks a bare name up on `PATH`, runs an absolute path as given, and hands each `args` entry to the program as one argument. In Claude Code 2.1.280, a program it cannot find fails the hook with a non-blocking error, and the session goes on.

The setup tells a program from a script, and refuses the entries that mix them, by these rules:

- A `command` equal to a `hooks.files` basename always runs that script, in either form. Only a name that matches no `hooks.files` entry is a program. A script that component selection drops stays a script: an event that still names it is a dangling reference, and the setup stops (see [components](#components)).
- A program needs exec form. A shell-form entry (no `args`) whose `command` matches no `hooks.files` entry fails validation with `hooks.events command "<command>" not found in hooks.files`, and the message names `args` as the way to declare a program. The setup stops before it installs anything, so it never drops the hook silently. Shell form stays reserved for `hooks.files` scripts, whose command the toolbox builds from the installed script path.
- `config` cannot accompany a program. The toolbox passes a config file only to a `hooks.files` script, so the setup refuses an entry that sets both; give the program its options in `args`.
- A `command` that names a `hooks.helpers` entry is an error in both forms (see [File Consistency Rules](#file-consistency-rules)).

The toolbox neither downloads nor installs the program. Install it on every machine the profile runs on, for example through [`dependencies`](#dependencies), so it is on the `PATH` Claude Code starts with. A program needs no `hooks.files` entry, so a `hooks` block may declare `events` alone, and [Hook Environments](#hook-environments) (Step 19) prepares no environment for it.

#### Hook Environments

The toolbox writes every Python command hook and status-line script as `uv run --no-project --python 3.12 "<hooks dir>/<file>"`. When the script declares [PEP 723](https://peps.python.org/pep-0723/) inline metadata (a `# /// script` block that lists its dependencies), uv builds a persistent environment for it on the first launch of that command: it resolves the dependencies, downloads them and installs them before the hook's own code starts. Left to itself, that first launch happens inside a Claude Code session, within the hook's timeout, and a package that cannot install fails the hook there. Step 19 of the setup builds the environment ahead of time, so the hook's first launch installs nothing.

After the hook files (Step 17) and the profile's settings file (Step 18) are in place, the setup runs this command for each such file:

```bash
uv sync --script "<hooks dir>/<file>" --python 3.12
```

The `uv` is the one on `PATH` when the setup started, resolved before Step 13 refreshes `PATH` from the Windows registry; when `PATH` holds none, it is the uv that started the setup, which `uv run` and `uvx` name in the `UV` variable. The path is the exact string the written hook command names, because uv keys a script environment by the path as spelled: `~/.claude/{cmd}/hooks/<file>` with `command-names` (or the directory a `user-settings.env` `CLAUDE_CONFIG_DIR` moves the profile to), `~/.claude/hooks/<file>` without, with forward slashes on every platform. `--python 3.12` requests the interpreter the hook command requests. The sync runs with the hooks directory as its working directory: `uv sync --script` reads a `uv.toml` or a `[tool.uv]` table from its working directory while the written `uv run --no-project` command does not, so a uv configuration in the directory you start the setup from never applies. uv's user-level configuration applies to both commands alike. The sync installs the dependencies and never runs the hook.

Step 19 prepares these files:

- Every command hook whose `command` names a Python file in `hooks.files`, in shell form and in exec form, and the `status-line` `file` when it is a Python script, each once.
- Of those, only a file with a line that reads exactly `# /// script`. A Python hook without that line runs on the interpreter alone and has no environment to build; Step 19 names it and moves on.
- Nothing else: `hooks.helpers` modules, `config` files, JavaScript hooks, commands outside `hooks.files`, and `http`, `prompt`, `agent` and `mcp_tool` hooks get no sync.

A block whose `# /// script` tag has no closing `# ///` line still counts as declared metadata. `uv run` fails on such a file at every launch, so the sync runs, fails the same way, and the setup reports the file.

The sync runs in the environment a session hands the hook. It starts from the setup's own process environment, applies the configuration's `os-env-variables` (a `null` entry removes the variable), and then the `env` block of each settings file a session of the profile reads, later files overriding earlier ones: `~/.claude/settings.json` for a run without `command-names`; the profile's `settings.json` and then its `config.json` with `command-names`. The setup reads those files from disk after Step 18 writes them, so values an earlier run, `/config` or a hand edit left there count as well. A `UV_CACHE_DIR`, an index URL or a proxy setting in any of these places therefore decides the same environment for the sync and for the hook. For a hook without a sidecar lockfile, the setup drops `UV_LOCKED` and `UV_FROZEN` from its sync: `uv run` ignores both for such a script with a warning, while `uv sync --script` refuses to run under them.

`uv lock --script <file>` writes a `<file>.lock` beside a script that pins its dependencies; deliver it as a `hooks.helpers` entry so it lands beside the script. The sync follows it as `uv run` does. When the lockfile no longer matches the script's metadata, the sync rewrites it exactly as the hook's first launch would, and in a profile that links `hooks/` from a source that write goes through the link into the source's copy.

A profile that links `hooks/` from a source prepares its own environments: its path through the link (`~/.claude/{cmd}/hooks/<file>`) differs from the source's, and uv keys each spelling to an environment of its own. Step 19 runs on every run that installs a profile: a `--profile NAME` re-run, each child of `--profile all`, a dependent refresh in Step 24, and a [scheduled update](#scheduled-profile-updates). A sync whose environment already matches completes offline, so a scheduled run needs the network here only for a new hook or a changed dependency, which the hook's first launch would need as well.

The installation summary and `--dry-run` list the candidates before you confirm, for example `Hook environments: lint.py, status.py (uv builds an environment after download for each file with PEP 723 metadata)`. The row names candidates, because the files download after consent and Step 19 checks each one for metadata. The completion summary counts the outcome, for example `Hook environments: 1 prepared, 1 without PEP 723 metadata`. When a sync fails, the other files still sync, and the run ends in the "Setup Completed with Errors" block instead of the completion summary. After the first failed sync, Step 19 runs `uv python find 3.12` once, in the same directory and environment, to learn whether uv can provide the interpreter the hooks run on; `uv python find` never downloads, so it fails when uv has no usable Python 3.12, and Step 19 then prints `uv cannot provide Python 3.12 for the hooks (exit code N)`. The errors block lists every failed file under `The following hook environments could not be prepared:` with its path and the command that retries it, `retry by hand: uv sync --script "<path>" --python 3.12`. What follows depends on that check:

- **uv cannot provide Python 3.12:** the block says so and names the repair, `Install it with: uv python install --reinstall 3.12`. The command installs Python 3.12, or replaces a uv-managed copy whose files are missing, such as one whose interpreter executable was deleted; a plain `uv python install 3.12` leaves such a copy as it is, because uv counts an installation as present while its directory exists. Run it, then re-run the setup or the `retry by hand` commands. With `UV_PYTHON_DOWNLOADS=never` in your environment, uv refuses the install and names the setting to change. The bootstrap commands name the same repair when uv cannot provide the Python 3.12 the setup itself runs on; see [uv cannot provide Python 3.12](#uv-cannot-provide-python-312).
- **uv provides Python 3.12:** the block adds a note to check the network, index and proxy settings the hook would use.

In both cases Claude Code fails the hook the same way when it starts it. The setup then exits with code 1, as it does for a failed [dependency](#dependencies). A wired hook file missing from the hooks directory, and no `uv` on the `PATH` the setup started with (the written hook commands need `uv` too), land in the same list without either note; Step 19 prints the reason for each (`Hook file not found: <path>`, `uv is not on PATH; ...`).

No configuration key turns the step on or off. uv owns the environments in its cache: a removed or deselected hook leaves its environment there, and `uv cache prune` manages that cache.

#### HTTP Hooks

Send an HTTP POST request to the specified URL when the event fires. No file processing is involved -- all fields are passed through to the profile configuration as-is.

```yaml
hooks:
  events:
    - event: "PostToolUse"
      matcher: "Write"
      type: "http"
      url: "http://localhost:8080/hooks/post-tool-use"
      headers:
        Authorization: "Bearer $MY_TOKEN"
        Content-Type: "application/json"
      allowed-env-vars:
        - "MY_TOKEN"
      timeout: 15
      status-message: "Sending webhook notification..."
```

#### Prompt Hooks

Send a prompt to the LLM for single-turn evaluation when the event fires. No tool access is available.

By default, a denying evaluation (`ok: false`) ends the turn. With `continue-on-block: true`, the deny still blocks the matched action, but its reason is fed back to the agent and the turn continues, so a steering hook can redirect the agent within the same turn. Claude Code supports this setting although its public hooks reference does not document it (verified against Claude Code 2.1.238); it applies to prompt hooks only.

```yaml
hooks:
  events:
    - event: "PreToolUse"
      matcher: "Bash"
      type: "prompt"
      prompt: "Check if this bash command is safe to execute"
      model: "sonnet"
      continue-on-block: true
      timeout: 30
```

#### Agent Hooks

Spawn a subagent with tool access for evaluation when the event fires. The subagent can use tools to perform its evaluation, unlike prompt hooks.

```yaml
hooks:
  events:
    - event: "PreToolUse"
      matcher: "Bash(rm *)"
      type: "agent"
      prompt: "Verify security implications of: $ARGUMENTS"
      model: "sonnet"
      timeout: 60
      if: "Bash(rm *)"
      once: true
```

#### MCP Tool Hooks

Call a tool on an already-configured MCP server when the event fires. The server must be connected in the session the hook runs in (for example, one declared under [`mcp-servers`](#mcp-servers)); the toolbox passes `server`, `tool`, and `input` through to the generated configuration as-is. String values inside `input` support `${path}` interpolation from the hook input JSON.

```yaml
hooks:
  events:
    - event: "PostToolUse"
      matcher: "Edit"
      type: "mcp_tool"
      server: "linter"
      tool: "lint_file"
      input:
        file_path: "${tool_input.file_path}"
      timeout: 20
```

#### File Consistency Rules

Hook file references are validated for **command hooks only**. HTTP, prompt, agent, and MCP tool hooks do not use file references and are excluded from file consistency validation.

The rules are enforced in two layers. The Pydantic model validates configurations that do not declare `inherit`; for a config that declares `inherit`, cross-references are decidable only on the resolved composition, so the model skips them. The setup script then validates every fully resolved configuration at runtime -- before the admin check, remote file validation, and any installation work -- listing all violations and exiting with code 1. When component selection filters the configuration, the setup re-validates the filtered result: a dangling event or `status-line` reference is still an error, while a file stranded by a deselected component is tolerated (see [Component Selection](#components)). A composition whose hook events or status-line reference a missing hook file therefore fails at setup time, not at hook execution.

1. Every file listed in `hooks.files` must be used by at least one command hook event or the `status-line` configuration
2. Every `command` of a shell-form command hook (one without `args`) must exist in `hooks.files`; an exec-form command hook (one with `args`) may instead name a program on `PATH` or an absolute path (see [Programs on PATH](#programs-on-path))
3. Every `config` in command hook events must exist in `hooks.files`, and only a hook whose `command` names a `hooks.files` script may set one
4. If `status-line` is configured, its `file` and `config` must exist in `hooks.files`
5. If `status-line` is configured but `hooks` is not defined, that is an error
6. No filename may appear in both `hooks.files` and `hooks.helpers`

Entries in `hooks.helpers` are exempt from rule 1 -- they exist precisely to be unreferenced. Naming a helper as a `command` (with or without `args`), a `config`, or a `status-line` `file`/`config` is an error that tells you to move the entry to `hooks.files`, because a referenced script or config is launched by Claude Code rather than imported by a script.

#### Hook Helpers

Hook scripts frequently share code -- a config loader, a formatting utility, a small client library. Declare those modules in `hooks.helpers` and they install into the same directory as the scripts in `hooks.files`, so a script reaches them as a sibling of itself:

```yaml
hooks:
  files:
    - "hooks/linter.py"
    - "hooks/statusline.py"
  helpers:
    - "hooks/hook_config_loader.py"
  events:
    - event: "PostToolUse"
      matcher: "Edit|MultiEdit|Write"
      type: "command"
      command: "linter.py"
```

```python
# Inside hooks/linter.py and hooks/statusline.py
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import hook_config_loader
```

`helpers` accepts the same source forms as `files` (a repository-relative path resolved against `base-url`, or a full URL). Helpers are never registered as a command: no helper name reaches the generated `hooks` JSON or the `statusLine` entry.

The destination follows the hook scripts, which is the point of the key. With `command-names`, both lists install into `~/.claude/{cmd}/hooks/`; without it, both install into `~/.claude/hooks/`; in a profile that links `hooks/` from a source, the scripts and their helpers are the source's, seen through the link. A helper can also travel as a [`files-to-download`](#files-to-download) entry: a destination that names the base config home (`~/.claude/hooks/helper.py`) is re-rooted beside the scripts in an isolated run (see [Paths that name the base config home](#paths-that-name-the-base-config-home)), while a destination outside the config home (`~/.config/...`) stays where it is written and is no sibling of the scripts. `hooks.helpers` stays the key to declare a helper with, for three reasons that hold in every mode.

Helpers carry no [component](#components) identity: a component selector cannot claim one, and deselecting a component never deletes one, whereas a downloaded file can be claimed by a component and removed with it. Scope a helper by scoping the scripts that import it -- an unused helper costs one download and nothing else, while a missing one breaks every script that imports it. The [File Consistency Rules](#file-consistency-rules) cover helpers, which no `files-to-download` entry gets: no filename may appear in both `hooks.files` and `hooks.helpers`, and a reference that names a helper is reported as a misplaced declaration.

Setup installs `hooks.files` and `hooks.helpers` as one set, and a `files-to-download` entry is no part of it: Step 4 downloads those entries, before Step 17 installs the hook files. Step 17 first downloads every entry of both lists into a staging directory inside the hooks directory, and moves the staged files into place only after every download succeeded, every helper before any script. A hook that a Claude Code session starts during the setup therefore never runs a new script beside an old or missing helper, and the installed set changes within the moments the moves take instead of across the whole download. Setup leaves a file whose content equals its installed copy as it is, timestamp included, and prints `Hook files unchanged; nothing moved into place` when every file matches. When a download fails, the error names each file that failed and the installed hook files stay unchanged. When a staged file cannot move into place (on Windows, a file that a running hook holds open can refuse the move), the error names the file and how many files had moved, and the installed set stays partially updated until you run the setup again. Either failure skips Step 19 (see [Hook Environments](#hook-environments)) and ends the run in the "Setup Completed with Errors" block with exit code 1.

#### Supported Script Types

For a `hooks.files` script, the toolbox picks the launcher by file extension:

- Python: `.py`, `.pyw` (through `uv run`)
- JavaScript: `.js`, `.mjs`, `.cjs` (through `node`)

Any other script runs directly, as an executable file. A program that a command hook names in exec form gets no launcher (see [Programs on PATH](#programs-on-path)).

#### Pass-Through Architecture

The setup script processes hooks differently based on type:

| Hook Type  | File Processing                                                                                                                   | Pass-Through Fields                                                           |
|------------|-----------------------------------------------------------------------------------------------------------------------------------|-------------------------------------------------------------------------------|
| `command`  | Script: launcher by file type (Python via `uv run`, JavaScript via `node`, any other file directly); program: written as declared | `args`, `async`, `async-rewake` (as `asyncRewake`), `shell` + common fields   |
| `http`     | No (pure pass-through)                                                                                                            | `url`, `headers`, `allowed-env-vars` (as `allowedEnvVars`) + common fields    |
| `prompt`   | No (pure pass-through)                                                                                                            | `prompt`, `model`, `continue-on-block` (as `continueOnBlock`) + common fields |
| `agent`    | No (pure pass-through)                                                                                                            | `prompt`, `model` + common fields                                             |
| `mcp_tool` | No (pure pass-through)                                                                                                            | `server`, `tool`, `input` + common fields                                     |

#### Complete Hooks Example

```yaml
hooks:
  files:
    - "hooks/linter.py"
    - "hooks/security-check.js"
    - "configs/linter-config.yaml"
  helpers:
    # Imported by linter.py from its own directory, never launched directly
    - "hooks/hook_config_loader.py"
  events:
    # Command hook with config file
    - event: "PostToolUse"
      matcher: "Edit|MultiEdit|Write"
      type: "command"
      command: "linter.py"
      config: "linter-config.yaml"
    # Command hook with async and shell
    - event: "Notification"
      type: "command"
      command: "security-check.js"
      async: true
      shell: "bash"
      status-message: "Running security check..."
    # Program on PATH, run in exec form (not listed in hooks.files)
    - event: "SessionStart"
      type: "command"
      command: "my-tool"
      args: ["hook", "session-start"]
    # HTTP webhook
    - event: "PostToolUse"
      matcher: "Write"
      type: "http"
      url: "http://localhost:8080/hooks/write"
      headers:
        Authorization: "Bearer $API_TOKEN"
      allowed-env-vars:
        - "API_TOKEN"
      timeout: 15
    # Prompt hook for safety check
    - event: "PreToolUse"
      matcher: "Bash"
      type: "prompt"
      prompt: "Check if this bash command is safe to execute"
      timeout: 30
    # Agent hook for security review
    - event: "PreToolUse"
      matcher: "Bash(rm *)"
      type: "agent"
      prompt: "Verify security implications of: $ARGUMENTS"
      model: "sonnet"
      timeout: 60
      if: "Bash(rm *)"
      once: true
```

#### Hooks Routing

Hooks are routed to different target files based on whether `command-names` is specified. Both paths share the same pure builder `_build_hooks_json()` for the `hooks` key universe:

| Scenario                | Target File                    | Write Mechanism                                        | Hook Files Directory     |
|-------------------------|--------------------------------|--------------------------------------------------------|--------------------------|
| `command-names` present | `~/.claude/{cmd}/config.json`  | `create_profile_config()` (atomic overwrite)           | `~/.claude/{cmd}/hooks/` |
| `command-names` absent  | `~/.claude/settings.json`      | `write_profile_settings_to_settings()` (deep-merge)    | `~/.claude/hooks/`       |

When `command-names` is absent, the setup writes hooks to the global `~/.claude/settings.json` via `write_profile_settings_to_settings()` as part of the 2-key `PROFILE_OWNED_KEYS` delta. The writer delegates to `_write_merged_json()`, which deep-merges the `hooks` dict into the existing file: disjoint event names (in the delta but not on disk, and vice versa) compose additively, and the per-event matcher-group lists are unioned with structural dedupe across runs (every list at every depth is unioned under the universal array-union contract). All other keys -- user-managed keys, other profile-owned keys not in the current delta, and Step 14 `user-settings` contributions -- are preserved. See [Profile-Level Settings Routing](#profile-level-settings-routing) for the full contract.

**Re-run behavior:** When the YAML re-declares `hooks`, the deep-merge writer recurses into the existing `hooks` dict. Disjoint event names compose additively across runs. For the same event name, matcher groups accumulate: two matcher groups with the same `matcher` string but different inner handlers from different runs coexist as separate entries (naive structural dedupe -- they are not structurally equal, so neither is discarded). Structurally identical matcher groups collapse to one, making repeat runs with the same YAML idempotent. This matches [Claude Code's native cross-scope merge semantics](https://code.claude.com/docs/en/settings); at runtime, Claude Code deduplicates command hooks by command string and HTTP hooks by URL (per the [Claude Code hooks documentation](https://code.claude.com/docs/en/hooks): "Command hooks are deduplicated by command string, and HTTP hooks are deduplicated by URL"), so on-disk consolidation is unnecessary. To fully clear stale events for a specific event name, set `hooks: {EventName: null}` to delete just that event list; declaring a new list under the same event name unions with existing entries rather than replacing them.

**Deleting hooks:** Setting `hooks: null` at YAML root level deletes the entire `hooks` key from `~/.claude/settings.json` via RFC 7396 null-as-delete. Setting `hooks: {EventName: null}` deletes just that event list while preserving the other events under `hooks`. Leaving `hooks` out of a later configuration deletes nothing in Step 18 (see [Deferred Stale-Key Behavior](#deferred-stale-key-behavior-user-facing-contract)): the hook groups stay in the file, and so does the status line unless the configuration sets `status-line: null`. A run without `--remove-leftovers` lists as a leftover each of them that an earlier run recorded in the profile's manifest and that still holds what the setup wrote. A run given `--remove-leftovers`, or a configuration switch accepted with `--switch-config`, removes those in Step 23, and from a group you or Claude Code changed since only the hooks the setup wrote (see [Base settings.json](#base-settingsjson)). Step 23 removes them before it looks at the hook files, so a hook file that only they ran leaves in the same step while it still holds the bytes the setup wrote; the rules for hook files and helpers are in [Leftovers of earlier runs](#leftovers-of-earlier-runs).

The installation summary distinguishes between the two routing targets:

- With `command-names`: `Hooks: N configured (in config.json)`
- Without `command-names`: `Hooks: N configured (in settings.json)`

### components

Author-defined selectable component groups. Components let a configuration author group items from the eight selectable sections -- `agents`, `slash-commands`, `rules`, `skills`, `files-to-download`, `mcp-servers`, `dependencies`, and `hooks` -- into named units the end user can pick at setup time (interactively via the checkbox picker, or non-interactively via `--select`/`--with`/`--without`). An item claimed by at least one component installs only when a selected component claims it; an item claimed by no component is mandatory, never appears in any picker, and always installs. A configuration without a `components:` key behaves exactly as before -- the feature is entirely opt-in.

```yaml
components:
  - name: core
    label: "Core tooling"
    description: "Base agent, rules, and the linter hook"
    includes:
      agents: ["agents/my-agent.md"]
      rules: ["rules/style.md"]
      hooks: ["post-edit-lint", "hooks/linter.py"]
  - name: mcp
    label: "MCP servers"
    requires: [core]
    includes:
      mcp-servers: ["context-server"]
  - name: extras
    label: "Optional extras"
    default: false
    bundles: [mcp]
    includes:
      files-to-download: ["~/.claude/extra.txt"]
      dependencies: ["npm install -g some-tool"]
```

#### Component Fields

| Field         | Type              | Required | Default | Description                                                                                                                                                                                                               |
|---------------|-------------------|----------|---------|---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| `name`        | `str`             | **Yes**  | --      | Unique identifier used with `--select`/`--with`/`--without`. Lowercase letters, digits, dots, underscores, hyphens; must start with a letter or digit. The literals `all` and `none` are reserved as `--select` sentinels |
| `label`       | `str`             | No       | `None`  | Human-readable name shown in the picker and the installation summary (falls back to `name`)                                                                                                                               |
| `description` | `str`             | No       | `None`  | Hint line shown in the picker and in `--list-components` output                                                                                                                                                           |
| `default`     | `bool`            | No       | `true`  | Whether the component is pre-selected (checked in the picker; included in `--yes` and non-interactive runs)                                                                                                               |
| `requires`    | `list[str]`       | No       | `[]`    | Hard edges: components transitively auto-included whenever this component is selected (wins over `--without` with a warning; cycles are tolerated)                                                                        |
| `bundles`     | `list[str]`       | No       | `[]`    | Soft edges: components pre-selected together with this component; the user may still deselect them, and `--without` removes them                                                                                          |
| `includes`    | `dict[str, list]` | **Yes**  | --      | Mapping of selectable section name to the item selectors this component claims (must claim at least one item)                                                                                                             |

#### Selector Identities

Each section's selectors use its existing merge identity, so a selector is written exactly the way the item appears in the YAML:

| Section                             | Selector                                                                                                                                  |
|-------------------------------------|-------------------------------------------------------------------------------------------------------------------------------------------|
| `agents`, `slash-commands`, `rules` | The exact path string as written in the list                                                                                              |
| `skills`, `mcp-servers`             | The entry's `name`                                                                                                                        |
| `files-to-download`                 | The entry's `dest`; a directory dest (trailing `/` or `\`) is also matchable by its normalized final file path (`dest` + source filename) |
| `dependencies`                      | The exact command string, matched across every platform list                                                                              |
| `hooks`                             | A `hooks.events[].id` (see the `id` common field) or a path string present in `hooks.files`; `hooks.helpers` entries carry no identity    |

Validation fails fast on duplicate component names, dangling `requires`/`bundles` references, `includes` keys outside the selectable sections, selectors matching no item, duplicate hook event ids, and distinct `files-to-download` entries sharing a final path (which would make selectors ambiguous).

#### Selection Flow

1. The base set is the author defaults, unless `--select` replaces it entirely (`--select all` selects every component; `--select none` selects none).
2. `--with` adds names to the set; `bundles` edges then softly expand it; `--without` removes names.
3. The interactive picker (a questionary checkbox, falling back to a numbered toggle prompt when questionary is unavailable or the console cannot render it) runs only when no selector flag was given, neither `--yes` nor `--dry-run` is set, and an interactive terminal is available. Non-interactive runs silently use the author defaults.
4. The hard `requires` closure runs last: deselecting a component that a selected component requires brings it back with a warning and an `[auto: required by '...']` marker in the summary.

The installation summary shows a `Components:` block with `[x]`/`[ ]` rows, auto-include causes, and a copy-pasteable `Replay:` selector line (`--select ...`, plus `--without ...` for the skipped components so bundle edges do not re-add them, plus `--command-names ...` when the command names came from that flag or its variable) reproducing the selection non-interactively. `--list-components` prints the registry (names, labels, defaults, edges, and per-section item counts) and exits without installing.

Selection resolves before the Windows admin-elevation check and before remote file validation, so deselected items never trigger UAC prompts, network fetches, or authentication prompts.

CI model validation of a config that declares `inherit` skips the cross-reference checks (selector resolution, `requires`/`bundles` references, and the duplicate final-path check): the full item and component sets exist only after inheritance resolution, so those checks run at setup time against the resolved configuration instead. Within-file invariants (duplicate component names, duplicate hook event ids) stay enforced on every file.

During inheritance resolution, selectors for the path-identity sections (`agents`, `slash-commands`, `rules`, and `hooks` file paths) are resolved with the same rules as the items they claim: write the same string in the item list and the selector, and both resolve identically against the declaring file's source. Hook event ids and already-absolute selectors pass through unchanged; a component claiming an item another file contributes uses that item's resolved form.

An inherited registry survives composition like any other undeclared key: a key the composing config does not declare SURVIVES from its parent, and `merge-keys` only chooses merge-versus-replace for keys the child declares. When a composition removes items a parent's registry claims (for example by replacing `hooks` or emptying `skills`), the composing config must override the registry itself -- declare `components: []` to drop selectability entirely, or declare a replacement registry claiming only surviving items.

Deselection also uninstalls. A re-run that deselects a component removes what an earlier run installed for it: deselected MCP servers are removed via `claude mcp remove` for every non-profile scope (`user`, `local`, `project`; the profile `mcp.json` is rebuilt from the filtered configuration each run), toolbox-written hook entries of deselected events are stripped from the shared `settings.json` (matched quote-insensitively on the command, so entries written by versions that built unquoted paths still match), and deselected skill directories, agent/command/rule files, hook files, and downloaded files are deleted from their install locations. The removal plan derives entirely from the current configuration (every claimed item is named there), so no on-disk state is required; removals appear in the installation summary as `[REMOVE]` rows and are previewed without acting under `--dry-run`. Dependencies are never uninstalled: arbitrary install commands cannot be reversed.

Deselection is also re-validated. After the selection filter is applied, the setup re-runs the hooks-files consistency check on the filtered configuration: a surviving hook event or `status-line` reference whose file was dropped with a deselected component stops the setup with exit code 1 and the guidance `The selected components leave hook references dangling` (fix by selecting the component that provides the file, or by claiming the event and its file together in the registry). The check covers exec-form events too: a `command` with `args` that names a `hooks.files` script the selection dropped is a dangling reference, and the setup never runs it as a program on PATH. A file stranded in the opposite direction -- kept while its only referencing event was deselected -- is tolerated as deselection residue and only downloads unused.

## Advanced Topics

### Configuration Inheritance

The `inherit` key allows a configuration to extend a parent configuration. It accepts a single string for standard recursive inheritance or a list of strings/structured objects for explicit composition chains (see [List Inherit (Composition Chains)](#list-inherit-composition-chains)).

#### How Inheritance Works

- Child values completely **replace** parent values for the same top-level key by default
- Use `merge-keys` to selectively **merge** (extend) specific keys instead of replacing them -- see [Selective Merge (merge-keys)](#selective-merge-merge-keys)
- Maximum inheritance depth is 10 levels
- Circular dependencies are detected automatically
- The `version` key is extracted from the root config **before** inheritance resolution
- Both `inherit` and `merge-keys` are stripped from the final merged configuration

#### Resource Path Resolution in Inheritance

When configurations are inherited across different sources (e.g., a GitHub-hosted parent and a local child), relative file paths in each config are resolved using that config's own source location and `base-url`. This ensures that files referenced by a parent config are found at the correct location regardless of where the child config is stored.

**How it works:**

- Each parent config's relative resource paths (agents, rules, slash-commands, hook files and helpers, files-to-download sources, skill bases, and system prompts) are resolved to absolute URLs or paths **before** merging with child values. `status-line` and hook event `command`/`config` references are `hooks.files` basenames, or for an exec-form `command` a program name or absolute path, not resource paths, so they are never rewritten
- The resolution uses the parent config's own `config_source` (where it was loaded from) and `base-url`
- Child (leaf) config paths continue to be resolved at validation time using the leaf's own source

**Example:** A GitHub-hosted parent with a local child:

```yaml
# Parent (hosted at https://raw.githubusercontent.com/org/repo/main/parent.yaml)
agents:
  - "agents/shared-agent.md"       # Resolved to https://raw.githubusercontent.com/org/repo/main/agents/shared-agent.md
rules:
  - "rules/coding-standards.md"    # Resolved to https://raw.githubusercontent.com/org/repo/main/rules/coding-standards.md
```

```yaml
# Child (local file: ~/my-project/config.yaml)
inherit: "https://raw.githubusercontent.com/org/repo/main/parent.yaml"
agents:
  - "agents/local-agent.md"        # Resolved locally from ~/my-project/ at validation time
```

After inheritance resolution, the merged config contains both the GitHub-resolved parent paths and the local child paths. Each is resolved from the correct source.

**Key points:**

- A child `base-url` does **not** affect parent resource paths. Each config level's `base-url` governs only its own resources.
- Skills `base` paths ignore `base-url` by design -- they are resolved directly from the config source.
- Already-absolute paths and full URLs pass through resolution unchanged.

#### Inheritance Path Resolution

The `inherit` value uses the same routing as config sources:

- **URL:** Starts with `http://` or `https://` -- fetched directly
- **Local path:** Contains path separators or starts with `.` -- loaded from disk
- **Repository name:** Everything else -- fetched from the artifacts-public repository

#### Example

```yaml
# base.yaml
name: "Base Environment"
user-settings:
  model: "sonnet"
agents:
  - "agents/core-agent.md"
```

```yaml
# child.yaml
inherit: "base.yaml"
name: "Extended Environment"  # Overrides parent's name
agents:                       # Completely REPLACES parent's agents list
  - "agents/core-agent.md"
  - "agents/extra-agent.md"
user-settings:                # Completely REPLACES parent's user-settings (not in merge-keys)
  effortLevel: "high"
# The parent's user-settings.model is NOT inherited here, because user-settings
# uses replace semantics by default. Add 'merge-keys: [user-settings]' to deep-merge
# the parent's model with the child's effortLevel instead.
```

### List Inherit (Composition Chains)

The `inherit` key also accepts a list of configuration paths for explicit composition chains. The list may contain plain strings (backward compatible) and structured objects with per-entry merge-keys. Four mandatory rules govern list inherit behavior:

#### Rule 1: Own inherit stripped

Each listed file's own `inherit` key is **completely ignored** in list composition mode. It does not participate in chain resolution. The user explicitly specifies the full chain in one place -- if additional parent files are needed, they must be added to the list in the correct order.

#### Rule 2: Equivalent to separate-file chains

`inherit: [base.yaml, extensions.yaml]` behaves **identically** to:

- `leaf.yaml` sets `inherit: extensions.yaml`
- `extensions.yaml` sets `inherit: base.yaml`

Resolution order is left-to-right: the first entry is the base (lowest priority), subsequent entries override earlier ones, and the leaf config overrides everything.

#### Rule 3: Own merge-keys stripped, per-entry from leaf

Each listed file's own `merge-keys` key is **stripped and ignored**. Per-entry merge behavior is controlled by the leaf config using structured inherit entries: `{config: ..., merge-keys: [...]}`.

This design reflects the principle that **merge-keys are a property of the relationship between the leaf and each listed entry**, not an intrinsic property of the listed config. A config file's own `merge-keys` may have been written for a different inheritance context and should not leak into an unrelated composition chain.

Without structured entries, all composition steps use replace semantics (no merging between entries). To merge specific keys at a composition step, use a structured entry with `merge-keys`.

#### Rule 4: Leaf merge-keys for final step

The leaf config's top-level `merge-keys` applies to the **final composition step** (leaf on top of the accumulated base). This is orthogonal to per-entry merge-keys -- Rule 3 controls how listed entries compose with each other, while Rule 4 controls how the leaf merges on top.

#### Structured Inherit Entries

The inherit list accepts mixed entries: plain strings and structured objects.

**Plain string entry** (replace semantics at that step):

```yaml
inherit:
  - base.yaml
  - extensions.yaml
```

**Structured entry** (per-entry merge-keys at that step):

```yaml
inherit:
  - base.yaml
  - config: extensions.yaml
    merge-keys:
      - agents
      - rules
```

Structured entries have the following fields:

| Field        | Type         | Required | Description                                               |
|--------------|--------------|----------|-----------------------------------------------------------|
| `config`     | `str`        | Yes      | Configuration source (URL, path, or repo name)            |
| `merge-keys` | `list[str]`  | No       | Keys to merge instead of replace at this composition step |

The `merge-keys` in a structured entry accepts the same values as the top-level `merge-keys` directive: `dependencies`, `agents`, `slash-commands`, `rules`, `skills`, `files-to-download`, `hooks`, `mcp-servers`, `global-config`, `user-settings`, `os-env-variables`, `components`.

Plain strings and structured entries can be mixed in the same list:

```yaml
inherit:
  - base.yaml                    # Plain string (replace semantics)
  - config: extensions.yaml      # Structured (merge agents and rules)
    merge-keys:
      - agents
      - rules
  - overrides.yaml               # Plain string (replace semantics)
```

> **Note:** Per-entry merge-keys on the **first** entry in the list is a no-op (there is no predecessor to merge with). The first entry always becomes the base.

#### Virtual Chain Equivalence

`inherit: [A, B, C]` is equivalent to creating a virtual chain of separate files:

```text
A (base, no inherit)
B_virtual (inherits A, own inherit + merge-keys stripped, per-entry merge-keys from leaf applied)
C_virtual (inherits B_virtual, own inherit + merge-keys stripped, per-entry merge-keys from leaf applied)
leaf (inherits C_virtual, leaf's top-level merge-keys applied)
```

#### Single-Element List

- `inherit: ["x"]` (plain string) is normalized to `inherit: "x"` and uses the standard recursive single-string path. The file `x.yaml`'s own `inherit` **is** recursively resolved.
- `inherit: [{config: "x", merge-keys: [agents]}]` (structured entry) routes to composition mode. The file's own `inherit` and `merge-keys` are stripped per Rules 1 and 3.

#### Example

```yaml
# base.yaml
name: "Base"
agents:
  - "agents/core-agent.md"
rules:
  - "rules/base-rule.md"
user-settings:
  model: "sonnet"
os-env-variables:
  SHARED_VAR: "from_base"
  BASE_VAR: "base_val"

# extensions.yaml (has own inherit and merge-keys that will be ignored in list mode)
name: "Extensions"
inherit: "some-parent.yaml"  # IGNORED (Rule 1)
merge-keys:                  # IGNORED (Rule 3)
  - agents
  - rules
agents:
  - "agents/extra-agent.md"
rules:
  - "rules/extra-rule.md"
os-env-variables:
  SHARED_VAR: "from_extensions"
  EXT_VAR: "ext_val"

# leaf.yaml -- per-entry merge-keys specified in the leaf
inherit:
  - base.yaml
  - config: extensions.yaml
    merge-keys:
      - agents
      - rules
name: "My Environment"
merge-keys:
  - os-env-variables
user-settings:
  model: "opus"
os-env-variables:
  LEAF_VAR: "leaf_val"
```

Result:

- `agents`: `["agents/core-agent.md", "agents/extra-agent.md"]` -- merged by the structured entry's `merge-keys` (Rule 3)
- `rules`: `["rules/base-rule.md", "rules/extra-rule.md"]` -- merged by the structured entry's `merge-keys` (Rule 3)
- `user-settings`: `{"model": "opus"}` -- `user-settings` is not in per-entry merge-keys and not in the leaf's top-level `merge-keys`, so it uses replace semantics: extensions declares none, then the leaf replaces with its own `user-settings`
- `name`: `"My Environment"` -- leaf overrides
- `os-env-variables`: `{"SHARED_VAR": "from_extensions", "EXT_VAR": "ext_val", "LEAF_VAR": "leaf_val"}` -- extensions is not in per-entry merge-keys, so it REPLACES base's `os-env-variables` (dropping `BASE_VAR`); then the leaf's top-level `merge-keys: [os-env-variables]` shallow-merges the leaf on top, adding `LEAF_VAR`
- `some-parent.yaml` referenced in extensions.yaml's own inherit is **never loaded** (Rule 1)
- extensions.yaml's own `merge-keys: [agents, rules]` is **ignored** (Rule 3)

### Selective Merge (`merge-keys`)

By default, child configurations completely replace parent values at the top level. The `merge-keys` directive enables selective extension: child values are merged with parent values for specified keys instead of replacing them.

#### Syntax

```yaml
inherit: base-config.yaml
merge-keys:
  - agents
  - mcp-servers
  - dependencies
```

#### Per-Level Evaluation

`merge-keys` is evaluated at each inheritance level independently. It is NOT inherited or accumulated across levels. A replace at level N resets the accumulated value; a merge at level N+1 extends from level N's resolved value only.

Example -- 4-level chain:

```text
Level 1 (source):  agents: [A, B]
Level 2 (merge):   merge-keys: [agents], agents: [C]     => [A, B, C]
Level 3 (replace): agents: [D]                            => [D]
Level 4 (merge):   merge-keys: [agents], agents: [E]     => [D, E]
```

If all levels 2-4 use merge: `[A, B, C, D, E]`.

#### Merge Strategies by Key Type

| Type                            | Keys                                  | Strategy                                                                                                                                                                                      |
|---------------------------------|---------------------------------------|-----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| String list                     | `agents`, `slash-commands`, `rules`   | Concatenate parent + child; deduplicate by string equality; parent items first                                                                                                                |
| Named list (by `name`)          | `mcp-servers`, `skills`, `components` | Identity-based: child overrides parent in-position; new items appended                                                                                                                        |
| Named list (by final file path) | `files-to-download`                   | Identity-based: child overrides parent in-position; new items appended                                                                                                                        |
| Per-platform dict               | `dependencies`                        | Per-platform sub-key list concatenation with deduplication                                                                                                                                    |
| Composite                       | `hooks`                               | `files` and `helpers`: concat + dedup by full path; `events`: concat (no dedup)                                                                                                               |
| Deep dict                       | `global-config`                       | `deep_merge_settings()` with `array_union_keys=set()`: objects merge, every child array replaces the parent's; child `null` carried forward                                                   |
| Deep dict                       | `user-settings`                       | `deep_merge_settings()` with `DEFAULT_ARRAY_UNION_KEYS`: objects merge, `permissions.allow`/`deny`/`ask` unioned, every other child array replaces the parent's; child `null` carried forward |
| Shallow dict                    | `os-env-variables`                    | Shallow merge; child overrides; child `null` carried forward as a deletion request                                                                                                            |

The `files-to-download` identity is the normalized final file path: a `dest` ending with `/` or `\` is combined with the source filename (query parameters stripped) before matching, so distinct files sharing a directory dest keep distinct identities. See [`files-to-download`](#files-to-download) for details.

> **Note:** The `global-config` and `user-settings` rows above describe the YAML inheritance layer only -- how `merge-keys` composes parent and child configurations before the writer touches disk. The `user-settings` deep merge covers its nested `env` block (Claude-session environment variables). The on-disk writers (`write_global_config()`, `write_user_settings()`, `write_profile_settings_to_settings()`) then apply the universal array-union contract: every list at every depth is unioned with the list the target file already holds (structural dedupe), independent of `DEFAULT_ARRAY_UNION_KEYS`, so a resolved array keeps the elements the file held before the run. In isolated mode, `config.json` is rebuilt from the resolved `user-settings` each run instead. See [Profile-Level Settings Routing](#profile-level-settings-routing) for the on-disk write contract.

#### Non-Mergeable Keys

Keys not listed in the 12 mergeable keys (such as `name`, `command-defaults`, `status-line`) always use replace semantics, regardless of `merge-keys`.

#### Complete Merge Example

```yaml
# base.yaml
name: "Base Environment"
agents:
  - "agents/core-agent.md"
mcp-servers:
  - name: "context-server"
    transport: "http"
    url: "http://localhost:8000/mcp"
dependencies:
  common:
    - "uv tool install ruff"
```

```yaml
# child.yaml
inherit: "base.yaml"
merge-keys:
  - agents
  - mcp-servers
  - dependencies
name: "Extended Environment"  # Replaces (not in merge-keys)
agents:
  - "agents/extra-agent.md"  # Appended to parent's list
mcp-servers:
  - name: "context-server"   # Replaces parent's context-server in-position
    transport: "http"
    url: "http://localhost:9000/mcp"
  - name: "new-server"       # Appended (new identity)
    command: "npx @example/new-mcp"
dependencies:
  common:
    - "uv tool install ty"  # Appended to parent's common list
  linux:
    - "sudo apt-get install -y shellcheck"  # New platform
```

Result after merge:

- `name`: `"Extended Environment"` (replaced)
- `agents`: `["agents/core-agent.md", "agents/extra-agent.md"]` (merged)
- `mcp-servers`: context-server with updated URL at index 0, new-server appended (merged)
- `dependencies.common`: `["uv tool install ruff", "uv tool install ty"]` (merged)
- `dependencies.linux`: `["sudo apt-get install -y shellcheck"]` (new platform from child)

### Authentication for Private Repositories

When using configurations from private repositories, you need to provide authentication credentials.

#### Auth Precedence

Authentication is resolved in this order (highest priority first):

1. **Explicit override** -- `CLAUDE_CODE_TOOLBOX_ENV_AUTH` environment variable, format `"header:value"`, `"header=value"`, or plain token
2. **URL-specific environment variables** -- `GITLAB_TOKEN` for GitLab URLs, `GITHUB_TOKEN` for GitHub URLs
3. **Generic token** -- `REPO_TOKEN` environment variable (auto-detects repository type)
4. **The host CLI's stored login** -- the token `gh auth token --hostname <host>` prints for a GitHub URL, or the one `glab auth status --hostname <host> --show-token` reports for a GitLab URL, when that CLI is installed and logged in to the configuration's host; the setup says which CLI's login it uses and never prints, logs or stores the token
5. **Interactive prompt** -- If a terminal is available and the repository type is detected

Every variable above can be set for a single run with the repeatable `--env` flag, identically in every shell: `--env GITHUB_TOKEN=... --env GITLAB_TOKEN=...`. Values passed on the command line are visible in shell history and the process list; prefer real environment variables for secrets when that matters.

The first four sources work without a terminal, which is what a [scheduled update](#scheduled-profile-updates) needs: a job runs with the environment its scheduler hands it and the host CLIs' stored logins, so a token given with `--env`, typed at the prompt or exported by a shell profile is not there when the job runs. A run that registers or keeps a job checks every host it authenticated to (the configuration's, an inherited configuration's, a downloaded file's) and warns `The scheduled update job cannot authenticate to <host>` for each one that neither a variable in the job's environment nor a stored login covers, naming the remedies: log in with `gh auth login --hostname <host>` (`glab auth login --hostname <host>`), or set the variable where the job reads it (see [Credentials of an unattended run](#scheduled-profile-updates)).

#### Variable Scopes

| Variable                       | Scope                                 | Description                                     |
|--------------------------------|---------------------------------------|-------------------------------------------------|
| `GITHUB_TOKEN`                 | Python-level (auto-detected from URL) | GitHub PAT with `repo` scope                    |
| `GITLAB_TOKEN`                 | Python-level (auto-detected from URL) | GitLab PAT with `read_repository` scope         |
| `REPO_TOKEN`                   | Python-level (auto-detected from URL) | Generic token, auto-detects repo type           |
| `CLAUDE_CODE_TOOLBOX_ENV_AUTH` | Python-level (explicit override)      | Custom header format: `Header-Name:token-value` |

#### URL Handling

- The setup recognizes a GitHub URL by its host: `github.com`, a subdomain of it such as `api.github.com`, or `raw.githubusercontent.com`. It recognizes a GitLab URL by a host name that contains `gitlab`, or by the GitLab API form (`/api/v4/projects/`) on any host. The token variables, the CLI logins, the prompt and a plain-token `CLAUDE_CODE_TOOLBOX_ENV_AUTH` apply to recognized URLs only
- For any other host, such as a GitHub Enterprise Server instance, set `CLAUDE_CODE_TOOLBOX_ENV_AUTH` in `Header-Name:value` form, and the setup sends that header. For a GitLab instance whose host name does not contain `gitlab`, give the API form of the URL, and the GitLab credentials above apply
- GitLab web URLs (`/-/raw/`) of a recognized GitLab host are automatically converted to API format
- GitHub raw URLs are automatically converted to API URLs
- Public access is attempted first; authentication is applied only on 401/403/404 responses
- GitHub Pages URLs (`*.github.io`) are never treated as repository URLs -- no auth prompt is issued for them even on 404 responses
- For GitHub 404 responses, the setup script probes `api.github.com/repos/{owner}/{repo}` unauthenticated to distinguish missing files in public repositories (no auth prompt) from private or nonexistent repositories (auth prompt)

#### Certificate Verification

The setup verifies the certificate of every HTTPS server it requests itself (the configuration, the files it references, and the Node.js release documents and installers) against the operating system's trust store: the keychain on macOS, the certificate store on Windows, and the certificate authorities of the distribution's certificate store on Linux. The certificate of a server whose certificate authority your administrator installed on the machine, such as a self-hosted GitLab, therefore verifies with no further setup, also when Python's own certificate bundle does not know that authority.

When a certificate still fails verification, for example a self-signed one, the setup prints `SSL certificate verification failed, trying with unverified context` and sends that download again without verifying the certificate. Authentication works the same way over that connection: the 404 a GitLab instance answers without a token for a private project leads to the credentials above, and the download continues with them. An unverified connection does not prove that the server is the one the URL names, and your token travels over it, so remove the cause of the failure to get a verified connection: [SSL certificate verification failed](#ssl-certificate-verification-failed) lists the causes and what removes each.

The Claude Code installer that the setup runs first (`install_claude.py`, a process of its own) verifies certificates with the Python interpreter's default certificate settings instead, which read the Windows certificate store but not the macOS keychain. When that verification fails, the installer falls back on its own, and its warnings also begin with `SSL certificate verification failed`. The commands the setup runs, such as the `dependencies` commands, and the programs the installer starts use the certificate settings of their own tools.

### Automatic Auto-Update Management

When `claude-code-version` specifies a pinned version (any value other than `"latest"` or absent), the setup script automatically injects update controls into three targets that block Claude Code's own update paths -- the background auto-updater, `claude update`, and `claude install` -- so none of them moves Claude Code off the pinned version. When the version is `"latest"` or absent, the setup removes these controls, re-enabling those update paths, and keeps only the controls its YAML declares (see [Removal Behavior](#removal-behavior)).

Every profile that runs neither a release of its own nor the release of the source it links content from runs the one machine binary, so these controls are machine-global and shared by those profiles. Removal is therefore gated on the whole machine, not on the current run: an unpinned run removes the controls only when no OTHER installed profile pins a version either. See [Several Profiles on One Machine](#several-profiles-on-one-machine). A profile with [`claude-code-binary: profile`](#claude-code-binary) runs a release no other profile shares and holds it with its own files instead (see [Profiles That Run Their Own Release](#profiles-that-run-their-own-release)).

#### Injection Targets

| Target             | Key                                              | Value   | On-disk file (isolated)                           | On-disk file (non-isolated)                         |
|--------------------|--------------------------------------------------|---------|---------------------------------------------------|-----------------------------------------------------|
| `global-config`    | `autoUpdates`                                    | `false` | `~/.claude/{cmd}/.claude.json`                    | `~/.claude.json`                                    |
| `user-settings`    | `env.DISABLE_AUTOUPDATER`, `env.DISABLE_UPDATES` | `"1"`   | `~/.claude/{cmd}/config.json` (`env` key)         | `~/.claude/settings.json` (`env` key, deep-merge)   |
| `os-env-variables` | `DISABLE_AUTOUPDATER`, `DISABLE_UPDATES`         | `"1"`   | Shell profiles / Windows registry (machine-wide)  | Shell profiles / Windows registry                   |

A pinned run of the machine binary injects all three targets regardless of whether `command-names` is present, and each environment variable key is injected and conflict-checked on its own. The `user-settings.env` controls follow the standard `user-settings` routing: in isolated mode they are built into `~/.claude/{cmd}/config.json` (`env` key) at Step 18; in non-isolated mode they are deep-merged into `~/.claude/settings.json['env']` at Step 14. Deep-merge makes them additive with any user-declared environment variables: `_merge_recursive()` recurses into the `env` dict and preserves sub-keys not present in the delta. The `os-env-variables` controls are the machine-wide exception to the isolated-run routing of that section: an isolated run writes them to the OS environment, not to its loaders, because they hold the machine binary every profile without a release of its own uses, and names each of them as `[machine-wide]` in the installation summary. A pinned run performs no Step 16 sweep at all, so the env-based controls persist in the final file.

The two environment variables block different update paths. `DISABLE_AUTOUPDATER` stops only the background auto-updater. `DISABLE_UPDATES` blocks every update path, including manual ones: while it is set, `claude update` and `claude install` print `Updates are disabled by your administrator` and exit without changing the installed binary. Claude Code reads both variables from the process environment and from the `env` block of the settings files it loads at startup, before any subcommand runs, so a bare `claude update` is blocked by the OS-level variable in shells started after the setup and, in non-isolated mode, by `~/.claude/settings.json` alone.

To move to another release, change `claude-code-version` (to another version, or to `"latest"`) and re-run the setup. The setup's installer downloads the binary directly from Google Cloud Storage, which `DISABLE_UPDATES` does not gate; an official installer run that `DISABLE_UPDATES` refuses counts as a failed attempt, and the installer continues with its remaining methods (see [Native Installation](installing-claude-code.md#native-installation-default)).

Claude Code releases before 2.1.118 do not recognize `DISABLE_UPDATES`. For a pin to such a release, `DISABLE_AUTOUPDATER` stops the background auto-updater, and manual `claude update` and `claude install` remain possible.

#### Removal Behavior

When the version is `"latest"` or absent, nothing is auto-injected, so every auto-update control key present in the in-memory configuration comes from the user's YAML and is preserved -- the removal counterpart of the WARN-but-Respect write semantics. When nothing on the machine pins a version, the run removes each of `DISABLE_AUTOUPDATER` and `DISABLE_UPDATES` that its YAML does not declare from the OS environment and from its own profile's `settings.json`, whoever set it -- a value set by hand outside the toolbox is removed as well. To keep a variable, declare it in the YAML: a declaration in `os-env-variables` keeps the OS-level variable, and a declaration in `user-settings.env` with a value keeps it in the running profile's `settings.json` (a `null` there is a deletion request, so the sweep removes the variable from that file). Two cleanup mechanisms perform the removal:

- **OS-level variables:** `DISABLE_AUTOUPDATER` and `DISABLE_UPDATES` have no filesystem sweep, so a deletion entry is scheduled in `os-env-variables` for each of them the user does not explicitly declare there (and for neither while another installed profile pins a version), and the OS environment writer removes the OS-level variable, whether a prior pinned run or anything else set it, from a base run and from an isolated run alike. Deleting an absent variable is a safe no-op on all platforms.
- **On-disk files:** Stale artifacts in the running profile's `settings.json` and `.claude.json` are removed by the Step 16 filesystem sweep described below; copies in other profiles are reported, never edited.

**Write-remove symmetry:** After all write operations, `cleanup_stale_auto_update_controls()` runs as a filesystem sweep pass (Step 16). The sweep runs only when NO installed profile pins a version -- neither this run nor any other profile recorded in the profile manifests. It then removes `DISABLE_AUTOUPDATER` and `DISABLE_UPDATES` from the running profile's `settings.json` (`~/.claude/settings.json` for a base run, `~/.claude/{cmd}/settings.json` for an isolated run) -- except a key the current YAML itself sets to a non-null value in `user-settings.env`, which the `settings.json` sweep keeps (the removal counterpart of the WARN-but-Respect write semantics). Each key is decided on its own: declaring `DISABLE_AUTOUPDATER` keeps only that key and still removes a stale `DISABLE_UPDATES`, and the reverse. A file whose `env` block is left empty loses the `env` key. The sweep also removes `autoUpdates: false` from the running profile's `.claude.json` (`~/.claude.json` for a base run, `~/.claude/{cmd}/.claude.json` for an isolated run) -- unless the current YAML sets `autoUpdates: false` in `global-config`, in which case the file keeps it. Removal of `autoUpdates` is value-conditional: only `false` is removed, `true` (user preference) is preserved. Other profiles' files are never edited: the same two gates decide which controls found in the base profile's pair and in every other `~/.claude/*/` profile are stale, and those are listed -- profile name, file, and keys -- in the installation summary before you confirm, again at Step 16, and in the final summary, each time with the note to re-run that profile's install, which removes them. While any profile pins a version, no file is swept and nothing is reported: every `settings.json`, `.claude.json`, and OS-level control already on the machine stays exactly as it is, and no OS-level deletion is scheduled.

#### Conflict Resolution (WARN-but-Respect)

If the user explicitly sets a value in the YAML configuration that contradicts the automatic intent, the user value is preserved and a warning is emitted:

- **User value absent:** Auto-inject (proceed silently)
- **User value matches intent:** No-op (no warning). A `DISABLE_AUTOUPDATER` or `DISABLE_UPDATES` value matches whenever Claude Code treats it as enabled: `1`, `true`, `yes`, or `on`, in any letter case and ignoring surrounding whitespace.
- **User value contradicts intent:** Respect user value, emit warning. For example, if the user sets `autoUpdates: true` in `global-config` while pinning a specific version, the `true` value is preserved and a warning like `"User set global-config.autoUpdates to True (auto-update intent is False for pinned version). Respecting user value."` is displayed. Any other `DISABLE_AUTOUPDATER` or `DISABLE_UPDATES` value, such as `"0"` or `"false"`, contradicts the intent in the same way.

Injection is gated on key MEMBERSHIP, not on value: an explicit user `null` (a deletion request, legal in every target) is a user declaration that contradicts the intent, so it is respected with a warning and never overwritten.

#### `[auto]` Marker in Installation Summary

Auto-injected values are displayed in the installation summary (including `--dry-run` output) with a green `[auto]` marker, similar to the existing `[?]` (unknown keys) and `[!]` (sensitive paths) markers. This makes it clear which values were automatically added by the setup script rather than explicitly configured in the YAML.

```text
Settings added by the setup:
  [auto] global-config.autoUpdates: false
  [auto] user-settings.env.DISABLE_AUTOUPDATER: "1"
  [auto] user-settings.env.DISABLE_UPDATES: "1"
  [auto] os-env-variables.DISABLE_AUTOUPDATER: "1"
  [auto] os-env-variables.DISABLE_UPDATES: "1"
```

#### Defense-in-Depth

The `autoUpdates` key in `~/.claude.json` is considered deprecated by Anthropic (see [issue #3479](https://github.com/anthropics/claude-code/issues/3479)) and may stop working in future Claude Code releases. It is included as a defense-in-depth mechanism alongside the `DISABLE_AUTOUPDATER` and `DISABLE_UPDATES` environment variables, which are the primary update controls. The Claude Code auto-updater may also ignore disable settings in some versions (see issues [#10764](https://github.com/anthropics/claude-code/issues/10764), [#11263](https://github.com/anthropics/claude-code/issues/11263), [#12564](https://github.com/anthropics/claude-code/issues/12564)) -- covering all three targets provides the best protection.

#### Profiles That Run Their Own Release

A profile with [`claude-code-binary: profile`](#claude-code-binary) runs a release that no profile of the machine binary runs: its own file. A profile that links its content from it runs the same file, and another full profile on the same release may hold that file as a hard link. Each such run holds the release it runs with the profile's own files, for an exact `claude-code-version` and for `"latest"` alike:

| Target          | Key                                                                                       | Value      | On-disk file                              |
|-----------------|-------------------------------------------------------------------------------------------|------------|-------------------------------------------|
| `global-config` | `autoUpdates`, `autoInstallIdeExtension`                                                  | `false`    | `~/.claude/{cmd}/.claude.json`            |
| `global-config` | `installMethod`                                                                           | `"native"` | `~/.claude/{cmd}/.claude.json`            |
| `user-settings` | `env.DISABLE_AUTOUPDATER`, `env.DISABLE_UPDATES`, `env.CLAUDE_CODE_IDE_SKIP_AUTO_INSTALL` | `"1"`      | `~/.claude/{cmd}/config.json` (`env` key) |

The profile's `launch.sh` exports the same three variables to every session and command it starts, and the installation summary lists them as `[auto] launch.sh: export DISABLE_AUTOUPDATER=1 DISABLE_UPDATES=1 CLAUDE_CODE_IDE_SKIP_AUTO_INSTALL=1`. `installMethod: native` takes the place of the `installMethod` the setup copies from `~/.claude.json` for a profile of the machine binary (see [`global-config`](#global-config)).

Toward the machine, such a run behaves as an unpinned run of the machine binary. It sets none of the three variables in the OS environment. While no other installed profile pins a version, it deletes them there, whoever set them, unless the configuration declares the variable in `os-env-variables`; each deletion is listed as `[machine-wide] OS environment: delete <name>` before you confirm. When you switch a profile from a machine pin to a release of its own, its next run removes the OS-level controls the pin wrote, as long as no other profile pins a version. A profile of the machine binary that pins a version, or a manifest that cannot be read, keeps the variables in place, and the run says so in an info line.

The run's own `.claude.json` and `config.json` hold its release, so Step 16 sweeps none of the profile's files: a control you put in its `settings.json` yourself stays as well. It still lists the stale controls that profiles of the machine binary hold, as an unpinned run does, and no run lists the files of a profile whose manifest records a release of its own.

A value the configuration declares is kept (WARN-but-Respect). `autoUpdates: true`, another `installMethod`, or a `CLAUDE_CODE_IDE_SKIP_AUTO_INSTALL` that switches the control off is written as declared, with a warning. A `null` for any of the three variables in `user-settings.env` leaves it out of `config.json`, and the warning says that the launcher still exports it. A `DISABLE_UPDATES` or `DISABLE_AUTOUPDATER` value that switches the control off is refused before anything is written (see [`claude-code-binary`](#claude-code-binary)).

Claude Code's plugin auto-update also stops in the profile's sessions, because the update controls switch it off. The installation summary says so, and `FORCE_AUTOUPDATE_PLUGINS: "1"` in the profile's `os-env-variables` turns plugin updates back on for the marketplaces with auto-update enabled; the summary row is left out when the configuration declares that variable itself.

### Several Profiles on One Machine

One machine has one machine binary of Claude Code (normally `~/.local/bin/claude`, or an npm or winget installation), which every profile runs unless its configuration gives it a release of its own ([`claude-code-binary: profile`](#claude-code-binary): a file of about 0.4 GB in the profile's `bin` directory, which the full profiles that run the same release share through a hard link; a profile that links its content from such a source runs the source's file and adds none). A profile of the machine binary runs it also when you start it inside a session of a profile with a release of its own, whose release directory its launcher leaves out of `PATH` (see Launcher under [`claude-code-binary`](#claude-code-binary)). The controls that hold the machine binary at a pinned version are machine-global: `DISABLE_AUTOUPDATER`, `DISABLE_UPDATES`, and `CLAUDE_CODE_IDE_SKIP_AUTO_INSTALL` in the OS environment, `autoUpdates` and `autoInstallIdeExtension` in `~/.claude.json`. A machine can carry several toolbox-managed profiles at once -- the base profile plus one isolated profile per `command-names` entry -- and a run of any of them must not undo what another one needs.

Each profile records its own pin in its installation manifest (Step 20): `~/.claude/manifest.json` for the base profile, `~/.claude/{cmd}/manifest.json` for each isolated profile. The `claude_code_version` field holds the normalized pin, or `null` when that profile tracks the latest release or runs a release of its own, which pins nothing on the machine binary. Before applying auto-update settings, the setup reads every manifest except its own and decides on the whole machine. A run of a profile with a release of its own pins nothing on the machine binary, so it counts as unpinned below, except that its own files hold its release and are never swept (see [Profiles That Run Their Own Release](#profiles-that-run-their-own-release)):

- **This run pins a version:** it writes its own controls and sweeps nothing anywhere, whether or not another profile pins.
- **This run is unpinned and another installed profile pins:** nothing is swept, no OS-level deletion is scheduled, and the setup prints an info line naming the profiles that keep the controls in force.
- **This run is unpinned and a manifest cannot be read:** the pin cannot be ruled out, so the run behaves exactly as if another profile pinned and says so in the info line. A manifest whose `claude_code_binary` record the setup cannot read counts as a manifest that cannot be read. A manifest that is absent, or present without a pin, is a definite answer and does not trigger this.
- **This run is unpinned and no other profile pins:** the sweep runs on this run's own profile -- its `settings.json` (except an environment control key the current YAML sets to a non-null value in `user-settings.env`), its `.claude.json` (except `autoUpdates` or `autoInstallIdeExtension` the current YAML sets to `false` in `global-config`), and the OS-level variables (except those the current YAML declares in `os-env-variables`). Stale controls the other installed profiles still hold are listed, with the profile name and file, in the installation summary before you confirm and again at the end of the run, and are never edited: re-run each listed profile's install to remove them. The profiles the same command reinstalls from this configuration are not listed, because their own runs settle their files.

A run reads none of the manifests the same command rewrites to its configuration: those of the profiles that link their content from this one, which its Step 24 refreshes (see [Linked Profiles](#linked-profiles)), and, when it refreshes a stale source first, the source's and those of the other dependents the source's run refreshes. The pins they still record are the ones the command replaces with this configuration's, so the decision follows the configuration this run was given. Each dependent's run follows the same rule, whichever command starts it: the source's Step 24 (also when a dependent's run refreshes its stale source) or `--profile all`. It leaves out the manifests of the other profiles the command reinstalls from the source's configuration, the dependent that started the source's refresh included, whether their runs come before or after its own. When the change removes the pin, every one of these runs removes its own copies of the controls in the same command, and no summary lists a copy in them; a pin of any other profile still keeps the controls. A dependent whose run fails keeps its copies: the run that started it reports the failure with the `--profile` command that retries it, and a dependent run that refreshed its stale source also lists the copies in Step 16 and in its closing summary.

The binary itself is held the same way. When this run is unpinned and another installed profile pins a version -- or a manifest cannot be read -- Step 1 keeps a working Claude Code installation at its version instead of upgrading it to the latest release: it runs `claude --version` and hands the installer that exact version, so the installer keeps the version while still performing its usual checks (an npm installation is migrated to native only when that exact version can be downloaded, and otherwise stays as it is), and the installation summary shows `Claude Code: keep the installed version <version>`. A binary that is missing, or that does not run, is installed at the version the pinning profiles pin when exactly one is known (with a warning when a manifest could not be read); when they pin different versions, or none is known, it installs the latest release and prints the warning in the installation summary as well. Changing the machine's Claude Code version is therefore done from a pinned profile: change its `claude-code-version` and re-run its setup. A run of a profile that runs a release of its own never installs, keeps or upgrades the machine binary. The installation summary of a run of the machine binary names the profiles that binary serves, this one included, for example `Claude Code binary: install or upgrade to 2.1.332 (machine binary; used by base, work)`, and its version pin names the other ones: profiles that run a release of their own, or the release of the source they link content from, are left out, while the profiles the same command reinstalls from the run's configuration (the content dependents of the run's own profile and, in a dependent's run, the other dependents of its source) are named, because they take that configuration and run the machine binary with it.

An unpinned profile is protected by the machine-global controls rather than by its own files. Its isolated `~/.claude/{cmd}/config.json` is rebuilt from its own configuration on every run, so it carries `env.DISABLE_AUTOUPDATER` or `env.DISABLE_UPDATES` only when its own YAML pins a version or declares that variable; the OS-level `DISABLE_AUTOUPDATER`, `DISABLE_UPDATES`, and `CLAUDE_CODE_IDE_SKIP_AUTO_INSTALL` the pinning profile wrote are inherited by every session started afterwards, including that profile's. A profile with a release of its own needs none of them: its `.claude.json`, its `config.json` and the exports of its launcher hold its release.

A profile's own manifest is matched by the `name` field it records, so a profile relocated with a user-set `CLAUDE_CONFIG_DIR` is recognized as its own rather than counted as another profile. A profile relocated outside `~/.claude/` altogether is not scanned, so its pin is invisible to the other profiles even though the controls it needs are machine-global. A manifest written without a pin -- including one that never recorded the field -- counts as unpinned; running that profile's setup again records its current pin.

A recorded pin is retired only by re-running that profile's setup with an unpinned configuration. A profile directory left behind -- a renamed command, an abandoned profile -- therefore keeps its pinned manifest, which holds the machine-global controls in force and keeps the Claude Code binary at its installed version on every unpinned run, indefinitely. Delete the stale `~/.claude/{cmd}/` directory, or just its `manifest.json`, to retire a pin whose profile is gone.

### Linked Profiles

A profile whose `link-dirs` names a content entry follows the profile it links from. Its directory holds links in place of those entries; its `config.json`, launchers, wrappers, `.claude.json`, env loaders and manifest are its own; and its configuration is the source's `resolved-config.yaml`. A run of the dependent by name (`--profile team-2`) applies that snapshot as installed in the source, components included, and fetches nothing. A run given the configuration (`team.yaml --command-names team-2`, or `CLAUDE_CODE_TOOLBOX_ENV_CONFIG` with the names and link variables) fetches it once, applies the component choice the source's manifest remembers to it, and compares the result with the digest the source's manifest records: when they match, the run applies the snapshot like a run by name (`The configuration matches the resolved-config.yaml of profile "team-1"; applying the snapshot`); when they differ, or the manifest records no digest, the source is stale and is refreshed first. The installation summary then names the refresh under `Source refresh` before you confirm -- the reason, the command (`--profile team-1 --yes --no-admin`, plus `--skip-install`, `--run-all-commands` and `--remove-leftovers` when this run has them), the other profiles the source's run refreshes, and the note that this profile then installs from the fresh snapshot -- and `--dry-run` shows the same block and starts nothing. After you confirm once -- and, on Windows, after this run has requested the administrator rights both runs need, the source's Claude Code install, Node.js upgrade and commands included even when this profile leaves that work to the source, because the source's run starts with `--no-admin` -- the source is re-run as a child with the parent's environment minus the argument twins; its own Step 24 refreshes every other profile that links content from it and leaves this one out, so each profile installs exactly once; this profile then installs from the fresh `resolved-config.yaml` -- the configuration without `command-names`, `link-dirs` and `link-from`, exactly what a run by name installs, so its manifest reads the same either way -- whether it exists already or is being installed for the first time, and its completion summary lists the source and the profiles its run refreshed. A source run that fails before recording the configuration stops this run before any write of its own, with the `--profile team-1` retry; a source run that leaves a snapshot other than the configuration this run fetched (the configuration changed between the two fetches) stops it too, with the note to run the command again. A source run that records the configuration and still exits non-zero installed it and then failed on something else, such as a download, a dependency command or one of its other dependents: this profile installs from the fresh snapshot, the run says so (`Profile "team-1" refreshed with errors (exit code 1); review its output above`), names each dependent left behind (`Its run could not refresh: team-3`) with its own `--profile` retry, and ends with exit code 1, naming the source's run with the `--profile team-1` retry and listing the dependents left behind the way a source run lists a failed dependent. The source does the installing: a `files-to-download` destination that lies inside a linked entry, including one re-rooted from `~/.claude/...` (see [Paths that name the base config home](#paths-that-name-the-base-config-home)), is provided by the link, so the dependent's run skips it, keeps it out of its manifest's `files_written`, and lists it under `Provided by links` before you confirm. Each run of the source -- `--profile team-1`, or `--profile base` for the base profile -- ends with Step 24, which re-runs every profile whose manifest links content from it, by name, as a child run of `--profile NAME` with `--yes`, `--skip-install` and `--no-admin`, plus `--run-all-commands` and `--remove-leftovers` when the source run was given them (the command the Dependents block of the installation summary shows), and the parent's environment minus every `CLAUDE_CODE_TOOLBOX_*` argument twin except `CLAUDE_CODE_TOOLBOX_ENV_AUTH` and minus `CLAUDE_CONFIG_DIR`, so the repository tokens and `--env` values of the source run reach the dependents and its selectors and configuration do not. The installation summary names the dependents before you confirm, `--dry-run` lists them and starts none, and the completion summary of the source run reports each one and lists the installed profiles the run did not refresh; each child's own completion summary leaves that list to the source run, which covers every installed profile. Each child's output, errors included, appears under its `=== Dependent profile NAME ===` header, also when you redirect the run's output to a file or a pipe. A dependent that fails is named with the `--profile` command that retries it (and, when its configuration installs a global npm package the child could not elevate for, the note to retry from an elevated terminal), the others still run, and the source run exits 1. `--profile all` runs every source before its dependents and refreshes each profile once.

A dependent shares the machine with its source, so it leaves the work the source's run does for every profile to that run, whatever started it (its install, `--profile team-2`, a `--profile all` child, the source's Step 24): Step 1 checks that the Claude Code binary is present and installs or upgrades nothing, Step 2 installs no IDE extension, Step 5 installs no Node.js, and Step 6 of a dependent that links every content entry (`all`, or each content entry listed) runs only the dependency commands whose text, after [re-rooting](#paths-that-name-the-base-config-home), differs from every command the source's run executes (after the refresh of a stale source, every command of the fresh snapshot) -- a command that names the config home is rewritten into each profile and runs in each, while `uv tool install ruff`, `npm install -g ...` and the other commands that install shared tools run once, in the source. A dependent that links only some content entries runs every command, because a command may write into a content directory the profile holds for real: the skills CLI writes into the `CLAUDE_CONFIG_DIR` the setup exports, so a profile that links `agents` alone receives its skills from its own run only. The installation summary and `--dry-run` list each item left to the source under `Left to source profile "team-1"`, one `[from source team-1]` row per item, show `Claude Code: skip (left to source profile "team-1")` and list only the commands this run executes under `Dependencies (shell commands)`; each step prints what it leaves to the source, and the completion summary repeats the list with the flag that changes it. `--run-all-commands` (or `CLAUDE_CODE_TOOLBOX_RUN_ALL_COMMANDS=1`) makes the dependent install Claude Code, the IDE extension and Node.js and run every command itself, for one run; `--profile all`, a source's Step 24 and the refresh of a stale source hand the flag to every profile they run, because the children's environment carries no argument twin. A full copy of the configuration, a profile that links only `projects`, the base profile and every source run everything. When the binary is missing, a dependent's Step 1 stops the run and names the source to re-run first, or the flag. The report of `--profile all` retries such a dependent the same way: with the source's `--profile team-1`, or, when its children ran with `--run-all-commands`, with the dependent's own `--profile team-2 --run-all-commands`, whose Step 1 installs the binary. A dependent of a source with [`claude-code-binary: profile`](#claude-code-binary) runs the source's own release instead, `--run-all-commands` included, and its Step 1 only checks the source's file. Such a dependent uses no machine binary and no IDE extension the source's run would install for it, so its `Left to source profile` block names only the Node.js installation and the shared commands (and does not appear when nothing else is left), and its Claude Code row names the source's release, for example `Claude Code: 2.1.332, the release of profile "team-1" (claude-code-binary: profile) -> /home/you/.claude/team-1/bin/claude`. Each run of the source moves the dependent along: its Step 24 child records the source's new release, and the dependent's launcher keeps starting the source's file.

A dependent is checked on every run: after the dependency commands and again at the end, each link must still be a link to its target, or the run stops with the `--profile NAME` command that repairs it; before `config.json` is written, every hook file the events wire must exist through the linked `hooks/`, or the run stops and names the source to re-run first. When a dependent run applies the snapshot as recorded and a file the snapshot lists fails remote validation or download, the error names where the file list comes from -- the source profile, its `resolved-config.yaml` and when it was installed -- and the remedy: re-run the source (`--profile team-1`, whose run also refreshes every profile already linking content from it), then run this command again. A deselection in the source is applied by the source; the dependent's own deselection step never touches a linked section. While a dependent points at it, the source refuses to change its own links or configuration (a different configuration, `--link-dirs`, `--link-from`) and names each dependent with the two ways out: re-point it (`--profile NAME --link-from <other profile>`) or unlink it (`--profile NAME --link-dirs none`).

Two profiles can link the same entry from one source. A `projects` link needs none of this: it links to any profile, keeps the profile's own content and selection, and is never refreshed by the source. A content source is always a profile that holds its entries for real; linking from a profile that links content itself is refused with the profile to use instead. A dependent gets no [scheduled update](#scheduled-profile-updates) job of its own, whatever its configuration's `auto-update` says: the source's job refreshes it through Step 24, and the installation summary says so.

```powershell
# Windows one-liner: iex (irm ...) takes no arguments, so the configuration, the names and the links come from the variables
powershell -NoProfile -ExecutionPolicy Bypass -Command "`$env:CLAUDE_CODE_TOOLBOX_ENV_CONFIG='team'; `$env:CLAUDE_CODE_TOOLBOX_COMMAND_NAMES='team-2'; `$env:CLAUDE_CODE_TOOLBOX_LINK_DIRS='all'; `$env:CLAUDE_CODE_TOOLBOX_LINK_FROM='team-1'; iex (irm 'https://raw.githubusercontent.com/alex-feel/claude-code-toolbox/main/scripts/windows/setup-environment.ps1')"
```

### Scheduled Profile Updates

A configuration with [`auto-update`](#auto-update) gives each profile installed from it one daily job in the operating system's own scheduler. The run decides what to do with the job before you confirm: the installation summary's `Scheduled update (auto-update):` block names the job, the action (`register`, `update`, `unchanged`, `remove` or `deferred`) with its reason, the time, the exact command line the job runs and the state directory, and the job also appears among the machine-wide writes; `--dry-run` shows the same block and registers nothing. A re-run re-registers the job only when the time or the command changed and leaves it untouched otherwise. A run of a configuration that no longer declares the key removes the job, and so does a `--switch-config` run to a configuration without it, where the switch guard names the job as `scheduled update job: <name> (removed in Step 25)` apart from the leftovers. The profile's manifest records the job under `auto_update` (`time`, `command`, `job`). A content-linked profile gets no job of its own: its source's job refreshes it the way every source run does (see [Linked Profiles](#linked-profiles)).

**The job.** It runs `uvx cc-toolbox@latest setup --profile <profile> --yes --no-admin --scheduled-run` (`uv tool run cc-toolbox@latest ...` on a machine with `uv` but no `uvx`), `uvx` spelled as the absolute path found at registration, because a scheduler's PATH differs from your shell's. Every scheduled run therefore installs the latest toolbox release and re-reads the profile's configuration, as `--profile <profile>` typed by hand does. With `command`, the job runs that command line through the shell instead, under the same lock and into the same log. Scheduled runs never overlap: a run takes the machine-wide lock `update.lock` in the state directory, waits up to 30 minutes for another scheduled run to finish, and otherwise writes why it gave up into its log, records the run as skipped and exits 1; a lock older than six hours belongs to a run that never finished (a shutdown or a sleep in the middle of the night), so the run takes it over and says so in the log. A scheduled run has no terminal: its output goes to its log and nothing can prompt it, so a configuration whose token expired fails the run fast with `Authentication required` in the log instead of waiting for an answer, and a run that crashes is recorded as completed with exit code 1 and its traceback in the log. A scheduled run never changes or removes its own job registration: a time or command that changed since the registration, or a configuration that no longer declares the key, is reported as `deferred` in its log and applied by the next manual run of the profile, which the manifest's `auto_update` record keeps pointing at the job. It removes no [leftovers](#leftovers-of-earlier-runs) either: its log lists them with the `--profile <profile> --remove-leftovers` command that removes them, and a `CLAUDE_CODE_TOOLBOX_REMOVE_LEFTOVERS=1` in its environment gets switched off with a warning. The job never appears among the leftovers, because Step 25 handles it.

**A profile with its own release.** A scheduled run of a profile with [`claude-code-binary: profile`](#claude-code-binary) settles the release as a manual run does: with `latest`, it reads the release channel's pointer again and installs the release it names into the profile's `bin`, which needs no administrator rights, so the profile moves to each new release the night after it appears; the profiles that link its content follow through the run's Step 24. A session that was already running keeps the release it started with, and so does the profile's background service, the supervisor that hosts its background sessions: `<command> daemon status` warns when that service runs another release than the one the command starts, and `<command> daemon stop --any` stops it, so the next background session starts the new release. A manual run that installs another release leaves the same skew behind.

**The state directory.** The toolbox keeps the job's record (`jobs/<job>.json`), the log of every scheduled run (`logs/<job>-YYYYmmdd-HHMMSS.log`, the newest 30 kept), the record of the last run (`runs/<job>.json`) and the lock in `%LOCALAPPDATA%\cc-toolbox` on Windows, `~/Library/Application Support/cc-toolbox` on macOS, and `$XDG_STATE_HOME/cc-toolbox` (`~/.local/state/cc-toolbox` by default) on Linux. The next manual run of the profile prints `Last scheduled run: <local time>, exit code <code>, log <path>` in the installation summary and in the completion summary, so a failed night shows up the next time you look.

**The scheduler per platform.** On Windows the job is a Task Scheduler task that runs under your interactive logon with the highest privileges available to it, catches up a missed slot as soon as the machine is available, waits for the network and never starts a second instance. Registering or removing such a task needs an elevated run, so the setup lists `Registering the scheduled update job (auto-update), which runs with the highest privileges available` among the reasons for the UAC prompt (a `--profile all` run lists it only for a profile whose job it has to register, re-register or remove, judged from the profile's snapshot, manifest and job record); a run with `--no-admin` from a non-elevated terminal completes everything else, reports the job as not registered (or not removed) with the remedy (run from an elevated terminal, or without `--no-admin`) and exits 1, and a removal that fails this way keeps the job in the manifest and the state directory, so the next elevated run removes it. On macOS the job is a launchd user agent, `~/Library/LaunchAgents/cc-toolbox-update-<profile>.plist`, with the PATH of the registering shell baked in. On Linux the job is a systemd user timer with a oneshot service (`~/.config/systemd/user/cc-toolbox-update-<profile>.timer` and `.service`, `Persistent=true` so a missed day is caught up at the next start) and, where no systemd user manager runs, a crontab line tagged `# cc-toolbox-update-<profile>`, which fires only while a cron daemon runs and does not catch up a missed day; a machine with neither is reported in the summary and the job is not registered.

**Credentials of an unattended run.** The job has no terminal, so every private host the configuration reaches (its own, the hosts of the configurations it inherits, the hosts of the files it downloads) must be reachable without a prompt: through the stored login of the host's CLI, which the setup reads with `gh auth token --hostname <host>` or `glab auth status --hostname <host> --show-token` (see [Auth Precedence](#auth-precedence)), or through a token (`GITHUB_TOKEN`, `GITLAB_TOKEN`, `REPO_TOKEN` or `CLAUDE_CODE_TOOLBOX_ENV_AUTH`) in the environment the scheduler hands the job, which differs from your shell's: on Windows a task reads the user and system environment variables of the registry (`setx GITHUB_TOKEN <token>`), on macOS launchd gives an agent its own environment (`launchctl setenv GITHUB_TOKEN <token>`, needed again after every restart), a systemd user timer reads the user manager's environment (`systemctl --user set-environment GITHUB_TOKEN=<token>` for this session, or a `~/.config/environment.d/*.conf` entry for every session), and a crontab line carries only `PATH`, so the stored login is the only source there. A variable a shell profile exports, or `--env` sets for one run, reaches none of them. A run that registers or keeps a job checks each host it authenticated to against the job's environment and the CLI logins, and warns `The scheduled update job cannot authenticate to <host>` for each uncovered one, naming the login command and the variable remedy of your platform. The toolbox uses a token for its requests and never prints, logs or stores it.

### Automatic IDE Extension Version Management

When `claude-code-version` specifies a pinned version, the setup script also automatically disables IDE extension auto-installation and installs the matching extension version into detected VS Code family IDEs. When the version is `"latest"` or absent, IDE extension controls the YAML does not declare are removed, whether a prior pinned run or anything else set them, while user-declared controls are preserved.

A profile with [`claude-code-binary: profile`](#claude-code-binary) installs no extension: Step 2 skips it, the profile's `.claude.json` gets `autoInstallIdeExtension: false`, and its launcher exports `CLAUDE_CODE_IDE_SKIP_AUTO_INSTALL=1`, so a session you start from an IDE terminal leaves the installed extension alone (see [Profiles That Run Their Own Release](#profiles-that-run-their-own-release)). An IDE holds one extension for every profile, and the VS Code panel runs the Claude Code release the extension bundles, not the profile's. To run the profile's release in a JetBrains IDE, set the plugin's "Claude command" setting to the profile's command name. On Windows, the VS Code extension started in a PowerShell terminal looks for `claude` on the system PATH and stops with `Could not locate the Claude CLI on PATH` when none is there, as on a machine without the machine binary: the profile's own file is on the PATH of its launcher's sessions only.

This feature mirrors the [Automatic Auto-Update Management](#automatic-auto-update-management) architecture: same 3-target write matrix, same membership-gated WARN-but-Respect conflict resolution, same write-remove symmetry cleanup, same unpinned removal semantics (user declarations preserved in memory, OS-level deletion scheduled, on-disk cleanup via the Step 16 sweep), and the same machine-wide gate described in [Several Profiles on One Machine](#several-profiles-on-one-machine).

#### Injection Targets

| Target             | Key                                     | Value   | On-disk file (isolated)                           | On-disk file (non-isolated)                         |
|--------------------|-----------------------------------------|---------|---------------------------------------------------|-----------------------------------------------------|
| `global-config`    | `autoInstallIdeExtension`               | `false` | `~/.claude/{cmd}/.claude.json`                    | `~/.claude.json`                                    |
| `user-settings`    | `env.CLAUDE_CODE_IDE_SKIP_AUTO_INSTALL` | `"1"`   | `~/.claude/{cmd}/config.json` (`env` key)         | `~/.claude/settings.json` (`env` key, deep-merge)   |
| `os-env-variables` | `CLAUDE_CODE_IDE_SKIP_AUTO_INSTALL`     | `"1"`   | Shell profiles / Windows registry (machine-wide)  | Shell profiles / Windows registry                   |

All three targets are injected unconditionally regardless of whether `command-names` is present, consistent with auto-update management behavior. The `user-settings.env.CLAUDE_CODE_IDE_SKIP_AUTO_INSTALL` control follows the standard `user-settings` routing: in isolated mode it is built into `~/.claude/{cmd}/config.json` (`env` key); in non-isolated mode it is deep-merged into `~/.claude/settings.json['env']`. Deep-merge recurses into the `env` dict so that the injected IDE control coexists with any user-declared environment variables in the same on-disk container. The `os-env-variables` control is machine-wide like its auto-update twins: an isolated run writes it to the OS environment, not to its loaders, and names it as `[machine-wide]` in the installation summary.

#### Removal Behavior

When the version is `"latest"` or absent, nothing is auto-injected, so every IDE extension control key present in the in-memory configuration comes from the user's YAML and is preserved -- identical to the auto-update twin. Two cleanup mechanisms remove the controls the YAML does not declare, whoever set them (a `null` for `CLAUDE_CODE_IDE_SKIP_AUTO_INSTALL` in `user-settings.env` is a deletion request and does not keep the `settings.json` copy):

- **OS-level variable:** `CLAUDE_CODE_IDE_SKIP_AUTO_INSTALL` has no filesystem sweep, so a deletion entry is scheduled in `os-env-variables` (unless the user explicitly declares the variable there, and not while another installed profile pins a version) and the OS environment writer removes the OS-level variable, whether a prior pinned run or anything else set it, from a base run and from an isolated run alike. Deleting an absent variable is a safe no-op on all platforms.
- **On-disk files:** Controls the YAML does not keep in the running profile's `settings.json` and `.claude.json` are removed by the Step 16 filesystem sweep described below, which likewise stands down while another installed profile pins a version; copies in other profiles are reported, never edited.

**Write-remove symmetry:** After all write operations, `cleanup_stale_ide_extension_controls()` runs alongside `cleanup_stale_auto_update_controls()` as a filesystem sweep pass (Step 16) with identical guards and the same profile confinement. When no installed profile pins a version, it removes `CLAUDE_CODE_IDE_SKIP_AUTO_INSTALL` from the running profile's `settings.json` -- unless the current YAML itself sets the key to a non-null value in `user-settings.env`, in which case the `settings.json` sweep is skipped -- and removes `autoInstallIdeExtension: false` from the running profile's `.claude.json` (value-conditional: user-set `true` is preserved) unless the current YAML sets `autoInstallIdeExtension: false` in `global-config`. Copies in other profiles are listed in the installation summary, at Step 16, and in the final summary with the note to re-run that profile's install. While any profile pins a version, nothing is swept or reported.

#### Conflict Resolution (WARN-but-Respect)

Same rules as auto-update management: if the user explicitly sets a value that contradicts the automatic intent, the user value is preserved and a warning is emitted. A user `CLAUDE_CODE_IDE_SKIP_AUTO_INSTALL` value that Claude Code reads as enabled (`1`, `true`, `yes`, or `on`, in any letter case) matches the intent without a warning; any other value is respected with a warning.

#### `[auto]` Marker in Installation Summary

Auto-injected IDE extension values are displayed with the same green `[auto]` marker, in the same summary block after the auto-update values:

```text
Settings added by the setup:
  [auto] global-config.autoInstallIdeExtension: false
  [auto] user-settings.env.CLAUDE_CODE_IDE_SKIP_AUTO_INSTALL: "1"
  [auto] os-env-variables.CLAUDE_CODE_IDE_SKIP_AUTO_INSTALL: "1"
```

#### VSIX Installation

When a version is pinned, the setup installs the matching Claude Code extension (`anthropic.claude-code`) into all detected VS Code family IDEs. The extension is platform-specific: the marketplace hosts a separate VSIX per OS/architecture pair (`targetPlatform`), so the setup first computes the host identifier as `{os}-{arch}` -- `os` is `win32`, `darwin`, `linux`, or `alpine` (when `/etc/alpine-release` exists), and `arch` is `x64` or `arm64`. Installation then uses a three-tier fallback chain:

1. **Tier 1 -- Bundled VSIX:** Check `~/.claude/local/node_modules/@anthropic-ai/claude-code/vendor/claude-code.vsix`. The file is opened as a zip archive and used only when its embedded `extension/package.json` version equals the pinned version AND its manifest's declared `TargetPlatform` (if any) matches the host. A version or platform mismatch, or an unreadable archive, falls through to Tier 2. No network download needed.
2. **Tier 2 -- Marketplace CDN download:** Download the platform-specific VSIX from the VS Code Marketplace CDN by appending `?targetPlatform={os}-{arch}` to both the primary and fallback URLs (without the parameter, the marketplace serves an arbitrary platform's build of this platform-specific extension). Gzip-encoded response bodies (served by the fallback endpoint) are decompressed, and every payload is validated against the zip magic prefix before use. The VSIX is written to a temp file, installed via `--install-extension <path> --force`, then cleaned up. Skipped entirely (in favor of Tier 3) when the host OS or architecture has no known marketplace identifier.
3. **Tier 3 -- Marketplace @version syntax:** Use `anthropic.claude-code@{version}` syntax directly; the IDE resolves its own targetPlatform. Emits a warning because VS Code may auto-update the extension despite version pinning. Also reached when a downloaded payload is invalid or the temp-file write fails.

**Version-missing skip:** When every Tier 2 download URL returns HTTP 404, the pinned Claude Code version has no matching extension in the marketplace for the host targetPlatform (extension version gaps are real). The setup prints a warning naming the version and targetPlatform, skips IDE extension installation, and the IDEs keep their current extension -- this counts as success, not failure, and Tier 3 is not attempted. The warning only fires after at least one IDE was detected. Non-404 download failures (network errors, 5xx) keep the Tier 3 fallback and its auto-update warning.

Installation is **non-fatal**: failures produce warnings but do not abort the setup.

#### VSIX Auto-Update Behavior

The three installation tiers have different auto-update implications for the installed extension:

| Tier   | Method               | Auto-Update Status                             |
|--------|----------------------|------------------------------------------------|
| Tier 1 | Bundled VSIX         | **Disabled by default** (VS Code v1.92+)       |
| Tier 2 | Downloaded VSIX      | **Disabled by default** (VS Code v1.92+)       |
| Tier 3 | Marketplace @version | **Active** -- VS Code may update the extension |

Since VS Code v1.92, extensions installed via VSIX files (Tiers 1 and 2) have auto-update disabled by default. This is the primary defense mechanism for version pinning -- the installed extension stays at the pinned version without any additional IDE-level configuration.

Tier 3 (marketplace @version syntax) is a last-resort fallback that triggers when no usable bundled VSIX exists AND the marketplace CDN download is unavailable -- the host targetPlatform is unknown, the download fails for a non-404 reason, the payload is not a valid VSIX archive, or the temp-file write fails. (When all download URLs return 404, the setup skips installation with a warning instead of reaching Tier 3 -- see Version-missing skip above.) In the Tier 3 case, VS Code may auto-update the extension despite version pinning, so the setup emits a warning with instructions to manually disable auto-update for the extension:

> In VS Code's Extensions view, right-click the Claude Code extension and set "Auto Update" to off.

This per-extension "Auto Update" toggle is the only targeted control available. There is no `settings.json` key for per-extension auto-update exceptions -- the only JSON setting (`extensions.autoUpdate: false`) disables auto-update for ALL extensions, which is too broad.

**JetBrains IDEs:** JetBrains IDEs use their own plugin ecosystem and do not support VSIX extensions. The Claude Code JetBrains plugin is versioned independently from the CLI, and there is no external mechanism to control per-plugin auto-update from outside the IDE. The existing `autoInstallIdeExtension: false` control is the only applicable protection for JetBrains.

#### VS Code Family IDE Detection

Detection runs in two passes. First, `shutil.which()` checks PATH for each CLI name: `code`, `code-insiders`, `cursor`, `windsurf`, `codium`. Then, for CLI names not found on PATH, well-known install locations are probed (results are deduplicated by CLI name, with a PATH hit always winning):

- **macOS:** App bundles under `/Applications` and `~/Applications` for all five IDEs (for example, `Visual Studio Code.app/Contents/Resources/app/bin/code`) -- drag-and-drop installs do not register the `code` CLI on PATH
- **Linux:** `/usr/bin/code`, `/usr/share/code/bin/code`, `/snap/bin/code`, and the system and per-user Flatpak exports of `com.visualstudio.code`
- **Windows:** `%LOCALAPPDATA%\Programs\Microsoft VS Code\bin\code.cmd`

The extension is installed into all detected IDEs. If no IDEs are detected, the step is a silent no-op.

JetBrains IDEs are excluded because they use their own plugin ecosystem and do not support VSIX extensions.

#### Process Environment Early-Set

When a version is pinned, `CLAUDE_CODE_IDE_SKIP_AUTO_INSTALL=1` is set in the process environment before Step 1 (Claude Code installation). This prevents the Claude Code CLI from auto-installing IDE extensions during the installation process itself.

### Configuration Sources

The setup script determines the configuration source by checking in this order:

1. **URL:** Starts with `http://` or `https://` -- fetched directly from the web
2. **Local file:** Contains path separators (`/`, `\`), starts with `./` or `../`, is an absolute path, or the file exists on disk -- loaded from the local filesystem
3. **Repository config:** Everything else -- `.yaml` is added if missing, then fetched from `https://raw.githubusercontent.com/alex-feel/claude-code-artifacts-public/main/{name}.yaml`

### Setup-Time `CLAUDE_CONFIG_DIR` Export

When `command-names` creates an isolated profile, the setup script exports `CLAUDE_CONFIG_DIR` into its own process environment (set to the isolated profile directory, for example `~/.claude/{cmd}`) early in `main()`, before any resources are processed. Child processes spawned during setup -- dependency installers, `npx`-based tooling, `claude mcp ...` calls, and the IDE-extension installer -- inherit this value and therefore resolve against the isolated profile directory instead of the default `~/.claude/`. For example, `npx <skill-installer>` launched during setup installs into the isolated profile rather than the home-directory Claude. The same export is why a profile that links only some content entries from a source runs every dependency command itself: such a tool writes into the profile that runs it, and that profile holds the directory for real; only a profile that links every content entry leaves the commands whose text equals one of its source's run to that run (see [Linked Profiles](#linked-profiles)).

This setup-time export is transient and process-scoped: it lives only for the duration of the setup process and is deliberately never written to `config.json` or any other on-disk settings file. It exists purely so setup-time child processes target the correct directory.

The two `CLAUDE_CONFIG_DIR` channels are orthogonal and serve different lifetimes:

| Channel                          | When it applies            | Scope                                          | Source                                                |
|----------------------------------|----------------------------|------------------------------------------------|-------------------------------------------------------|
| Setup-time process export        | During `setup_environment` | Child processes spawned by the setup script    | `os.environ['CLAUDE_CONFIG_DIR']` set in `main()`     |
| Runtime launcher export          | When you run the command   | The launched Claude Code session and its tools | `export CLAUDE_CONFIG_DIR` in the generated launcher  |

The runtime launcher export (documented in [Cross-Shell Launcher Architecture](cross-shell-launcher-architecture.md)) remains the sole authoritative runtime source. The setup-time export only governs processes started during installation. The per-call MCP `CLAUDE_CONFIG_DIR` injection (see the [Isolated environments](#scope-options) note under MCP Servers) is retained independently, because the Windows MCP code path builds a curated environment for child processes rather than inheriting the full `os.environ`.

#### Running Setup From Inside An Isolated Profile Session

An isolated command exports `CLAUDE_CONFIG_DIR` for the session it launches, so a setup run started from a terminal inside that session inherits the variable; a base configuration can also persist it through `os-env-variables`, and any configuration through a `user-settings.env` entry, in which case every terminal (or every session of that profile) carries it. The Claude CLI resolves `CLAUDE_CONFIG_DIR` ahead of the home directory and offers no fallback, so the inherited value decides where `claude mcp add` and the global-config writes land. Any non-empty value counts, matching the CLI. The setup checks the variable as soon as it knows the directory the run targets -- before the component picker, the Windows elevation prompt and the installation summary -- so no prompt precedes the outcome and `--dry-run` reports it too:

- **Configuration without `command-names`:** the run is refused with exit code 1. The toolbox targets the base `~/.claude` directory and the base global config is `~/.claude.json`, but the CLI would use `$CLAUDE_CONFIG_DIR/.claude.json` instead -- splitting one run across two directories. Clear the variable (`unset CLAUDE_CONFIG_DIR` in bash, `Remove-Item Env:CLAUDE_CONFIG_DIR` in PowerShell), run the setup from a terminal that is not inside an isolated profile session, or remove the variable from the configuration that persists it and open a new terminal.
- **Configuration with `command-names`:** the run proceeds. When the inherited value differs from the profile directory this run targets, the setup reports that it replaces the value for its child processes and names the profile it is actually configuring. An inherited value equal to the target directory -- setting up a profile from inside its own session -- needs no report.

### Cross-Shell Command Registration (Windows)

On Windows, the setup creates global commands that work across all shells (PowerShell, CMD, Git Bash) through a set of launcher and wrapper scripts. The launchers live in the profile directory, `~/.claude/{command}/` unless a [`CLAUDE_CONFIG_DIR` override](#claude_config_dir-override-isolated-mode) moves it, and every script names that directory:

- Shared POSIX launcher (`launch.sh`) -- the actual launcher executed by Git Bash
- PowerShell wrapper (`start.ps1`) -- invokes launch.sh via Git Bash
- CMD wrapper (`start.cmd`) -- invokes launch.sh via Git Bash
- Global wrappers in `~/.local/bin/` (`{command}`, `{command}.ps1`, `{command}.cmd`, and the same set for each alias) -- entry points that delegate to the above

`launch.sh` also limits a session you start in your home folder to the profile's own settings sources (`--setting-sources user`), because the home folder's `.claude` is the base profile and would otherwise apply as the project settings of that session; it compares the two directories by identity, so the letter case or short name you spell the folder with makes no difference. On Windows it also starts the session in the long spelling of the folder you started in, so a path spelled by 8.3 short names (`%TEMP%` spells a home folder whose account name is longer than eight characters that way) does not make Claude Code read the base profile's skills, agents and commands as a project's (see [Isolated Mode](#isolated-mode-command-names-present)). It does that wherever you start the session, in a folder outside your home as well: each 8.3 component comes back as the name on disk and the drive letter comes back uppercase (`c:\work` starts the session in `C:\work`), so one folder reaches Claude Code as one spelling however your shell spelled it.

On Windows, Linux and macOS alike, `launch.sh` hands Claude Code the profile's options first (the MCP flags, `--setting-sources user` in the home folder, the system prompt file, and `--settings` with `config.json`) and your arguments last. Every Claude Code subcommand therefore works through the profile's commands: `my-env mcp add -s user -t http my-server https://example.com/mcp` registers the server in the profile's own `.claude.json`, and `my-env mcp list`, `my-env plugin list` or `my-env doctor` run with the profile's settings. An option you pass with the same name as one of the profile's comes later and wins for that run. Your own `--settings file.json` replaces the profile's `config.json`, and with it the profile's hooks, status line, environment variables, permissions and the exclusions that keep the base profile's memory out; your `--setting-sources` or system prompt file replaces the profile's the same way. `--mcp-config` works differently: Claude Code loads every MCP config it receives, so yours adds to the profile's `mcp.json`. Claude Code refuses `--system-prompt` in a profile whose launcher passes `--system-prompt-file`, and `--append-system-prompt` beside `--append-system-prompt-file`.

Claude Code runs a few commands only when they come first on its command line: `logs`, `attach`, `stop`, `kill`, `respawn` and `rm` for background sessions, `remote-control` with its aliases `rc`, `remote`, `sync` and `bridge`, `daemon` (also after `--dangerously-skip-permissions` or `--allow-dangerously-skip-permissions`), `self-hosted-runner`, `plugin test`, and `--update` or `--upgrade` given alone. `launch.sh` starts these with your arguments alone. They run with the profile's environment variables and `CLAUDE_CONFIG_DIR` but without its `config.json`, system prompt and MCP servers. A session you start in the background with `--bg` keeps all of the profile's options.

`launch.sh` keeps slash commands intact: Git Bash passes an argument that starts with a single `/` and names no existing path to Claude Code as `launch.sh` received it, so a slash command arrives unchanged. The quoting rules of cmd.exe and Windows PowerShell still apply before `launch.sh` sees an argument: when Windows PowerShell 5.1 passes on an argument that holds double quotes, the quotes can disappear or the argument can split into several. Git Bash runs `launch.sh`, and it rewrites any argument that looks like a POSIX path when it starts `claude.exe`: left alone, `my-env -p "/review src"` would hand Claude Code `C:/Program Files/Git/review src`. `launch.sh` therefore lists each argument that starts with a single `/` and names no existing path in `MSYS2_ARG_CONV_EXCL` for that launch, and Git Bash passes listed arguments unchanged. An argument that is exactly an existing path keeps its conversion: `/c/work` arrives as `C:/work`, as do a bare `/tmp` and `/usr`, while `/usr review` names no path and arrives unchanged. A launch with a listed argument hands the variable on to the session: one entry arrives in its Windows spelling, such as `C:/Program Files/Git/review src`, several arrive as listed, and entries you set yourself stay in the list. Git Bash started from the session, as the Bash tool starts it, keeps converting every path that starts with none of the listed texts, such as `/tmp/...`. A launch without a listed argument leaves `MSYS2_ARG_CONV_EXCL` as it found it.

For the full technical architecture, see [Cross-Shell Launcher Architecture](cross-shell-launcher-architecture.md).

## What Happens When You Run Setup

Here is a conceptual overview of what the setup script does when you run it with a configuration:

1. **Install Claude Code** -- Runs the `install_claude.py` that ships beside the setup script (the PyPI wheel and the bootstrap wrappers stage both files together) under the interpreter already running the setup, on every platform; without a bundled copy, downloads and runs the platform bootstrap script. The installer uses the native installer with npm fallback. Skipped with `--skip-install`; a profile that links content from a source leaves the install to that source's run (the presence check stays) unless `--run-all-commands` (see [Linked Profiles](#linked-profiles)). An unpinned run on a machine where another installed profile pins a version requests the installed version instead of the latest release (see [Several Profiles on One Machine](#several-profiles-on-one-machine)). A profile with [`claude-code-binary: profile`](#claude-code-binary) gets its own release in `<profile>/bin` instead and leaves the machine binary as it is; a profile that links content from such a source only checks the source's file, `--run-all-commands` included. The setup never takes such a release for the machine binary: a session of that profile puts the profile's `bin` first on PATH, and a setup run started there for a profile that runs the machine binary looks past every directory whose `claude` a profile's manifest records as its own release.
2. **Install IDE extensions** -- Installs the pinned-version Claude Code extension into detected VS Code family IDEs, selecting the VSIX build matching the host targetPlatform. Skipped if no version is pinned, `--skip-install` is used, the profile runs a release of its own or, linking content from a source that runs one, the source's release ([`claude-code-binary: profile`](#claude-code-binary), whose launcher keeps Claude Code from installing the extension; `--run-all-commands` changes nothing here), or the run is a profile that links content from a source, which leaves the extension to that source's run unless `--run-all-commands`. When the pinned version has no matching marketplace extension for the host platform (every download URL returns HTTP 404), the step prints a warning and skips installation, leaving each IDE's current extension in place.
3. **Create directories and links** -- Creates `~/.claude/agents/`, `commands/`, `rules/`, `prompts/`, `hooks/`, and `skills/` directories, and for a profile with `link-dirs` every link before any content step: a missing link is created, a link that points elsewhere is repaired, and a real directory with content is moved aside only when a value typed for this run asks for it (see [`link-dirs`](#link-dirs)).
4. **Download custom files** -- Processes `files-to-download` entries.
5. **Install Node.js** -- If `install-nodejs: true` is set in the config: installs Node.js when none runs (or one older than 18.0.0), otherwise upgrades it to the newest release of its LTS line, or leaves it unchanged with the reason, as the installation summary announced (see [`install-nodejs`](#install-nodejs)); a profile that links content from a source leaves the installation and the upgrade to that source's run unless `--run-all-commands`. Then, on every run, warns when an older npm in the npm global prefix runs instead of the npm bundled with Node.js (see [npm in the global prefix runs instead of the bundled npm](#npm-in-the-global-prefix-runs-instead-of-the-bundled-npm)).
6. **Install dependencies** -- Runs platform-specific dependency commands. For a profile with [`claude-code-binary: profile`](#claude-code-binary), each command starts with the directory of the profile's release first on PATH and `DISABLE_AUTOUPDATER`, `DISABLE_UPDATES` and `CLAUDE_CODE_IDE_SKIP_AUTO_INSTALL` set to `1`, as the profile's sessions do, so a command that runs `claude` runs that release without updating it; the environment is composed for each command, so the commands after the Windows registry refresh of PATH between the platform and the common lists get it too. Any other profile runs each command as its own sessions start: when you start its setup inside a session of a profile with a release of its own, the commands run without the directories whose `claude` a profile's manifest records as its own release and with the update controls of the terminal that started that session, so a command that runs `claude` runs the machine binary. A profile that links every content entry from a source leaves the commands whose text equals one of that source's run to it unless `--run-all-commands` (see [Linked Profiles](#linked-profiles)). Failed global npm installs are retried with sudo on Linux/macOS/WSL when the npm global prefix is not user-writable, and sudo receives the same environment, of which sudo's own policy decides what reaches the command (by default sudo starts it with a minimal environment of its own); every failed dependency is listed in the end-of-run error block and causes exit code 1. Each command runs watched: the top-level entries it creates or changes in the content directories that are no links are recorded per command, and the entries earlier runs recorded that no command installs any more are listed as leftovers (see [Dependency entries](#dependency-entries)).
7. **Set OS environment variables** -- A base run writes every `os-env-variables` entry to the OS environment (a `null` value deletes the variable). An isolated run writes only the three machine-wide binary controls there (a profile with [`claude-code-binary: profile`](#claude-code-binary) sets none of them: it deletes them while no profile of the machine binary pins a version, except a variable its `os-env-variables` declares, which it writes as declared) and rebuilds its env loader files from every other entry (`env.sh`, which `launch.sh` sources at session start, plus `env.fish`, `env.ps1` and `env.cmd` for sourcing by hand), `null` entries as unset lines -- header-only when the configuration declares no profile variable, so stale lines are cleared.
8. **Process agents** -- Downloads agent Markdown files to `~/.claude/agents/`.
9. **Process slash commands** -- Downloads command files to `~/.claude/commands/`.
10. **Process rules** -- Downloads rule Markdown files to `~/.claude/rules/`.
11. **Process skills** -- Downloads skill file sets to `~/.claude/skills/{name}/`.
12. **Process system prompt** -- Downloads the prompt file if configured.
13. **Configure MCP servers** -- Sets up MCP servers with scope-based routing. Every `claude mcp` command of the run, the removals of Step 23 included, runs the profile's own release with `DISABLE_AUTOUPDATER`, `DISABLE_UPDATES` and `CLAUDE_CODE_IDE_SKIP_AUTO_INSTALL` set to `1` for a profile with [`claude-code-binary: profile`](#claude-code-binary) (its source's release for a profile that links content), whichever binary `~/.local/bin` holds; any other profile runs the machine binary.
14. **Write user settings** -- In non-isolated mode, deep-merges `user-settings` into `~/.claude/settings.json`. In isolated mode, this write is skipped -- the `user-settings` content is built into the profile's `config.json` at Step 18.
15. **Write global config** -- Merges `global-config` into the run's own `.claude.json`: `~/.claude.json` without `command-names`, `~/.claude/{cmd}/.claude.json` with. With `command-names`, also propagates the machine's recorded `installMethod` from the base `~/.claude.json` (read, never written) into the isolated `.claude.json`; a profile with a release of its own records `installMethod: native` there instead.
16. **Cleanup stale controls** -- Removes the auto-update and IDE extension controls the current YAML does not keep from the running profile's `settings.json` and `.claude.json`, whoever set them, preserving `settings.json` keys the YAML sets to a non-null value in `user-settings.env` and `.claude.json` keys it sets to `false` in `global-config`; stale copies found in other profiles are listed with the profile name and file and left for that profile's own re-run. The sweep runs only when no installed profile pins a Claude Code version; while any profile does, every location keeps its controls. A profile with a release of its own keeps the controls in its own files, which hold that release, and only lists the stale copies elsewhere.
17. **Download hooks** -- Installs the `hooks.files` scripts and the `hooks.helpers` modules as one set into `~/.claude/{cmd}/hooks/` (with `command-names`) or `~/.claude/hooks/` (without): they download into a staging directory inside the hooks directory and move into place, helpers first, only after every download succeeded (see [Hook Helpers](#hook-helpers)). In non-command-names mode, Step 17 runs when ANY of the following are declared: `hooks.events` non-empty, `hooks.files` non-empty, `hooks.helpers` non-empty, or `status-line.file` set.
18. **Write profile settings** -- Writes the profile-owned keys (`statusLine`, `hooks`) as camelCase keys on disk. With `command-names`: writes `~/.claude/{cmd}/config.json` via `create_profile_config()`, merging the `user-settings` content, including the `claudeMdExcludes` entries that keep the base profile's `CLAUDE.md`, `CLAUDE.local.md` and rules out of the profile's sessions, with the built `statusLine`/`hooks` entries (atomic overwrite -- fresh dict each run). Without `command-names`: writes to `~/.claude/settings.json` via `write_profile_settings_to_settings()`, which delegates to `_write_merged_json()` for **deep-merge, universal array union at every depth, and RFC 7396 null-as-delete** (preserves non-delta keys), except that the status line the configuration declares replaces the one in the file whole (see [Profile-Level Settings Routing](#profile-level-settings-routing)).
19. **Prepare hook environments** -- Runs `uv sync --script` for every wired Python command hook and status-line file that declares PEP 723 metadata, on the exact path the written hook command names, with the hooks directory as working directory and the `env` block of the settings files the profile's sessions read applied, so the hook's first launch installs nothing. A file without the `# /// script` tag is skipped. A failed sync is listed in the error block and makes the run exit 1 (see [Hook Environments](#hook-environments)).
20. **Write manifest** -- Creates the profile's installation tracking manifest: `~/.claude/{cmd}/manifest.json` with `command-names`, `~/.claude/manifest.json` without. Records the run's `claude-code-version` pin so any later run can tell whether another profile still needs the machine-global auto-update controls; a profile that runs a release of its own pins no machine binary and records that release in `claude_code_binary` instead.
21. **Create launcher** -- Creates the launcher script for the command; it limits a session started in the home folder to the profile's own settings sources. (Only if `command-names` is specified.)
22. **Register commands** -- Creates global command wrappers. (Only if `command-names` is specified.)
23. **Remove deselected components and leftovers** -- Uninstalls previously installed artifacts of deselected components: MCP servers, skill directories, agent/command/rule/hook/downloaded files, and shared-settings hook entries. Runs in both modes, only when the selection deselects at least one claimed item, and never touches a linked section. Then, with `--remove-leftovers` or after an accepted `--switch-config`, removes the leftovers of earlier runs, the base `settings.json` items before the files, the OS environment variables and MCP servers after them, and the dependency entries an earlier run listed last (see [Leftovers of earlier runs](#leftovers-of-earlier-runs)); a run whose content download failed removes none.
24. **Refresh dependent profiles** -- Re-runs every installed profile that links content from this one, each as its own child run with this run's `--run-all-commands` and `--remove-leftovers` (see [Linked Profiles](#linked-profiles)). `--dry-run` lists the dependents and starts none. A child run (one `--profile all` starts, or a dependent this step refreshes) leaves the refresh, and the completion summary's list of profiles the run did not refresh, to the run that started it.
25. **Schedule the daily update** -- Registers, re-registers, keeps or removes the profile's daily update job in the OS scheduler as the installation summary announced (see [Scheduled Profile Updates](#scheduled-profile-updates)): a job for a configuration with `auto-update`, none for a content-linked profile, removal for a profile whose configuration no longer declares the key (an accepted `--switch-config` included). A scheduled run leaves its own job as registered, a removal included. A job that cannot be registered or removed -- a non-elevated Windows run under `--no-admin`, a Linux machine without a systemd user manager or `crontab`, a scheduler that refuses the command -- is listed in the error block and makes the run exit 1; a refused removal keeps the job recorded in the manifest and the state directory for the next run.

Step 17 is skipped if no hooks, hook files, or status-line file are configured. Step 19 prints `No Python hooks to prepare environments for` when the configuration wires no Python hook, and is skipped (`Skipped: the hook files failed to download`) when this run's hook files were not installed, after a failed download or a staged file that could not move into place, which already ends the run with exit code 1. In non-isolated mode, Step 18 is a no-op if the profile delta is empty -- no `status-line` or `hooks` declared at YAML root level. Steps 21-22 are skipped if `command-names` is not specified. In a profile that links content, Steps 8-12 and 17 report each linked section as linked and install nothing for it, and the links are verified after Step 6 and after Step 23.

## Profile-Level Settings Routing

The setup script supports two modes of profile-settings routing, controlled by the presence of `command-names:` in the YAML configuration. This section documents how the profile-owned keys (`status-line`, `hooks`) and the `user-settings` content land on disk in each mode.

### Profile-Owned Keys

Two YAML root-level keys are **profile-owned** -- they are extracted from YAML root, translated to camelCase, and written to disk by the profile-settings subsystem (`_build_profile_settings()` builder + one of two writers) because they require toolbox-side processing (file download, absolute-path command construction):

| YAML root key (kebab-case)    | On-disk key (camelCase)   |
|-------------------------------|---------------------------|
| `status-line`                 | `statusLine`              |
| `hooks`                       | `hooks`                   |

The shared pure builder `_build_profile_settings()` performs status-line command-string construction and delegates to `_build_hooks_json()` for the `hooks` universe. The 2-key set is declared as `PROFILE_OWNED_KEYS = frozenset({'statusLine', 'hooks'})` in `scripts/setup_environment.py`, and the mapping of YAML kebab-case root keys to camelCase on-disk names is declared as the module-level constant `_YAML_TO_CAMEL_PROFILE_KEYS`. These keys match `USER_SETTINGS_EXCLUDED_KEYS = {'hooks', 'statusLine'}` exactly: they are forbidden inside `user-settings` because the toolbox owns their processing, while every other `settings.json` key is declared under `user-settings` (see [`user-settings`](#user-settings)).

### Isolated Mode (command-names present)

When `command-names` is specified, the setup creates an isolated directory `~/.claude/{cmd}/` (or the directory a [`CLAUDE_CONFIG_DIR` override](#claude_config_dir-override-isolated-mode) names). The `config.json` file carries the complete `settings.json` content -- the `user-settings` section plus the toolbox-built `statusLine` and `hooks` entries -- and the toolbox does not write the isolated `settings.json`:

| File          | Priority (CLI)   | Content                                                         | Writer                    | Step | Semantics                                              |
|---------------|------------------|-----------------------------------------------------------------|---------------------------|------|--------------------------------------------------------|
| `config.json` | 2 (flagSettings) | `user-settings:` content + built `statusLine` / `hooks` entries | `create_profile_config()` | 18   | Atomic overwrite (fresh dict each run; nulls stripped) |

The launcher script passes `config.json` via the `--settings` flag (command-line settings layer, priority 2) and sets `CLAUDE_CONFIG_DIR` to the isolated directory. Because `--settings` outranks a repository's project settings, the isolated profile's settings are enforced -- exactly what an isolated environment exists to provide. A `--settings` you pass to the command yourself comes later and replaces `config.json` for that run (see [Cross-Shell Command Registration](#cross-shell-command-registration-windows)). The `user-settings` section and the built `statusLine`/`hooks` entries are disjoint by construction, because `statusLine` and `hooks` are rejected inside `user-settings`. In isolated mode, stale-key accumulation is NOT a concern because `create_profile_config()` uses atomic overwrite: every run produces a fresh `config.json` containing only the currently-declared keys, so removing a key from YAML cleanly removes it from `config.json` on the next run. Null-valued dict members at every depth are stripped before the write (absence expresses deletion under atomic rebuild), so a literal JSON null is never written.

A session of an isolated profile reads nothing from the base profile's `~/.claude`, wherever you start it. Claude Code treats the folder you start in as the project and its `.claude` directory as the project settings, and it reads the `.claude` directory of every folder above it for memory, so a session started in your home folder would otherwise take `~/.claude/settings.json` (its `env`, `apiKeyHelper`, `model` and hooks) as project settings, a session started inside `~/.claude` itself or inside the profile's own directory would load `~/.claude/CLAUDE.md` and `~/.claude/CLAUDE.local.md`, and a session started in any project below your home would load `~/.claude/CLAUDE.md` and `~/.claude/rules/` as the memory of your home folder. Claude Code 2.1.347 and later skip that last pair themselves in a session whose `CLAUDE_CONFIG_DIR` is set, as it is in every session of an isolated profile, wherever they recognize your home folder above the folder you started in, in any letter case; under the 8.3 short spelling of your home folder they do not recognize it and load the pair, and releases before 2.1.347 load it everywhere below your home. A machine can run such a release, for example when a version pin holds its Claude Code binary, so the setup writes every exclusion below whatever release the machine runs. It closes every path for every isolated profile; you change nothing in the configuration, and no setting turns this off. `config.json` carries `claudeMdExcludes` entries for `~/.claude/CLAUDE.md`, `~/.claude/CLAUDE.local.md` and `~/.claude/rules/**`, spelled as absolute paths with forward slashes and with every letter written as a case class (`[cC]:/[uU][sS][eE][rR][sS]/...`): Claude Code matches the patterns case-sensitively against paths it builds from the folder you started in, spelled the way you or your shell spelled it, and cmd.exe keeps a lowercase drive letter after `cd /d c:\...`. On Windows the same three entries are repeated for the 8.3 short spelling of your home folder when Windows gives one that differs (`C:/Users/CHRIST~1/.claude/...`, every letter a case class as well): Windows spells a home folder whose account name is longer than eight characters short in `%TEMP%` and `%TMP%`, and a session started under such a path builds its ancestor paths from that spelling, whether the folders below your home are spelled long, as `%TEMP%` spells them, or short. A path that spells a folder above your home short while your home folder itself stays long (`C:\DOCUME~1\Me\...`) matches neither set; the launcher starts the session in the long spelling of the folder (see below), so a session of the profile loads nothing from the base profile there either, and only `claude` started without the launcher under such a path loads the base `CLAUDE.md` and rules. The entries are added to any `claudeMdExcludes` your `user-settings` declares and listed in the installation summary as `[auto] user-settings.claudeMdExcludes: ...`; a profile whose `rules/` is linked from the base profile keeps the rules entry out, because the base rules are that profile's own rules. The launcher passes `--setting-sources user` when the session starts in your home folder, so the base profile's `settings.json` and `settings.local.json` stay out there while the profile's own `settings.json`, `config.json`, MCP configuration and system prompt still apply. On Windows the launcher also starts the session in the long spelling of the folder you started in: Claude Code tells your home folder's `.claude` apart from a project's `.claude` by spelling, so a session started under the 8.3 short spelling of your home folder (`C:\Users\CHRIST~1\...`, the spelling of `%TEMP%`) would otherwise load the base profile's skills, agents and commands as a project's, and no exclusion setting reaches those. The launcher changes to the long spelling only when `cygpath` names the same folder, and leaves the folder as it was otherwise. It makes that change wherever you start the session -- below your home and outside it alike -- because Claude Code reports the folder it is handed letter for letter: each 8.3 component is replaced by the name on disk, with its letter case, and the drive letter comes back uppercase (`c:\work` starts the session in `C:\work`), so one folder always reaches Claude Code as one spelling. A folder you spell with its full name in another letter case reaches Claude Code in the case on disk when that name fits the 8.3 shape, at most eight characters plus an extension of up to three (`users` becomes `Users`), and in the case you typed when it is longer, which is why the `claudeMdExcludes` entries spell every letter as a case class. Claude Code has no finer source than `project`, so a session started in the home folder itself also loads neither a `CLAUDE.md`, `CLAUDE.local.md` nor `.mcp.json` of the home folder. Anywhere else the working project's own `.claude` settings, hooks, `CLAUDE.md`, `CLAUDE.local.md` and rules load as before, and the home folder's `CLAUDE.md`, `CLAUDE.local.md` and `.mcp.json`, which lie outside `~/.claude`, load below the home as the home folder's own project files (a profile with profile-scoped MCP servers reads no `.mcp.json` anywhere, because its launcher passes `--strict-mcp-config`). An argument you pass yourself, such as `--setting-sources user,project`, comes after the launcher's and wins. A base profile excludes nothing: `~/.claude` is its own config home.

Everything else an isolated run writes stays inside `~/.claude/{cmd}/` as well: its `.claude.json` (the `global-config` section, the propagated `installMethod` or, for a profile with a release of its own, `installMethod: native`, and the MCP registrations of `user`/`local` scope), its `manifest.json`, `mcp.json`, launchers, and env loaders. An isolated run never writes the base profile's `~/.claude/settings.json`, and it writes `~/.claude.json` only through the Claude Code installer, which records `installMethod` there when Step 1 installs, upgrades, or migrates the binary, so installing a base configuration as an isolated profile leaves the base profile's account and settings as they were. The writes that do leave the profile directory land in places of the machine the other profiles see too, and the installation summary (and `--dry-run`) lists each of them under `Machine-wide writes (outside this profile's directory)` before you confirm: the Claude Code binary install, upgrade, or kept version together with the `installMethod` the installer records in `~/.claude.json` (the row names the profiles the machine binary serves), a `claude-code-version` pin holding that binary, the IDE extension Step 2 installs at that pin into every detected VS Code family IDE (the row names the detected IDEs and is absent when none is detected or `--skip-install` skips Step 2), the Node.js installation or the upgrade Step 5 performs (see [`install-nodejs`](#install-nodejs); an upgrade `--no-admin` skips writes nothing and has no row), each OS-level `DISABLE_AUTOUPDATER`, `DISABLE_UPDATES`, and `CLAUDE_CODE_IDE_SKIP_AUTO_INSTALL` write or deletion, the command wrappers in `~/.local/bin`, project-scope MCP servers in the working directory's `.mcp.json`, `files-to-download` destinations outside the profile directory, the dependency commands, and, under `--remove-leftovers`, each leftover destination outside `~/.claude` and each leftover project-scope MCP server Step 23 removes (see [Leftovers of earlier runs](#leftovers-of-earlier-runs)). A profile with a [release of its own](#claude-code-binary) lists the installer's preparation of the machine in place of the binary, `installMethod`, pin and IDE extension rows. A `files-to-download` destination, or an `apiKeyHelper` or `awsCredentialExport` value, that names the base `~/.claude` is not among them: an isolated run re-roots it into the profile directory and lists it under `Re-rooted into the profile` instead, with no `Machine-wide writes` row (see [Paths that name the base config home](#paths-that-name-the-base-config-home)). A dependency command that names it is re-rooted too, marked `[re-rooted]` in the `Dependencies (shell commands)` block, and still listed in the `Dependency commands` row, because it runs on the machine and can write anywhere. The completion summary then names the files the run wrote: `User settings: built into ~/.claude/{cmd}/config.json` and `Global config: configured in ~/.claude/{cmd}/.claude.json` for an isolated run, `~/.claude/settings.json` and `~/.claude.json` for a base run.

### Non-Isolated Mode (command-names absent)

When `command-names` is ABSENT, the setup writes to the shared `~/.claude/` directory. BOTH Step 14 and Step 18 target the SAME file (`~/.claude/settings.json`) and BOTH use the same READ-MERGE-WRITE contract inherited from `_write_merged_json()`:

| File                       | Content                                            | Writer                                  | Step | Semantics                                                                    |
|----------------------------|----------------------------------------------------|-----------------------------------------|------|------------------------------------------------------------------------------|
| `~/.claude/settings.json`  | YAML `user-settings:` (all non-excluded keys)      | `write_user_settings()`                 | 14   | Deep merge + universal array union at every depth + RFC 7396 null-as-delete  |
| `~/.claude/settings.json`  | `statusLine`/`hooks` delta from YAML root          | `write_profile_settings_to_settings()`  | 18   | Same, with the `statusLine` object written whole                             |

1. **Step 14** deep-merges `user-settings:` into `settings.json`. Existing keys are preserved; for leaf scalar conflicts the new YAML values overwrite the existing values; every list at every depth is unioned with structural dedupe; `null` values delete keys via RFC 7396.
2. **Step 18** deep-merges the `statusLine`/`hooks` delta into the same file using the same semantics. Existing keys not in the delta are preserved; existing nested dicts are recursively merged with the delta; every list at every depth is unioned with structural dedupe across both steps; top-level or nested `null` in the delta deletes keys. The one exception is the status line: the `statusLine` object the delta carries replaces the one in the file whole (`SETTINGS_OBJECTS_WRITTEN_WHOLE`), so a member a later configuration leaves out is gone after the run and a member you or `/statusline` added is replaced; a run whose configuration does not declare `status-line` leaves the file's status line as it is.

Under this contract, neither write scrubs the shared `~/.claude/settings.json` of keys the current YAML does not declare, and contributions from manual user edits, other YAML configurations, the Claude Code CLI itself, and the Step 14 `user-settings` write all survive the profile-settings write at Step 18, apart from the status line members Step 18 replaces. A value, list element or hook group that an earlier run recorded in the profile's manifest and the configuration no longer writes leaves in Step 23 of a run given `--remove-leftovers` or of a configuration switch accepted with `--switch-config`, while it still holds what the setup wrote (see [Leftovers of earlier runs](#leftovers-of-earlier-runs)). List-valued keys (such as `permissions.allow/deny/ask/additionalDirectories`, `companyAnnouncements`, `hooks.<EventName>` matcher-group lists, `sandbox.filesystem.*` path lists, `disabledMcpjsonServers`/`enabledMcpjsonServers`) accumulate additively across runs, matching [Claude Code CLI's documented cross-scope merge semantics](https://code.claude.com/docs/en/settings): "arrays are concatenated and deduplicated, not replaced".

### Write Semantics Contract

**Design principle:** `~/.claude/settings.json` is a SHARED/COMMON user-facing file. The toolbox treats it as a collaborative surface: other writers (the user, the CLI, other YAML configurations) contribute keys the current run knows nothing about, and the shared-settings writers preserve those contributions, apart from the status line Step 18 writes whole, while still allowing explicit deletion via YAML-level null. Matches [Claude Code CLI's documented cross-scope merge semantics](https://code.claude.com/docs/en/settings): "arrays are concatenated and deduplicated, not replaced".

`write_profile_settings_to_settings()` delegates to `_write_merged_json()`, which implements the three-step READ-MERGE-WRITE process:

1. **READ** the existing `~/.claude/settings.json` (or start fresh with an empty dict if the file is missing, malformed, or has a non-dict top-level value; a warning is emitted in those cases).
2. **DEEP MERGE** the builder delta into the existing content via `_merge_recursive()`, which handles:
   - **Deep recursion** into nested dicts (for example, a delta `hooks: {PostToolUse: [...]}` updates only the `PostToolUse` sub-key of `hooks`, leaving other event names intact if not in the delta). The `statusLine` object is the exception: `write_profile_settings_to_settings()` passes `SETTINGS_OBJECTS_WRITTEN_WHOLE` to `_write_merged_json()`, whose `merge_settings_delta()` drops the file's `statusLine` before the merge, so the delta's object replaces it whole and its `None` members are dropped rather than written.
   - **Universal array union** at every depth via Python structural equality -- existing and new arrays are combined, order-preserving (existing elements first), with duplicate elements removed. Applies to every list-valued key at any nesting level, matching Claude Code CLI's cross-scope merge semantics.
   - **RFC 7396 null-as-delete**: any value of `None` in the delta (top-level or nested) deletes the corresponding key from the target via `target.pop(key, None)`; a nested dict landing on a key the file lacks (or on a non-object member) is applied onto an empty object, so its `None` members are dropped rather than written as JSON `null`.
   - **Scalar overwrite** on leaf conflicts (new value wins).
3. **WRITE** the merged result back to disk with a trailing newline for file-format consistency.

The builder `_build_profile_settings()` accepts a `profile_config` dict keyed by the camelCase on-disk names; dict membership encodes the YAML declaration state (present-with-value, present-with-null, or absent) end-to-end so that the downstream writer can apply RFC 7396 null-as-delete to the shared `settings.json` for both top-level and nested YAML nulls. `main()` constructs `profile_config` with a comprehension that iterates `_YAML_TO_CAMEL_PROFILE_KEYS` and includes a key when `yaml_key in config`, which preserves the distinction between "absent from YAML" (key omitted from `profile_config`, on-disk value preserved) and "declared with explicit null" (`profile_config[camel_key] = None`, on-disk value deleted).

**Merge cases for each key in the delta:**

| Case                           | Builder output            | Writer on-disk effect                                                                           |
|--------------------------------|---------------------------|-------------------------------------------------------------------------------------------------|
| YAML declares `key: scalar`    | `{'key': scalar}`         | Scalar overwrite (leaf wins)                                                                    |
| YAML declares `key: {nested}`  | `{'key': {nested}}`       | Deep-merge (recurse into sub-keys; nested lists also unioned at every depth)                    |
| YAML declares `status-line`    | `{'statusLine': {...}}`   | Replace the file's `statusLine` whole (a member the new object lacks is gone)                   |
| YAML declares `key: [list]`    | `{'key': [list]}`         | Union with structural dedupe at every depth (elements added additively, duplicates removed)     |
| YAML declares `key: []`        | `{'key': []}`             | No-op under union semantics (empty list adds nothing; use `null` to clear)                      |
| YAML declares `key: null`      | `{'key': None}`           | DELETE the key from the file (RFC 7396 null-as-delete)                                          |
| YAML omits `key`               | key absent from delta     | PRESERVE existing value unchanged                                                               |

**Null-as-delete is supported for both profile-owned keys** (`status-line`, `hooks`), and for every key written by the shared-settings writers, both at the top level (`status-line: null`, `hooks: null`) and nested (`hooks: {PreToolUse: null}`). The top-level and nested cases go through the same `_merge_recursive()` path inside the writer; the top-level path additionally requires the dict-membership threading in `profile_config` to survive main()'s YAML extraction.

**Preservation coverage (what survives shared-settings writes):**

Keys absent from the delta are preserved in `~/.claude/settings.json`. This covers:

- Prior contributions from `write_profile_settings_to_settings()` itself across other YAML configurations, including list-valued keys (which accumulate additively under the universal array-union contract).
- Deep-merged contributions from Step 14 `write_user_settings()` (all `user-settings` keys -- `model`, `permissions`, `env`, `effortLevel`, and everything else -- with list-valued keys unioned with structural dedupe across Step 14 and Step 18).
- User-managed keys outside the toolbox's YAML schema (for example, `includeGitInstructions`, `apiKeyHelper`, `cleanupPeriodDays`, `outputStyle`, `autoMemoryDirectory`, `sandbox.*`, user-managed array-valued keys like `companyAnnouncements` or `permissions.additionalDirectories`).
- Auto-injected `env.DISABLE_AUTOUPDATER` and `env.DISABLE_UPDATES` (auto-update) and `env.CLAUDE_CODE_IDE_SKIP_AUTO_INSTALL` (IDE extension) controls, which are injected into `user-settings.env` and written by Step 14: because deep-merge recurses into the `env` dict, the injected controls coexist with any user-declared environment variables and survive the Step 18 write, which touches only `statusLine`/`hooks`. (Pinned runs perform no Step 16 sweep, so these controls also survive the cleanup pass -- see [Automatic Auto-Update Management](#automatic-auto-update-management).)
- Elements written to list-valued keys by any prior contributor (manual user edits, the Claude Code CLI, teammate YAMLs): new elements from the current YAML are unioned with the existing list rather than replacing it.

**Empty-delta no-op:** If neither `status-line` nor `hooks` is declared at YAML root level, the builder returns `{}` and `write_profile_settings_to_settings()` performs ZERO file I/O -- it neither creates nor touches `~/.claude/settings.json`. A YAML with only `user-settings:`, `global-config:`, `agents:`, and so on will never have Step 18 modify `settings.json`; the `user-settings` content (including auto-injected env controls) reaches `settings.json` through Step 14 instead.

**Malformed or non-dict existing content:** If `~/.claude/settings.json` contains invalid JSON, unreadable content, or a non-dict top-level value (for example, a bare list), `_write_merged_json()` emits a warning (`"Existing ... is not a dict, starting fresh"` or `"Invalid JSON in ..."`) and starts fresh (treats the existing content as `{}`). The written file ends with a trailing newline for file-format consistency with `write_user_settings()` and `write_global_config()`.

### Null-as-Delete for Profile-Owned Keys (YAML contract)

Both profile-owned keys (`status-line`, `hooks`) support null-as-delete at the YAML root level in non-command-names mode. Every other `settings.json` key deletes the same way from under `user-settings` (see [Key Deletion](#key-deletion-null-as-delete)). Examples:

```yaml
# Delete the entire hooks block from settings.json
hooks: null

# Delete just one event list (keep other event names)
hooks:
    PreToolUse: null

# Delete the status-line key
status-line: null

# Delete a settings.json key managed under user-settings
user-settings:
    model: null
    permissions: null
```

**Top-level null vs nested null:**

- **Top-level null** (for example, `hooks: null`): the entire top-level key is removed from `~/.claude/settings.json` via `existing.pop('hooks', None)`.
- **Nested null** (for example, `hooks: {PreToolUse: null}`): deep-merge recurses into the `hooks` dict, and the `PreToolUse` sub-key is removed while other event names are preserved.

Both cases are handled by `_merge_recursive()` inside `_write_merged_json()`. The top-level case additionally requires the dict-membership construction in `main()` and the builder so that the profile_config can carry `None` for top-level YAML nulls -- a plain `config.get('hooks')` would otherwise erase the distinction between "absent" and "null".

**Re-run semantics:** After `hooks: null` has been applied, removing the `hooks: null` line from the YAML (so the key is absent) in a later run preserves the `hooks` key's then-current state (which is "absent from settings.json", unchanged by the new no-op delta). There is no auto-undelete -- once deleted, a key stays deleted until a subsequent YAML explicitly re-declares it with a non-null value.

### Deferred Stale-Key Behavior (User-Facing Contract)

This is an INTENTIONAL user-facing contract, not a bug. Understanding this behavior is critical to using `command-names`-absent mode correctly.

**Scenario:** You had `user-settings: {permissions: {allow: [Read]}}` in one setup run. You then remove the entire `permissions` block from your `user-settings` and re-run setup.

**Result:** The `permissions` key in `~/.claude/settings.json` retains its existing on-disk value (`{allow: [Read]}`). It is NOT deleted.

**Why:** `~/.claude/settings.json` is a shared file. Removing a key from YAML is NOT a sufficient signal for the toolbox to delete that key from the shared file, because:

1. The key might have been set by a setup run that used a different YAML configuration.
2. The key might have been set manually by the user or by another tool.
3. The key might have been set by a teammate's YAML that is managed separately.
4. The writer cannot tell from the file alone which keys a run wrote; the manifest records the items each run wrote, and a later run lists the ones the configuration no longer writes as leftovers without removing them.

**To remove a key, you have three explicit options:**

1. **Set the key to `null` in YAML.** Examples:
   ```yaml
   hooks: null                     # Delete hooks block (profile-owned, YAML root)
   status-line: null               # Delete statusLine (profile-owned, YAML root)
   user-settings:
       permissions: null           # Delete entire permissions block from settings.json
       model: null                 # Delete model key
       env: null                   # Delete env block from settings.json
   ```
   To delete only a nested sub-key, nest the null under the parent instead of nulling the whole block (the two forms are mutually exclusive alternatives for the same key):
   ```yaml
   user-settings:
       permissions:
           deny: null              # Delete only the deny sub-key (keep allow/ask)
   ```
2. **Manually delete the key** from `~/.claude/settings.json` using a text editor.
3. **Re-run the profile with `--remove-leftovers`.** A value, list element or hook group an earlier run wrote and the configuration no longer writes is a leftover, and the flag removes it while it still holds what the setup wrote (see [Leftovers of earlier runs](#leftovers-of-earlier-runs)).

Without the flag, preservation stays the intended design: a run lists the leftovers and removes none.

**Exception: the status line.** Step 18 writes the `statusLine` object whole, so a member you leave out of `status-line` (`padding`, `refresh-interval`) is gone after the next run, and a member you or `/statusline` changed or added is replaced. Leaving out `status-line` itself keeps the status line in the file, listed as a leftover while it still holds what the setup wrote.

**Exception: pinned-version update controls.** The contract covers the keys you manage through `user-settings`, not the update controls a version pin manages. When no installed profile pins a Claude Code version, the Step 16 sweep of an unpinned run removes `DISABLE_AUTOUPDATER`, `DISABLE_UPDATES`, and `CLAUDE_CODE_IDE_SKIP_AUTO_INSTALL` from the `env` block of the running profile's `settings.json`, whoever set them, unless the current YAML sets them to a non-null value in `user-settings.env`; copies in other profiles are reported, never edited. See [Automatic Auto-Update Management](#automatic-auto-update-management) and [Automatic IDE Extension Version Management](#automatic-ide-extension-version-management).

**Security framing: preventing silent destruction of user state.** Deep-merge with universal array-union at every depth is the core mechanism that prevents silent destruction of security rules and user state in the shared `~/.claude/settings.json`. The contract applies uniformly to every list-valued key at any depth: `permissions.allow/deny/ask/additionalDirectories`, `companyAnnouncements`, `hooks.<EventName>` matcher-group lists, `sandbox.filesystem.*` path lists, `disabledMcpjsonServers`/`enabledMcpjsonServers`, `projects.<path>.allowedTools`, and every other list-valued key. A narrower YAML declaration such as `user-settings: {permissions: {allow: [Read]}}` MUST NOT remove `permissions.deny` entries, `permissions.additionalDirectories`, `companyAnnouncements` entries, or any other user-managed state contributed by other writers (manual user edits, the Claude Code CLI, or teammate YAMLs). Under the unified deep-merge + universal-array-union contract, list entries accumulate additively across runs, and a run removes no entry a YAML stops declaring unless you ask for it in one of three ways:

- **Explicit null.** To remove ALL entries under a list-valued sub-key, nest-null the sub-key (`user-settings: {permissions: {deny: null}}` deletes just the `deny` sub-key) or top-level-null the parent (`user-settings: {permissions: null}` deletes the entire `permissions` block).
- **A manual edit.** To remove a specific element yourself, edit `~/.claude/settings.json`, because array union only grows lists -- declaring `user-settings: {permissions: {deny: [X]}}` in YAML unions `[X]` with the existing deny list, not replaces it.
- **`--remove-leftovers`, or a configuration switch accepted with `--switch-config`.** Step 23 removes each list element and hook group that an earlier run recorded in the profile's manifest and the configuration no longer writes, while the list still holds it, and the installation summary lists each one as a leftover before you confirm (see [Leftovers of earlier runs](#leftovers-of-earlier-runs)). An element another writer added is no leftover and stays; one another writer holds in the identical form counts as the setup's and leaves with it, and inside a hook group changed since the setup wrote it only the hooks the setup wrote leave (see [Base settings.json](#base-settingsjson)).

Any rule or entry preserved on disk is the combined contribution of all writers; losing rules silently on re-run would be a critical security regression, so the toolbox removes an entry only when you ask for it: a `null` in the configuration, your own edit, or a run given the flag or an accepted switch, whose installation summary names each item it removes. This matches [Claude Code CLI's documented cross-scope merge semantics](https://code.claude.com/docs/en/settings) for shared settings files.

**Note on `hooks` deletion and composition:** Setting `hooks: null` at YAML root deletes the entire `hooks` key from `~/.claude/settings.json`. Setting `hooks: {EventName: null}` deletes only that event list while preserving other event names. Under the universal array-union contract, per-event matcher lists are unioned across runs via Python structural equality: disjoint event names compose additively, and for the same event name, matcher groups accumulate. Two matcher groups with the same `matcher` string but different inner handlers from different contributions coexist as separate entries (naive structural dedupe -- they are not structurally equal, so neither is discarded); structurally identical matcher groups collapse to one (idempotent re-run). This matches Claude Code's native cross-scope merge behavior; at runtime, [Claude Code deduplicates command hooks by command string and HTTP hooks by URL](https://code.claude.com/docs/en/hooks) ("Command hooks are deduplicated by command string, and HTTP hooks are deduplicated by URL"), so on-disk consolidation is unnecessary.

### Profile-Scoped MCP Servers in Non-Command-Names Mode (ERROR)

Profile-scoped MCP servers (`scope: profile` or `scope: [user, profile]`) CANNOT work without `command-names` because the launcher script that consumes `--mcp-config` is only created in isolated mode. In non-isolated mode, profile-scoped servers would have no launcher target and would be silently dropped at runtime -- a correctness risk.

This constraint is enforced at two levels: the `EnvironmentConfig` Pydantic model raises a `ValueError` during YAML validation (catching the issue at parse time), and the setup script enforces a hard validation error (exit 1) at the runtime validation phase as defense-in-depth, BEFORE any side effects (downloads, writes) occur:

```text
[ERROR] MCP server 'my-server' declares scope: profile but command-names is not specified.
[ERROR] Profile-scoped MCP servers require a launcher script with --mcp-config flag, which
[ERROR] is only created when command-names is present in your YAML configuration.
[ERROR]
[ERROR] Fix one of:
[ERROR]   1. Add "command-names: [your-name]" to enable isolated environment (preferred)
[ERROR]   2. Change scope to "user" to install globally via ~/.claude.json
[ERROR]   3. Change scope to "local" to install in project-specific .mcp.json
[ERROR]   4. Change scope to "project" to install in shared project .mcp.json
```

The validation walks `config.get('mcp-servers', [])` and matches BOTH the string form (`scope: profile`) AND the list form (`scope: [user, profile]`) -- a combined `[user, profile]` scope without `command-names` also triggers the error because the `profile` portion of the list has no launcher target. Error output is written to `sys.stderr` (not stdout).

### `command-defaults` Without Command Names

System prompts are applied by the launcher via `--system-prompt` or `--append-system-prompt` CLI flags, and only an isolated install creates a launcher. A run with no command names installs a configuration that declares `command-defaults` without `command-names` as the base profile, and downloads the prompt file to `~/.claude/prompts/`. The same file run with `--command-names NAME` (or `CLAUDE_CODE_TOOLBOX_COMMAND_NAMES=NAME`) installs the isolated profile `~/.claude/NAME`, whose launcher applies the prompt. When the run has no command names and `command-defaults` is not empty, the installation summary, shown before consent and by `--dry-run`, carries this line under Settings:

```text
* command-defaults applies only to isolated installs, whose launcher passes the system prompt to Claude Code; this run has no command names
```

and the closing summary reports the system prompt as not applied:

```text
* System prompt: not applied (command-defaults applies only to isolated installs, whose launcher passes the system prompt to Claude Code; this run has no command names)
```

Unlike profile-scoped MCP servers (a hard error, because silently dropped servers are a correctness risk), `command-defaults` without command names never fails a run: the prompt file is installed and the summaries say where it applies.

### Four-Writer Architectural Model Summary

| Writer                                 | YAML Source                              | Target                                                               | Key Universe                                     | Semantics                                                                                                               | Step              |
|----------------------------------------|------------------------------------------|----------------------------------------------------------------------|--------------------------------------------------|-------------------------------------------------------------------------------------------------------------------------|-------------------|
| `write_user_settings()`                | `user-settings:`                         | `~/.claude/settings.json` (non-isolated only)                        | All non-excluded `settings.json` keys            | Deep merge + universal array union at every depth + RFC 7396 null-as-delete                                             | 14                |
| `write_global_config()`                | `global-config:`                         | `~/.claude.json` (base) or `~/.claude/{cmd}/.claude.json` (isolated) | Free-form `~/.claude.json` keys                  | Deep merge + universal array union at every depth + RFC 7396 null-as-delete                                             | 15                |
| `create_profile_config()`              | `user-settings:` + `status-line`/`hooks` | `~/.claude/{cmd}/config.json`                                        | `user-settings` content + 2 `PROFILE_OWNED_KEYS` | Atomic overwrite (fresh dict each run, nulls stripped, fully toolbox-owned)                                             | 18 (isolated)     |
| `write_profile_settings_to_settings()` | `status-line`/`hooks` (YAML root)        | `~/.claude/settings.json`                                            | 2 `PROFILE_OWNED_KEYS` delta                     | Deep merge + universal array union at every depth + RFC 7396 null-as-delete, with the `statusLine` object written whole | 18 (non-isolated) |

The two shared-file merge writers (`write_user_settings()` and `write_global_config()`) plus `write_profile_settings_to_settings()` delegate to the same `_write_merged_json()` helper, which gives them a single unified universal deep-merge contract: every list at every depth is unioned with structural dedupe, matching [Claude Code CLI's cross-scope merge semantics](https://code.claude.com/docs/en/settings) ("arrays are concatenated and deduplicated, not replaced"). `write_profile_settings_to_settings()` also passes `SETTINGS_OBJECTS_WRITTEN_WHOLE`, so the `statusLine` object it carries replaces the file's instead of merging into it. Both Step 18 writers (`create_profile_config()` and `write_profile_settings_to_settings()`) are fed by the shared pure builder `_build_profile_settings()`, which accepts a `profile_config` dict for the `status-line`/`hooks` keys and delegates to `_build_hooks_json()` for hook events. In isolated mode, `create_profile_config()` atomically rewrites `~/.claude/{cmd}/config.json` from scratch on each run (fully toolbox-owned), merging the `user-settings` content with the built profile-owned entries and stripping null-valued members. In non-isolated mode, `user-settings` reaches `~/.claude/settings.json` through `write_user_settings()` at Step 14, and `write_profile_settings_to_settings()` writes the `status-line`/`hooks` delta into the same file at Step 18: the status line the configuration declares replaces the file's status line whole, so a member added by hand or by `/statusline` is replaced, while every other key is deep-merged, hook groups and other list elements accumulate additively across runs, and contributions from other writers are preserved.

**YAML inheritance layer is separate.** The per-path whitelist mechanism in `deep_merge_settings()` (`DEFAULT_ARRAY_UNION_KEYS` and explicit `set[str]` arguments) applies only to the YAML composition layer (`_merge_config_key()`): `array_union_keys=set()` for `global-config` inheritance (child replaces parent for arrays) and `array_union_keys=DEFAULT_ARRAY_UNION_KEYS` for `user-settings` inheritance (union only for `permissions.allow/deny/ask`, replace for other arrays). On-disk shared-file writers are decoupled from YAML composition by intent; they always union every array with the array the target file already holds.

## Complete Annotated Example

A realistic configuration demonstrating most keys:

```yaml
# Python Development Environment Configuration
name: "Python Development"
version: "1.0.0"

description: |
  Full-featured Python environment with linting, type checking,
  and AI-powered MCP servers pre-configured.

post-install-notes: |
  Next steps:
  1. Run: claude-python
  2. Try: /help to see available commands

command-names:
  - "claude-python"   # Primary command name
  - "pydev"           # Alias

base-url: "https://raw.githubusercontent.com/myorg/my-configs/main"

# Install Node.js for MCP servers that need npx
install-nodejs: true

# Share sessions and auto-memory with the default Claude
link-dirs:
  - projects

# Platform-specific dependencies
dependencies:
  common:
    - "uv tool install ruff"
    - "uv tool install ty"
  windows:
    - "winget install --id Git.Git --scope machine --accept-package-agreements --accept-source-agreements"
  macos:
    - "brew install shellcheck"
  linux:
    - "sudo apt-get install -y shellcheck"

# Agent for code review
agents:
  - "agents/python-reviewer.md"

# Custom slash commands
slash-commands:
  - "commands/lint.md"
  - "commands/test.md"

# User-scope rules (placed in ~/.claude/rules/)
rules:
  - "rules/coding-standards.md"

# Skills
skills:
  - name: "python-best-practices"
    base: "skills/"
    files:
      - "SKILL.md"
      - "python-patterns.md"

# MCP servers
mcp-servers:
  - name: "context-server"
    transport: "http"
    url: "http://localhost:8000/mcp"
    scope: "user"
  - name: "code-search"
    command: "npx @example/code-search-mcp"
    scope: "profile"

# OS-level persistent environment variables
os-env-variables:
  PYTHONDONTWRITEBYTECODE: "1"

# System prompt
command-defaults:
  system-prompt: "prompts/python-system-prompt.md"
  mode: "append"

# User settings -- raw settings.json content (camelCase keys)
user-settings:
  # Use Opus model with maximum effort
  model: "opus"
  effortLevel: "max"
  alwaysThinkingEnabled: true
  language: "english"
  # Permissions
  permissions:
    defaultMode: "default"
    allow:
      - "Read"
      - "Glob"
      - "Grep"
    deny:
      - "Bash(rm -rf)"
  # Claude-level environment variables
  env:
    PROJECT_TYPE: "python"
    COVERAGE_THRESHOLD: "80"
  # Company announcements
  companyAnnouncements:
    - "Welcome to the Python development environment!"
    - "Run /lint to check your code"
  # Attribution
  attribution:
    commit: "Co-authored-by: Claude AI"
    pr: ""  # Hide PR attribution

# Global config -- raw ~/.claude.json content (camelCase keys)
global-config:
  autoConnectIde: true
  showTurnDuration: true

# Hooks for code quality and safety
hooks:
  files:
    - "hooks/python-linter.py"
    - "configs/linter-config.yaml"
  helpers:
    - "hooks/hook_config_loader.py"
  events:
    - event: "PostToolUse"
      matcher: "Edit|MultiEdit|Write"
      type: "command"
      command: "python-linter.py"
      config: "linter-config.yaml"
    - event: "PreToolUse"
      matcher: "Bash"
      type: "prompt"
      prompt: "Check if this bash command is safe to execute"
      timeout: 30
```

## Environment Variables Reference

### Configuration

| Variable                         | Purpose                                   | Example                              |
|----------------------------------|-------------------------------------------|--------------------------------------|
| `CLAUDE_CODE_TOOLBOX_ENV_CONFIG` | Configuration source (URL, path, or name) | `python`, `./my.yaml`, `https://...` |

### Workflow Control and Behavior

| Variable                               | Purpose                                                                  | Accepted Values                        |
|----------------------------------------|--------------------------------------------------------------------------|----------------------------------------|
| `CLAUDE_CODE_TOOLBOX_CONFIRM_INSTALL`  | Auto-confirm installation (`--yes`)                                      | Exact value `1` only                   |
| `CLAUDE_CODE_TOOLBOX_DRY_RUN`          | Preview installation plan (`--dry-run`)                                  | Exact value `1` only                   |
| `CLAUDE_CODE_TOOLBOX_SKIP_INSTALL`     | Skip Claude Code installation (`--skip-install`)                         | Exact value `1` only                   |
| `CLAUDE_CODE_TOOLBOX_NO_ADMIN`         | Skip Windows admin elevation (`--no-admin`)                              | Exact value `1` only                   |
| `CLAUDE_CODE_TOOLBOX_ALLOW_ROOT`       | Allow running as root on Linux/macOS                                     | Exact value `1` only                   |
| `CLAUDE_CODE_TOOLBOX_DEBUG`            | Enable verbose debug logging                                             | `1`, `true`, or `yes`                  |
| `CLAUDE_CODE_TOOLBOX_PARALLEL_WORKERS` | Override concurrent download workers                                     | Integer (default: 2)                   |
| `CLAUDE_CODE_TOOLBOX_SEQUENTIAL_MODE`  | Disable parallel downloads                                               | `1`, `true`, or `yes`                  |
| `CLAUDE_CODE_TOOLBOX_GIT_BASH_PATH`    | Override Git Bash executable path (Windows)                              | Path to `bash.exe`                     |
| `CLAUDE_CODE_TOOLBOX_SELECT`           | Install these components plus bundled/required components (`--select`)   | Comma-separated names, or `all`/`none` |
| `CLAUDE_CODE_TOOLBOX_WITH`             | Add components to the defaults (`--with`)                                | Comma-separated names                  |
| `CLAUDE_CODE_TOOLBOX_WITHOUT`          | Remove components from the selection (`--without`)                       | Comma-separated names                  |
| `CLAUDE_CODE_TOOLBOX_COMMAND_NAMES`    | Command names of this run, replacing `command-names` (`--command-names`) | Comma-separated names, primary first   |
| `CLAUDE_CODE_TOOLBOX_LINK_DIRS`        | Profile entries linked from another profile (`--link-dirs`)              | Comma-separated entries, `all`, `none` |
| `CLAUDE_CODE_TOOLBOX_LINK_FROM`        | The profile the linked entries come from (`--link-from`)                 | `base` or a profile's primary name     |
| `CLAUDE_CODE_TOOLBOX_RUN_ALL_COMMANDS` | Full run of a profile that links content (`--run-all-commands`)          | Exact value `1` only                   |
| `CLAUDE_CODE_TOOLBOX_REMOVE_LEFTOVERS` | Remove the leftovers of earlier runs in Step 23 (`--remove-leftovers`)   | Exact value `1` only                   |

### Authentication

| Variable                       | Scope                                 | Purpose                                  |
|--------------------------------|---------------------------------------|------------------------------------------|
| `GITHUB_TOKEN`                 | Python-level (auto-detected from URL) | GitHub PAT with `repo` scope             |
| `GITLAB_TOKEN`                 | Python-level (auto-detected from URL) | GitLab PAT with `read_repository` scope  |
| `REPO_TOKEN`                   | Python-level (auto-detected from URL) | Generic token, auto-detects repo type    |
| `CLAUDE_CODE_TOOLBOX_ENV_AUTH` | Python-level (explicit override)      | Custom header: `Header-Name:token-value` |

### CLI Flags and Environment Variable Equivalents

| Flag                              | Environment Variable                   | Purpose                                                                                                                                                                                                                                                                                                            |
|-----------------------------------|----------------------------------------|--------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| `--yes` / `-y`                    | `CLAUDE_CODE_TOOLBOX_CONFIRM_INSTALL`  | Auto-confirm installation (skip interactive prompt)                                                                                                                                                                                                                                                                |
| `--dry-run`                       | `CLAUDE_CODE_TOOLBOX_DRY_RUN`          | Show installation plan and exit without installing or requesting admin elevation                                                                                                                                                                                                                                   |
| `--skip-install`                  | `CLAUDE_CODE_TOOLBOX_SKIP_INSTALL`     | Skip Claude Code installation                                                                                                                                                                                                                                                                                      |
| `--no-admin`                      | `CLAUDE_CODE_TOOLBOX_NO_ADMIN`         | Do not request admin elevation on Windows                                                                                                                                                                                                                                                                          |
| `--env KEY=VALUE`                 | --                                     | Set an environment variable for this run (repeatable; any documented variable)                                                                                                                                                                                                                                     |
| `--select`                        | `CLAUDE_CODE_TOOLBOX_SELECT`           | Install these components plus bundled/required components (sentinels: `all`, `none`)                                                                                                                                                                                                                               |
| `--with`                          | `CLAUDE_CODE_TOOLBOX_WITH`             | Add components to the default selection                                                                                                                                                                                                                                                                            |
| `--without`                       | `CLAUDE_CODE_TOOLBOX_WITHOUT`          | Remove components from the selection (hard `requires` still win)                                                                                                                                                                                                                                                   |
| `--list-components`               | --                                     | List the configuration's components and exit                                                                                                                                                                                                                                                                       |
| `--command-names NAME[,ALIAS...]` | `CLAUDE_CODE_TOOLBOX_COMMAND_NAMES`    | Install as the isolated profile `~/.claude/NAME` under these names; `NAME,none`: no aliases                                                                                                                                                                                                                        |
| `--profile NAME`                  | `CLAUDE_CODE_TOOLBOX_PROFILE`          | Re-run the installed profile `NAME` from its manifest with no configuration (`base`, `all`)                                                                                                                                                                                                                        |
| `--switch-config`                 | `CLAUDE_CODE_TOOLBOX_SWITCH_CONFIG`    | Accept another configuration for an existing profile and remove its leftovers as `--remove-leftovers` does                                                                                                                                                                                                         |
| `--remove-leftovers`              | `CLAUDE_CODE_TOOLBOX_REMOVE_LEFTOVERS` | Remove in Step 23 what earlier runs installed and the configuration no longer installs, each item only while it still holds what the setup wrote; every child run gets it                                                                                                                                          |
| `--link-dirs ENTRIES`             | `CLAUDE_CODE_TOOLBOX_LINK_DIRS`        | Link these entries of the isolated profile from another profile (`all`, `none`)                                                                                                                                                                                                                                    |
| `--link-from SOURCE`              | `CLAUDE_CODE_TOOLBOX_LINK_FROM`        | The profile the linked entries come from: `base`, or an installed profile's primary name                                                                                                                                                                                                                           |
| `--run-all-commands`              | `CLAUDE_CODE_TOOLBOX_RUN_ALL_COMMANDS` | In a profile that links content, do the source's machine-wide work here too: install Node.js, run every dependency command, and install Claude Code and the IDE extension unless the source runs a release of its own ([`claude-code-binary: profile`](#claude-code-binary)), whose file the profile keeps running |

CLI flags take precedence over environment variables. For piped invocations, environment variables are the reliable channel: `iex (irm ...)` accepts no arguments, and `curl ... | bash` passes them only with `bash -s -- <config> <flags>`. In PowerShell, quote a comma-separated flag value (`--command-names 'main,alias'`), because PowerShell reads an unquoted `main,alias` as an array. The bootstrap wrappers hand your arguments to the setup script exactly as typed and never put `CLAUDE_CODE_TOOLBOX_ENV_CONFIG` on the command line, so the script knows whether a configuration was typed or set in the environment; they require a configuration (a first non-flag argument or the variable) unless `--profile` or `CLAUDE_CODE_TOOLBOX_PROFILE` is given, in which case they run the setup script without one.

## Troubleshooting

### No configuration specified

If you see an error about no configuration, ensure you set the `CLAUDE_CODE_TOOLBOX_ENV_CONFIG` variable inline with the bootstrap command, or re-run an installed profile with `--profile NAME` (or `CLAUDE_CODE_TOOLBOX_PROFILE`), which needs no configuration. See [Quick Start](#quick-start) and [Re-running a profile](#re-running-a-profile) for examples.

### uv cannot provide Python 3.12

The bootstrap commands run the setup with `uv run --python 3.12`, and the Windows, macOS and Linux commands that install Claude Code alone (see [Installing Claude Code](installing-claude-code.md#quick-install)) run the installer the same way. When that fails, they run `uv python find 3.12`, which never downloads, to learn whether uv can provide that interpreter now. When it cannot, they print these lines below uv's own error (for example `Python interpreter not found at <path>\python.exe`):

```text
[FAIL] uv cannot provide Python 3.12, which the setup runs on.
[FAIL] Install it with: uv python install --reinstall 3.12
[FAIL] This installs Python 3.12, or replaces a uv-managed copy whose files are missing; then run this setup command again.
```

The install commands print the same lines naming what they run: `which the installer runs on` and `then run this install command again`.

Run `uv python install --reinstall 3.12`, then run the failed command again. The repair installs Python 3.12, or replaces a uv-managed copy whose files are missing, such as one whose interpreter executable was deleted; a plain `uv python install 3.12` leaves such a copy as it is, because uv counts an installation as present while its directory exists. With `UV_PYTHON_DOWNLOADS=never` in your environment, uv refuses the install and names the setting to change. When uv can provide the interpreter, the command adds nothing, and the output above names the cause of the failure. Either way it exits with the code `uv run` returned. Step 19 names the same repair for the interpreter the hooks run on (see [Hook Environments](#hook-environments)).

### Profile "NAME" was installed from another configuration

A profile keeps the configuration it was installed from. Giving it another configuration, positionally or through `CLAUDE_CODE_TOOLBOX_ENV_CONFIG`, is a switch: the setup lists the profile's leftovers and stops under `--yes`, `--dry-run` or without a terminal, or asks when a terminal is available. Pass `--switch-config` (or set `CLAUDE_CODE_TOOLBOX_SWITCH_CONFIG=1`) to accept the switch and remove the leftovers, or re-run the profile with its own configuration: `--profile NAME`. See [Guards before any write](#guards-before-any-write).

### CLAUDE_CODE_TOOLBOX_COMMAND_NAMES changes the command names of profile "NAME"

A variable left over from an earlier install would rename the profile. The setup stops under `--yes`, `--dry-run` or without a terminal, and asks when a terminal is available. Pass `--command-names` with the new list to change the names deliberately, or clear the variable to keep the recorded ones.

### SSL certificate verification failed

The line `SSL certificate verification failed, trying with unverified context` means that the server's certificate failed verification; the setup then downloads without verification, and authentication with `GITLAB_TOKEN`, `GITHUB_TOKEN` or the other [credential sources](#auth-precedence) works as usual. The setup prints the line for each of these causes:

- The certificate is self-signed, or the certificate authority that signed it is not in the operating system's trust store.
- The certificate has expired or is not yet valid, or the computer's clock is set to a date outside the certificate's validity.
- The certificate was issued for a different host name than the one in the URL.
- The server sends its certificate without the intermediate certificates that connect it to a trusted certificate authority. On Linux the setup verifies with OpenSSL, which cannot complete such a chain, while a browser downloads the missing certificate from the address the server's certificate names for it (the Authority Information Access URL), so the URL can open in a browser while the setup's verification fails. On Windows and macOS the setup verifies through the system's own verifier, which downloads the missing certificate from that address as a browser does, so there this cause prints the line only when the server's certificate names no such address or the machine cannot reach it.

For a self-signed certificate or a missing certificate authority, install the certificate authority that signed the server's certificate into the trust store: add it to the System keychain and trust it for SSL on macOS (Keychain Access, or `sudo security add-trusted-cert -d -r trustRoot -k /Library/Keychains/System.keychain ca.pem`), import it into Trusted Root Certification Authorities on Windows (`certutil -addstore Root ca.pem` from an elevated terminal), or copy it to `/usr/local/share/ca-certificates/` with a `.crt` extension and run `sudo update-ca-certificates` on Debian and Ubuntu. On the next run the setup's own downloads verify the certificate and print no warning. Installing a certificate authority does not help with the other causes: correct the computer's clock, use the host name the certificate was issued for in the URL, or ask the server's administrator to renew the certificate or to configure the server to send its intermediate certificates.

A warning printed during the Claude Code installation step comes from the installer, which reads the Windows certificate store but not the macOS keychain (see [Certificate Verification](#certificate-verification)); when Claude Code is already installed, `--skip-install` skips that step. When the download fails after the warning with `HTTP Error 404: Not Found`, the server did not accept the request as authenticated: check that the token is set for this run and has access to the project.

### Configuration not found in repository

If the named configuration is not found, verify the name matches a YAML file in the [claude-code-artifacts-public](https://github.com/alex-feel/claude-code-artifacts-public) repository. Browse the repository to see available configurations.

### merge-keys requires inherit

The `merge-keys` directive controls merge semantics during inheritance resolution. Without `inherit`, there is no parent configuration to merge from. Either add `inherit` or remove `merge-keys`. Note: an empty `merge-keys: []` without `inherit` is permitted.

### link-dirs needs an isolated profile

Links live inside an isolated profile's directory, so a configuration that declares `link-dirs`, or a run given `--link-dirs`, needs `command-names` or `--command-names NAME`. Add one, or remove `link-dirs`. The message names the value the way it was given; when it came from `CLAUDE_CODE_TOOLBOX_LINK_DIRS`, left in the shell by an earlier one-liner, the message also says how to clear the link variables (`unset`, or `Remove-Item Env:` in PowerShell) so `--profile base` runs without links.

### Profile "NAME" cannot link from itself

A profile is never its own link source. The usual cause is the one-liner's variables still set in the shell: after `CLAUDE_CODE_TOOLBOX_LINK_DIRS='all'` and `CLAUDE_CODE_TOOLBOX_LINK_FROM='team-1'` installed a dependent, `--profile team-1` in the same shell reads them for the source itself. The message names the variable and how to clear both (`unset CLAUDE_CODE_TOOLBOX_LINK_DIRS CLAUDE_CODE_TOOLBOX_LINK_FROM`, or `Remove-Item Env:CLAUDE_CODE_TOOLBOX_LINK_DIRS, Env:CLAUDE_CODE_TOOLBOX_LINK_FROM` in PowerShell); a fresh shell works too. When the configuration's own `link-from` names the profile being installed, pass `--link-dirs none` for that run: the configuration's link keys are meant for the profiles that link from it, and the typed `none` is remembered, so every later `--profile NAME` run of the source (and `--profile all`) needs no flag.

### Content entries link only between installs of one configuration

Every entry but `projects` shows the source's installed content, so the profile that links it must be installed from the configuration the source was installed from (the same resolved path or URL). To run several profiles of one configuration beside a base of another (an `team-corp` base with `team` profiles), install one full profile of that configuration first (`--command-names team-1`, no link keys) and link the others from it (`--command-names team-2 --link-dirs all --link-from team-1`); or run the setup with the source's configuration; or link only `projects`. A profile that already follows a source stops following it with `--link-dirs none`, or with `--link-from` naming a profile of the new configuration, before it switches configuration.

### Profile "NAME" is the link source of other profiles

A profile that other profiles link content from keeps its links and its configuration until each dependent is re-pointed (`--profile DEP --link-from <other profile>`) or unlinked (`--profile DEP --link-dirs none`); the message lists both commands for each dependent.

### Profile "NAME" no longer holds every link it was installed with

A dependency command, or something outside the setup, replaced a link with a real directory or re-pointed it. Re-run the profile with `--profile NAME`: the remembered value repairs a link that points elsewhere, and a real directory with content is moved aside only when `--link-dirs` is passed for the run.

### The scheduled update job was not registered

On Windows the job runs with the highest privileges available to your account, and only an elevated process registers or removes such a task. A run from a terminal without administrator rights requests elevation for it; with `--no-admin` it completes everything else, lists `The scheduled update job (auto-update) was not applied:` in the error block and exits 1, and a removal that failed this way keeps the job recorded so the next elevated run removes it. Run the setup from an elevated terminal, or without `--no-admin`. On Linux the message names the missing scheduler: install `cron` (the `crontab` command), or run the setup inside a session with a systemd user manager. On any platform, `neither uvx nor uv is on PATH` means the job would have nothing to run `cc-toolbox` with; install uv for your account first.

### The scheduled update job cannot authenticate

The run authenticated to the named host (for the configuration, a configuration it inherits or a file it downloads) with a token the job will not have: one from `--env`, from the interactive prompt or from a shell profile, and a job was registered or kept. The job runs with the environment its scheduler hands it, so log in with `gh auth login --hostname <host>` or `glab auth login --hostname <host>` so the setup can read the stored token, or set `GITHUB_TOKEN` (or `GITLAB_TOKEN`, `REPO_TOKEN`, `CLAUDE_CODE_TOOLBOX_ENV_AUTH`) where the job reads it, as the warning names for your platform (see [Credentials of an unattended run](#scheduled-profile-updates)); a crontab job reads no variable at all, so the login is its only source.

### auto-update.time must be HH:MM

`auto-update.time` is the daily run time in 24-hour local time, `00:00` to `23:59`, and `auto-update` accepts only `time` and `command`. Quote the value (`time: "03:30"`), because YAML reads an unquoted `03:30` as a sexagesimal number.

### Profile "SOURCE" is stale

A profile that links content from SOURCE was given a configuration that SOURCE has not installed yet: the configuration renders to another digest than SOURCE's `resolved-config.yaml`, or SOURCE's manifest records no digest. The run refreshes SOURCE first (named under `Source refresh` in the installation summary; `--dry-run` only reports it) and then installs this profile from the fresh snapshot, so no action is needed. Run each retry the messages name exactly as named, flags and clearing included: the source's retry keeps `--skip-install` when the refresh ran with it, and drops it and names clearing `CLAUDE_CODE_TOOLBOX_SKIP_INSTALL` when SOURCE's own release is missing or does not run, because only then does the retry have to install it. When the refresh fails before SOURCE records the configuration, retry SOURCE with the command the message names and run the command again; when the message says SOURCE was refreshed with errors, SOURCE installed the configuration and this profile is installed too, and the run ends with exit code 1: review SOURCE's output, retry it with the command the message names, and retry each profile its run could not refresh with that profile's own `--profile` command; when the message says SOURCE's remembered selection names a component the configuration no longer declares, re-run SOURCE with the selector the message names first. See [Linked Profiles](#linked-profiles).

### The file list comes from profile "SOURCE"

A profile that links content from SOURCE was re-run by name (`--profile NAME`), which applies SOURCE's `resolved-config.yaml` as installed, and a file that snapshot lists is no longer accessible. The configuration has moved on since SOURCE last ran. Re-run SOURCE (`--profile SOURCE`), whose run also refreshes every profile linking content from it, or run this profile with the configuration (`CONFIG --command-names NAME`), which refreshes SOURCE first. See [Linked Profiles](#linked-profiles).

### CLAUDE_CONFIG_DIR is set for a configuration without command-names

A configuration without `command-names` writes its artifacts to `~/.claude` and its global configuration to `~/.claude.json`, while the Claude CLI resolves `CLAUDE_CONFIG_DIR` ahead of the home directory, so `claude mcp add` and the global-config writes would land under the directory that variable names. The setup refuses the run with exit code 1 instead of splitting it across two directories, and reports the same block under `--dry-run`. Clear the variable (`unset CLAUDE_CONFIG_DIR` in bash, `Remove-Item Env:CLAUDE_CONFIG_DIR` in PowerShell) and run the setup again, run it from a terminal that is not inside an isolated profile session, or -- when a configuration persists the variable through `os-env-variables` or `user-settings.env` -- remove it there and open a new terminal. A configuration with `command-names` is not refused: it reports that it replaces the inherited value with its own profile directory. See [Running Setup From Inside An Isolated Profile Session](#running-setup-from-inside-an-isolated-profile-session).

### user-settings.effortLevel 'xhigh'/'max' requires a matching model

The `xhigh` and `max` effort levels require `user-settings.model` to be set to a supporting variant: `xhigh` requires an Opus or Fable model (the model name must contain `opus` or `fable`, case-insensitive) or the exact alias `best`; `max` additionally accepts a Sonnet model. The validation errors read `user-settings.effortLevel '{level}' requires user-settings.model to be specified. This effort level is only available for {families}.` (when `model` is missing) and `user-settings.effortLevel '{level}' is only available for {families}, but model is set to '{model}'. Use 'low', 'medium', or 'high' for other models.` (when the model is outside the required families), where `{families}` is "Opus and Fable models" for `xhigh` and "Opus, Sonnet, and Fable models" for `max`:

```yaml
user-settings:
  model: "claude-fable-5"   # or "opus", "fable", "best"; "sonnet" also works for max
  effortLevel: "max"        # or "xhigh"
```

### Component selector matches no item

Every `includes` selector must resolve to an item that exists in the same configuration, using the section's identity from the [Selector Identities](#selector-identities) table. The most common causes are a renamed item whose selector was not updated, a `files-to-download` selector that does not match the entry's `dest`, and a `hooks` selector naming an event without an `id`. The error message names the component, the section, and the unmatched selector.

### --without ignored for a required component

Hard `requires` edges win over `--without`: when a selected component requires the one you excluded, the setup re-adds it, prints a warning naming the requester, and marks it `[auto: required by '...']` in the summary. To drop it, also drop every selected component that requires it.

### Component picker does not appear

The interactive picker runs only when the configuration defines `components`, no selector flag or its environment variable was given (`--select`/`--with`/`--without`, `CLAUDE_CODE_TOOLBOX_SELECT`/`_WITH`/`_WITHOUT`), neither `--yes` nor `--dry-run` is set, and an interactive terminal (or `/dev/tty`) is available. Piped invocations without a terminal silently use the author defaults; use `--select` to choose components in that mode.

### Numbered picker instead of the checkbox

When the `questionary` library is not installed (for example, when running the standalone script without `uv`) or the console cannot render the interactive checkbox (for example, older mintty terminals on Windows), the setup falls back to a numbered toggle prompt with the same semantics. Enter a number to toggle a component, `a` to select all, `n` to select none, and press Enter to confirm. Ctrl-C cancels the setup without installing anything, exactly as in the checkbox picker.

### Invalid platform keys in dependencies

Use `macos` as the platform key:

```yaml
dependencies:
  macos:  # Correct
    - "brew install wget"
```

### npm in the global prefix runs instead of the bundled npm

`npm install -g npm@<version>` installs a separate npm into the npm global prefix: `%APPDATA%\npm\node_modules\npm` with `npm` and `npx` shims beside it on Windows, `<prefix>/lib/node_modules/npm` with `<prefix>/bin/npm` on Linux and macOS. On Windows the `npm.cmd` shim of Node.js runs that copy whenever it exists; on Linux and macOS it runs when `<prefix>/bin` comes before the Node.js bin directory on PATH. Each later Node.js upgrade installs a newer bundled npm that never runs, and a dependency command that relies on a newer npm option fails or prints warnings such as `npm warn Unknown cli config "--allow-scripts"`.

Step 5 checks for this on every run. It runs `npm --version` and compares the result with the `package.json` version of the npm bundled with the Node.js on PATH (`node_modules\npm` beside `node.exe` on Windows, `lib/node_modules/npm` beside the `bin` directory elsewhere). When npm reports an older version, it runs `npm config get prefix` to confirm that the global-prefix copy holds that version, then prints:

```text
  WARN: npm 11.8.0 in the npm global prefix runs instead of the npm 11.17.0 bundled with Node.js
  WARN:   Global prefix copy: C:\Users\me\AppData\Roaming\npm\node_modules\npm
  WARN:   Bundled copy: C:\Program Files\nodejs\node_modules\npm
  WARN:   To run the bundled copy, remove the global prefix copy: npm uninstall -g npm
  WARN:   Or update the global prefix copy to the bundled version: npm install -g npm@11.17.0
  INFO: Setup leaves both copies unchanged
```

The completion summary repeats the warning, and so does the error block of a run that completes with errors. Setup changes neither copy, so run one of the two commands yourself. After `npm uninstall -g npm`, npm runs the copy each Node.js upgrade brings; an updated prefix copy falls behind again at the next upgrade.

Setup prints no warning when npm runs the bundled copy or a copy at least as new, and none when it cannot determine a version: no Node.js or bundled npm, an unreadable `package.json`, npm missing or failing, or a probe that runs longer than 30 seconds. The check never changes the outcome of the run. Its npm probes run with `NPM_CONFIG_UPDATE_NOTIFIER=false` and `NPM_CONFIG_LOGS_MAX=0`, so they query no registry and write no debug log.

### SKILL.md is required in the files list

Every skill must include `SKILL.md` in its `files` list:

```yaml
skills:
  - name: "my-skill"
    base: "skills/"
    files:
      - "SKILL.md"       # Required
      - "other-file.md"
```

### hooks.events command not found in hooks.files

A shell-form command hook (one without `args`) names a `command` that `hooks.files` does not list. For a hook script, list it in `hooks.files` and match the filename exactly. For a program installed on the machine, declare `args` so the hook runs it in exec form, with `args: []` when the program takes no arguments (see [Programs on PATH](#programs-on-path)).

When `The selected components leave hook references dangling` follows the error, the event names a `hooks.files` script that a deselected component provides, in shell form or in exec form. Select that component, or claim the event and its file together in the [components](#components) registry.

### hooks.events config is set beside a program command

A command hook that runs a program also declares `config`. The toolbox passes a config file only to a `hooks.files` script, so remove `config` and give the program its options in `args`.

### hooks.events command is declared in hooks.helpers

A `command`, `config`, or `status-line` reference names an entry from `hooks.helpers`. Helpers are imported by hook scripts, not launched by Claude Code; move the entry to `hooks.files` if it really is a hook script or a config file.

### hooks.helpers duplicates hooks.files entries

Both lists install into the same hooks directory, so a filename can appear in only one of them. Keep the entry in `hooks.files` when something references it, and in `hooks.helpers` when the hook scripts import it.

### Key 'hooks' is not allowed in user-settings

The `hooks` and `statusLine` keys are profile-specific and must be configured at the root level of the YAML configuration, not inside `user-settings`.

### Debug mode

Enable verbose logging to diagnose issues:

```bash
export CLAUDE_CODE_TOOLBOX_DEBUG=1
```

### Permission errors on Linux/macOS

The setup refuses to run as root by default. For Docker or CI environments where root execution is necessary:

```bash
export CLAUDE_CODE_TOOLBOX_ALLOW_ROOT=1
```

### Non-interactive mode

For automated environments where no interactive prompt is available:

**Environment variable (all platforms, works in piped mode):**

```bash
export CLAUDE_CODE_TOOLBOX_CONFIRM_INSTALL=1
```

**CLI flag (direct invocation or CLI; piped on Linux/macOS via `bash -s -- <config> <flag>`):**

```bash
./setup-environment.sh python --yes
```

**Windows PowerShell (piped via iex):**

```powershell
$env:CLAUDE_CODE_TOOLBOX_CONFIRM_INSTALL='1'; $env:CLAUDE_CODE_TOOLBOX_ENV_CONFIG='python'; iex (irm 'https://raw.githubusercontent.com/alex-feel/claude-code-toolbox/main/scripts/windows/setup-environment.ps1')
```

**Linux/macOS (piped via curl):**

```bash
export CLAUDE_CODE_TOOLBOX_CONFIRM_INSTALL=1
export CLAUDE_CODE_TOOLBOX_ENV_CONFIG=python
curl -fsSL https://raw.githubusercontent.com/alex-feel/claude-code-toolbox/main/scripts/linux/setup-environment.sh | bash
```

Alternatively, on Linux/macOS you can pass flags through `bash -s --`:

```bash
curl -fsSL https://raw.githubusercontent.com/alex-feel/claude-code-toolbox/main/scripts/linux/setup-environment.sh | bash -s -- <config> --yes
```

### Dry-run mode

To preview the installation plan without making any changes:

**Environment variable (all platforms, works in piped mode):**

```bash
export CLAUDE_CODE_TOOLBOX_DRY_RUN=1
```

**CLI flag (direct invocation or CLI; piped on Linux/macOS via `bash -s -- <config> <flag>`):**

```bash
./setup-environment.sh python --dry-run
```

**Windows PowerShell (piped via iex):**

```powershell
$env:CLAUDE_CODE_TOOLBOX_DRY_RUN='1'; $env:CLAUDE_CODE_TOOLBOX_ENV_CONFIG='python'; iex (irm 'https://raw.githubusercontent.com/alex-feel/claude-code-toolbox/main/scripts/windows/setup-environment.ps1')
```

On Windows, a dry run never requests administrator elevation, so no UAC prompt opens. When the real run would request it, the dry run prints `Dry run: administrator elevation is not requested.` with the same reasons the elevation banner lists (installing Claude Code, or Git for Windows for a profile that runs its own release, the upgrade of the machine-wide Node.js installation, `winget ... --scope machine` dependencies, global `npm` dependencies), then shows the installation plan and exits 0.

### Skip Claude Code installation

To skip the Claude Code installation step (useful when Claude Code is already installed):

**Environment variable (all platforms, works in piped mode):**

```bash
export CLAUDE_CODE_TOOLBOX_SKIP_INSTALL=1
```

**CLI flag (direct invocation or CLI; piped on Linux/macOS via `bash -s -- <config> <flag>`):**

```bash
./setup-environment.sh python --skip-install
```

### Skip admin elevation (Windows)

From a terminal without administrator rights, a real run on Windows requests elevation through a UAC prompt when it installs Claude Code (unless `--skip-install` is set; a profile with [`claude-code-binary: profile`](#claude-code-binary) installs its release into its own `bin` directory and requests elevation for it only when Git for Windows is missing), upgrades the machine-wide Node.js installation of the official installer (see [`install-nodejs`](#install-nodejs)), or runs a `winget ... --scope machine` or `npm install -g` dependency. It prints the reasons, then continues in a new elevated window; a run there that completes or fails, a validation error included, ends with a success or errors banner and waits for Enter so its output stays on screen, while a declined confirmation closes the window at once; if elevation is denied, the run exits 1. A dry run never requests elevation (see [Dry-run mode](#dry-run-mode)).

With `--no-admin`, no step of the run requests elevation: the setup installs Claude Code and runs the `winget ... --scope machine` and `npm install -g` dependencies without administrator rights. An operation that needs those rights fails and the run exits 1: a failed Claude Code installation stops the setup, and a failed dependency appears in the error summary at the end of the run. The setup skips the upgrade of the machine-wide Node.js installation instead and warns with the command to run from an elevated terminal; the skip leaves the exit status unchanged.

To prevent the setup from requesting Windows admin elevation:

**Environment variable (all platforms, works in piped mode):**

```bash
export CLAUDE_CODE_TOOLBOX_NO_ADMIN=1
```

**CLI flag (direct invocation or CLI; piped on Linux/macOS via `bash -s -- <config> <flag>`):**

```bash
./setup-environment.sh python --no-admin
```

## Security Considerations

### Trust Levels

Configuration sources have different trust levels:

- **Repository configs** (from [claude-code-artifacts-public](https://github.com/alex-feel/claude-code-artifacts-public)) -- Community-reviewed configurations
- **Local files** -- Under your direct control. May contain API keys and other sensitive data.
- **Remote URLs** -- The setup displays a warning when loading from remote URLs. Always verify the source before proceeding.

### Sensitive Path Detection

Destinations in `files-to-download` are checked against sensitive path prefixes (for example, `~/.ssh/`, `~/.bashrc`). Sensitive paths are flagged with `[!]` in the installation summary so you can review them before confirming.

### Token Handling

Never commit authentication tokens to repositories. Use environment variables (`GITHUB_TOKEN`, `GITLAB_TOKEN`, `REPO_TOKEN`) or the stored login of the host's CLI (`gh auth login`, `glab auth login`) instead. The setup reads a CLI's token for the request it makes and never prints, logs or stores it; a scheduled update run reaches a private configuration through these same sources (see [Auth Precedence](#auth-precedence)).

### Protected Configuration Keys

The `global-config` key blocks non-null `oauthAccount` values to prevent OAuth credentials from appearing in YAML configuration files. Setting `oauthAccount: null` is allowed to support clearing authentication state (useful for account switching and auth recovery).

### Installation Confirmation

By default, the setup requires explicit confirmation before installing. Use `--dry-run` to preview the installation plan without making changes or requesting administrator elevation. Unknown configuration keys are flagged with `[?]` in the installation summary to help you identify potential typos or unsupported keys.
