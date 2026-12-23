"""Offline stand-in for the Anthropic Messages API, for real-binary E2E tests.

A `claude -p` run needs one model turn to complete. FakeAnthropicServer
records the JSON body of every POST /v1/messages request and answers one
assistant text turn, so the binary exits normally and the test can inspect
exactly what it sent: the system prompt, the loaded skills, agents, commands,
rules and output style, and the resumed conversation history.

Two optional behaviors serve tests that act while a session runs:

- ``bash_command``: a request that starts a turn and declares the Bash tool
  is answered with one Bash ``tool_use`` running that command; the request
  that returns its ``tool_result`` is answered with the final text turn, so
  the session runs the tool once and then finishes;
- ``hold``: the first Messages request waits before it is answered until
  the test calls release(), so the session is alive mid-turn, running from
  its binary, for as long as the test needs; ``answer_held`` is set when
  that request has arrived.
"""

from __future__ import annotations

import json
import threading
from collections.abc import Callable
from collections.abc import Iterable
from socketserver import ThreadingMixIn
from typing import Any
from wsgiref.simple_server import WSGIRequestHandler
from wsgiref.simple_server import WSGIServer
from wsgiref.simple_server import make_server

FAKE_REPLY = 'FAKE-OK'

# The name Claude Code gives its shell tool in the tools list of a request
BASH_TOOL = 'Bash'
# The id of the one tool_use the server answers with
TOOL_USE_ID = 'toolu_fake_bash_01'
# Seconds a held answer waits for release() before it is sent anyway, so a
# test that fails before releasing never leaves the session waiting forever
HOLD_LIMIT_SECONDS = 600.0

_WSGIResponse = Callable[[str, list[tuple[str, str]]], Any]


class _ThreadingWSGIServer(ThreadingMixIn, WSGIServer):
    daemon_threads = True


class _QuietHandler(WSGIRequestHandler):
    def log_request(self, code: int | str = '-', size: int | str = '-') -> None:
        del code, size


def _last_turn_message(body: dict[str, Any]) -> dict[str, Any] | None:
    """Return the last user or assistant message of a request.

    Claude Code appends system messages (the environment description) after
    the conversation, so the newest turn is the last message of another role.

    Args:
        body: The request body.

    Returns:
        The message, or None when the request holds none.
    """
    for message in reversed(body.get('messages') or []):
        if isinstance(message, dict) and message.get('role') != 'system':
            return message
    return None


def _tool_result_blocks(message: dict[str, Any]) -> list[dict[str, Any]]:
    """Return the tool_result blocks of a message's content."""
    content = message.get('content')
    if not isinstance(content, list):
        return []
    return [block for block in content if isinstance(block, dict) and block.get('type') == 'tool_result']


def _result_text(block: dict[str, Any]) -> str:
    """Return the text of a tool_result block, whose content is a string or a list of text blocks."""
    content = block.get('content')
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return ''.join(
            str(part.get('text', '')) for part in content if isinstance(part, dict) and part.get('type') == 'text'
        )
    return ''


class FakeAnthropicServer:
    """Record every Messages request and answer it with a text turn, or with one Bash tool call.

    The turn is streamed as SSE when the request asks for streaming and sent
    as plain JSON otherwise. POST /v1/messages/count_tokens returns a fixed
    count; every other request is 404 and is never recorded.
    """

    def __init__(self, reply_text: str = FAKE_REPLY, *, bash_command: str | None = None, hold: bool = False) -> None:
        """Create the server; start() begins serving.

        Args:
            reply_text: The text of every final turn.
            bash_command: When set, the command of the Bash tool_use that
                answers each request starting a turn with the Bash tool
                declared.
            hold: Whether the first Messages request waits for release()
                before it is answered.
        """
        self.reply_text = reply_text
        self.bash_command = bash_command
        self.bodies: list[dict[str, Any]] = []
        # The HTTP headers of each recorded request, lower-case names, in
        # the order of self.bodies; a settings env block that sets
        # ANTHROPIC_CUSTOM_HEADERS shows up here
        self.headers: list[dict[str, str]] = []
        # Set when the held request has arrived; the session waits for its
        # answer from then until release()
        self.answer_held = threading.Event()
        self._released = threading.Event()
        self._hold_pending = hold
        self._hold_lock = threading.Lock()
        self._server = make_server(
            '127.0.0.1', 0, self._app, server_class=_ThreadingWSGIServer, handler_class=_QuietHandler,
        )
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)

    @property
    def url(self) -> str:
        return f'http://127.0.0.1:{self._server.server_address[1]}'

    def start(self) -> FakeAnthropicServer:
        self._thread.start()
        return self

    def stop(self) -> None:
        self.release()
        self._server.shutdown()
        self._server.server_close()

    def release(self) -> None:
        """Let the held answer go out; a no-op when nothing is held."""
        self._released.set()

    def tool_results(self) -> list[str]:
        """Return the text of every tool_result the recorded requests returned for the Bash tool_use.

        Returns:
            One string per recorded request that carried the result, in
            request order.
        """
        results: list[str] = []
        for body in self.bodies:
            message = _last_turn_message(body)
            if message is None:
                continue
            results.extend(
                _result_text(block) for block in _tool_result_blocks(message)
                if block.get('tool_use_id') == TOOL_USE_ID
            )
        return results

    def _app(self, environ: dict[str, Any], start_response: _WSGIResponse) -> Iterable[bytes]:
        if environ.get('REQUEST_METHOD') != 'POST':
            return self._respond(start_response, '404 Not Found', 'text/plain', b'not found')
        path = environ.get('PATH_INFO', '')
        length = int(environ.get('CONTENT_LENGTH') or 0)
        raw = environ['wsgi.input'].read(length) if length else b''
        if path.startswith('/v1/messages/count_tokens'):
            return self._respond_json(start_response, {'input_tokens': 42})
        if path.startswith('/v1/messages'):
            body = json.loads(raw)
            self.bodies.append(body)
            self.headers.append({
                key[5:].lower().replace('_', '-'): str(value)
                for key, value in environ.items()
                if key.startswith('HTTP_')
            })
            self._wait_when_held()
            blocks, stop_reason = self._answer(body)
            if body.get('stream'):
                return self._respond(
                    start_response, '200 OK', 'text/event-stream', self._sse_payload(blocks, stop_reason),
                )
            return self._respond_json(start_response, self._message_json(body.get('model', 'fake'), blocks, stop_reason))
        return self._respond(start_response, '404 Not Found', 'text/plain', b'not found')

    def _wait_when_held(self) -> None:
        """Hold the first Messages request until release(), marking its arrival."""
        with self._hold_lock:
            held = self._hold_pending
            self._hold_pending = False
        if held:
            self.answer_held.set()
            self._released.wait(HOLD_LIMIT_SECONDS)

    def _answer(self, body: dict[str, Any]) -> tuple[list[dict[str, Any]], str]:
        """Return the content blocks and stop reason that answer a request."""
        if self._starts_tool_turn(body):
            tool_use = {
                'type': 'tool_use', 'id': TOOL_USE_ID, 'name': BASH_TOOL,
                'input': {'command': self.bash_command, 'description': 'Run the test probe'},
            }
            return [tool_use], 'tool_use'
        return [{'type': 'text', 'text': self.reply_text}], 'end_turn'

    def _starts_tool_turn(self, body: dict[str, Any]) -> bool:
        """Tell whether a request is answered with the Bash tool_use.

        Args:
            body: The request body.

        Returns:
            True for a request declaring the Bash tool whose newest turn is
            the user's, without a tool_result: the start of a turn, not the
            request that returns the tool's output.
        """
        if self.bash_command is None:
            return False
        tools = body.get('tools') or []
        if not any(isinstance(tool, dict) and tool.get('name') == BASH_TOOL for tool in tools):
            return False
        message = _last_turn_message(body)
        return message is not None and message.get('role') == 'user' and not _tool_result_blocks(message)

    @staticmethod
    def _respond(start_response: _WSGIResponse, status: str, content_type: str, data: bytes) -> list[bytes]:
        start_response(status, [('Content-Type', content_type), ('Content-Length', str(len(data)))])
        return [data]

    def _respond_json(self, start_response: _WSGIResponse, payload: dict[str, Any]) -> list[bytes]:
        return self._respond(start_response, '200 OK', 'application/json', json.dumps(payload).encode('utf-8'))

    @staticmethod
    def _message_json(model: str, blocks: list[dict[str, Any]], stop_reason: str) -> dict[str, Any]:
        return {
            'id': 'msg_fake', 'type': 'message', 'role': 'assistant', 'model': model,
            'content': blocks,
            'stop_reason': stop_reason, 'stop_sequence': None,
            'usage': {'input_tokens': 1, 'output_tokens': 1},
        }

    @staticmethod
    def _block_events(index: int, block: dict[str, Any]) -> list[tuple[str, dict[str, Any]]]:
        """Return the SSE events that stream one content block."""
        start: dict[str, Any]
        if block['type'] == 'tool_use':
            start = {key: block[key] for key in ('type', 'id', 'name')} | {'input': {}}
            delta = {'type': 'input_json_delta', 'partial_json': json.dumps(block['input'])}
        else:
            start = {'type': 'text', 'text': ''}
            delta = {'type': 'text_delta', 'text': block['text']}
        return [
            ('content_block_start', {'type': 'content_block_start', 'index': index, 'content_block': start}),
            ('content_block_delta', {'type': 'content_block_delta', 'index': index, 'delta': delta}),
            ('content_block_stop', {'type': 'content_block_stop', 'index': index}),
        ]

    def _sse_payload(self, blocks: list[dict[str, Any]], stop_reason: str) -> bytes:
        events: list[tuple[str, dict[str, Any]]] = [
            ('message_start', {'type': 'message_start', 'message': {
                'id': 'msg_fake', 'type': 'message', 'role': 'assistant', 'model': 'fake',
                'content': [], 'stop_reason': None, 'stop_sequence': None,
                'usage': {'input_tokens': 1, 'output_tokens': 0},
            }}),
        ]
        for index, block in enumerate(blocks):
            events.extend(self._block_events(index, block))
        events.extend([
            ('message_delta', {
                'type': 'message_delta', 'delta': {'stop_reason': stop_reason, 'stop_sequence': None},
                'usage': {'output_tokens': 1},
            }),
            ('message_stop', {'type': 'message_stop'}),
        ])
        return ''.join(f'event: {name}\ndata: {json.dumps(data)}\n\n' for name, data in events).encode('utf-8')
