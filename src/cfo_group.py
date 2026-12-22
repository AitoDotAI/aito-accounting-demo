"""A group's intercompany lines for a month, as the consolidation view shows them (ADR 0036).

Reads the group's members and intercompany lines, pairs the purchases that
carry no shared reference with the measured hybrid (src/ic_matching.py),
and consolidates: auto-matched pairs are eliminated, the rest are listed
with their reason. Needs the v2 API, as `ic_matching` does.
"""

from src.consolidation import consolidate
from src.ic_matching import AUTO_MATCH_P, match_unreferenced

CAVEAT = ("The 0.80 gate was measured on synthetic intercompany lines: 91% matched automatically, "
          "none wrong (docs/notes/ic-matching-result-2.md). Not yet measured on real lines.")
MAX_ROWS = 50000


def read_all(client, table: str, where: dict) -> list[dict]:
    """Every row, or an error: a list cut short is not an answer."""
    result = client.search(table, where, limit=MAX_ROWS)
    if "total" not in result:
        raise RuntimeError(f"{table}: the answer has no total, so a cut-short list cannot be told from a whole one")
    if result["total"] > len(result.get("hits", [])):
        raise RuntimeError(f"{table}: {result['total']} rows exist, {len(result['hits'])} returned")
    return result.get("hits", [])


def build_ic_view(client, group_id: str, month: str) -> dict:
    members = read_all(client, "ic_group_members", {"group_id": group_id})
    if not members:
        raise ValueError(f"no group {group_id!r}")
    sales = read_all(client, "intercompany_sales", {"group_id": group_id})
    purchases = read_all(client, "intercompany_purchases", {"group_id": group_id})
    names = {c["customer_id"]: c["name"] for c in read_all(client, "customers", {})}

    # A seller line is open until a referenced purchase claims it.
    claimed = {p["ic_reference"] for p in purchases if p.get("ic_reference")}
    open_sales = [s for s in sales if s["ic_reference"] not in claimed]
    # Every unreferenced purchase, not just this month's: one sale pairs with
    # one purchase across months (src/ic_matching.py).
    unreferenced = [p for p in purchases if not p.get("ic_reference")]
    all_matches = match_unreferenced(client, unreferenced, open_sales, names)
    matches = [m for m in all_matches if m["booked"][:7] == month]

    summary = {d: {"lines": 0, "euros": 0.0} for d in ("auto", "person")}
    for m in matches:
        summary[m["decision"]]["lines"] += 1
        summary[m["decision"]]["euros"] = round(summary[m["decision"]]["euros"] + m["amount"], 2)
    member_ids = [m["customer_id"] for m in members]
    # Members' month here is their intercompany lines only: the view is about
    # what eliminates, not the whole P&L (that needs ADR 0034's books loaded).
    totals = {m: {"revenue": sum(s["amount"] for s in sales if s["seller"] == m and s["booked"][:7] == month),
                  "costs": sum(p["amount"] for p in purchases if p["buyer"] == m and p["booked"][:7] == month)}
              for m in member_ids}
    result = consolidate(month, totals, sales, purchases, all_matches)
    return {"group_id": group_id, "month": month, "members": members, "names": {m: names.get(m, m) for m in member_ids},
            "matches": matches, "summary": summary, "eliminated": result["eliminated"],
            "differences": result["differences"], "auto_match_p": AUTO_MATCH_P, "caveat": CAVEAT}
