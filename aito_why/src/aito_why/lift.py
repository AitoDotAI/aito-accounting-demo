"""What is unusual in one month: Aito's `_relate` lift against the population's other months.

A euro split ranks what moved a total; this says what appears more often
than usual. It counts rows, not euros, so a regular supplier billing more
is large in euros and ordinary here, and a new supplier's first row is the
reverse. Both are worth seeing.
"""

from typing import Callable

from aito_why.months import shift_month

# A lift from a handful of rows is noise: one new row in a month of five
# would read as a dramatic driver. At 20, one row is at most 5% of the month.
MIN_ROWS = 20

# Every value of the field, not Aito's default few: a value left out would
# read "not unusual" without having been asked.
RELATE_LIMIT = 1000


def month_range(month: str, date_field: str) -> dict:
    # A $gte/$lt range on a "YYYY-MM-DD" string selects exactly the month's
    # rows, so the schema needs no separate period field.
    return {date_field: {"$gte": f"{month}-01", "$lt": f"{shift_month(month, 1)}-01"}}


def month_selector(month: str, *, date_field: str | None = None, month_field: str | None = None) -> dict:
    """The condition that selects one month's rows, by a date field or a month field.

    A table may store the month itself, "YYYY-MM", rather than a date. On
    such a field, April's date range selects May's rows ("2026-04" <
    "2026-04-01" <= "2026-05" < "2026-05-01") without an error, so the field
    is matched by its exact value instead.
    """
    if (date_field is None) == (month_field is None):
        raise ValueError(f"Select the month by exactly one of date_field or month_field, "
                         f"got date_field={date_field!r}, month_field={month_field!r}")
    if month_field is not None:
        return {month_field: month}
    return month_range(month, date_field)


def as_conjunction(where: dict) -> dict:
    """Spell a multi-key condition as an explicit `$and`.

    A v2 `_relate` given a `where` dict with several keys keeps one of them
    and drops the rest, silently (measured on Aito 2.10.3).
    """
    if len(where) <= 1 or any(k.startswith("$") for k in where):
        return where
    return {"$and": [{k: v} for k, v in where.items()]}


def relate_query(table: str, scope: dict, month: str, field: str, *, date_field: str | None = None,
                 month_field: str | None = None, limit: int = RELATE_LIMIT) -> dict:
    """The v2 `_query` body: each value of `field`, related to "this month GIVEN the scope".

    The `$on` proposition makes the scope the population, so the base rate
    is the scope's own (one tenant's, one shop's), not every row's. The
    month is selected by `date_field` or `month_field` (see `month_selector`).
    """
    return {
        "from": table,
        "where": {"$on": [month_selector(month, date_field=date_field, month_field=month_field),
                          as_conjunction(scope)]},
        "relate": [field],
        "select": ["related", "lift", "fs"],
        "orderBy": "lift",
        "limit": limit,
    }


def read_lifts(response: dict, field: str) -> dict:
    """Each related value's lift, with how many of the month's rows carry it."""
    lifts = {}
    for hit in response.get("hits", []):
        value = hit["related"][field]
        # The v1 API answers {"vendor": {"$has": "X"}}, v2 {"vendor": "X"}.
        if isinstance(value, dict):
            value = value["$has"]
        lifts[value] = {
            "lift": round(hit["lift"], 2),
            "in_month": int(hit["fs"]["fOnCondition"]),
            "rows_in_month": int(hit["fs"]["fCondition"]),
        }
    return lifts


def unusual_this_month(query: Callable[[dict], dict], table: str, scope: dict, month: str, field: str,
                       rows_in_month: int, *, date_field: str | None = None, month_field: str | None = None,
                       min_rows: int = MIN_ROWS) -> dict:
    """Lifts for `field` in `month`, or none when the month has too few rows to say.

    `query` sends a v2 `_query` body to Aito and returns the parsed answer.
    """
    month_selector(month, date_field=date_field, month_field=month_field)  # refuse a bad call early
    if rows_in_month < min_rows:
        return {"lifts": {}, "too_few_rows": True, "min_rows": min_rows}
    response = query(relate_query(table, scope, month, field, date_field=date_field, month_field=month_field))
    return {"lifts": read_lifts(response, field), "too_few_rows": False, "min_rows": min_rows}
