"""Tests of the fake Messages API's Bash tool turn and held answer, independent of the Claude Code binary.

They pin the request shapes the tool sessions rely on: a request starting a
turn with the Bash tool declared gets one Bash tool_use, also when Claude
Code appends a system message after the user's turn; the request returning
the tool result gets the final text and its result is readable; every other
request gets text; and a held first answer waits for release().
"""

from __future__ import annotations

import json
import threading
import urllib.request
from collections.abc import Iterator
from typing import Any

import pytest

from tests.e2e.fake_anthropic_api import BASH_TOOL
from tests.e2e.fake_anthropic_api import FAKE_REPLY
from tests.e2e.fake_anthropic_api import TOOL_USE_ID
from tests.e2e.fake_anthropic_api import FakeAnthropicServer

_COMMAND = 'echo probe'
_USER_TURN = {'role': 'user', 'content': [{'type': 'text', 'text': 'Run the probe.'}]}
_ENVIRONMENT = {'role': 'system', 'content': [{'type': 'text', 'text': '# Environment'}]}
_TOOLS = [{'name': 'Read'}, {'name': BASH_TOOL}]


@pytest.fixture
def tool_api() -> Iterator[FakeAnthropicServer]:
    """Start and stop a fake API that answers turns with the Bash tool_use."""
    server = FakeAnthropicServer(bash_command=_COMMAND).start()
    try:
        yield server
    finally:
        server.stop()


def _post(url: str, payload: dict[str, Any]) -> str:
    request = urllib.request.Request(
        f'{url}/v1/messages', data=json.dumps(payload).encode('utf-8'),
        headers={'Content-Type': 'application/json'}, method='POST',
    )
    with urllib.request.urlopen(request, timeout=10) as response:
        return response.read().decode('utf-8')


def _sse_events(text: str) -> list[dict[str, Any]]:
    return [json.loads(line[len('data: '):]) for line in text.splitlines() if line.startswith('data: ')]


def _tool_result_turn(content: str | list[dict[str, str]], tool_use_id: str = TOOL_USE_ID) -> list[dict[str, Any]]:
    tool_use = {'type': 'tool_use', 'id': tool_use_id, 'name': BASH_TOOL, 'input': {'command': _COMMAND}}
    result = {'type': 'tool_result', 'tool_use_id': tool_use_id, 'content': content}
    return [
        _USER_TURN, _ENVIRONMENT,
        {'role': 'assistant', 'content': [tool_use]},
        {'role': 'user', 'content': [result]},
    ]


def test_turn_start_streams_one_bash_tool_use(tool_api: FakeAnthropicServer) -> None:
    """The user's turn, followed by a system message, gets one streamed Bash tool_use and stop_reason tool_use."""
    events = _sse_events(_post(tool_api.url, {
        'model': 'm', 'stream': True, 'tools': _TOOLS, 'messages': [_USER_TURN, _ENVIRONMENT],
    }))

    starts = [event['content_block'] for event in events if event['type'] == 'content_block_start']
    deltas = [event['delta'] for event in events if event['type'] == 'content_block_delta']
    stop_reasons = [event['delta']['stop_reason'] for event in events if event['type'] == 'message_delta']
    assert starts == [{'type': 'tool_use', 'id': TOOL_USE_ID, 'name': BASH_TOOL, 'input': {}}]
    assert [delta['type'] for delta in deltas] == ['input_json_delta']
    assert json.loads(deltas[0]['partial_json'])['command'] == _COMMAND
    assert stop_reasons == ['tool_use']
    assert events[-1] == {'type': 'message_stop'}


def test_turn_start_json_answer_carries_the_tool_use(tool_api: FakeAnthropicServer) -> None:
    """A non-streaming turn start gets the same tool_use as a JSON message."""
    message = json.loads(_post(tool_api.url, {'model': 'm', 'tools': _TOOLS, 'messages': [_USER_TURN]}))

    assert message['stop_reason'] == 'tool_use'
    assert [block['type'] for block in message['content']] == ['tool_use']
    assert message['content'][0]['input']['command'] == _COMMAND


@pytest.mark.parametrize(
    ('content', 'expected'),
    [
        pytest.param('probe\n', 'probe\n', id='string-content'),
        pytest.param([{'type': 'text', 'text': 'pro'}, {'type': 'text', 'text': 'be'}], 'probe', id='text-blocks'),
    ],
)
def test_tool_result_gets_the_final_text_and_is_readable(
    tool_api: FakeAnthropicServer, content: str | list[dict[str, str]], expected: str,
) -> None:
    """The request returning the tool's output gets the final text; tool_results() reads that output."""
    message = json.loads(_post(tool_api.url, {'model': 'm', 'tools': _TOOLS, 'messages': _tool_result_turn(content)}))

    assert message['content'] == [{'type': 'text', 'text': FAKE_REPLY}]
    assert message['stop_reason'] == 'end_turn'
    assert tool_api.tool_results() == [expected]


def test_tool_results_ignore_another_tool_use(tool_api: FakeAnthropicServer) -> None:
    """A tool_result for a tool_use the server did not send is not reported."""
    _post(tool_api.url, {'model': 'm', 'tools': _TOOLS, 'messages': _tool_result_turn('other', 'toolu_other')})

    assert tool_api.tool_results() == []


def test_request_without_the_bash_tool_gets_text(tool_api: FakeAnthropicServer) -> None:
    """A request that declares no Bash tool, such as a side query, gets the text turn."""
    message = json.loads(_post(tool_api.url, {'model': 'm', 'tools': [{'name': 'Read'}], 'messages': [_USER_TURN]}))

    assert message['content'] == [{'type': 'text', 'text': FAKE_REPLY}]


def test_server_without_a_command_answers_text() -> None:
    """Without bash_command every request gets the text turn, the Bash tool declared or not."""
    server = FakeAnthropicServer().start()
    try:
        message = json.loads(_post(server.url, {'model': 'm', 'tools': _TOOLS, 'messages': [_USER_TURN]}))
    finally:
        server.stop()

    assert message['content'] == [{'type': 'text', 'text': FAKE_REPLY}]


def _post_in_thread(url: str, answers: list[str]) -> threading.Thread:
    thread = threading.Thread(
        target=lambda: answers.append(_post(url, {'model': 'm', 'messages': [_USER_TURN]})), daemon=True,
    )
    thread.start()
    return thread


def test_held_first_answer_waits_for_release() -> None:
    """The first request waits until release(); answer_held marks its arrival; a later one is not held."""
    server = FakeAnthropicServer(hold=True).start()
    try:
        answers: list[str] = []
        thread = _post_in_thread(server.url, answers)
        assert server.answer_held.wait(10)
        thread.join(0.5)
        assert thread.is_alive()
        assert answers == []

        server.release()
        thread.join(10)

        assert not thread.is_alive()
        assert json.loads(answers[0])['content'] == [{'type': 'text', 'text': FAKE_REPLY}]
        assert json.loads(_post(server.url, {'model': 'm', 'messages': [_USER_TURN]}))['stop_reason'] == 'end_turn'
    finally:
        server.stop()


def test_stop_releases_a_held_answer() -> None:
    """Stopping the server sends a held answer, so a session never waits for a test that failed."""
    server = FakeAnthropicServer(hold=True).start()
    answers: list[str] = []
    thread = _post_in_thread(server.url, answers)
    assert server.answer_held.wait(10)

    server.stop()
    thread.join(10)

    assert not thread.is_alive()
    assert len(answers) == 1
