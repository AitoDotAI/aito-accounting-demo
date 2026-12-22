"""Pair intercompany purchases that carry no shared reference with the seller's line (ADR 0036).

The pre-registered hybrid (docs/notes/ic-matching-result-2.md, run
51055988598): a rule proposes the seller's line; Aito scores the pair from
pair features with `_predict is_match` on the labelled `ic_pairs` table; at
AUTO_MATCH_P or above the pair is matched automatically, otherwise a person
decides, told why. On synthetic data this auto-matched 91% of purchases with
no errors; every pair the rule got wrong scored about 0.02.

The `_predict is_match` query on a pairs table is verified on the v2 API
only, so the caller needs a v2 client.
"""

import re
import unicodedata
from datetime import date, timedelta

# The gate, as pre-registered and measured (result 2: 198/198 correct above it).
AUTO_MATCH_P = 0.80
WINDOW_DAYS = 60
# The clerk's kind, from the text: stems, first match wins (pre-registration 2).
KIND_KEYWORDS = [
    ("fee", ("konserni", "kons", "mgmt", "fee", "management")),
    ("goods", ("tavara", "goods", "til", "order")),
    ("IT-lisenssit", ("lis", "licences", "licence", "microsoft", "365")),
    ("IT-tuki", ("tuki", "support")),
    ("Toimitilat", ("toimitila", "office", "rent")),
    ("Vakuutukset", ("vak", "vakuutukset", "insurance")),
]


def tokens(text: str) -> set[str]:
    text = unicodedata.normalize("NFKD", text.lower())
    text = "".join(c for c in text if not unicodedata.combining(c))
    return set(re.sub(r"[^a-z0-9]+", " ", text).split())


def buyer_kind(text: str) -> str:
    words = tokens(text)
    return next((kind for kind, stems in KIND_KEYWORDS
                 if any(w.startswith(s) for w in words for s in stems)), "unknown")


def pair_features(purchase: dict, sale: dict, names: dict[str, str]) -> dict:
    gap = abs(sale["amount"] - purchase["amount"])
    amount_diff = ("exact" if gap < 0.005 else "le1" if gap <= 0.01 * sale["amount"]
                   else "le5" if gap <= 0.05 * sale["amount"] else "more")
    days = (date.fromisoformat(purchase["booked"]) - date.fromisoformat(sale["booked"])).days
    lag = "0-3" if days <= 3 else "4-10" if days <= 10 else "11-30" if days <= 30 else "31+"
    kind = buyer_kind(purchase["description"])
    same_kind = "unknown" if kind == "unknown" else ("yes" if kind == sale["kind"] else "no")
    shared = len(tokens(purchase["description"]) & tokens(names.get(sale["seller"], "")))
    return {"amount_diff": amount_diff, "lag": lag, "same_kind": same_kind,
            "name_overlap": "2+" if shared >= 2 else str(shared)}


def rule_ranking(purchase: dict, candidates: list[dict], names: dict[str, str]) -> list[dict]:
    """The pre-registered rule: amount, date and shared words; ties by the closest date."""
    booked = date.fromisoformat(purchase["booked"])
    previous = (booked.replace(day=1) - timedelta(days=1)).isoformat()[:7]
    words = tokens(purchase["description"])
    scored = []
    for s in candidates:
        score = 0.0
        gap = abs(s["amount"] - purchase["amount"])
        score += 3 if gap < 0.005 else 2 if gap <= 0.02 * s["amount"] else 1 if gap <= 0.10 * s["amount"] else 0
        score += 1 if s["booked"][:7] in (purchase["booked"][:7], previous) else 0
        theirs = tokens(s["description"] + " " + names.get(s["seller"], ""))
        shared = sum(1 for w in words if w in theirs or (w.isdigit() and len(w) >= 3
                                                          and any(t.startswith(w) for t in theirs)))
        score += min(3.0, 0.5 * shared)
        days = abs((booked - date.fromisoformat(s["booked"])).days)
        scored.append((-score, days, s["ic_reference"], s))
    return [s for *_, s in sorted(scored, key=lambda t: t[:3])]


def _reason(purchase: dict, sale: dict) -> str:
    parts = []
    if abs(sale["amount"] - purchase["amount"]) >= 0.005:
        parts.append("amount")
    if sale["booked"][:7] != purchase["booked"][:7]:
        parts.append("timing")
    return " and ".join(parts) or "clean"


def match_unreferenced(client, purchases: list[dict], open_sales: list[dict], names: dict[str, str]) -> list[dict]:
    """The rule's proposal for each purchase, Aito's score for it, and the decision.

    One sale pairs with one purchase. Pass every unreferenced purchase, not
    one month's: a sale matched in February must not be offered again in
    March. Pairs are assigned greedily, the highest score first and ties by
    the closest date; a purchase whose sale is already taken goes to a
    person ("sale already matched"), a split lot's second half included.
    """
    proposals = _propose(client, purchases, open_sales, names)
    claimed: set[str] = set()
    for row in sorted((r for r in proposals if r["proposed"]),
                      key=lambda r: (-r["p"], r["_gap"], r["booked"], r["purchase_id"])):
        if row["proposed"] in claimed:
            row.update(decision="person", reason="sale already matched")
        elif row["decision"] == "auto":
            claimed.add(row["proposed"])
    for row in proposals:
        row.pop("_gap", None)
    return proposals


def _propose(client, purchases: list[dict], open_sales: list[dict], names: dict[str, str]) -> list[dict]:
    scores: dict[tuple, float] = {}
    out = []
    for p in purchases:
        booked = date.fromisoformat(p["booked"])
        candidates = [s for s in open_sales if s["buyer"] == p["buyer"]
                      and booked - timedelta(days=WINDOW_DAYS) <= date.fromisoformat(s["booked"]) <= booked]
        row = {k: p[k] for k in ("purchase_id", "buyer", "amount", "booked", "description")}
        if not candidates:
            out.append({**row, "proposed": None, "p": None, "decision": "person",
                        "reason": f"no open intercompany sale to this buyer in the last {WINDOW_DAYS} days"})
            continue
        proposed = rule_ranking(p, candidates, names)[0]
        features = pair_features(p, proposed, names)
        key = tuple(sorted(features.items()))
        if key not in scores:
            body = client.query({"from": "ic_pairs", "where": features, "predict": "is_match",
                                 "select": ["$p", "$value"]})
            scores[key] = next((h["$p"] for h in body.get("hits", []) if h.get("$value") is True), 0.0)
        p_match = scores[key]
        out.append({**row, "proposed": proposed["ic_reference"], "p": round(p_match, 4),
                    "decision": "auto" if p_match >= AUTO_MATCH_P else "person",
                    "reason": _reason(p, proposed),
                    "_gap": abs((booked - date.fromisoformat(proposed["booked"])).days)})
    return out
