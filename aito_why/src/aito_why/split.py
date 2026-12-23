"""How much each value of a field moved a month's total: a sum, exact to the cent."""

from collections import defaultdict
from typing import Callable

from aito_why.months import cents, shift_month


def value_of(row: dict, field: str):
    try:
        return row[field]
    except KeyError:
        raise KeyError(f"a row has no {field!r}; it has {sorted(row)}") from None


def split_change(rows: list[dict], month: str, by: str, *, month_of: Callable[[dict], str],
                 amount: str = "amount", value_of: Callable[[dict, str], object] = value_of) -> list[dict]:
    """The change from the month before, split by `by` and ranked by its size in euros.

    The changes add up to the month's total change. Rows outside the two
    months are ignored; filter out rows that are not part of the total
    (capex, say) before calling.
    """
    previous = shift_month(month, -1)
    this_month: dict[object, int] = defaultdict(int)
    last_month: dict[object, int] = defaultdict(int)
    for row in rows:
        row_month = month_of(row)
        if row_month == month:
            this_month[value_of(row, by)] += cents(row[amount])
        elif row_month == previous:
            last_month[value_of(row, by)] += cents(row[amount])
    drivers = [{
        "key": key,
        "this_month": this_month[key] / 100,
        "previous_month": last_month[key] / 100,
        "change": (this_month[key] - last_month[key]) / 100,
    } for key in set(this_month) | set(last_month)]
    drivers.sort(key=lambda d: (-abs(d["change"]), d["key"]))
    return drivers
