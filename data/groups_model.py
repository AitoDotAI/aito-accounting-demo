"""Groups of tenants and the intercompany lines between them (ADR 0036).

Groups come from the tenants' name families ("Tähti Group Oy", "Tähti
Chemicals Oyj", ...): a family with a Group/Holding member is a group, and
that member is the parent. Families are taken largest first until the
grouped tenants hold the share of turnover that group members hold in
Finland (StatFin 13w9). Turnover is what a CFO feels in a consolidated
report, so it is the share matched; the tenant count is stated, not matched.

Intercompany lines are generated in pairs, a sale in the seller's books and
a purchase in the buyer's, with a shared reference. The buyer books after
the seller, so some lines cross a month end, and a few are booked for a
different amount: the ordinary processes behind the elimination
differences a consolidation team reconciles. Every number here without a
published source is in ASSUMPTIONS, named as one.
"""

import csv
import hashlib
import random
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path

SOURCES = Path(__file__).resolve().parent / "sources"
PARENT_WORDS = ("Group", "Holding", "Holdings")


def _published_group_turnover_share() -> float:
    """StatFin 13w9, 2024, all industries: group members' share of turnover."""
    with open(SOURCES / "statfin_13w9_group_companies.csv", newline="") as f:
        row = next(r for r in csv.DictReader(f) if r["tol"] == "SSS")
    return float(row["group_member_turnover_keur"]) / float(row["turnover_keur"])


GROUP_TURNOVER_SHARE = _published_group_turnover_share()

# OECD Transfer Pricing Guidelines (2022), chapter VII, section D: the
# simplified approach for low value-adding intra-group services charges cost
# plus 5%.
OECD_LOW_VALUE_MARKUP = 0.05

ASSUMPTIONS = {
    "management_fee_share": {
        "value": 0.01, "source": "assumption",
        "why": "no published Finnish figure for the size of intra-group service fees; "
               "1% of the subsidiary's revenue before the OECD mark-up"},
    "goods_share_of_trader_materials": {
        "value": 0.10, "source": "assumption",
        "why": "no published figure for intra-group goods within a Finnish group; "
               "10% of the trading member's materials purchases"},
    "booking_lag_days": {
        "value": (0, 10), "source": "assumption",
        "why": "the buyer books an intercompany invoice some days after the seller issues it; "
               "a uniform 0-10 days carries late-month lines over the month end"},
    "amount_mismatch_share": {
        "value": 0.02, "source": "assumption",
        "why": "a few lines are booked by the buyer for a different amount (a corrected invoice "
               "not yet matched)"},
}


def rng_for(*parts: str) -> random.Random:
    digest = hashlib.sha256(":".join(parts).encode()).hexdigest()
    return random.Random(int(digest[:16], 16))


def form_groups(customers: list[dict], spend: dict[str, float],
                target_share: float = GROUP_TURNOVER_SHARE) -> list[dict]:
    """Groups from name families, largest first, until they hold `target_share` of spend."""
    families: dict[str, list[dict]] = defaultdict(list)
    for c in customers:
        families[c["name"].split()[0]].append(c)
    candidates = []
    for family, members in families.items():
        parents = [m for m in members if any(w in m["name"].split() for w in PARENT_WORDS)]
        if not parents or len(members) < 2:
            continue
        parent = max(parents, key=lambda m: (spend.get(m["customer_id"], 0.0), m["customer_id"]))
        total = sum(spend.get(m["customer_id"], 0.0) for m in members)
        candidates.append((total, family, parent["customer_id"], sorted(m["customer_id"] for m in members)))
    candidates.sort(key=lambda c: (-c[0], c[1]))

    everyone = sum(spend.values())
    groups, held = [], 0.0
    for total, family, parent, members in candidates:
        if held / everyone >= target_share:
            break
        groups.append({"group_id": f"GRP-{family}", "parent": parent, "members": members})
        held += total
    return groups


def intercompany_pairs(group: dict, revenue: dict[str, dict[str, float]],
                       industries: dict[str, str] | None = None,
                       materials: dict[str, dict[str, float]] | None = None) -> tuple[list[dict], list[dict]]:
    """The group's intercompany sales and the partner purchases, one pair per line.

    `revenue` and `materials` are by member and month; `industries` maps a
    member to its 13vx row (ADR 0034), used to find manufacturing and trading
    members for intra-group goods.
    """
    sales, purchases = [], []
    parent = group["parent"]
    for sub in group["members"]:
        if sub == parent:
            continue
        for month, amount in sorted(revenue.get(sub, {}).items()):
            fee = amount * ASSUMPTIONS["management_fee_share"]["value"] * (1 + OECD_LOW_VALUE_MARKUP)
            _pair(sales, purchases, group, "management fee", parent, sub, month, fee)

    industries = industries or {}
    makers = [m for m in group["members"] if industries.get(m) == "C"]
    traders = [m for m in group["members"] if industries.get(m, "").startswith("G")]
    if makers and traders and materials:
        maker = makers[0]
        for trader in traders:
            for month, bought in sorted(materials.get(trader, {}).items()):
                goods = bought * ASSUMPTIONS["goods_share_of_trader_materials"]["value"]
                _pair(sales, purchases, group, "goods", maker, trader, month, goods)
    return sales, purchases


def _pair(sales, purchases, group, kind, seller, buyer, month, amount) -> None:
    reference = f"{group['group_id']}-{kind[:1].upper()}-{seller}-{buyer}-{month}"
    rng = rng_for(reference)
    issued = date.fromisoformat(f"{month}-{rng.randint(1, 28):02d}")
    low, high = ASSUMPTIONS["booking_lag_days"]["value"]
    booked = issued + timedelta(days=rng.randint(low, high))
    buyer_amount = amount
    if rng.random() < ASSUMPTIONS["amount_mismatch_share"]["value"]:
        buyer_amount = amount * rng.uniform(0.9, 0.98)
    sales.append({"ic_reference": reference, "kind": kind, "seller": seller, "buyer": buyer,
                  "month": month, "amount": round(amount, 2), "booked": issued.isoformat()})
    purchases.append({"ic_reference": reference, "kind": kind, "seller": seller, "buyer": buyer,
                      "amount": round(buyer_amount, 2), "booked": booked.isoformat()})
