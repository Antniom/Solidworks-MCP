"""
Unit tests for COM compatibility helpers (F1)
"""

import pytest
from solidworks_mcp.core.com_compat import (
    get_attr_or_call,
    byref_int,
    byref_bool,
    byref_double,
    null_dispatch,
)


class DummyProp:
    def __init__(self, val):
        self.val = val

    @property
    def PropValue(self):
        return self.val

    def MethodValue(self, multiplier=1):
        return self.val * multiplier

    # Simulates pywin32 returning a plain string attribute for a COM method name
    StringProp = "ProfileFeature"


def test_get_attr_or_call_property():
    d = DummyProp(42)
    assert get_attr_or_call(d, "PropValue") == 42


def test_get_attr_or_call_method():
    d = DummyProp(42)
    assert get_attr_or_call(d, "MethodValue") == 42
    assert get_attr_or_call(d, "MethodValue", 2) == 84


def test_get_attr_or_call_string_attribute():
    d = DummyProp(42)
    assert get_attr_or_call(d, "StringProp") == "ProfileFeature"


def test_byref_variants():
    bi = byref_int(10)
    assert getattr(bi, "value", None) == 10

    bb = byref_bool(True)
    assert getattr(bb, "value", None) is True

    bd = byref_double(3.14)
    assert abs(getattr(bd, "value", 0.0) - 3.14) < 1e-5


def test_inverse_transform_point_round_trip():
    """MCP-079: an assembly point is taken into a component's model space with the inverse transform."""
    import math
    from solidworks_mcp.core.com_compat import transform_point, inverse_transform_point
    # 90 deg about Y (row-vector convention), translated to (5, -7, 30) mm, scale 1
    c, s = 0.0, 1.0
    arr = [c, 0.0, -s, 0.0, 1.0, 0.0, s, 0.0, c, 0.005, -0.007, 0.030, 1.0, 0.0, 0.0, 0.0]
    for p in ([0.0, 0.0, 0.0], [0.01, 0.02, -0.03], [0.015, -0.007, 0.030]):
        world = transform_point(arr, p)
        back = inverse_transform_point(arr, world)
        assert math.dist(back, p) < 1e-12
    # identity transform leaves the point alone
    ident = [1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0]
    assert inverse_transform_point(ident, [1.0, 2.0, 3.0]) == [1.0, 2.0, 3.0]
