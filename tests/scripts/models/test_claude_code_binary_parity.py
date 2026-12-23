"""Parity test: the claude-code-binary field and claude_code_binary_errors() give the same verdicts.

The model validates a configuration file ahead of time; the runtime twin in
setup_environment.py validates the resolved configuration the setup applies
(the standalone script policy prevents a cross-import, so the two are
deliberate duplicates). Both accept machine, profile and no value, and
reject everything else, so a typo never installs as the machine binary.
The profile-mode refusals are the runtime's alone. Only the base-run
refusal needs the run, because a typed --command-names can make a run
isolated; the version and update-control refusals read the resolved
configuration, whose claude-code-version and user-settings can come from
an inherited file.
"""

from __future__ import annotations

from typing import Any

import pytest
from pydantic import ValidationError

from scripts.models.environment_config import EnvironmentConfig
from scripts.setup_environment import claude_code_binary_errors

ABSENT = object()

VALUES: list[object] = ['machine', 'profile', None, ABSENT, 'Profile', 'MACHINE', 'own', '', True, 1, ['profile']]


def _config(value: object) -> dict[str, Any]:
    config: dict[str, Any] = {'name': 'x'}
    if value is not ABSENT:
        config['claude-code-binary'] = value
    return config


def _model_accepts(config: dict[str, Any]) -> bool:
    try:
        EnvironmentConfig.model_validate(config)
    except ValidationError:
        return False
    return True


@pytest.mark.parametrize('value', VALUES, ids=lambda v: 'absent' if v is ABSENT else repr(v))
def test_model_and_runtime_agree(value: object) -> None:
    """The model accepts a value exactly when the runtime twin reports no error."""
    config = _config(value)
    assert _model_accepts(config) == (claude_code_binary_errors(config) == [])


def test_model_reads_the_key() -> None:
    """The YAML key fills the field the model documents."""
    assert EnvironmentConfig.model_validate(_config('profile')).claude_code_binary == 'profile'
    assert EnvironmentConfig.model_validate(_config(ABSENT)).claude_code_binary is None
