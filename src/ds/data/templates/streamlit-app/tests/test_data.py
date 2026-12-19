from {{pkg}}.data import totals


def test_totals_by_warehouse():
    assert totals([("West", 4), ("East", 3), ("West", 1)]) == {"West": 5, "East": 3}


def test_empty_input():
    assert totals([]) == {}
