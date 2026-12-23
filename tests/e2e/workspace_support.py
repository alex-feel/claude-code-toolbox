"""Workspaces of the real-binary tests, kept under one swept parent directory.

Every workspace is a directory ``<candidate>/cct-e2e/<name>``. The process
that creates it holds an operating-system file lock on the file
``<candidate>/cct-e2e/<name>.lock`` beside it (never inside it, because the
tests read the workspace's content) for as long as the workspace is in use.
The operating system releases that lock when the owning process exits or is
killed, so a workspace whose lock can be taken has no live owner: a test run
that was interrupted before its cleanup ran left it. Before a process creates
its first workspace under a parent, it removes every such workspace there,
and leaves every workspace whose lock another process (or itself) holds.
"""

from __future__ import annotations

import contextlib
import functools
import os
import shutil
import sys
import uuid
from collections.abc import Callable
from pathlib import Path

if sys.platform == 'win32':
    import msvcrt

    def _lock(handle: int) -> None:
        msvcrt.locking(handle, msvcrt.LK_NBLCK, 1)

    def _unlock(handle: int) -> None:
        os.lseek(handle, 0, os.SEEK_SET)
        msvcrt.locking(handle, msvcrt.LK_UNLCK, 1)

else:
    import fcntl

    def _lock(handle: int) -> None:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)

    def _unlock(handle: int) -> None:
        fcntl.flock(handle, fcntl.LOCK_UN)


PARENT_NAME = 'cct-e2e'
LOCK_SUFFIX = '.lock'

# The parents this process has swept: a process sweeps a parent once, before
# its first workspace there
_swept_parents: set[Path] = set()


class OwnerLock:
    """An exclusive lock on a workspace's lock file, released by the OS when its holder dies."""

    def __init__(self, handle: int) -> None:
        """Wrap an open, locked file handle.

        Args:
            handle: The descriptor of the locked lock file.
        """
        self._handle = handle

    @classmethod
    def acquire(cls, path: Path) -> OwnerLock | None:
        """Take the lock on ``path`` without waiting, creating the file when it is missing.

        A failure to open the lock file propagates as the OSError os.open() raises.

        Args:
            path: The lock file.

        Returns:
            The held lock, or None when another holder has it.
        """
        handle = os.open(path, os.O_RDWR | os.O_CREAT)
        try:
            _lock(handle)
        except OSError:
            os.close(handle)
            return None
        return cls(handle)

    def release(self) -> None:
        """Release the lock and close the file, so the file can be deleted on every platform."""
        try:
            _unlock(self._handle)
        finally:
            os.close(self._handle)


def _lock_path(workspace: Path) -> Path:
    return workspace.parent / f'{workspace.name}{LOCK_SUFFIX}'


def sweep(parent: Path) -> None:
    """Remove every workspace under ``parent`` that no live process owns, with its lock file.

    A workspace without a lock file has no owner either. A workspace or lock
    file that cannot be removed is left as it is.

    Args:
        parent: The parent directory holding the workspaces.
    """
    try:
        entries = [entry for entry in parent.iterdir() if entry.is_dir() and not entry.is_symlink()]
    except OSError:
        return
    for workspace in entries:
        lock_path = _lock_path(workspace)
        try:
            lock = OwnerLock.acquire(lock_path)
        except OSError:
            continue
        if lock is None:
            continue
        shutil.rmtree(workspace, ignore_errors=True)
        lock.release()
        with contextlib.suppress(OSError):
            lock_path.unlink(missing_ok=True)


def _remove_workspace(workspace: Path, lock: OwnerLock) -> None:
    lock.release()
    shutil.rmtree(workspace, ignore_errors=True)
    with contextlib.suppress(OSError):
        _lock_path(workspace).unlink(missing_ok=True)
    # Another process's workspace keeps the parent in place
    with contextlib.suppress(OSError):
        workspace.parent.rmdir()


def create_workspace(candidate: Path) -> tuple[Path, Callable[[], None]]:
    """Create a workspace owned by this process below ``<candidate>/cct-e2e``.

    The first call for a parent sweeps it first (see sweep()). The lock is
    taken before the workspace directory exists, so a sweep in another
    process never sees the workspace without its owner.

    Args:
        candidate: The directory the parent directory lies in.

    Returns:
        The workspace, and the cleanup that releases the lock, removes the
        workspace and its lock file, and removes the parent when that leaves
        it empty.

    Raises:
        OSError: When the parent, the lock file or the workspace cannot be created.
    """
    parent = candidate / PARENT_NAME
    name = uuid.uuid4().hex[:12]
    workspace = parent / name
    while True:
        parent.mkdir(exist_ok=True)
        if parent not in _swept_parents:
            _swept_parents.add(parent)
            sweep(parent)
        try:
            lock = OwnerLock.acquire(_lock_path(workspace))
        except FileNotFoundError:
            # Another process's cleanup removed the emptied parent in between
            continue
        break
    if lock is None:
        raise OSError(f'another process holds the lock of the new workspace {workspace}')
    try:
        workspace.mkdir()
    except OSError:
        lock.release()
        with contextlib.suppress(OSError):
            _lock_path(workspace).unlink(missing_ok=True)
        raise
    return workspace, functools.partial(_remove_workspace, workspace, lock)
