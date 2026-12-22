"""The lines behind a driver, and what is at stake in them (ADR 0033, steps 4-5).

A line a person has corrected shows the correction and no $why: the
explanation was Aito's for the value before the correction, and carrying it
across would explain an answer nobody holds any more.
"""

import pytest

from src.cfo_lines import at_stake, check_lines, likely_duplicates, lines_behind, overridden_invoice_ids
from src.spend_report import CAPEX_ACCOUNT


def line(invoice_id, amount, vendor="Kesko Oyj", month="2026-03", gl_code="4400"):
    return {"invoice_id": invoice_id, "customer_id": "CUST-0000", "vendor": vendor, "amount": amount,
            "gl_code": gl_code, "cost_centre": "CC-100", "invoice_date": f"{month}-10"}


def test_the_lines_are_the_drivers_in_that_month_largest_first():
    invoices = [line("A", 10.0), line("B", 30.0), line("C", 99.0, vendor="Telia"),
                line("D", 50.0, month="2026-02"), line("E", 70.0, gl_code=CAPEX_ACCOUNT)]

    lines = lines_behind(invoices, "2026-03", "vendor", "Kesko Oyj")

    assert [x["invoice_id"] for x in lines] == ["B", "A"]


def test_the_same_vendor_and_amount_twice_in_a_month_is_a_likely_duplicate():
    lines = [line("A", 1200.0), line("B", 1200.0), line("C", 80.0)]

    duplicates = likely_duplicates(lines)

    assert duplicates == [{"vendor": "Kesko Oyj", "amount": 1200.0, "invoice_ids": ["A", "B"], "extra": 1200.0}]


def flag_for(invoice, why=("evidence",)):
    return {"invoice_id": invoice["invoice_id"], "title": "Unusual GL", "why": list(why)}


def test_a_flagged_line_carries_its_why():
    checked = check_lines([line("A", 10.0)], overridden=set(), scan=lambda inv: flag_for(inv))

    assert checked[0]["flag"]["why"] == ["evidence"]


def test_an_overridden_line_shows_no_why():
    checked = check_lines([line("A", 10.0)], overridden={"A"}, scan=lambda inv: flag_for(inv))

    assert checked[0]["overridden"] is True
    assert checked[0]["flag"]["why"] == []


def test_only_the_largest_lines_are_checked_and_the_page_can_say_how_many():
    lines = [line(str(i), float(100 - i)) for i in range(40)]

    checked = check_lines(lines, overridden=set(), scan=lambda inv: None, limit=25)

    assert len(checked) == 25


def test_at_stake_counts_each_line_once():
    lines = [line("A", 1200.0), line("B", 1200.0), line("C", 500.0)]
    checked = [{"line": x, "flag": flag_for(x) if x["invoice_id"] in ("B", "C") else None, "overridden": False}
               for x in lines]

    stake = at_stake(checked, likely_duplicates(lines))

    # B is both a duplicate copy and flagged; it counts once.
    assert stake == {"euros": 1700.0, "invoice_ids": ["B", "C"]}


class OverridesClient:
    def __init__(self, rows):
        self.rows = rows

    def search(self, table, where, limit=10):
        assert table == "overrides"
        return {"hits": self.rows[:limit], "total": len(self.rows)}


def test_overridden_ids_are_the_tenants_corrected_invoices():
    client = OverridesClient([{"invoice_id": "A"}, {"invoice_id": "B"}])

    assert overridden_invoice_ids(client, "CUST-0000") == {"A", "B"}


def test_a_truncated_override_list_fails_loudly():
    # Missing an override would put a $why on a corrected line.
    client = OverridesClient([{"invoice_id": str(i)} for i in range(5)])

    with pytest.raises(RuntimeError):
        overridden_invoice_ids(client, "CUST-0000", limit=3)


def test_a_corrected_line_is_not_at_stake():
    # Someone already looked at it.
    lines = [line("A", 1200.0), line("B", 1200.0), line("C", 500.0)]
    checked = [{"line": x, "flag": flag_for(x), "overridden": x["invoice_id"] == "C"} for x in lines]

    stake = at_stake(checked, likely_duplicates(lines))

    assert stake == {"euros": 2400.0, "invoice_ids": ["A", "B"]}


def test_a_corrected_duplicate_copy_is_not_at_stake():
    lines = [line("A", 1200.0), line("B", 1200.0)]
    checked = [{"line": x, "flag": None, "overridden": x["invoice_id"] == "B"} for x in lines]

    assert at_stake(checked, likely_duplicates(lines)) == {"euros": 0.0, "invoice_ids": []}


def test_an_override_list_without_a_total_is_not_trusted():
    class NoTotal:
        def search(self, table, where, limit=10):
            return {"hits": [{"invoice_id": "A"}]}

    with pytest.raises(RuntimeError):
        overridden_invoice_ids(NoTotal(), "CUST-0000")
