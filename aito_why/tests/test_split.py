"""The exact split of a month's change by one field."""

import pytest

from aito_why import split_change

ROWS = [
    {"id": 1, "date": "2026-02-10", "amount": 100.10, "vendor": "A"},
    {"id": 2, "date": "2026-03-05", "amount": 250.20, "vendor": "A"},
    {"id": 3, "date": "2026-03-07", "amount": 0.30, "vendor": "B"},
    {"id": 4, "date": "2026-02-20", "amount": 80.00, "vendor": "C"},
    {"id": 5, "date": "2026-01-02", "amount": 999.00, "vendor": "A"},  # two months back: not in the split
]


def month_of(row):
    return row["date"][:7]


def test_the_changes_add_up_to_the_months_change_to_the_cent():
    drivers = split_change(ROWS, "2026-03", "vendor", month_of=month_of)

    assert sum(d["change"] for d in drivers) == pytest.approx((250.20 + 0.30) - (100.10 + 80.00), abs=0.001)
    assert {d["key"]: d["change"] for d in drivers} == {"A": 150.1, "C": -80.0, "B": 0.3}


def test_drivers_are_ranked_by_the_size_of_the_change_then_by_key():
    drivers = split_change(ROWS, "2026-03", "vendor", month_of=month_of)

    assert [d["key"] for d in drivers] == ["A", "C", "B"]
    assert drivers[0] == {"key": "A", "this_month": 250.2, "previous_month": 100.1, "change": 150.1}


def test_the_amount_field_can_be_named():
    rows = [{"date": "2026-03-01", "net": 5.0, "vendor": "A"}]

    assert split_change(rows, "2026-03", "vendor", month_of=month_of, amount="net")[0]["change"] == 5.0


def test_a_row_without_the_field_fails_loudly_naming_what_it_has():
    with pytest.raises(KeyError, match="no 'cost_centre'.*amount"):
        split_change(ROWS, "2026-03", "cost_centre", month_of=month_of)
