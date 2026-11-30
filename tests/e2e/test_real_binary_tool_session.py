"""Control sessions: the real Claude Code binary runs one Bash tool call through the fake API.

Tests that act under a running session -- replace or remove the binary it
runs from, or ask what a command it starts resolves -- rest on a session
that is alive mid-turn, then runs a Bash tool call and finishes its turn
with its Stop hook. These controls run exactly that with nothing changed
under the session, in an isolated home against the offline fake Messages
API, so a failure of such a test is told apart from a denied tool or a
quirk of the fake API:

- with the tool granted, the command runs, its output is the tool result
  of the second request, and the Stop hook runs;
- without the grant, the same call is denied and the command never runs,
  which shows that the grant is what lets it run;
- with the fake API holding its first answer, the session waits mid-turn,
  running, until the test releases it, then completes the same way.

Skipped when the binary is absent; CLAUDE_CODE_TOOLBOX_REQUIRE_REAL_BINARY=1
(set in CI) turns absence into a failure instead of a silent skip.
"""

from __future__ import annotations

import json
import os
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import pytest

from tests.e2e import linked_entries_support as support
from tests.e2e import tool_session_support as sessions
from tests.e2e.fake_anthropic_api import BASH_TOOL
from tests.e2e.fake_anthropic_api import FakeAnthropicServer

_REQUIRE_REAL_BINARY = os.environ.get('CLAUDE_CODE_TOOLBOX_REQUIRE_REAL_BINARY') == '1'
_PROMPT = 'Run the probe.'
_TOOL_SENTINEL = 'ZQX-TOOL-8c1f4e'

pytestmark = [
    pytest.mark.real_binary,
    pytest.mark.skipif(
        support.CLAUDE_CMD is None and not _REQUIRE_REAL_BINARY,
        reason='claude binary not available',
    ),
    pytest.mark.timeout(300),
]


@dataclass
class ControlWorkspace:
    """An isolated home and config dir, a trusted project, and the session's markers."""

    root: Path
    home: Path
    config_dir: Path
    project_dir: Path
    settings: Path
    tool_marker: Path
    hook_marker: Path

    def tool_command(self) -> str:
        """The Bash command of the tool call: it writes the tool marker and prints the sentinel."""
        return f'echo {_TOOL_SENTINEL} > "{self.tool_marker.as_posix()}" && echo {_TOOL_SENTINEL}'

    def start(self, server: FakeAnthropicServer, *, grant: bool = True) -> sessions.ToolSession:
        """Start a session of the machine's claude with the Stop hook settings.

        Args:
            server: The fake API server the session talks to.
            grant: Whether the Bash tool is allowed.

        Returns:
            The running session.
        """
        assert support.CLAUDE_CMD is not None
        env = support.claude_child_env(config_dir=self.config_dir, home=self.home, api_url=server.url)
        argv = [str(support.CLAUDE_CMD), *sessions.tool_session_args(_PROMPT, '--settings', str(self.settings), grant=grant)]
        return sessions.ToolSession(argv, env=env, cwd=self.project_dir, server=server, output_dir=self.root / 'output')


@pytest.fixture
def workspace(tmp_path: Path) -> Iterator[ControlWorkspace]:
    """Provide the isolated home, a config dir seeded to start without prompts, and the Stop hook settings."""
    root, cleanup = support.workspace_root(tmp_path)
    try:
        home = root / 'home'
        config_dir = home / '.claude'
        config_dir.mkdir(parents=True)
        project_dir = root / 'project'
        project_dir.mkdir()
        support.seed_global_config(config_dir, project_dir)
        hook_marker = root / 'hook-events.jsonl'
        settings = root / 'settings.json'
        settings.write_text(
            json.dumps({'hooks': sessions.marker_hooks(root, hook_marker, ['Stop'])}), encoding='utf-8',
        )
        yield ControlWorkspace(
            root=root, home=home, config_dir=config_dir, project_dir=project_dir, settings=settings,
            tool_marker=root / 'tool-ran.txt', hook_marker=hook_marker,
        )
    finally:
        cleanup()


def _assert_tool_ran_and_turn_completed(
    workspace: ControlWorkspace, server: FakeAnthropicServer, run: support.ClaudeRun,
) -> None:
    assert run.returncode == 0, run.describe()
    assert len(run.bodies) == sessions.TOOL_SESSION_TURNS, run.describe()
    assert sessions.denied_tools(run) == [], run.describe()
    assert workspace.tool_marker.read_text(encoding='utf-8').strip() == _TOOL_SENTINEL, run.describe()
    results = server.tool_results()
    assert len(results) == 1, results
    assert results[0].strip() == _TOOL_SENTINEL, results
    assert sessions.hook_events(workspace.hook_marker) == ['Stop'], run.describe()


def test_granted_tool_runs_and_the_turn_completes(workspace: ControlWorkspace) -> None:
    """With the tool granted the command runs, its output returns to the API, and the Stop hook runs."""
    server = FakeAnthropicServer(bash_command=workspace.tool_command()).start()
    try:
        with workspace.start(server) as session:
            run = session.wait()
    finally:
        server.stop()

    _assert_tool_ran_and_turn_completed(workspace, server, run)


def test_without_the_grant_the_call_is_denied(workspace: ControlWorkspace) -> None:
    """Without the grant the same call is denied, the command never runs, and the turn still ends."""
    server = FakeAnthropicServer(bash_command=workspace.tool_command()).start()
    try:
        with workspace.start(server, grant=False) as session:
            run = session.wait()
    finally:
        server.stop()

    assert run.returncode == 0, run.describe()
    assert sessions.denied_tools(run) == [BASH_TOOL], run.describe()
    assert not workspace.tool_marker.exists(), run.describe()
    assert sessions.hook_events(workspace.hook_marker) == ['Stop'], run.describe()


def test_held_session_waits_mid_turn_until_released(workspace: ControlWorkspace) -> None:
    """A held first answer keeps the session running mid-turn; released, it completes the same way."""
    server = FakeAnthropicServer(bash_command=workspace.tool_command(), hold=True).start()
    try:
        with workspace.start(server) as session:
            session.wait_for_held_answer()
            assert session.running()
            assert not workspace.tool_marker.exists()
            assert sessions.hook_events(workspace.hook_marker) == []
            server.release()
            run = session.wait()
    finally:
        server.stop()

    _assert_tool_ran_and_turn_completed(workspace, server, run)
