"""Tests for tests/rerun_unsettled.py, the re-run of the test files an earlier run left unsettled.

The pure functions are tested against JUnit XML files written by hand. The
acceptance tests build tiny projects in a pytester directory, run pytest on
them as a subprocess (with pytest-xdist where the scenario needs worker
processes), and then start the helper as a child process in that directory,
the way it runs from the repository root.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest

from tests.rerun_unsettled import collected_node_ids
from tests.rerun_unsettled import junit_name
from tests.rerun_unsettled import settled_tests
from tests.rerun_unsettled import unsettled_files

HELPER = Path(__file__).parent / 'rerun_unsettled.py'
DEFAULT_JUNIT = '.pytest_cache/full-run.xml'
PARALLEL_OPTIONS = ('-n', '2', '--dist', 'loadfile', '--max-worker-restart', '0')
HEADER_PATTERN = re.compile(r'^Re-running (\d+) test file\(s\) that hold (\d+) test\(s\) without a pass or skip in (.+):$')
RUN_LOG = 'pytest-runs.log'
SUBPROCESS_TIMEOUT = 90

# Records every pytest session the controller starts in the inner directory, one line each, so a
# test can tell which runs the helper started; xdist workers carry ``workerinput`` and are skipped.
RUN_LOGGING_CONFTEST = f'''
from pathlib import Path


def pytest_configure(config):
    if hasattr(config, 'workerinput'):
        return
    with (Path(str(config.rootpath)) / {RUN_LOG!r}).open('a', encoding='utf-8') as log:
        log.write(' '.join(config.invocation_params.args) + '\\n')
'''

PASSING_FILE = '''
def test_one():
    pass


def test_two():
    pass
'''

FAILS_ON_A_WORKER = '''
import os


def test_one():
    assert 'PYTEST_XDIST_WORKER' not in os.environ


def test_two():
    pass
'''

CRASHES_ITS_WORKER = '''
import os


def test_one():
    if 'PYTEST_XDIST_WORKER' in os.environ:
        os._exit(3)


def test_two():
    pass
'''

ALWAYS_FAILS = '''
def test_one():
    assert False


def test_two():
    pass
'''

CLASS_AND_PARAMETERS = '''
import pytest


class TestGroup:
    def test_method(self):
        pass


@pytest.mark.parametrize('value', [1, 2], ids=['a::b[c]', 'plain'])
def test_parametrized(value):
    assert value


@pytest.mark.skip(reason='settled by a skip')
def test_skipped():
    pass
'''


def _junit(*testcases: str) -> str:
    body = ''.join(testcases)
    return f'<?xml version="1.0" encoding="utf-8"?><testsuites><testsuite name="pytest">{body}</testsuite></testsuites>'


def _case(classname: str, name: str, child: str = '') -> str:
    return f'<testcase classname="{classname}" name="{name}" time="0.001">{child}</testcase>'


class TestJunitName:
    """The JUnit name of a node id is the one pytest's JUnit writer gives it."""

    def test_module_function(self) -> None:
        assert junit_name('tests/test_a.py::test_x') == ('tests.test_a', 'test_x')

    def test_method_of_a_class(self) -> None:
        assert junit_name('tests/sub/test_a.py::TestK::test_m') == ('tests.sub.test_a.TestK', 'test_m')

    def test_parameters_holding_brackets_and_separators(self) -> None:
        assert junit_name('test_a.py::TestK::test_p[a::b[c]]') == ('test_a.TestK', 'test_p[a::b[c]]')


class TestSettledTests:
    """A test is settled when it has a testcase and none of its testcases failed or errored."""

    def test_passed_and_skipped_are_settled_failure_and_error_are_not(self, tmp_path: Path) -> None:
        junit = tmp_path / 'run.xml'
        junit.write_text(
            _junit(
                _case('test_a', 'test_pass'),
                _case('test_a', 'test_skip', '<skipped message="s" />'),
                _case('test_a', 'test_fail', '<failure message="f" />'),
                _case('test_a', 'test_error', '<error message="e" />'),
                _case('test_a.TestK', 'test_m'),
                _case('test_a', 'test_p[a::b[c]]'),
            ),
            encoding='utf-8',
        )

        assert settled_tests(junit) == {
            ('test_a', 'test_pass'),
            ('test_a', 'test_skip'),
            ('test_a.TestK', 'test_m'),
            ('test_a', 'test_p[a::b[c]]'),
        }

    def test_a_test_with_one_failing_testcase_among_passing_ones_is_unsettled(self, tmp_path: Path) -> None:
        junit = tmp_path / 'run.xml'
        junit.write_text(
            _junit(_case('test_a', 'test_x'), _case('test_a', 'test_x', '<error message="teardown" />')),
            encoding='utf-8',
        )

        assert settled_tests(junit) == set()


class TestCollectedNodeIds:
    """The node ids are the listing collect-only prints before its summary."""

    def test_reads_the_listing_up_to_the_blank_line(self) -> None:
        output = 'test_a.py::test_x\ntest_b.py::TestK::test_p[a::b]\n\n2 tests collected in 0.01s\nnoise::after\n'

        assert collected_node_ids(output) == ['test_a.py::test_x', 'test_b.py::TestK::test_p[a::b]']


class TestUnsettledFiles:
    """A file is unsettled when one of its collected tests is not settled."""

    def test_failed_errored_and_absent_tests_make_their_files_unsettled_in_collection_order(self) -> None:
        node_ids = [
            'tests/test_c.py::test_absent',
            'tests/test_a.py::test_pass',
            'tests/test_a.py::TestK::test_failed',
            'tests/test_b.py::test_pass',
            'tests/test_b.py::test_skipped',
            'tests/test_d.py::test_p[a::b[c]]',
            'tests/test_d.py::test_q',
        ]
        settled = {
            ('tests.test_a', 'test_pass'),
            ('tests.test_b', 'test_pass'),
            ('tests.test_b', 'test_skipped'),
            ('tests.test_d', 'test_q'),
        }

        assert unsettled_files(node_ids, settled) == {
            'tests/test_c.py': 1,
            'tests/test_a.py': 1,
            'tests/test_d.py': 1,
        }
        assert list(unsettled_files(node_ids, settled)) == ['tests/test_c.py', 'tests/test_a.py', 'tests/test_d.py']

    def test_every_settled_test_leaves_nothing(self) -> None:
        settled = {('test_a', 'test_x'), ('test_a.TestK', 'test_p[a::b[c]]')}

        assert unsettled_files(['test_a.py::test_x', 'test_a.py::TestK::test_p[a::b[c]]'], settled) == {}


@pytest.fixture
def project(pytester: pytest.Pytester, monkeypatch: pytest.MonkeyPatch) -> pytest.Pytester:
    """Return a pytester directory whose pytest sessions are recorded and run outside any xdist worker."""
    for variable in ('PYTEST_XDIST_WORKER', 'PYTEST_XDIST_WORKER_COUNT', 'PYTEST_XDIST_TESTRUNUID', 'PYTEST_ADDOPTS'):
        monkeypatch.delenv(variable, raising=False)
    pytester.makeconftest(RUN_LOGGING_CONFTEST)
    return pytester


def _run_pytest(project: pytest.Pytester, *arguments: str) -> pytest.RunResult:
    return project.run(sys.executable, '-m', 'pytest', *arguments, timeout=SUBPROCESS_TIMEOUT)


def _run_helper(project: pytest.Pytester, *arguments: str) -> pytest.RunResult:
    return project.run(sys.executable, str(HELPER), *arguments, timeout=SUBPROCESS_TIMEOUT)


def _header(result: pytest.RunResult) -> re.Match[str]:
    match = HEADER_PATTERN.match(result.outlines[0]) if result.outlines else None
    assert match, result.outlines + result.errlines
    return match


def _listed_files(result: pytest.RunResult) -> list[str]:
    return result.outlines[1 : 1 + int(_header(result).group(1))]


def _logged_runs(project: pytest.Pytester) -> list[str]:
    log = project.path / RUN_LOG
    return log.read_text(encoding='utf-8').splitlines() if log.exists() else []


def _reset_run_log(project: pytest.Pytester) -> None:
    (project.path / RUN_LOG).unlink(missing_ok=True)


class TestRerunAfterAParallelRun:
    """The helper re-runs, in one process, only the files a parallel run left unsettled."""

    def test_a_test_failing_only_on_a_worker_reruns_its_file_alone(self, project: pytest.Pytester) -> None:
        project.makepyfile(test_a=FAILS_ON_A_WORKER, test_b=PASSING_FILE, test_c=PASSING_FILE)
        first = _run_pytest(project, *PARALLEL_OPTIONS, f'--junitxml={DEFAULT_JUNIT}')
        assert first.ret == 1, first.outlines

        result = _run_helper(project, '-q')

        assert result.ret == 0, result.outlines + result.errlines
        assert _listed_files(result) == ['test_a.py']
        assert _header(result).group(2) == '1'
        assert result.parseoutcomes() == {'passed': 2}

    def test_a_crashed_worker_gets_its_file_rerun(self, project: pytest.Pytester) -> None:
        project.makepyfile(test_a=CRASHES_ITS_WORKER, test_b=PASSING_FILE, test_c=PASSING_FILE)
        first = _run_pytest(project, *PARALLEL_OPTIONS, f'--junitxml={DEFAULT_JUNIT}')
        assert first.ret != 0, first.outlines

        result = _run_helper(project, '-q')

        assert result.ret == 0, result.outlines + result.errlines
        assert 'test_a.py' in _listed_files(result)
        outcomes = result.parseoutcomes()
        assert outcomes.get('passed', 0) >= 2
        assert 'failed' not in outcomes

    def test_files_the_run_never_started_are_rerun(self, project: pytest.Pytester) -> None:
        project.makepyfile(test_a=PASSING_FILE, test_b=PASSING_FILE, test_c=PASSING_FILE)
        first = _run_pytest(project, 'test_a.py', f'--junitxml={DEFAULT_JUNIT}')
        assert first.ret == 0, first.outlines

        result = _run_helper(project, '-q')

        assert result.ret == 0, result.outlines + result.errlines
        assert _listed_files(result) == ['test_b.py', 'test_c.py']
        assert result.parseoutcomes() == {'passed': 4}

    def test_a_clean_run_reruns_nothing(self, project: pytest.Pytester) -> None:
        project.makepyfile(test_a=CLASS_AND_PARAMETERS, test_b=PASSING_FILE, test_c=PASSING_FILE)
        first = _run_pytest(project, *PARALLEL_OPTIONS, f'--junitxml={DEFAULT_JUNIT}')
        assert first.ret == 0, first.outlines
        _reset_run_log(project)

        result = _run_helper(project, '-q')

        assert result.ret == 0, result.outlines + result.errlines
        assert result.outlines == [
            f'Every collected test passed or was skipped in {Path(DEFAULT_JUNIT)}; nothing to re-run.',
        ]
        assert _logged_runs(project) == ['--collect-only -q']

    def test_a_test_failing_in_every_run_gives_the_reruns_exit_code(self, project: pytest.Pytester) -> None:
        project.makepyfile(test_a=ALWAYS_FAILS, test_b=PASSING_FILE)
        first = _run_pytest(project, *PARALLEL_OPTIONS, f'--junitxml={DEFAULT_JUNIT}')
        assert first.ret == 1, first.outlines

        result = _run_helper(project, '-q')

        assert result.ret == 1, result.outlines + result.errlines
        assert _listed_files(result) == ['test_a.py']
        assert result.parseoutcomes() == {'failed': 1, 'passed': 1}

    def test_a_named_junit_file_and_extra_arguments_reach_the_rerun(self, project: pytest.Pytester) -> None:
        project.makepyfile(test_a=PASSING_FILE, test_b=PASSING_FILE, test_c=PASSING_FILE)
        first = _run_pytest(project, 'test_a.py', '--junitxml=reports/partial.xml')
        assert first.ret == 0, first.outlines
        _reset_run_log(project)

        result = _run_helper(project, '--junit', 'reports/partial.xml', '-q', '-k', 'two')

        assert result.ret == 0, result.outlines + result.errlines
        assert _header(result).group(3) == str(Path('reports/partial.xml'))
        assert _listed_files(result) == ['test_b.py', 'test_c.py']
        assert result.parseoutcomes() == {'passed': 2, 'deselected': 2}
        assert _logged_runs(project) == ['--collect-only -q', '-q -k two test_b.py test_c.py']


class TestListingWithoutTestIds:
    """A collection that lists no test id gives no verdict instead of reading as a clean run."""

    def test_a_verbosity_option_in_addopts_stops_the_helper(self, project: pytest.Pytester) -> None:
        project.makeini('[pytest]\naddopts = -q\n')
        project.makepyfile(test_a=PASSING_FILE)
        first = _run_pytest(project, f'--junitxml={DEFAULT_JUNIT}')
        assert first.ret == 0, first.outlines
        _reset_run_log(project)

        result = _run_helper(project)

        assert result.ret == 2, result.outlines + result.errlines
        assert result.outlines == []
        assert any('listed no test id' in line for line in result.errlines), result.errlines
        assert _logged_runs(project) == ['--collect-only -q']


class TestUnreadableJunitFile:
    """A JUnit file that is missing or not XML stops the helper before any pytest run."""

    def test_a_missing_file(self, project: pytest.Pytester) -> None:
        project.makepyfile(test_a=PASSING_FILE)

        result = _run_helper(project)

        assert result.ret == 2
        assert result.outlines == []
        assert any(str(Path(DEFAULT_JUNIT)) in line for line in result.errlines), result.errlines
        assert _logged_runs(project) == []

    def test_an_unparseable_file(self, project: pytest.Pytester) -> None:
        project.makepyfile(test_a=PASSING_FILE)
        broken = project.path / 'broken.xml'
        broken.write_text('<testsuites><testcase', encoding='utf-8')

        result = _run_helper(project, '--junit', 'broken.xml')

        assert result.ret == 2
        assert result.outlines == []
        assert any('Cannot read the JUnit XML file broken.xml' in line for line in result.errlines), result.errlines
        assert _logged_runs(project) == []
