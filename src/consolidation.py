"""A group's month, consolidated: the members summed, intercompany pairs eliminated (ADR 0036).

A pair is eliminated when both sides are booked in the month, for the
amount they agree on. Anything else is not forced to zero: it is listed as
an elimination difference with its likely reason. "timing" means one side
is booked in another month; "amount" means the two sides differ. That list
is the reconciliation a consolidation team actually does.
"""


def consolidate(month: str, members: dict[str, dict], sales: list[dict], purchases: list[dict]) -> dict:
    """`members` maps each member to its month's {revenue, costs}, intercompany lines included."""
    sold = {s["ic_reference"]: s for s in sales if s["booked"][:7] == month}
    bought = {p["ic_reference"]: p for p in purchases if p["booked"][:7] == month}
    all_bought = {p["ic_reference"]: p for p in purchases}
    all_sold = {s["ic_reference"]: s for s in sales}

    eliminated, differences = 0.0, []
    for reference in sorted(set(sold) | set(bought)):
        seller_side, buyer_side = sold.get(reference), bought.get(reference)
        if seller_side and buyer_side:
            agreed = min(seller_side["amount"], buyer_side["amount"])
            eliminated += agreed
            if seller_side["amount"] != buyer_side["amount"]:
                differences.append(_difference(seller_side, seller_side["amount"], buyer_side["amount"],
                                               "amount", "the two sides booked different amounts"))
        elif seller_side:
            other = all_bought.get(reference)
            detail = (f"the buyer booked it on {other['booked']}, after the month end" if other
                      else "the buyer has not booked it")
            differences.append(_difference(seller_side, seller_side["amount"], None, "timing", detail))
        else:
            other = all_sold.get(reference)
            detail = (f"the seller booked it on {other['booked']}, in another month" if other
                      else "the seller has no matching sale")
            differences.append(_difference(buyer_side, None, buyer_side["amount"], "timing", detail))

    eliminated = round(eliminated, 2)
    return {
        "month": month,
        "revenue": round(sum(m["revenue"] for m in members.values()) - eliminated, 2),
        "costs": round(sum(m["costs"] for m in members.values()) - eliminated, 2),
        "eliminated": eliminated,
        "differences": differences,
    }


def _difference(line: dict, seller_amount, buyer_amount, reason: str, detail: str) -> dict:
    return {"ic_reference": line["ic_reference"], "seller": line["seller"], "buyer": line["buyer"],
            "seller_amount": seller_amount, "buyer_amount": buyer_amount,
            "reason": reason, "detail": detail}
