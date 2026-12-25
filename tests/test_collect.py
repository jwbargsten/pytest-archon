import importlib
import sys
from importlib.machinery import EXTENSION_SUFFIXES
from pathlib import Path

import pytest

from pytest_archon.collect import (
    collect_imports,
    collect_imports_from_path,
    path_to_module,
    recurse_imports,
    resolve_module_or_object_by_path,
    walk,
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

    # shortest paths first
    assert res == [("a", "b"), ("a", "c"), ("a", "b", "c"), ("a", "b", "d"), ("a", "c", "e")]


def test_recurse_imports_long_chain():
    all_imports = {f"m{i}": {f"m{i + 1}"} for i in range(2000)}
    assert len(list(recurse_imports("m0", all_imports))) == 2000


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


def test_resolve_compiled_modules_and_data_directories(create_testset):
    create_testset(
        ("package/__init__.py", "data = 1"),
        (f"package/_compiled{EXTENSION_SUFFIXES[0]}", ""),
        ("package/data/values.json", ""),
        ("package/namespace/deep/module.py", ""),
    )

    assert resolve_module_or_object_by_path("package._compiled") == "package._compiled"
    assert resolve_module_or_object_by_path("package.data") == "package"
    assert resolve_module_or_object_by_path("package.namespace") == "package.namespace"


def test_collect_notices_changed_files(create_testset):
    path = create_testset(("package/module.py", "import json"))
    assert dict(collect_imports_from_path(path / "package", "package")) == {"package.module": {"json"}}

    create_testset(("package/module.py", "import socket"), ("package/new.py", ""))
    assert dict(collect_imports_from_path(path / "package", "package")) == {
        "package.module": {"socket"},
        "package.new": set(),
    }


@pytest.mark.parametrize("as_object", [False, True])
def test_collect_single_module(create_testset, as_object):
    create_testset(("single_abcz.py", "import socket"), ("sibling_abcz.py", "import json"))
    module = importlib.import_module("single_abcz") if as_object else "single_abcz"

    assert collect_imports(module, walk) == {"single_abcz": {"socket"}}


@pytest.mark.parametrize("module", ["sys", "zipimport"])
def test_collect_module_without_source(module):
    with pytest.raises(ValueError, match=module):
        collect_imports(module, walk)
