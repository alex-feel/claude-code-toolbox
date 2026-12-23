"""Re-run, in one process, the test files that hold a test an earlier run left unsettled.

Run from the repository root:

    uv run python tests/rerun_unsettled.py [--junit PATH] [pytest arguments...]

The script collects the suite's node ids with ``pytest --collect-only -q`` and
compares them with the JUnit XML file an earlier run wrote with ``--junitxml``
(``.pytest_cache/full-run.xml`` by default). A collected test is settled when
the file holds at least one testcase for it and none of its testcases carries a
``failure`` or ``error`` element; a skipped test is settled. A test that failed,
errored, or never started is unsettled, and every file holding one is run again
in a single pytest process, in collection order, with the remaining arguments
passed to that run. The script exits with that run's return code, with 0 when
every collected test is settled, and with 2 when it can give no verdict: the
JUnit file cannot be read, the collection fails, or the collection lists no
test id.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
import xml.etree.ElementTree as ET
from collections.abc import Iterable
from pathlib import Path

DEFAULT_JUNIT_PATH = Path('.pytest_cache') / 'full-run.xml'
NO_VERDICT_EXIT_CODE = 2


def junit_name(node_id: str) -> tuple[str, str]:
    """Return the ``(classname, name)`` pair pytest's JUnit writer gives a node id.

    Args:
        node_id: A pytest node id such as ``tests/test_a.py::TestB::test_c[x]``.

    Returns:
        The classname (the file as a dotted path without ``.py``, followed by
        any classes) and the test name with its parameters.
    """
    path, bracket, parameters = node_id.partition('[')
    names = path.split('::')
    file_name = names[0].replace('/', '.')
    names[0] = file_name.removesuffix('.py')
    names[-1] += bracket + parameters
    return '.'.join(names[:-1]), names[-1]


def settled_tests(junit_path: Path) -> set[tuple[str, str]]:
    """Return the ``(classname, name)`` pairs of the tests a JUnit file shows settled.

    The ``OSError`` of a file that cannot be read and the ``ET.ParseError`` of
    one that is not well-formed XML reach the caller.

    Args:
        junit_path: The JUnit XML file a pytest run wrote.

    Returns:
        Every pair with at least one testcase and no testcase holding a
        ``failure`` or ``error`` element.
    """
    seen: set[tuple[str, str]] = set()
    unsettled: set[tuple[str, str]] = set()
    for testcase in ET.parse(junit_path).iter('testcase'):
        key = (testcase.get('classname', ''), testcase.get('name', ''))
        seen.add(key)
        if testcase.find('failure') is not None or testcase.find('error') is not None:
            unsettled.add(key)
    return seen - unsettled


def collected_node_ids(collect_output: str) -> list[str]:
    """Return the node ids ``pytest --collect-only -q`` printed.

    Args:
        collect_output: The standard output of the collection run.

    Returns:
        The node ids in collection order: the lines holding ``::`` before the
        first blank line, which separates the listing from the summary.
    """
    node_ids: list[str] = []
    for line in collect_output.splitlines():
        if not line.strip():
            break
        if '::' in line:
            node_ids.append(line)
    return node_ids


def unsettled_files(node_ids: Iterable[str], settled: set[tuple[str, str]]) -> dict[str, int]:
    """Return each file that holds an unsettled test, with its number of unsettled tests.

    Args:
        node_ids: The collected node ids, in collection order.
        settled: The settled ``(classname, name)`` pairs.

    Returns:
        The files in collection order, each mapped to how many of its tests
        are unsettled.
    """
    files: dict[str, int] = {}
    for node_id in node_ids:
        if junit_name(node_id) not in settled:
            file_name = node_id.split('::', 1)[0]
            files[file_name] = files.get(file_name, 0) + 1
    return files


def main(argv: list[str] | None = None) -> int:
    """Re-run the files holding an unsettled test and return the exit code.

    Args:
        argv: The command-line arguments; ``sys.argv[1:]`` when omitted.

    Returns:
        The re-run's return code, 0 when nothing is unsettled, or 2 when the
        JUnit file cannot be read, the collection fails, or the collection
        lists no test id.
    """
    parser = argparse.ArgumentParser(
        description='Re-run in one process the test files that hold a test the earlier run did not pass or skip.',
    )
    parser.add_argument(
        '--junit',
        type=Path,
        default=DEFAULT_JUNIT_PATH,
        help=f'JUnit XML file the earlier run wrote with --junitxml (default: {DEFAULT_JUNIT_PATH.as_posix()})',
    )
    options, pytest_arguments = parser.parse_known_args(argv)
    junit_path: Path = options.junit

    try:
        settled = settled_tests(junit_path)
    except (OSError, ET.ParseError) as exc:
        print(f'Cannot read the JUnit XML file {junit_path}: {exc}', file=sys.stderr)
        return NO_VERDICT_EXIT_CODE

    collection = subprocess.run(
        [sys.executable, '-m', 'pytest', '--collect-only', '-q'],
        capture_output=True,
        text=True,
        check=False,
    )
    if collection.returncode != 0:
        print(collection.stdout, end='')
        print(collection.stderr, end='', file=sys.stderr)
        print(f'Collecting the test suite failed with exit code {collection.returncode}.', file=sys.stderr)
        return NO_VERDICT_EXIT_CODE

    node_ids = collected_node_ids(collection.stdout)
    if not node_ids:
        print(
            'Collecting the test suite listed no test id, so nothing can be compared with the JUnit XML file; '
            'a verbosity option in addopts or PYTEST_ADDOPTS changes the listing.',
            file=sys.stderr,
        )
        return NO_VERDICT_EXIT_CODE

    files = unsettled_files(node_ids, settled)
    if not files:
        print(f'Every collected test passed or was skipped in {junit_path}; nothing to re-run.')
        return 0

    print(
        f'Re-running {len(files)} test file(s) that hold {sum(files.values())} test(s) '
        f'without a pass or skip in {junit_path}:',
    )
    for file_name in files:
        print(file_name)
    sys.stdout.flush()
    return subprocess.run([sys.executable, '-m', 'pytest', *pytest_arguments, *files], check=False).returncode


if __name__ == '__main__':
    raise SystemExit(main())
