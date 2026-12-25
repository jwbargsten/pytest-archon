from __future__ import annotations

import ast
import os
import re
import sys
import warnings
from collections import deque
from functools import lru_cache
from importlib.machinery import EXTENSION_SUFFIXES, SOURCE_SUFFIXES
from importlib.util import find_spec, resolve_name
from logging import getLogger
from pathlib import Path
from types import ModuleType
from typing import Callable, Dict, Iterable, Iterator, Sequence, Set

from pytest_archon.core_modules import core_modules

# https://docs.djangoproject.com/en/4.1/_modules/django/utils/module_loading/
# https://stackoverflow.com/questions/54325116/can-i-handle-imports-in-an-abstract-syntax-tree
# https://bugs.python.org/issue38721
# https://github.com/0cjs/sedoc/blob/master/lang/python/importers.md


Walker = Callable[[ast.Module], Iterator[ast.AST]]
ImportMap = Dict[str, Set[str]]

MODULE_SUFFIXES = (*SOURCE_SUFFIXES, *EXTENSION_SUFFIXES)

logger = getLogger(__name__)


def collect_imports(package: str | ModuleType, walker: Walker) -> ImportMap:
    """Collect the imports of all modules in the top-level package of ``package``.

    Transitive imports can leave a subpackage, so its own modules are not enough.
    A module outside of a package is collected on its own.
    """
    if isinstance(package, ModuleType):
        package = package.__name__

    toplevel_package = package.partition(".")[0]
    spec = find_spec(toplevel_package)
    if not spec:
        raise ModuleNotFoundError(f"Could not find the module {package!r}", name=package)

    all_imports: ImportMap = {}
    if spec.submodule_search_locations:
        # a namespace package can have more than one location
        for path in spec.submodule_search_locations:
            path_imports: ImportMap = {}
            for name, imports in collect_imports_from_path(Path(path), toplevel_package, walker):
                if name in path_imports:
                    raise KeyError(f"WTF? duplicate module {name}")
                path_imports[name] = {imp for imp in imports if imp != name}
            # like in Python, the first location wins
            all_imports = path_imports | all_imports
    elif spec.has_location and spec.origin and spec.origin.endswith(".py"):
        for name, imports in collect_imports_from_file(Path(spec.origin), toplevel_package, walker):
            all_imports[name] = {imp for imp in imports if imp != name}
    else:
        raise ValueError(f"Cannot check {package!r}, it has no Python source file ({spec.origin})")

    # find_spec would import the parent packages of a subpackage
    if not any(name == package or name.startswith(f"{package}.") for name in all_imports):
        raise ModuleNotFoundError(f"Could not find the module {package!r}", name=package)
    return all_imports


def walk(node: ast.AST) -> Iterator[ast.AST]:
    return ast.walk(node)


def walk_runtime(node: ast.AST) -> Iterator[ast.AST]:
    """Skip TYPE_CHECKING markers.

    The check if pretty rudimentary:
    it checks for if statements with either TYPE_CHECKING or
    <somemod>.TYPECHECKING in the expression.
    """
    todo = deque([node])
    while todo:
        node = todo.popleft()
        if type_checking_clause(node):
            # the else branch is executed at runtime
            todo.extend(node.orelse)
        else:
            todo.extend(ast.iter_child_nodes(node))
            yield node


def walk_toplevel(node: ast.Module) -> Iterator[ast.AST]:
    yield from node.body


def collect_imports_from_path(
    path: Path, package: str, walker: Walker = walk
) -> frozenset[tuple[str, frozenset[str]]]:
    py_files = {py_file for py_file in Path(path).glob("**/*.py") if py_file.is_file()}
    # like in Python, the package foo/__init__.py wins over the module foo.py
    shadowed = {py_file for py_file in py_files if py_file.with_suffix("") / "__init__.py" in py_files}
    file_states = frozenset((py_file, *stat_file(py_file)) for py_file in py_files - shadowed)
    return _collect_imports_from_files(file_states, path, package, walker)


def stat_file(py_file: Path) -> tuple[int, int]:
    stat = py_file.stat()
    return stat.st_mtime_ns, stat.st_size


@lru_cache(maxsize=2048)
def _collect_imports_from_files(
    file_states: frozenset[tuple[Path, int, int]], path: Path, package: str, walker: Walker
) -> frozenset[tuple[str, frozenset[str]]]:
    """The modification times and sizes are only there to notice changed files."""
    return frozenset(
        module
        for py_file, _, _ in file_states
        for module in collect_imports_from_file(py_file, path_to_module(py_file, path, package), walker)
    )


def collect_imports_from_file(
    py_file: Path, module_name: str, walker: Walker
) -> Iterator[tuple[str, frozenset[str]]]:
    """Yield the module and its imports, or nothing if the file cannot be parsed."""
    try:
        tree = ast.parse(py_file.read_bytes(), filename=str(py_file))
    except (SyntaxError, ValueError) as ex:
        warnings.warn(f"Skipping {py_file}, it cannot be parsed: {ex}", stacklevel=2)
        return
    parent_package = module_name if py_file.stem == "__init__" else module_name.rpartition(".")[0]
    yield module_name, frozenset(extract_imports_ast(walker(tree), parent_package))


def path_to_module(module_path: Path, base_path: Path, package=None) -> str:
    rel_path = module_path.relative_to(base_path)

    if package:
        parts = [package]
    else:
        parts = []
    parts.extend(rel_path.parent.parts)

    if rel_path.stem != "__init__":
        parts.append(rel_path.stem)
    module = ".".join(parts)
    # some very basic sanitation
    return re.sub(r"\.+", ".", module)


def extract_imports_ast(nodes: Iterator[ast.AST], package: str, resolve=True) -> Iterator[str]:
    for node in nodes:
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield alias.name
        elif isinstance(node, ast.ImportFrom):
            for alias in node.names:
                try:
                    fqname = resolve_import_from(alias.name, node.module, package=package, level=node.level)
                except ImportError:
                    logger.warning(
                        f"Skipping relative import of {alias.name} in package {package!r}:"
                        " it goes beyond the top-level package."
                    )
                    continue
                if resolve:
                    try:
                        yield resolve_module_or_object_by_path(fqname)
                    except (ModuleNotFoundError, ValueError):
                        logger.warning(
                            f"Could not determine if {fqname} is a module or function."
                            " Assuming it is a module."
                        )
                        yield fqname
                else:
                    yield fqname


def type_checking_clause(node: ast.AST) -> bool:
    return isinstance(node, ast.If) and (
        (isinstance(node.test, ast.Name) and node.test.id == "TYPE_CHECKING")
        or (isinstance(node.test, ast.Attribute) and node.test.attr == "TYPE_CHECKING")
    )


def resolve_import_from(
    name: str, module: str | None = None, package: str | None = None, level: int = 0
) -> str:
    """Resolve ``from <module> import <name>`` to a full name.

    ``package`` is the package containing the importing module. For an
    ``__init__.py`` that is the package itself.
    """
    prefix = resolve_name("." * level + (module or ""), package)
    return prefix if name == "*" else f"{prefix}.{name}"


def resolve_module_or_object_by_path(fqname: str) -> str:
    if "." not in fqname:
        return fqname

    parts = fqname.split(".")
    head = parts[0]
    parent_name = ".".join(parts[:-1])

    # taken from importlib.util.find_spec
    if fqname in sys.modules:
        module = sys.modules[fqname]
        if module is None:
            # the import is blocked
            return fqname
        try:
            spec = module.__spec__
        except AttributeError:
            raise ValueError(f"{fqname}.__spec__ is not set") from None
        else:
            if spec is None:
                raise ValueError(f"{fqname}.__spec__ is None")
            return fqname

    spec = find_spec(head)
    if not spec:
        if head in core_modules():
            # stdlib module that is not available here, e.g. winreg on Linux
            return parent_name
        raise ModuleNotFoundError(f"could not find the module {head} to resolve {fqname}", name=head)

    has_no_submodules = (
        not hasattr(spec, "submodule_search_locations") or spec.submodule_search_locations is None
    )
    if len(parts) == 2 and has_no_submodules:
        # we have from a import b with a being a.py, is that possible:
        # a package without directories, just one file? I assume yes for now
        return head

    if has_no_submodules:
        if parent_name in sys.modules:
            # a module that pretends to be a submodule, e.g. os.path
            return parent_name
        raise ModuleNotFoundError(f"could not find the module {head} to resolve {fqname}", name=head)

    assert spec.submodule_search_locations
    for base_path in spec.submodule_search_locations:
        parent_dir = os.path.join(base_path, *parts[1:-1])
        if not os.path.isdir(parent_dir):
            continue
        # os.path.exists would find user.py for User on case-insensitive filesystems
        entries = os.listdir(parent_dir)
        is_module = any(f"{parts[-1]}{suffix}" in entries for suffix in MODULE_SUFFIXES)
        # a directory without any modules only contains data
        if is_module or (parts[-1] in entries and contains_modules(os.path.join(parent_dir, parts[-1]))):
            # we have a module
            return fqname
    # we imported an object, return "parent"
    return parent_name


def contains_modules(directory: str) -> bool:
    return any(path.name.endswith(MODULE_SUFFIXES) for path in Path(directory).rglob("*"))


def recurse_imports(module: str, all_imports: ImportMap) -> Iterable[Sequence[str]]:
    """Yield the path to each direct and transitive import, shortest paths first."""
    seen = {module}
    todo = deque([(module,)])
    while todo:
        path = todo.popleft()
        for imp in sorted(all_imports.get(path[-1], ())):
            if imp == module:
                # an import cycle, a module does not import itself
                continue
            new_path = path + (imp,)
            yield new_path
            if imp not in seen:
                seen.add(imp)
                todo.append(new_path)
