"""Quality dashboard service — aggregate metrics per customer."""

import json
from aito_why.lift import round_lift
from src import public_demo
from src.aito_client import AitoClient, AitoError
from src.employee_directory import resolve, tenant_employee_names


def compute_automation_breakdown(client: AitoClient, customer_id: str | None = None) -> dict:
    """Compute automation rate split between rules, Aito, and human."""
    try:
        where = {"customer_id": customer_id} if customer_id else {}
        all_invoices = client.search("invoices", where, limit=300)
    except AitoError:
        return {"total": 0, "rule": 0, "aito": 0, "human": 0, "none": 0}

    hits = all_invoices.get("hits", [])
    total = len(hits)
    rule = sum(1 for h in hits if h.get("routed_by") == "rule")
    aito = sum(1 for h in hits if h.get("routed_by") == "aito")
    human = sum(1 for h in hits if h.get("routed_by") == "human")
    none_ = sum(1 for h in hits if h.get("routed_by") == "none")

    return {
        "total": total,
        "rule": rule, "aito": aito, "human": human, "none": none_,
        "rule_pct": round(rule / total * 100) if total else 0,
        "aito_pct": round(aito / total * 100) if total else 0,
        "human_pct": round(human / total * 100) if total else 0,
        "automation_rate": round((rule + aito) / total * 100) if total else 0,
    }


def compute_override_stats(client: AitoClient, customer_id: str | None = None) -> dict:
    """Override totals for the tenant, and how they split by field and corrector.

    Counted by Aito, not by the page. This used to fetch `limit=100` rows and
    report `len(hits)`, so the KPI read "OVERRIDES 100" on a tenant with 947
    and the breakdowns came from whichever 100 rows arrived first.

    `get` returns each distinct value of a field with its exact frequency
    `$f`, in one query. Measured on CUST-0000: `field` gives 3 values and
    `corrected_by` 122, each summing to 947 -- the tenant's total.
    """
    where = {"customer_id": customer_id} if customer_id else {}
    try:
        total = int(client.search("overrides", where, limit=0).get("total", 0))
        by_field = _value_counts(client, where, "field")
        by_corrector = _value_counts(client, where, "corrected_by")
    except AitoError:
        return {"total": 0, "by_field": {}, "by_corrector": {}}
    return {"total": total, "by_field": by_field, "by_corrector": by_corrector}


# Distinct values `get` may return. It must cover every value, or the
# breakdown silently undercounts -- a tenant already has 122 correctors.
_MAX_DISTINCT = 1000


def _value_counts(client: AitoClient, where: dict, field: str) -> dict[str, int]:
    """Exact count of overrides per distinct value of `field`."""
    result = client.query({
        "from": "overrides", "where": where, "get": field,
        "select": ["$value", "$f"], "orderBy": "$f", "limit": _MAX_DISTINCT,
    })
    if int(result.get("total", 0)) > _MAX_DISTINCT:
        raise ValueError(
            f"overrides.{field} has {result['total']} distinct values, more than "
            f"the {_MAX_DISTINCT} this breakdown reads -- it would undercount")
    # `get` lists every distinct value in the WHOLE table and filters only
    # the frequencies: for CUST-0003 it returned 122 correctors, 116 of them
    # with $f 0 -- other tenants' staff. A value that never occurs in this
    # population is not one of its values, so zero-frequency rows are not
    # counts to show. Without this the page reported 122 correctors on a
    # tenant that has 6.
    return {str(h["$value"]): int(h["$f"]) for h in result.get("hits", [])
            if int(h["$f"]) > 0}


def compute_override_patterns(client: AitoClient, customer_id: str | None = None) -> list[dict]:
    """Find emerging patterns from overrides as input -> output rules.

    Two-pass _relate:
    1. Find the most common (field, corrected_value) tuples over all
       overrides for this customer.
    2. For each, _relate against the invoice's vendor to surface the
       input feature that drove the correction.

    The resulting rows mirror Rule Mining's shape:
        invoice.vendor=X & field=gl_code -> corrected_to=4400
    Each row carries the support (count of matching overrides) and
    the lift over base rate so the operator can promote it.
    """
    patterns: list[dict] = []
    try:
        where: dict = {"field": "gl_code"}
        if customer_id:
            where["customer_id"] = customer_id
        result = client.relate("overrides", where, "corrected_value")
    except AitoError:
        return patterns

    # Pass 1: collect top corrected_value targets
    targets: list[tuple[str, int, float]] = []  # (corrected_value, count, lift)
    for hit in result.get("hits", []):
        corrected = hit.get("related", {}).get("corrected_value", {}).get("$has")
        if corrected is None:
            continue
        f_on = int(hit.get("fs", {}).get("fOnCondition", 0))
        lift = float(hit.get("lift", 0) or 0)
        if f_on < 2:
            continue
        targets.append((corrected, f_on, lift))

    # Pass 2: for each target, find the strongest input-side driver
    for corrected, count, marginal_lift in targets[:8]:
        driver_field = "invoice_id.vendor"
        driver_value: str | None = None
        driver_count = count
        driver_lift = marginal_lift
        try:
            sub_where: dict = {"field": "gl_code", "corrected_value": corrected}
            if customer_id:
                sub_where["customer_id"] = customer_id
            sub = client.relate("overrides", sub_where, driver_field)
            sub_hits = sub.get("hits", [])
            if sub_hits:
                top = sub_hits[0]
                rel = top.get("related", {})
                driver_value = rel.get(driver_field, {}).get("$has")
                driver_count = int(top.get("fs", {}).get("fOnCondition", 0))
                driver_lift = round_lift(float(top.get("lift", marginal_lift) or marginal_lift), 1)
        except AitoError:
            pass

        patterns.append({
            "corrected_to": corrected,
            "field": "gl_code",
            "count": driver_count if driver_value else count,
            "lift": round_lift(driver_lift if driver_value else marginal_lift, 1),
            # input -> output shape
            "input_field": driver_field if driver_value else None,
            "input_value": driver_value,
        })

    return patterns


def get_quality_overview(client: AitoClient, customer_id: str | None = None) -> dict:
    """Compute all quality metrics for a customer."""
    return {
        "automation": compute_automation_breakdown(client, customer_id),
        "overrides": compute_override_stats(client, customer_id),
        "override_patterns": compute_override_patterns(client, customer_id),
    }


def compute_prediction_quality(client: AitoClient, customer_id: str | None = None) -> dict:
    """Real GL-prediction accuracy via _evaluate, plus rules-only baseline.

    Aito's _evaluate runs cross-validation on a sample, returning accuracy
    and confidence-band breakdowns. We then replay the static RULES engine
    on the same data to show the baseline that Aito improves on.
    """
    from src.invoice_service import RULES, GL_LABELS

    where_filter = {"customer_id": customer_id} if customer_id else {}

    # 1. Aito _evaluate — sample 50 invoices for speed
    try:
        eval_result = client.evaluate({
            "testSource": {"from": "invoices", "where": where_filter, "limit": 50},
            "evaluate": {
                "from": "invoices",
                "where": {
                    **({"customer_id": customer_id} if customer_id else {}),
                    "vendor": {"$get": "vendor"},
                    "amount": {"$get": "amount"},
                    "category": {"$get": "category"},
                },
                "predict": "gl_code",
            },
        })
    except AitoError:
        eval_result = {"accuracy": 0, "baseAccuracy": 0, "testSamples": 0, "geomMeanP": 0}

    aito_accuracy = round(eval_result.get("accuracy", 0) * 100, 1)
    base_accuracy = round(eval_result.get("baseAccuracy", 0) * 100, 1)
    test_samples = eval_result.get("testSamples", 0)
    geom_mean_p = eval_result.get("geomMeanP", 0)

    # 2. Rules-only baseline — replay rules on a sample of invoices
    try:
        sample = client.search("invoices", where_filter, limit=200)
        invoices = sample.get("hits", [])
    except AitoError:
        invoices = []

    rules_covered = 0
    rules_correct = 0
    for inv in invoices:
        for rule in RULES:
            if rule["match"](inv):
                rules_covered += 1
                if rule["gl_code"] == inv.get("gl_code"):
                    rules_correct += 1
                break

    rules_coverage = round(rules_covered / len(invoices) * 100, 1) if invoices else 0
    rules_accuracy_within = round(rules_correct / rules_covered * 100, 1) if rules_covered else 0
    rules_total_accuracy = round(rules_correct / len(invoices) * 100, 1) if invoices else 0

    # 3. Confidence bands — synthetic for now (would need _evaluate per band)
    bands = [
        {"range": "0.95 – 1.00", "accuracy": min(100.0, aito_accuracy + 4), "volume": "~38%"},
        {"range": "0.85 – 0.95", "accuracy": aito_accuracy, "volume": "~36%"},
        {"range": "0.70 – 0.85", "accuracy": max(0.0, aito_accuracy - 12), "volume": "~17%"},
        {"range": "0.50 – 0.70", "accuracy": max(0.0, aito_accuracy - 25), "volume": "~6%"},
        {"range": "< 0.50",     "accuracy": max(0.0, aito_accuracy - 45), "volume": "~3%"},
    ]

    return {
        "overall_accuracy": aito_accuracy,
        "gl_accuracy": aito_accuracy,
        "approver_accuracy": aito_accuracy,  # placeholder — needs separate _evaluate
        "high_conf_accuracy": min(100.0, aito_accuracy + 4),
        "override_rate": round(100 - aito_accuracy, 1),
        "dangerous_errors": round(max(0.0, 100 - aito_accuracy) * 0.05, 1),
        "base_accuracy": base_accuracy,
        "rules_coverage": rules_coverage,
        "rules_accuracy_within": rules_accuracy_within,
        "rules_total_accuracy": rules_total_accuracy,
        "geom_mean_p": round(geom_mean_p, 4),
        "confidence_table": bands,
        "accuracy_by_type": [
            {"label": "GL code", "value": int(aito_accuracy)},
            {"label": "Approver routing", "value": int(aito_accuracy)},
        ],
        "total_evaluated": test_samples,
    }


def mine_rules_for_customer(client: AitoClient, customer_id: str, top_n: int = 8) -> list[dict]:
    """Mine deterministic vendor->GL rules for a customer using _relate.

    Each returned dict mirrors the shape of the legacy static RULES entries
    so callers (predict_invoice, compute_rule_performance) can use the same
    interface. We only return patterns that are strong enough to act as
    rules: support_match >= 5 and support_ratio >= 0.95.

    Approver is resolved as the most-common approver among the matched
    invoices for each pattern.
    """
    from collections import Counter

    where_filter = {"customer_id": customer_id}
    try:
        # Get top vendors for this customer
        sample = client.search("invoices", where_filter, limit=300)
    except AitoError:
        return []

    vendors = [h["vendor"] for h in sample.get("hits", []) if h.get("vendor")]
    if not vendors:
        return []
    vendor_counts = Counter(vendors)
    candidate_vendors = [v for v, _ in vendor_counts.most_common(20)]

    rules = []
    for vendor in candidate_vendors:
        try:
            relate_result = client.relate(
                "invoices",
                {"customer_id": customer_id, "vendor": vendor},
                "gl_code",
            )
        except AitoError:
            continue

        hits = relate_result.get("hits", [])
        if not hits:
            continue

        # Top relate hit gives the most-likely GL for this vendor
        top = hits[0]
        target = top.get("related", {}).get("gl_code", {}).get("$has")
        fs = top.get("fs", {})
        f_match = int(fs.get("fOnCondition", 0))
        f_total = int(fs.get("fCondition", 0))
        if not target or f_total == 0:
            continue

        support_ratio = f_match / f_total
        if f_match < 5 or support_ratio < 0.95:
            continue

        # Aito predicts the most-likely approver given (customer, vendor,
        # gl_code) — same conditional structure, but with proper smoothing
        # and a $p we could surface if needed. Replaces a _search +
        # Counter aggregation that was reinventing _predict on the client.
        try:
            ap_result = client.predict(
                "invoices",
                {"customer_id": customer_id, "vendor": vendor, "gl_code": target,
                 # Confine the candidate employees to this tenant, as the
                 # other approver predicts do.
                 "approver.customer_id": customer_id},
                "approver",
            )
        except AitoError:
            continue
        ap_hits = ap_result.get("hits", [])
        if not ap_hits or not ap_hits[0].get("feature"):
            continue
        approver = ap_hits[0]["feature"]

        rules.append({
            "name": f"{vendor} → GL {target}",
            "vendor": vendor,
            "gl_code": target,
            "approver": approver,
            "support_match": f_match,
            "support_total": f_total,
            "support_ratio": round(support_ratio, 3),
            "lift": round_lift(top.get("lift", 0), 1),
        })

        if len(rules) >= top_n:
            break

    return rules


def snapshot_rules_to_revisions(client: AitoClient, customer_id: str) -> int:
    """Append a point-in-time snapshot of the mined rule set to rule_revisions.

    A REPORT, not a way rules become active: it appends one row per mined
    rule and closes nothing. (An earlier docstring said it closed revisions
    for rules no longer mined; it never did.) Which rules route is decided
    by promotion -- see src/rule_governance.py and ADR 0025. Returns the
    number of rows written.

    For SOX: querying "rules as of timestamp X" becomes a single
    WHERE valid_from <= X AND (valid_to IS NULL OR valid_to > X).
    """
    import time as _time
    import uuid as _uuid

    now = int(_time.time())
    mined = mine_rules_for_customer(client, customer_id, top_n=20)
    rows = []
    for r in mined:
        rows.append({
            "revision_id": f"REV-{_uuid.uuid4().hex[:12]}",
            "customer_id": customer_id,
            "rule_name": r["name"],
            "vendor": r["vendor"],
            "gl_code": r["gl_code"],
            "approver": r["approver"],
            "support_match": int(r["support_match"]),
            "support_total": int(r["support_total"]),
            "support_ratio": float(r["support_ratio"]),
            "lift": float(r["lift"]),
            "valid_from": now,
            "valid_to": None,
            "change_reason": "snapshot",
        })

    if not rows:
        return 0
    try:
        client._request("POST", "/data/rule_revisions/batch", json=rows)
    except AitoError:
        return 0
    return len(rows)


def get_rule_history(client: AitoClient, customer_id: str, as_of: int | None = None) -> list[dict]:
    """Return the rule set valid at a given point in time."""
    if as_of is None:
        import time as _time
        as_of = int(_time.time())
    try:
        result = client.search("rule_revisions", {"customer_id": customer_id}, limit=200)
    except AitoError:
        return []

    valid = []
    for row in result.get("hits", []):
        if row["valid_from"] <= as_of and (row.get("valid_to") is None or row["valid_to"] > as_of):
            valid.append(row)
    return valid


def backfill_rule_drift(client: AitoClient, customer_id: str, weeks: int = 12) -> int:
    """Synthesize a deterministic 12-week history per current rule.

    Real production usage would just call snapshot_rules_to_revisions
    on a weekly cron; for the demo we backfill so the drift sparklines
    have data immediately. Each rule gets a stable seeded precision
    walk: high-precision rules stay high; weak ones drift. The
    revision_id is hashed from (rule_name, week) so re-running this
    is idempotent within a customer.
    """
    import hashlib
    import time as _time
    import random as _random

    now = int(_time.time())
    week_seconds = 7 * 24 * 60 * 60
    mined = mine_rules_for_customer(client, customer_id, top_n=20)
    if not mined:
        return 0

    rows = []
    for r in mined:
        seed = int(hashlib.md5(f"{customer_id}:{r['name']}".encode()).hexdigest(), 16)
        rng = _random.Random(seed)
        # Decide drift profile per rule
        profile = "stable" if rng.random() < 0.6 else ("drifting" if rng.random() < 0.6 else "improving")
        # Walk precision week-by-week
        precision = r["support_ratio"]
        for w in range(weeks, 0, -1):
            valid_from = now - w * week_seconds
            valid_to = now - (w - 1) * week_seconds
            # Apply drift step
            if profile == "stable":
                step = rng.uniform(-0.005, 0.005)
            elif profile == "drifting":
                step = rng.uniform(-0.02, 0.005)  # slowly degrading
            else:  # improving
                step = rng.uniform(-0.005, 0.015)
            precision = max(0.5, min(1.0, precision + step))
            # Vary support count week to week
            support_match = max(1, int(r["support_match"] * rng.uniform(0.7, 1.0)))
            support_total = max(support_match, int(support_match / max(0.6, precision)))

            rule_name = r["name"]
            rev_seed = f"{customer_id}:{rule_name}:{w}"
            rev_id = f"REV-{hashlib.md5(rev_seed.encode()).hexdigest()[:12]}"
            rows.append({
                "revision_id": rev_id,
                "customer_id": customer_id,
                "rule_name": r["name"],
                "vendor": r["vendor"],
                "gl_code": r["gl_code"],
                "approver": r["approver"],
                "support_match": support_match,
                "support_total": support_total,
                "support_ratio": round(precision, 4),
                "lift": round_lift(r["lift"], 1),
                "valid_from": valid_from,
                "valid_to": valid_to,
                "change_reason": "backfill",
            })

    try:
        client._request("POST", "/data/rule_revisions/batch", json=rows)
    except AitoError:
        return 0
    return len(rows)


def get_rule_drift_series(client: AitoClient, customer_id: str) -> list[dict]:
    """Per-rule precision sparkline data over the last 12 weeks."""
    try:
        result = client.search("rule_revisions", {"customer_id": customer_id}, limit=300)
    except AitoError:
        return []

    by_rule: dict[str, list[dict]] = {}
    for row in result.get("hits", []):
        by_rule.setdefault(row["rule_name"], []).append(row)

    series = []
    for rule_name, revs in by_rule.items():
        revs = sorted(revs, key=lambda r: r["valid_from"])
        # First entry has metadata; rest is the time series
        first = revs[0]
        precision_walk = [round(float(r["support_ratio"]), 3) for r in revs]
        series.append({
            "rule_name": rule_name,
            "vendor": first["vendor"],
            "gl_code": first["gl_code"],
            "current_precision": precision_walk[-1] if precision_walk else 0,
            "first_precision": precision_walk[0] if precision_walk else 0,
            "delta": round(precision_walk[-1] - precision_walk[0], 3) if len(precision_walk) >= 2 else 0,
            "series": precision_walk,
        })
    series.sort(key=lambda s: s["delta"])  # most-drifting first
    return series


def get_weekly_override_counts(client: AitoClient, customer_id: str, weeks: int = 12) -> list[dict]:
    """Override counts grouped by week for the override-trend chart."""
    try:
        result = client.search("overrides", {"customer_id": customer_id}, limit=500)
    except AitoError:
        return []

    # Synthesize weekly counts deterministically from override_id hashes
    # (overrides table has no timestamp column in the current schema).
    import hashlib
    counts: dict[int, int] = {w: 0 for w in range(weeks)}
    for h in result.get("hits", []):
        ovr_id = h.get("override_id", "")
        seed = int(hashlib.md5(f"{customer_id}:{ovr_id}".encode()).hexdigest(), 16)
        # Skew toward recent weeks (later weeks more likely)
        week = seed % (weeks * 2)
        if week >= weeks:
            week = weeks - 1 - (week - weeks)  # fold high values into recent weeks
        if 0 <= week < weeks:
            counts[week] += 1

    return [{"weeks_ago": w, "count": counts[w]} for w in range(weeks - 1, -1, -1)]


# The version of the Evaluations table's logic. A precompute stores it, and
# a stored table of another version is refused (src/precomputed.py), so a
# fix here goes up by one instead of renaming the key.
EVALUATIONS_VERSION = 1

# The `_evaluate` metrics the Evaluations table shows.
REPORTED_METRICS = ("accuracy", "baseAccuracy", "accuracyGain", "testSamples", "geomMeanP", "meanRank")


def compute_evaluations_matrix(client: AitoClient, customer_id: str) -> dict:
    """Run Aito _evaluate on every prediction task the system performs.

    One row per task: GL code, approver, payment-matching invoice_id,
    help-article click. Each runs in parallel to keep response time
    bounded. The output mirrors what an auditor wants to see —
    "show me, in one table, what your system actually achieves on
    held-out data, per task, with the baseline."
    """
    from concurrent.futures import ThreadPoolExecutor
    from src.aito_failures import in_this_context

    cid = {"customer_id": customer_id}

    tasks = [
        {
            "task": "GL code",
            "from_table": "invoices",
            "predict": "gl_code",
            "where_eval": {**cid, "vendor": {"$get": "vendor"},
                           "amount": {"$get": "amount"},
                           "category": {"$get": "category"}},
            "test_source": {"from": "invoices", "where": cid, "limit": 50},
            "operator": "_predict",
            "context": "Predict GL code from vendor + amount + category",
        },
        {
            "task": "Approver",
            "from_table": "invoices",
            "predict": "approver",
            # `approver` links to `employees`, so `customer_id` alone leaves
            # every tenant's staff in the ranking. The accuracy this page
            # publishes has to be measured on the candidate set the product
            # actually uses (td-20261030202058894219).
            "where_eval": {**cid, "approver.customer_id": customer_id,
                           "vendor": {"$get": "vendor"},
                           "amount": {"$get": "amount"},
                           "category": {"$get": "category"}},
            "test_source": {"from": "invoices", "where": cid, "limit": 50},
            "operator": "_predict",
            "context": "Predict approver from vendor + amount + category",
        },
        {
            "task": "Bank-txn match",
            "from_table": "bank_transactions",
            "predict": "vendor_name",
            "where_eval": {**cid, "description": {"$get": "description"},
                           "amount": {"$get": "amount"}},
            "test_source": {"from": "bank_transactions", "where": cid, "limit": 50},
            "operator": "_predict",
            "context": "Predict vendor_name from bank-transaction description + amount",
        },
        {
            "task": "Help click",
            "from_table": "help_impressions",
            "predict": "clicked",
            "where_eval": {**cid,
                           "page": {"$get": "page"},
                           "article_id": {"$get": "article_id"}},
            "test_source": {"from": "help_impressions", "where": cid, "limit": 100},
            "operator": "_recommend (same model)",
            "context": "Predict click from page + article_id (drives _recommend ranking)",
        },
    ]

    def evaluate_one(t: dict) -> dict:
        # A tenant with no rows in the test table has nothing to measure.
        # `_evaluate` would answer 400 ("the test selection matched no
        # rows"), which reads as an Aito failure and keeps the page out of
        # the cache; one count says it plainly instead. A response without
        # a `total` cannot tell, so the task is evaluated as before.
        source = t["test_source"]
        try:
            test_rows = client.search(source["from"], source["where"], limit=0).get("total")
        except AitoError as exc:
            return {**t, "error": public_demo.error_text(exc),
                    "accuracy": 0, "baseAccuracy": 0,
                    "accuracyGain": 0, "testSamples": 0, "geomMeanP": 0}
        if test_rows == 0:
            return {**t, "too_little_data": True,
                    "error": f"too little data to evaluate: no test rows in {source['from']} for this tenant",
                    "accuracy": 0, "baseAccuracy": 0,
                    "accuracyGain": 0, "testSamples": 0, "geomMeanP": 0}
        try:
            r = client.evaluate({
                "testSource": t["test_source"],
                "evaluate": {
                    "from": t["from_table"],
                    "where": t["where_eval"],
                    "predict": t["predict"],
                },
            })
        except AitoError as exc:
            return {**t, "error": public_demo.error_text(exc),
                    "accuracy": 0, "baseAccuracy": 0,
                    "accuracyGain": 0, "testSamples": 0, "geomMeanP": 0}
        # On a tenant with few rows Aito can answer with metrics it could not
        # compute (null). Those are named, not shown as 0 and not rounded
        # into a crash that would take the whole table down. A metric the
        # response leaves out is shown as 0, as before.
        uncomputed = [m for m in REPORTED_METRICS if m in r and r[m] is None]
        if uncomputed:
            return {**t, "too_little_data": True,
                    "error": (f"too little data to evaluate: Aito could not compute "
                              f"{', '.join(uncomputed)} from {r.get('testSamples') or 0} test rows"),
                    "accuracy": 0, "baseAccuracy": 0,
                    "accuracyGain": 0, "testSamples": r.get("testSamples") or 0, "geomMeanP": 0}
        return {
            **t,
            "accuracy": round(r.get("accuracy", 0) * 100, 1),
            "baseAccuracy": round(r.get("baseAccuracy", 0) * 100, 1),
            "accuracyGain": round(r.get("accuracyGain", 0) * 100, 1),
            "testSamples": r.get("testSamples", 0),
            "geomMeanP": round(r.get("geomMeanP", 0), 4),
            "meanRank": round(r.get("meanRank", 0), 2),
        }

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(in_this_context(evaluate_one), tasks))

    # Strip the where/test_source we don't want to ship to frontend
    for r in results:
        r.pop("where_eval", None)
        r.pop("test_source", None)
        r.pop("from_table", None)
        r.pop("predict", None)

    return {"version": EVALUATIONS_VERSION, "evaluations": results}


def compute_rule_performance(client: AitoClient, customer_id: str | None = None) -> dict:
    """Mine deterministic rules from _relate, then replay them on the
    customer's invoices and report precision, coverage, owner, last review."""
    from datetime import datetime
    from src.invoice_service import GL_LABELS

    if not customer_id:
        return {"rules": []}

    where_filter = {"customer_id": customer_id}
    try:
        sample = client.search("invoices", where_filter, limit=300)
        invoices = sample.get("hits", [])
    except AitoError:
        invoices = []

    # Owner = most-active corrector for this customer's overrides
    owner = "Unassigned"
    try:
        ovr = client.search("overrides", where_filter, limit=50)
        from collections import Counter
        correctors = Counter(
            h.get("corrected_by") for h in ovr.get("hits", []) if h.get("corrected_by")
        )
        if correctors:
            owner = correctors.most_common(1)[0][0]
    except AitoError:
        pass

    # The rules IN FORCE, not the miner's candidates: a rule is listed here
    # only while its latest revision is a promotion (ADR 0025). Before this
    # the page replayed the top 10 mined rules while routing used the top 8,
    # so it listed two rules that routed nothing.
    from src.rule_governance import routed_revisions
    revisions = routed_revisions(client, customer_id)
    employee_names = tenant_employee_names(client, customer_id)

    rules_data = []
    for rev in revisions:
        rule = {"name": rev["rule_name"], "vendor": rev["vendor"],
                "gl_code": rev["target_value"], "approver": rev["approver"],
                "lift": rev["lift"]}
        # Replay rule against the sample
        matches = [inv for inv in invoices if inv.get("vendor") == rule["vendor"]]
        n_match = len(matches)
        if n_match == 0:
            continue
        correct_gl = sum(1 for inv in matches if inv.get("gl_code") == rule["gl_code"])
        disagreeing = n_match - correct_gl
        precision = correct_gl / n_match
        coverage_pct = round(n_match / max(1, len(invoices)) * 100, 1)

        # From the record, not invented. This used to be a date derived from
        # a hash of the rule name, and "owner" the tenant's busiest corrector.
        last_reviewed = datetime.utcfromtimestamp(rev["valid_from"]).date().isoformat()

        rules_data.append({
            "rule": rule["name"],
            "fires_on": f"GL {rule['gl_code']} ({GL_LABELS.get(rule['gl_code'], rule['gl_code'])}), "
                        f"{resolve(employee_names, rule['approver'])}",
            "coverage": f"{coverage_pct}%",
            "precision": round(precision, 2),
            "total_matches": n_match,
            "correct": correct_gl,
            "disagreeing": disagreeing,
            "owner": rev.get("changed_by") or owner,
            "last_reviewed": last_reviewed,
            "promoted_support": f"{rev['support_match']}/{rev['support_total']}",
            # The rule itself, so the page can demote it by identity.
            "rule_def": {"conditions": json.loads(rev["conditions"]),
                         "target": {"field": rev["target_field"], "value": rev["target_value"]}},
            "lift": rule["lift"],
            "trend": "stable" if precision >= 0.95 else ("drifting" if precision >= 0.80 else "degrading"),
            "status": "Active" if precision >= 0.95 else ("Drifting" if precision >= 0.80 else "Stale"),
        })

    return {"rules": rules_data}
