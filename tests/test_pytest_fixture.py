from pathlib import Path

import pytest_archon


def test_rule_basic(archrule):
    (
        archrule("abc", "def")
        .match("*collect")
        .should_not_import("pytest_archon.failure")
        .check("pytest_archon")
    )


def test_rule_fail(pytester):
    pytester.makepyfile(
        """
        import pytest_archon

        def test_rule_fail(archrule):
            (
                archrule("abc", "def")
                .match("*collect")
                .should_not_import("importl*")
                .check(pytest_archon)
            )
    """
    )
    result = pytester.runpytest()
    result.assert_outcomes(failed=1)
    result.stdout.fnmatch_lines("FAILED Rule 'abc':")


def test_rule_fail_without_plugin(pytester, monkeypatch):
    monkeypatch.setenv("PYTEST_DISABLE_PLUGIN_AUTOLOAD", "1")
    monkeypatch.setenv("PYTHONPATH", str(Path(pytest_archon.__file__).parents[1]))
    pytester.makepyfile(
        """
        import pytest
        from pytest_archon import archrule

        def test_violation():
            archrule("abc").match("*").should_not_import("importl*", "ast").check("pytest_archon")

        def test_no_candidates():
            with pytest.raises(AssertionError, match="NO CANDIDATES MATCHED"):
                archrule("abc").match("nope").should_not_import("x").check("pytest_archon")

        def test_success():
            archrule("abc").match("*").should_not_import("nope").check("pytest_archon")
    """
    )
    result = pytester.runpytest_subprocess()
    result.assert_outcomes(failed=1, passed=2)
    result.stdout.fnmatch_lines(["*FORBIDDEN import importlib*", "*FORBIDDEN import ast*"])


VIOLATE_RULE = """
import pytest
from pytest_archon import archrule

def violate_rule():
    archrule("abc").match("*.collect").should_not_import("ast").check("pytest_archon")
"""


def test_exception_after_violation_is_reported(pytester):
    pytester.makepyfile(
        VIOLATE_RULE
        + """
def test_error():
    violate_rule()
    raise RuntimeError("REAL ERROR")

def test_skip():
    violate_rule()
    pytest.skip("SKIP REASON")
"""
    )
    result = pytester.runpytest()
    result.assert_outcomes(failed=2)
    result.stdout.fnmatch_lines(
        [
            "*_ test_error _*",
            "E * RuntimeError: REAL ERROR",
            "FAILED Rule 'abc':",
            "*_ test_skip _*",
            "FAILED Rule 'abc':",
            "*SKIP REASON*",
        ]
    )


def test_xfail_is_decided_by_pytest(pytester):
    pytester.makepyfile(
        VIOLATE_RULE
        + """
@pytest.mark.xfail
def test_xfail():
    violate_rule()

@pytest.mark.xfail(strict=True, raises=AssertionError)
def test_xfail_strict():
    violate_rule()

@pytest.mark.xfail(raises=ValueError)
def test_xfail_other_exception():
    violate_rule()
"""
    )
    pytester.runpytest().assert_outcomes(xfailed=2, failed=1)
    pytester.runpytest("--runxfail").assert_outcomes(failed=3)
    pytester.runpytest("-p", "no:skipping").assert_outcomes(failed=3)


def test_violation_during_collection_is_reported_for_the_module(pytester):
    pytester.makepyfile(
        test_a=VIOLATE_RULE
        + """
violate_rule()

@pytest.mark.skip
def test_skipped():
    pass
""",
        test_b="def test_innocent(): pass",
    )
    result = pytester.runpytest("--continue-on-collection-errors")
    result.assert_outcomes(errors=1, passed=1)
    result.stdout.fnmatch_lines(["*ERROR collecting test_a.py*", "FAILED Rule 'abc':"])
