from __future__ import annotations

import pytest

from pytest_archon.failure import (
    ModelViolation,
    format_failures,
    pop_failures,
    start_collecting,
    stop_collecting,
)
from pytest_archon.rule import archrule


def pytest_configure(config):
    start_collecting(config)


def pytest_unconfigure(config):
    stop_collecting(config)


@pytest.fixture(name="archrule")
def check_fixture():
    return archrule


@pytest.hookimpl(hookwrapper=True, trylast=True)
def pytest_make_collect_report(collector):
    outcome = yield
    # rules can be checked at module level
    report_failures(outcome.get_result())


@pytest.hookimpl(hookwrapper=True, trylast=True)
def pytest_runtest_makereport(item, call):
    outcome = yield
    violation = report_failures(outcome.get_result())

    # pytest's own hook runs after this one and uses excinfo to handle xfail
    if violation:
        call.excinfo = violation


def report_failures(report) -> pytest.ExceptionInfo | None:
    """Add recorded failures to the report.

    Returns the violation if it is the reason that the report failed.
    """
    failures = pop_failures()
    if not failures:
        return None

    longrepr = format_failures(failures)
    if report.failed:
        # do not hide the original exception
        report.sections.append(("Violated rules", longrepr))
        return None

    if report.skipped:
        _, _, reason = report.longrepr
        report.sections.append(("Skipped after violation", reason))

    report.outcome = "failed"
    report.longrepr = longrepr
    try:
        raise ModelViolation(longrepr)
    except ModelViolation:
        return pytest.ExceptionInfo.from_current()
