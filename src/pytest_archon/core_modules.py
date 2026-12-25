from __future__ import annotations

import sys


def core_modules() -> frozenset[str]:
    return sys.stdlib_module_names | set(sys.builtin_module_names)
