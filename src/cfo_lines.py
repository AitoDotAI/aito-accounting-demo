"""The lines behind a driver of the month's spend, and what is at stake in them
(ADR 0033, steps 4-5).

Each line is checked with the anomaly service's inverse prediction, so a
flagged line carries the `$why` of the account Aito expected. A line a
person has corrected keeps its flag but loses the `$why`: the explanation
was for the value before the correction.
"""

from collections import defaultdict
from typing import Callable

from src.spend_report import CAPEX_ACCOUNT, month_of

# Each checked line costs Aito round trips, so the page checks the largest
# lines of a driver and says how many it checked.
LINES_CHECKED = 25


def lines_behind(invoices: list[dict], month: str, field: str, key: str) -> list[dict]:
    """The driver's operating-spend invoices in `month`, largest first.

    Capex is skipped before the field is read: a capex line has no account
    group (src/cfo_report.booked), and it is not spend under any driver.
    """
    lines = [inv for inv in invoices
             if inv["gl_code"] != CAPEX_ACCOUNT and month_of(inv) == month and inv[field] == key]
    return sorted(lines, key=lambda inv: -float(inv["amount"]))


def likely_duplicates(lines: list[dict]) -> list[dict]:
    """Invoices from one vendor for the same amount in the same month.

    `extra` is the euros beyond the first copy: what is at stake if they
    are paid twice.
    """
    groups: dict[tuple, list[dict]] = defaultdict(list)
    for inv in lines:
        groups[(inv["vendor"], round(float(inv["amount"]), 2))].append(inv)
    out = []
    for (vendor, amount), copies in groups.items():
        if len(copies) < 2:
            continue
        out.append({"vendor": vendor, "amount": amount,
                    "invoice_ids": sorted(c["invoice_id"] for c in copies),
                    "extra": round(amount * (len(copies) - 1), 2)})
    return sorted(out, key=lambda d: -d["extra"])


def check_lines(lines: list[dict], overridden: set[str], scan: Callable[[dict], dict | None],
                limit: int = LINES_CHECKED) -> list[dict]:
    """Run `scan` (the anomaly check) on the largest `limit` lines."""
    return apply_overrides([{"line": inv, "flag": scan(inv), "overridden": False}
                            for inv in lines[:limit]], overridden)


def apply_overrides(checked: list[dict], overridden: set[str]) -> list[dict]:
    """Mark corrected lines and take the $why off their flags.

    Kept apart from the scan so the scan can be cached and this cannot: a
    correction made a minute ago must already hide the explanation.
    """
    out = []
    for item in checked:
        is_overridden = item["line"]["invoice_id"] in overridden
        flag = item["flag"]
        if flag is not None and is_overridden:
            flag = {**flag, "why": [], "why_value": None, "why_p": None}
        out.append({**item, "flag": flag, "overridden": is_overridden})
    return out


def at_stake(checked: list[dict], duplicates: list[dict]) -> dict:
    """Euros in lines worth a look: flagged lines and duplicate copies, each line once.

    A line a person has corrected is left out: someone already looked.
    """
    corrected = {item["line"]["invoice_id"] for item in checked if item["overridden"]}
    amounts: dict[str, float] = {}
    for item in checked:
        if item["flag"] is not None and not item["overridden"]:
            amounts[item["line"]["invoice_id"]] = float(item["line"]["amount"])
    for duplicate in duplicates:
        # The first copy is the real invoice; the rest are what could be paid twice.
        for invoice_id in duplicate["invoice_ids"][1:]:
            if invoice_id not in corrected:
                amounts[invoice_id] = duplicate["amount"]
    return {"euros": round(sum(amounts.values()), 2), "invoice_ids": sorted(amounts)}


def overridden_invoice_ids(client, customer_id: str, limit: int = 10000) -> set[str]:
    """Invoices a person has corrected in this tenant.

    Raises when the list is cut short: a missing override would put a `$why`
    on a corrected line, so a partial list is not an answer.
    """
    result = client.search("overrides", {"customer_id": customer_id}, limit=limit)
    hits = result.get("hits", [])
    if "total" not in result:
        raise RuntimeError(f"overrides for {customer_id}: the answer has no total, "
                           "so a cut-short list cannot be told from a complete one")
    total = result["total"]
    if total > len(hits):
        raise RuntimeError(f"overrides for {customer_id}: {total} exist, "
                           f"{len(hits)} returned at limit={limit}")
    return {hit["invoice_id"] for hit in hits}
