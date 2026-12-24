#!/usr/bin/env python3
"""Walk the canonical demo path against a running server and check each step.

    ./do dev            # in one terminal
    ./do verify-demo    # in another

`./do aito-check` asserts that Aito answers correctly. This asserts that
the *demo* works: the same endpoints, in the same order, that
`docs/demo-script.md` walks a viewer through — and that each one returns
content worth showing, not an empty shell.

The distinction matters because the demo can break without any Aito query
breaking. A precompute key that doesn't match what the read path looks
for, a cache prefix missed under v2, a view that technically returns 200
with an empty list — all of those render as a blank panel mid-demo while
every underlying query is fine.

Each step therefore asserts on content, and reports its latency, because
"correct but takes 90 seconds" also fails a live demo. Steps are checked
in demo order so the first failure is the first thing a viewer would see.

Every tenant-scoped page is walked for every `--customer` (by default the
demo's default tenant and the CFO step's second one). For each of them a
page must answer 200 without an `error` in its body: a fresh-engine run on
24.12 found two pages that answered 500 on one tenant only. The content
checks are strict for the first customer, the headline, and reported as
THIN for the others, where a small tenant's sparse answer can be right.
"""

from __future__ import annotations

import argparse
import sys
import time
from dataclasses import dataclass
from typing import Any

import httpx

DEFAULT_BASE = "http://localhost:8200"
# The demo's default tenant, then the CFO step's small one (docs/demo-script.md).
DEFAULT_CUSTOMERS = ("CUST-0001", "CUST-0063")

# A step slower than this still passes, but is called out: past this
# point a live audience reads the view as broken rather than loading.
SLOW_SECONDS = 5.0


@dataclass
class Step:
    """One stop on the demo path.

    `check` receives the decoded JSON body and returns a summary string,
    or raises AssertionError with what was wrong.
    """
    name: str
    path: str
    check: Any
    params: dict | None = None
    per_customer: bool = True


def _hits(body: dict, *keys: str) -> list:
    """First non-empty list found under any of `keys`."""
    for key in keys:
        value = body.get(key)
        if isinstance(value, list) and value:
            return value
    return []


# ── Demo steps, in the order docs/demo-script.md presents them ───────


def check_health(body: dict) -> str:
    assert body.get("status") == "ok", f"health status is {body.get('status')!r}"
    assert body.get("aito_connected") is True, "server cannot reach Aito"
    return "server up, Aito reachable"


def check_customers(body: dict, wanted: tuple[str, ...] = DEFAULT_CUSTOMERS) -> str:
    customers = _hits(body, "customers")
    assert customers, "no customers — the tenant switcher would be empty"
    listed = {c.get("customer_id") for c in customers}
    missing = [cid for cid in wanted if cid not in listed]
    assert not missing, f"{missing} missing from the customer list"
    return f"{len(customers)} tenants"


def check_invoices_pending(body: dict) -> str:
    """Step 1 — the inbox. Predictions, confidences, and the touchless rate."""
    invoices = _hits(body, "invoices", "pending", "items")
    assert invoices, "no pending invoices — the demo's opening view would be empty"

    predicted = [i for i in invoices if i.get("predicted_gl_code") or i.get("gl_code")]
    assert predicted, f"none of {len(invoices)} pending invoices carries a prediction"

    confidences = [i.get("confidence") for i in invoices if i.get("confidence") is not None]
    assert confidences, "no confidence values — the whole automation story is unshown"
    for confidence in confidences:
        assert 0.0 <= float(confidence) <= 1.0, f"confidence out of [0,1]: {confidence}"
    return f"{len(invoices)} pending, {len(predicted)} predicted"


def check_formfill_templates(body: dict) -> str:
    """Step 2 — smart form fill. Vendor quick-start templates."""
    templates = _hits(body, "templates", "vendors")
    assert templates, "no form-fill templates — the quick-start row would be empty"
    return f"{len(templates)} templates"


def check_rule_candidates(body: dict) -> str:
    """Step 6 — rule mining. Mined conjunctions with real support."""
    candidates = _hits(body, "candidates", "rules")
    assert candidates, "no rule candidates — the mining view would be empty"

    with_support = [c for c in candidates if c.get("support_total")]
    assert with_support, "every candidate has zero support — the exact-count stage is broken"
    return f"{len(candidates)} candidates, {len(with_support)} with support"


def check_matching_pairs(body: dict) -> str:
    """Step 4 — payment matching."""
    pairs = _hits(body, "pairs")
    assert pairs, "no matching pairs"
    matched = [p for p in pairs if p.get("status") != "unmatched"]
    assert matched, f"all {len(pairs)} transactions unmatched"
    # A payload without `matched_by` predates ADR 0026: the precompute
    # has not been rebuilt, and the page would lead with lookups again.
    by_aito = [p for p in pairs if p.get("matched_by") == "aito"]
    assert len(by_aito) >= 6, (
        f"only {len(by_aito)} of {len(pairs)} payments matched by Aito — "
        "stale precompute? run ./do precompute-v2")
    return f"{len(by_aito)} by Aito, {len(matched) - len(by_aito)} by reference / {len(pairs)}"


def check_anomalies(body: dict) -> str:
    """Step 5 — anomaly detection.

    Finding zero anomalies is a legitimate result, so this asserts the
    scan *ran*, and that anything it did flag carries the description
    and recommendation the card renders.
    """
    scanned = body.get("metrics", {}).get("scanned")
    assert scanned, f"anomaly scan reports nothing scanned: {scanned!r}"

    flags = _hits(body, "flags")
    for flag in flags:
        assert flag.get("description"), f"flagged invoice has nothing to show: {flag}"
        assert flag.get("recommendation"), f"flag has no recommended action: {flag}"
    return f"{scanned} scanned, {len(flags)} flagged"


def check_quality_overview(body: dict) -> str:
    """Step 7 — the automation split that opens the quality dashboard.

    The four shares are what the donut renders, so they have to be
    present, in range, and add up to the population they describe.
    """
    automation = body.get("automation", {})
    assert automation, f"quality overview has no automation split: {sorted(body)}"

    total = automation.get("total")
    assert total, f"automation split covers no invoices: {total!r}"
    parts = {k: automation.get(k) for k in ("rule", "aito", "human", "none")}
    for name, count in parts.items():
        assert isinstance(count, int), f"automation.{name} is not a count: {count!r}"
    assert sum(parts.values()) == total, \
        f"automation parts {parts} do not sum to total {total}"

    for key in ("rule_pct", "aito_pct", "human_pct", "automation_rate"):
        value = automation.get(key)
        assert value is not None, f"automation.{key} missing"
        assert 0 <= value <= 100, f"automation.{key} out of range: {value}"
    return (f"{automation['automation_rate']}% automated "
            f"({automation['aito_pct']}% Aito, {automation['rule_pct']}% rules)")


def check_quality_predictions(body: dict) -> str:
    """Step 7 — measured accuracy against the baseline it must beat.

    This endpoint reports percentages (98.0), not probabilities.
    Beating the baseline is the whole claim being demonstrated, so an
    accuracy that doesn't is a failure even though every call succeeded.
    """
    accuracy = body.get("overall_accuracy")
    baseline = body.get("base_accuracy")
    evaluated = body.get("total_evaluated")

    assert accuracy is not None, f"no accuracy reported: {sorted(body)}"
    assert evaluated, f"nothing was evaluated: {evaluated!r}"
    for name, value in (("overall_accuracy", accuracy), ("base_accuracy", baseline)):
        assert value is not None, f"{name} missing"
        assert 0 <= value <= 100, f"{name} is not a percentage: {value}"
    assert accuracy > baseline, \
        f"accuracy {accuracy}% does not beat the baseline {baseline}% — nothing to demo"

    assert _hits(body, "confidence_table"), "no confidence breakdown to show"
    assert _hits(body, "accuracy_by_type"), "no per-field accuracy to show"
    return f"{accuracy}% vs {baseline}% baseline on {evaluated} cases"


def check_help_search(body: dict, customer_id: str) -> str:
    """The help drawer, and its tenant scoping.

    A dropped eligibility filter fails open — more articles, no error —
    so this asserts on ownership, not just that results came back.
    """
    articles = _hits(body, "articles", "results", "hits")
    assert articles, "help search returned nothing"
    leaked = [a for a in articles
              if a.get("customer_id") not in (None, "*", customer_id)]
    assert not leaked, \
        f"help leaked another tenant's articles: {[a.get('article_id') for a in leaked]}"
    return f"{len(articles)} articles, correctly scoped"


def check_quality_evaluations(body: dict) -> str:
    """Quality → Evaluations: one row per task, each measured or saying why not.

    A row that is too little data is an honest answer for a small tenant;
    a row carrying any other error is an Aito failure shown on the page.
    """
    rows = _hits(body, "evaluations")
    assert rows, "no evaluation rows"
    failed = [r.get("task") for r in rows if r.get("error") and not r.get("too_little_data")]
    assert not failed, f"evaluations failed for {failed}"
    measured = [r for r in rows if not r.get("error")]
    assert measured, f"none of {len(rows)} tasks was measured"
    return f"{len(measured)} of {len(rows)} tasks measured"


def check_nav_badges(body: dict) -> str:
    assert set(body) >= {"invoices", "matching", "anomalies"}, f"badges missing: {sorted(body)}"
    return ", ".join(f"{k} {body[k]}" for k in ("invoices", "matching", "anomalies"))


def check_cfo_report(body: dict) -> str:
    """The optional CFO step: why spend moved."""
    months = body.get("months_available")
    assert months, "no months to report on"
    assert body.get("spend") is not None, "no spend figure"
    return f"{body.get('month')}, {len(months)} months"


def check_multitenancy_landing(body: dict) -> str:
    """The landing view that makes the multi-tenant point."""
    assert body, "multitenancy landing is empty"
    return f"{len(body)} sections"


STEPS: list[Step] = [
    Step("health", "/api/health", check_health, per_customer=False),
    Step("customers", "/api/customers", check_customers, per_customer=False),
    Step("invoices/pending", "/api/invoices/pending", check_invoices_pending),
    Step("nav/badges", "/api/nav/badges", check_nav_badges),
    Step("formfill/templates", "/api/formfill/templates", check_formfill_templates),
    Step("rules/candidates", "/api/rules/candidates", check_rule_candidates),
    Step("matching/pairs", "/api/matching/pairs", check_matching_pairs),
    Step("anomalies/scan", "/api/anomalies/scan", check_anomalies),
    Step("quality/overview", "/api/quality/overview", check_quality_overview),
    Step("quality/predictions", "/api/quality/predictions", check_quality_predictions),
    Step("quality/evaluations", "/api/quality/evaluations", check_quality_evaluations),
    Step("help/search", "/api/help/search", check_help_search, {"q": "cost centre"}),
    Step("cfo/report", "/api/cfo/report", check_cfo_report),
    Step("multitenancy/landing", "/api/multitenancy/landing", check_multitenancy_landing,
         per_customer=False),
]


@dataclass
class Outcome:
    step: str
    customer: str | None
    status: str          # "ok", "SLOW", "THIN" or "FAIL"
    detail: str
    seconds: float


def _check(step: Step, body: Any, customer: str | None, customers: tuple[str, ...]) -> str:
    if step.check is check_customers:
        return check_customers(body, customers)
    if step.check is check_help_search:
        return check_help_search(body, customer)
    return step.check(body)


def walk(http: httpx.Client, customers: tuple[str, ...]) -> list[Outcome]:
    """Every step, for every customer where it is tenant-scoped, in demo order."""
    outcomes = []
    for step in STEPS:
        for customer in (customers if step.per_customer else (None,)):
            params = {**(step.params or {}), **({"customer_id": customer} if customer else {})}
            headline = customer in (None, customers[0])
            started = time.monotonic()
            try:
                # Its own connection: after a 500 the server may drop a
                # keep-alive connection, and the next step would fail on it
                # without ever reaching the server.
                response = http.get(step.path, params=params, headers={"Connection": "close"})
                response.raise_for_status()
                body = response.json()
                if isinstance(body, dict) and body.get("error"):
                    raise AssertionError(f"answered 200 with an error: {body['error']}")
            except (httpx.HTTPError, ValueError, AssertionError) as exc:
                outcomes.append(Outcome(step.name, customer, "FAIL", f"{type(exc).__name__}: {exc}",
                                        time.monotonic() - started))
                continue
            try:
                summary = _check(step, body, customer, customers)
                status = "ok"
            except (AssertionError, KeyError, TypeError) as exc:
                # A served page whose content falls short: the headline must
                # show it; a small tenant's sparse answer can be right.
                summary = f"{type(exc).__name__}: {exc}"
                status = "FAIL" if headline else "THIN"
            elapsed = time.monotonic() - started
            if status == "ok" and elapsed > SLOW_SECONDS:
                status = "SLOW"
            outcomes.append(Outcome(step.name, customer, status, summary, elapsed))
    return outcomes


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--base", default=DEFAULT_BASE, help=f"server URL (default {DEFAULT_BASE})")
    parser.add_argument("--customer", action="append", dest="customers",
                        help=f"tenant to walk, repeatable; the first is the headline "
                             f"(default {', '.join(DEFAULT_CUSTOMERS)})")
    parser.add_argument("--timeout", type=float, default=300.0,
                        help="per-step timeout in seconds (v2 cold views are slow)")
    args = parser.parse_args()
    customers = tuple(args.customers or DEFAULT_CUSTOMERS)

    try:
        httpx.get(f"{args.base}/api/health", timeout=10)
    except httpx.HTTPError:
        print(f"No server at {args.base}. Start one with: ./do dev   (or ./do dev-v2)",
              file=sys.stderr)
        return 2

    print(f"Demo path — {args.base}, {len(STEPS)} steps, tenants {', '.join(customers)}\n")
    with httpx.Client(base_url=args.base, timeout=args.timeout) as http:
        outcomes = walk(http, customers)

    for o in outcomes:
        who = f" [{o.customer}]" if o.customer else ""
        print(f"  {o.status:<4}  {o.step + who:<40} {o.detail}  ({o.seconds:.1f}s)")

    print()
    slow = [o for o in outcomes if o.status == "SLOW"]
    if slow:
        print(f"{len(slow)} step(s) over {SLOW_SECONDS:.0f}s — warm the demo before presenting "
              "(see the v2 appendix in docs/demo-script.md).")
    thin = [o for o in outcomes if o.status == "THIN"]
    if thin:
        print(f"{len(thin)} thin answer(s) on a non-headline tenant: check they are right for its size.")
    failures = [o for o in outcomes if o.status == "FAIL"]
    if failures:
        print(f"{len(failures)} of {len(outcomes)} checks FAILED:")
        for o in failures:
            print(f"  {o.step} [{o.customer or '-'}]: {o.detail}")
        return 1

    print(f"All {len(outcomes)} checks passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
