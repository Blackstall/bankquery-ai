from bankquery.compare import compare


def test_column_order_and_names_are_ignored():
    gold = [["SME", 10], ["Corporate", 5]]
    assert compare(gold, [[10, "SME"], [5, "Corporate"]], "set", None, None)[0]


def test_extra_columns_are_allowed():
    gold = [["SME", 10]]
    assert compare(gold, [["SME", "x", 10]], "set", None, None)[0]


def test_numeric_tolerance():
    assert compare([[1000.004]], [[1000.0]], "set", None, None)[0]
    assert not compare([[1000.0]], [[1001.0]], "set", None, None)[0]


def test_ordered_mode_checks_order():
    gold = [["a", 3], ["b", 2], ["c", 1]]
    assert compare(gold, gold, "ordered", None, None)[0]
    assert not compare(gold, list(reversed(gold)), "ordered", None, None)[0]


def test_missing_rows_fail():
    ok, reason = compare([["a", 1], ["b", 2]], [["a", 1]], "set", None, None)
    assert not ok and reason


def test_empty_prediction_fails():
    assert not compare([["a", 1]], [], "set", None, None)[0]
