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
