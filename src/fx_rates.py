"""ECB euro reference rates, as a published table (ADR 0037, section 4).

Currency conversion is data, not a prediction. Every conversion names the
rate and its date. A day with no published rate (a weekend or a TARGET
holiday) uses the last rate published before it, and says so. The ECB
publishes these rates "for information purposes only", so the screen calls
them reference rates, not transaction rates.

Source: data/sources/ecb_reference_rates.csv, an extract of
https://www.ecb.europa.eu/stats/eurofxref/eurofxref-hist.zip (see
data/sources/README.md).
"""

import bisect
import csv
from dataclasses import dataclass
from datetime import date
from functools import lru_cache
from pathlib import Path

TABLE = Path(__file__).resolve().parent.parent / "data" / "sources" / "ecb_reference_rates.csv"
# Longer than any run of TARGET holidays and weekends (Christmas to New Year
# is at most five days); a gap past this means the table needs refreshing.
MAX_CARRY_DAYS = 7


@dataclass(frozen=True)
class Rate:
    currency: str
    units_per_eur: float
    rate_date: date
    carried_over: bool


@lru_cache(maxsize=1)
def _table() -> dict[str, tuple[list[date], list[float]]]:
    with open(TABLE, newline="") as f:
        rows = list(csv.DictReader(f))
    days = [date.fromisoformat(r["date"]) for r in rows]
    if days != sorted(days):
        raise ValueError(f"{TABLE} is not sorted by date")
    return {c: (days, [float(r[c]) for r in rows]) for c in rows[0] if c != "date"}


def rate_on(currency: str, day: date) -> Rate:
    if currency == "EUR":
        return Rate("EUR", 1.0, day, False)
    table = _table()
    if currency not in table:
        raise ValueError(f"no ECB rate for {currency} in {TABLE.name}; it holds {sorted(table)}")
    days, rates = table[currency]
    i = bisect.bisect_right(days, day) - 1
    if i < 0:
        raise ValueError(f"no ECB {currency} rate on or before {day}: the table starts {days[0]}")
    if (day - days[i]).days > MAX_CARRY_DAYS:
        raise ValueError(f"no ECB {currency} rate near {day}: the last is from {days[i]}; refresh the table")
    return Rate(currency, rates[i], days[i], days[i] != day)


def to_eur(amount: float, currency: str, day: date) -> dict:
    rate = rate_on(currency, day)
    label = f"ECB reference rate of {rate.rate_date}"
    if rate.carried_over:
        label += f" (last published before {day})"
    return {"eur": round(amount / rate.units_per_eur, 2), "currency": currency, "rate": rate.units_per_eur,
            "rate_date": rate.rate_date.isoformat(), "label": label}
