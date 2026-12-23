"""A tenant's spend by month: the number, where it is heading, and the
euros behind a change (ADR 0033, steps 1-3).

This module is plain arithmetic over the tenant's own invoices and makes
no Aito query. A sum should be exact, and a range computed from history
should say that is what it is. Aito's part of the CFO view (what is
unusual about a month, and the `$why` on the lines) lives elsewhere.
"""

from collections import defaultdict

from aito_why import cents, seasonal_range, shift_month, split_change

# Capitalised equipment and software: a balance-sheet account, not spend.
CAPEX_ACCOUNT = "1600"

FORECAST_HORIZON = 3
# Months of recent history the trend is measured over.
TREND_MONTHS = 3


def month_of(invoice: dict) -> str:
    return invoice["invoice_date"][:7]


def field_of(invoice: dict, field: str):
    try:
        return invoice[field]
    except KeyError:
        raise RuntimeError(f"invoice {invoice.get('invoice_id')} has no {field!r}; "
                           f"it has {sorted(invoice)}") from None


def monthly_spend(invoices: list[dict]) -> dict[str, dict]:
    """Operating spend, capex and invoice count per month ("YYYY-MM")."""
    months: dict[str, dict] = defaultdict(lambda: {"spend": 0, "capex": 0, "invoices": 0})
    for invoice in invoices:
        month = months[month_of(invoice)]
        if field_of(invoice, "gl_code") == CAPEX_ACCOUNT:
            month["capex"] += cents(invoice["amount"])
        else:
            month["spend"] += cents(invoice["amount"])
            month["invoices"] += 1
    return {month: {"spend": t["spend"] / 100, "capex": t["capex"] / 100, "invoices": t["invoices"]}
            for month, t in sorted(months.items())}


def spend_in(months: dict[str, dict], month: str) -> float:
    # A month with no invoices spent nothing; it is not missing data.
    return months.get(month, {}).get("spend", 0.0)


def month_comparison(months: dict[str, dict], month: str) -> dict:
    """The month's spend against the month before and the same month a year earlier."""
    spend = spend_in(months, month)
    first = min(months) if months else month

    def against(other: str) -> dict:
        # Before the history starts there is no number to compare with: a
        # missing month there is "no data", not zero spend.
        if other < first:
            return {"month": other, "spend": None, "change": None}
        other_spend = spend_in(months, other)
        return {"month": other, "spend": other_spend,
                "change": (cents(spend) - cents(other_spend)) / 100}

    return {
        "month": month,
        "spend": spend,
        "capex": months.get(month, {}).get("capex", 0.0),
        "invoices": months.get(month, {}).get("invoices", 0),
        "previous_month": against(shift_month(month, -1)),
        "year_earlier": against(shift_month(month, -12)),
    }


def spend_drivers(invoices: list[dict], month: str, by: str) -> list[dict]:
    """The change in spend from the month before, split by `by` (vendor, gl_code, ...).

    The changes add up to the month's total change, and are ranked by their
    size in euros: this is the column that ranks the drivers (ADR 0033).
    The split itself is `aito_why.split_change`; capex is not spend.
    """
    spend = [invoice for invoice in invoices if field_of(invoice, "gl_code") != CAPEX_ACCOUNT]
    return split_change(spend, month, by, month_of=month_of, value_of=field_of)


def forecast_range(months: dict[str, dict], last: str) -> dict:
    """The next three months as a range, from the tenant's own history.

    Seasonal-naive, scaled by the recent trend, with a range from this
    method's own replayed errors on this tenant: `aito_why.seasonal_range`
    over the tenant's monthly spend. Arithmetic, not an Aito prediction.
    """
    forecast = seasonal_range({month: totals["spend"] for month, totals in months.items()}, last,
                              horizon=FORECAST_HORIZON, trend_months=TREND_MONTHS)
    forecast.pop("ratios_replayed")
    if forecast.get("reason") == "no value in the same months a year earlier to scale from":
        forecast["reason"] = "no spend in the same months a year earlier to scale from"
    return forecast
