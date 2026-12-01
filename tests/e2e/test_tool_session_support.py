"""Tests of the tool session helpers, independent of the Claude Code binary.

Stand-in sessions are short Python programs, so the arguments, the marker
hook, and the start, wait and stop of a session are pinned without a real
binary.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from collections.abc import Iterator
from pathlib import Path

import pytest

from tests.e2e import linked_entries_support as support
from tests.e2e import tool_session_support as sessions
from tests.e2e.fake_anthropic_api import FakeAnthropicServer

# A stand-in session: reports whether its standard input was at its end,
# then prints the stream-json lines of one completed turn
_FINISHED_SESSION = '''\
import json, sys
print(json.dumps({'type': 'system', 'subtype': 'init', 'stdin_at_end': sys.stdin.read() == ''}))
print(json.dumps({'type': 'result', 'subtype': 'success', 'permission_denials': []}))
'''

# A stand-in session that starts a child appending to a heartbeat file, then
# runs until it is killed
_LINGERING_SESSION = '''\
import subprocess, sys, time
heartbeat = sys.argv[1]
child = "import sys, time\\nwhile True:\\n    open(sys.argv[1], 'a').write('.')\\n    time.sleep(0.05)\\n"
subprocess.Popen([sys.executable, '-c', child, heartbeat])
time.sleep(120)
'''

# A stand-in session that sends one Messages request to the server its first
# argument names
_REQUESTING_SESSION = '''\
import json, sys, urllib.request
request = urllib.request.Request(
    sys.argv[1] + '/v1/messages', data=json.dumps({'model': 'm', 'messages': []}).encode(),
    headers={'Content-Type': 'application/json'}, method='POST',
)
urllib.request.urlopen(request, timeout=60).read()
'''


@pytest.fixture
def server() -> Iterator[FakeAnthropicServer]:
    """Start and stop a fake API whose first answer is held."""
    fake = FakeAnthropicServer(hold=True).start()
    try:
        yield fake
    finally:
        fake.stop()


def _session(tmp_path: Path, server: FakeAnthropicServer, source: str, *args: str) -> sessions.ToolSession:
    return sessions.ToolSession(
        [sys.executable, '-c', source, *args], env=support.isolated_home_env(tmp_path / 'home'), cwd=tmp_path,
        server=server, output_dir=tmp_path / 'output',
    )


def test_args_grant_the_bash_tool_and_two_turns() -> None:
    """The arguments allow the Bash tool and the two model requests its call takes; extra arguments follow the prompt."""
    args = sessions.tool_session_args('P', '--settings', 's.json')

    assert args == [
        '-p', 'P', '--settings', 's.json', '--allowedTools', 'Bash',
        '--output-format', 'stream-json', '--verbose', '--max-turns', '2',
    ]
    assert '--allowedTools' not in sessions.tool_session_args('P', grant=False)


def test_marker_hooks_record_each_event_they_run_for(tmp_path: Path) -> None:
    """The hooks object runs one command per event, and that command appends the event of its input."""
    marker = tmp_path / 'events.jsonl'
    hooks = sessions.marker_hooks(tmp_path, marker, ['Stop', 'UserPromptSubmit'])

    assert sorted(hooks) == ['Stop', 'UserPromptSubmit']
    command = hooks['Stop'][0]['hooks'][0]['command']
    for event in ('UserPromptSubmit', 'Stop'):
        subprocess.run(command, shell=True, input=json.dumps({'hook_event_name': event}), text=True, check=True, timeout=60)

    assert sessions.hook_events(marker) == ['UserPromptSubmit', 'Stop']
    assert sessions.hook_events(tmp_path / 'absent.jsonl') == []


def test_denied_tools_reads_the_result_denials() -> None:
    """The names of denied calls come from the result's permission_denials; no result means none."""
    run = support.ClaudeRun(argv=[], returncode=0, stdout='', stderr='', result={
        'permission_denials': [{'tool_name': 'Bash', 'tool_use_id': 'toolu_1', 'tool_input': {}}],
    })

    assert sessions.denied_tools(run) == ['Bash']
    assert sessions.denied_tools(support.ClaudeRun(argv=[], returncode=0, stdout='', stderr='')) == []


def test_wait_returns_the_parsed_run_with_stdin_closed(tmp_path: Path, server: FakeAnthropicServer) -> None:
    """A finished session yields its exit code and stream-json; its standard input is at its end from the start.

    The test's own standard input is an open pipe nothing writes to while
    the session starts, as a terminal or a calling process can hand it, so
    a session that inherited it would wait for input instead of finishing.
    """
    read_end, write_end = os.pipe()
    saved_stdin = os.dup(0)
    try:
        os.dup2(read_end, 0)
        try:
            session = _session(tmp_path, server, _FINISHED_SESSION)
        finally:
            os.dup2(saved_stdin, 0)
        with session:
            run = session.wait(timeout=30)
    finally:
        for descriptor in (saved_stdin, read_end, write_end):
            os.close(descriptor)

    assert run.returncode == 0, run.describe()
    assert run.init is not None
    assert run.init['stdin_at_end'] is True
    assert run.result is not None
    assert run.result['subtype'] == 'success'


def _assert_heartbeat_stopped(heartbeat: Path) -> None:
    size = heartbeat.stat().st_size
    time.sleep(1.0)
    assert heartbeat.stat().st_size == size


def test_leaving_the_block_kills_the_session_and_its_children(tmp_path: Path, server: FakeAnthropicServer) -> None:
    """A session still running when the test leaves the block is killed with the processes it started."""
    heartbeat = tmp_path / 'heartbeat'
    with _session(tmp_path, server, _LINGERING_SESSION, str(heartbeat)) as session:
        deadline = time.monotonic() + 30
        while not heartbeat.exists() and time.monotonic() < deadline:
            time.sleep(0.1)
        assert session.running()

    assert not session.running()
    _assert_heartbeat_stopped(heartbeat)


def test_wait_past_its_timeout_stops_the_session_and_fails(tmp_path: Path, server: FakeAnthropicServer) -> None:
    """A session that outlives the wait is stopped, and the wait fails with its output."""
    heartbeat = tmp_path / 'heartbeat'
    with _session(tmp_path, server, _LINGERING_SESSION, str(heartbeat)) as session:
        with pytest.raises(AssertionError, match='ran longer than'):
            session.wait(timeout=2)
        assert not session.running()


def test_wait_for_held_answer_returns_once_the_request_is_held(tmp_path: Path, server: FakeAnthropicServer) -> None:
    """The wait returns while the session's request is held; released, the session completes."""
    with _session(tmp_path, server, _REQUESTING_SESSION, server.url) as session:
        session.wait_for_held_answer(timeout=30)
        assert session.running()

        server.release()
        run = session.wait()

    assert run.returncode == 0, run.describe()
    assert len(run.bodies) == 1


def test_wait_for_held_answer_fails_when_the_session_exits_first(tmp_path: Path, server: FakeAnthropicServer) -> None:
    """A session that exits without reaching the held answer fails the wait at once instead of at its timeout."""
    with _session(tmp_path, server, 'pass') as session:
        started = time.monotonic()
        with pytest.raises(AssertionError, match='exited before its request was held'):
            session.wait_for_held_answer(timeout=60)

    assert time.monotonic() - started < 30
