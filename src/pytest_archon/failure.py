"""
This code is based on pytest-check, by Bryan Okken (MIT License)
https://github.com/okken/pytest-check.
"""

from __future__ import annotations

from dataclasses import dataclass
from textwrap import indent


class ModelViolation(AssertionError):
    pass


@dataclass(frozen=True)
class Failure:
    rule_name: str
    rule_comment: str
    reason: str
    path: tuple[str, ...]


_failures: list[Failure] = []

# pytest configs with an active plugin. More than one if pytest runs inside pytest (pytester).
_collectors: set[object] = set()


def add_failure(rule_name, rule_comment, reason, path: list[str] | None = None):
    global _failures
    _failures.append(Failure(rule_name, rule_comment, reason, tuple(path) if path else ()))


def pop_failures():
    global _failures
    try:
        return _failures
    finally:
        _failures = []


def start_collecting(collector: object) -> None:
    _collectors.add(collector)


def stop_collecting(collector: object) -> None:
    _collectors.discard(collector)


def raise_uncollected_failures() -> None:
    """Raise recorded failures if there is no active plugin to report them."""
    if _collectors:
        return
    failures = pop_failures()
    if failures:
        raise ModelViolation(format_failures(failures))


def format_failures(failures):
    # dicts instead of sets keep the order stable
    rules = {}
    for f in failures:
        reasons = rules.setdefault((f.rule_name, f.rule_comment), {})
        reasons.setdefault(f.reason, {})[f.path] = None

    longrepr = []
    for (rule_name, rule_comment), reasons in rules.items():
        longrepr.append(f"FAILED Rule '{rule_name}':")
        if rule_comment:
            longrepr.append(indent(rule_comment, "  "))
        for reason, paths in reasons.items():
            longrepr.append(f"- {reason}")
            for path in paths:
                longrepr.append(f"    from {' ↣ '.join(path)}")
    return "\n".join(longrepr)
