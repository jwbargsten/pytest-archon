# pytest-archon

[![build_and_test](https://github.com/jwbargsten/pytest-archon/actions/workflows/tests.yml/badge.svg)](https://github.com/jwbargsten/pytest-archon/actions/workflows/tests.yml)

`pytest-archon` is a little tool that helps you structure (large) Python projects. This
tool allows you to define architectural boundaries in your code, also known as
_forbidden dependencies_.

Explicitly defined architectural boundaries helps you keep your code in shape. It avoids
the creation of circular dependencies. New people on the project are made aware of the
structure through a simple set of rules, instead of lore.

## Installation

The simple way:

```sh
pip install pytest-archon
```

## Usage

_pytest-archon_ can be used to define architectural boundaries from (unit) tests.
Because they're tests, they can be closely tied to the actual application.

You can use _pytest-archon_ in tests by simply importing the `archrule` function. Using
this function you can construct import tests:

```python
from pytest_archon import archrule


def test_rule_basic():
    (
        archrule("name", comment="some comment")
        .match("pytest_archon.col*")
        .exclude("pytest_archon.colgate")
        .should_not_import("pytest_archon.import_finder")
        .should_import("pytest_archon.core*")
        .check("pytest_archon")
    )
```

The plugin also provides `archrule` as a fixture, so you can use it without the import:

```python
def test_rule_with_fixture(archrule):
    archrule("name").match("packageX.*").should_not_import("packageY").check("packageX")
```

- To match the modules and constraints,
  [fnmatch](https://docs.python.org/3/library/fnmatch.html) syntax is used (the
  default). You can also use
  [regular expressions](https://docs.python.org/3/library/re.html#regular-expression-syntax)
  by supplying the `use_regex=True` argument to `archrule()`. Example: `archrule(..., use_regex=True).match(...)`.
- `.exclude()` is optional
- `.should_import()` and `.should_not_import()` can be combined and can occur multiple
  times.
- `.may_import()` can be used in combination with `.should_not_import()`.
- `.check()` needs a package, either as module object or as string. For a subpackage, e.g.
  `.check("packageX.sub")`, only modules in that subpackage are checked, but their
  transitive imports are followed through the whole top-level package (`packageX`). If
  `packageX` is a namespace package, that includes all installed packages in the namespace.
- Files that cannot be parsed are skipped with a warning.

Violations are collected and reported by the pytest plugin, so one test can report more than
one violated rule. If the plugin is not loaded, `check()` raises an `AssertionError` instead.

The `check()` method can have a few optional parameters, that alter the way the checks
are performed.

- Without parameters, the whole file is checked for imports. So imports done in
  functions and methods are also found. Transitive dependencies are also checked
- Option `only_toplevel_imports=True` will only check for toplevel imports. Conditional
  imports and import in functions and methods are ignored.
- `skip_type_checking=True` will check all imports, but skip imports defined in
  `if typing.TYPE_CHECKING` blocks.
- `only_direct_imports=True` will only check for imports performed by the module
  directly and will not check transitive imports.
- If `only_toplevel_imports=True` is set, `skip_type_checking=True` has no effect.
- Options can be combined.

|                              | Check toplevel imports | Check `TYPE_CHECKING` imports | Check conditional imports, and imports in functions and methods | Check transitive imports |
| ---------------------------- | :--------------------: | :---------------------------: | :-------------------------------------------------------------: | :----------------------: |
| no options enabled           |           ✓            |               ✓               |                                ✓                                |            ✓             |
| `skip_type_checking=True`    |           ✓            |               ✗               |                                ✓                                |            ✓             |
| `only_toplevel_imports=True` |           ✓            |               ✗               |                                ✗                                |            ✓             |
| `only_direct_imports=True`   |           ✓            |               ✓               |                                ✓                                |            ✗             |

### Limitations

- `import packageX.sub.mod` also runs `packageX/sub/__init__.py`. Imports done there are not
  attributed to the importing module.
- Namespace packages (without `__init__.py`) are supported, also if they are split over several
  directories. The old `pkgutil.extend_path` style is not: only the first directory is read.
- Dynamic imports (`importlib.import_module("x")`, `__import__("x")`) are not detected.
- `skip_type_checking=True` only recognises `if TYPE_CHECKING` and `if <module>.TYPE_CHECKING`,
  not combinations like `if TYPE_CHECKING and ...`.
- Regular expressions match anywhere in the module name, use `^` and `$` to match all of it. Glob
  patterns always match the whole name.

## Example

### Domain model has no dependencies

```python
def test_domain():
    # test if the domain model does not import other submodules
    # (the domain model should be standing on its own and be used by other modules)
    (
        archrule("domain", comment="domain does not import any other submodules")
        # "packageX.domain*" would also match e.g. packageX.domain_utils
        .match("packageX.domain", "packageX.domain.*")
        .should_not_import("packageX", "packageX.*")
        .may_import("packageX.domain", "packageX.domain.*")
        .check("packageX")
    )
```

### Ban imports

```python
def test_portable_sqlalchemy():
    (
        archrule("portable_sqlalchemy", comment="Use only portable SQLAlchemy types, not dialect-specific ones")
        .match("*")
        .should_not_import("sqlalchemy.dialects.postgresql")
        .should_not_import("sqlalchemy.dialects.mysql")
        .should_not_import("sqlalchemy.dialects.oracle")
        .should_not_import("sqlalchemy.dialects.mssql")
        .should_not_import("sqlalchemy.dialects.sqlite")
        .check("my_module")
    )
```

### `util` module is used at more than one place

You can also supply custom constraints as predicate functions.

If you, for example, have a common or util module, you might want to make sure that it
is used at least at two places (otherwise it would not make sense to have a separate
module).

```python
from pytest_archon import archrule


def test_utils_are_shared():
    def have_at_least_two_users(util_module, direct_imports, all_imports):
        # iterate through all imports and find modules using the util_module in question
        users = [k for k, v in all_imports.items() if util_module in v]
        # return True if at least two modules use the util_module
        return len(users) >= 2

    archrule("util_is_shared").match("pkg.util").should(have_at_least_two_users).check("pkg")
```

### Detect circular imports

A custom predicate can also walk the transitive import graph. The example below
fails the test if any module in the `mypkg` package transitively imports itself,
and reports the cycle path:

```python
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


def test_no_circular_dependencies():
    (
        archrule("no circular imports")
        .match("mypkg*")
        .should(no_cycle)
        .check("mypkg", only_toplevel_imports=True)
    )
```

Using `only_toplevel_imports=True` mirrors what Python's import machinery
actually evaluates at module load time, so cycles broken by function-local
imports are correctly ignored.

## See also

The blog post [How to tame your Python codebase](https://bargsten.org/wissen/how-to-tame-your-python-codebase/) is also a good overview.

## Similar projects

- [Archunit](https://www.archunit.org/) (Java)
- [Dependency Cruiser](https://github.com/sverweij/dependency-cruiser) (Javascript)
- [import-linter](https://github.com/seddonym/import-linter) (Python)
- [pytestarch](https://pypi.org/project/pytestarch/) (Python)
- [Maintain A Clean Architecture With Dependency Rules - sourcery.ai](https://sourcery.ai/blog/dependency-rules/)
  (Python)
- [GitHub - zyskarch/pytestarch: Test framework for software architecture based on imports between modules.](https://github.com/zyskarch/pytestarch) (Python)
