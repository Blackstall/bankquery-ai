from bankquery.charts import infer


def test_single_number_is_kpi():
    assert infer(["total"], [[12.5]])["type"] == "kpi"


def test_monthly_series_is_line():
    rows = [[f"2026-{m:02d}", m * 10] for m in range(1, 7)]
    c = infer(["month", "value"], rows)
    assert c["type"] == "line" and c["x"] == 0 and c["y"] == [1]


def test_categories_are_bar():
    assert infer(["segment", "n"], [["SME", 1], ["Corporate", 2]])["type"] == "bar"


def test_two_dimensions_are_grouped():
    rows = [[y, ch, 1] for y in ("2025", "2026") for ch in ("FPX", "RENTAS")]
    c = infer(["year", "channel", "n"], rows)
    assert c["type"] == "grouped" and not c["line"]  # two periods read better as bars


def test_many_text_columns_fall_back_to_table():
    assert infer(["a", "b", "c"], [["x", "y", "z"]])["type"] == "table"
