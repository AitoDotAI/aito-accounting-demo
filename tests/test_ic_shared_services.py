"""Shared-service recharges: intercompany lines a rule can pair wrongly (opt-in, draft).

On the default fixture every intercompany line is unique: one fee from the
parent and one goods lot from the maker per buyer and month, with the month
in the clerk's text. The rule's first proposal is then always right, so a
measurement cannot show the gate holding a wrong proposal back
(docs/notes/ic-hybrid-fixture-result.md).

Groups also recharge shared services at flat monthly prices: office rent
from the parent, IT support from a sibling. The lines repeat month after
month for the same amount, and two sellers can charge one buyer the same
round sum. `shared_services=True` adds them. `true_reference` stays on
every purchase, for measuring only.
"""

from datetime import date, timedelta

from data.groups_model import SHARED_SERVICES, intercompany_pairs
from src.ic_matching import rule_ranking

GROUP = {"group_id": "GRP-Tähti", "parent": "CUST-0000",
         "members": ["CUST-0000", "CUST-0001", "CUST-0002", "CUST-0003"]}
NAMES = {"CUST-0000": "Tähti Group Oy", "CUST-0001": "Tähti Systems Oy",
         "CUST-0002": "Tähti Foods Oy", "CUST-0003": "Tähti Logistics Oy"}
MONTHS = [f"{y}-{m:02d}" for y in (2024, 2025) for m in range(1, 13)]
REVENUE = {m: {month: 80_000.0 for month in MONTHS} for m in GROUP["members"][1:]}


def recharges(sales):
    return [s for s in sales if s["kind"] in ("Toimitilat", "IT-tuki")]


def test_the_default_fixture_has_no_recharges():
    sales, _ = intercompany_pairs(GROUP, REVENUE, names=NAMES)

    assert recharges(sales) == []


def test_the_parent_charges_rent_and_a_sibling_charges_it_support_each_month():
    sales, _ = intercompany_pairs(GROUP, REVENUE, names=NAMES, shared_services=True)

    rent = {(s["seller"], s["buyer"]) for s in sales if s["kind"] == "Toimitilat"}
    it = {(s["seller"], s["buyer"]) for s in sales if s["kind"] == "IT-tuki"}
    assert rent == {("CUST-0000", b) for b in ("CUST-0001", "CUST-0002", "CUST-0003")}
    # The first subsidiary runs IT for the others; the parent runs it for that one.
    assert it == {("CUST-0001", "CUST-0002"), ("CUST-0001", "CUST-0003"), ("CUST-0000", "CUST-0001")}
    assert len(recharges(sales)) == 6 * len(MONTHS)


def test_a_recharge_is_a_flat_round_price_the_same_every_month():
    sales, _ = intercompany_pairs(GROUP, REVENUE, names=NAMES, shared_services=True)
    steps = SHARED_SERVICES["flat_price_steps"]["value"]

    for key in {(s["seller"], s["buyer"], s["kind"]) for s in recharges(sales)}:
        amounts = {s["amount"] for s in recharges(sales) if (s["seller"], s["buyer"], s["kind"]) == key}
        assert len(amounts) == 1 and amounts <= set(steps)


def test_recharges_are_deterministic_and_leave_the_other_lines_unchanged():
    plain, plain_purchases = intercompany_pairs(GROUP, REVENUE, names=NAMES)
    sales, purchases = intercompany_pairs(GROUP, REVENUE, names=NAMES, shared_services=True)

    assert [s for s in sales if s["kind"] in ("fee", "goods")] == plain
    assert [p for p in purchases if p["kind"] in ("fee", "goods")] == plain_purchases
    assert intercompany_pairs(GROUP, REVENUE, names=NAMES, shared_services=True) == (sales, purchases)


def test_with_recharges_the_rules_first_proposal_is_sometimes_wrong():
    # The point of the option: lines a measurement can find the rule wrong on.
    # Candidates as the app takes them: the buyer's sales in the 60 days before.
    sales, purchases = intercompany_pairs(GROUP, REVENUE, names=NAMES, shared_services=True)
    unreferenced = [p for p in purchases if p["ic_reference"] is None]

    wrong = [p for p in unreferenced
             if rule_ranking(p, [s for s in sales if s["buyer"] == p["buyer"] and s["booked"] <= p["booked"]
                                 and s["booked"] >= _days_before(p["booked"], 60)], NAMES)[0]["ic_reference"]
             != p["true_reference"]]

    assert 0 < len(wrong) < len(unreferenced) / 2


def _days_before(day: str, days: int) -> str:
    return (date.fromisoformat(day) - timedelta(days=days)).isoformat()
