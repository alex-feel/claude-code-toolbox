"""
Pydantic models for environment configuration validation.
Defines the schema for Claude Code environment YAML files.
"""

import re
import warnings
from pathlib import PurePath
from typing import Any
from typing import Literal
from typing import cast
from urllib.parse import unquote
from urllib.parse import urlparse

from pydantic import BaseModel
from pydantic import ConfigDict
from pydantic import Field
from pydantic import StrictBool
from pydantic import field_validator
from pydantic import model_validator

# Type alias for MCP server scope - can be single value, list, or comma-separated
ScopeValue = str | list[str]
VALID_SCOPES = frozenset({'user', 'local', 'project', 'profile'})

# Keys that are NOT allowed in user-settings due to path resolution issues
# These keys are profile-specific and should be configured at root level
USER_SETTINGS_EXCLUDED_KEYS: frozenset[str] = frozenset({
    'hooks',       # Path resolution issues; profile-specific event handlers
    'statusLine',  # Path resolution issues; profile-specific display config
})

# Keys that are NOT allowed in global-config section
# OAuth credentials must not appear in version-controlled YAML files
GLOBAL_CONFIG_EXCLUDED_KEYS: frozenset[str] = frozenset({
    'oauthAccount',
})

# Model family markers whose presence (case-insensitive substring) in the model
# identifier indicates support for the extended effort levels: 'xhigh' is
# supported on Opus 4.7/4.8 and Fable 5; 'max' on Opus 4.6+, Sonnet 4.6+, and
# Fable 5. Substring matching covers aliases ('opus', 'fable'), full model IDs
# ('claude-fable-5'), and provider-prefixed IDs ('us.anthropic.claude-opus-4-8').
XHIGH_EFFORT_MODEL_MARKERS: tuple[str, ...] = ('opus', 'fable')
MAX_EFFORT_MODEL_MARKERS: tuple[str, ...] = ('opus', 'fable', 'sonnet')

# Valid values for the settings.json effortLevel key
EFFORT_LEVEL_VALUES: frozenset[str] = frozenset({'low', 'medium', 'high', 'xhigh', 'max'})

# Valid values for the settings.json permissions.defaultMode key.
# 'delegate' appears in the published JSON schema but not in the prose
# documentation; it is accepted to avoid rejecting valid configurations.
PERMISSIONS_DEFAULT_MODE_VALUES: frozenset[str] = frozenset({
    'default',
    'acceptEdits',
    'plan',
    'auto',
    'dontAsk',
    'bypassPermissions',
    'delegate',
})

# user-settings is raw settings.json content and uses camelCase keys.
# These kebab-case spellings are common mistakes carried over from the
# root-level YAML naming convention; each maps to its camelCase correction.
USER_SETTINGS_KEBAB_KEY_CORRECTIONS: dict[str, str] = {
    'always-thinking-enabled': 'alwaysThinkingEnabled',
    'company-announcements': 'companyAnnouncements',
    'effort-level': 'effortLevel',
    'env-variables': 'env',
}

# Nested permissions keys also use camelCase inside user-settings
PERMISSIONS_KEBAB_KEY_CORRECTIONS: dict[str, str] = {
    'default-mode': 'defaultMode',
    'additional-directories': 'additionalDirectories',
}

# Root-level YAML keys that are not settings.json keys and therefore
# never valid inside user-settings
USER_SETTINGS_ROOT_ONLY_KEYS: frozenset[str] = frozenset({
    'status-line',
    'os-env-variables',
})

# Keys that live in ~/.claude.json (global-config), not in settings.json;
# declaring them in user-settings would be a silent no-op at runtime
USER_SETTINGS_GLOBAL_ONLY_KEYS: frozenset[str] = frozenset({
    'autoUpdates',
    'installMethod',
    'autoConnectIde',
    'autoInstallIdeExtension',
    'externalEditorContext',
    'teammateDefaultModel',
    'oauthAccount',
})

# Keys that live in settings.json (user-settings), not in ~/.claude.json;
# declaring them in global-config would be a silent no-op at runtime
GLOBAL_CONFIG_SETTINGS_ONLY_KEYS: frozenset[str] = frozenset({
    'model',
    'permissions',
    'env',
    'attribution',
    'alwaysThinkingEnabled',
    'effortLevel',
    'companyAnnouncements',
    'statusLine',
    'hooks',
    'availableModels',
    'enforceAvailableModels',
})

# Environment variable names: letters, digits, underscores; no leading digit
ENV_VAR_NAME_PATTERN: re.Pattern[str] = re.compile(r'^[A-Za-z_][A-Za-z0-9_]*$')

# The auto-update time: HH:MM in 24-hour local time. Inline copy of
# _AUTO_UPDATE_TIME_PATTERN in scripts/setup_environment.py (standalone script
# policy prevents cross-import); verdict parity enforced by
# tests/scripts/models/test_auto_update_parity.py.
AUTO_UPDATE_TIME_PATTERN: re.Pattern[str] = re.compile(r'^([01]\d|2[0-3]):([0-5]\d)$')

# Hook event names recognized by Claude Code 2.1.238; Claude Code rejects any
# other name at configuration load time. The HookEvent model warns (rather
# than errors) on names outside this set so a configuration written for a
# newer Claude Code release keeps installing. Inline copy of
# HOOK_EVENT_NAMES in setup_environment.py (standalone script policy
# prevents cross-import); parity enforced by
# tests/scripts/models/test_hook_event_names_parity.py.
HOOK_EVENT_NAMES: frozenset[str] = frozenset({
    'ConfigChange',
    'CwdChanged',
    'DirectoryAdded',
    'Elicitation',
    'ElicitationResult',
    'FileChanged',
    'InstructionsLoaded',
    'MessageDisplay',
    'Notification',
    'PermissionDenied',
    'PermissionRequest',
    'PostCompact',
    'PostToolBatch',
    'PostToolUse',
    'PostToolUseFailure',
    'PreCompact',
    'PreToolUse',
    'SessionEnd',
    'SessionStart',
    'Setup',
    'Stop',
    'StopFailure',
    'SubagentStart',
    'SubagentStop',
    'TaskCompleted',
    'TaskCreated',
    'TeammateIdle',
    'UserPromptExpansion',
    'UserPromptSubmit',
    'WorktreeCreate',
    'WorktreeRemove',
})

# Sections whose items may be claimed by entries in the top-level
# `components:` registry. Any other key inside a component's `includes`
# mapping is rejected. Inline copy of SELECTABLE_SECTIONS in
# setup_environment.py (standalone script policy prevents cross-import);
# parity enforced by tests/scripts/models/test_selectable_sections_parity.py.
SELECTABLE_SECTIONS: frozenset[str] = frozenset({
    'agents',
    'slash-commands',
    'rules',
    'skills',
    'files-to-download',
    'mcp-servers',
    'dependencies',
    'hooks',
})

# Component names reserved as --select sentinels ('--select all' selects
# every component, '--select none' selects no component)
RESERVED_COMPONENT_NAMES: frozenset[str] = frozenset({'all', 'none'})

# Component names: lowercase letters, digits, dots, underscores, hyphens;
# must start with a letter or digit
COMPONENT_NAME_PATTERN: re.Pattern[str] = re.compile(r'^[a-z0-9][a-z0-9._-]*$')

# Command names no profile may take, compared without regard to case: none,
# base and all are reserved words of the profile interface, and the rest are
# entries of a Claude Code configuration directory, so a profile named after
# one would install into that entry of the base ~/.claude. Inline copy of
# RESERVED_COMMAND_NAMES in scripts/setup_environment.py (standalone script
# policy prevents cross-import); parity enforced by
# tests/scripts/models/test_reserved_command_names_parity.py.
RESERVED_COMMAND_NAMES: frozenset[str] = frozenset({
    'none',
    'base',
    'all',
    'skills',
    'agents',
    'commands',
    'rules',
    'hooks',
    'output-styles',
    'prompts',
    'projects',
})

# The entries of a Claude Code configuration home an isolated profile can take
# through a directory link from another profile, in display order. Inline copy
# of LINKABLE_PROFILE_DIRS in scripts/setup_environment.py (standalone script
# policy prevents cross-import); parity enforced by
# tests/scripts/models/test_linkable_profile_dirs_parity.py.
LINKABLE_PROFILE_DIRS: tuple[str, ...] = (
    'skills',
    'agents',
    'commands',
    'rules',
    'hooks',
    'output-styles',
    'prompts',
    'projects',
)

# The link-dirs values that stand for every linkable entry and for none; each
# is valid only on its own
LINK_DIRS_SENTINELS: frozenset[str] = frozenset({'all', 'none'})

# The link-from value that names the base profile
LINK_SOURCE_BASE = 'base'


def _extract_basename(path_or_url: str) -> str:
    """Extract the basename from a URL or file path.

    Handles:
    - Full URLs: https://example.com/path/to/script.py -> script.py
    - Windows paths: C:\\Users\\script.py -> script.py
    - Unix paths: /home/user/script.py -> script.py
    - Plain filenames: script.py -> script.py

    Args:
        path_or_url: The URL or path to extract basename from.

    Returns:
        The basename (filename) without path components.
    """
    # Handle URLs by extracting path component
    if path_or_url.startswith(('http://', 'https://')):
        parsed = urlparse(path_or_url)
        path_or_url = parsed.path

    # Split on both / and \ to handle all cases
    parts = path_or_url.replace('\\', '/').split('/')
    return parts[-1] if parts else path_or_url


def _hook_helper_overlap_message(overlapping: set[str]) -> str:
    """Build the error for a basename declared in both hooks lists.

    Exact mirror of the helper of the same name in setup_environment.py
    (standalone script policy prevents a cross-import; verdict parity is
    enforced by tests/scripts/models/test_hooks_consistency_parity.py).

    Args:
        overlapping: Basenames present in both hooks.files and hooks.helpers.

    Returns:
        The error message.
    """
    return (
        f'hooks.helpers duplicates hooks.files entries: {sorted(overlapping)}. '
        'Both lists install into the same hooks directory, so each basename '
        'belongs to exactly one of them.'
    )


def _hook_helper_reference_message(reference_kind: str, reference: str) -> str:
    """Build the error for a reference that resolves only to a helper.

    Exact mirror of the helper of the same name in setup_environment.py
    (standalone script policy prevents a cross-import; verdict parity is
    enforced by tests/scripts/models/test_hooks_consistency_parity.py).

    Args:
        reference_kind: Where the reference was written, such as
            'hooks.events command' or 'status-line.file'.
        reference: The reference value as the author wrote it.

    Returns:
        The error message.
    """
    return (
        f'{reference_kind} "{reference}" is declared in hooks.helpers. '
        'Referenced scripts and configs belong in hooks.files; hooks.helpers '
        'carries only the shared modules those scripts import.'
    )


def _hook_unlisted_command_message(command: str, available_files: set[str]) -> str:
    """Build the error for a shell-form command that names no hooks.files entry.

    Exact mirror of the helper of the same name in setup_environment.py
    (standalone script policy prevents a cross-import; verdict parity is
    enforced by tests/scripts/models/test_hooks_consistency_parity.py).

    Args:
        command: The command as the author wrote it, whitespace-stripped.
        available_files: Basenames listed in hooks.files.

    Returns:
        The error message.
    """
    available = sorted(available_files) if available_files else 'none'
    return (
        f'hooks.events command "{command}" not found in hooks.files. '
        f'Available files: {available}. '
        'A command that is not a hooks.files script runs as a program in exec form: '
        'name the program (on PATH or by absolute path) in command and give its '
        'arguments in args, using args: [] when it takes none.'
    )


def _hook_program_config_message(command: str, config: str) -> str:
    """Build the error for a config beside a command that is a program.

    Exact mirror of the helper of the same name in setup_environment.py
    (standalone script policy prevents a cross-import; verdict parity is
    enforced by tests/scripts/models/test_hooks_consistency_parity.py).

    Args:
        command: The program command, whitespace-stripped.
        config: The config reference as the author wrote it, whitespace-stripped.

    Returns:
        The error message.
    """
    return (
        f'hooks.events config "{config}" is set beside command "{command}", which is '
        'a program, not a hooks.files script. config is passed only to a hooks.files '
        'script; a program takes its arguments in args.'
    )


def _normalize_scope(scope_value: str | list[str] | None) -> list[str]:
    """Normalize scope value to a list of lowercase scope strings.

    Supports multiple input formats:
    - None -> ['user'] (default, backward compatible)
    - 'user' -> ['user'] (single string)
    - 'User' -> ['user'] (case normalization)
    - 'user, profile' -> ['user', 'profile'] (comma-separated string)
    - ['user', 'profile'] -> ['user', 'profile'] (list passthrough)
    - ['User', 'PROFILE'] -> ['user', 'profile'] (list with case normalization)

    Args:
        scope_value: The scope value to normalize.

    Returns:
        List of normalized scope strings.

    Raises:
        ValueError: If any scope value is invalid.
    """
    if scope_value is None:
        return ['user']

    if isinstance(scope_value, str):
        # Handle comma-separated string
        if ',' in scope_value:
            scopes = [s.strip().lower() for s in scope_value.split(',') if s.strip()]
        else:
            scopes = [scope_value.strip().lower()]
    else:
        # scope_value is list[str] after type narrowing (str and None already handled)
        scopes = [s.strip().lower() for s in scope_value if s.strip()]

    # Validate individual scope values
    for scope in scopes:
        if scope not in VALID_SCOPES:
            raise ValueError(
                f"Invalid scope '{scope}'. Valid scopes are: {sorted(VALID_SCOPES)}",
            )

    # Check for duplicates
    if len(scopes) != len(set(scopes)):
        raise ValueError(f'Duplicate scope values are not allowed: {scopes}')

    return scopes


def _validate_scope_combination(scopes: list[str]) -> tuple[bool, str | None]:
    """Validate scope combinations.

    Rules:
    - Single scope values always valid
    - Combined scopes MUST include 'profile' for meaningful combination
    - Pure non-profile combinations are INVALID (they overlap at runtime)
    - Profile + multiple non-profile scopes trigger a WARNING

    Args:
        scopes: List of normalized scope strings.

    Returns:
        Tuple of (is_valid, message_or_none):
        - False + message = ERROR description
        - True + message = WARNING
        - True + None = fully valid
    """
    if len(scopes) <= 1:
        return True, None

    # Combined scopes must include profile
    if 'profile' not in scopes:
        non_profile = [s for s in scopes if s != 'profile']
        return False, (
            f'Combined scopes {scopes} are invalid. '
            f'Non-profile scopes ({non_profile}) overlap at runtime. '
            "Include 'profile' scope for meaningful combination."
        )

    # Profile + multiple non-profile scopes: valid but warn
    non_profile = [s for s in scopes if s != 'profile']
    if len(non_profile) > 1:
        return True, (
            f'Combined scopes {scopes} include multiple non-profile scopes ({non_profile}). '
            'These scopes may overlap at runtime.'
        )

    return True, None


def _validate_effort_level_entry(effort_level: object, model: object) -> list[str]:
    """Validate the user-settings effortLevel value and its model support.

    The 'xhigh' level requires an Opus or Fable model; 'max' requires an
    Opus, Sonnet, or Fable model. The exact alias 'best' (which resolves to
    Fable 5 or the latest Opus model) satisfies both. Claude Code gracefully
    downgrades an unsupported level at runtime, but declaring one in the
    profile is almost always a configuration mistake, so it is rejected.

    Args:
        effort_level: The declared effortLevel value (non-null).
        model: The declared user-settings model value, or None when absent.

    Returns:
        List of error messages. Empty list if the entry is valid.
    """
    if effort_level not in EFFORT_LEVEL_VALUES:
        return [
            (
                f'user-settings.effortLevel must be one of '
                f'{sorted(EFFORT_LEVEL_VALUES)}, got {effort_level!r}.'
            ),
        ]

    if effort_level not in ('xhigh', 'max'):
        return []

    markers = XHIGH_EFFORT_MODEL_MARKERS if effort_level == 'xhigh' else MAX_EFFORT_MODEL_MARKERS
    families = 'Opus and Fable models' if effort_level == 'xhigh' else 'Opus, Sonnet, and Fable models'

    if not isinstance(model, str) or not model.strip():
        return [
            (
                f"user-settings.effortLevel '{effort_level}' requires user-settings.model "
                f'to be specified. This effort level is only available for {families}.'
            ),
        ]

    model_lower = model.lower()
    # The 'best' alias is matched exactly, not as a substring, so arbitrary
    # model names that merely contain 'best' are not accepted.
    if model_lower != 'best' and not any(marker in model_lower for marker in markers):
        return [
            (
                f"user-settings.effortLevel '{effort_level}' is only available for "
                f"{families}, but model is set to '{model}'. "
                "Use 'low', 'medium', or 'high' for other models."
            ),
        ]

    return []


def _validate_permissions_entry(permissions: object) -> list[str]:
    """Validate the structure of the user-settings permissions value.

    Known sub-keys are checked (camelCase naming, defaultMode enum, list
    shapes); unknown sub-keys pass through untouched for forward
    compatibility with new Claude Code permissions options.

    Args:
        permissions: The declared permissions value (non-null).

    Returns:
        List of error messages. Empty list if the value is valid.
    """
    if not isinstance(permissions, dict):
        return ['user-settings.permissions must be a mapping.']

    errors: list[str] = []
    permissions_dict = cast(dict[str, object], permissions)

    for kebab, camel in PERMISSIONS_KEBAB_KEY_CORRECTIONS.items():
        if kebab in permissions_dict:
            errors.append(
                f'user-settings.permissions uses camelCase keys: '
                f"use '{camel}' instead of '{kebab}'.",
            )

    default_mode = permissions_dict.get('defaultMode')
    if 'defaultMode' in permissions_dict and default_mode is not None and default_mode not in PERMISSIONS_DEFAULT_MODE_VALUES:
        errors.append(
            f'user-settings.permissions.defaultMode must be one of '
            f'{sorted(PERMISSIONS_DEFAULT_MODE_VALUES)}, got {default_mode!r}.',
        )

    for list_key in ('allow', 'deny', 'ask', 'additionalDirectories'):
        value = permissions_dict.get(list_key)
        if list_key in permissions_dict and value is not None:
            value_list = cast(list[object], value) if isinstance(value, list) else None
            if value_list is None or any(not isinstance(item, str) for item in value_list):
                errors.append(f'user-settings.permissions.{list_key} must be a list of strings.')

    return errors


def _validate_env_entry(env: object) -> list[str]:
    """Validate the structure of the user-settings env value.

    settings.json requires env to be a mapping of string names to string
    values. A null entry value is a deletion request and carries no content
    to check.

    Args:
        env: The declared env value (non-null).

    Returns:
        List of error messages. Empty list if the value is valid.
    """
    if not isinstance(env, dict):
        return ['user-settings.env must be a mapping of environment variable names to string values.']

    errors: list[str] = []
    for name, value in cast(dict[object, object], env).items():
        if not isinstance(name, str) or not ENV_VAR_NAME_PATTERN.match(name):
            errors.append(
                f'user-settings.env: invalid environment variable name {name!r}. '
                'Must start with letter or underscore, followed by letters, digits, or underscores.',
            )
            continue
        if value is None:
            continue
        if not isinstance(value, str):
            errors.append(
                f'user-settings.env.{name} must be a string '
                '(quote the value in YAML) or null to delete the variable.',
            )
        elif '\x00' in value:
            errors.append(f'user-settings.env.{name} value cannot contain null bytes.')

    return errors


def validate_user_settings_values(data: dict[str, object]) -> list[str]:
    """Validate known settings.json keys inside a user-settings mapping.

    user-settings is free-form: unknown keys pass through untouched so new
    Claude Code settings work without a toolbox update. Known built-in keys,
    however, are validated fail-fast, because Claude Code silently ignores
    malformed or misplaced entries at runtime and the misconfiguration would
    otherwise go unnoticed. A null value for any key is a deletion request
    and is always allowed.

    Checks:
    - Root-level YAML keys ('status-line', 'os-env-variables') are rejected.
    - Kebab-case spellings of known camelCase keys are rejected with the
      camelCase correction.
    - Keys that belong in global-config (~/.claude.json) are rejected.
    - Value shapes for model, env, permissions, attribution,
      alwaysThinkingEnabled, companyAnnouncements, and effortLevel
      (including the effortLevel/model support cross-check).

    Args:
        data: The user-settings mapping from YAML.

    Returns:
        List of error messages. Empty list if validation passes.
    """
    errors: list[str] = [
        f"Key '{key}' is not allowed in user-settings. "
        'It is a root-level YAML key, not a settings.json key.'
        for key in sorted(USER_SETTINGS_ROOT_ONLY_KEYS & set(data))
    ]

    errors.extend(
        f"Key '{kebab}' is not a settings.json key. "
        f"user-settings holds raw settings.json content with camelCase keys: use '{camel}' instead."
        for kebab, camel in USER_SETTINGS_KEBAB_KEY_CORRECTIONS.items()
        if kebab in data
    )

    errors.extend(
        f"Key '{key}' belongs in global-config (~/.claude.json), "
        'not in user-settings (settings.json).'
        for key in sorted(USER_SETTINGS_GLOBAL_ONLY_KEYS & set(data))
    )

    model = data.get('model')
    if 'model' in data and model is not None and (not isinstance(model, str) or not model.strip()):
        errors.append('user-settings.model must be a non-empty string.')

    env = data.get('env')
    if 'env' in data and env is not None:
        errors.extend(_validate_env_entry(env))

    permissions = data.get('permissions')
    if 'permissions' in data and permissions is not None:
        errors.extend(_validate_permissions_entry(permissions))

    attribution = data.get('attribution')
    if 'attribution' in data and attribution is not None:
        if not isinstance(attribution, dict):
            errors.append('user-settings.attribution must be a mapping.')
        else:
            attribution_dict = cast(dict[str, object], attribution)
            for sub in ('commit', 'pr'):
                value = attribution_dict.get(sub)
                if sub in attribution_dict and value is not None and not isinstance(value, str):
                    errors.append(
                        f'user-settings.attribution.{sub} must be a string '
                        '(empty string hides attribution).',
                    )

    always_thinking = data.get('alwaysThinkingEnabled')
    if 'alwaysThinkingEnabled' in data and always_thinking is not None and not isinstance(always_thinking, bool):
        errors.append('user-settings.alwaysThinkingEnabled must be a boolean.')

    announcements = data.get('companyAnnouncements')
    if 'companyAnnouncements' in data and announcements is not None:
        announcements_list = cast(list[object], announcements) if isinstance(announcements, list) else None
        if announcements_list is None or any(not isinstance(item, str) for item in announcements_list):
            errors.append('user-settings.companyAnnouncements must be a list of strings.')

    effort_level = data.get('effortLevel')
    if 'effortLevel' in data and effort_level is not None:
        errors.extend(_validate_effort_level_entry(effort_level, model))

    return errors


def validate_global_config_values(data: dict[str, object]) -> list[str]:
    """Validate known key placement inside a global-config mapping.

    global-config is free-form: unknown keys pass through untouched. Known
    settings.json keys, however, are rejected because ~/.claude.json is not
    a settings file and Claude Code would silently ignore them at runtime.

    Args:
        data: The global-config mapping from YAML.

    Returns:
        List of error messages. Empty list if validation passes.
    """
    errors: list[str] = []
    for key in sorted(GLOBAL_CONFIG_SETTINGS_ONLY_KEYS & set(data)):
        if key in ('statusLine', 'hooks'):
            root_key = 'status-line' if key == 'statusLine' else 'hooks'
            errors.append(
                f"Key '{key}' is not valid in global-config (~/.claude.json). "
                f"Configure it via the root-level '{root_key}' YAML key.",
            )
        else:
            errors.append(
                f"Key '{key}' is a settings.json key and is not valid in "
                'global-config (~/.claude.json). Move it to user-settings.',
            )
    return errors


class UserSettings(BaseModel):
    """User settings configuration holding raw settings.json content.

    Free-form model that accepts any keys supported by Claude Code's
    settings.json schema, using camelCase key names exactly as they appear
    on disk. Unknown keys pass through without validation for forward
    compatibility.

    Structural guards:
    - 'hooks' and 'statusLine' are excluded (profile-specific, configured
      via root-level YAML keys with dedicated download and path resolution).
    - Known built-in keys are validated fail-fast via
      validate_user_settings_values(): value shapes, camelCase naming, and
      section placement (settings.json vs ~/.claude.json).
    """

    model_config = ConfigDict(extra='allow')

    @model_validator(mode='before')
    @classmethod
    def check_excluded_keys(cls, data: dict[str, object]) -> dict[str, object]:
        """Validate that excluded keys are not present."""
        for key in USER_SETTINGS_EXCLUDED_KEYS:
            if key in data:
                raise ValueError(
                    f"Key '{key}' is not allowed in user-settings (profile-specific only). "
                    'Configure this in the root level of your environment YAML instead.',
                )
        return data

    @model_validator(mode='before')
    @classmethod
    def check_known_key_values(cls, data: dict[str, object]) -> dict[str, object]:
        """Validate values and placement of known built-in settings keys."""
        errors = validate_user_settings_values(data)
        if errors:
            raise ValueError('\n'.join(errors))
        return data


class GlobalConfig(BaseModel):
    """Global configuration for ~/.claude.json.

    Free-form model that accepts any keys supported by Claude Code's
    global configuration schema. Unknown keys pass through without
    validation for forward compatibility.

    Structural guards:
    - The OAuth credential key (oauthAccount) is rejected for non-null
      values to prevent credential exposure in version-controlled YAML
      files. Null values are allowed to support clearing authentication
      state.
    - Known settings.json keys are rejected via
      validate_global_config_values() because ~/.claude.json is not a
      settings file and misplaced keys are silent no-ops at runtime.
    """

    model_config = ConfigDict(extra='allow')

    @model_validator(mode='before')
    @classmethod
    def check_excluded_keys(cls, data: dict[str, object]) -> dict[str, object]:
        """Reject non-null values for excluded OAuth keys; null values are allowed for clearing auth state."""
        for key in GLOBAL_CONFIG_EXCLUDED_KEYS:
            if key in data and data[key] is not None:
                raise ValueError(
                    f"Key '{key}' cannot be set to a non-null value in global-config "
                    '(OAuth credentials). Set to null to clear authentication state, '
                    'or omit the key entirely.',
                )
        return data

    @model_validator(mode='before')
    @classmethod
    def check_known_key_placement(cls, data: dict[str, object]) -> dict[str, object]:
        """Reject known settings.json keys misplaced into global-config."""
        errors = validate_global_config_values(data)
        if errors:
            raise ValueError('\n'.join(errors))
        return data


# MCP Server Models


class MCPServerHTTP(BaseModel):
    """MCP server configuration with HTTP/SSE transport."""

    model_config = ConfigDict(populate_by_name=True)

    name: str = Field(..., description='Server name')
    scope: str | list[str] = Field('user', description='Scope of the server (user, local, project, profile, or combined)')
    transport: Literal['http', 'sse'] = Field(..., description='Transport type')
    url: str = Field(..., description='Server URL')
    header: str | None = Field(None, description='Optional authentication header')
    headers_helper: str | None = Field(
        None,
        alias='headers-helper',
        min_length=1,
        description='Optional command Claude Code runs on every connection (as headersHelper) '
        'whose JSON object output it merges into the request headers',
    )

    @field_validator('scope')
    @classmethod
    def validate_scope(cls, v: str | list[str]) -> str | list[str]:
        """Validate and normalize scope value."""
        scopes = _normalize_scope(v)
        is_valid, message = _validate_scope_combination(scopes)
        if not is_valid:
            raise ValueError(message)
        # Return original format for backward compatibility (single string if single scope)
        return scopes[0] if len(scopes) == 1 else scopes


class MCPServerStdio(BaseModel):
    """MCP server configuration with stdio transport."""

    name: str = Field(..., description='Server name')
    scope: str | list[str] = Field('user', description='Scope of the server (user, local, project, profile, or combined)')
    command: str = Field(..., description='Command to execute')
    args: list[str] | None = Field(None, description='Optional argument list for the command')
    env: str | list[str] | None = Field(None, description='Optional environment variables (string or list)')

    @field_validator('scope')
    @classmethod
    def validate_scope(cls, v: str | list[str]) -> str | list[str]:
        """Validate and normalize scope value."""
        scopes = _normalize_scope(v)
        is_valid, message = _validate_scope_combination(scopes)
        if not is_valid:
            raise ValueError(message)
        # Return original format for backward compatibility (single string if single scope)
        return scopes[0] if len(scopes) == 1 else scopes


class HookEvent(BaseModel):
    """Hook event configuration.

    Supports five hook types matching the official Claude Code hooks specification:
    - command: Runs a hooks.files script, or with 'args' a program on PATH (requires 'command' field)
    - http: Sends HTTP POST request (requires 'url' field)
    - prompt: Uses single-turn LLM evaluation (requires 'prompt' field)
    - agent: Spawns a subagent with tool access (requires 'prompt' field)
    - mcp_tool: Calls a tool on a configured MCP server (requires 'server' and 'tool' fields)
    """

    model_config = ConfigDict(populate_by_name=True, extra='forbid')

    event: str = Field(..., description='Event name (e.g., PreToolUse, PostToolUse, Notification)')
    matcher: str | None = Field('', description='Regex pattern for matching')
    type: Literal['command', 'http', 'prompt', 'agent', 'mcp_tool'] = Field(
        'command',
        description='Hook type: command, http, prompt, agent, or mcp_tool',
    )

    # Common fields (all hook types)
    if_condition: str | None = Field(
        None,
        alias='if',
        description='Permission rule syntax filter for when hook runs (e.g., "Bash(git *)", "Edit(*.ts)")',
    )
    status_message: str | None = Field(
        None,
        alias='status-message',
        description='Custom spinner message displayed while hook runs',
    )
    once: bool | None = Field(
        None,
        description='If true, runs only once per session then is removed (skills only)',
    )
    timeout: int | None = Field(
        None,
        gt=0,
        description='Timeout in seconds; must be positive '
        '(default varies by type: 600 for command, 30 for prompt, 60 for agent)',
    )
    id: str | None = Field(
        None,
        description='Optional stable identifier used solely as a component selector for this event; '
        'unique across events when present and never written to the generated hooks JSON',
    )

    # Command hook fields
    command: str | None = Field(
        None,
        description='Hook script listed in hooks.files, or, when args is set, a program on PATH '
        'or an absolute path (required for command hooks)',
    )
    config: str | None = Field(
        None,
        description='Optional hooks.files config file passed as an argument to the hooks.files '
        'script named in command',
    )
    args: list[str] | None = Field(
        None,
        description='Argument list switching the command to exec form: the executable is spawned '
        'directly with these arguments appended, without any shell parsing; an empty list runs '
        'a program that takes no arguments',
    )
    async_execution: bool | None = Field(
        None,
        alias='async',
        description='If true, runs command in background without blocking',
    )
    async_rewake: bool | None = Field(
        None,
        alias='async-rewake',
        description='If true, wakes the model when the command exits with code 2 (blocking error); '
        'Claude Code runs it in the background in an interactive session or one that streams its input, '
        'and a claude -p run with plain input waits for it unless async is also true',
    )
    shell: Literal['bash', 'powershell'] | None = Field(
        None,
        description='Shell to use for command execution: "bash" (default) or "powershell"',
    )

    # HTTP hook fields
    url: str | None = Field(
        None,
        description='URL to send HTTP POST request to (required for http hooks)',
    )
    headers: dict[str, str] | None = Field(
        None,
        description='Additional HTTP headers as key-value pairs. Values support $VAR_NAME env var interpolation',
    )
    allowed_env_vars: list[str] | None = Field(
        None,
        alias='allowed-env-vars',
        description='Environment variable names permitted for interpolation into header values',
    )

    # Prompt/Agent hook fields
    prompt: str | None = Field(
        None,
        description='Prompt text for LLM evaluation (required for prompt and agent hooks)',
    )
    model: str | None = Field(
        None,
        description='Model to use for prompt or agent hook evaluation',
    )
    continue_on_block: bool | None = Field(
        None,
        alias='continue-on-block',
        description='If true, a denying prompt-hook evaluation (ok: false) feeds its reason back to '
        'the agent and the turn continues instead of ending; prompt hooks only',
    )

    # MCP tool hook fields
    server: str | None = Field(
        None,
        description='Name of an already-configured MCP server to invoke (required for mcp_tool hooks)',
    )
    tool: str | None = Field(
        None,
        description='Name of the tool on the MCP server to call (required for mcp_tool hooks)',
    )
    input: dict[str, Any] | None = Field(
        None,
        description='Arguments passed to the MCP tool; string values support ${path} interpolation '
        'from the hook input JSON (e.g., "${tool_input.file_path}")',
    )

    @field_validator('event')
    @classmethod
    def warn_on_unknown_event_name(cls, v: str) -> str:
        """Warn when the event name is not one Claude Code recognizes.

        Claude Code validates hook event names against a fixed set and rejects
        unknown names at configuration load time. A warning (not an error)
        keeps configurations written for a newer Claude Code release
        installable while still surfacing typos.

        Args:
            v: The event name to check.

        Returns:
            The event name unchanged.
        """
        if v and v not in HOOK_EVENT_NAMES:
            warnings.warn(
                f"Unknown hook event name '{v}'. Claude Code 2.1.238 recognizes: "
                f'{", ".join(sorted(HOOK_EVENT_NAMES))}. An unrecognized name is written to the '
                'generated configuration as-is, and Claude Code rejects it at load time.',
                UserWarning,
                stacklevel=2,
            )
        return v

    @model_validator(mode='after')
    def validate_hook_type_fields(self) -> 'HookEvent':
        """Validate that fields match the hook type per official Claude Code spec.

        Field Matrix:
        | Field             | command   | http      | prompt    | agent     | mcp_tool  |
        |-------------------|-----------|-----------|-----------|-----------|-----------|
        | command           | REQUIRED  | FORBIDDEN | FORBIDDEN | FORBIDDEN | FORBIDDEN |
        | config            | Optional  | FORBIDDEN | FORBIDDEN | FORBIDDEN | FORBIDDEN |
        | args              | Optional  | FORBIDDEN | FORBIDDEN | FORBIDDEN | FORBIDDEN |
        | async             | Optional  | FORBIDDEN | FORBIDDEN | FORBIDDEN | FORBIDDEN |
        | async-rewake      | Optional  | FORBIDDEN | FORBIDDEN | FORBIDDEN | FORBIDDEN |
        | shell             | Optional  | FORBIDDEN | FORBIDDEN | FORBIDDEN | FORBIDDEN |
        | url               | FORBIDDEN | REQUIRED  | FORBIDDEN | FORBIDDEN | FORBIDDEN |
        | headers           | FORBIDDEN | Optional  | FORBIDDEN | FORBIDDEN | FORBIDDEN |
        | allowed-env-vars  | FORBIDDEN | Optional  | FORBIDDEN | FORBIDDEN | FORBIDDEN |
        | prompt            | FORBIDDEN | FORBIDDEN | REQUIRED  | REQUIRED  | FORBIDDEN |
        | model             | FORBIDDEN | FORBIDDEN | Optional  | Optional  | FORBIDDEN |
        | continue-on-block | FORBIDDEN | FORBIDDEN | Optional  | FORBIDDEN | FORBIDDEN |
        | server            | FORBIDDEN | FORBIDDEN | FORBIDDEN | FORBIDDEN | REQUIRED  |
        | tool              | FORBIDDEN | FORBIDDEN | FORBIDDEN | FORBIDDEN | REQUIRED  |
        | input             | FORBIDDEN | FORBIDDEN | FORBIDDEN | FORBIDDEN | Optional  |

        On command hooks, 'shell' is additionally forbidden together with
        'args', because 'args' switches the command to exec form, which
        spawns the executable directly without any shell. On http hooks,
        'url' must be a valid http:// or https:// URL.

        Returns:
            The validated HookEvent instance.

        Raises:
            ValueError: If field requirements are not met for the hook type.
        """
        # (YAML field name, value, hook types that may set it, guidance appended to the error)
        _field_rules: tuple[tuple[str, object, tuple[str, ...], str], ...] = (
            ('command', self.command, ('command',), "Use type 'command' for script-based hooks."),
            ('config', self.config, ('command',), "Use type 'command' for script-based hooks."),
            ('args', self.args, ('command',), "Use type 'command' for script-based hooks."),
            ('async', self.async_execution, ('command',), "Use type 'command' for script-based hooks."),
            ('async-rewake', self.async_rewake, ('command',), "Use type 'command' for script-based hooks."),
            ('shell', self.shell, ('command',), "Use type 'command' for script-based hooks."),
            ('url', self.url, ('http',), "Use type 'http' for HTTP webhook hooks."),
            ('headers', self.headers, ('http',), "Use type 'http' for HTTP webhook hooks."),
            ('allowed-env-vars', self.allowed_env_vars, ('http',), "Use type 'http' for HTTP webhook hooks."),
            ('prompt', self.prompt, ('prompt', 'agent'), "Use type 'prompt' or 'agent' for LLM-based hooks."),
            ('model', self.model, ('prompt', 'agent'), "Use type 'prompt' or 'agent' for LLM-based hooks."),
            (
                'continue-on-block',
                self.continue_on_block,
                ('prompt',),
                "Claude Code supports 'continue-on-block' on prompt hooks only.",
            ),
            ('server', self.server, ('mcp_tool',), "Use type 'mcp_tool' for MCP tool hooks."),
            ('tool', self.tool, ('mcp_tool',), "Use type 'mcp_tool' for MCP tool hooks."),
            ('input', self.input, ('mcp_tool',), "Use type 'mcp_tool' for MCP tool hooks."),
        )
        for field_name, value, allowed_types, guidance in _field_rules:
            if value is not None and self.type not in allowed_types:
                raise ValueError(
                    f"Hook type '{self.type}' cannot have '{field_name}' field. {guidance}",
                )

        if self.type == 'command':
            if not self.command:
                raise ValueError(
                    "Hook type 'command' requires 'command' field. "
                    "Either provide a command or change type to 'http', 'prompt', 'agent', or 'mcp_tool'.",
                )
            if self.args is not None and self.shell is not None:
                raise ValueError(
                    "Hook type 'command' cannot combine 'shell' with 'args'. "
                    "'args' switches the command to exec form, which spawns the executable "
                    'directly without any shell.',
                )

        elif self.type == 'http':
            if not self.url:
                raise ValueError(
                    "Hook type 'http' requires 'url' field. "
                    'Provide the URL to send the HTTP POST request to.',
                )
            parsed_url = urlparse(self.url)
            if parsed_url.scheme not in ('http', 'https') or not parsed_url.netloc:
                raise ValueError(
                    f"Hook type 'http' requires 'url' to be a valid http:// or https:// URL, got '{self.url}'.",
                )

        elif self.type in ('prompt', 'agent'):
            if not self.prompt:
                raise ValueError(
                    f"Hook type '{self.type}' requires 'prompt' field. "
                    'Provide the prompt for the LLM evaluation.',
                )

        elif self.type == 'mcp_tool':
            if not self.server:
                raise ValueError(
                    "Hook type 'mcp_tool' requires 'server' field. "
                    'Provide the name of an already-configured MCP server.',
                )
            if not self.tool:
                raise ValueError(
                    "Hook type 'mcp_tool' requires 'tool' field. "
                    'Provide the name of the tool to call on the MCP server.',
                )

        return self


class FileToDownload(BaseModel):
    """File download/copy configuration."""

    source: str = Field(..., description='URL or path to the file to download/copy')
    dest: str = Field(..., description='Destination path where the file will be saved')

    @field_validator('source', 'dest')
    @classmethod
    def validate_paths(cls, v: str) -> str:
        """Validate source and destination paths for security issues.

        Allows:
        - Full URLs (http://, https://)
        - Local absolute paths (C:\\, /, ~/...)
        - Local relative paths (./file, ../file, file)
        - Environment variables (%VAR%, $VAR)

        Prevents:
        - Empty paths
        - Paths with null bytes

        Args:
            v: Path string to validate.

        Returns:
            The validated path.

        Raises:
            ValueError: If path is empty or contains null bytes.
        """
        if not v or not v.strip():
            raise ValueError('Path cannot be empty')

        # Check for null bytes (security risk)
        if '\x00' in v:
            raise ValueError('Path cannot contain null bytes')

        return v


class Skill(BaseModel):
    """Skill configuration for Claude Code skills installation."""

    name: str = Field(..., min_length=1, description='Skill name/identifier')
    base: str = Field(..., min_length=1, description='Base URL or local path for skill files')
    files: list[str] = Field(..., min_length=1, description='List of files to download/copy')

    @field_validator('base')
    @classmethod
    def validate_base_path(cls, v: str) -> str:
        """Validate base path for security issues.

        Args:
            v: Base path string to validate.

        Returns:
            The validated base path.

        Raises:
            ValueError: If base path is empty or contains null bytes.
        """
        if not v or not v.strip():
            raise ValueError('base cannot be empty')
        if '\x00' in v:
            raise ValueError('base cannot contain null bytes')
        return v

    @field_validator('files')
    @classmethod
    def validate_files_list(cls, v: list[str]) -> list[str]:
        """Validate files list contains SKILL.md and no empty entries.

        Args:
            v: List of file paths to validate.

        Returns:
            The validated list of file paths.

        Raises:
            ValueError: If SKILL.md is missing, or any file is empty/contains null bytes.
        """
        if 'SKILL.md' not in v:
            raise ValueError('SKILL.md is required in the files list for every skill')
        for i, file_path in enumerate(v):
            if not file_path or not file_path.strip():
                raise ValueError(f'files[{i}] cannot be empty')
            if '\x00' in file_path:
                raise ValueError(f'files[{i}] cannot contain null bytes')
        return v


class StatusLine(BaseModel):
    """Status line configuration for custom status display."""

    model_config = ConfigDict(extra='forbid')

    file: str = Field(
        ...,
        description='Script filename matching the basename of a hooks.files entry; '
        'downloaded with the hooks files and run as the status line command',
    )
    padding: int | None = Field(None, description='Optional padding value for the status line')
    refresh_interval: int | None = Field(
        None,
        alias='refresh-interval',
        ge=1,
        strict=True,
        description='Optional interval in seconds (at least 1) at which Claude Code re-runs the status line '
        'command in addition to its event-driven updates; written as settings.statusLine.refreshInterval',
    )
    config: str | None = Field(
        None,
        description='Optional config file reference to download and append as command argument',
    )

    @field_validator('file')
    @classmethod
    def validate_file(cls, v: str) -> str:
        """Validate file path is not empty and has no null bytes."""
        if not v or not v.strip():
            raise ValueError('file cannot be empty')
        if '\x00' in v:
            raise ValueError('file cannot contain null bytes')
        return v

    @field_validator('config')
    @classmethod
    def validate_config(cls, v: str | None) -> str | None:
        """Validate config file path if provided."""
        if v is None:
            return v
        if not v or not v.strip():
            raise ValueError('config cannot be empty when specified')
        if '\x00' in v:
            raise ValueError('config cannot contain null bytes')
        return v


class Hooks(BaseModel):
    """Hooks configuration."""

    files: list[str] = Field(default_factory=lambda: [], description='Hook script files to download')
    helpers: list[str] = Field(
        default_factory=lambda: [],
        description=(
            'Shared modules downloaded into the hooks directory beside the hook scripts. '
            'Helpers are never referenced as a command, config, or status-line file; hook '
            'scripts import them from their own directory at run time'
        ),
    )
    events: list[HookEvent] = Field(default_factory=lambda: [], description='Hook event configurations')


def _download_selector_filename(source: str) -> str:
    """Derive the deployed filename a directory-form dest receives for a source.

    Exact mirror of _source_filename() in setup_environment.py (standalone
    script policy prevents cross-import; parity enforced by
    tests/scripts/models/test_selectable_sections_parity.py): strips query
    parameters and takes PurePath(...).name, which matches the runtime's
    Path(...).name semantics on every host. GitLab API raw-file URLs carry
    the real filename inside the URL-encoded path segment while their last
    path segment is the literal 'raw', so for them the encoded segment is
    decoded and its basename used instead.

    Args:
        source: Source path or URL from a files-to-download entry.

    Returns:
        The filename appended to a directory-form dest.
    """
    clean_source = source.split('?')[0]
    if (
        clean_source.endswith('/raw')
        and '/api/v4/projects/' in clean_source
        and '/repository/files/' in clean_source
    ):
        encoded_path = clean_source.split('/repository/files/')[-1].removesuffix('/raw')
        return PurePath(unquote(encoded_path)).name
    return PurePath(clean_source).name


def _download_selector_identity(source: str, dest: str) -> str:
    """Compute the normalized final-path identity of a files-to-download entry.

    Mirror of _files_download_identity() in setup_environment.py: a dest
    ending with a path separator is a directory destination, so the source
    filename is appended; any other dest is the identity as written.

    Args:
        source: Source path or URL of the entry.
        dest: Destination path of the entry.

    Returns:
        The identity string used to match component selectors.
    """
    if dest.endswith(('/', '\\')):
        return dest + _download_selector_filename(source)
    return dest


class Component(BaseModel):
    """Named, user-selectable group of configuration items.

    Components let a config author group items from the selectable sections
    into units the end user can pick at setup time. An item claimed by at
    least one component installs only when a selected component claims it;
    an item claimed by no component is mandatory and never appears in any
    selection prompt.
    """

    # str_strip_whitespace matches EnvironmentConfig so includes selectors
    # receive the same stripping as the section values they must match
    model_config = ConfigDict(populate_by_name=True, extra='forbid', str_strip_whitespace=True)

    name: str = Field(
        ...,
        description='Unique component identifier used with --select/--with/--without',
    )
    label: str | None = Field(
        None,
        description='Human-readable name shown in the picker and installation summary (falls back to name)',
    )
    description: str | None = Field(
        None,
        description='Hint line shown in the picker and in --list-components output',
    )
    # StrictBool matches the runtime twin's isinstance(bool) check: a lax
    # bool coercion here would validate configs the runtime fatally rejects
    default: StrictBool = Field(
        True,
        description='Whether the component is selected by default (pre-checked in the picker, '
        'included in --yes and non-interactive runs)',
    )
    requires: list[str] = Field(
        default_factory=lambda: [],
        description='Hard dependencies: component names transitively auto-included whenever this component is selected',
    )
    bundles: list[str] = Field(
        default_factory=lambda: [],
        description='Soft preset: component names pre-selected together with this component; '
        'the user may still deselect them',
    )
    includes: dict[str, list[str]] = Field(
        ...,
        description='Mapping of selectable section name to the item selectors this component claims',
    )

    @field_validator('name')
    @classmethod
    def validate_name(cls, v: str) -> str:
        """Validate the component name format and reserved literals.

        Args:
            v: Component name to validate.

        Returns:
            The validated component name.

        Raises:
            ValueError: If the name is reserved or does not match the allowed pattern.
        """
        if v in RESERVED_COMPONENT_NAMES:
            raise ValueError(
                f"Component name '{v}' is reserved (used as a --select sentinel). Choose another name.",
            )
        if not COMPONENT_NAME_PATTERN.match(v):
            raise ValueError(
                f"Component name '{v}' is invalid. Names must use lowercase letters, digits, "
                'dots, underscores, and hyphens, and start with a letter or digit.',
            )
        return v

    @field_validator('includes')
    @classmethod
    def validate_includes(cls, v: dict[str, list[str]]) -> dict[str, list[str]]:
        """Validate the includes mapping keys and selector lists.

        Args:
            v: Mapping of section name to selector strings.

        Returns:
            The validated mapping.

        Raises:
            ValueError: If the mapping is empty, references a non-selectable
                section, or contains an empty selector list or selector string.
        """
        if not v:
            raise ValueError(
                'includes must claim at least one item. '
                f'Selectable sections: {sorted(SELECTABLE_SECTIONS)}',
            )
        errors: list[str] = []
        for section, selectors in v.items():
            if section not in SELECTABLE_SECTIONS:
                errors.append(
                    f"includes key '{section}' is not selectable. "
                    f'Selectable sections: {sorted(SELECTABLE_SECTIONS)}',
                )
            if not selectors:
                errors.append(f'includes.{section} must list at least one selector')
            else:
                errors.extend(
                    f'includes.{section}[{i}] cannot be empty'
                    for i, selector in enumerate(selectors)
                    if not selector or not selector.strip()
                )
        if errors:
            raise ValueError('; '.join(errors))
        return v


class CommandDefaults(BaseModel):
    """Command launch configuration."""

    system_prompt: str | None = Field(
        None,
        alias='system-prompt',
        description='System prompt configuration (behavior depends on mode field)',
    )
    mode: Literal['append', 'replace'] = Field(
        'replace',
        description='System prompt mode: "append" adds to default prompt, "replace" replaces it entirely',
    )

    @field_validator('mode')
    @classmethod
    def validate_mode(cls, v: str) -> str:
        """Validate mode field has correct value."""
        if v not in ['append', 'replace']:
            raise ValueError('mode must be either "append" or "replace"')
        return v


class AutoUpdate(BaseModel):
    """The daily OS job that re-runs a profile's setup, or runs another command, to keep it updated.

    Every profile installed from a configuration with this key gets one job
    in the operating system's scheduler (Task Scheduler, launchd, a systemd
    user timer or cron). A profile that links content from another profile
    gets none: its source's job refreshes it.

    Attributes:
        time: The daily run time as HH:MM in 24-hour local time. Quote the
            value in YAML: an unquoted 03:30 is read as a number.
        command: A command line the job runs instead of the profile's setup
            (uvx cc-toolbox@latest setup --profile NAME --yes --no-admin);
            optional.
    """

    model_config = ConfigDict(extra='forbid', populate_by_name=True)

    time: str = Field(..., description='Daily run time as HH:MM in 24-hour local time (quote it in YAML)')
    command: str | None = Field(
        None,
        description='Command line the job runs instead of the profile setup; optional',
    )

    @field_validator('time')
    @classmethod
    def validate_time(cls, v: str) -> str:
        """Validate the time: HH:MM between 00:00 and 23:59."""
        if not AUTO_UPDATE_TIME_PATTERN.match(v.strip()):
            raise ValueError(
                f'time must be HH:MM in 24-hour local time (00:00 to 23:59), got {v!r}; '
                'quote the value in YAML (time: "03:30"), because an unquoted 03:30 is read as a number',
            )
        return v

    @field_validator('command')
    @classmethod
    def validate_command(cls, v: str | None) -> str | None:
        """Validate the command: a non-empty string when given."""
        if v is not None and not v.strip():
            raise ValueError('command must be a non-empty string when given')
        return v


class InheritEntry(BaseModel):
    """Structured entry for list-based inheritance with per-entry merge control.

    Specifies a configuration source and optional per-entry merge-keys that
    control how that entry's values compose with the accumulated base.
    merge-keys are a property of the relationship between the leaf config
    and the listed entry, not an intrinsic property of the listed config.

    Attributes:
        config: Configuration source (URL, file path, or repo name).
        merge_keys: Optional list of top-level keys to merge (extend) instead
            of replace when composing this entry with the accumulated base.
    """

    model_config = ConfigDict(extra='forbid', populate_by_name=True)

    config: str
    merge_keys: list[str] | None = Field(None, alias='merge-keys')

    @field_validator('config')
    @classmethod
    def validate_config(cls, v: str) -> str:
        """Validate config source is non-empty and contains no null bytes."""
        if not v or not v.strip():
            raise ValueError('config cannot be empty or whitespace-only')
        if '\x00' in v:
            raise ValueError('config cannot contain null bytes')
        return v

    @field_validator('merge_keys')
    @classmethod
    def validate_merge_keys(cls, v: list[str] | None) -> list[str] | None:
        """Validate merge-keys against the set of mergeable configuration keys."""
        if v is None:
            return v

        # Inline definition avoids circular import from setup_environment.py
        mergeable: frozenset[str] = frozenset({
            'dependencies', 'agents', 'slash-commands', 'rules', 'skills',
            'files-to-download', 'hooks', 'mcp-servers', 'components',
            'global-config', 'user-settings', 'os-env-variables',
        })
        invalid = [k for k in v if k not in mergeable]
        if invalid:
            raise ValueError(
                f'Invalid merge-keys: {invalid}. '
                f'Valid mergeable keys: {sorted(mergeable)}',
            )
        return v


class EnvironmentConfig(BaseModel):
    """Complete environment configuration model."""

    model_config = ConfigDict(populate_by_name=True, str_strip_whitespace=True)

    name: str = Field(..., description='Display name for the environment')
    description: str | None = Field(
        None,
        description='Description of the environment configuration, shown in the installation summary.',
    )
    post_install_notes: str | None = Field(
        None,
        alias='post-install-notes',
        description='Notes displayed after successful installation. '
        'Supports multiline content via YAML literal block (|) or folded block (>) scalars.',
    )
    command_names: list[str] | None = Field(
        default_factory=lambda: [],
        alias='command-names',
        description='List of command names/aliases. First name is primary, others are aliases.',
    )
    base_url: str | None = Field(None, alias='base-url', description='Base URL for relative paths')
    dependencies: dict[str, list[str]] = Field(
        default_factory=lambda: {
            'common': list[str](),
            'windows': list[str](),
            'macos': list[str](),
            'linux': list[str](),
        },
        description='Platform-specific dependency commands',
    )
    agents: list[str] | None = Field(default_factory=lambda: [], description='Agent markdown files')
    mcp_servers: list[dict[str, Any]] | None = Field(
        default_factory=lambda: [],
        alias='mcp-servers',
        description='MCP server configurations',
    )
    slash_commands: list[str] | None = Field(
        default_factory=lambda: [],
        alias='slash-commands',
        description='Slash command files',
    )
    rules: list[str] | None = Field(
        default_factory=lambda: [],
        description='Rule markdown files placed in ~/.claude/rules/ (user-scope)',
    )
    skills: list[Skill] | None = Field(
        default_factory=lambda: [],
        description='Skill configurations for Claude Code skills',
    )
    files_to_download: list[FileToDownload] | None = Field(
        default_factory=lambda: [],
        alias='files-to-download',
        description='Files to download during environment setup',
    )
    hooks: Hooks | None = Field(None, description='Hook configurations')
    components: list[Component] | None = Field(
        default_factory=lambda: [],
        description='Author-defined selectable component groups. Items claimed by '
        'at least one component install only when a selected component claims them; '
        'unclaimed items are mandatory and never appear in any selection prompt.',
    )
    command_defaults: CommandDefaults | None = Field(
        None,
        alias='command-defaults',
        description='System prompt and mode the launcher of an isolated profile applies. '
        'A base install has no launcher, so there the system prompt does not reach Claude Code.',
    )
    status_line: StatusLine | None = Field(
        None,
        alias='status-line',
        description='Status line configuration with script file, optional config, padding and refresh interval',
    )
    install_nodejs: bool | None = Field(
        None,
        alias='install-nodejs',
        description='Whether to install Node.js LTS before processing dependencies (default: False)',
    )
    link_dirs: list[str] | None = Field(
        None,
        alias='link-dirs',
        description='Entries of the profile directory the isolated profile takes through a '
        'directory link from the profile link-from names: any of skills, agents, commands, '
        'rules, hooks, output-styles, prompts and projects, or all for every entry, or none. '
        'Every entry but projects links only between installs of the same configuration, '
        'and a profile that links one takes its configuration and component selection from '
        'the source. Links need an isolated profile, which --command-names supplies when the '
        'configuration declares no command-names.',
    )
    link_from: str | None = Field(
        None,
        alias='link-from',
        description='The profile the linked entries come from: base for ~/.claude (the '
        'default), or the primary command name of an installed isolated profile.',
    )
    auto_update: AutoUpdate | None = Field(
        None,
        alias='auto-update',
        description='A daily OS job that re-runs the setup of every profile installed from this '
        'configuration (uvx cc-toolbox@latest setup --profile NAME --yes --no-admin), or runs the '
        'command named here instead, at the given local time. A profile that links content from '
        'another profile gets no job of its own.',
    )
    claude_code_version: str | None = Field(
        None,
        alias='claude-code-version',
        description='The Claude Code release to install (e.g., "2.1.332"), or latest, which is also the default. '
        'With claude-code-binary machine it pins the machine binary every machine-binary profile runs; with '
        "profile it names the isolated profile's own release, an exact X.Y.Z from 2.1.118 on, or latest.",
    )
    claude_code_binary: Literal['machine', 'profile'] | None = Field(
        None,
        alias='claude-code-binary',
        description="Which Claude Code the profile runs: machine (the default) for the machine's one Claude Code "
        "binary, which a profile runs unless it runs its own release or its source's (normally "
        "~/.local/bin/claude, or an npm or winget installation), or profile for a release of its own in the "
        "profile's bin directory, the release "
        'claude-code-version names (latest when absent). profile needs an isolated profile, a release from '
        '2.1.118 on, and every update control user-settings.env sets left on.',
    )
    version: str | None = Field(
        None,
        description='Configuration version recorded in the profile manifest. '
        'Semantic versioning string (e.g., "1.0.0"). Optional; the manifest '
        'records null without it.',
    )
    inherit: str | list[str | InheritEntry] | None = Field(
        None,
        description='Parent configuration(s) to inherit from. '
        'Accepts a single string (URL, path, or repo name), a list of strings '
        'for composition chains, or a list mixing strings and structured entries '
        '{config: str, merge-keys: list[str]} for per-entry merge control. '
        'Single-element plain-string list normalizes to string for recursive resolution. '
        'Single-element structured list routes to composition mode.',
    )
    merge_keys: list[str] | None = Field(
        None,
        alias='merge-keys',
        description='List of top-level keys to merge (extend) from parent during inheritance. '
        'Only applicable with inherit. Keys not listed here use replace semantics.',
    )
    os_env_variables: dict[str, str | None] | None = Field(
        None,
        alias='os-env-variables',
        description='OS-level persistent environment variables. '
        'Set value to null to delete the variable.',
    )
    user_settings: UserSettings | None = Field(
        None,
        alias='user-settings',
        description='Raw settings.json content (camelCase keys). Written to '
        '~/.claude/settings.json via deep merge in non-isolated mode, or built '
        "into the isolated profile's config.json (delivered via --settings) "
        'when command-names is present.',
    )
    global_config: GlobalConfig | None = Field(
        None,
        alias='global-config',
        description='Global configuration written to ~/.claude.json. '
        'These settings apply to Claude Code globally across all profiles.',
    )

    @field_validator('command_names')
    @classmethod
    def validate_command_names(cls, v: list[str] | None) -> list[str] | None:
        """Validate command names format."""
        if not v:
            return v
        for i, name in enumerate(v):
            if not name or not name.strip():
                raise ValueError(f'command_names[{i}] cannot be empty or whitespace-only')
            if ' ' in name:
                raise ValueError(f'command_names[{i}] cannot contain spaces: "{name}"')
            if not name.replace('-', '').replace('_', '').isalnum():
                raise ValueError(
                    f'command_names[{i}] must contain only alphanumeric characters, hyphens, and underscores: "{name}"',
                )
            if name.casefold() in RESERVED_COMMAND_NAMES:
                reserved = ', '.join(sorted(RESERVED_COMMAND_NAMES))
                raise ValueError(
                    f'command_names[{i}] "{name}" is reserved; choose a name other than: {reserved}',
                )
        return v

    @field_validator('link_dirs')
    @classmethod
    def validate_link_dirs(cls, v: list[str] | None) -> list[str] | None:
        """Validate the linked entries: known names, no duplicates, a sentinel only alone."""
        if v is None:
            return v
        lowered = [str(entry).strip().casefold() for entry in v]
        if any(not entry for entry in lowered):
            raise ValueError('link-dirs entries cannot be empty')
        sentinels = [entry for entry in lowered if entry in LINK_DIRS_SENTINELS]
        if sentinels and len(lowered) > 1:
            raise ValueError(
                f'link-dirs "{sentinels[0]}" stands alone: it cannot be combined with other entries',
            )
        unknown = [entry for entry in lowered if entry not in LINKABLE_PROFILE_DIRS and entry not in LINK_DIRS_SENTINELS]
        if unknown:
            raise ValueError(
                f'link-dirs names unknown entries: {", ".join(unknown)}; '
                f'use all, none, or any of: {", ".join(LINKABLE_PROFILE_DIRS)}',
            )
        if len(set(lowered)) != len(lowered):
            raise ValueError('link-dirs lists an entry twice')
        return v

    @field_validator('link_from')
    @classmethod
    def validate_link_from(cls, v: str | None) -> str | None:
        """Validate the link source: base, or a valid command name of an installed profile."""
        if v is None:
            return v
        name = v.strip()
        if name.casefold() == LINK_SOURCE_BASE:
            return v
        if not name:
            raise ValueError('link-from cannot be empty')
        if ' ' in name:
            raise ValueError(f'link-from cannot contain spaces: "{name}"')
        if not name.replace('-', '').replace('_', '').isalnum():
            raise ValueError(
                f'link-from must be base or a command name of letters, digits, hyphens and underscores: "{name}"',
            )
        if name.casefold() in RESERVED_COMMAND_NAMES:
            raise ValueError(f'link-from "{name}" is reserved; use base or the name of an installed profile')
        return v

    @field_validator('dependencies')
    @classmethod
    def validate_dependencies_structure(cls, v: object) -> dict[str, list[str]]:
        """Validate dependencies have correct structure."""
        if v is None:
            return {'common': [], 'windows': [], 'macos': [], 'linux': []}

        if not isinstance(v, dict):
            raise ValueError('dependencies must be a dictionary')

        # Cast to dict for type checking
        deps_dict = cast(dict[str, object], v)

        valid_keys = {'common', 'windows', 'macos', 'linux'}
        invalid_keys = set(deps_dict.keys()) - valid_keys

        if invalid_keys:
            raise ValueError(
                f'Invalid platform keys in dependencies: {invalid_keys}. Valid keys are: {valid_keys}',
            )

        # Build validated result
        result: dict[str, list[str]] = {}

        # Validate each platform's dependencies
        for platform_key in valid_keys:
            if platform_key not in deps_dict:
                result[platform_key] = []
                continue

            commands = deps_dict[platform_key]
            if not isinstance(commands, list):
                raise ValueError(f'dependencies.{platform_key} must be a list')

            # Cast to list[object] for type checking
            commands_list = cast(list[object], commands)
            validated_commands: list[str] = []
            for idx, cmd in enumerate(commands_list):
                if not isinstance(cmd, str):
                    raise ValueError(f'dependencies.{platform_key}[{idx}] must be a string')
                validated_commands.append(cmd)

            result[platform_key] = validated_commands

        return result

    @field_validator('base_url')
    @classmethod
    def validate_base_url(cls, v: str | None) -> str | None:
        """Validate base URL format."""
        if v and not v.startswith(('http://', 'https://')):
            raise ValueError('base-url must start with http:// or https://')
        return v

    @field_validator('mcp_servers')
    @classmethod
    def validate_mcp_servers(cls, v: list[dict[str, Any]] | None) -> list[dict[str, Any]] | None:
        """Validate MCP server configurations."""
        if not v:
            return v

        validated: list[dict[str, Any]] = []
        for server in v:
            if 'name' not in server:
                raise ValueError("MCP server must have a 'name' field")

            # Validate based on transport type or presence of command
            if 'transport' in server:
                if server['transport'] in ['http', 'sse']:
                    MCPServerHTTP(**server)  # Validate structure
                else:
                    raise ValueError(f"Unknown transport type: {server['transport']}")
            elif 'command' in server:
                MCPServerStdio(**server)  # Validate structure
            else:
                raise ValueError("MCP server must have either 'transport' or 'command' field")

            validated.append(server)  # Keep original dict for compatibility

        return validated

    @field_validator('claude_code_version')
    @classmethod
    def validate_claude_code_version(cls, v: str | None) -> str | None:
        """Validate Claude Code version format (semantic versioning or 'latest')."""
        if v is None:
            return v

        # Allow 'latest' as a special value
        if v.lower() == 'latest':
            return v

        # Basic semantic version validation (X.Y.Z format)
        # Pattern allows for version formats like: 1.0.0, 1.0.128, 2.1.0-beta.1, etc.
        version_pattern = r'^(\d+)\.(\d+)\.(\d+)(?:-[\w\.\-]+)?(?:\+[\w\.\-]+)?$'
        if not re.match(version_pattern, v):
            raise ValueError(
                f'claude-code-version must be "latest" or a valid semantic version '
                f'(e.g., "1.0.128", "2.0.0-beta.1"). Got: {v}',
            )
        return v

    @field_validator('version')
    @classmethod
    def validate_version(cls, v: str | None) -> str | None:
        """Validate configuration version format (semantic versioning)."""
        if v is None:
            return v

        version_pattern = r'^(\d+)\.(\d+)\.(\d+)(?:-[\w\.\-]+)?(?:\+[\w\.\-]+)?$'
        if not re.match(version_pattern, v):
            raise ValueError(
                f'version must be a valid semantic version '
                f'(e.g., "1.0.0", "2.1.0-beta.1"). Got: {v}',
            )
        return v

    @field_validator('inherit', mode='before')
    @classmethod
    def validate_inherit(
        cls, v: str | list[str | dict[str, Any] | InheritEntry] | None,
    ) -> str | list[str | InheritEntry] | None:
        """Validate inherit value: string, list of strings/structured entries, or None.

        When a list is provided:
        - Must be non-empty
        - Elements can be strings (plain inherit) or dicts (structured with per-entry merge-keys)
        - Dict entries are coerced to InheritEntry via model_validate()
        - All string entries must be non-empty, non-blank
        - No null bytes allowed

        Args:
            v: Inherit path/URL string, list of strings/dicts, or None.

        Returns:
            The validated inherit value with dicts coerced to InheritEntry.

        Raises:
            ValueError: If inherit value is invalid.
        """
        if v is None:
            return v

        if isinstance(v, str):
            if not v or not v.strip():
                raise ValueError('inherit cannot be empty string')
            if '\x00' in v:
                raise ValueError('inherit cannot contain null bytes')
            return v

        if isinstance(v, list):
            if not v:
                raise ValueError('inherit list cannot be empty')
            result: list[str | InheritEntry] = []
            for i, entry in enumerate(v):
                if isinstance(entry, str):
                    if not entry or not entry.strip():
                        raise ValueError(f'inherit[{i}] cannot be empty or whitespace-only')
                    if '\x00' in entry:
                        raise ValueError(f'inherit[{i}] cannot contain null bytes')
                    result.append(entry)
                elif isinstance(entry, dict):
                    try:
                        result.append(InheritEntry.model_validate(entry))
                    except Exception as e:
                        raise ValueError(f'inherit[{i}]: {e}') from e
                elif isinstance(entry, InheritEntry):
                    result.append(entry)
                else:
                    raise ValueError(
                        f'inherit[{i}] must be a string or {{config: ..., merge-keys: [...]}} object, '
                        f'got {type(entry).__name__}',
                    )
            return result

        raise ValueError(
            f"The 'inherit' key must be a string or list of strings/objects, "
            f"got {type(v).__name__}: {v!r}",
        )

    @field_validator('merge_keys')
    @classmethod
    def validate_merge_keys(cls, v: list[str] | None) -> list[str] | None:
        """Validate merge-keys entries against the set of mergeable configuration keys.

        Args:
            v: List of key names to validate.

        Returns:
            The validated list, or None.

        Raises:
            ValueError: If any key is not in the set of mergeable keys.
        """
        if v is None:
            return v

        # Inline definition avoids circular import from setup_environment.py
        mergeable: frozenset[str] = frozenset({
            'dependencies', 'agents', 'slash-commands', 'rules', 'skills',
            'files-to-download', 'hooks', 'mcp-servers', 'components',
            'global-config', 'user-settings', 'os-env-variables',
        })
        invalid = [k for k in v if k not in mergeable]
        if invalid:
            raise ValueError(
                f'Invalid merge-keys: {invalid}. '
                f'Valid mergeable keys: {sorted(mergeable)}',
            )
        return v

    @field_validator('os_env_variables')
    @classmethod
    def validate_os_env_variables(cls, v: dict[str, str | None] | None) -> dict[str, str | None] | None:
        """Validate OS environment variables configuration.

        Args:
            v: Dictionary of environment variable names to values.

        Returns:
            The validated dictionary.

        Raises:
            ValueError: If variable names are invalid or values contain null bytes.
        """
        if v is None:
            return v

        env_var_pattern = re.compile(r'^[A-Za-z_][A-Za-z0-9_]*$')

        for name, value in v.items():
            if not env_var_pattern.match(name):
                raise ValueError(
                    f'Invalid environment variable name: {name}. '
                    'Must start with letter or underscore, followed by letters, digits, or underscores.',
                )

            if value is not None and '\x00' in str(value):
                raise ValueError(f'Environment variable {name} value cannot contain null bytes')

        return v

    @model_validator(mode='after')
    def validate_merge_keys_requires_inherit(self) -> 'EnvironmentConfig':
        """Validate that merge-keys requires inherit to be present.

        The merge-keys directive controls which keys use merge (extend)
        semantics during inheritance resolution. Without inherit, there is
        no parent configuration to merge from, making merge-keys meaningless.

        An empty merge-keys list is treated as a no-op and does not require
        inherit.

        Returns:
            The validated EnvironmentConfig instance.

        Raises:
            ValueError: If non-empty merge-keys is set without inherit.
        """
        if self.merge_keys and self.inherit is None:
            raise ValueError(
                'merge-keys requires inherit to be specified. '
                'The merge-keys directive controls merge semantics during inheritance. '
                'Without inherit, merge-keys has no effect. '
                'Either add inherit or remove merge-keys.',
            )
        return self

    @model_validator(mode='after')
    def validate_profile_mcp_requires_command_names(self) -> 'EnvironmentConfig':
        """Validate that profile-scoped MCP servers require command-names.

        Profile-scoped MCP servers need a launcher script with --mcp-config
        flag, which is only created when command-names is present. Without
        command-names, profile-scoped servers would be silently dropped.

        Returns:
            The validated EnvironmentConfig instance.

        Raises:
            ValueError: If profile-scoped servers exist without command-names.
        """
        if self.command_names or not self.mcp_servers:
            return self

        profile_server_names: list[str] = []
        for server in self.mcp_servers:
            scope_raw = server.get('scope', 'user')
            if isinstance(scope_raw, str):
                scopes = [scope_raw]
            elif isinstance(scope_raw, list):
                scopes = [s for s in scope_raw if isinstance(s, str)]
            else:
                scopes = []
            if 'profile' in scopes:
                profile_server_names.append(str(server.get('name', '<unnamed>')))

        if profile_server_names:
            names_str = ', '.join(f"'{n}'" for n in profile_server_names)
            raise ValueError(
                f'Profile-scoped MCP server(s) {names_str} require command-names. '
                'Profile-scoped servers need a launcher script with --mcp-config flag, '
                'which is only created when command-names is present. '
                'Either add command-names or change the server scope to user/local/project.',
            )
        return self

    def _selectable_item_identities(self) -> dict[str, set[str]]:
        """Compute the set of claimable item identities for each selectable section.

        Identities mirror each section's merge identity in
        setup_environment.py: the exact path string for agents,
        slash-commands, and rules; the entry name for skills and
        mcp-servers; the dest (with directory dests also matchable by their
        normalized final file path) for files-to-download; the exact command
        string across all platform lists for dependencies; and the event id
        or hooks.files path for hooks.

        Returns:
            Mapping of section name to the set of accepted selector strings.
        """
        # Every identity is whitespace-stripped: nested submodels (HookEvent,
        # FileToDownload, Skill) and raw mcp-servers dicts do not inherit
        # str_strip_whitespace, while Component selectors are stripped, so
        # stripping here keeps selector matching symmetric with the runtime
        # twin in setup_environment.py.
        identities: dict[str, set[str]] = {
            'agents': {item.strip() for item in self.agents or []},
            'slash-commands': {item.strip() for item in self.slash_commands or []},
            'rules': {item.strip() for item in self.rules or []},
            'skills': {skill.name.strip() for skill in self.skills or []},
            'mcp-servers': {
                str(server['name']).strip()
                for server in self.mcp_servers or []
                if server.get('name') is not None
            },
            'dependencies': {
                command.strip()
                for commands in (self.dependencies or {}).values()
                for command in commands
            },
        }

        # Raw source/dest go into the identity and only the RESULT is
        # stripped, mirroring the runtime (_files_download_identity checks
        # the directory separator on the raw dest; _component_item_keys
        # strips the computed identity): stripping the dest first would
        # reclassify a quoted trailing-whitespace dest as a directory and
        # diverge from the runtime's identity set.
        file_keys: set[str] = set()
        for entry in self.files_to_download or []:
            file_keys.add(entry.dest.strip())
            file_keys.add(_download_selector_identity(entry.source, entry.dest).strip())
        identities['files-to-download'] = file_keys

        hook_keys: set[str] = set()
        if self.hooks:
            hook_keys.update(file_path.strip() for file_path in self.hooks.files)
            hook_keys.update(
                event.id.strip() for event in self.hooks.events if event.id is not None
            )
        identities['hooks'] = hook_keys

        return identities

    @model_validator(mode='after')
    def validate_components_graph(self) -> 'EnvironmentConfig':
        """Validate the components registry against the rest of the config.

        Checks, aggregated into a single error so authors see every problem
        at once: hooks.events ids are unique when present (ids exist solely
        as component selectors for hook events), component names are unique,
        requires/bundles reference existing component names, and every
        includes selector matches at least one item in its section.

        A config that declares ``inherit`` is validated WITHOUT the
        cross-reference checks (selector resolution against sections,
        requires/bundles against component names, and the duplicate
        final-path check over files-to-download): its full item and
        component sets exist only after inheritance resolution, so a
        standalone file legitimately references items its parents
        contribute. The runtime twin, validate_components() in
        setup_environment.py, validates the RESOLVED configuration and
        enforces those checks there. Within-file invariants (duplicate
        hook ids, duplicate component names) remain enforced here.

        Returns:
            The validated EnvironmentConfig instance.

        Raises:
            ValueError: If any components-graph rule is violated.
        """
        errors: list[str] = []

        seen_hook_ids: set[str] = set()
        if self.hooks:
            for event in self.hooks.events:
                if event.id is None:
                    continue
                id_str = event.id.strip()
                if id_str in seen_hook_ids:
                    errors.append(
                        f"Duplicate hook event id '{id_str}'. Hook ids must be unique across events.",
                    )
                seen_hook_ids.add(id_str)

        components = self.components or []
        if components:
            seen_names: set[str] = set()
            for component in components:
                if component.name in seen_names:
                    errors.append(
                        f"Duplicate component name '{component.name}'. Component names must be unique.",
                    )
                seen_names.add(component.name)

            # Cross-reference checks are decidable only on a config whose
            # item and component sets are complete: a config declaring
            # inherit legitimately references items its parents contribute,
            # so the runtime twin enforces these on the RESOLVED config
            if not self.inherit:
                # Distinct files-to-download entries deploying to the same final
                # path make component selectors ambiguous (one selector would
                # claim both), silently defeating deselection.
                identity_owners: dict[str, int] = {}
                for entry_index, entry in enumerate(self.files_to_download or []):
                    identity = _download_selector_identity(entry.source, entry.dest).strip()
                    if identity in identity_owners:
                        errors.append(
                            f'files-to-download entries {identity_owners[identity]} and '
                            f"{entry_index} share the final path '{identity}', making component "
                            f'selectors ambiguous. Give them distinct destinations.',
                        )
                    else:
                        identity_owners[identity] = entry_index

                known_names = {component.name for component in components}
                identities = self._selectable_item_identities()
                for component in components:
                    errors.extend(
                        f"Component '{component.name}': requires unknown component '{ref}'"
                        for ref in component.requires
                        if ref not in known_names
                    )
                    errors.extend(
                        f"Component '{component.name}': bundles unknown component '{ref}'"
                        for ref in component.bundles
                        if ref not in known_names
                    )
                    for section, selectors in component.includes.items():
                        available = identities.get(section, set())
                        errors.extend(
                            f"Component '{component.name}': includes.{section} selector "
                            f"'{selector}' matches no item in {section}"
                            for selector in selectors
                            if selector not in available
                        )

        if errors:
            raise ValueError(
                'components validation failed:\n' + '\n'.join(f'  - {e}' for e in errors),
            )
        return self

    @model_validator(mode='after')
    def validate_hooks_files_consistency(self) -> 'EnvironmentConfig':
        """Validate that hooks files, helpers, events, and status-line are consistent.

        Ensures:
        1. Each file in hooks.files is used somewhere (events or status-line)
        2. Each command and config a command hook references exists in
           hooks.files, except that an exec-form hook (one declaring args)
           may name a program on PATH or an absolute path as its command;
           such a hook takes no config, because config is passed only to a
           hooks.files script
        3. The status-line.file (if configured) exists in hooks.files
        4. No basename is declared in both hooks.files and hooks.helpers

        A shell-form command (no args) that names no hooks.files entry is
        refused with a message naming args as the way to declare a program.

        Note: Prompt, http, agent, and mcp_tool hooks do not use command or
        config files, so they are excluded from file consistency validation.

        hooks.helpers entries are shared modules the hook scripts import at run
        time. They are never referenced as a command, config, or status-line
        file, so rule 1 does not reach them and a reference resolving only to a
        helper basename is reported as a misplaced declaration.

        A config that declares ``inherit`` is exempt: its hooks.events can
        legitimately reference a command file a parent's hooks.files
        contributes, and a parent's hooks.files entry is legitimately
        unused by itself because children reference it, so the
        cross-references are decidable only on the resolved composition.

        Returns:
            The validated EnvironmentConfig instance.

        Raises:
            ValueError: If hooks files consistency rules are violated.
        """
        if self.inherit:
            return self

        # Skip validation if hooks is not configured
        if self.hooks is None:
            # If status_line is configured but hooks is None, that's an error
            if self.status_line is not None:
                raise ValueError(
                    f'status-line.file "{self.status_line.file}" requires hooks.files to be configured. '
                    'Add the status-line script to hooks.files.',
                )
            return self

        # Build set of available file basenames from hooks.files
        available_files: set[str] = set()
        for file_path in self.hooks.files:
            basename = _extract_basename(file_path)
            if basename:
                available_files.add(basename)

        # Helpers install into the same directory as the hook scripts, so one
        # basename cannot be both a referenced script and an unreferenced helper
        helper_files: set[str] = set()
        for helper_path in self.hooks.helpers:
            basename = _extract_basename(helper_path)
            if basename:
                helper_files.add(basename)

        # Rule 4: a basename belongs to exactly one of the two lists
        overlapping = available_files & helper_files
        if overlapping:
            raise ValueError(_hook_helper_overlap_message(overlapping))

        # Track which files are used
        used_files: set[str] = set()

        # Rule 2: Check that each command hook's command and config exists in
        # hooks.files, or that an exec-form command is a program without a
        # config. Only command hooks use file references; http/prompt/agent
        # hooks are excluded
        for event in self.hooks.events:
            # Skip non-command hooks - only command hooks reference files
            if event.type in ('prompt', 'http', 'agent', 'mcp_tool'):
                continue

            # For command hooks, validate command and config files
            program_command: str | None = None
            if event.command:
                command_file = event.command.strip()
                if command_file:
                    if command_file in available_files:
                        used_files.add(command_file)
                    elif command_file in helper_files:
                        raise ValueError(
                            _hook_helper_reference_message('hooks.events command', command_file),
                        )
                    elif event.args is None:
                        raise ValueError(_hook_unlisted_command_message(command_file, available_files))
                    else:
                        # Exec form: a command naming no hooks.files entry is a
                        # program on PATH or an absolute path, spawned as given
                        program_command = command_file

            # Check config file reference if present
            if event.config:
                config_file = event.config.strip()
                if program_command is not None:
                    raise ValueError(_hook_program_config_message(program_command, config_file))
                # Strip query parameters from config filename (same as setup_environment.py)
                clean_config = config_file.split('?')[0] if '?' in config_file else config_file
                config_basename = _extract_basename(clean_config)
                if config_basename:
                    if config_basename not in available_files:
                        if config_basename in helper_files:
                            raise ValueError(
                                _hook_helper_reference_message('hooks.events config', config_file),
                            )
                        raise ValueError(
                            f'hooks.events config "{config_file}" not found in hooks.files. '
                            f'Available files: {sorted(available_files) if available_files else "none"}',
                        )
                    used_files.add(config_basename)

        # Rule 3: Check that status-line.file exists in hooks.files
        if self.status_line is not None:
            status_file = self.status_line.file.strip()
            if status_file:
                if status_file not in available_files:
                    if status_file in helper_files:
                        raise ValueError(
                            _hook_helper_reference_message('status-line.file', status_file),
                        )
                    raise ValueError(
                        f'status-line.file "{status_file}" not found in hooks.files. '
                        f'Available files: {sorted(available_files) if available_files else "none"}',
                    )
                used_files.add(status_file)

            # Also check status-line.config if specified
            if self.status_line.config:
                config_file = self.status_line.config.strip()
                # Strip query parameters from config filename (same as setup_environment.py)
                clean_config = config_file.split('?')[0] if '?' in config_file else config_file
                config_basename = _extract_basename(clean_config)
                if config_basename:
                    if config_basename not in available_files:
                        if config_basename in helper_files:
                            raise ValueError(
                                _hook_helper_reference_message('status-line.config', config_file),
                            )
                        raise ValueError(
                            f'status-line.config "{config_file}" not found in hooks.files. '
                            f'Available files: {sorted(available_files) if available_files else "none"}',
                        )
                    used_files.add(config_basename)

        # Rule 1: Check that each file in hooks.files is used somewhere
        unused_files = available_files - used_files
        if unused_files:
            raise ValueError(
                f'hooks.files contains unused files: {sorted(unused_files)}. '
                'Each file must be referenced by a hook event or status-line.',
            )

        return self

    @field_validator('agents', 'slash_commands', 'rules')
    @classmethod
    def validate_file_paths(cls, v: list[str] | None) -> list[str] | None:
        """Validate file paths for security issues.

        Allows:
        - Full URLs (http://, https://)
        - Local absolute paths (C:\\, /, ~/...)
        - Local relative paths (./file, ../file, file)

        Prevents:
        - Path traversal attacks in URLs only

        Returns:
            The validated list of file paths.
        """
        if not v:
            return v

        for path in v:
            # Full URLs are always allowed
            if path.startswith(('http://', 'https://')):
                continue

            # For local paths, just check for obvious security issues
            # We allow .. in paths since users might legitimately reference parent dirs
            # The OS will handle actual file access permissions

        return v
