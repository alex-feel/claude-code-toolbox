"""Guard a Python process a test started against running winget.

A guarded test starts every process with this directory first on PYTHONPATH,
so the interpreter imports this module at startup. When the environment names
a record file, the guard of winget_guard.py beside this file is installed as
soon as the process imports subprocess: every winget attempt of this process
is then recorded there for the test and refused. A process that never
imports subprocess, such as a stand-in program a test runs under a short
timeout, starts as fast as without the guard, because nothing beyond the
modules every interpreter loads is imported until then.
"""

from __future__ import annotations

import os
import sys
from collections.abc import Sequence
from importlib.machinery import ModuleSpec
from importlib.machinery import PathFinder
from importlib.machinery import SourceFileLoader
from types import ModuleType

RECORD_VARIABLE = 'CCT_TEST_WINGET_RECORD'
_GUARD_MODULE = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'winget_guard.py')


def _install_guard() -> None:
    """Load winget_guard.py by its path and guard this interpreter's process starts."""
    import importlib.util

    spec = importlib.util.spec_from_file_location('winget_guard', _GUARD_MODULE)
    if spec is None or spec.loader is None:
        raise ImportError(f'cannot load the winget guard from {_GUARD_MODULE}')
    guard = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(guard)
    guard.install_from_environment()


class _GuardAfterLoad(SourceFileLoader):
    """Loader of subprocess that installs the guard once the module has run."""

    def exec_module(self, module: ModuleType) -> None:
        super().exec_module(module)
        _install_guard()


class _GuardOnSubprocessImport:
    """Meta path finder that hands the import of subprocess to _GuardAfterLoad, once."""

    def find_spec(self, name: str, path: Sequence[str] | None, target: ModuleType | None = None) -> ModuleSpec | None:
        if name != 'subprocess':
            return None
        sys.meta_path.remove(self)
        spec = PathFinder.find_spec(name, path, target)
        if spec is None or not isinstance(spec.loader, SourceFileLoader) or spec.origin is None:
            return spec
        spec.loader = _GuardAfterLoad(name, spec.origin)
        return spec


if os.environ.get(RECORD_VARIABLE):
    if 'subprocess' in sys.modules:
        _install_guard()
    else:
        sys.meta_path.insert(0, _GuardOnSubprocessImport())
