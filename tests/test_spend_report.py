"""The CFO view's arithmetic: a month's spend, where it is heading, and the
euros behind a change (ADR 0033, steps 1-3).

None of this is an Aito query, on purpose: a sum should be exact, and a
range computed from a tenant's own history should say that is what it is.
"""

import pytest

from src.spend_report import (
    CAPEX_ACCOUNT,
    forecast_range,
    month_comparison,
    monthly_spend,
    spend_drivers,
)


def invoice(month, amount, gl_code="4400", vendor="Kesko Oyj", cost_centre="CC-100", day="15"):
    return {"invoice_date": f"{month}-{day}", "amount": amount, "gl_code": gl_code,
            "vendor": vendor, "cost_centre": cost_centre}


def test_capex_is_kept_out_of_spend_and_shown_apart():
    months = monthly_spend([invoice("2026-03", 100.0), invoice("2026-03", 900.0, gl_code=CAPEX_ACCOUNT)])

    assert months["2026-03"] == {"spend": 100.0, "capex": 900.0, "invoices": 1}


def test_a_month_is_compared_with_the_month_before_and_a_year_earlier():
    months = monthly_spend([invoice("2025-03", 80.0), invoice("2026-02", 50.0), invoice("2026-03", 100.0)])

    comparison = month_comparison(months, "2026-03")

    assert comparison["spend"] == 100.0
    assert comparison["previous_month"] == {"month": "2026-02", "spend": 50.0, "change": 50.0}
    assert comparison["year_earlier"] == {"month": "2025-03", "spend": 80.0, "change": 20.0}


def test_a_month_with_no_invoices_counts_as_zero_spend_not_missing():
    months = monthly_spend([invoice("2026-01", 70.0), invoice("2026-03", 100.0)])

    assert month_comparison(months, "2026-03")["previous_month"]["spend"] == 0.0


def test_drivers_add_up_to_the_total_change():
    invoices = [
        invoice("2026-02", 100.0, vendor="Kesko Oyj"),
        invoice("2026-02", 50.0, vendor="Telia Finland Oyj"),
        invoice("2026-03", 300.0, vendor="Kesko Oyj"),
        invoice("2026-03", 20.0, vendor="Fazer Oy"),
    ]

    drivers = spend_drivers(invoices, "2026-03", "vendor")

    assert sum(d["change"] for d in drivers) == pytest.approx(320.0 - 150.0)


def test_drivers_are_ranked_by_the_size_of_their_euro_change():
    invoices = [
        invoice("2026-02", 100.0, vendor="Kesko Oyj"),
        invoice("2026-02", 50.0, vendor="Telia Finland Oyj"),
        invoice("2026-03", 300.0, vendor="Kesko Oyj"),
        invoice("2026-03", 20.0, vendor="Fazer Oy"),
    ]

    drivers = spend_drivers(invoices, "2026-03", "vendor")

    assert [(d["key"], d["change"]) for d in drivers] == [
        ("Kesko Oyj", 200.0), ("Telia Finland Oyj", -50.0), ("Fazer Oy", 20.0)]


def test_capex_is_not_a_spend_driver():
    invoices = [invoice("2026-03", 5000.0, gl_code=CAPEX_ACCOUNT, vendor="Dell Oy")]

    assert spend_drivers(invoices, "2026-03", "vendor") == []


def steady_history(months=24, base=1000.0, growth=0.01):
    """Two years of a tenant whose spend grows 1% a month with a December peak."""
    out = []
    year, month = 2024, 5
    for i in range(months):
        seasonal = 1.3 if month == 12 else 1.0
        out.append(invoice(f"{year}-{month:02d}", round(base * (1 + growth) ** i * seasonal, 2)))
        month += 1
        if month == 13:
            year, month = year + 1, 1
    return out


def test_the_forecast_is_a_range_for_each_of_the_next_three_months():
    months = monthly_spend(steady_history())

    forecast = forecast_range(months, "2026-04")

    assert [f["month"] for f in forecast["months"]] == ["2026-05", "2026-06", "2026-07"]
    for f in forecast["months"]:
        assert f["low"] <= f["point"] <= f["high"]


def test_the_forecast_says_it_is_arithmetic():
    forecast = forecast_range(monthly_spend(steady_history()), "2026-04")

    assert forecast["method"] == "seasonal-naive"


def test_the_forecast_carries_the_seasonal_peak():
    # December last year was 30% above trend, so this December is forecast high too.
    history = steady_history(months=20)  # 2024-05 .. 2025-12
    months = monthly_spend(history)

    forecast = forecast_range(months, "2025-09")
    by_month = {f["month"]: f["point"] for f in forecast["months"]}

    assert by_month["2025-12"] > 1.2 * by_month["2025-11"]


def test_without_a_year_of_history_there_is_no_forecast():
    months = monthly_spend(steady_history(months=10))

    forecast = forecast_range(months, "2025-02")

    assert forecast["months"] == []
    assert "year" in forecast["reason"]


def test_a_comparison_before_the_history_starts_is_no_data_not_a_change():
    # The first year has no year-earlier month: "+full spend" would be invented.
    months = monthly_spend([invoice("2025-03", 80.0), invoice("2025-04", 100.0)])

    comparison = month_comparison(months, "2025-03")

    assert comparison["year_earlier"] == {"month": "2024-03", "spend": None, "change": None}
    assert comparison["previous_month"] == {"month": "2025-02", "spend": None, "change": None}


def test_a_forecast_without_last_years_spend_says_so_rather_than_zero():
    # 15 months of history, but nothing at all in the year-earlier quarter.
    history = [invoice(f"2025-{m:02d}", 100.0) for m in range(1, 13)] + \
              [invoice(f"2026-{m:02d}", 100.0) for m in range(1, 4)]
    months = monthly_spend(history)
    months["2025-01"]["spend"] = months["2025-02"]["spend"] = months["2025-03"]["spend"] = 0.0

    forecast = forecast_range(months, "2026-03")

    assert forecast["months"] == []
    assert forecast["reason"]


def test_a_driver_field_missing_from_an_invoice_is_named_in_the_error():
    bad = {"invoice_date": "2026-03-01", "amount": 1.0, "gl_code": "4400", "invoice_id": "X-1"}

    with pytest.raises(RuntimeError, match="X-1.*cost_centre"):
        spend_drivers([bad], "2026-03", "cost_centre")
