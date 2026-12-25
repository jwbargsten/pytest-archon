import pytest

from pytest_archon import archrule


def no_cycle(module, _direct_imports, all_imports):
    stack: list[tuple[str, tuple[str, ...]]] = [(module, (module,))]
    seen = {module}
    while stack:
        current, path = stack.pop()
        for imp in all_imports.get(current, ()):
            if imp == module:
                pytest.fail(
                    f"circular import: {' -> '.join(path + (imp,))}",
                    pytrace=False,
                )
            if imp in seen or imp not in all_imports:
                continue
            seen.add(imp)
            stack.append((imp, path + (imp,)))
    return True


def test_no_circular_dependencies_passes(create_testset):
    create_testset(
        ("acyc/__init__.py", ""),
        ("acyc/a.py", "from acyc import b"),
        ("acyc/b.py", "from acyc import c"),
        ("acyc/c.py", ""),
    )
    (
        archrule("no circular imports")
        .match("acyc*")
        .should(no_cycle)
        .check("acyc", only_toplevel_imports=True)
    )


def test_no_circular_dependencies_detects_cycle(create_testset):
    create_testset(
        ("cyc/__init__.py", ""),
        ("cyc/a.py", "from cyc import b"),
        ("cyc/b.py", "from cyc import a"),
    )
    with pytest.raises(pytest.fail.Exception) as excinfo:
        (
            archrule("no circular imports")
            .match("cyc*")
            .should(no_cycle)
            .check("cyc", only_toplevel_imports=True)
        )
    assert "circular import:" in str(excinfo.value)
    assert "cyc.a" in str(excinfo.value)
    assert "cyc.b" in str(excinfo.value)


def test_function_local_import_breaks_cycle(create_testset):
    create_testset(
        ("loc/__init__.py", ""),
        ("loc/a.py", "from loc import b"),
        (
            "loc/b.py",
            """
            def f():
                from loc import a
                return a
            """,
        ),
    )
    (
        archrule("no circular imports")
        .match("loc*")
        .should(no_cycle)
        .check("loc", only_toplevel_imports=True)
    )
