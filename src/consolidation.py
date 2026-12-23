"""A group's month, consolidated: the members summed, intercompany pairs eliminated (ADR 0036).

A pair is eliminated when both sides are booked in the month, for the
amount they agree on. Anything else is not forced to zero: it is listed as
an elimination difference with its likely reason. "timing" means one side
is booked in another month; "amount" means the two sides differ. That list
is the reconciliation a consolidation team actually does.
"""


def consolidate(month: str, members: dict[str, dict], sales: list[dict], purchases: list[dict],
                matches: list[dict] | None = None) -> dict:
    """`members` maps each member to its month's {revenue, costs}, intercompany lines included.

    A purchase without a shared reference is paired by `matches`
    (src/ic_matching.py): matched automatically, it is eliminated like a
    referenced one; for a person, it is listed with the reason and not
    eliminated.
    """
    decided = {m["purchase_id"]: m for m in (matches or [])}
    resolved, for_a_person = [], []
    for p in purchases:
        if p.get("ic_reference"):
            resolved.append(p)
            continue
        match = decided.get(p.get("purchase_id"))
        if match and match["decision"] == "auto":
            resolved.append({**p, "ic_reference": match["proposed"]})
        elif p["booked"][:7] == month:
            for_a_person.append((p, match))
    unreferenced = {p.get("purchase_id"): p for p in purchases if not p.get("ic_reference")}
    purchases = resolved
    # A seller line that a person has still to pair: its likeliest buyer line
    # is with a person, so it is pending, not missing.
    pending = {m["proposed"]: unreferenced.get(m["purchase_id"]) for m in decided.values()
               if m["decision"] == "person" and m.get("proposed") and m["reason"] != "sale already matched"}
    sold = _by_reference(s for s in sales if s["booked"][:7] == month)
    bought = _by_reference(p for p in purchases if p["booked"][:7] == month)
    all_bought = _by_reference(purchases)
    all_sold = _by_reference(sales)

    eliminated, differences = 0.0, []
    for reference in sorted(set(sold) | set(bought)):
        seller_side, buyer_side = sold.get(reference), bought.get(reference)
        if seller_side and buyer_side:
            agreed = min(seller_side["amount"], buyer_side["amount"])
            eliminated += agreed
            later = [p for p in all_bought[reference]["parts"] if p["booked"][:7] > month]
            if seller_side["amount"] != buyer_side["amount"] and later:
                rest = round(sum(p["amount"] for p in later), 2)
                on = ", ".join(p["booked"] for p in later)
                # Timing only when the late parts explain the whole gap; any
                # residual is a real mismatch and must not hide behind "timing".
                residual = round(seller_side["amount"] - buyer_side["amount"] - rest, 2)
                if abs(residual) < 0.005:
                    differences.append(_difference(seller_side, seller_side["amount"], buyer_side["amount"],
                                                   "timing", f"the buyer booked the rest, {rest:.2f}, on {on}, "
                                                             f"after the month end"))
                else:
                    differences.append(_difference(seller_side, seller_side["amount"], buyer_side["amount"],
                                                   "amount", f"{rest:.2f} booked after the month end, on {on}; "
                                                             f"{residual:.2f} still unexplained"))
            elif seller_side["amount"] != buyer_side["amount"]:
                differences.append(_difference(seller_side, seller_side["amount"], buyer_side["amount"],
                                               "amount", "the two sides booked different amounts"))
        elif seller_side and reference not in all_bought and pending.get(reference):
            waiting = pending[reference]
            differences.append(_difference(
                seller_side, seller_side["amount"], None, "pending a person's match",
                f"the buyer's line {waiting['purchase_id']}, booked {waiting['booked']} without a shared "
                f"reference, is with a person"))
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

    for p, match in for_a_person:
        if match and match.get("proposed"):
            how = "matches" if match["reason"] == "clean" else f"differs by {match['reason']}"
            detail = (f"no shared reference; the likeliest seller line {match['proposed']} {how} "
                      f"(p {match['p']:.2f})")
        else:
            detail = "no shared reference; " + (match["reason"] if match else "not yet scored")
        differences.append({"ic_reference": None, "purchase_id": p.get("purchase_id"), "seller": None,
                            "buyer": p["buyer"], "seller_amount": None, "buyer_amount": p["amount"],
                            "reason": "needs a person", "detail": detail})

    eliminated = round(eliminated, 2)
    return {
        "month": month,
        "revenue": round(sum(m["revenue"] for m in members.values()) - eliminated, 2),
        "costs": round(sum(m["costs"] for m in members.values()) - eliminated, 2),
        "eliminated": eliminated,
        "differences": differences,
    }


def _by_reference(lines) -> dict[str, dict]:
    """One line per reference, its amount the sum of the lines booked on it.

    Several lines on one reference are parts of one invoice, such as a lot
    the buyer books per delivery, so together they are what is eliminated.
    The first line, by booking date, stands for the rest; `parts` keeps them all.
    """
    parts: dict[str, list[dict]] = {}
    for line in sorted(lines, key=lambda line: line["booked"]):
        parts.setdefault(line["ic_reference"], []).append(line)
    return {reference: {**group[0], "amount": round(sum(line["amount"] for line in group), 2), "parts": group}
            for reference, group in parts.items()}


def _difference(line: dict, seller_amount, buyer_amount, reason: str, detail: str) -> dict:
    return {"ic_reference": line["ic_reference"], "seller": line["seller"], "buyer": line["buyer"],
            "seller_amount": seller_amount, "buyer_amount": buyer_amount,
            "reason": reason, "detail": detail}
