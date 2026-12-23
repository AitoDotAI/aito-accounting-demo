"""The frozen intercompany pre-registration, run as written.

docs/notes/ic-recognition-preregistration.md (FROZEN 23.12.2026). Arms:

- T, the type of an intercompany line: the best of two rules (TA by account,
  TK by keywords) against `_predict true_ic_type`; pooled history, and the
  tenant-isolated variant (one collection per group), descriptive.
- M, matching a purchase to its sale across currencies: the rule RM against
  Aito on a pair table, and the hybrid HM (RM proposes, Aito gates at 0.80).
- Recognition (secondary): rules R1-R3 against `_predict true_ic_type`.

Each on D0 (exact names) and D1 (varied names, illustrative rates). History
is 2024-01..2025-06, the test set 2025-07..2025-12. `--dry-run` builds the
data, splits and rules and counts the rows, with no engine. Loopback engine
only; synthetic rows only.
"""

import json
import math
import os
import re
import sys
import unicodedata
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path
from urllib.parse import urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from data.cross_border_group import GROUPS, TWO_YEARS, _registration, group_members, ledger_lines  # noqa: E402
from src.fx_rates import to_eur  # noqa: E402
from src.ic_currency import compare_in_eur  # noqa: E402

BASE = os.environ.get("AITO_PROBE_URL", "http://127.0.0.1:19851")
SPLIT = "2025-07"
NOT_IC = "not intercompany"
ACT, PROPOSE, HYBRID_GATE = 0.85, 0.50, 0.80
LEGAL_FORMS = {"ab", "aktiebolag", "ag", "gmbh", "sa", "oy", "ltd"}
GROUP_WORDS = ("koncern", "konzern", "intercompany", "group")
KEYWORDS = [("management fee", ("management", "umlage")),
            ("cost recharge", ("vidarefakturering", "weiterbelastung", "licens", "lizenz")),
            ("loan interest", ("ränta", "zins", "interest")),
            ("services", ("engineering", "konstruktion"))]
# Truth columns never sent to the engine (the note's leakage rules).
NEVER_SENT = {"true_ic_reference", "planted", "planted_name", "role"}


# --- data -------------------------------------------------------------------

def build(names: str) -> tuple[list[dict], list[dict], dict]:
    history, test, registers = [], [], {}
    for g in range(GROUPS):
        members = group_members(g)
        registers[f"G{g:02d}"] = [(m["name"], _registration(m["name"], m["country"])) for m in members.values()]
        for line in ledger_lines(group=g, names=names, months=TWO_YEARS):
            (history if line["booked"][:7] < SPLIT else test).append(line)
    return history, test, registers


def is_ic(line: dict) -> bool:
    return line["true_ic_type"] != NOT_IC


# --- rules ------------------------------------------------------------------

def tokens(text: str) -> list[str]:
    folded = "".join(c for c in unicodedata.normalize("NFKD", text.casefold()) if not unicodedata.combining(c))
    return re.findall(r"[a-z0-9]+", folded)


def name_tokens(name: str) -> set[str]:
    return {t for t in tokens(name) if t not in LEGAL_FORMS}


def rule_recognises(line: dict, register: list[tuple[str, str]], level: int) -> bool:
    if line["counterparty_reg"] and line["counterparty_reg"] in {reg for _, reg in register}:
        return True
    own = name_tokens(line["counterparty_name"])
    if any(own == name_tokens(name) for name, _ in register):
        return True
    if level >= 2 and any(own and len(own & name_tokens(n)) / len(own | name_tokens(n)) >= 0.5 for n, _ in register):
        return True
    return level >= 3 and any(t.startswith(GROUP_WORDS) for t in tokens(line["text"]))


def account_rule(history: list[dict]):
    counts = defaultdict(Counter)
    for line in history:
        if is_ic(line):
            counts[(line["entity_id"], line["account_number"])][line["true_ic_type"]] += 1
    return lambda line: (counts[(line["entity_id"], line["account_number"])].most_common(1) or [("unknown",)])[0][0]


def keyword_rule(fallback):
    def rule(line):
        words = tokens(line["text"])
        for kind, stems in KEYWORDS:
            if any(w.startswith(tuple(tokens(" ".join(stems)))) for w in words):
                return kind
        return fallback(line)
    return rule


def eur(line: dict) -> float:
    return to_eur(line["amount_local"], line["currency"], date.fromisoformat(line["booked"]))["eur"]


def band(rel: float, exact_abs: float) -> str:
    return "exact" if exact_abs < 0.005 else "le1" if rel <= 0.01 else "le5" if rel <= 0.05 else "more"


def candidates(purchase: dict, sales_by_group: dict) -> list[dict]:
    booked = date.fromisoformat(purchase["booked"])
    return [s for s in sales_by_group[purchase["group_id"]]
            if s["entity_id"] != purchase["entity_id"] and 0 <= (booked - date.fromisoformat(s["booked"])).days <= 60]


def pair_features(purchase: dict, sale: dict, kind_of) -> dict:
    b_eur, s_eur = eur(purchase), eur(sale)
    diff = abs(s_eur - b_eur)
    if sale["invoice_currency"] == purchase["invoice_currency"]:
        residual = abs(compare_in_eur(sale, purchase)["amount_difference_eur"])
        fx_residual = band(residual / s_eur, residual)
    else:
        fx_residual = "n/a"
    lag = (date.fromisoformat(purchase["booked"]) - date.fromisoformat(sale["booked"])).days
    kinds = kind_of(purchase), kind_of(sale)
    seller_name = group_members(int(sale["group_id"][1:]))[sale["entity_id"]]["name"]
    overlap = len(name_tokens(purchase["counterparty_name"]) & name_tokens(seller_name))
    return {"amount_diff": band(diff / s_eur, diff), "fx_residual": fx_residual,
            "lag": "0-3" if lag <= 3 else "4-10" if lag <= 10 else "11-30" if lag <= 30 else "31+",
            "same_kind": "unknown" if "unknown" in kinds else "yes" if kinds[0] == kinds[1] else "no",
            "name_overlap": str(min(overlap, 2)) + ("+" if overlap >= 2 else ""),
            "reference_quoted": "yes" if sale["invoice_number"] in purchase["text"] else "no"}


def rule_match(purchase: dict, cands: list[dict]) -> dict | None:
    quoted = [s for s in cands if s["invoice_number"] in purchase["text"]]
    if quoted:
        return quoted[0]
    b_eur = eur(purchase)
    close = [s for s in cands if abs(eur(s) - b_eur) / eur(s) <= 0.02]
    gap = lambda s: abs((date.fromisoformat(purchase["booked"]) - date.fromisoformat(s["booked"])).days)  # noqa: E731
    return min(close, key=lambda s: (abs(eur(s) - b_eur), gap(s))) if close else None


# --- statistics -------------------------------------------------------------

def wilson(k: int, n: int) -> list:
    if n == 0:
        return [None, None]
    p, z = k / n, 1.96
    centre, half = (p + z * z / (2 * n)), z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return [round((centre - half) / (1 + z * z / n), 4), round((centre + half) / (1 + z * z / n), 4)]


def mcnemar(aito_right: list[bool], rule_right: list[bool]) -> dict:
    b = sum(a and not r for a, r in zip(aito_right, rule_right))
    c = sum(r and not a for a, r in zip(aito_right, rule_right))
    k, n = min(b, c), b + c
    p = 1.0 if n == 0 else min(1.0, 2 * sum(math.comb(n, i) for i in range(k + 1)) / 2 ** n)
    return {"aito_only_right": b, "rule_only_right": c, "discordant": n, "p": p}


def rate(right: list[bool]) -> dict:
    return {"n": len(right), "rate": round(sum(right) / len(right), 4) if right else None,
            "ci95": wilson(sum(right), len(right))}


def holm(pvalues: dict) -> dict:
    order, adjusted, running = sorted(pvalues, key=pvalues.get), {}, 0.0
    for i, key in enumerate(order):
        running = max(running, min(1.0, (len(order) - i) * pvalues[key]))
        adjusted[key] = running
    return adjusted


def gate(p: float) -> str:
    return "act" if p >= ACT else "propose" if p >= PROPOSE else "person"


# --- the engine -------------------------------------------------------------

LINE_COLUMNS = {"group_id": {"type": "String"}, "entity_id": {"type": "String"},
                "account_number": {"type": "String"},
                "counterparty_name": {"type": "Text"}, "counterparty_reg": {"type": "String", "nullable": True},
                "text": {"type": "Text"}, "invoice_currency": {"type": "String"},
                "true_ic_type": {"type": "String"}}
PAIR_COLUMNS = {**{f: {"type": "String"} for f in ("amount_diff", "fx_residual", "lag", "same_kind",
                                                   "name_overlap", "reference_quoted")},
                "is_match": {"type": "Boolean"}}


def line_row(line: dict) -> dict:
    row = {k: line[k] for k in LINE_COLUMNS}
    row["counterparty_reg"] = line["counterparty_reg"] or None
    assert not NEVER_SENT & row.keys()
    return row


def line_where(line: dict, with_account: bool) -> dict:
    where = {"entity_id": line["entity_id"], "counterparty_name": line["counterparty_name"],
             "text": line["text"], "invoice_currency": line["invoice_currency"]}
    if line["counterparty_reg"]:
        where["counterparty_reg"] = line["counterparty_reg"]
    if with_account:
        where["account_number"] = line["account_number"]
    return where


def load(client, name: str, columns: dict, rows: list[dict]) -> None:
    try:
        client.delete_collection(name)
    except Exception:  # noqa: BLE001 - a missing collection is the normal case here
        pass
    client.create_collection(name, columns)
    client.insert_batch(name, rows)
    client.optimize(name)


def top(client, collection: str, where: dict, field: str) -> list[dict]:
    answer = client.query({"from": collection, "where": where, "predict": field,
                           "select": ["$p", "$value"], "limit": 10})
    unknown = [w for w in answer.get("warnings") or [] if w.get("code") == "where.unknown_field"]
    if unknown:
        raise RuntimeError(f"{collection}: where names a field the engine does not know: {unknown}")
    return answer["hits"]


def p_true(hits: list[dict]) -> float:
    return next((h["$p"] for h in hits if h["$value"] in (True, "true")), 0.0)


# --- one condition ----------------------------------------------------------

def run_condition(names: str, client) -> dict:
    history, test, registers = build(names)
    hist_ic, test_ic = [x for x in history if is_ic(x)], [x for x in test if is_ic(x)]
    out = {"sizes": {"history_lines": len(history), "test_lines": len(test),
                     "history_ic": len(hist_ic), "test_ic": len(test_ic)}}

    # Recognition, secondary: rules R1-R3, and Aito on the whole line table.
    recognition = {}
    for entity in ("CH-SUB", "SE-PARENT"):
        lines = [x for x in test if x["entity_id"] == entity]
        truth = [is_ic(x) for x in lines]
        recognition[entity] = {f"R{level}": [rule_recognises(x, registers[x["group_id"]], level) for x in lines]
                               for level in (1, 2, 3)}
        recognition[entity]["truth"] = truth

    # T rules.
    by_account = account_rule(history)
    by_keyword = keyword_rule(by_account)
    type_rules = {"TA": by_account, "TK": by_keyword}

    # M candidates and the rule.
    sales = defaultdict(list)
    for x in history + test:
        if x["role"] == "seller":
            sales[x["group_id"]].append(x)
    test_purchases = [x for x in test_ic if x["role"] == "buyer"]
    hist_purchases = [x for x in hist_ic if x["role"] == "buyer"]
    test_cands = {x["line_id"]: candidates(x, sales) for x in test_purchases}
    hist_pairs = [{**pair_features(b, s, by_keyword), "is_match": s["true_ic_reference"] == b["true_ic_reference"]}
                  for b in hist_purchases for s in candidates(b, sales)]
    out["sizes"].update({"test_purchases": len(test_purchases), "history_pairs": len(hist_pairs),
                         "candidates_per_test_purchase": round(
                             sum(map(len, test_cands.values())) / len(test_purchases), 2),
                         "true_sale_in_window": sum(any(s["true_ic_reference"] == b["true_ic_reference"]
                                                        for s in test_cands[b["line_id"]]) for b in test_purchases)})
    rm = {b["line_id"]: rule_match(b, test_cands[b["line_id"]]) for b in test_purchases}

    if client is None:
        out["dry_run_rules"] = {
            "recognition": {e: {r: rate([a == t for a, t in zip(v[r], v["truth"])]) for r in ("R1", "R2", "R3")}
                            for e, v in recognition.items()},
            "type": {e: {n: rate([f(x) == x["true_ic_type"] for x in test_ic if x["entity_id"] == e])
                         for n, f in type_rules.items()} for e in ("CH-SUB", "SE-PARENT")},
            "match_rm": rate([rm[b["line_id"]] is not None and rm[b["line_id"]]["true_ic_reference"]
                              == b["true_ic_reference"] for b in test_purchases]),
            "row_counts": {"recognition_lines": len(history), "type_lines": len(hist_ic), "pairs": len(hist_pairs)},
        }
        return out
    return measure(client, names, history, test, hist_ic, test_ic, recognition, type_rules,
                   test_purchases, test_cands, hist_pairs, rm, by_keyword, out)


def measure(client, names, history, test, hist_ic, test_ic, recognition, type_rules,
            test_purchases, test_cands, hist_pairs, rm, kind_of, out) -> dict:
    tag = names[:3]

    # Recognition (secondary): Aito on every history line, accounts excluded.
    load(client, f"rec_{tag}", LINE_COLUMNS, [line_row(x) for x in history])
    rec = {}
    for entity in ("CH-SUB", "SE-PARENT"):
        lines = [x for x in test if x["entity_id"] == entity]
        truth = recognition[entity]["truth"]
        answers = [top(client, f"rec_{tag}", line_where(x, with_account=False), "true_ic_type")[0] for x in lines]
        aito = [a["$value"] != NOT_IC for a in answers]
        best = max(("R1", "R2", "R3"), key=lambda r: sum(a == t for a, t in zip(recognition[entity][r], truth)))
        rec[entity] = {
            "best_rule": best,
            "rules": {r: {"correct": rate([a == t for a, t in zip(recognition[entity][r], truth)]),
                          "ic_recall": rate([a for a, t in zip(recognition[entity][r], truth) if t]),
                          "ic_precision": rate([t for a, t in zip(recognition[entity][r], truth) if a]),
                          "not_ic_precision": rate([not t for a, t in zip(recognition[entity][r], truth) if not a])}
                      for r in ("R1", "R2", "R3")},
            "aito": {"correct": rate([a == t for a, t in zip(aito, truth)]),
                     "ic_recall": rate([a for a, t in zip(aito, truth) if t]),
                     "ic_precision": rate([t for a, t in zip(aito, truth) if a]),
                     "not_ic_precision": rate([not t for a, t in zip(aito, truth) if not a]),
                     "type_among_recognised": rate([ans["$value"] == x["true_ic_type"]
                                                    for ans, x, t in zip(answers, lines, truth) if t
                                                    and ans["$value"] != NOT_IC]),
                     "gate": Counter(gate(a["$p"]) for a in answers),
                     "acted_ic_precision": rate([t for a, ans, t in zip(aito, answers, truth)
                                                 if a and gate(ans["$p"]) == "act"]),
                     "acted_not_ic_precision": rate([not t for a, ans, t in zip(aito, answers, truth)
                                                     if not a and gate(ans["$p"]) == "act"])},
            "mcnemar_vs_best_rule": mcnemar([a == t for a, t in zip(aito, truth)],
                                            [a == t for a, t in zip(recognition[entity][best], truth)]),
            "failures": [{"line": x["line_id"], "truth": x["true_ic_type"], "answer": ans["$value"],
                          "p": round(ans["$p"], 3), "name": x["counterparty_name"], "planted": x["planted"],
                          "planted_name": x.get("planted_name")}
                         for x, ans, t in zip(lines, answers, truth) if (ans["$value"] != NOT_IC) != t],
        }
    client.delete_collection(f"rec_{tag}")
    out["recognition"] = rec

    # T: the type of a true intercompany line, accounts allowed.
    load(client, f"type_{tag}", LINE_COLUMNS, [line_row(x) for x in hist_ic])
    types, primary = {}, {}
    for entity in ("CH-SUB", "SE-PARENT"):
        lines = [x for x in test_ic if x["entity_id"] == entity]
        answers = [top(client, f"type_{tag}", line_where(x, with_account=True), "true_ic_type")[0] for x in lines]
        aito_right = [a["$value"] == x["true_ic_type"] for a, x in zip(answers, lines)]
        rule_right = {n: [f(x) == x["true_ic_type"] for x in lines] for n, f in type_rules.items()}
        best = max(rule_right, key=lambda n: sum(rule_right[n]))
        test_result = mcnemar(aito_right, rule_right[best])
        primary[f"T {entity} {tag}"] = test_result["p"]
        by_process = defaultdict(lambda: [[], []])
        for x, a_ok, r_ok in zip(lines, aito_right, rule_right[best]):
            for process in x["planted"] or ["none"]:
                by_process[process][0].append(a_ok)
                by_process[process][1].append(r_ok)
        types[entity] = {
            "best_rule": best, "rules": {n: rate(v) for n, v in rule_right.items()}, "aito": rate(aito_right),
            "gate": Counter(gate(a["$p"]) for a in answers),
            "acted_precision": rate([ok for a, ok in zip(answers, aito_right) if gate(a["$p"]) == "act"]),
            "mcnemar_vs_best_rule": test_result,
            "by_planted_process": {k: {"aito": rate(v[0]), "rule": rate(v[1])} for k, v in by_process.items()},
            "failures": [{"line": x["line_id"], "truth": x["true_ic_type"], "aito": a["$value"],
                          "p": round(a["$p"], 3), "rule": type_rules[best](x), "planted": x["planted"]}
                         for x, a, ok in zip(lines, answers, aito_right) if not ok],
        }
    client.delete_collection(f"type_{tag}")

    # T, tenant-isolated (descriptive): one collection per group, its own history only.
    isolated = defaultdict(list)
    for g in sorted({x["group_id"] for x in test_ic}):
        load(client, f"type_{tag}_{g.lower()}", LINE_COLUMNS, [line_row(x) for x in hist_ic if x["group_id"] == g])
        for x in test_ic:
            if x["group_id"] == g:
                answer = top(client, f"type_{tag}_{g.lower()}", line_where(x, with_account=True), "true_ic_type")[0]
                isolated[x["entity_id"]].append(answer["$value"] == x["true_ic_type"])
        client.delete_collection(f"type_{tag}_{g.lower()}")
    for entity, right in isolated.items():
        types[entity]["aito_tenant_isolated"] = rate(right)
    out["type"] = types

    # M: matching, pooled over both buyer entities.
    load(client, f"pairs_{tag}", PAIR_COLUMNS, hist_pairs)
    aito_right, aito_top3, rule_right, hybrid, failures = [], [], [], [], []
    for b in test_purchases:
        cands = test_cands[b["line_id"]]
        scores = {s["line_id"]: p_true(top(client, f"pairs_{tag}", pair_features(b, s, kind_of), "is_match"))
                  for s in cands}
        gap = lambda s: abs((date.fromisoformat(b["booked"]) - date.fromisoformat(s["booked"])).days)  # noqa: E731
        ranked = sorted(cands, key=lambda s: (-scores[s["line_id"]], gap(s)))
        true_ref = b["true_ic_reference"]
        aito_right.append(bool(ranked) and ranked[0]["true_ic_reference"] == true_ref)
        aito_top3.append(any(s["true_ic_reference"] == true_ref for s in ranked[:3]))
        proposal = rm[b["line_id"]]
        rule_right.append(proposal is not None and proposal["true_ic_reference"] == true_ref)
        if proposal is not None and scores[proposal["line_id"]] >= HYBRID_GATE:
            hybrid.append(proposal["true_ic_reference"] == true_ref)
        if not aito_right[-1] or not rule_right[-1]:
            failures.append({"purchase": b["line_id"], "planted": b["planted"],
                             "aito": ranked[0]["line_id"] if ranked else None,
                             "aito_p": round(scores[ranked[0]["line_id"]], 3) if ranked else None,
                             "rule": proposal["line_id"] if proposal else None, "truth": true_ref})
    client.delete_collection(f"pairs_{tag}")
    judgement = [i for i, b in enumerate(test_purchases)
                 if ("unreferenced" in b["planted"] and "partial" in b["planted"]) or "type_mismatch" in b["planted"]]
    match_test = mcnemar(aito_right, rule_right)
    primary[f"M pooled {tag}"] = match_test["p"]
    out["match"] = {
        "rule": rate(rule_right), "aito_top1": rate(aito_right), "aito_top3": rate(aito_top3),
        "mcnemar_vs_rule": match_test,
        "hybrid_at_0.80": {"acted": len(hybrid), "auto_rate": round(len(hybrid) / len(test_purchases), 4),
                           "precision": rate(hybrid)},
        "judgement_cases_descriptive": {"n": len(judgement),
                                        "aito": rate([aito_right[i] for i in judgement]),
                                        "rule": rate([rule_right[i] for i in judgement])},
        "failures": failures,
    }
    out["primary_p"] = primary
    return out


def main() -> int:
    dry = "--dry-run" in sys.argv
    client = None
    if not dry:
        if urlparse(BASE).hostname not in ("127.0.0.1", "localhost", "::1"):
            sys.exit(f"refusing a non-loopback engine: {BASE}")
        from src.aito_v2_client import AitoV2Client
        client = AitoV2Client(BASE, api_key="local-auth-disabled")
    results = {cond: run_condition(names, client) for cond, names in (("D0", "exact"), ("D1", "varied"))}
    if not dry:
        primary = {**results["D0"].pop("primary_p"), **results["D1"].pop("primary_p")}
        adjusted = holm(primary)
        results["holm"] = {k: {"p": primary[k], "holm_p": adjusted[k]} for k in primary}
    print(json.dumps(results, indent=1, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
