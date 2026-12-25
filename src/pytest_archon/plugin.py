import pytest
from _pytest._code.code import ExceptionInfo

from pytest_archon.failure import format_failures, pop_failures, start_collecting, stop_collecting
from pytest_archon.rule import archrule

from _pytest.skipping import xfailed_key


def pytest_configure(config):
    start_collecting(config)


def pytest_unconfigure(config):
    stop_collecting(config)


@pytest.fixture(name="archrule")
def check_fixture():
    return archrule


@pytest.hookimpl(hookwrapper=True, trylast=True)
def pytest_runtest_makereport(item, call):
    outcome = yield
    report = outcome.get_result()

    failures = pop_failures()

    if failures and item._store[xfailed_key]:
        report.outcome = "skipped"
        report.wasxfail = item._store[xfailed_key].reason
        return

    longrepr = format_failures(failures)
    if longrepr:
        report.longrepr = longrepr
        report.outcome = "failed"

    if failures:
        try:
            raise AssertionError(report.longrepr)
        except AssertionError:
            excinfo = ExceptionInfo.from_current()
        call.excinfo = excinfo
