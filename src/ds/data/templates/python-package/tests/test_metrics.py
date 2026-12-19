from {{pkg}}.metrics import fraction


def test_share():
    assert fraction(3, 4) == 0.75


def test_undefined_share():
    assert fraction(0, 0) is None
