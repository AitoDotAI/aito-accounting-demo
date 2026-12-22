"""Groups, intercompany pairs and their elimination (ADR 0036).

The groups are calibrated to a published share (StatFin 13w9); the
intercompany lines are generated in pairs; consolidation removes the pairs
both sides booked in the month and lists the rest with their likely reason,
instead of forcing the group's numbers to tie.
"""

import pytest

from data.groups_model import (
    ASSUMPTIONS,
    OECD_LOW_VALUE_MARKUP,
    GROUP_TURNOVER_SHARE,
    form_groups,
    intercompany_pairs,
)
from src.consolidation import consolidate


def customers(*names):
    return [{"customer_id": f"CUST-{i:04d}", "name": n, "size_tier": "midmarket"} for i, n in enumerate(names)]


# ── Groups ──────────────────────────────────────────────────────────

def test_a_family_with_a_holding_member_is_a_group_with_that_member_as_parent():
    cs = customers("Tähti Group Oy", "Tähti Chemicals Oyj", "Lumi Networks Oy")
    spend = {"CUST-0000": 50.0, "CUST-0001": 50.0, "CUST-0002": 1.0}

    groups = form_groups(cs, spend, target_share=0.5)

    assert groups == [{"group_id": "GRP-Tähti", "parent": "CUST-0000", "members": ["CUST-0000", "CUST-0001"]}]


def test_the_largest_holding_member_is_the_parent():
    cs = customers("Niemi Holding Oy", "Niemi Steel Holding Oy", "Niemi Foods Oy")
    spend = {"CUST-0000": 10.0, "CUST-0001": 90.0, "CUST-0002": 5.0}

    assert form_groups(cs, spend, target_share=0.5)[0]["parent"] == "CUST-0001"


def test_a_family_without_a_holding_member_is_not_a_group():
    cs = customers("Koivu Retail Oy", "Koivu Software Oy")

    assert form_groups(cs, {"CUST-0000": 1.0, "CUST-0001": 1.0}, target_share=0.9) == []


def test_families_are_taken_largest_first_until_the_published_turnover_share():
    cs = customers("A Group Oy", "A Steel Oy", "B Group Oy", "B Steel Oy", "C Group Oy", "C Steel Oy", "D Retail Oy")
    spend = dict(zip([c["customer_id"] for c in cs], [40.0, 10.0, 15.0, 5.0, 5.0, 5.0, 20.0]))

    groups = form_groups(cs, spend, target_share=0.5)

    assert [g["group_id"] for g in groups] == ["GRP-A"]          # 50 of 100
    assert [g["group_id"] for g in form_groups(cs, spend, target_share=0.7)] == ["GRP-A", "GRP-B"]


def test_the_target_is_the_published_13w9_share():
    # 2024, all industries: group members held 414,546,290 of 549,265,467 kEUR turnover.
    assert GROUP_TURNOVER_SHARE == pytest.approx(414_546_290 / 549_265_467)


# ── Intercompany pairs ──────────────────────────────────────────────

GROUP = {"group_id": "GRP-Tähti", "parent": "CUST-0000", "members": ["CUST-0000", "CUST-0001", "CUST-0002"]}
REVENUE = {"CUST-0001": {"2025-03": 100_000.0, "2025-04": 120_000.0},
           "CUST-0002": {"2025-03": 50_000.0, "2025-04": 50_000.0}}


def test_the_parent_charges_each_subsidiary_a_management_fee_each_month():
    sales, purchases = intercompany_pairs(GROUP, REVENUE)
    fees = [s for s in sales if s["kind"] == "management fee"]

    assert {(s["seller"], s["buyer"], s["month"]) for s in fees} == {
        ("CUST-0000", "CUST-0001", "2025-03"), ("CUST-0000", "CUST-0001", "2025-04"),
        ("CUST-0000", "CUST-0002", "2025-03"), ("CUST-0000", "CUST-0002", "2025-04")}


def test_the_fee_is_the_assumed_share_of_revenue_with_the_oecd_mark_up():
    sales, _ = intercompany_pairs(GROUP, REVENUE)
    fee = next(s for s in sales if s["buyer"] == "CUST-0001" and s["month"] == "2025-03")

    expected = 100_000.0 * ASSUMPTIONS["management_fee_share"]["value"] * (1 + OECD_LOW_VALUE_MARKUP)
    assert fee["amount"] == pytest.approx(expected, abs=0.01)


def test_every_sale_has_its_partner_purchase_with_the_same_reference():
    sales, purchases = intercompany_pairs(GROUP, REVENUE)

    assert sorted(s["ic_reference"] for s in sales) == sorted(p["ic_reference"] for p in purchases)


def test_some_purchases_are_booked_in_the_next_month():
    # A 0-10 day booking lag carries late-month lines over the month end.
    many = {"CUST-0001": {f"2025-{m:02d}": 100_000.0 for m in range(1, 13)}}
    sales, purchases = intercompany_pairs({**GROUP, "members": ["CUST-0000", "CUST-0001"]}, many)
    by_ref = {p["ic_reference"]: p for p in purchases}

    assert any(by_ref[s["ic_reference"]]["booked"][:7] > s["booked"][:7] for s in sales)


def test_every_number_without_a_published_source_is_a_named_assumption():
    for name, entry in ASSUMPTIONS.items():
        assert entry["source"] == "assumption", name
        assert entry["why"], name


def test_the_same_group_gives_the_same_pairs():
    assert intercompany_pairs(GROUP, REVENUE) == intercompany_pairs(GROUP, REVENUE)


# ── Consolidation ───────────────────────────────────────────────────

def sale(ref, amount, booked, seller="CUST-0000", buyer="CUST-0001"):
    return {"ic_reference": ref, "seller": seller, "buyer": buyer, "amount": amount, "booked": booked}


def purchase(ref, amount, booked, seller="CUST-0000", buyer="CUST-0001"):
    return {"ic_reference": ref, "seller": seller, "buyer": buyer, "amount": amount, "booked": booked}


MEMBERS = {"CUST-0000": {"revenue": 1000.0, "costs": 600.0}, "CUST-0001": {"revenue": 5000.0, "costs": 4500.0}}


def test_a_pair_both_sides_booked_in_the_month_is_eliminated():
    result = consolidate("2025-03", MEMBERS, [sale("IC-1", 300.0, "2025-03-10")],
                         [purchase("IC-1", 300.0, "2025-03-12")])

    # The members' revenue already includes the 300 sale and their costs the 300 purchase.
    assert result["revenue"] == 6000.0 - 300.0
    assert result["costs"] == 5100.0 - 300.0
    assert result["differences"] == []


def test_a_purchase_booked_after_month_end_is_a_timing_difference_not_forced_to_zero():
    result = consolidate("2025-03", MEMBERS, [sale("IC-1", 300.0, "2025-03-29")],
                         [purchase("IC-1", 300.0, "2025-04-03")])

    assert result["revenue"] == 6000.0           # nothing eliminated: only one side is in March
    assert result["differences"] == [{
        "ic_reference": "IC-1", "seller": "CUST-0000", "buyer": "CUST-0001",
        "seller_amount": 300.0, "buyer_amount": None, "reason": "timing",
        "detail": "the buyer booked it on 2025-04-03, after the month end"}]


def test_two_sides_booked_for_different_amounts_are_an_amount_difference():
    result = consolidate("2025-03", MEMBERS, [sale("IC-1", 300.0, "2025-03-10")],
                         [purchase("IC-1", 280.0, "2025-03-12")])

    difference = result["differences"][0]
    assert (difference["reason"], difference["seller_amount"], difference["buyer_amount"]) == ("amount", 300.0, 280.0)
    # Only the agreed part is eliminated; the 20 stays visible.
    assert result["revenue"] == 6000.0 - 280.0


def test_the_eliminations_are_their_own_line():
    result = consolidate("2025-03", MEMBERS, [sale("IC-1", 300.0, "2025-03-10")],
                         [purchase("IC-1", 300.0, "2025-03-12")])

    assert result["eliminated"] == 300.0


def test_a_manufacturing_member_sells_goods_to_a_trading_member_at_the_oecd_mark_up_free_share():
    group = {"group_id": "GRP-Itä", "parent": "CUST-0000", "members": ["CUST-0000", "CUST-0001", "CUST-0002"]}
    industries = {"CUST-0001": "C", "CUST-0002": "G47"}
    materials = {"CUST-0002": {"2025-03": 40_000.0}}

    sales, _ = intercompany_pairs(group, {}, industries, materials)
    goods = [s for s in sales if s["kind"] == "goods"]

    assert [(s["seller"], s["buyer"]) for s in goods] == [("CUST-0001", "CUST-0002")]
    assert goods[0]["amount"] == pytest.approx(40_000.0 * ASSUMPTIONS["goods_share_of_trader_materials"]["value"])


def test_without_a_maker_and_a_trader_there_are_no_goods_lines():
    sales, _ = intercompany_pairs(GROUP, REVENUE, {"CUST-0001": "J62"}, {"CUST-0001": {"2025-03": 1.0}})

    assert all(s["kind"] == "management fee" for s in sales)


def test_a_few_purchases_are_booked_for_a_different_amount():
    # About 2% of lines: over a few hundred, at least one, and not most.
    revenue = {f"CUST-{i:04d}": {f"2025-{m:02d}": 50_000.0 for m in range(1, 13)} for i in range(1, 30)}
    group = {"group_id": "GRP-Big", "parent": "CUST-0000", "members": ["CUST-0000", *revenue]}
    sales, purchases = intercompany_pairs(group, revenue)
    by_ref = {p["ic_reference"]: p["amount"] for p in purchases}
    differing = sum(by_ref[s["ic_reference"]] != s["amount"] for s in sales)

    assert 1 <= differing <= len(sales) * 0.1
