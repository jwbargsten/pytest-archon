import re
import sys
from functools import partial

import pytest

import pytest_archon
from pytest_archon import archrule
from pytest_archon.failure import Failure, pop_failures
from pytest_archon.plugin import format_failures


def test_rule_basic():
    (archrule("basic rule").match("*.collect").should_not_import("pytest_archon.rule").check(pytest_archon))


def test_rule_exclusion():
    (
        archrule("rule exclusion")
        .exclude("pytest_archon")
        .match("*")
        .exclude("pytest_archon.plugin")
        .should_not_import("pytest_archon.rule")
        .check("pytest_archon")
    )


def test_rule_exclusion_regex():
    (
        archrule("rule exclusion", use_regex=True)
        .exclude(r"^pytest_archon$")
        .match(".*")
        .exclude(r"^pytest_archon\..lugin")
        .should_not_import(r"^pytest\warchon\.rule$")
        .check("pytest_archon")
    )


def test_rule_should_import():
    (
        archrule("rule exclusion")
        .match("pytest_archon.plugin")
        .should_import("pytest_archon.rule")
        .check(pytest_archon)
    )


def test_rule_should_check_predicate1():
    def have_more_than_2_deps(m, di, ai):
        return len(di) > 2

    (archrule("rule exclusion").match("pytest_archon.rule").should(have_more_than_2_deps).check(pytest_archon))


def test_rule_should_check_predicate2():
    def have_collect_import(m, di, ai):
        return "pytest_archon.collect" in di

    (archrule("rule exclusion").match("pytest_archon.rule").should(have_collect_import).check(pytest_archon))


def test_failing_predicate(create_testset):
    def not_include_module_b(m, di, ai):
        return "abcz.moduleB" not in di

    create_testset(
        ("abcz/__init__.py", ""),
        ("abcz/moduleA.py", "import abcz.moduleB"),
    )
    (archrule("rule constraint").match("abcz.moduleA").should(not_include_module_b).check("abcz"))

    failures = pop_failures()
    longrepr = format_failures(failures)

    assert failures

    assert "FAILED Rule 'rule constraint':" in longrepr
    assert "- module 'abcz.moduleA' VIOLATED constraint 'not_include_module_b'" in longrepr


def test_rule_should_import_list():
    (
        archrule("rule exclusion")
        .match("pytest_archon.plugin")
        .should_import("pytest_archon.rule", "pytest")
        .check(pytest_archon)
    )


def test_toplevel_imports_only():
    (
        archrule("rule exclusion")
        .match("pytest_archon.plugin")
        .should_import("pytest_archon.rule")
        .check(pytest_archon, only_toplevel_imports=True)
    )


def test_only_direct():
    (
        archrule("rule exclusion")
        .match("pytest_archon.plugin")
        .should_not_import("pytest_archon.collect")
        .check("pytest_archon", only_direct_imports=True)
    )


def test_transitive_dependency_succeeds(create_testset):
    create_testset(
        ("abcz/__init__.py", ""),
        ("abcz/moduleA.py", "import abcz.moduleB"),
        ("abcz/moduleB.py", "import abcz.moduleC"),
        ("abcz/moduleC.py", "import abcz.moduleD"),
        ("abcz/moduleD.py", ""),
    )
    archrule("rule exclusion").match("abcz.moduleA").should_import("abcz.moduleD").check("abcz")


def test_transitive_dependency_via_may_import_succeeds(create_testset):
    # may_import does not protect against forbidden imports from transitive dependencies
    create_testset(
        ("abcz/__init__.py", ""),
        ("abcz/moduleA.py", "import abcz.moduleB"),
        ("abcz/moduleB.py", "import abcz.moduleC"),
        ("abcz/moduleC.py", "import abcz.moduleD"),
        ("abcz/moduleD.py", ""),
    )
    (
        archrule("rule exclusion")
        .match("abcz.moduleA")
        .may_import("abcz.moduleC")
        .should_not_import("abcz.moduleD")
        .check("abcz")
    )
    failures = pop_failures()
    assert len(failures) == 1
    assert re.search(r"abcz\.moduleA.*has FORBIDDEN import abcz\.moduleD", failures[0].reason)


def test_bug_may_import_allows_other_modules_pt1(create_testset):
    create_testset(
        ("abcz/__init__.py", ""),
        ("abcz/common/util.py", "import abcz.app\nimport abcz.common.date"),
        ("abcz/common/date.py", ""),
        ("abcz/app.py", ""),
    )

    (
        archrule("common has no dependencies")
        .match("abcz.common*")
        .should_not_import("abcz*")
        .may_import("abcz.common*")
        .check("abcz")
    )
    failures = pop_failures()
    assert len(failures) == 1
    assert re.search(r"abcz\.common\.util.*has FORBIDDEN import abcz\.app", failures[0].reason)


def test_bug_may_import_allows_other_modules_pt2(create_testset):
    create_testset(
        ("abcz/__init__.py", ""),
        ("abcz/common/util.py", "import abcz.app"),
        ("abcz/app.py", ""),
    )

    (archrule("common has no dependencies").match("abcz.common*").should_not_import("abcz*").check("abcz"))
    failures = pop_failures()
    assert len(failures) == 1
    assert re.search(r"abcz\.common\.util.*has FORBIDDEN import abcz\.app", failures[0].reason)


def test_bug_may_import_allows_other_modules_pt3(create_testset):
    create_testset(
        ("abcz/__init__.py", ""),
        ("abcz/common/util.py", "import abcz.app\nimport abcz.common.date"),
        ("abcz/common/date.py", ""),
        ("abcz/app.py", ""),
    )

    (archrule("common has no dependencies").match("abcz.common*").should_not_import("abcz*").check("abcz"))
    failures = pop_failures()
    assert len(failures) == 2
    assert any(
        re.search(r"abcz\.common\.util.*has FORBIDDEN import abcz\.app", failure.reason)
        for failure in failures
    )
    assert any(
        re.search(r"abcz\.common\.util.*has FORBIDDEN import abcz\.common\.date", failure.reason)
        for failure in failures
    )


def test_required_transitive_dependency_fails(create_testset):
    create_testset(
        ("abcz/__init__.py", ""),
        ("abcz/moduleA.py", "import abcz.moduleB"),
        ("abcz/moduleB.py", "import abcz.moduleC"),
        ("abcz/moduleC.py", ""),
    )
    (archrule("rule exclusion").match("abcz.moduleA").should_import("abcz.moduleD").check("abcz"))

    failures = pop_failures()
    longrepr = format_failures(failures)

    assert failures

    assert "FAILED Rule 'rule exclusion':" in longrepr
    assert (
        "- module 'abcz.moduleA' is missing REQUIRED imports matching glob pattern /abcz.moduleD/" in longrepr
    )


def test_forbidden_transitive_dependency_fails(create_testset):
    create_testset(
        ("abcz/__init__.py", ""),
        ("abcz/moduleA.py", "import abcz.moduleB"),
        ("abcz/moduleB.py", "import abcz.moduleC"),
        ("abcz/moduleC.py", "import abcz.moduleD"),
        ("abcz/moduleD.py", ""),
    )
    (archrule("rule exclusion").match("abcz.moduleA").should_not_import("abcz.moduleD").check("abcz"))

    failures = pop_failures()
    longrepr = format_failures(failures)

    assert failures
    assert longrepr
    assert "FAILED Rule 'rule exclusion':" in longrepr
    assert "- module 'abcz.moduleA' has FORBIDDEN import" in longrepr
    assert "abcz.moduleD (matched by glob pattern /abcz.moduleD/)" in longrepr
    assert "abcz.moduleA ↣ abcz.moduleB ↣ abcz.moduleC ↣ abcz.moduleD" in longrepr


def test_resolution_non_existing_module(create_testset):
    create_testset(
        ("abcz/__init__.py", ""),
        ("abcz/moduleA.py", "import abcz.moduleB"),
        ("abcz/moduleB.py", "from i_do_not_exist import i_also_do_not_exist\nimport abcz.moduleC"),
        ("abcz/moduleC.py", ""),
    )
    archrule("rule exclusion").match("abcz.moduleA").should_import("abcz.moduleC").check("abcz")


def test_check_subpackage_follows_imports_through_toplevel_package(create_testset):
    create_testset(
        ("abcz/__init__.py", ""),
        ("abcz/sub/__init__.py", ""),
        ("abcz/sub/moduleA.py", "import abcz.moduleB"),
        ("abcz/subother.py", "import socket"),
        ("abcz/moduleB.py", "import socket"),
    )
    rule = archrule("no sockets").match("*").should_not_import("socket")

    rule.check("abcz.sub")
    # only modules in abcz.sub are candidates
    assert [f.path for f in pop_failures()] == [("abcz.sub.moduleA", "abcz.moduleB", "socket")]

    rule.check("abcz.sub", only_direct_imports=True)
    assert not pop_failures()

    with pytest.raises(ModuleNotFoundError):
        rule.check("abcz.nope")

    # the checked code is only read, not executed
    assert "abcz" not in sys.modules


def test_check_namespace_package_with_several_locations(create_testset, tmp_path, monkeypatch):
    create_testset(
        ("one/nsabcz/first/moduleA.py", "import nsabcz.second.moduleB"),
        ("two/nsabcz/second/moduleB.py", "import socket"),
    )
    monkeypatch.syspath_prepend(str(tmp_path / "two"))
    monkeypatch.syspath_prepend(str(tmp_path / "one"))
    rule = archrule("no sockets").match("*").should_not_import("socket")

    rule.check("nsabcz")
    assert {f.path[0] for f in pop_failures()} == {"nsabcz.first.moduleA", "nsabcz.second.moduleB"}

    rule.check("nsabcz.second")
    assert {f.path[0] for f in pop_failures()} == {"nsabcz.second.moduleB"}


def test_module_in_cycle_does_not_import_itself(create_testset):
    create_testset(
        ("abcz/__init__.py", ""),
        ("abcz/moduleA.py", "import abcz.moduleB"),
        ("abcz/moduleB.py", "import abcz.moduleA"),
    )
    rule = archrule("cycle").match("abcz.moduleA")

    rule.should_not_import("abcz.moduleA").check("abcz")
    assert not pop_failures()

    rule.should_import("abcz.moduleA").check("abcz")
    assert len(pop_failures()) == 1


def test_predicate_gets_all_imports_with_only_direct_imports(create_testset):
    create_testset(
        ("abcz/__init__.py", ""),
        ("abcz/util.py", ""),
        ("abcz/moduleA.py", "import abcz.util"),
    )

    def is_used(module, direct_imports, all_imports):
        return any(module in imports for imports in all_imports.values())

    archrule("used").match("abcz.util").should(is_used).check("abcz", only_direct_imports=True)
    assert not pop_failures()


def test_violation_is_recorded_once_for_overlapping_patterns():
    archrule("overlap").match("*.collect", "pytest_archon.*").should_not_import("ast").check(
        "pytest_archon", only_direct_imports=True
    )
    assert len(pop_failures()) == 1


def test_predicate_without_name():
    predicate = partial(lambda expected, m, di, ai: expected in di, "nope")
    archrule("partial").match("*.collect").should(predicate).check("pytest_archon")
    assert "functools.partial" in pop_failures()[0].reason


def test_format_failures_groups_rules_and_shows_comment():
    failures = [
        Failure("r1", "why\nnot", "reason 1", ("a", "b")),
        Failure("r2", None, "reason 2", ("a", "c")),
        Failure("r1", "why\nnot", "reason 1", ("a", "d", "b")),
    ]
    assert format_failures(failures).splitlines() == [
        "FAILED Rule 'r1':",
        "  why",
        "  not",
        "- reason 1",
        "    from a ↣ b",
        "    from a ↣ d ↣ b",
        "FAILED Rule 'r2':",
        "- reason 2",
        "    from a ↣ c",
    ]
