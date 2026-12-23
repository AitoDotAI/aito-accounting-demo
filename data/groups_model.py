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
import unicodedata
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
    "unreferenced_share": {
        "value": 0.30, "source": "assumption",
        "why": "no published figure for how often a buyer books an intercompany invoice without the "
               "seller's reference; a third, so the matcher has real work"},
    "clerk_text": {
        "value": {"name_left_out": 0.20, "typo": 0.10, "order_whole": 0.50, "order_truncated": 0.30},
        "source": "assumption",
        "why": "how a clerk retypes the seller's text, as pre-registered for the matching probe "
               "(docs/notes/ic-matching-preregistration.md)"},
}
# Opt-in (`shared_services=True`), a draft for a fixture on which the
# matching rule can be wrong: on the default one every line is unique, so
# its first proposal is always right (docs/notes/ic-hybrid-fixture-result.md).
SHARED_SERVICES = {
    "recharges": {
        "value": {"Toimitilat": "parent", "IT-tuki": "first subsidiary"}, "source": "assumption",
        "why": "groups recharge shared services monthly: office rent from the parent, IT support "
               "from one subsidiary that runs it for the others (the parent runs it for that one)"},
    "flat_price_steps": {
        "value": (500.0, 1000.0, 1500.0, 2000.0, 2500.0), "source": "assumption",
        "why": "a recharge is a flat monthly price in round steps, fixed per seller, buyer and service, "
               "so lines repeat month after month and two services can cost a buyer the same sum"},
    "month_left_out": {
        "value": 0.5, "source": "assumption",
        "why": "a clerk booking a recurring flat charge often types only the service, not the month"},
    "catch_up_share": {
        "value": 0.15, "source": "assumption",
        "why": "a recurring charge left unapproved for a month is booked on the day the next month's is, "
               "so two lines of the same price share one booking date"},
}
MONTH_FI = ["tammikuu", "helmikuu", "maaliskuu", "huhtikuu", "toukokuu", "kesäkuu", "heinäkuu",
            "elokuu", "syyskuu", "lokakuu", "marraskuu", "joulukuu"]
MONTH_EN = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]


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
                       materials: dict[str, dict[str, float]] | None = None,
                       names: dict[str, str] | None = None,
                       shared_services: bool = False) -> tuple[list[dict], list[dict]]:
    """The group's intercompany sales and the partner purchases, one pair per line.

    `revenue` and `materials` are by member and month; `industries` maps a
    member to its 13vx row (ADR 0034), used to find manufacturing and trading
    members for intra-group goods. `shared_services` adds the monthly
    recharges in SHARED_SERVICES after the other lines, leaving those as
    they were.
    """
    sales, purchases = [], []
    names = names or {}
    parent = group["parent"]
    for sub in group["members"]:
        if sub == parent:
            continue
        for month, amount in sorted(revenue.get(sub, {}).items()):
            fee = amount * ASSUMPTIONS["management_fee_share"]["value"] * (1 + OECD_LOW_VALUE_MARKUP)
            _pair(sales, purchases, group, "fee", parent, sub, month, fee, names)

    industries = industries or {}
    makers = [m for m in group["members"] if industries.get(m) == "C"]
    traders = [m for m in group["members"] if industries.get(m, "").startswith("G")]
    if makers and traders and materials:
        maker = makers[0]
        for trader in traders:
            for month, bought in sorted(materials.get(trader, {}).items()):
                goods = bought * ASSUMPTIONS["goods_share_of_trader_materials"]["value"]
                _pair(sales, purchases, group, "goods", maker, trader, month, goods, names)
    if shared_services:
        _recharges(sales, purchases, group, revenue, names)
    return sales, purchases


def _recharges(sales, purchases, group, revenue, names) -> None:
    parent = group["parent"]
    subsidiaries = [m for m in group["members"] if m != parent]
    for sub in subsidiaries:
        it_provider = parent if sub == subsidiaries[0] else subsidiaries[0]
        for kind, seller in (("Toimitilat", parent), ("IT-tuki", it_provider)):
            price = rng_for(group["group_id"], kind, seller, sub).choice(
                SHARED_SERVICES["flat_price_steps"]["value"])
            first = len(purchases)
            for month in sorted(revenue.get(sub, {})):
                _pair(sales, purchases, group, kind, seller, sub, month, price, names)
            series = purchases[first:]
            for line, next_line in zip(series, series[1:]):
                if rng_for(line["purchase_id"], "catch-up").random() < SHARED_SERVICES["catch_up_share"]["value"]:
                    line["booked"] = next_line["booked"]


def _pair(sales, purchases, group, kind, seller, buyer, month, amount, names) -> None:
    reference = f"{group['group_id']}-{kind[:1].upper()}-{seller}-{buyer}-{month}"
    rng = rng_for(reference)
    issued = date.fromisoformat(f"{month}-{rng.randint(1, 28):02d}")
    low, high = ASSUMPTIONS["booking_lag_days"]["value"]
    booked = issued + timedelta(days=rng.randint(low, high))
    buyer_amount = amount
    if rng.random() < ASSUMPTIONS["amount_mismatch_share"]["value"]:
        buyer_amount = amount * rng.uniform(0.9, 0.98)
    order = str(rng.randint(10000, 99999))
    seller_text = {"fee": f"Konsernipalvelut {month[5:]}/{month[:4]}",
                   "goods": f"Tavaraerä, tilaus {order}",
                   "Toimitilat": f"Toimitilavuokra {month[5:]}/{month[:4]}",
                   "IT-tuki": f"IT-tukipalvelut {month[5:]}/{month[:4]}"}[kind]
    unreferenced = rng.random() < ASSUMPTIONS["unreferenced_share"]["value"]
    sales.append({"ic_reference": reference, "group_id": group["group_id"], "kind": kind,
                  "seller": seller, "buyer": buyer,
                  "month": month, "amount": round(amount, 2), "booked": issued.isoformat(),
                  "description": seller_text})
    purchases.append({"purchase_id": f"{reference}-B", "group_id": group["group_id"], "kind": kind,
                      "seller": seller, "buyer": buyer,
                      "amount": round(buyer_amount, 2), "booked": booked.isoformat(),
                      # Without the seller's reference the buyer's line is only its own text,
                      # amount and date; `true_reference` is kept for measuring, never matched on.
                      "ic_reference": None if unreferenced else reference, "true_reference": reference,
                      "description": _clerk_text(rng, kind, names.get(seller, seller), month, order)})


def _clerk_text(rng, kind, seller_name, month, order) -> str:
    """The seller's line as the buyer's clerk retypes it (ASSUMPTIONS["clerk_text"])."""
    a = ASSUMPTIONS["clerk_text"]["value"]
    mm, yy = int(month[5:]), month[2:4]
    if kind == "fee":
        body = rng.choice([f"KONS.PALV {mm}/{yy}", f"mgmt fee {MONTH_EN[mm - 1]}",
                           f"konsernipalvelumaksu {MONTH_FI[mm - 1]}", f"konsernipalvelut {mm:02d}/{yy}"])
    elif kind in ("Toimitilat", "IT-tuki"):
        service = rng.choice({"Toimitilat": ["vuokra", "toimitilavuokra", "office rent"],
                              "IT-tuki": ["IT-tuki", "it support", "tukipalvelut"]}[kind])
        when = rng.choice([f"{mm}/{yy}", MONTH_FI[mm - 1], MONTH_EN[mm - 1]])
        body = service if rng.random() < SHARED_SERVICES["month_left_out"]["value"] else f"{service} {when}"
    else:
        r = rng.random()
        ref = order if r < a["order_whole"] else (order[:3] if r < a["order_whole"] + a["order_truncated"] else "")
        body = rng.choice([f"tavara til {ref}", f"goods order {ref}", f"TAVARAERÄ {ref}"]).strip()
    words = seller_name.split()
    ascii_name = "".join(c for c in unicodedata.normalize("NFKD", seller_name) if not unicodedata.combining(c))
    variants = [seller_name.upper(), f"{words[0]} {words[1][:4]}" if len(words) > 1 else seller_name, ascii_name]
    name = "" if rng.random() < a["name_left_out"] else rng.choice(variants)
    text = f"{name} {body}".strip()
    if len(text) >= 6 and rng.random() < a["typo"]:
        i = rng.randrange(1, len(text) - 2)
        text = text[:i] + text[i + 1:] if rng.random() < 0.5 else text[:i] + text[i + 1] + text[i] + text[i + 2:]
    return text


def group_member_rows(groups: list[dict]) -> list[dict]:
    """Group membership as rows, one per member, for a table a view can read."""
    return [{"group_id": g["group_id"], "customer_id": m,
             "role": "parent" if m == g["parent"] else "subsidiary"}
            for g in groups for m in g["members"]]


def ic_pairs_table(sales: list[dict], purchases: list[dict], names: dict[str, str] | None = None) -> list[dict]:
    """The labelled training pairs for the matcher, from the reconciled (referenced) lines.

    Each referenced purchase against every sale to the same buyer in the
    window before it, labelled with whether it is the true one: the table
    `_predict is_match` learns from (docs/notes/ic-matching-preregistration-2.md).
    """
    from src.ic_matching import WINDOW_DAYS, pair_features
    names = names or {}
    rows = []
    for p in purchases:
        if not p["ic_reference"]:
            continue
        booked = date.fromisoformat(p["booked"])
        for s in sales:
            if s["buyer"] == p["buyer"] and booked - timedelta(days=WINDOW_DAYS) <= date.fromisoformat(s["booked"]) <= booked:
                rows.append({**pair_features(p, s, names), "is_match": s["ic_reference"] == p["ic_reference"]})
    return rows
