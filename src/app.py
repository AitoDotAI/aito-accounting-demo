"""Predictive Ledger — Multi-tenant Aito Demo API.

Every endpoint accepts customer_id to scope predictions to a specific
customer's data. This demonstrates single-table multi-tenancy: the
where clause scopes each prediction to one tenant's rows. That is
scoping, not isolation (ADR 0012); data that must be kept apart belongs
in a database per customer.

Form Fill calls Aito live. Other views can use pre-computed data
(if available) or call Aito live.
"""

import json
import os
import re
import threading
from pathlib import Path

from fastapi import FastAPI, Header, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from src.aito_client import AitoClient, AitoError
from src.aito_failures import in_this_context, watching_aito
from src import admin_ops, cache, precomputed, public_demo
from src.badges import badge_metrics
from src.cache_keys import derived_key, page_cache_key, scoped_key
from src.config import load_config
from src.customer_roster import load_roster, roster_status
from src.formfill_service import INPUT_FIELDS, predict_fields
from src.invoice_service import predict_batch, compute_metrics
from src.matching_service import MatchingUnavailable, empty_matching, explain_match, match_all
from src.rulemining_service import mine_rules
from src.rule_governance import routing_rules
from src.anomaly_service import scan_all
from src.quality_service import get_quality_overview
from src.rate_limit import check_rate_limit

config = load_config()
aito = AitoClient(config)

# Optionally run the predictive endpoints against a v2 environment
# (collections): invoice processing, smart form-fill, rule mining,
# payment matching, anomaly detection, the quality dashboard and the
# help drawer. Set AITO_V2_ENV to route them at v2. Only the two health
# probes still call v1 directly — they check instance connectivity, so
# v1-against-master is the right thing for them to report on.
# `AitoV2Client` is a drop-in for the v1 client's interface, so the
# services are passed it unchanged. See ADR 0017.
# `AITO_V2_ENV` selects the v2 path and says WHERE:
#
#   unset      -> v1, unchanged (production default)
#   <name>     -> v2 against the environment branch `<name>`
#   "master"   -> v2 against master, with no /env/ segment
#
# `master` is a sentinel rather than an environment: the API refuses
# `/env/master/` outright ("Env 'master' is the default; use the
# unscoped /api/... path"), so the one name that cannot mean an env
# branch is free to mean "no branch". That is the final state of a v2
# cutover — the env is promoted into master and the app stops pointing
# at a branch — and without it, v2-against-master is not expressible.
from src.aito_v2_client import resolve_env  # noqa: E402

_v2_env = os.environ.get("AITO_V2_ENV", "").strip()
_use_v2, _v2_target = resolve_env(_v2_env)
if _use_v2:
    from src.aito_v2_client import AitoV2Client
    v2_client = AitoV2Client(config.aito_api_url, config.aito_api_key, env=_v2_target)
else:
    v2_client = aito

def _ttl(seconds: int) -> int:
    """Cache TTL, stretched on v2.

    The short TTLs below are tuned for v1, where a miss is cheap because
    the precomputed bootstrap backs every heavy view. v2 deliberately
    bypasses that bootstrap (it is v1-derived), so a miss recomputes
    live — 16 s for the quality overview up to ~275 s for payment
    matching. A 300 s TTL is then shorter than the work it protects:
    the view expires at about the moment it finishes recomputing, and
    the demo can never stay warm.

    Demo data is static, so on v2 we hold entries for an hour. This
    changes nothing on v1, where the value is returned unchanged.
    """
    return max(seconds, 3600) if _use_v2 else seconds

# Initialize two-layer cache: in-memory L1 + Aito-persistent L2
cache.init(aito)

# Aito-backed precompute store. Writes from `./do precompute` land
# in an Aito table; the running container reads from there on first
# hit, falling back to the shipped bootstrap JSON when Aito is
# briefly unreachable. See src/precompute_store.py.
#
# Always the v1 client, even under AITO_V2_ENV: `precompute_entries`
# is a plain table on master, not part of the v2 env branch, so both
# generations read and write the same table. What keeps them apart is
# the key namespace, not the connection — `./do precompute --v2`
# writes `v2:`-prefixed keys that only a v2 process reads.
from src import precompute_store  # noqa: E402

# Per-scope cache versions, and the poll that acts on them. Without it a
# running container serves the payloads it read at startup until someone
# restarts it or calls /api/cache/invalidate -- see ADR 0023.
from src import cache_versions, cache_watch  # noqa: E402

# Undo visitors' rule changes on a timer, so the public Promote / Demote
# cannot leave the demo stripped for everyone after them (ADR 0025).
from src import rule_restore  # noqa: E402

if rule_restore.start(v2_client):
    print(f"Rule restore running every {rule_restore.interval_seconds()}s")

cache_versions.init(aito)
if cache_watch.start():
    print(f"Cache watcher polling every {cache_watch.interval_seconds()}s")
precompute_store.init(aito)

_PROJECT_ROOT = Path(__file__).resolve().parent.parent


# Importing this module starts two background warmups that call Aito.
# That is right for a server and wrong for anything that only wants the
# route functions -- a test importing src.app would open connections to a
# shared instance. Same shape as CACHE_WATCH_SECONDS=0.
_SKIP_WARMUP = os.environ.get("AITO_SKIP_STARTUP_WARMUP", "") not in ("", "0")


def _warm_aito_tables():
    """Take the cold-load cost off the first user's path.

    Aito lazily loads tables on first query; help_impressions in
    particular goes 12s → 14ms after the first hit. We fire one
    cheap _search per live-queried table on startup so a real
    visitor doesn't watch a 12s spinner. See
    docs/notes/aito-perf-findings.md.
    """
    import threading

    if _SKIP_WARMUP:
        return

    def go():
        if not aito.check_connectivity():
            return
        for table in ("help_impressions", "help_articles", "customers"):
            try:
                aito.search(table, {}, limit=1)
            except Exception as e:
                print(f"warm-table {table}: {e}")

    threading.Thread(target=go, daemon=True).start()


_warm_aito_tables()


def _warm_top_customers():
    """Warm cache for top customers on startup.

    Skipped entirely when data/precomputed/ contains any customer
    folder — precomputed JSON serves as the warm layer.
    """
    if _SKIP_WARMUP:
        return
    if (_PROJECT_ROOT / "data" / "precomputed").is_dir() and any(
        (_PROJECT_ROOT / "data" / "precomputed").iterdir()
    ):
        print("Precomputed data found — skipping cache warmup.")
        return

    import threading
    from concurrent.futures import ThreadPoolExecutor

    def warm():
        if not aito.check_connectivity():
            return
        # Get all customers, pick top 5 by invoice count
        try:
            r = aito.search("customers", {}, limit=300)
            top_customers = sorted(r.get("hits", []), key=lambda c: -c.get("invoice_count", 0))[:5]
        except Exception as e:
            print(f"warmup: cannot list customers: {e}")
            return

        # Warm top 3 deeply (all views), customers 4-5 fast only
        with ThreadPoolExecutor(max_workers=5) as pool:
            futures = []
            for i, cust in enumerate(top_customers):
                deep = i < 3
                futures.append(pool.submit(warm_tenant, cust["customer_id"], deep))
            for f in futures:
                f.result()

    threading.Thread(target=warm, daemon=True).start()


_warm_top_customers()

# ── App setup ─────────────────────────────────────────────────────

app = FastAPI(
    title="Predictive Ledger — Aito Demo API",
    version="0.3.0",
)

def _cors_origins() -> list[str]:
    """Origins allowed to call the API cross-origin, from CORS_ORIGINS.

    Comma-separated; unset or empty means none. The frontend is served by
    this app (and proxied through Next.js in development), so its requests
    are same-origin and need no CORS headers at all. A wildcard here let any
    other site's script read the API's answers from a visitor's browser.
    """
    return [o.strip() for o in os.environ.get("CORS_ORIGINS", "").split(",") if o.strip()]


app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins(),
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["X-Aito-Ms", "X-Aito-Calls", "X-Aito-Ops"],
)


@app.middleware("http")
async def aito_latency_middleware(request: Request, call_next):
    """Tag each /api response with the time spent in Aito calls.

    A contextvar accumulator collects per-Aito-call ms inside
    `AitoClient._request`; this middleware reads it after the
    handler runs and exposes the total + count via two response
    headers. Frontend uses these to render a topbar latency
    badge — the demo's persistent answer to "is the predictive
    layer actually fast?". Endpoints that don't hit Aito set no
    headers (and the frontend skips them).
    """
    from src.aito_client import aito_call_log
    log: list[tuple[str, float]] = []
    token = aito_call_log.set(log)
    try:
        response = await call_next(request)
    finally:
        aito_call_log.reset(token)
    if log:
        total_ms = sum(ms for _, ms in log)
        response.headers["X-Aito-Ms"] = f"{total_ms:.1f}"
        response.headers["X-Aito-Calls"] = str(len(log))
        # Per-call breakdown for the latency overlay. Format:
        # "_predict:28.4,_relate:142.0,_search:11.2".
        # Path → op: "/_predict" → "_predict"; "/data/x/file" → "data:x:file".
        def _op_label(path: str) -> str:
            return path.lstrip("/").replace("/", ":")
        response.headers["X-Aito-Ops"] = ",".join(
            f"{_op_label(p)}:{ms:.1f}" for p, ms in log
        )
    return response


@app.middleware("http")
async def rate_limit_middleware(request: Request, call_next):
    if request.url.path.startswith("/api/"):
        client_ip = request.client.host if request.client else "unknown"
        if not check_rate_limit(client_ip):
            return JSONResponse(status_code=429, content={"error": "Rate limit exceeded."})
    return await call_next(request)


@app.middleware("http")
async def validate_customer_middleware(request: Request, call_next):
    """Reject requests with an empty or unknown customer_id with 400.

    Per CLAUDE.md prime directive #2 -- never silently coerce or
    discard unexpected data. A frontend bug that drops customer_id
    should surface immediately, not show "no invoices" for 30
    seconds.
    """
    if request.url.path.startswith("/api/") and "customer_id" in request.query_params:
        cid = request.query_params.get("customer_id", "")
        if not cid:
            return JSONResponse(
                status_code=400,
                content={"error": "customer_id query parameter is required and must be non-empty"},
            )
        problem = _unknown_customer_error(cid)
        if problem:
            return JSONResponse(status_code=400, content={"error": problem})
    return await call_next(request)


def _unknown_customer_error(cid: str) -> str | None:
    """The roster check shared by query and body customer ids."""
    known = _load_known_customers()
    if known and cid not in known:
        return f"unknown customer_id: {cid!r}"
    return None


def _check_body_customer_id(body: dict) -> None:
    """The middleware's customer_id check, for an id sent in a JSON body.

    The middleware only sees query parameters. A body id must also be a
    string: a JSON object such as {"$not": "x"} would otherwise pass a
    truthiness check and reach the Aito `where` as an operator, matching
    every other tenant. A missing or empty id is left to the route, which
    knows whether it needs one.
    """
    if "customer_id" not in body:
        return
    cid = body["customer_id"]
    if cid is not None and not isinstance(cid, str):
        raise HTTPException(400, "customer_id must be a string")
    if cid:
        problem = _unknown_customer_error(cid)
        if problem:
            raise HTTPException(400, problem)


# ── Health / keep-warm ────────────────────────────────────────────

@app.get("/health")
@app.get("/healthz")
def healthz():
    """Cheap liveness check for keep-warm pingers and aito-demo-server health.

    Azure App Service idles containers to zero after ~20 min of no
    traffic; the cold-start (~10 s) is the dominant first-paint
    latency on the deployed demo. Hitting /health on a 4-minute
    cron from a free uptime service keeps the instance warm without
    triggering any Aito calls.

    Exposes both /health (the convention shared across all aito-demo-server
    demos so nginx per-demo health proxies work uniformly) and /healthz
    (preserved for any existing pingers).
    """
    return {"ok": True, "roster_count": len(_load_known_customers()),
            "l2": cache.l2_health()}


# ── Customer list ─────────────────────────────────────────────────

@app.post("/api/cache/invalidate")
def cache_invalidate(x_admin_token: str | None = Header(default=None)):
    """Drop the in-process caches so a rebuilt precompute becomes visible.

    Without this the only way to pick up `./do precompute-v2` output was a
    redeploy, because L1 is pinned for the process lifetime. The policy and
    the cache handling live in `src/admin_ops.py`; this is just the route.
    See ADR 0022.
    """
    try:
        admin_ops.check_admin_token(x_admin_token)
    except admin_ops.AdminDisabled:
        raise HTTPException(status_code=404, detail="Not Found") from None
    except admin_ops.AdminForbidden:
        raise HTTPException(
            status_code=401, detail="Invalid or missing X-Admin-Token") from None

    return {"invalidated": True, **admin_ops.drop_in_process_caches()}


@app.get("/api/cache/status")
def cache_status(customer_id: str = Query(...)):
    """Check whether a customer's data is precomputed (instant) or
    will fall back to live Aito (slow)."""
    return {
        "customer_id": customer_id,
        "invoices_warm": (
            precomputed.has(customer_id, "invoices_pending")
            or cache.get(page_cache_key("invoices", customer_id)) is not None
        ),
        "quality_warm": (
            precomputed.has(customer_id, "quality_overview")
            or cache.get(page_cache_key("quality", customer_id)) is not None
        ),
        "matching_warm": (
            precomputed.has(customer_id, "matching_pairs")
            or cache.get(page_cache_key("matching", customer_id)) is not None
        ),
        "rules_warm": (
            precomputed.has(customer_id, "rules_candidates")
            or cache.get(page_cache_key("rules", customer_id)) is not None
        ),
        "anomalies_warm": (
            precomputed.has(customer_id, "anomalies_scan")
            or cache.get(page_cache_key("anomalies", customer_id)) is not None
        ),
        "l2": cache.l2_health(with_last_error=False),
    }


@app.get("/api/cache/warm_customers")
def warm_customers():
    """Customer ids whose views are precomputed (instant load).

    Drives the dot indicator in the customer dropdown so an evaluator
    can see at a glance which customers will be fast — and, more to the
    point, which will not: an un-precomputed tenant costs 9 s on the
    invoice list and over three minutes on payment matching.

    Asks the precompute STORE, not the filesystem. Reading
    `data/precomputed/*/` was wrong in both directions. The deployed
    image ships no per-customer JSON at all (gitignored, only the two
    cross-tenant files are committed), so in production every tenant
    showed cold including the ones that are instant. And under v2 the
    local tree is the v1 one, so a developer saw green dots for tenants
    with no v2 precompute whatsoever — a green light onto a 3-minute
    hang, which is worse than no light.

    The store is namespaced, so this answers for whichever generation
    the app is actually running.
    """
    prefix = f"{precompute_store.namespace()}cust:"
    try:
        rows = aito.search(
            "precompute_entries", {"name": {"$startsWith": prefix}}, limit=2000,
        ).get("hits", [])
    except AitoError:
        return {"customer_ids": []}
    # Strip the prefix before splitting: the customer id is the first
    # segment AFTER it, and the prefix itself is one segment longer on
    # v2 ("v2:cust:CUST-0000:view" vs "cust:CUST-0000:view"). Indexing
    # the un-stripped key works on exactly one generation.
    ids = sorted({
        rest.split(":")[0]
        for rest in (
            r.get("name", "")[len(prefix):]
            for r in rows
            if r.get("name", "").startswith(prefix)
        )
        if ":" in rest
    })
    return {"customer_ids": ids}


_KNOWN_CUSTOMER_IDS: set[str] | None = None


def _load_known_customers() -> set[str]:
    """Cache the list of valid customer ids so the validator doesn't
    hit Aito on every request."""
    global _KNOWN_CUSTOMER_IDS
    if _KNOWN_CUSTOMER_IDS is None:
        _KNOWN_CUSTOMER_IDS = load_roster(
            Path(__file__).resolve().parent.parent / "data" / "customers.json")
    return _KNOWN_CUSTOMER_IDS


@app.get("/api/customers")
def list_customers():
    """List all customers with their sizes."""
    try:
        result = v2_client.search("customers", {}, limit=300)
        customers = result.get("hits", [])
        # Sort by invoice_count descending
        customers.sort(key=lambda c: c.get("invoice_count", 0), reverse=True)
        return {"customers": customers, "total": len(customers)}
    except AitoError as exc:
        return {"error": public_demo.error_text(exc)}


# ── Per-customer endpoints ────────────────────────────────────────

@app.get("/api/demo/today")
def demo_today_endpoint():
    """The demo's frozen 'today'. Frontend uses this for all date math."""
    from src.date_window import demo_today
    return {"date": demo_today().isoformat()}


@app.get("/api/nav/badges")
def nav_badges(customer_id: str = Query(...)):
    """Counts shown on left-nav items.

    Follows each page down the same path the page takes -- precomputed
    payload, then the cache its live compute writes -- so the badge and
    the page cannot disagree. `null` where neither exists: the page will
    compute real numbers, and a badge of 0 beside them reads as "nothing
    to do here", the one wrong answer that looks deliberate.
    """
    inv = badge_metrics(customer_id, "invoices_pending", page_cache_key("invoices", customer_id))
    match = badge_metrics(customer_id, "matching_pairs", page_cache_key("matching", customer_id))
    anom = badge_metrics(customer_id, "anomalies_scan", page_cache_key("anomalies", customer_id))

    return {
        "invoices": inv.get("review_count", 0) if inv is not None else None,
        "matching": match.get("unmatched", 0) if match is not None else None,
        "anomalies": anom.get("high", 0) if anom is not None else None,
    }


@app.get("/api/health")
def health():
    from src.rate_limit import DEMO_MODE, MAX_REQUESTS
    cached = cache.get("health")
    if cached:
        if public_demo.ENABLED:
            # The entry may have been written by a non-public process sharing
            # the cache table.
            cached = {k: v for k, v in cached.items() if k != "aito_url"}
        return cached
    # The client the pages answer from: v2 in v2 mode, else the v1 one.
    connected = v2_client.check_connectivity()
    result = {
        "status": roster_status(_load_known_customers()),
        "roster_count": len(_load_known_customers()),
        "aito_connected": connected,
        "demo_mode": DEMO_MODE,
        "rate_limit_per_minute": MAX_REQUESTS,
    }
    if not public_demo.ENABLED:
        # Which instance this is matters to a developer, not to a stranger.
        result["aito_url"] = config.aito_api_url
    # Deliberately NOT stretched by _ttl(): this is a liveness probe that
    # reports aito_connected, so a stale "connected" would mask an outage.
    cache.set("health", result, ttl=60)
    return result


def _store_unless_aito_failed(key: str, compute, **cache_kwargs):
    """Compute a page and cache it, unless an Aito call failed while computing it.

    The services catch `AitoError` and return what they could, often all
    zeros. Stored, that would show an outage to every visitor until it
    expired (td-20261105161953190031). The visitor who hit the failure gets
    the same answer either way.
    """
    with watching_aito() as failures:
        result = compute()
    if failures:
        print(f"cache: not storing {key}: {len(failures)} Aito call(s) failed, first: {failures[0][:200]}")
    else:
        cache.set(key, result, **cache_kwargs)
    return result


def warm_tenant(cid: str, deep: bool = False) -> None:
    """Fill one tenant's page caches at startup; deep adds matching, anomalies and rules."""
    from concurrent.futures import ThreadPoolExecutor
    from src.invoice_service import predict_invoice, compute_metrics
    try:
        mined = _store_unless_aito_failed(page_cache_key("mined_rules", cid),
                                          lambda: routing_rules(v2_client, cid),  # promoted rules route (ADR 0025)
                                          ttl=_ttl(1800))

        def invoices_page():
            result = v2_client.search("invoices", {"customer_id": cid}, limit=20)
            with ThreadPoolExecutor(max_workers=8) as pool:
                preds = list(pool.map(
                    in_this_context(lambda inv: predict_invoice(v2_client, {**inv, "customer_id": cid}, rules=mined)),
                    result.get("hits", []),
                ))
            return {"invoices": [p.to_dict() for p in preds], "metrics": compute_metrics(preds)}

        _store_unless_aito_failed(page_cache_key("invoices", cid), invoices_page)
        _store_unless_aito_failed(page_cache_key("quality", cid),
                                  lambda: get_quality_overview(v2_client, customer_id=cid))
        if deep:
            _match_and_cache(cid)
            _store_unless_aito_failed(page_cache_key("anomalies", cid), lambda: scan_all(v2_client, customer_id=cid))
            _store_unless_aito_failed(page_cache_key("rules", cid), lambda: mine_rules(v2_client, customer_id=cid))
            print(f"  {cid}: warmed (deep)")
        else:
            print(f"  {cid}: warmed (fast)")
    except Exception as e:
        print(f"  {cid} error: {e}")


@app.get("/api/invoices/by_vendor")
def invoices_by_vendor(
    customer_id: str = Query(...),
    vendor: str = Query(...),
    limit: int = 12,
):
    """Recent invoices from one vendor for one customer.

    Drives the "History" tab of the Invoices detail panel — shows
    the user the historical pattern Aito learned from when ranking
    GL codes for this vendor.
    """
    from src.date_window import shift_iso
    try:
        result = v2_client.search(
            "invoices",
            {"customer_id": customer_id, "vendor": vendor},
            limit=limit,
        )
    except AitoError as exc:
        return {"invoices": [], "error": public_demo.error_text(exc)}

    rows = []
    for hit in result.get("hits", []):
        rows.append({
            "invoice_id": hit.get("invoice_id"),
            "invoice_date": shift_iso(hit.get("invoice_date")),
            "amount": hit.get("amount"),
            "category": hit.get("category"),
            "gl_code": hit.get("gl_code"),
            "approver": hit.get("approver"),
            "vat_pct": hit.get("vat_pct"),
        })
    rows.sort(key=lambda r: r.get("invoice_date") or "", reverse=True)
    return {"invoices": rows}


@app.get("/api/invoices/raw")
def invoices_raw(customer_id: str = Query(...), per_page: int = 20):
    """Bare invoice list — no predictions. Fast (~200ms vs ~10s).

    Used to paint the table structure immediately while the heavier
    /api/invoices/pending endpoint computes predictions in the
    background. Progressive rendering: structure first, then values.
    """
    from src.date_window import shift_iso
    try:
        result = v2_client.search("invoices", {"customer_id": customer_id}, limit=per_page)
    except AitoError as exc:
        return {"invoices": [], "error": public_demo.error_text(exc)}

    rows = []
    for hit in result.get("hits", []):
        rows.append({
            "invoice_id": hit.get("invoice_id"),
            "vendor": hit.get("vendor"),
            "amount": hit.get("amount"),
            "invoice_date": shift_iso(hit.get("invoice_date")),
            "due_days": hit.get("due_days"),
            "vat_pct": hit.get("vat_pct"),
            # Placeholder fields so the UI can render rows
            "approver": None,
            "approver_confidence": 0,
            "gl_code": None,
            "gl_label": None,
            "gl_confidence": 0,
            "source": "review",
            "confidence": 0,
            "gl_alternatives": [],
            "approver_alternatives": [],
        })
    return {"invoices": rows}


@app.get("/api/invoices/pending")
def invoices_pending(customer_id: str = Query(...), page: int = 1, per_page: int = 20):
    """Predict GL code and approver for pending invoices.

    Serves data/precomputed/{customer_id}/invoices_pending.json when
    present (hosted demo), falls back to a live Aito compute otherwise
    (dev workflow).
    """
    pre = precomputed.load(customer_id, "invoices_pending")
    if pre is not None:
        data = pre
    else:
        cache_key = page_cache_key("invoices", customer_id)
        data = cache.get(cache_key)
        if data is None:
            with cache.compute_lock(cache_key):
                data = cache.get_local(cache_key)
                if data is None:
                    try:
                        result = v2_client.search("invoices", {"customer_id": customer_id}, limit=per_page)
                        sample_invoices = result.get("hits", [])
                    except AitoError:
                        return {"invoices": [], "metrics": {}, "error": "Could not fetch invoices"}

                    rules_key = page_cache_key("mined_rules", customer_id)
                    rules = cache.get(rules_key)
                    if rules is None:
                        with cache.compute_lock(rules_key):
                            rules = cache.get_local(rules_key)
                            if rules is None:
                                rules = _store_unless_aito_failed(
                                    rules_key, lambda: routing_rules(v2_client, customer_id),  # promoted rules route (ADR 0025)
                                    ttl=_ttl(1800))

                    from concurrent.futures import ThreadPoolExecutor
                    from src.invoice_service import predict_invoice

                    def invoices_page():
                        with ThreadPoolExecutor(max_workers=8) as pool:
                            predictions = list(pool.map(
                                in_this_context(lambda inv: predict_invoice(
                                    v2_client, {**inv, "customer_id": customer_id}, rules=rules)),
                                sample_invoices,
                            ))
                        return {"invoices": [p.to_dict() for p in predictions],
                                "metrics": compute_metrics(predictions)}

                    data = _store_unless_aito_failed(cache_key, invoices_page, ttl=_ttl(300))

    invoices = data.get("invoices", [])
    total = len(invoices)
    start = (page - 1) * per_page
    end = start + per_page

    return {
        "invoices": invoices[start:end],
        "metrics": data.get("metrics", {}),
        "pagination": {"page": page, "per_page": per_page, "total": total},
    }


def _match_and_cache(customer_id: str, ttl: int = cache.DEFAULT_TTL) -> dict:
    """Run the matcher, cache the pairs and, separately, how to explain them.

    The explain contexts hold each payment's open ledger as it stood when
    that payment was ranked. They never reach the client: the page does
    not render them, and the point of ranking without `$why`
    (td-20260909115133919692) is to stop shipping bytes nobody opens.

    Both entries get the SAME ttl, or the page could outlive the only
    record of how its matches were made. `ttl` defaults to the cache's
    own default because the keep-warm pass wants the long one.
    """
    result = match_all(v2_client, customer_id=customer_id, include_explain_contexts=True,
                       raise_on_unavailable=True)
    cache.set(page_cache_key("matching_ctx", customer_id),
              result.pop("explain_contexts", {}), ttl=ttl, local_only=True)
    cache.set(page_cache_key("matching", customer_id), result, ttl=ttl)
    return result


@app.get("/api/matching/pairs")
def matching_pairs(customer_id: str = Query(...)):
    """Match bank transactions to invoices for a customer."""
    pre = precomputed.load(customer_id, "matching_pairs")
    if pre is not None:
        return pre
    cache_key = page_cache_key("matching", customer_id)
    cached = cache.get(cache_key)
    if cached:
        return cached
    return _pair_once(customer_id, cache_key)


# How long a visitor queues behind another visitor's pairing of the same
# tenant before computing for itself. A pairing can take minutes on the shared
# instance; without a bound the queue would hold a threadpool worker per
# waiter and starve every other tenant.
PAIRING_WAIT_SECONDS = 10.0

# Per tenant: which attempt is running and how the last one failed. A failure
# is shared only with the requests that were WAITING on that attempt; anyone
# arriving after it finished computes afresh, as they would without the lock.
_pairing_attempts: dict[str, dict] = {}
_pairing_mutex = threading.Lock()


def _pair_once(customer_id: str, cache_key: str) -> dict:
    """Pair a tenant's payments, sharing one run between concurrent visitors.

    Per tenant: another tenant's visitors never queue here. This does not stop
    /api/matching/explain's rebuild or the keep-warm pass from running
    match_all alongside, which take their own locks.
    """
    with _pairing_mutex:
        attempt = _pairing_attempts.setdefault(
            cache_key, {"number": 0, "running": False, "failure": None})
        waiting_on = attempt["number"] if attempt["running"] else None
    lock = cache.compute_lock(cache_key)
    held = lock.acquire(timeout=PAIRING_WAIT_SECONDS)
    my_number = None
    try:
        if held:
            cached = cache.get_local(cache_key)
            if cached:
                return cached
            with _pairing_mutex:
                failure = attempt["failure"]
                if waiting_on is not None and failure and failure[0] == waiting_on:
                    if failure[2]:
                        return empty_matching()   # Aito was down: same page, no new attempt
                    raise HTTPException(
                        status_code=503,
                        detail=f"payment matching failed moments ago: {failure[1]}")
                attempt["number"] += 1
                attempt["running"] = True
                my_number = attempt["number"]
        try:
            return _match_and_cache(customer_id, ttl=_ttl(300))
        except Exception as exc:
            unavailable = isinstance(exc, MatchingUnavailable)
            if my_number is not None:
                with _pairing_mutex:
                    shown = public_demo.error_text(exc, f"{type(exc).__name__}: {exc}")
                    attempt["failure"] = (my_number, shown, unavailable)
            if unavailable:
                # Today's page for a pairing Aito could not answer, rendered at
                # the edge and stored nowhere. Whether it should be an error
                # instead is Antti's call.
                return empty_matching()
            raise
    finally:
        if my_number is not None:
            with _pairing_mutex:
                attempt["running"] = False
        if held:
            lock.release()


def _precomputed_matching(customer_id: str) -> dict | None:
    """The precomputed matching page, remembering for a minute that there is none.

    `precompute_store.get` does not cache a miss, so a tenant without a
    precompute would pay an Aito _search on every explain click just to learn
    that again.
    """
    miss_key = page_cache_key("matching_nopre", customer_id)
    if cache.get(miss_key):
        return None
    page = precomputed.load(customer_id, "matching_pairs")
    if page is None:
        cache.set(miss_key, True, ttl=60, local_only=True)
    return page


@app.get("/api/matching/explain")
def matching_explain(customer_id: str = Query(...), transaction_id: str = Query(...),
                     invoice_id: str = Query(...)):
    """Why this invoice? -- for the row the user expanded, and only that row.

    `invoice_id` is the invoice the ROW is showing, and it is required.
    A page served from a precompute carries its explanations inline and
    is answered from the page. A live page ships none, and its contexts
    are process-local; when they are gone the pairing is re-run, which can
    choose a different invoice than the row if the ledger moved in
    between. Answering anyway would decompose one invoice's $p under
    another's heading, so a disagreement is a 409. A wrong invoice_id or an
    unknown payment is answered from the served page and never recomputes.

    The ranking asks which invoice settles the payment and nothing else.
    An explanation costs Aito a decomposition for every candidate in the
    ledger -- 30 of them, to render one -- which was 93% of the pairs
    payload (74.6 KiB against 5.1 KiB, measured on CUST-0000).

    This re-issues the SAME ranking with `$why` added and reads the chosen
    invoice's explanation out of it. Not a question about the invoice on
    its own: `$why` decomposes `$p` within a candidate domain, so a
    narrower question would explain a number the page never showed.
    """
    explain_key = f"{page_cache_key('matching_why', customer_id)}:{transaction_id}"

    # Settle what can be settled from the page the user is looking at,
    # before any recompute. A wrong invoice_id or an unknown payment
    # costs a lookup, not a pairing; a precomputed page already carries
    # its explanations, so it answers here without touching Aito. The page
    # is checked before the cached explanation: after a rebuild the cache
    # can hold an explanation for the previous pairing for up to an hour.
    page = _precomputed_matching(customer_id) \
        or cache.get(page_cache_key("matching", customer_id))
    if page:
        pair = next((p for p in page.get("pairs", [])
                     if p.get("bank_txn_id") == transaction_id), None)
        if pair is None or pair.get("matched_by") != "aito":
            raise HTTPException(
                status_code=404,
                detail=f"no Aito match to explain for {transaction_id!r}",
            )
        if pair.get("invoice_id") != invoice_id:
            raise HTTPException(
                status_code=409,
                detail=(f"the row shows invoice {invoice_id} but this payment's "
                        f"match on the served page is {pair.get('invoice_id')}"),
            )
        if pair.get("explanation"):
            return {"transaction_id": transaction_id, "invoice_id": invoice_id,
                    "explanation": pair["explanation"]}

    cached = cache.get(explain_key)
    if cached:
        if cached.get("invoice_id") == invoice_id:
            return cached
        if not page:
            # No page to say which is right. Not evicted: the entry is
            # right for the row it was made for, and a visitor's wrong
            # invoice_id must not cost the real row its cache.
            raise HTTPException(
                status_code=409,
                detail=(f"the row shows invoice {invoice_id} but the cached "
                        f"explanation is for {cached.get('invoice_id')}"),
            )
        # The page agrees with the request, so the cached entry is the
        # stale one: fall through and recompute over it.

    contexts_key = page_cache_key("matching_ctx", customer_id)
    contexts = cache.get(contexts_key)
    if contexts is None:
        # The contexts are process-local, so they are missing after a
        # restart, on another instance, or once the TTL lapsed under an
        # open page. Rebuilding is correct, just slower -- and concurrent
        # asks share one rebuild instead of each running the pairing.
        with cache.compute_lock(contexts_key):
            contexts = cache.get_local(contexts_key)
            if contexts is None:
                try:
                    _match_and_cache(customer_id, ttl=_ttl(300))
                except MatchingUnavailable:
                    pass   # nothing to explain from: the lookup below says 404
                contexts = cache.get(contexts_key) or {}

    context = contexts.get(transaction_id)
    if context is None:
        # Either the payment was matched by its reference, which needs no
        # prediction, or it is not in this customer's current pairing.
        raise HTTPException(
            status_code=404,
            detail=f"no Aito match to explain for {transaction_id!r}",
        )

    try:
        factors = explain_match(
            v2_client,
            context["txn"],
            context["open_invoices"],
            context["invoice_id"],
            context.get("ranked_invoice_id"),
            context.get("model_p", 0.0),
            expected_invoice_id=invoice_id,
        )
    except ValueError as exc:
        # The pairing and the ranking disagree -- the data moved under a
        # cached match. Saying so beats explaining the wrong invoice.
        raise HTTPException(status_code=409, detail=str(exc)) from None

    payload = {
        "transaction_id": transaction_id,
        "invoice_id": context["invoice_id"],
        "explanation": factors,
    }
    cache.set(explain_key, payload, ttl=_ttl(300))
    return payload


# ── Rule governance (ADR 0025) ────────────────────────────────────
#
# Mining proposes; promotion activates. These three calls are shaped around
# the governance act, not around GL codes -- a rule is {conditions, target}
# -- so the agent demo's governance view can mirror them unchanged.
#
# Public and rate-limited like the demo's other writes (form-fill submit,
# rule snapshot). Every public change is recorded as "demo user": nothing
# here authenticates a name, so accepting one from the body would put an
# unverified claim in the audit record -- and would let a change hide from
# the hourly restore, which looks for exactly that attribution.
PUBLIC_ACTOR = "demo user"

def _require_rule(body: dict) -> dict:
    _check_body_customer_id(body)
    rule = body.get("rule") or {}
    conditions, target = rule.get("conditions"), rule.get("target")
    if not (isinstance(conditions, list) and conditions
            and all(isinstance(c, dict) and c.get("field") and "value" in c for c in conditions)):
        raise HTTPException(400, "rule.conditions must be a non-empty list of {field, value}")
    if not (isinstance(target, dict) and target.get("field") and "value" in target):
        raise HTTPException(400, "rule.target must be {field, value}")
    if not body.get("customer_id"):
        raise HTTPException(400, "customer_id is required")
    return rule


@app.post("/api/rules/promote")
def rules_promote(body: dict):
    """Make a rule active. Returns the revision written: the audit record."""
    from src import rule_governance
    rule = _require_rule(body)
    support = body.get("support") or {}
    if not (isinstance(support.get("match"), int) and isinstance(support.get("total"), int)
            and 0 < support["match"] <= support["total"]):
        raise HTTPException(400, "support must be {match, total} with 0 < match <= total")
    revision = rule_governance.promote(
        v2_client, body["customer_id"], rule, support,
        reason=str(body.get("reason") or "promoted from review"),
        changed_by=PUBLIC_ACTOR,
        approver=body.get("approver"), lift=body.get("lift"),
    )
    rule_governance.refresh_governed_views(body["customer_id"])
    return {"revision": revision}


@app.post("/api/rules/demote")
def rules_demote(body: dict):
    """Stop a rule routing. 409 when it is not currently active."""
    from src import rule_governance
    rule = _require_rule(body)
    try:
        revision = rule_governance.demote(
            v2_client, body["customer_id"], rule,
            reason=str(body.get("reason") or "demoted from review"),
            changed_by=PUBLIC_ACTOR,
        )
    except rule_governance.RuleNotActive as exc:
        raise HTTPException(409, str(exc)) from None
    rule_governance.refresh_governed_views(body["customer_id"])
    return {"revision": revision}


@app.post("/api/rules/reset")
def rules_reset(customer_id: str = Query(...)):
    """Put this tenant's rules back to the seeded demo state, now.

    The same restore also runs hourly on its own (src/rule_restore.py), so
    one visitor's demotions never outlast the hour for everyone else.
    """
    from src import rule_governance
    changed = rule_governance.restore_seed(v2_client, customer_id, changed_by="reset")
    if changed:
        rule_governance.refresh_governed_views(customer_id)
    return {"events_written": changed}


@app.get("/api/rules/active")
def rules_active(customer_id: str = Query(...)):
    """The rules in force for a tenant, as revision rows."""
    from src import rule_governance
    return {"rules": rule_governance.active_rules(v2_client, customer_id)}


@app.get("/api/rules/drilldown")
def rules_drilldown(
    customer_id: str = Query(...),
    clauses: str = Query(..., description="JSON list of {field, value} — the rule's AND-conjunction"),
    target_value: str = Query(...),
    target_field: str = Query("gl_code", description="the output the rule predicts (gl_code or approver)"),
):
    """Return invoices matching a conjunction rule's left-hand side,
    marked by whether they agree with the rule's predicted output value.

    `clauses` is the discovered `$and` conjunction (from
    `/api/rules/candidates`), serialized as JSON. Every clause is ANDed
    into the where, so the drill-down lists exactly the rows the rule
    fires on — the same set the rule's exact support was counted over.

    We fetch the *exceptions* explicitly (clauses where `target_field`
    differs) rather than relying on a single capped sample, so a
    98%-precision rule shows all its disagreements — the support ratio is
    auditable, not just asserted. `counts` returns the exact totals.
    """
    try:
        parsed = json.loads(clauses)
    except (ValueError, TypeError) as exc:
        return {"invoices": [], "error": f"Invalid clauses payload: {exc}"}
    if not isinstance(parsed, list) or not parsed:
        return {"invoices": [], "error": "clauses must be a non-empty JSON list"}

    clause_where = {"customer_id": customer_id}
    for clause in parsed:
        clause_where[clause["field"]] = clause["value"]

    from src.date_window import shift_iso

    def to_row(hit: dict) -> dict:
        return {
            "invoice_id": hit.get("invoice_id"),
            "vendor": hit.get("vendor"),
            "vendor_country": hit.get("vendor_country"),
            "amount": hit.get("amount"),
            "gl_code": hit.get("gl_code"),
            "approver": hit.get("approver"),
            "category": hit.get("category"),
            "amount_band": hit.get("amount_band"),
            "cost_centre": hit.get("cost_centre"),
            "payment_method": hit.get("payment_method"),
            "due_days": hit.get("due_days"),
            "description": hit.get("description"),
            "invoice_date": shift_iso(hit.get("invoice_date")),
            "target_actual": hit.get(target_field),
            "matched_rule": hit.get(target_field) == target_value,
        }

    try:
        # All exceptions (where the predicted output differs), then a
        # sample of agreeing rows. Exact totals come from count-only
        # searches so the modal shows the same ratio as the rule headline.
        disagree = v2_client.search(
            "invoices", {**clause_where, target_field: {"$not": target_value}}, limit=50
        )
        agree = v2_client.search("invoices", {**clause_where, target_field: target_value}, limit=25)
        total = int(v2_client.search("invoices", clause_where, limit=0).get("total", 0))
        match_total = int(agree.get("total", 0))
    except AitoError as exc:
        return {"invoices": [], "error": public_demo.error_text(exc)}

    invoices = [to_row(h) for h in disagree.get("hits", [])] + [
        to_row(h) for h in agree.get("hits", [])
    ]
    # Disagreements first, then by date.
    invoices.sort(key=lambda i: (i["matched_rule"], i.get("invoice_date") or ""))
    return {
        "invoices": invoices,
        "counts": {
            "match": match_total,
            "total": total,
            "disagree": total - match_total,
        },
    }


@app.get("/api/rules/diagnose")
def rules_diagnose(
    customer_id: str = Query(...),
    clauses: str = Query(..., description="JSON list of {field, value} — the rule's AND-conjunction"),
    target_field: str = Query(...),
    target_value: str = Query(...),
):
    """Explain a rule's exceptions: relate its remaining input features to
    its output, within the rule's matched population (ADR 0015).

    Returns the feature values that mark the exceptions vs the agreements,
    and an optional "add clause X" refinement suggestion.
    """
    try:
        parsed = json.loads(clauses)
    except (ValueError, TypeError) as exc:
        return {"error": f"Invalid clauses payload: {exc}"}
    if not isinstance(parsed, list) or not parsed:
        return {"error": "clauses must be a non-empty JSON list"}

    from src.rulemining_service import diagnose_rule
    return diagnose_rule(v2_client, customer_id, parsed, target_field, target_value)


@app.get("/api/rules/candidates")
def rules_candidates(customer_id: str = Query(...)):
    """Mine rule candidates for a customer."""
    pre = precomputed.load(customer_id, "rules_candidates")
    if pre is not None:
        return pre
    cache_key = page_cache_key("rules", customer_id)
    cached = cache.get(cache_key)
    if cached:
        return cached
    result = _store_unless_aito_failed(cache_key, lambda: mine_rules(v2_client, customer_id=customer_id), ttl=_ttl(300))
    return result


@app.get("/api/anomalies/scan")
def anomalies_scan(customer_id: str = Query(...)):
    """Scan invoices for anomalies for a customer."""
    pre = precomputed.load(customer_id, "anomalies_scan")
    if pre is not None:
        return pre
    cache_key = page_cache_key("anomalies", customer_id)
    cached = cache.get(cache_key)
    if cached:
        return cached
    result = _store_unless_aito_failed(cache_key, lambda: scan_all(v2_client, customer_id=customer_id), ttl=_ttl(300))
    return result


def _cfo_invoices(customer_id: str) -> list[dict]:
    """The tenant's invoices for the CFO view, cached in this process only.

    Up to 16,000 rows per tenant: too large for the shared cache table.
    """
    from src.cfo_report import tenant_invoices
    key = page_cache_key("cfo_invoices", customer_id)
    cached = cache.get(key)
    if cached is None:
        cached = tenant_invoices(v2_client, customer_id)
        cache.set(key, cached, ttl=_ttl(600), local_only=True)
    return cached


_MONTH = re.compile(r"\d{4}-(0[1-9]|1[0-2])")


def _require_month(month: str) -> None:
    if not _MONTH.fullmatch(month):
        raise HTTPException(400, f"month must be YYYY-MM, got {month!r}")


@app.get("/api/cfo/report")
def cfo_report(customer_id: str = Query(...), month: str | None = None):
    """The CFO spend view for one tenant and month (ADR 0033, steps 1-3)."""
    from src.cfo_report import build_report
    if month is not None:
        _require_month(month)
    key = derived_key("cfo_report", customer_id, month or "latest")
    cached = cache.get(key)
    if cached:
        return cached
    try:
        # The lift column only on the v2 API; see cfo_report.LIFT_NEEDS_V2.
        result = build_report(v2_client, customer_id, month, invoices=_cfo_invoices(customer_id),
                              with_lift=_use_v2)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None
    except (AitoError, RuntimeError) as exc:
        return {"error": public_demo.error_text(exc)}
    cache.set(key, result, ttl=_ttl(600), local_only=True)
    return result


@app.get("/api/cfo/margin")
def cfo_margin(customer_id: str = Query(...), month: str = Query(...)):
    """The rolling 3-month margin card; until the step-2 books are loaded it says so, with no number."""
    from src.margin_report import margin_card
    _require_month(month)
    key = derived_key("cfo_margin", customer_id, month)
    cached = cache.get(key)
    if cached:
        return cached
    try:
        result = margin_card(v2_client, customer_id, month)
    except RuntimeError as exc:
        return {"available": False, "reason": public_demo.error_text(exc)}
    if result["available"]:
        cache.set(key, result, ttl=_ttl(600), local_only=True)
    return result


@app.get("/api/cfo/lines")
def cfo_lines(customer_id: str = Query(...), month: str = Query(...),
              field: str = Query(...), key: str = Query(...)):
    """The lines behind one driver, each checked, and the euros at stake (steps 4-5).

    The scan is cached; the override join is not. A line corrected after the
    scan must lose its $why on the very next request.
    """
    from src.cfo_lines import overridden_invoice_ids
    from src.cfo_report import scan_driver_lines, with_overrides
    _require_month(month)
    cache_key = derived_key("cfo_lines", customer_id, month, field, key)
    try:
        scanned = cache.get(cache_key)
        if not scanned:
            scanned = scan_driver_lines(v2_client, customer_id, month, field, key,
                                        invoices=_cfo_invoices(customer_id))
            cache.set(cache_key, scanned, ttl=_ttl(600), local_only=True)
        return with_overrides(scanned, overridden_invoice_ids(v2_client, customer_id))
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None
    except (AitoError, RuntimeError) as exc:
        return {"error": public_demo.error_text(exc)}


IC_NOT_LOADED = ("the intercompany data is not loaded (ADR 0036: data/generate_groups.py writes it; "
                 "loading it into Aito is a separate step)")


@app.get("/api/cfo/groups")
def cfo_groups():
    """The groups of tenants (ADR 0036), with their parent and members."""
    from src.cfo_group import read_all
    if not _use_v2:
        return {"error": "needs the Aito v2 API", "groups": []}
    try:
        rows = read_all(v2_client, "ic_group_members", {})
    except AitoError as exc:
        return {"error": f"{IC_NOT_LOADED}: {public_demo.error_text(exc)}", "groups": []}
    except RuntimeError as exc:
        return {"error": public_demo.error_text(exc), "groups": []}
    groups: dict[str, dict] = {}
    for r in rows:
        g = groups.setdefault(r["group_id"], {"group_id": r["group_id"], "parent": None, "members": []})
        g["members"].append(r["customer_id"])
        if r["role"] == "parent":
            g["parent"] = r["customer_id"]
    return {"groups": sorted(groups.values(), key=lambda g: g["group_id"])}


@app.get("/api/cfo/group/ic")
def cfo_group_ic(group_id: str = Query(...), month: str = Query(...)):
    """A group's intercompany lines for a month: pairs, $p, auto or a person, the reason."""
    from src.cfo_group import build_ic_view
    _require_month(month)
    if not _use_v2:
        # The pair-scoring query is verified on the v2 API only (ADR 0036).
        return {"error": "needs the Aito v2 API"}
    key = derived_key("cfo_group_ic", group_id, month)
    cached = cache.get(key)
    if cached:
        return cached
    try:
        # One load is up to ~150 _predict calls and a full customers read.
        result = build_ic_view(v2_client, group_id, month)
        cache.set(key, result, ttl=_ttl(600), local_only=True)
        return result
    except ValueError as exc:
        raise HTTPException(404, str(exc)) from None
    except AitoError as exc:
        return {"error": f"{IC_NOT_LOADED}: {public_demo.error_text(exc)}"}
    except RuntimeError as exc:
        return {"error": public_demo.error_text(exc)}


@app.get("/api/quality/overview")
def quality_overview(customer_id: str = Query(...)):
    """Quality metrics for a customer."""
    pre = precomputed.load(customer_id, "quality_overview")
    if pre is not None:
        return pre
    cache_key = page_cache_key("quality", customer_id)
    cached = cache.get(cache_key)
    if cached:
        return cached
    result = _store_unless_aito_failed(cache_key, lambda: get_quality_overview(v2_client, customer_id=customer_id), ttl=_ttl(300))
    return result


UNKNOWN_FIELD = "(not a form field)"
FORM_SOURCES = ("predicted", "user")  # what frontend/app/formfill/page.tsx sends


def _public_audit_row(row: dict) -> dict:
    """A logged Form Fill row as the public audit may show it.

    Every visitor of the demo shares the same tenants, and the values in a
    logged row came from whoever submitted it, so the audit shows that a
    field was accepted or overridden, at what confidence and when, but never
    what was typed. A field name is kept only when the form has that field.
    The source is kept only when it is one the form sends (predicted, user).
    """
    return {
        "log_id": row.get("log_id"),
        "field": row.get("field") if row.get("field") in INPUT_FIELDS else UNKNOWN_FIELD,
        "predicted_value": None,
        "user_value": None,
        "values_withheld": True,
        "source": row.get("source") if row.get("source") in FORM_SOURCES else None,
        "confidence": row.get("confidence"),
        "accepted": row.get("accepted"),
        "timestamp": row.get("timestamp"),
    }


@app.get("/api/quality/audit")
def quality_audit(customer_id: str = Query(...), limit: int = 25):
    """Audit log surfaced from the prediction_log table.

    SOX-style evidence: for every Form Fill submission, did the user
    accept Aito's prediction or override it? Returns aggregate
    accept-rate per field plus the N most recent rows.

    On a fresh deployment prediction_log is empty (no Form Fill
    traffic yet). To keep the demo's audit story visible, we
    synthesize audit rows from the existing tables: each override
    becomes an "overridden" row, each routed invoice a sampled
    "accepted" row. A real production deployment would populate
    prediction_log on every formfill/submit.
    """
    # Renamed when the values were withheld: a payload cached under the old
    # key still carries them, and the shared cache outlives a deploy.
    cache_key = derived_key("audit:outcomes", customer_id, limit)
    cached = cache.get(cache_key)
    if cached:
        return cached
    try:
        # Pull recent rows for this customer
        recent = v2_client.search(
            "prediction_log",
            {"customer_id": customer_id},
            limit=200,
        )
    except AitoError as exc:
        return {"error": public_demo.error_text(exc), "rows": [], "by_field": {}, "totals": {}}

    hits = sorted(
        (_public_audit_row(r) for r in recent.get("hits", [])),
        key=lambda r: r.get("timestamp", 0),
        reverse=True,
    )

    if not hits:
        # Synthesize from overrides (overridden) + a sample of routed
        # invoices (accepted). Same shape, same fields, just with
        # synthesized=true so the UI can disclose the source.
        try:
            overrides = v2_client.search("overrides", {"customer_id": customer_id}, limit=80).get("hits", [])
            sample = v2_client.search(
                "invoices",
                {"customer_id": customer_id, "routed": True, "routed_by": "aito"},
                limit=40,
            ).get("hits", [])
        except AitoError:
            overrides, sample = [], []

        import time as _time
        synth: list[dict] = []
        now = int(_time.time())
        for i, ov in enumerate(overrides):
            synth.append({
                "log_id": ov.get("override_id", f"OV-{i}"),
                "customer_id": customer_id,
                "field": ov.get("field", "gl_code"),
                "predicted_value": ov.get("predicted_value"),
                "user_value": ov.get("corrected_value"),
                "source": "predicted",
                "confidence": float(ov.get("confidence_was", 0) or 0),
                "accepted": False,
                "timestamp": now - 86400 * (i + 1),
                "synthesized": True,
            })
        for i, inv in enumerate(sample):
            for field in ("gl_code", "approver"):
                v = inv.get(field)
                if not v:
                    continue
                synth.append({
                    "log_id": f"INV-{inv.get('invoice_id', i)}-{field}",
                    "customer_id": customer_id,
                    "field": field,
                    "predicted_value": v,
                    "user_value": v,
                    "source": "predicted",
                    "confidence": 0.95,
                    "accepted": True,
                    "timestamp": now - 3600 * (i + 1),
                    "synthesized": True,
                })
        hits = sorted(synth, key=lambda r: r["timestamp"], reverse=True)

    # Aggregate per-field acceptance rate
    by_field: dict[str, dict] = {}
    for r in hits:
        field = r.get("field", "?")
        b = by_field.setdefault(field, {"total": 0, "accepted": 0, "overridden": 0})
        b["total"] += 1
        if r.get("accepted"):
            b["accepted"] += 1
        else:
            b["overridden"] += 1
    for f, b in by_field.items():
        b["accept_rate"] = round(b["accepted"] / b["total"], 3) if b["total"] else 0

    totals = {
        "total": len(hits),
        "accepted": sum(b["accepted"] for b in by_field.values()),
        "overridden": sum(b["overridden"] for b in by_field.values()),
    }
    totals["accept_rate"] = (
        round(totals["accepted"] / totals["total"], 3) if totals["total"] else 0
    )

    result = {
        "rows": hits[:limit],
        "by_field": by_field,
        "totals": totals,
    }
    cache.set(cache_key, result, ttl=_ttl(120))
    return result


@app.get("/api/quality/evaluations")
def quality_evaluations(customer_id: str = Query(...)):
    """Run Aito _evaluate on every prediction task (parallel)."""
    if not customer_id:
        raise HTTPException(status_code=400, detail="customer_id is required")
    # Precomputed for the tenants whose _evaluate views are (data/precompute_predictions.py).
    pre = precomputed.load(customer_id, "quality_evaluations_scoped")
    if pre is not None:
        return pre
    # `scoped`: see quality_evaluate -- pre-fix entries are never read.
    cache_key = page_cache_key("evaluations:scoped", customer_id)
    cached = cache.get(cache_key)
    if cached:
        return cached
    from src.quality_service import compute_evaluations_matrix
    result = _store_unless_aito_failed(cache_key, lambda: compute_evaluations_matrix(v2_client, customer_id=customer_id), ttl=_ttl(600))
    return result


@app.get("/api/quality/domains")
def quality_domains():
    """Catalog of evaluable domains, prediction targets, and input fields.

    Drives the Prediction Quality page configurator (mirroring
    aito-demo's EvaluationPage).
    """
    from src.evaluation_service import get_domains_catalog
    return get_domains_catalog()


@app.get("/api/quality/evaluate")
def quality_evaluate(
    customer_id: str = Query(...),
    domain: str = Query(...),
    predict: str = Query(...),
    input_fields: str = Query(...),
    limit: int = 100,
):
    """Run Aito _evaluate for one (domain, predict, inputs) combo.

    input_fields is a comma-separated list of feature names used in
    the where clause via $get bindings. Result has KPIs + per-case
    table + the actual query (so the frontend can display it).

    Cached 10 min per (customer, domain, predict, inputs, limit).
    """
    if not customer_id:
        # Without a customer there is nothing to scope a linked target's
        # candidates to -- for `approver`, every tenant's staff would
        # compete (td-20261030202058894219, as in formfill/predict).
        raise HTTPException(status_code=400, detail="customer_id is required")
    from src.evaluation_service import refuse_unusable_request
    fields = sorted({f.strip() for f in input_fields.split(",") if f.strip()})
    try:
        refuse_unusable_request(domain, predict, limit, fields)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    # `scoped` marks entries written after candidates were confined to the
    # tenant; entries from before the fix sit under the old key and are
    # never read, rather than lingering for their 10-minute TTL.
    # Renamed when cases[].row was narrowed to the shown columns: a payload
    # cached under the old key still carries whole rows.
    cache_key = derived_key("eval:shown", customer_id, domain, predict, ",".join(fields), limit)
    cached = cache.get(cache_key)
    if cached:
        return cached
    with cache.compute_lock(cache_key):
        cached = cache.get_local(cache_key)
        if cached:
            return cached
        from src.evaluation_service import run_evaluation
        result = run_evaluation(v2_client, customer_id, domain, predict, fields, limit=limit)
        if "error" not in result:
            cache.set(cache_key, result, ttl=_ttl(600))
        return result


@app.get("/api/quality/predictions")
def quality_predictions(customer_id: str = Query(...)):
    """Real prediction accuracy via Aito _evaluate, with rules-only baseline.

    Compares Aito's predictions to ground-truth GL codes on a held-out
    test set, then replays the static rules engine on the same set to
    show the rules-only baseline.
    """
    pre = precomputed.load(customer_id, "prediction_accuracy")
    if pre is not None:
        return pre
    cache_key = page_cache_key("predictions", customer_id)
    cached = cache.get(cache_key)
    if cached:
        return cached

    from src.quality_service import compute_prediction_quality
    result = _store_unless_aito_failed(cache_key, lambda: compute_prediction_quality(v2_client, customer_id=customer_id), ttl=_ttl(600))
    return result


@app.post("/api/quality/rules/snapshot")
def quality_rules_snapshot(customer_id: str = Query(...)):
    """Write the current mined rule set to the rule_revisions table.

    SOX/audit support: each snapshot is a point-in-time record of the
    rules in effect. Operators run this on a schedule (or before/after
    a control-period close) to build a queryable history.
    """
    from src.quality_service import snapshot_rules_to_revisions
    n = snapshot_rules_to_revisions(v2_client, customer_id)
    return {"snapshotted": n, "customer_id": customer_id}


@app.get("/api/quality/rules/history")
def quality_rules_history(customer_id: str = Query(...), as_of: int | None = None):
    """Rules in effect at a given timestamp (defaults to now).

    Drives the future "Compare to date" picker in Quality > Rules.
    """
    from src.quality_service import get_rule_history
    return {"rules": get_rule_history(v2_client, customer_id, as_of=as_of)}


@app.post("/api/quality/rules/backfill")
def quality_rules_backfill(customer_id: str = Query(...)):
    """One-time backfill of 12 weeks of synthesized rule history.

    Real production builds this via a weekly snapshot cron; for the
    demo we call this endpoint once per customer to populate the
    drift charts immediately.
    """
    from src.quality_service import backfill_rule_drift
    n = backfill_rule_drift(v2_client, customer_id)
    return {"backfilled": n, "customer_id": customer_id}


@app.get("/api/quality/rules/drift")
def quality_rules_drift(customer_id: str = Query(...)):
    """Per-rule precision over the last 12 weeks + weekly override counts.

    Drives the Quality > Rules drift sparklines and the override-trend
    chart that answers "what does this look like at 90 days?"
    """
    cache_key = page_cache_key("drift", customer_id)
    cached = cache.get(cache_key)
    if cached:
        return cached
    from src.quality_service import get_rule_drift_series, get_weekly_override_counts
    result = {
        "rules": get_rule_drift_series(v2_client, customer_id),
        "weekly_overrides": get_weekly_override_counts(v2_client, customer_id),
    }
    cache.set(cache_key, result, ttl=_ttl(600))
    return result


@app.get("/api/quality/rules")
def quality_rules(customer_id: str = Query(...)):
    """Rule performance — replay each static rule against actual GL codes."""
    pre = precomputed.load(customer_id, "rule_performance")
    if pre is not None:
        return pre
    cache_key = page_cache_key("rules_perf", customer_id)
    cached = cache.get(cache_key)
    if cached:
        return cached

    from src.quality_service import compute_rule_performance
    result = compute_rule_performance(v2_client, customer_id=customer_id)
    cache.set(cache_key, result, ttl=_ttl(600))
    return result


# ── Live Aito endpoints ──────────────────────────────────────────

@app.get("/api/formfill/vendors")
def formfill_vendors(customer_id: str = Query(...)):
    """Return vendors used by this customer."""
    try:
        result = v2_client.search("invoices", {"customer_id": customer_id}, limit=100)
        vendors = sorted({hit["vendor"] for hit in result.get("hits", [])})
        return {"vendors": vendors}
    except AitoError as exc:
        return {"vendors": [], "error": public_demo.error_text(exc)}


@app.get("/api/formfill/template")
def formfill_template(customer_id: str = Query(...), vendor: str = Query(...)):
    """Predict the most common historical template for a vendor.

    Returns the joint mode of all classification fields when there is enough
    historical data. The UI shows this as 'Looks like your monthly Telia
    invoice. [Apply]' — one click fills all fields.
    """
    from src.formfill_service import predict_template
    template = predict_template(v2_client, customer_id, vendor)
    return template or {"error": "not enough history"}


@app.get("/api/formfill/templates")
def formfill_templates(customer_id: str = Query(...), limit: int = 6):
    """Return the customer's top vendor templates as quick-start cards.

    Mines templates for each of the top-N most-frequent vendors, dropping
    any that don't have a confident template. Used as the landing-page
    'recently used' list in Form Fill so users start from a template
    instead of a blank form.
    """
    from src.formfill_service import predict_template
    from collections import Counter
    cache_key = derived_key("formfill_templates", customer_id, limit)
    cached = cache.get(cache_key)
    if cached:
        return cached

    try:
        sample = v2_client.search("invoices", {"customer_id": customer_id}, limit=200)
    except AitoError:
        return {"templates": []}

    vendors = Counter(h["vendor"] for h in sample.get("hits", []) if h.get("vendor"))
    top = [v for v, _ in vendors.most_common(limit * 2)]

    def templates_page():
        templates = []
        for vendor in top:
            t = predict_template(v2_client, customer_id, vendor)
            if t:
                templates.append(t)
            if len(templates) >= limit:
                break
        return {"templates": templates}

    return _store_unless_aito_failed(cache_key, templates_page, ttl=_ttl(600))


@app.post("/api/formfill/predict")
def formfill_predict(body: dict):
    """Predict form fields — live Aito call with customer_id."""
    from src.formfill_service import INPUT_FIELDS
    _check_body_customer_id(body)
    customer_id = body.get("customer_id", "")
    if not customer_id:
        # Without a customer the approver candidates would be every
        # tenant's staff (td-20260901082623647538).
        raise HTTPException(status_code=400, detail="customer_id is required")
    # Each value becomes a `where` clause as-is, so only plain values: an
    # object would be read by Aito as an operator. null is an empty field.
    for k, v in body.items():
        if k in INPUT_FIELDS and v is not None and not isinstance(v, (str, int, float, bool)):
            raise HTTPException(400, f"{k} must be text, a number or a boolean")
    where = {k: v for k, v in body.items() if k in INPUT_FIELDS and v}
    if not where:
        return {"error": "at least one field is required"}
    where["customer_id"] = customer_id

    if public_demo.ENABLED:
        # The cache key would be the visitor's typed input, and the cache's
        # second layer is a table every visitor's requests share.
        return predict_fields(v2_client, where)
    cache_key = scoped_key("formfill", json.dumps(where, sort_keys=True))
    cached = cache.get(cache_key)
    if cached:
        return cached
    result = _store_unless_aito_failed(cache_key, lambda: predict_fields(v2_client, where), ttl=_ttl(300))
    return result


@app.post("/api/formfill/submit")
def formfill_submit(body: dict):
    """Log a Form Fill submission to prediction_log.

    Each field's (predicted_value, user_value, confidence, source) is
    captured so we can later compute real accuracy: a prediction is
    "correct" if the user accepted it without override.
    """
    import time
    import uuid

    _check_body_customer_id(body)
    customer_id = body.get("customer_id")
    submissions = body.get("fields", [])
    if not customer_id or not submissions:
        return {"error": "customer_id and fields[] required"}

    unknown = [sub for sub in submissions if sub.get("field") not in INPUT_FIELDS]
    if unknown:
        raise HTTPException(
            400, f"not a Form Fill field: {unknown[0].get('field')!r} in {unknown[0]!r}"
        )
    # The audit shows the source to every visitor, so only what the form sends.
    bad_source = [sub for sub in submissions if sub.get("source", "user") not in FORM_SOURCES]
    if bad_source:
        raise HTTPException(
            400, f"not a Form Fill source: {bad_source[0].get('source')!r} in {bad_source[0]!r}"
        )

    now = int(time.time())
    rows = []
    for sub in submissions:
        rows.append({
            "log_id": f"LOG-{uuid.uuid4().hex[:12]}",
            "customer_id": customer_id,
            "field": sub.get("field", ""),
            # In the public demo the outcome is logged, never what was typed.
            "predicted_value": None if public_demo.ENABLED else sub.get("predicted_value"),
            "user_value": None if public_demo.ENABLED else sub.get("user_value"),
            "source": sub.get("source", "user"),
            "confidence": float(sub.get("confidence", 0)),
            "accepted": bool(sub.get("accepted", False)),
            "timestamp": now,
        })

    # Fire-and-forget the batch write. Aito's data-write path is
    # noticeably slower than its query path (multiple seconds at
    # scale), and the user-facing /api/formfill/submit shouldn't
    # wait for the audit-log row to land — the demo's UX shouldn't
    # surface write latency for a side-effect log.
    import threading

    def _persist_log() -> None:
        try:
            v2_client._request("POST", "/data/prediction_log/batch", json=rows)
        except AitoError as exc:
            print(f"prediction_log write failed: {exc}")

    threading.Thread(target=_persist_log, daemon=True).start()
    return {"logged": len(rows)}


# The drawer asks for 5; a request cannot make Aito rank more than this.
HELP_SEARCH_MAX_LIMIT = 50


@app.get("/api/help/search")
def help_search(
    customer_id: str = Query(...),
    page: str = Query(""),
    q: str = Query(""),
    limit: int = 5,
):
    """Contextual help articles ranked by Aito click-through-rate.

    Same _predict pattern aito-demo uses for product
    recommendations: articles historically clicked in this context
    rise to the top.

    Cached at the server for 10 min per (customer, page, query) tuple.
    The underlying _recommend takes 30+ s under load; the user
    experience is dominated by repeat queries during a session, so
    server-side caching is what makes the drawer responsive.
    """
    limit = min(limit, HELP_SEARCH_MAX_LIMIT)
    cache_key = derived_key("help_search", customer_id, page, q, limit)
    cached = cache.get(cache_key)
    if cached is not None:
        return cached
    from src.help_service import search_help
    articles = search_help(
        v2_client,
        customer_id=customer_id,
        page=page or None,
        query=q or None,
        limit=limit,
    )
    result = {"articles": articles}
    # Help articles are stable; warmth across a working day matters
    # more than freshness. Bumped 10 min -> 1 hour so the cache
    # survives between drawer interactions.
    # In the public demo the key is a stranger's raw query, and the second
    # cache layer is a table on the shared Aito: every new query would be a
    # delete and an insert there. Keep the answer in this process only.
    cache.set(cache_key, result, ttl=_ttl(3600), local_only=public_demo.ENABLED)
    return result


@app.post("/api/help/impression")
def help_impression(body: dict):
    """Log that an article was shown (or clicked, if clicked=true)."""
    from src.help_service import log_impression
    _check_body_customer_id(body)
    log_impression(
        v2_client,
        article_id=body.get("article_id", ""),
        customer_id=body.get("customer_id", ""),
        page=body.get("page", ""),
        # The ranking matches a query against article text, never against
        # stored impressions, so the public demo loses nothing by not storing it.
        query="" if public_demo.ENABLED else body.get("query", ""),
        clicked=bool(body.get("clicked", False)),
        prev_article_id=body.get("prev_article_id") or None,
    )
    return {"ok": True}


def _load_help_related_precompute() -> dict:
    """Read help_related precompute via Aito → bootstrap JSON → empty.

    Sourced from `precompute_store` so a fresh `./do precompute`
    against the live Aito picks up new related-articles without
    rebuilding the container.
    """
    return precompute_store.get("help_related") or {}


@app.get("/api/help/related")
def help_related(
    article_id: str = Query(...),
    customer_id: str = Query(...),
    limit: int = 4,
):
    """Articles users tend to click next from this one.

    Powered by `_recommend WHERE prev_article_id=…, goal: clicked=true`
    against help_impressions. Filtered to the customer's eligibility
    set (global + own internal).

    Cold-path latency on Aito (~5-12s) was bad enough that the first
    click on any expanded help article looked broken in prod. We now
    serve `data/precomputed/help_related.json` when shipped, fall back
    to the in-memory cache, and only as a last resort issue the live
    `_recommend` (1h TTL).
    """
    pre = _load_help_related_precompute()
    cust_pre = pre.get(customer_id, {})
    if article_id in cust_pre:
        return {"articles": cust_pre[article_id][:limit]}

    cache_key = derived_key("help_related", customer_id, article_id, limit)
    cached = cache.get(cache_key)
    if cached is not None:
        return cached
    from src.help_service import related_articles
    result = {"articles": related_articles(v2_client, article_id, customer_id, limit=limit)}
    cache.set(cache_key, result, ttl=_ttl(3600))
    return result


# Computed once at first request from the static fixture, then memoised
# for the process lifetime — invoices.json is ~30MB and reading it
# inside a request handler blocks the event loop for hundreds of ms.
_shared_vendors_full: list[dict] | None = None


@app.get("/api/multitenancy/shared_vendors")
def multitenancy_shared_vendors(limit: int = 8):
    """Vendors used by multiple tenants — the candidate set for the
    'same vendor, different tenants' demo screen.

    Two sources, in order:
    1. landing.json (shipped via git) — the deployed container has
       this even when the raw invoices fixture isn't bundled.
    2. The raw invoices.json fixture, scanned in-process. Available
       in dev / when the fixture is shipped.

    Caches the unbounded list for the process lifetime; callers
    slice to `limit`.
    """
    from src.multitenancy_service import compute_shared_vendors
    global _shared_vendors_full
    if _shared_vendors_full is None:
        # Prefer the precompute store — populated by `./do precompute`,
        # served from Aito with a shipped-JSON bootstrap fallback.
        landing = precompute_store.get("landing")
        if landing and landing.get("vendors"):
            _shared_vendors_full = landing["vendors"]
        else:
            _shared_vendors_full = compute_shared_vendors()
    return {"vendors": _shared_vendors_full[:limit]}


# Local import for the live fallback; keeps the cold path off module
# import time.
from concurrent.futures import ThreadPoolExecutor as _LandingThreadPoolExecutor  # noqa: E402


@app.get("/api/multitenancy/landing")
def multitenancy_landing(vendor_limit: int = 8, tenants_per_vendor: int = 4):
    """One-shot home-page payload: vendors + every tenant template.

    The home page used to fan out (1 shared_vendors call + 4 parallel
    formfill/template calls per vendor) which made first paint visibly
    slow on cold deployments. Precompute writes the same shape to
    data/precomputed/landing.json so production reads it as a static
    file.

    When the JSON is missing (typical for `./do dev` without the
    precompute step), we fall back to computing live so the page
    still works — just slowly.
    """
    pre = precompute_store.get("landing")
    if pre is not None:
        return _slice_landing(pre, vendor_limit, tenants_per_vendor)

    # Live fallback: compute shared vendors + fan out templates.
    # Same shape as the precomputed JSON. Result is *not* written to
    # the precompute store — that's the build pipeline's job.
    from src.multitenancy_service import compute_shared_vendors
    from src.formfill_service import predict_template

    vendors = compute_shared_vendors()[:vendor_limit]
    templates: dict[str, dict] = {}
    with _LandingThreadPoolExecutor(max_workers=8) as pool:
        futures = []
        for v in vendors:
            for t in v["tenants"][:tenants_per_vendor]:
                key = f"{v['vendor']}|{t['customer_id']}"
                futures.append((key, pool.submit(
                    predict_template, v2_client, t["customer_id"], v["vendor"]
                )))
        for key, fut in futures:
            try:
                tpl = fut.result()
                if tpl:
                    templates[key] = tpl
            except Exception:
                pass
    payload = {"vendors": vendors, "templates": templates}
    return _slice_landing(payload, vendor_limit, tenants_per_vendor)


def _slice_landing(payload: dict, vendor_limit: int, tenants_per_vendor: int) -> dict:
    """Trim to the requested limits — kept tiny for cache friendliness."""
    vendors = []
    keep_keys = set()
    for v in (payload.get("vendors") or [])[:vendor_limit]:
        kept = dict(v)
        kept["tenants"] = v["tenants"][:tenants_per_vendor]
        for t in kept["tenants"]:
            keep_keys.add(f"{v['vendor']}|{t['customer_id']}")
        vendors.append(kept)
    templates = {k: v for k, v in (payload.get("templates") or {}).items() if k in keep_keys}
    return {"vendors": vendors, "templates": templates}


@app.get("/api/help/stats")
def help_stats(customer_id: str = Query(...)):
    """Tenant-scoped impression / click / CTR rollup.

    Surfaced in the help drawer so the support-cost lens is visible
    in the demo: the same predictive substrate that fills GL codes
    also ranks help articles, and the CTR number is the deflection
    proxy a CPO actually tracks.
    """
    cache_key = page_cache_key("help_stats", customer_id)
    cached = cache.get(cache_key)
    if cached is not None:
        return cached
    from src.help_service import customer_help_stats
    result = _store_unless_aito_failed(cache_key, lambda: customer_help_stats(v2_client, customer_id),
                                       ttl=_ttl(300))
    return result


@app.get("/api/schema")
def schema():
    """The raw Aito schema: handy in development, internals on a public demo."""
    if public_demo.ENABLED:
        raise HTTPException(status_code=404, detail="Not Found")
    try:
        return v2_client.get_schema()
    except AitoError as exc:
        return {"error": public_demo.error_text(exc)}


# ── Serve frontend ────────────────────────────────────────────────

_frontend_dir = _PROJECT_ROOT / "frontend" / "out"
if _frontend_dir.exists():
    app.mount("/", StaticFiles(directory=str(_frontend_dir), html=True), name="frontend")
