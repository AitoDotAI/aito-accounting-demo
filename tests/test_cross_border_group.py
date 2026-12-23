"""A Swedish parent and a Swiss subsidiary, trading with each other (ADR 0037).

The generator writes each entity's ledger lines as its own system would:
the parent on BAS in SEK, the subsidiary on the Swiss SME chart in CHF. The
intercompany lines are generated in pairs by stated processes (booking lag,
rate dates, type mismatches, partial bookings, misbooked accounts). The
truth columns are for measuring only; nothing planted is shown as a finding.
"""

from collections import Counter
from datetime import date

import pytest

from data.charts_model import base_chart
from data.cross_border_group import ASSUMPTIONS, MEMBERS, UK_GAP, ledger_lines
from src.fx_rates import rate_on
from src.ic_currency import compare_in_eur

LINES = ledger_lines()
IC = [line for line in LINES if line["true_ic_type"] != "not intercompany"]


def pairs():
    by_reference = {}
    for line in IC:
        by_reference.setdefault(line["true_ic_reference"], {})[line["role"]] = line
    return by_reference


def test_the_group_is_a_swedish_parent_and_a_swiss_subsidiary_and_the_uk_gap_is_stated():
    assert {m["country"]: (m["system"], m["currency"]) for m in MEMBERS.values()} == {
        "SE": ("fortnox_bas", "SEK"), "CH": ("abacus_kmu", "CHF")}
    assert "not verified" in UK_GAP


def test_every_account_used_is_on_the_entitys_verified_chart():
    for line in LINES:
        chart = {a["number"] for a in base_chart(MEMBERS[line["entity_id"]]["system"])}
        assert line["account_number"] in chart and line["balance_account"] in chart, line["line_id"]


def test_every_pair_has_a_sale_in_one_entity_and_a_purchase_in_the_other():
    for reference, sides in pairs().items():
        assert set(sides) == {"seller", "buyer"}, reference
        assert sides["seller"]["entity_id"] != sides["buyer"]["entity_id"]
        assert sides["seller"]["true_ic_type"] == sides["buyer"]["true_ic_type"]


def test_the_seller_books_in_the_invoice_currency_and_the_buyer_converts_at_its_own_booking_date():
    for sides in pairs().values():
        seller, buyer = sides["seller"], sides["buyer"]
        assert seller["amount_local"] == seller["invoice_amount"]
        assert seller["invoice_currency"] == MEMBERS[seller["entity_id"]]["currency"]
        if "partial" in buyer["planted"]:
            continue
        booked = date.fromisoformat(buyer["booked"])
        expected = (buyer["invoice_amount"] / rate_on(buyer["invoice_currency"], booked).units_per_eur
                    * rate_on(buyer["currency"], booked).units_per_eur)
        assert buyer["amount_local"] == pytest.approx(expected, abs=0.01)


def test_the_swiss_entity_has_no_intercompany_accounts_so_its_lines_sit_with_third_parties():
    swiss = {line["balance_account"] for line in LINES if line["entity_id"] == "CH-SUB"}
    assert swiss <= {"1100", "2000", "2210"}


def test_the_swedish_entity_books_intercompany_on_its_group_accounts_unless_misbooked():
    for line in IC:
        if line["entity_id"] == "SE-PARENT":
            expected = {"1510", "2440"} if "misbooked" in line["planted"] else {"1560", "1660", "2460"}
            assert line["balance_account"] in expected, line["line_id"]


def test_third_party_lines_include_a_name_that_looks_like_the_group():
    outside = [line for line in LINES if line["true_ic_type"] == "not intercompany"]
    assert len(outside) > 2 * len(IC)
    assert any("Fjällvik" in line["counterparty_name"] for line in outside)


def test_each_planted_process_happens_and_stays_near_its_stated_share():
    buyers = [s["buyer"] for s in pairs().values()]
    counts = Counter(p for b in buyers for p in b["planted"])
    for process in ("unreferenced", "type_mismatch", "partial"):
        share = ASSUMPTIONS[f"{process}_share"]["value"]
        assert counts[process] >= 1
        assert counts[process] / len(buyers) == pytest.approx(share, abs=max(0.05, share))


def test_some_pairs_cross_a_month_end():
    crossing = [s for s in pairs().values() if s["seller"]["booked"][:7] != s["buyer"]["booked"][:7]]
    assert crossing


def test_the_generator_is_deterministic():
    assert ledger_lines() == LINES


def test_a_clean_pair_differs_in_eur_only_by_the_two_rate_dates():
    clean = next(s for s in pairs().values() if not s["buyer"]["planted"]
                 and s["seller"]["booked"] != s["buyer"]["booked"]
                 and s["seller"]["invoice_currency"] != "EUR")

    compared = compare_in_eur(clean["seller"], clean["buyer"])

    assert compared["amount_difference"] == 0.0
    assert compared["rate_date_difference_eur"] == pytest.approx(compared["difference_eur"], abs=0.02)


def test_a_partial_booking_shows_as_an_amount_difference_in_the_invoice_currency():
    partial = next(s for s in pairs().values() if "partial" in s["buyer"]["planted"])

    compared = compare_in_eur(partial["seller"], partial["buyer"])

    assert compared["amount_difference"] > 0
    assert compared["seller"]["label"].startswith("ECB reference rate of")


class Digits:
    """Hands out fixed digits, so a check digit can be compared with a published example."""

    def __init__(self, digits):
        self.digits = list(digits)

    def randint(self, low, high):
        return self.digits.pop(0)


def test_swedish_numbers_carry_the_luhn_check_digit():
    from data.cross_border_group import luhn_check_digit, swedish_org_number
    # The common textbook example of the check digit: 811218-9876.
    assert luhn_check_digit([8, 1, 1, 2, 1, 8, 9, 8, 7]) == 6
    number = swedish_org_number(Digits([0, 3, 6, 0, 7, 9]))
    assert number[:10] == "556036-079" and int(number[-1]) == luhn_check_digit([5, 5, 6, 0, 3, 6, 0, 7, 9])


def test_swiss_uids_carry_the_mod_11_check_digit():
    from data.cross_border_group import swiss_uid
    # Weights 5,4,3,2,7,6,5,4 over 11628171 sum to 132; 132 mod 11 = 0 -> check digit 0.
    assert swiss_uid(Digits([1, 1, 6, 2, 8, 1, 7, 1])) == "CHE-116.281.710"
