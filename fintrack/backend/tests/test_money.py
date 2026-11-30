from decimal import Decimal

import pytest

from app.money import MoneyError, from_minor, to_minor


@pytest.mark.parametrize("value,expected", [
    ("4500", 450000), ("4 500", 450000), ("4500,5", 450050), ("4500.05", 450005), ("₸ 300 000", 30000000),
    (4500, 450000), (Decimal("0.01"), 1), ("-20", -2000), ("4 500", 450000),
])
def test_to_minor(value, expected):
    assert to_minor(value) == expected


@pytest.mark.parametrize("value", [4500.5, "abc", "", "1.234", "NaN", "Infinity", True, None, "1e20"])
def test_to_minor_rejects(value):
    with pytest.raises(MoneyError):
        to_minor(value)


def test_from_minor():
    assert from_minor(450050) == "4500.50"
    assert from_minor(-5) == "-0.05"
    assert from_minor(0) == "0.00"


def test_no_float_drift():
    # 0.1 + 0.2 в float = 0.30000000000000004; в тиынах — ровно 30
    assert to_minor("0.1") + to_minor("0.2") == to_minor("0.3")
