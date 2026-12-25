import sys
from pathlib import Path

import pytest

from pytest_archon.collect import (
    collect_imports_from_path,
    path_to_module,
    recurse_imports,
    resolve_module_or_object_by_path,
    resolve_module_or_object_by_spec,
)


def test_collect_modules(create_testset):
    path = create_testset(("mymodule.py", ""))
    collected = list(name for name, _ in collect_imports_from_path(path, "pkg"))
    assert "pkg.mymodule" in collected


def test_collect_with_system_modules(create_testset):
    path = create_testset(("mymodule.py", "import sys, os"))

    name, imports = next(iter(collect_imports_from_path(path, "pkg")))

    assert name == "pkg.mymodule"
    assert "sys" in imports
    assert "os" in imports


def test_path_to_module():
    assert path_to_module(Path("a/b/./c/d/../e"), Path("a/b/c")) == "d.e"


def test_module_imports_other_module(create_testset):
    path = create_testset(("module.py", ""), ("othermodule.py", "import module"))

    module_names = {i for name, imports in collect_imports_from_path(path, "pkg") for i in imports}

    assert "module" in module_names
    assert "othermodule" not in module_names


def test_module_import_from(create_testset):
    path = create_testset(("module.py", "val = 1"), ("othermodule.py", "from module import val"))

    module_names = {i for name, imports in collect_imports_from_path(path, "pkg") for i in imports}
    assert module_names == {"module"}


def test_module_import_nested_modules(create_testset):
    path = create_testset(
        ("package/__init__.py", ""),
        ("package/module.py", ""),
        ("package/othermodule.py", "import package.module"),
    )

    module_names = {i for name, imports in collect_imports_from_path(path, "package") for i in imports}

    assert "package.module" in module_names
    assert "package.othermodule" not in module_names
    assert "othermodule" not in module_names


def test_relative_imports(create_testset):
    path = create_testset(
        ("package/__init__.py", ""),
        ("package/module.py", "from .importme import val"),
        ("package/importme.py", "val = 1"),
        ("package/sub/__init__.py", ""),
        ("package/sub/deep.py", "from ..importme import val"),
    )

    module_names = {
        i for name, imports in collect_imports_from_path(path / "package", "package") for i in imports
    }

    assert "package.importme" in module_names


def test_relative_imports_in_package_init(create_testset):
    path = create_testset(
        ("package/__init__.py", "from .top import a"),
        ("package/top.py", "a = 1"),
        ("package/sub/__init__.py", "from .mod import b\nfrom ..top import a"),
        ("package/sub/mod.py", "b = 1"),
        ("package/sub/deep/__init__.py", "from .. import mod\nfrom ... import top"),
    )

    collected = dict(collect_imports_from_path(path / "package", "package"))

    assert collected["package"] == {"package.top"}
    assert collected["package.sub"] == {"package.sub.mod", "package.top"}
    assert collected["package.sub.deep"] == {"package.sub.mod", "package.top"}


def test_relative_import_beyond_toplevel_is_skipped(create_testset):
    path = create_testset(
        ("package/__init__.py", ""),
        ("package/module.py", "from .. import nope\nimport socket"),
    )

    collected = dict(collect_imports_from_path(path / "package", "package"))

    assert collected["package.module"] == {"socket"}


def test_namespace_pkgs(create_testset):
    create_testset(
        ("package/__init__.py", ""),
        ("package/initless/module.py", "A=3"),
    )

    res = resolve_module_or_object_by_path("package.initless.module.A")
    assert res == "package.initless.module"


def test_resolve_module_or_object_by_spec():
    res = resolve_module_or_object_by_spec("fnmatch.fnmatch")
    assert res == "fnmatch"


@pytest.mark.parametrize(
    "fqname, expected",
    [
        ("fnmatch.fnmatch", "fnmatch"),
        ("sys.path", "sys"),
        ("concurrent.futures", "concurrent.futures"),
        ("concurrent.futures.Future", "concurrent.futures"),
        ("logging.handlers", "logging.handlers"),
        ("logging.getLogger", "logging"),
        ("os.path", "os.path"),
        ("os.path.join", "os.path"),
        ("collections.abc", "collections.abc"),
        # multiprocessing/process.py exists, which matters on case-insensitive filesystems
        ("multiprocessing.Process", "multiprocessing"),
    ],
)
def test_resolve_module_or_object_by_path(fqname, expected):
    assert resolve_module_or_object_by_path(fqname) == expected


def test_resolve_stdlib_module_of_other_platform():
    missing = "winreg" if sys.platform != "win32" else "fcntl"
    assert resolve_module_or_object_by_path(f"{missing}.something") == missing


def test_recurse_imports():
    all_imports = {"a": ["b", "c"], "b": ["c", "d"], "c": ["e"]}
    res = list(recurse_imports("a", all_imports))

    assert res == [("a", "b"), ("a", "b", "c"), ("a", "b", "c", "e"), ("a", "b", "d"), ("a", "c")]


def test_recurse_imports_does_not_return_to_start():
    all_imports = {"a": ["b"], "b": ["a", "c"], "c": ["b"]}
    assert list(recurse_imports("a", all_imports)) == [("a", "b"), ("a", "b", "c"), ("a", "b", "c", "b")]


def test_collect_skips_files_that_cannot_be_imported(create_testset):
    path = create_testset(
        ("package/__init__.py", ""),
        ("package/broken.py", "print 'python 2'"),
        ("package/directory.py/data.txt", ""),
        # the package wins over the module, like in Python
        ("package/both.py", "import json"),
        ("package/both/__init__.py", "import socket"),
    )

    with pytest.warns(UserWarning, match=r"broken\.py"):
        collected = collect_imports_from_path(path / "package", "package")

    assert sorted((name, *imports) for name, imports in collected) == [
        ("package",),
        ("package.both", "socket"),
    ]


def test_resolve_blocked_module(monkeypatch):
    monkeypatch.setitem(sys.modules, "package.blocked", None)
    assert resolve_module_or_object_by_path("package.blocked") == "package.blocked"
