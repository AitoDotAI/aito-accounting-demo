"""A tenant's spend by month: the number, where it is heading, and the
euros behind a change (ADR 0033, steps 1-3).

This module is plain arithmetic over the tenant's own invoices and makes
no Aito query. A sum should be exact, and a range computed from history
should say that is what it is. Aito's part of the CFO view (what is
unusual about a month, and the `$why` on the lines) lives elsewhere.
"""

from collections import defaultdict

# Capitalised equipment and software: a balance-sheet account, not spend.
CAPEX_ACCOUNT = "1600"

FORECAST_HORIZON = 3
# Months of recent history the trend is measured over.
TREND_MONTHS = 3


def month_of(invoice: dict) -> str:
    return invoice["invoice_date"][:7]


def shift_month(month: str, delta: int) -> str:
    year, number = int(month[:4]), int(month[5:7])
    index = year * 12 + (number - 1) + delta
    return f"{index // 12}-{index % 12 + 1:02d}"


def monthly_spend(invoices: list[dict]) -> dict[str, dict]:
    """Operating spend, capex and invoice count per month ("YYYY-MM")."""
    months: dict[str, dict] = defaultdict(lambda: {"spend": 0.0, "capex": 0.0, "invoices": 0})
    for invoice in invoices:
        month = months[month_of(invoice)]
        if invoice["gl_code"] == CAPEX_ACCOUNT:
            month["capex"] += float(invoice["amount"])
        else:
            month["spend"] += float(invoice["amount"])
            month["invoices"] += 1
    return {month: {k: round(v, 2) if isinstance(v, float) else v for k, v in totals.items()}
            for month, totals in sorted(months.items())}


def spend_in(months: dict[str, dict], month: str) -> float:
    # A month with no invoices spent nothing; it is not missing data.
    return months.get(month, {}).get("spend", 0.0)


def month_comparison(months: dict[str, dict], month: str) -> dict:
    """The month's spend against the month before and the same month a year earlier."""
    spend = spend_in(months, month)

    def against(other: str) -> dict:
        other_spend = spend_in(months, other)
        return {"month": other, "spend": other_spend, "change": round(spend - other_spend, 2)}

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
    """
    previous = shift_month(month, -1)
    this_month: dict[str, float] = defaultdict(float)
    last_month: dict[str, float] = defaultdict(float)
    for invoice in invoices:
        if invoice["gl_code"] == CAPEX_ACCOUNT:
            continue
        invoice_month = month_of(invoice)
        if invoice_month == month:
            this_month[invoice[by]] += float(invoice["amount"])
        elif invoice_month == previous:
            last_month[invoice[by]] += float(invoice["amount"])
    keys = set(this_month) | set(last_month)
    drivers = [{
        "key": key,
        "this_month": round(this_month[key], 2),
        "previous_month": round(last_month[key], 2),
        "change": round(this_month[key] - last_month[key], 2),
    } for key in keys]
    drivers.sort(key=lambda d: (-abs(d["change"]), d["key"]))
    return drivers


def _seasonal_naive(months: dict[str, dict], target: str, last: str) -> float | None:
    """Same month a year earlier, scaled by how the last few months compare with a year before."""
    recent = sum(spend_in(months, shift_month(last, -i)) for i in range(TREND_MONTHS))
    year_before = sum(spend_in(months, shift_month(last, -12 - i)) for i in range(TREND_MONTHS))
    if year_before <= 0:
        return None
    return spend_in(months, shift_month(target, -12)) * recent / year_before


def forecast_range(months: dict[str, dict], last: str) -> dict:
    """The next three months as a range, from the tenant's own history.

    Seasonal-naive: each month is forecast as the same month last year,
    scaled by the recent trend. The range is the spread of this method's
    own past errors on this tenant: it is replayed on every earlier month
    it could have forecast, and the 10th-90th percentile of actual/forecast
    sets the low and high. Arithmetic, not an Aito prediction.
    """
    first = min(months) if months else last
    history = [m for m in months if m <= last]
    if not months or shift_month(last, -(12 + TREND_MONTHS - 1)) < first:
        return {"method": "seasonal-naive", "months": [],
                "reason": "needs at least a year and a quarter of history"}

    ratios = []
    for month in history:
        anchor = shift_month(month, -1)
        if shift_month(anchor, -(12 + TREND_MONTHS - 1)) < first:
            continue
        predicted = _seasonal_naive(months, month, anchor)
        if predicted and predicted > 0:
            ratios.append(spend_in(months, month) / predicted)
    ratios.sort()
    if ratios:
        low = ratios[int(0.1 * (len(ratios) - 1))]
        high = ratios[int(round(0.9 * (len(ratios) - 1)))]
    else:
        low = high = 1.0
    low, high = min(low, 1.0), max(high, 1.0)

    out = []
    for step in range(1, FORECAST_HORIZON + 1):
        target = shift_month(last, step)
        point = _seasonal_naive(months, target, last) or 0.0
        out.append({"month": target, "point": round(point, 2),
                    "low": round(point * low, 2), "high": round(point * high, 2)})
    return {"method": "seasonal-naive", "months": out, "errors_replayed": len(ratios)}
