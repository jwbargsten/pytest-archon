from pytest_archon.core_modules import core_modules


def test_core_modules():
    assert {"__future__", "sys", "concurrent"} <= core_modules()
