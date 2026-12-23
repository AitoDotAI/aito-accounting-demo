"""Per-domain interactive evaluation, mirroring aito-demo/EvaluationPage.

The page lets the user pick a domain (Invoice Processing, Payment
Matching, Help recommendations), pick a prediction target field
inside that domain, and pick which input features to condition on.
The backend runs Aito `_evaluate` with `select: [..., "cases"]` so
per-case results are returned alongside the aggregate KPIs.

Caching: results keyed by (customer_id, domain, predict, sorted
input_fields, train_pct, limit). 10-minute TTL.
"""

from concurrent.futures import ThreadPoolExecutor

from src import public_demo
from src.aito_client import AitoClient, AitoError


# Domain catalog: which tables/fields are evaluable, what defaults to use.
# Fields listed here must exist in the schema (see src/data_loader.py).
DOMAINS: dict[str, dict] = {
    "invoices": {
        "label": "Invoice Processing",
        "table": "invoices",
        "id_field": "invoice_id",
        "predict_targets": [
            {"field": "gl_code", "label": "GL code"},
            # `approver` holds an employee_id and links to `employees`, so
            # `customer_id` in the where is evidence about the invoice, not a
            # bound on which employees Aito may rank. Only a filter on the
            # linked row is one. Form Fill learned this in PR #58
            # (td-20260901082623647538); this surface is
            # td-20261030202058894219.
            {"field": "approver", "label": "Approver",
             "scope_candidates_by": "approver.customer_id"},
            {"field": "cost_centre", "label": "Cost centre"},
            {"field": "category", "label": "Category"},
            {"field": "vat_pct", "label": "VAT rate"},
            # `payment_method` is deliberately NOT a target. In an AP system
            # it is vendor master data — set up once with the vendor's bank
            # details, identical on every invoice from them — so it is a
            # lookup, not an inference. Offering it made the Quality matrix
            # show a field where accuracy equalled the base rate exactly,
            # which reads as "the model learned nothing" rather than "there
            # is nothing here to learn". See ADR 0019.
        ],
        "input_fields": [
            {"field": "vendor", "label": "Vendor", "default": True},
            {"field": "amount", "label": "Amount", "default": True},
            {"field": "category", "label": "Category", "default": True},
            {"field": "vendor_country", "label": "Vendor country", "default": False},
            {"field": "vat_pct", "label": "VAT %", "default": False},
            {"field": "payment_method", "label": "Payment method", "default": False},
            {"field": "description", "label": "Description", "default": False},
            # Worth offering because `vat_pct` genuinely depends on it:
            # Finland's standard rate changed on 2024-09-01, mid-dataset.
            # Selecting it lifts VAT accuracy 82.5% -> 87.5% (measured).
            # It does not lift it further because a raw ISO date is
            # high-cardinality evidence — the same reason `amount_band`
            # exists alongside `amount`. A derived period band would make
            # the threshold fully learnable; see ADR 0019.
            {"field": "invoice_date", "label": "Invoice date", "default": False},
        ],
        "display_columns": [
            {"field": "invoice_id", "label": "ID", "mono": True},
            {"field": "vendor", "label": "Vendor"},
            {"field": "amount", "label": "Amount", "mono": True, "format": "money"},
            {"field": "category", "label": "Category"},
        ],
    },
    "matching": {
        "label": "Payment Matching",
        "table": "bank_transactions",
        "id_field": "transaction_id",
        "predict_targets": [
            {"field": "vendor_name", "label": "Vendor name"},
            # Links to `invoices`, every tenant's: without the filter on the
            # linked row, another tenant's invoice id could be ranked and
            # printed in `cases[].predicted`. The live matcher has the same
            # filter (src/matching_service.py).
            {"field": "invoice_id", "label": "Linked invoice",
             "scope_candidates_by": "invoice_id.customer_id"},
        ],
        "input_fields": [
            {"field": "description", "label": "Bank description", "default": True},
            {"field": "amount", "label": "Amount", "default": True},
            {"field": "bank", "label": "Bank", "default": False},
        ],
        "display_columns": [
            {"field": "transaction_id", "label": "ID", "mono": True},
            {"field": "description", "label": "Description"},
            {"field": "amount", "label": "Amount", "mono": True, "format": "money"},
            {"field": "bank", "label": "Bank"},
        ],
    },
    "help": {
        "label": "Help Recommendations",
        "table": "help_impressions",
        "id_field": "impression_id",
        "predict_targets": [
            {"field": "clicked", "label": "Click prediction"},
            # Links to help_articles.article_id, so the candidates span every
            # tenant's internal articles. NOT scoped here, deliberately: the
            # set the product ranks is {"$or": ["*", tenant]} (help_service),
            # because app and legal articles carry customer_id "*", and
            # `_evaluate` on a collection accepts only literal where values
            # (measured on 2.11.2 and 2.12.0: "supports literal test/where
            # values"). An exact match on the tenant is expressible but drops
            # every global article, so the true answer of those impressions
            # falls outside the candidates and the accuracy collapses
            # (local slice, CUST-0001: 5% scoped to the tenant vs 10%).
            # Open: another tenant's internal article id can still be printed
            # in `cases[].predicted`.
            {"field": "article_id", "label": "Article id"},
        ],
        "input_fields": [
            {"field": "page", "label": "Page", "default": True},
            {"field": "article_id", "label": "Article id", "default": True},
            {"field": "query", "label": "Query", "default": False},
        ],
        "display_columns": [
            {"field": "impression_id", "label": "ID", "mono": True, "truncate": True},
            {"field": "page", "label": "Page", "mono": True},
            {"field": "article_id", "label": "Article", "mono": True},
        ],
    },
}


# The Quality page's slider stops here ("Capped at 300 to keep latency
# bounded"); the server enforces it too, because the URL does not.
MAX_LIMIT = 300


def refuse_unusable_request(
    domain: str, predict: str, limit: int, input_fields: list[str]
) -> None:
    """Raise ValueError for a request that must never reach Aito."""
    if not 1 <= limit <= MAX_LIMIT:
        raise ValueError(f"limit must be between 1 and {MAX_LIMIT}, got {limit}")
    if domain not in DOMAINS:
        raise ValueError(f"Unknown domain: {domain}")
    if not any(t["field"] == predict for t in DOMAINS[domain]["predict_targets"]):
        raise ValueError(f"Unknown predict target for {domain}: {predict}")
    offered = {f["field"] for f in DOMAINS[domain]["input_fields"]}
    unknown = sorted(set(input_fields) - offered)
    if unknown:
        raise ValueError(f"Unknown input field for {domain}: {', '.join(unknown)}")
    if predict in input_fields:
        # A $get on the answer scores ~100% by reading the label.
        raise ValueError(f"{predict} cannot be its own input")


def get_domains_catalog() -> dict:
    """Return the domain catalog for the frontend configurator."""
    return {"domains": [
        {
            "key": k,
            "label": d["label"],
            "table": d["table"],
            "predict_targets": d["predict_targets"],
            "input_fields": d["input_fields"],
            "display_columns": d["display_columns"],
        }
        for k, d in DOMAINS.items()
    ]}


def run_evaluation(
    client: AitoClient,
    customer_id: str,
    domain: str,
    predict: str,
    input_fields: list[str],
    limit: int = 100,
) -> dict:
    """Run Aito _evaluate for one (domain, predict, input_fields) combo.

    Uses `testSource` to bound the test set, which is the user's hint
    plus what we already do in book/test_05_evaluate.py. With
    `select: [..., "cases"]` Aito returns per-case predictions
    alongside aggregate KPIs.

    Returns:
        kpis: accuracy, baseAccuracy, accuracyGain, meanRank,
              testSamples, geomMeanP, errorRate
        cases: list of {invoice_id-or-similar, inputs, actual,
              predicted, $p, correct}
        meta:  {operator, query} so the frontend can display it
    """
    if not 1 <= limit <= MAX_LIMIT:
        raise ValueError(f"limit must be between 1 and {MAX_LIMIT}, got {limit}")
    if domain not in DOMAINS:
        return {"error": f"Unknown domain: {domain}"}
    cfg = DOMAINS[domain]
    table = cfg["table"]

    # `predict` arrives as a query parameter (src/app.py). Candidate
    # scoping is declared per target below, so a target nobody declared
    # cannot be scoped -- it must not reach Aito unscoped either.
    target = next((t for t in cfg["predict_targets"] if t["field"] == predict), None)
    if target is None:
        return {"error": f"Unknown predict target for {domain}: {predict}"}

    # Build the where clause: customer_id + each $get-bound input field
    where: dict = {"customer_id": customer_id}
    for f in input_fields:
        where[f] = {"$get": f}

    # A target whose values live in a linked, tenant-scoped table needs the
    # filter on that table: see `scope_candidates_by` above.
    scope_candidates_by = target.get("scope_candidates_by")
    if scope_candidates_by:
        if not customer_id:
            raise ValueError(
                f"Evaluating {predict} needs a customer_id: without one there is "
                "nothing to limit the candidates to, and every tenant's rows "
                "would compete."
            )
        where[scope_candidates_by] = customer_id

    query = {
        "testSource": {
            "from": table,
            "where": {"customer_id": customer_id},
            "limit": limit,
        },
        "evaluate": {
            "from": table,
            "where": where,
            "predict": predict,
        },
        "select": [
            "accuracy",
            "baseAccuracy",
            "accuracyGain",
            "meanRank",
            "geomMeanP",
            "testSamples",
            "trainSamples",
            "cases",
        ],
    }

    try:
        result = client.evaluate(query)
    except AitoError as exc:
        return {"error": public_demo.error_text(exc), "query": query}

    import math
    def _safe_float(x: object, default: float = 0.0) -> float:
        try:
            v = float(x)  # type: ignore[arg-type]
            return v if math.isfinite(v) else default
        except (TypeError, ValueError):
            return default

    accuracy = _safe_float(result.get("accuracy", 0))
    base_accuracy = _safe_float(result.get("baseAccuracy", 0))
    test_samples = int(result.get("testSamples", 0) or 0)
    cases_raw = result.get("cases", [])

    # Aito _evaluate cases (verified via debug): each case has
    #   testCase: { ...full row including the actual predicted value }
    #   accurate: bool — whether the top prediction was correct
    #   top:      { feature, $p, field } — Aito's top prediction
    #   correct:  { feature, $p, field } — the actual answer + its
    #             predicted probability under the model
    # A case's testCase is the whole stored row, and in a public demo some
    # rows hold what a visitor typed (help_impressions.query). The response
    # carries only what the table shows: its display columns, the row id and
    # the target.
    shown = {c["field"] for c in cfg["display_columns"]} | {cfg["id_field"], predict}
    cases: list[dict] = []
    for case in cases_raw:
        full = case.get("testCase", {}) or {}
        row = {k: v for k, v in full.items() if k in shown}
        actual = row.get(predict)
        top = case.get("top") or {}
        predicted = top.get("feature")
        confidence = float(top.get("$p", 0) or 0)
        is_correct = bool(case.get("accurate", actual == predicted))
        cases.append({
            "row_id": row.get(cfg["id_field"]),
            "row": row,
            "actual": actual,
            "predicted": predicted,
            "confidence": round(confidence, 3),
            "correct": is_correct,
        })

    correct_count = sum(1 for c in cases if c["correct"])

    return {
        "kpis": {
            "accuracy_pct": round(accuracy * 100, 2),
            "base_accuracy_pct": round(base_accuracy * 100, 2),
            "accuracy_gain_pct": round(_safe_float(result.get("accuracyGain", accuracy - base_accuracy)) * 100, 2),
            "mean_rank": round(_safe_float(result.get("meanRank", 0)), 2),
            "geom_mean_p": round(_safe_float(result.get("geomMeanP", 0)), 4),
            "test_samples": test_samples,
            "train_samples": int(result.get("trainSamples", 0) or 0),
            "correct_predictions": correct_count if cases else round(accuracy * test_samples),
            "error_rate_pct": round((1 - accuracy) * 100, 2),
        },
        "cases": cases[: min(50, len(cases))],  # cap UI table to 50 rows
        "meta": {
            "domain": domain,
            "domain_label": cfg["label"],
            "table": table,
            "predict": predict,
            "input_fields": input_fields,
            "operator": "_evaluate",
            "query": query,
            "id_field": cfg["id_field"],
            "display_columns": cfg["display_columns"],
        },
    }
