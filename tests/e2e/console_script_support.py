"""Console scripts installed from wheels built on the fly, for E2E tests.

A test that needs a real program on the machine -- a hook program found on
PATH, a stub release of Claude Code -- builds a wheel declaring the program
as a console script and installs it offline with uv into a virtual
environment of its own. uv writes a console script the way it writes any
installed tool's entry point: a native launcher executable on Windows, an
executable script with a shebang elsewhere.
"""

from __future__ import annotations

import base64
import hashlib
import os
import subprocess
import sys
import zipfile
from pathlib import Path

# Seconds one uv command may take; uv works offline here, so this bounds a hang
_UV_TIMEOUT_SECONDS = 120


def _record_row(name: str, data: bytes) -> str:
    """Return the RECORD row of one wheel member."""
    digest = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b'=').decode('ascii')
    return f'{name},sha256={digest},{len(data)}'


def build_wheel(directory: Path, distribution: str, modules: dict[str, str], console_scripts: dict[str, str]) -> Path:
    """Build a pure-Python wheel of top-level modules and console scripts.

    Args:
        directory: Where the wheel is written.
        distribution: The distribution name, a valid module name.
        modules: Module file name (``name.py``) to its source.
        console_scripts: Console script name to its ``module:function`` target.

    Returns:
        The wheel's path.
    """
    dist_info = f'{distribution}-0.0.0.dist-info'
    entry_points = ''.join(f'{name} = {target}\n' for name, target in console_scripts.items())
    members = {
        **modules,
        f'{dist_info}/METADATA': f'Metadata-Version: 2.1\nName: {distribution}\nVersion: 0.0.0\n',
        f'{dist_info}/WHEEL': 'Wheel-Version: 1.0\nGenerator: e2e\nRoot-Is-Purelib: true\nTag: py3-none-any\n',
        f'{dist_info}/entry_points.txt': f'[console_scripts]\n{entry_points}',
    }
    rows = [_record_row(name, text.encode('utf-8')) for name, text in members.items()]
    rows.append(f'{dist_info}/RECORD,,')
    wheel = directory / f'{distribution}-0.0.0-py3-none-any.whl'
    with zipfile.ZipFile(wheel, 'w') as archive:
        for name, text in members.items():
            archive.writestr(name, text)
        archive.writestr(f'{dist_info}/RECORD', '\n'.join(rows) + '\n')
    return wheel


class ConsoleScriptEnvironment:
    """A virtual environment of the test interpreter that wheels are installed into offline."""

    def __init__(self, directory: Path, uv: str) -> None:
        """Create the environment.

        Args:
            directory: An empty directory for the environment and uv's cache.
            uv: The uv executable, resolved by the caller while PATH still
                names it.
        """
        self._directory = directory
        self._uv = uv
        self._env = {key: value for key, value in os.environ.items() if key != 'VIRTUAL_ENV'}
        self._env.update({'UV_CACHE_DIR': str(directory / 'uv-cache'), 'UV_PYTHON_DOWNLOADS': 'never'})
        venv = directory / 'venv'
        self.scripts = venv / ('Scripts' if sys.platform == 'win32' else 'bin')
        self._python = self.scripts / ('python.exe' if sys.platform == 'win32' else 'python')
        directory.mkdir(parents=True, exist_ok=True)
        self._run([uv, 'venv', str(venv), '--python', sys.executable, '--no-config'])

    def install(self, wheel: Path) -> None:
        """Install a wheel into the environment without network access.

        Args:
            wheel: The wheel to install.
        """
        self._run([self._uv, 'pip', 'install', '--python', str(self._python), '--offline', '--no-config', str(wheel)])

    def executable(self, program: str) -> Path:
        """Return the path of an installed console script.

        Args:
            program: The console script's name.

        Returns:
            The native launcher on Windows, the script elsewhere.
        """
        executable = self.scripts / (f'{program}.exe' if sys.platform == 'win32' else program)
        assert executable.is_file(), sorted(path.name for path in self.scripts.iterdir())
        return executable

    def _run(self, command: list[str]) -> None:
        completed = subprocess.run(
            command, cwd=self._directory, env=self._env, capture_output=True, text=True, check=False,
            timeout=_UV_TIMEOUT_SECONDS,
        )
        assert completed.returncode == 0, f'{command}\n{completed.stdout}\n{completed.stderr}'
