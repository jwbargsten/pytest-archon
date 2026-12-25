# Bug hunt: pytest-archon

Reviewed on 2026-12-25 at commit `1415df2`: all of `src/`, `tests/`, the README, and the packaging and tooling files.
The findings describe that commit, including its line numbers.

**Status (branch `claude/fix-import-resolution`).** Fixed: all high, medium and low findings, and T5.
For M4, standalone modules are rejected with a clear error, because there is no use case for them. The limits listed
under Low are now documented in the README. H4 was fixed along with H2, because the
H2 fix would otherwise have exposed stdlib imports such as `from multiprocessing import Process` to it. Python 3.8 and 3.9
are no longer supported, so the bundled module lists are gone. D1 to D7 and T2 to T7
are fixed as well. T1 is not a bug: `make test` never installs anything, by design. The tests also pass with pytest
7.2.0, 7.4 and 8.

**Method.** I read the code, then ran a small throwaway package or test file against each suspicion. Everything is
reproduced unless marked *(by reading)*. Environment: macOS, Python 3.15.3, pytest 9.2.0. Some checks were repeated on
Python 3.9.6. Linux, Windows and Python 3.8 were not tested, and mypy and the package build were not run.

**Baseline.** All 44 tests pass with the plugin registered. None of the bugs below is caught by the suite.

## Overview

The worst failure for this tool is a rule that passes although the architecture is violated. H1 to H4 all do that.

| ID | Severity | Finding | Effect |
| --- | --- | --- | --- |
| [H1](#h1) | High | Relative imports in a subpackage's `__init__.py` resolve one level too high | Missed and false violations |
| [H2](#h2) | High | `from concurrent import futures` is recorded as `concurrent` on Python 3.10+ | Missed violations |
| [H3](#h3) | High | `skip_type_checking` also skips the `else` branch | Missed violations |
| [H4](#h4) | High | Class names are mistaken for modules on case-insensitive filesystems | Missed violations |
| [H5](#h5) | High | An archon failure hides the test's real exception | Lost error information |
| [M1](#m1) | Medium | `KeyError` in the report hook aborts the whole pytest run | Crash |
| [M2](#m2) | Medium | `--runxfail` and `xfail(raises=...)` are ignored | Wrong test outcome |
| [M3](#m3) | Medium | Without the plugin, violated rules pass silently | Missed violations |
| [M4](#m4) | Medium | `check()` accepts single modules and builtins, then scans the wrong directory | Wrong results |
| [M5](#m5) | Medium | Only the first portion of a namespace package is scanned | Missed violations |
| [M6](#m6) | Medium | `check("pkg.sub")` does not follow imports that leave `pkg.sub` | Missed violations |
| [M7](#m7) | Medium | In an import cycle a module counts as importing itself | Missed and false violations |
| [M8](#m8) | Medium | `only_direct_imports` strips `all_imports` for predicates | False violations |
| [M9](#m9) | Medium | One unusual file aborts the collection | Crash |
| [L1-L10](#low) | Low | Smaller defects | Mixed |
| [D1-D7](#docs) | Docs | README and docstrings disagree with the code | Misleading |
| [T1-T7](#tooling) | Tooling | Tests, Makefile, linters, metadata | Maintenance |

## High

<a id="h1"></a>
### H1. Relative imports in a subpackage's `__init__.py` resolve one level too high

`src/pytest_archon/collect.py:89-91`, `collect.py:154-157`

`_collect` passes the module name to `resolve_import_from` as `package`. For `pkg/sub/mod.py` that works. For
`pkg/sub/__init__.py` the module name is `pkg.sub`, which already *is* the package, so one component too many is removed.

| File | Import | Recorded | Correct |
| --- | --- | --- | --- |
| `pkg/sub/__init__.py` | `from .mod import x` | `pkg.mod` | `pkg.sub.mod` |
| `pkg/a/b/__init__.py` | `from .. import m` | `pkg` | `pkg.a.m` |

- **Missed violation:** `pkg/sub/mod.py` imports `socket`. `match("pkg.sub").should_not_import("socket")` passes.
- **False violation:** if an unrelated `pkg/api.py` exists, `from .api import x` in `pkg/sub/__init__.py` is attributed
  to it, including everything it imports.

`from .mod import X` in `__init__.py` is a very common re-export pattern, and the wrong edge breaks transitive checks for
every module that goes through that package. The top-level `__init__.py` is only right by accident (`"pkg".rsplit(".", 1)`
has nothing to remove).

`tests/test_ast.py:80-126` hides this: it passes `pkgA.subpkg1.subpkg1a`, a package in its own test set, and expects
`from . import moduleX` to give `pkgA.subpkg1.moduleX`.

**Fix:** pass the real package: the module name for `__init__.py`, otherwise its parent. Then resolve with
`importlib.util.resolve_name`, as the TODO at line 141 suggests, and correct the test.

<a id="h2"></a>
### H2. Stdlib submodules are lost in `from X import Y` on Python 3.10+

`src/pytest_archon/collect.py:208-210`, `src/pytest_archon/core_modules.py:11-12`

`sys.stdlib_module_names` holds only top-level names, while the bundled lists for 3.6 to 3.9 also hold submodules. The
shortcut "parent is a core module, so return the parent" therefore fires too early on 3.10+.

| Import | Python 3.9 | Python 3.15 |
| --- | --- | --- |
| `from concurrent import futures` | `concurrent.futures` | `concurrent` |
| `from urllib import request` | `urllib.request` | `urllib` |
| `from logging import handlers` | `logging.handlers` | `logging` |
| `from importlib import resources` | `importlib.resources` | `importlib` |
| `from os import path` | `os.path` | `os` |

`should_not_import("concurrent.futures")` catches `import concurrent.futures` but passes for
`from concurrent import futures`. Results also differ between Python versions for the same code.

**Fix:** on 3.10+, use the shortcut only when the parent has no submodules, and otherwise use the normal path lookup.
`os.path` needs a special case because `os` is not a package.

<a id="h3"></a>
### H3. `skip_type_checking=True` also skips the `else` branch

`src/pytest_archon/collect.py:55-60`

`walk_runtime` drops the whole `ast.If` node, including `orelse`, which is the code that does run:

```python
if TYPE_CHECKING:
    import json
else:
    import socket  # never seen
```

`should_not_import("socket")` passes with `skip_type_checking=True`. An `elif` is lost in the same way.

**Fix:** for a type-checking clause, continue with `node.orelse` instead of dropping the node.

<a id="h4"></a>
### H4. Class names are mistaken for modules on case-insensitive filesystems

`src/pytest_archon/collect.py:243-248`

Whether a name is a module is decided with `os.path.exists`. On default macOS and Windows filesystems `User.py` matches
`user.py`. With `pkg/user/user.py` defining `class User`, re-exported from `pkg/user/__init__.py`:

- `from pkg.user import User` is recorded as `pkg.user.User`, a module that does not exist.
- That name is not in the import map, so the transitive search stops there.
- `should_not_import("socket")` passes although `pkg.user.user` imports `socket`. Reproduced on macOS.

On a case-sensitive filesystem the name should resolve to `pkg.user`, so a rule can pass on a laptop and fail on Linux
*(Linux side by reading)*.

**Fix:** compare against the actual directory entries (`os.listdir`), or check names against the collected modules first.

<a id="h5"></a>
### H5. An archon failure hides the test's real exception

`src/pytest_archon/plugin.py:30-40`

If a rule failed and the test then raises, `report.longrepr` and `call.excinfo` are overwritten. A test that records a
violation and then does `raise RuntimeError("REAL ERROR")` shows only the rule failure. The `RuntimeError` appears
nowhere. A later `pytest.skip()` is likewise turned into a failure and its reason is lost.

**Fix:** if the report already failed, keep its `longrepr` and add the rule failures as a section
(`report.sections.append(...)`). Leave an existing `call.excinfo` alone.

## Medium

<a id="m1"></a>
### M1. `KeyError` in the report hook aborts the whole run

`src/pytest_archon/plugin.py:25`

`item._store[xfailed_key]` assumes the key exists. It does not when a test is skipped by a marker, or with
`-p no:skipping`. Reproduced both ways:

- A rule is checked at module level (during collection) and the first test has `@pytest.mark.skip`.
- Any rule failure when running with `-p no:skipping`.

Both end in `INTERNALERROR ... KeyError: <_pytest.stash.StashKey ...>`.

Related: failures recorded during collection stay in the global list and are blamed on whichever test runs first. An
innocent test was reported as `ERROR at setup`.

**Fix:** use `item.stash.get(xfailed_key, None)` (`_store` is a deprecated alias), and handle collection-time failures
separately.

<a id="m2"></a>
### M2. `--runxfail` and `xfail(raises=...)` are ignored

`src/pytest_archon/plugin.py:25-28`

- With `--runxfail`, a violated rule in an xfail test should fail. It is reported as `xfailed`.
- With `xfail(raises=ValueError)`, a rule failure is not a `ValueError` and should fail. It is reported as `xfailed`.

**Fix:** drop the special case. Set `call.excinfo` and a failed outcome, and let pytest's own hook decide. That hook wraps
this one, so it runs afterwards. Verify this against pytest 7.2, the oldest supported version.

<a id="m3"></a>
### M3. Without the plugin, violated rules pass silently

`src/pytest_archon/rule.py:223-258`, `src/pytest_archon/failure.py`

`check()` only appends to a global list, and only the plugin reads it. If the plugin is not loaded
(`-p no:arch`, `PYTEST_DISABLE_PLUGIN_AUTOLOAD=1`, a source path without installation, or a plain script), a violated rule
gives `1 passed`. For the same reason, `with pytest.raises(AssertionError): ...check(...)` cannot work.

**Fix:** have the plugin set an "active" flag, and let `check()` raise directly when it is unset.

<a id="m4"></a>
### M4. `check()` accepts single modules and builtins, then scans the wrong directory

`src/pytest_archon/collect.py:30-36`, `collect.py:67-81`

A module *object* without `__path__` is rejected with a clear error. The same module given as a *string* is not:

| Call | What happens |
| --- | --- |
| `check("single")` for `single.py` | Scans the directory next to it: `single.single`, `single.sibling`, ... |
| `check("pkg.m")` for `pkg/m.py` | Scans all of `pkg`: `pkg.m.m`, `pkg.m.o`, ... |
| `check("sys")` | `spec.origin` is `"built-in"`, so the current working directory is scanned |
| `check("os")` on 3.15 | `spec.origin` is `"frozen"`, same result |

The branch meant for builtins (line 80) is not reached for them. For a module in `site-packages`, every installed file
would be parsed.

**Fix:** use `spec.submodule_search_locations` as the only source, and raise the same error as for module objects if it is
`None`. Alternatively support single modules, since the docstring says "Check the rule against a package or module".

<a id="m5"></a>
### M5. Only the first portion of a namespace package is scanned

`src/pytest_archon/collect.py:75-78`

With `ns/first.py` and `ns/second.py` in two `sys.path` entries, both are importable but only `ns.first` is collected.
Rules never see the rest.

**Fix:** iterate over all search locations.

<a id="m6"></a>
### M6. `check("pkg.sub")` does not follow imports that leave `pkg.sub`

`src/pytest_archon/collect.py:35-41`, `collect.py:258`

Only files under the checked package enter the import map. With `pkg.sub.x -> pkg.b -> socket`, checking `"pkg"` finds the
violation and checking `"pkg.sub"` passes. The README promises transitive checks without mentioning this.

**Fix:** collect from the top-level package and use the argument only to limit the candidates, or document the limit.

<a id="m7"></a>
### M7. In an import cycle a module counts as importing itself

`src/pytest_archon/collect.py:253-267`

Direct self-imports are removed (line 37), but for `a -> b -> a` the search yields the path `a, b, a`:

- `match("pkg.a").should_not_import("pkg.a")` fails. In practice this hits broad patterns such as
  `should_not_import("pkg.*")`.
- `match("pkg.a").should_import("pkg.a")` passes. A pattern like `should_import("pkg.*")` can be satisfied by the module
  itself.

**Fix:** skip paths whose last element is the start module. If cycle detection is wanted, make it an explicit constraint.

<a id="m8"></a>
### M8. `only_direct_imports` strips `all_imports` for predicates

`src/pytest_archon/rule.py:234`, `rule.py:252`

With `only_direct_imports=True`, a predicate's `all_imports` contains only the candidate itself. A README-style "who uses
this module" predicate then always sees zero users and reports a violation. Predicates already receive `direct_imports`
separately, so the restriction adds nothing.

**Fix:** pass the full map to `_find_constraint_predicates`.

<a id="m9"></a>
### M9. One unusual file aborts the collection

`src/pytest_archon/collect.py:88-94`, `collect.py:38-39`, `collect.py:213-216`

| Situation | Result |
| --- | --- |
| File with a syntax error (template, Python 2 fixture) | `SyntaxError ... (<unknown>, line 1)`, file not named |
| Directory named `x.py` | `IsADirectoryError` |
| `f.py` next to `f/__init__.py` with different imports | `KeyError: 'WTF? duplicate module pkg.f'` |
| `sys.modules["x.y"] = None` (blocked import) and `from x import y` | `TypeError` in `fnmatch`, because `None` is returned as a module name |

The files need not be related to the rule, and there is no way to exclude them: `.exclude()` acts after collection.

**Fix:** pass `filename=str(py_file)` to `ast.parse`, skip non-files, prefer the package over the same-named module as
Python does, and return `fqname` for the `None` case.

<a id="low"></a>
## Low

- **L1. The rule comment is never shown.** `comment` is stored in every `Failure`, but `format_failures`
  (`plugin.py:43-51`) ignores it. It would tell the reader *why* the rule exists.
- **L2. Duplicate failures.** `rule.py:214-216` does not deduplicate candidates. `match("*.a", "pkg.*")` records each
  violation of `pkg.a` twice. The text report mostly hides this.
- **L3. The reported path changes between runs.** Imports are sets, so the search order depends on hash randomisation. The
  same violation was reported as `a, d, socket` and as `a, b, c, d, socket`. A breadth-first search over sorted imports
  would always give a shortest path.
- **L4. Callable objects fail as predicates.** `rule.py:167` uses `pred.__name__`, so `functools.partial` without an
  explicit `name` raises `AttributeError`.
- **L5. Compiled submodules are not recognised.** `collect.py:243-246` looks only for `.py` files and directories.
  `from pkg import _c` with `_c.cpython-*.so` is recorded as `pkg`.
- **L6. Any directory counts as a module.** `from pkg.s import data` is recorded as `pkg.s.data` if a plain `data/` folder
  exists, even when `data` is a variable in `pkg/s/__init__.py`. Python prefers the attribute.
- **L7. Stale cache.** `collect_imports_from_path` is cached by path, package and walker for the life of the process. Files
  that change in between (generated code, in-process tests) are not re-read.
- **L8. Recursion limit.** `recurse_imports` is recursive. A chain of 1100 modules raises `RecursionError`. Unlikely in
  practice, and solved by the search in L3.
- **L9. Relative imports beyond the top level are accepted.** `from .. import x` in `pkg/m.py` is recorded as `pkg`. The
  check at `collect.py:155` is off by one because of H1.
- **L10. Dead code.** `ModelViolation` (`plugin.py:54`) is unused. `resolve_module_or_object_by_spec`
  (`collect.py:175`) is used only by its own test. The 3.6 and 3.7 module lists cannot be used with
  `requires-python >= 3.8`.

### Limits worth documenting

These are defensible design choices, but users cannot know about them:

- `import pkg.s.x` also executes `pkg/s/__init__.py` at runtime. That edge is not recorded, so forbidden imports in a
  parent `__init__.py` are missed.
- `importlib.import_module("x")` and `__import__("x")` are not detected.
- Only a plain `TYPE_CHECKING` or `<mod>.TYPE_CHECKING` test is recognised, not `TYPE_CHECKING and ...`.
- Regex patterns use `re.search` and match anywhere, while glob patterns must match the whole name.

<a id="docs"></a>
## Documentation

- **D1. The README `util` example is off by one.** `have_at_least_two_users` returns `len(users) > 2`, which needs three
  users. The text says "at least at two places". The code comment says "more than two".
- **D2. The README domain example rejects valid code.** `may_import("packageX.domain.*")` does not cover
  `packageX.domain` itself, so a domain module doing `import packageX.domain` is reported.
- **D3. The same example matches too much.** The comment says `packageX.domain*` matches `packageX.domain` and
  `packageX.domain.*`. It also matches `packageX.domain_x`.
- **D4. `may_import` docstrings are wrong.** `rule.py:128` and `rule.py:171` say it loosens `should_import` too. The code
  applies it only to `should_not_import`, as the README says.
- **D5. `RuleConstraints.should` has no docstring**, unlike `RuleTargets.should`. `test_docstrings.py` checks neither
  `should` nor `may_import`.
- **D6. The fixture is undocumented.** The plugin provides an `archrule` fixture that the README never mentions.
- **D7. Typos.** "transtively" (`rule.py:96`, `121`, `148`, `159`), "The check if pretty rudimentary" and `TYPECHECKING`
  (`collect.py:51-53`).

<a id="tooling"></a>
## Tests and tooling

- **T1. `make test` fails on a fresh clone** *(by reading)*. `$(VENV)/init` installs only `build` and `twine`, so pytest is
  missing or a global one is used. `make install-editable` must run first, but nothing says so. Running the tests without
  the plugin installed gives 1 failure and 1 error (`fixture 'archrule' not found`).
- **T2. `make lint` depends on the ruff version.** Ruff is unpinned and no rules are selected. Ruff 0.17.8 reports 8
  errors. Set `[tool.ruff.lint] select` explicitly. `ruff format --check` is clean.
- **T3. Pre-commit contradicts the Makefile.** The hooks run black (88 columns), flake8 (110) and isort. The project
  formats with ruff at 111. The hooks would reformat the code.
- **T4. `make test-install` installs the wrong name:** `pytest-archon-jwb`. The project is called `pytest-archon`.
- **T5. Private pytest APIs.** `plugin.py` imports from `_pytest._code.code` and `_pytest.skipping`. `pytest.ExceptionInfo`
  is public, and the fix for M2 removes the other import.
- **T6. Python versions are out of date.** Classifiers and the test matrix stop at 3.11, although the suite passes on 3.15.
- **T7. Leftovers.** `fmt-check` excludes `_version.py`, which is never generated. mypy is a dev dependency without a make
  target.

**Missing test coverage:** relative imports in `__init__.py`, `else` after `TYPE_CHECKING`, import cycles, namespace
packages in `check()`, and all plugin behaviour beyond one simple failure (xfail, skip, a second exception).

## Suggested order

1. **H1, H2, H3**: small, local fixes for rules that pass wrongly. Existing users may see new, correct violations, so
   mention them in the release notes.
2. **H5, M1, M2**: one rewrite of `pytest_runtest_makereport`, about 20 lines.
3. **H4, L5, L6**: one rework of `resolve_module_or_object_by_path`.
4. **M4, M5, M9**: one rework of `package_dir` and the collection loop.
5. **M7, L3, L8**: replace `recurse_imports` with a breadth-first search.
6. **M3, M6** need a decision first, because they change behaviour.
7. The rest as convenient.
