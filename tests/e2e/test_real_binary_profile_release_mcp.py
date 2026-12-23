"""Real-binary E2E test: Step 13 registers a profile's MCP servers through the profile's own release.

main() installs a profile with ``claude-code-binary: profile`` and a real
release other than the machine's (the session's second_release, served from
a local FakeReleaseChannel through Step 1's installer target mode), and the
run finds no machine binary at all, so every ``claude mcp`` command of Step
13 can only be the profile's release. Its three user-scope http servers end
up in the profile's own .claude.json, each recorded in the manifest by the
digest of the entry the release stored, which shows the release stores the
entry the setup predicts; the home's .claude.json and the machine's binary
stay as they were.

The CLI needs no authentication for these commands and every server points
at a closed local port, so nothing reaches the network. Skipped when the
binary is absent; CLAUDE_CODE_TOOLBOX_REQUIRE_REAL_BINARY=1 (set in CI) turns
absence into a failure instead of a silent skip.
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from typing import Any

import pytest

from scripts import setup_environment
from tests.e2e import linked_entries_support as support
from tests.e2e.profile_release_support import INSTALL
from tests.e2e.profile_release_support import profile_config
from tests.e2e.profile_release_support import release_binary
from tests.e2e.profile_support import read_manifest
from tests.e2e.profile_support import run_main
from tests.e2e.profile_support import write_config
from tests.e2e.release_channel_support import FakeReleaseChannel
from tests.e2e.release_channel_support import RealRelease
from tests.e2e.release_channel_support import reported_version
from tests.e2e.validators import validate_manifest

_REQUIRE_REAL_BINARY = os.environ.get('CLAUDE_CODE_TOOLBOX_REQUIRE_REAL_BINARY') == '1'
SERVERS = ('first', 'second', 'third')
CONTROLS = ('DISABLE_AUTOUPDATER', 'DISABLE_UPDATES', 'CLAUDE_CODE_IDE_SKIP_AUTO_INSTALL')

pytestmark = [
    pytest.mark.real_binary,
    pytest.mark.skipif(
        support.CLAUDE_CMD is None and not _REQUIRE_REAL_BINARY,
        reason='claude binary not available',
    ),
]


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open('rb') as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


def _server(name: str) -> dict[str, Any]:
    return {'name': name, 'scope': 'user', 'transport': 'http', 'url': f'http://127.0.0.1:9/{name}'}


@pytest.fixture
def project_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The working directory of the run, outside every real configuration, with the CLI kept offline."""
    project = tmp_path / 'project'
    project.mkdir()
    monkeypatch.chdir(project)
    monkeypatch.setenv('CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC', '1')
    for name in CONTROLS:
        monkeypatch.delenv(name, raising=False)
    return project


def test_real_binary_available_when_required() -> None:
    """CI must fail loudly when the binary is missing, never skip silently."""
    if _REQUIRE_REAL_BINARY:
        assert support.CLAUDE_CMD is not None, 'CLAUDE_CODE_TOOLBOX_REQUIRE_REAL_BINARY=1 but no claude binary was found'


@pytest.mark.usefixtures('project_dir')
def test_mcp_servers_are_registered_through_the_profile_release(
    e2e_isolated_home: dict[str, Path], setup_release_channel: FakeReleaseChannel, second_release: RealRelease,
    tmp_path: Path,
) -> None:
    """With no machine binary to find, Step 13 stores every server through the profile's release."""
    assert support.CLAUDE_CMD is not None
    machine_binary = Path(support.CLAUDE_CMD)
    machine_sha256 = _sha256(machine_binary)
    home_config = e2e_isolated_home['home'] / '.claude.json'
    home_config_before = home_config.read_bytes() if home_config.exists() else None
    setup_release_channel.add_release(second_release.version, second_release.binary)
    config = profile_config(second_release.version)
    config['mcp-servers'] = [_server(name) for name in SERVERS]
    configs = tmp_path / 'configs'
    configs.mkdir()
    cfg = write_config(configs, 'own.yaml', config)

    assert run_main([str(cfg), *INSTALL], real_mcp=True, claude_path=None) == 0

    profile_dir = e2e_isolated_home['claude_dir'] / 'own'
    binary = release_binary(e2e_isolated_home['claude_dir'])
    assert reported_version(binary) == second_release.version
    content: dict[str, Any] = json.loads((profile_dir / '.claude.json').read_text(encoding='utf-8'))
    servers: dict[str, Any] = content.get('mcpServers', {})
    assert sorted(servers) == sorted(SERVERS), servers
    assert not validate_manifest(profile_dir / 'manifest.json', config)
    recorded = {record['name']: record['sha256'] for record in read_manifest(profile_dir)['mcp_servers']}
    assert recorded == {name: {'user': setup_environment.leftover_digest(servers[name])} for name in SERVERS}, (
        'each entry the release stored is the one the setup predicts, recorded by its digest'
    )
    assert (home_config.read_bytes() if home_config.exists() else None) == home_config_before
    assert _sha256(machine_binary) == machine_sha256
