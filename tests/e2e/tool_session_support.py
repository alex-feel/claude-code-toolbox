"""Claude Code sessions that run one Bash tool call against the fake Messages API, for E2E tests.

A test that changes something under a running session -- the binary it runs
from, a link to that binary -- or asks what a command the session starts
resolves needs a `claude -p` session that is alive while the test acts,
then runs a Bash tool call and finishes its turn. FakeAnthropicServer
answers the turn with one Bash tool_use and can hold its first answer until
the test releases it; this module gives the session what it needs to run
that tool and stops it whatever the test does:

- tool_session_args(): the tool grant and the model turns. Without
  ``--allowedTools Bash`` a non-interactive session denies the call (it
  lists it under the result's ``permission_denials`` and returns the denial
  as the tool's result), so the command never runs; the call takes two
  model requests, the tool_use answer and the final text, and with
  ``--max-turns 1`` the session stops after the tool, exits 1 and runs no
  Stop hook.
- marker_hooks(): hooks that append the event of each run to a marker file,
  for a settings file or a profile's config.json.
- ToolSession: starts the session without waiting, its standard input
  closed (an open one delays a `claude -p` run while it waits for piped
  input) and its output in files, and kills it, with every process it
  started, when the test leaves the ``with`` block before it ended.

A control session runs the same tool call and hooks with nothing changed
under it, so a denied tool or a quirk of the fake API is told apart from
what a test changed.
"""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import time
from collections.abc import Sequence
from pathlib import Path
from types import TracebackType
from typing import Any
from typing import Self

from tests.e2e import linked_entries_support as support
from tests.e2e.fake_anthropic_api import BASH_TOOL
from tests.e2e.fake_anthropic_api import FakeAnthropicServer

# The model requests a turn with one tool call takes
TOOL_SESSION_TURNS = 2
# Seconds a session may take, below the suite's per-test timeout
SESSION_WAIT_SECONDS = 90.0
_STOP_WAIT_SECONDS = 30.0
_POLL_SECONDS = 0.2

# The hook program: appends the event named in the hook input to the file
# its first argument names
_MARKER_HOOK_SOURCE = '''\
import json
import sys

payload = json.loads(sys.stdin.read() or '{}')
with open(sys.argv[1], 'a', encoding='utf-8') as handle:
    handle.write(json.dumps({'event': payload.get('hook_event_name')}) + '\\n')
'''


def tool_session_args(prompt: str, *extra: str, grant: bool = True) -> list[str]:
    """Return the `claude` arguments of a non-interactive turn that runs one Bash tool call.

    Args:
        prompt: The user prompt.
        extra: Further claude arguments placed after the prompt.
        grant: Whether the Bash tool is allowed; a control without the
            grant shows the call denied.

    Returns:
        The argument list, without the binary itself.
    """
    grant_args = ['--allowedTools', BASH_TOOL] if grant else []
    return [
        '-p', prompt, *extra, *grant_args,
        '--output-format', 'stream-json', '--verbose', '--max-turns', str(TOOL_SESSION_TURNS),
    ]


def marker_hooks(directory: Path, marker: Path, events: Sequence[str]) -> dict[str, Any]:
    """Write the marker hook program and return the settings ``hooks`` object that runs it.

    Args:
        directory: Where the hook program is written.
        marker: The file each hook run appends its event to.
        events: The hook events to run it on, such as ``Stop``.

    Returns:
        The value of the ``hooks`` key of a settings file or config.json.
    """
    script = directory / 'marker_hook.py'
    script.write_text(_MARKER_HOOK_SOURCE, encoding='utf-8')
    command = ' '.join(f'"{path.as_posix()}"' for path in (Path(sys.executable), script, marker))
    return {event: [{'matcher': '', 'hooks': [{'type': 'command', 'command': command}]}] for event in events}


def hook_events(marker: Path) -> list[str]:
    """Return the events the marker hook recorded, oldest first."""
    if not marker.is_file():
        return []
    return [json.loads(line)['event'] for line in marker.read_text(encoding='utf-8').splitlines() if line]


def denied_tools(run: support.ClaudeRun) -> list[str]:
    """Return the name of every tool call the session denied."""
    denials = (run.result or {}).get('permission_denials') or []
    return [str(denial.get('tool_name')) for denial in denials if isinstance(denial, dict)]


class ToolSession:
    """A running session, its output in files, stopped on leaving its ``with`` block."""

    def __init__(
        self,
        argv: list[str],
        *,
        env: dict[str, str],
        cwd: Path,
        server: FakeAnthropicServer,
        output_dir: Path,
    ) -> None:
        """Start the session without waiting for it.

        Args:
            argv: The full command line: claude itself, a copy of it, or a
                launcher that starts it.
            env: The session's environment.
            cwd: Its working directory.
            server: The fake API server it talks to.
            output_dir: Where its standard output and error are written.
        """
        self.argv = argv
        self.server = server
        self._first_body = len(server.bodies)
        output_dir.mkdir(parents=True, exist_ok=True)
        self._stdout = output_dir / 'session-stdout.txt'
        self._stderr = output_dir / 'session-stderr.txt'
        with self._stdout.open('wb') as stdout, self._stderr.open('wb') as stderr:
            self.process = subprocess.Popen(
                argv, cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=stdout, stderr=stderr,
                start_new_session=sys.platform != 'win32',
            )

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_value: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        self.stop()

    def running(self) -> bool:
        """Return True while the session has not exited."""
        return self.process.poll() is None

    def wait_for_held_answer(self, timeout: float = SESSION_WAIT_SECONDS) -> None:
        """Wait until the session's first request reaches the server's held answer.

        Args:
            timeout: Seconds to wait.

        Raises:
            AssertionError: The session exited first, or the request did
                not arrive in time.
        """
        deadline = time.monotonic() + timeout
        while not self.server.answer_held.wait(_POLL_SECONDS):
            if not self.running():
                raise AssertionError(f'the session exited before its request was held\n{self._output()}')
            if time.monotonic() > deadline:
                raise AssertionError(f'no request reached the held answer within {timeout} s\n{self._output()}')

    def wait(self, timeout: float = SESSION_WAIT_SECONDS) -> support.ClaudeRun:
        """Wait for the session to exit and return what it produced.

        Args:
            timeout: Seconds to wait before the session is stopped.

        Returns:
            The parsed run, with the requests the server recorded since the
            session started.

        Raises:
            AssertionError: The session did not exit in time; it is stopped.
        """
        try:
            returncode = self.process.wait(timeout)
        except subprocess.TimeoutExpired:
            self.stop()
            raise AssertionError(f'the session ran longer than {timeout} s\n{self._output()}') from None
        stdout = self._stdout.read_text(encoding='utf-8', errors='replace')
        init, hook_responses, result = support.parse_stream_json(stdout)
        return support.ClaudeRun(
            argv=self.argv, returncode=returncode, stdout=stdout,
            stderr=self._stderr.read_text(encoding='utf-8', errors='replace'),
            bodies=list(self.server.bodies[self._first_body:]), init=init, hook_responses=hook_responses,
            result=result,
        )

    def stop(self) -> None:
        """Release any held answer and kill the session with every process it started, if it still runs."""
        self.server.release()
        if not self.running():
            return
        if sys.platform == 'win32':
            subprocess.run(
                ['taskkill', '/F', '/T', '/PID', str(self.process.pid)], capture_output=True, check=False,
                timeout=_STOP_WAIT_SECONDS,
            )
        else:
            os.killpg(self.process.pid, signal.SIGKILL)
        self.process.wait(_STOP_WAIT_SECONDS)

    def _output(self) -> str:
        stdout = self._stdout.read_text(encoding='utf-8', errors='replace')
        stderr = self._stderr.read_text(encoding='utf-8', errors='replace')
        return f'argv={self.argv!r}\nstdout={stdout[-3000:]!r}\nstderr={stderr[-3000:]!r}'
