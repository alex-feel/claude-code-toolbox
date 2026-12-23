"""Tests of the real-binary test workspaces kept under one swept parent directory.

A workspace lives in ``<candidate>/cct-e2e/<name>`` and is owned through an
operating-system file lock on ``<candidate>/cct-e2e/<name>.lock``. The tests
drive the parent inside tmp_path and use a child Python process as the live
owner another test session would be.
"""

from __future__ import annotations

import subprocess
import sys
import time
from collections.abc import Iterator
from pathlib import Path

import pytest

from tests.e2e import workspace_support

REPOSITORY_ROOT = Path(__file__).resolve().parents[2]

# The child takes the lock exactly as a workspace owner does, reports the
# outcome, and holds the lock until it is killed
_HOLDER_CODE = (
    'import sys\n'
    'from pathlib import Path\n'
    'from tests.e2e.workspace_support import OwnerLock\n'
    'lock = OwnerLock.acquire(Path(sys.argv[1]))\n'
    "print('held' if lock is not None else 'refused', flush=True)\n"
    'sys.stdin.read()\n'
)


@pytest.fixture
def lock_holder() -> Iterator[list[subprocess.Popen[str]]]:
    """Collect the child processes a test starts; at teardown kill those still running and close their pipes."""
    children: list[subprocess.Popen[str]] = []
    try:
        yield children
    finally:
        for child in children:
            if child.poll() is None:
                child.kill()
            child.communicate(timeout=30)


def _hold_lock(lock_path: Path, children: list[subprocess.Popen[str]]) -> subprocess.Popen[str]:
    child = subprocess.Popen(
        [sys.executable, '-c', _HOLDER_CODE, str(lock_path)],
        cwd=REPOSITORY_ROOT,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    )
    children.append(child)
    assert child.stdout is not None
    assert child.stdout.readline().strip() == 'held'
    return child


def _wait_for_release(lock_path: Path) -> None:
    """Wait until the operating system has released a killed holder's lock.

    The interpreter of a virtual environment on Windows is a launcher that
    starts the base interpreter as its child, which exits shortly after the
    launcher is killed, so the release can follow wait() by a moment.
    """
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        lock = workspace_support.OwnerLock.acquire(lock_path)
        if lock is not None:
            lock.release()
            return
        time.sleep(0.05)
    pytest.fail(f'the lock {lock_path} is still held 30 seconds after its holder was killed')


def _stale_workspace(parent: Path, name: str, *, with_lock_file: bool) -> Path:
    workspace = parent / name
    (workspace / 'home' / '.claude').mkdir(parents=True)
    (workspace / 'home' / '.claude' / 'settings.json').write_text('{}', encoding='utf-8')
    if with_lock_file:
        (parent / f'{name}{workspace_support.LOCK_SUFFIX}').write_text('', encoding='utf-8')
    return workspace


def test_workspace_is_a_child_of_the_one_parent(tmp_path: Path) -> None:
    """A workspace is created below <candidate>/cct-e2e, beside its lock file."""
    candidate = tmp_path / 'candidate'
    candidate.mkdir()
    workspace, cleanup = workspace_support.create_workspace(candidate)
    try:
        parent = candidate / workspace_support.PARENT_NAME
        assert workspace.parent == parent
        assert workspace.is_dir()
        assert (parent / f'{workspace.name}{workspace_support.LOCK_SUFFIX}').is_file()
        assert [path.name for path in candidate.iterdir()] == [workspace_support.PARENT_NAME]
    finally:
        cleanup()


def test_sweep_removes_workspaces_without_a_live_owner(tmp_path: Path) -> None:
    """Before the first workspace, a workspace whose lock nobody holds goes, with its lock file."""
    parent = tmp_path / workspace_support.PARENT_NAME
    parent.mkdir()
    unlocked = _stale_workspace(parent, 'aaaaaaaaaaaa', with_lock_file=True)
    lockless = _stale_workspace(parent, 'bbbbbbbbbbbb', with_lock_file=False)

    workspace, cleanup = workspace_support.create_workspace(tmp_path)
    try:
        assert not unlocked.exists()
        assert not lockless.exists()
        assert sorted(path.name for path in parent.iterdir()) == sorted(
            [workspace.name, f'{workspace.name}{workspace_support.LOCK_SUFFIX}'],
        )
    finally:
        cleanup()


def test_sweep_keeps_a_workspace_a_live_process_owns_until_it_dies(
    tmp_path: Path, lock_holder: list[subprocess.Popen[str]],
) -> None:
    """A held lock keeps its workspace; once the owner is killed, the next sweep removes it."""
    parent = tmp_path / workspace_support.PARENT_NAME
    parent.mkdir()
    owned = _stale_workspace(parent, 'cccccccccccc', with_lock_file=False)
    lock_path = parent / f'{owned.name}{workspace_support.LOCK_SUFFIX}'
    owner = _hold_lock(lock_path, lock_holder)

    workspace, cleanup = workspace_support.create_workspace(tmp_path)
    try:
        assert owned.is_dir()
        assert (owned / 'home' / '.claude' / 'settings.json').is_file()
        assert lock_path.is_file()

        owner.kill()
        owner.wait(timeout=30)
        _wait_for_release(lock_path)
        workspace_support.sweep(parent)

        assert not owned.exists()
        assert not lock_path.exists()
        assert workspace.is_dir()
    finally:
        cleanup()


def test_cleanup_removes_the_workspace_its_lock_file_and_the_emptied_parent(tmp_path: Path) -> None:
    """The caller's cleanup leaves nothing of the workspace behind."""
    workspace, cleanup = workspace_support.create_workspace(tmp_path)
    (workspace / 'project').mkdir()
    (workspace / 'project' / 'file.txt').write_text('content', encoding='utf-8')
    parent = workspace.parent
    assert parent.is_dir()

    cleanup()

    assert not workspace.exists()
    assert not (parent / f'{workspace.name}{workspace_support.LOCK_SUFFIX}').exists()
    assert not parent.exists()
    assert tmp_path.is_dir()


def test_two_workspaces_of_one_process_coexist(tmp_path: Path) -> None:
    """A process's own workspaces count as owned, and the parent stays until the last cleanup."""
    first, first_cleanup = workspace_support.create_workspace(tmp_path)
    second, second_cleanup = workspace_support.create_workspace(tmp_path)
    try:
        assert first != second
        workspace_support.sweep(first.parent)
        assert first.is_dir()
        assert second.is_dir()

        first_cleanup()
        assert not first.exists()
        assert second.is_dir()
        assert second.parent.is_dir()
    finally:
        second_cleanup()
    assert not second.parent.exists()
