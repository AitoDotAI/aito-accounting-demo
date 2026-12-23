"""Where a monthly series is heading: seasonal-naive, with a range from its own replayed errors."""

from aito_why import seasonal_range
from aito_why.months import shift_month


def steady(months=24, base=1000.0, growth=0.01, start="2024-05"):
    """A series growing 1% a month with a December peak."""
    out, month = {}, start
    for i in range(months):
        out[month] = round(base * (1 + growth) ** i * (1.3 if month.endswith("-12") else 1.0), 2)
        month = shift_month(month, 1)
    return out


def test_each_of_the_next_months_is_a_range_around_a_point():
    forecast = seasonal_range(steady(), "2026-04")

    assert forecast["method"] == "seasonal-naive"
    assert [f["month"] for f in forecast["months"]] == ["2026-05", "2026-06", "2026-07"]
    assert all(f["low"] <= f["point"] <= f["high"] for f in forecast["months"])


def test_the_horizon_can_be_set():
    assert len(seasonal_range(steady(), "2026-04", horizon=1)["months"]) == 1


def test_the_seasonal_peak_carries_over():
    forecast = seasonal_range(steady(months=20), "2025-09")
    by_month = {f["month"]: f["point"] for f in forecast["months"]}

    assert by_month["2025-12"] > 1.2 * by_month["2025-11"]


def test_the_replayed_ratios_are_returned_sorted_one_per_replayed_month():
    forecast = seasonal_range(steady(), "2026-04")

    ratios = forecast["ratios_replayed"]
    assert len(ratios) == forecast["errors_replayed"] > 0
    assert ratios == sorted(ratios)
    # A steady 1% a month: the method's own errors are small.
    assert all(0.9 < r < 1.1 for r in ratios)


def test_without_a_year_and_a_quarter_of_history_there_is_no_forecast():
    forecast = seasonal_range(steady(months=10), "2025-02")

    assert forecast["months"] == [] and "year" in forecast["reason"]
    assert forecast["ratios_replayed"] == []


def test_a_missing_month_counts_as_zero_and_an_empty_base_says_so():
    # Nothing in the year-earlier quarter: no trend to scale by, said rather than zero.
    series = {f"2025-{m:02d}": 100.0 for m in range(4, 13)} | {f"2026-{m:02d}": 100.0 for m in range(1, 4)}
    series["2025-01"] = 0.0

    forecast = seasonal_range(series, "2026-03")

    assert forecast["months"] == [] and forecast["reason"]
