"""Tests for the headers-helper field of an http or sse MCP server in the configuration schema."""

import pytest
from pydantic import ValidationError

from scripts.models.environment_config import EnvironmentConfig
from scripts.models.environment_config import MCPServerHTTP

HELPER = 'uv run --no-project --python 3.12 ~/.claude/scripts/headers.py'


def _server(**extra: object) -> dict[str, object]:
    return {'name': 'metrics-a', 'transport': 'http', 'url': 'https://metrics.example.com/api/mcp', **extra}


class TestHeadersHelperField:
    """The field is an optional non-empty string under its kebab-case key."""

    def test_kebab_case_key_is_accepted(self) -> None:
        server = MCPServerHTTP.model_validate(_server(**{'headers-helper': HELPER}))
        assert server.headers_helper == HELPER

    def test_field_is_optional(self) -> None:
        assert MCPServerHTTP.model_validate(_server()).headers_helper is None

    def test_helper_beside_header_on_sse(self) -> None:
        server = MCPServerHTTP.model_validate(
            _server(transport='sse', header='X-Tenant: alpha', **{'headers-helper': HELPER}),
        )
        assert server.header == 'X-Tenant: alpha'
        assert server.headers_helper == HELPER

    @pytest.mark.parametrize('value', ['', 42, ['echo', '{}']])
    def test_empty_or_non_string_helper_is_rejected(self, value: object) -> None:
        with pytest.raises(ValidationError):
            MCPServerHTTP.model_validate(_server(**{'headers-helper': value}))

    def test_environment_config_accepts_shared_helper_entries(self) -> None:
        """Several entries at one URL may share one helper keyed by the server name."""
        config = EnvironmentConfig.model_validate({
            'name': 'Test Environment',
            'mcp-servers': [
                _server(**{'headers-helper': HELPER}),
                _server(name='metrics-b', **{'headers-helper': HELPER}),
            ],
        })
        assert config.mcp_servers is not None
        assert [server['headers-helper'] for server in config.mcp_servers] == [HELPER, HELPER]

    def test_environment_config_rejects_an_empty_helper(self) -> None:
        with pytest.raises(ValidationError):
            EnvironmentConfig.model_validate({
                'name': 'Test Environment',
                'mcp-servers': [_server(**{'headers-helper': ''})],
            })
