"""Where a monthly series is heading: arithmetic from its own history, not an Aito prediction.

Extracted from the accounting demo's CFO view ("where it is heading", ADR
0033), where the series is a tenant's monthly spend.
"""

from aito_why.months import shift_month

METHOD = "seasonal-naive"


def _value(series: dict[str, float], month: str) -> float:
    # A month absent from the series counts as 0, not as unknown.
    return series.get(month, 0.0)


def _seasonal_naive(series: dict[str, float], target: str, last: str, trend_months: int) -> float | None:
    """Same month a year earlier, scaled by how the last few months compare with a year before."""
    recent = sum(_value(series, shift_month(last, -i)) for i in range(trend_months))
    year_before = sum(_value(series, shift_month(last, -12 - i)) for i in range(trend_months))
    if year_before <= 0:
        return None
    return _value(series, shift_month(target, -12)) * recent / year_before


def seasonal_range(series: dict[str, float], last: str, *, horizon: int = 3, trend_months: int = 3) -> dict:
    """The `horizon` months after `last`, each as a point and a range.

    `series` maps "YYYY-MM" to a value. **A month missing from it counts
    as 0**, as a month with no invoices spent nothing. A caller whose
    missing months mean "unknown" must fill or drop them first: treated as
    zeros, they pull the trend and the range down.

    Seasonal-naive: each month is forecast as the same month a year
    earlier, scaled by the last `trend_months` against the same months a
    year before. The range is this method's own past error on the series:
    it is replayed on every earlier month it could have forecast, and the
    10th-90th percentile of actual/forecast sets the low and high.

    Returns `method`, `months` ([{month, point, low, high}]) and
    `errors_replayed`, or `reason` with no months. `ratios_replayed` is
    every replayed actual/forecast ratio, sorted, for a caller that wants
    more from them than the range.
    """
    first = min(series) if series else last
    history = [m for m in series if m <= last]
    if not series or shift_month(last, -(12 + trend_months - 1)) < first:
        return {"method": METHOD, "months": [], "reason": "needs at least a year and a quarter of history",
                "ratios_replayed": []}

    ratios = []
    for month in history:
        anchor = shift_month(month, -1)
        if shift_month(anchor, -(12 + trend_months - 1)) < first:
            continue
        predicted = _seasonal_naive(series, month, anchor, trend_months)
        if predicted and predicted > 0:
            ratios.append(_value(series, month) / predicted)
    ratios.sort()
    if ratios:
        low = ratios[int(0.1 * (len(ratios) - 1))]
        high = ratios[int(round(0.9 * (len(ratios) - 1)))]
    else:
        low = high = 1.0
    low, high = min(low, 1.0), max(high, 1.0)

    out = []
    for step in range(1, horizon + 1):
        target = shift_month(last, step)
        point = _seasonal_naive(series, target, last, trend_months)
        if point is None:
            return {"method": METHOD, "months": [],
                    "reason": "no value in the same months a year earlier to scale from",
                    "ratios_replayed": ratios}
        out.append({"month": target, "point": round(point, 2),
                    "low": round(point * low, 2), "high": round(point * high, 2)})
    return {"method": METHOD, "months": out, "errors_replayed": len(ratios), "ratios_replayed": ratios}
