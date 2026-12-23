"""HTTP client for Aito's predictive database API.

Thin wrapper — each method maps directly to an Aito REST endpoint.
No abstraction beyond authentication and error handling. An outside
developer reading this file should see exactly what HTTP calls are
made and what response shapes come back.

Aito API docs: https://aito.ai/docs/api/
"""

import os
import threading
from contextvars import ContextVar
from typing import Any

import httpx

from src.config import Config
from src.aito_failures import record_failure
from src.schema_write_guard import refuse_prod_schema_write


# Cap concurrent in-flight Aito calls process-wide. Aito has 8
# server-side workers; keeping us at 4 for normal calls leaves
# headroom for other clients on the shared instance.
#
# `_evaluate` is special: it loads test/train splits and per-row
# predictions server-side and is the memory-heavy path that tipped
# 1 M-scale Aito into 504 storms even with our 4-call cap. Its own
# semaphore (size 1) serializes it without blocking the other
# operations — net cap is 4 + 1 = 5 in-flight, with at most one
# heavy call.
#
# Both limits configurable via env: AITO_INFLIGHT_LIMIT (default 4)
# and AITO_EVALUATE_INFLIGHT_LIMIT (default 1).
_AITO_INFLIGHT_LIMIT = int(os.environ.get("AITO_INFLIGHT_LIMIT", "4"))
_AITO_EVALUATE_LIMIT = int(os.environ.get("AITO_EVALUATE_INFLIGHT_LIMIT", "1"))
_aito_inflight_semaphore = threading.Semaphore(_AITO_INFLIGHT_LIMIT)
_aito_evaluate_semaphore = threading.Semaphore(_AITO_EVALUATE_LIMIT)


def _semaphore_for(path: str) -> threading.Semaphore:
    """Pick the right concurrency cap for an Aito path.

    `/_evaluate` is memory-heavy server-side; we keep it on its
    own (size-1) semaphore so it doesn't compete with normal
    queries and never has more than one in flight.
    """
    if path == "/_evaluate" or path.endswith("/_evaluate"):
        return _aito_evaluate_semaphore
    return _aito_inflight_semaphore


# User-facing query paths — the ones we surface in the latency
# badge / ticker. Writes, schema ops, file uploads, and jobs API
# calls are excluded so the displayed numbers reflect what a real
# end-user actually waits for (a prediction, search, or recommend),
# not background admin like cache writes or audit logs.
_LATENCY_REPORTED_PREFIXES = (
    "/_search", "/_predict", "/_relate", "/_recommend", "/_match", "/_evaluate",
    # v2 routes nearly every query through the unified endpoint; without
    # it the topbar badge reads zero for the whole demo on v2.
    "/_query",
)


def _path_is_user_facing(path: str) -> bool:
    return any(path.startswith(p) or path.endswith(p) for p in _LATENCY_REPORTED_PREFIXES)


# Per-request Aito-call accumulator. Set by the FastAPI middleware
# at the start of each HTTP request; read at the end so the response
# can carry X-Aito-Ms / X-Aito-Calls headers. Frontend uses these
# to render a persistent latency badge in the topbar — the demo's
# answer to "is the predictive layer actually fast?"
# Each entry is (path, ms) so the middleware can surface a
# per-operation breakdown to the frontend, not just a total. The
# topbar badge uses the breakdown to render "_predict 28 ms" lines
# as queries fly — visceral proof for CTOs reading the demo's
# latency claims.
aito_call_log: ContextVar[list[tuple[str, float]] | None] = ContextVar("aito_call_log", default=None)


class AitoError(Exception):
    """Raised when an Aito API call fails.

    Includes the HTTP status and response body so the caller has enough
    context to diagnose without a debugger.
    """

    def __init__(self, message: str, status_code: int | None = None, body: Any = None):
        self.status_code = status_code
        self.body = body
        super().__init__(message)


class AitoClient:
    """Synchronous client for the Aito REST API."""

    def __init__(self, config: Config) -> None:
        self._base_url = config.aito_api_url
        self._headers = {
            "x-api-key": config.aito_api_key,
            "content-type": "application/json",
        }
        # Circuit breaker state — fail fast after 3 consecutive failures
        self._breaker_failures: int = 0
        self._breaker_open_until: float = 0.0
        self._breaker_last_error: str = ""
        # Pooled `httpx.Client` keeps the TCP+TLS connection alive
        # across requests. `httpx.request(...)` (used previously)
        # creates a fresh connection per call, paying ~150 ms of
        # TLS handshake on every request — which on a shared Aito
        # instance dominates the per-call wall-clock (~280 ms total
        # vs ~110 ms steady-state with pooling). The per-call
        # `timeout` argument on `_request` still overrides the
        # client default for long-running operations like `optimize`.
        self._client = httpx.Client(headers=self._headers)

    # Circuit-breaker tuning: production hits intermittent gateway 504s
    # when Aito tables cold-load (~12s for help_impressions on a fresh
    # instance). Tripping at 3 failures and locking out for 30s caused
    # a cascade where every endpoint failed for half a minute. Higher
    # threshold + shorter open window means a flaky upstream affects
    # one or two requests, not the whole demo.
    _BREAKER_THRESHOLD = 5
    _BREAKER_OPEN_SECONDS = 10.0

    def _record_failure(self, error: str) -> None:
        """Record a failure; trip the breaker after N in a row."""
        import time as _time
        self._breaker_failures += 1
        self._breaker_last_error = error
        if self._breaker_failures >= self._BREAKER_THRESHOLD:
            self._breaker_open_until = _time.monotonic() + self._BREAKER_OPEN_SECONDS

    def _url(self, path: str) -> str:
        return f"{self._base_url}/api/v1{path}"

    def _request(self, method: str, path: str, json: Any | None = None,
                 timeout: float | None = 120.0) -> Any:
        """Send one request; a failure is also recorded for the page being computed.

        See src/aito_failures.py: a page computed with a failed call is not cached.
        """
        try:
            return self._send(method, path, json=json, timeout=timeout)
        except AitoError as exc:
            record_failure(f"{method} {path}: {exc}")
            raise

    def _send(
        self,
        method: str,
        path: str,
        json: dict | None = None,
        timeout: float | None = 120.0,
    ) -> Any:
        """Make an HTTP request to Aito and return the parsed JSON response.

        Includes:
        - One retry on transient failures (5xx or connection error) with
          200ms backoff. Idempotent operations only — POST is also
          retried because Aito's _predict / _relate / _search are pure.
        - Circuit breaker: after N consecutive failures the breaker
          opens; subsequent calls fail-fast.
        - Process-wide concurrency cap (`_aito_inflight_semaphore`)
          so multiple ThreadPoolExecutors can't pile more than
          `AITO_INFLIGHT_LIMIT` calls into Aito at once.

        `timeout` defaults to 120 s. Pass a larger value (or None for
        no client-side cap) for inherently long calls — `optimize`
        on a multi-million-row table can take several minutes
        immediately after a bulk ingest.

        Raises AitoError on non-2xx status, connection failure, or
        when the circuit breaker is open.
        """
        import time as _time

        refuse_prod_schema_write(self._base_url, method, path)

        # Circuit breaker check
        if self._breaker_open_until > _time.monotonic():
            raise AitoError(
                f"Aito client circuit breaker is open (last error: "
                f"{self._breaker_last_error}). Will retry automatically; "
                f"wait a few seconds.",
                status_code=503,
            )

        last_exc: AitoError | None = None
        for attempt in range(2):  # original + 1 retry
            t0 = _time.monotonic()
            try:
                # Cap concurrent in-flight requests to leave headroom
                # for Aito's 8-worker pool and avoid the queue-induced
                # memory pressure that produced the 1 M-scale 504 storm.
                # _evaluate gets its own size-1 semaphore so the heavy
                # path is serialized without blocking lighter ops.
                with _semaphore_for(path):
                    response = self._client.request(
                        method,
                        self._url(path),
                        json=json,
                        timeout=timeout,
                    )
            except httpx.HTTPError as exc:
                last_exc = AitoError(f"Aito request failed: {method} {path}: {exc}")
                if attempt == 0:
                    _time.sleep(0.2)
                    continue
                self._record_failure(str(exc))
                raise last_exc from exc

            if response.status_code >= 500 and attempt == 0:
                # Transient server error — retry once
                _time.sleep(0.2)
                continue

            if response.status_code >= 400:
                err = AitoError(
                    f"Aito returned {response.status_code} for {method} {path}: "
                    f"{response.text[:500]}",
                    status_code=response.status_code,
                    body=response.text,
                )
                if response.status_code >= 500:
                    self._record_failure(f"5xx: {response.status_code}")
                raise err

            # Success — reset breaker
            self._breaker_failures = 0
            # Record latency for the topbar badge (if a request-scoped
            # log was set up by the middleware). Tuple form lets the
            # frontend break down by Aito operation.
            #
            # Prefer Aito's `x-aitoai-response-time` header (server-side
            # execution time in ms) over wall-clock — wall-clock includes
            # network RTT, TLS, queueing, and our own semaphore wait,
            # which makes the demo's "is the predictive layer fast"
            # claim look worse than it is. Fall back to wall-clock when
            # the header is missing.
            log = aito_call_log.get()
            if log is not None and _path_is_user_facing(path):
                server_ms_header = response.headers.get("x-aitoai-response-time")
                try:
                    ms = float(server_ms_header) if server_ms_header else (_time.monotonic() - t0) * 1000.0
                except ValueError:
                    ms = (_time.monotonic() - t0) * 1000.0
                log.append((path, ms))
            break

        return response.json()

    def get_schema(self) -> dict:
        """Fetch the database schema. Returns table definitions."""
        return self._request("GET", "/schema")

    def check_connectivity(self) -> bool:
        """Return True if the Aito instance is reachable and authenticated.

        Uses a tiny `_search` instead of `/schema` because `/schema` on a
        degraded instance can hang for the full client timeout while
        rebuilding its in-memory representation, while a `_search ... limit:1`
        on a small table still responds within a few seconds.
        """
        try:
            self._request(
                "POST", "/_search",
                json={"from": "customers", "limit": 1},
            )
            return True
        except AitoError:
            return False

    def predict(self, table: str, where: dict, predict_field: str,
                based_on: list[str] | None = None,
                extra_select: list[str] | None = None) -> dict:
        """Run a _predict query.

        Example:
            client.predict(
                table="invoices",
                where={"vendor": "Kesko Oyj", "amount": 4220},
                predict_field="gl_code",
            )

        Returns Aito response with hits like:
            {"$p": 0.91, "feature": "4400", "$why": {...}}

        Note: Aito returns the predicted value in "feature", not in a
        key named after the field.
        """
        # $why with highlight: per-factor returns the matched text
        # tokens wrapped in posPreTag/posPostTag so the UI can paint
        # the source words for Text fields like description. Without
        # `highlight` Aito only returns propositions like
        # {description: {$match: "monthly"}} -- with it, the response
        # also tells you which exact span matched.
        # `based_on` and `extra_select` only mean anything when the target
        # is a LINK: the hits are then rows of the linked table, so the
        # model can generalise over their columns (a Director signs large
        # invoices) and those columns can be read straight off the hit
        # instead of resolved afterwards. Passing either for a plain
        # column target is an error, so callers opt in per field.
        query = {
            "from": table,
            "where": where,
            "predict": predict_field,
            "select": [
                "$p",
                "feature",
                *(extra_select or []),
                {"$why": {"highlight": {"posPreTag": "<mark>", "posPostTag": "</mark>"}}},
            ],
        }
        if based_on:
            query["basedOn"] = based_on
        return self._request("POST", "/_predict", json=query)

    def relate(self, table: str, where: dict, relate_field: str) -> dict:
        """Run a _relate query to discover feature relationships.

        Example:
            client.relate(
                table="invoices",
                where={"routed": False},
                relate_field="gl_code",
            )

        Returns hits with rich statistics for each value of the
        related field:
            {
              "related": {"gl_code": {"$has": "4400"}},
              "condition": {"routed": {"$has": false}},
              "lift": 6.49,
              "fs": {"f": 33, "fOnCondition": 18, ...},
              "ps": {"p": 0.14, "pOnCondition": 0.95, ...}
            }

        Key fields in each hit:
        - related: the field value this row is about
        - lift: how much more likely this value is given the condition
        - fs.fOnCondition: count matching both condition and related value
        - fs.f: total count of this related value
        - ps.pOnCondition: probability of related value given condition
        """
        query = {
            "from": table,
            "where": where,
            "relate": relate_field,
        }
        return self._request("POST", "/_relate", json=query)

    def relate_patterns(
        self,
        table: str,
        target: dict,
        candidate_fields: list[str],
        where_filter: dict | None = None,
        k: int = 8,
        limit: int = 8,
    ) -> dict:
        """Mine AND-conjunction rules (`A & B → X`) with `_relate` + `$patterns`.

        Unlike `relate()` (which scores single features against a
        condition), this discovers multi-field conjunctions that predict
        the `target` proposition — server-side, in one call.

        Args:
            target: the prediction target, e.g. {"gl_code": "6200"}. It is
                both pinned in `where` and repeated as the `$related.to`
                narrowing goal.
            candidate_fields: fields the conjunctions may be built from.
            where_filter: constraints that scope the *population* but are
                NOT the prediction target — e.g. {"customer_id": "acme"}
                for multi-tenancy. These go in a nested `from`, NOT the
                `where`. Merging them into `where` breaks $patterns: it
                then conditions on the filter field (a linked customer_id
                dominates as the condition) and mines the *global* table,
                so the support counts come back un-scoped. A nested
                `from` filters the row population first, then $patterns
                conditions purely on the target. (Verified live — see
                ADR 0014.)
            k: `$related` focus cap — top-k fields most related to the
                target are kept before mining. Smaller = faster/narrower.
                This is the cost/latency knob; NOT a result-row limit.
            limit: max rule rows returned (that's the outer `limit`).

        Each hit's `related` is a ready-to-reuse `$and` proposition, and
        `condition` echoes the target. Because the target is the
        condition here (not the feature), the support stats invert vs.
        `relate()`:
            - precision = fs.fOnCondition / fs.f      (rule LHS → target)
            - coverage  = fs.fOnCondition / fs.fCondition  (share of target)

        See docs/adr/0014-pattern-rule-discovery.md and the cheatsheet's
        "$patterns" section.
        """
        # Scope the population with a nested `from` (not the where) so
        # $patterns conditions purely on `target`.
        from_clause: Any = (
            {"from": table, "where": where_filter} if where_filter else table
        )
        query = {
            "from": from_clause,
            "where": target,
            "relate": {
                "$patterns": {
                    "$related": {
                        "relate": candidate_fields,
                        "k": k,
                        "to": target,
                    }
                }
            },
            "select": ["related", "condition", "lift", "fs", "ps"],
            "orderBy": "lift",
            "limit": limit,
        }
        return self._request("POST", "/_relate", json=query)

    def relate_features(
        self,
        table: str,
        population_where: dict,
        target: dict,
        relate_fields: list[str],
        limit: int | None = None,
    ) -> dict:
        """Relate features to a target *within a sub-population* — the
        diagnostic behind "why does this rule have exceptions?".

        `population_where` scopes the rows (a rule's clauses); `target` is
        the rule's output (e.g. {"gl_code": "1600"}). The relate condition
        is the `$on` proposition "target GIVEN population" — i.e. the
        output, conditioned on the rule firing. Each hit reports a
        `relate_fields` value and its `lift` toward the target:
            - lift > 1 → the value goes with *agreement* (rule holds)
            - lift < 1 → the value marks the *exceptions*
        `fs.fOnCondition / fs.f` is the exact agree-count for that value.

        `$on` on the flat table (vs. scoping with a nested `from`) is ~50×
        faster here — Aito hits the indexed table directly instead of
        materializing a subquery (verified: 138 ms vs 7 s). Same result.

        See docs/adr/0015-rule-diagnostics.md.
        """
        query = {
            "from": table,
            # "target GIVEN the rule's clauses" — a conditional proposition.
            "where": {"$on": [target, population_where]},
            "relate": relate_fields,
            "select": ["related", "lift", "fs"],
            "orderBy": "lift",
        }
        if limit is not None:
            # Without it Aito returns only its default number of values.
            query["limit"] = limit
        return self._request("POST", "/_relate", json=query)

    def match(self, table: str, where: dict, match_field: str, limit: int = 5) -> dict:
        """Run a _match query to find records related to a context.

        Unlike _predict (which guesses a field value), _match finds
        which existing records best associate with the given context.
        Think of it as "recommendation" — given these features, which
        records are most relevant?

        Example:
            client.match(
                table="bank_transactions",
                where={"description": "KESKO OYJ", "amount": 4220},
                match_field="invoice_id",
            )

        Returns hits with the matched field value and $p score:
            {"$p": 0.056, "invoice_id": "INV-2628"}
        """
        query = {
            "from": table,
            "where": where,
            "match": match_field,
            "select": ["$p", "vendor", "invoice_id", "amount", "$why"],
            "limit": limit,
        }
        return self._request("POST", "/_match", json=query)

    def evaluate(self, body: dict, timeout: float | None = 600.0) -> dict:
        """Run a `_evaluate` cross-validation and return its metrics.

        `body` is the full evaluation request (`testSource` + `evaluate`
        + optional `select`). Exists so callers don't reach for the
        private `_request`, and so the v1 and v2 clients expose the same
        `evaluate()` entry point — `AitoV2Client.evaluate` normalizes v2's
        envelope to this shape.
        """
        return self._request("POST", "/_evaluate", json=body, timeout=timeout)

    def recommend(
        self,
        table: str,
        where: dict,
        recommend_field: str,
        goal: dict,
        select: list | None = None,
        limit: int = 5,
        based_on: list | None = None,
    ) -> dict:
        """Rank the values of a link field by P(goal), given `where`.

        `recommend_field` is a link, so `select` may name the LINKED
        row's columns and they resolve per candidate — which is how the
        help drawer gets rendered articles back from one call.

        `based_on=[]` switches off attribute-based generalization over
        the linked entity. That is a real speed lever on the
        related-articles query and not a default worth guessing at, so
        it is passed through rather than assumed.
        """
        query: dict = {
            "from": table,
            "where": where,
            "recommend": recommend_field,
            "goal": goal,
            "limit": limit,
        }
        if based_on is not None:
            query["basedOn"] = based_on
        if select is not None:
            query["select"] = select
        return self._request("POST", "/_recommend", json=query)

    def insert_batch(self, table: str, rows: list[dict]) -> dict:
        """Append rows to a table.

        Exists so callers don't reach for the private `_request`, and so
        both clients expose the same write entry point — `/data/{t}/batch`
        is the one insert path that is identical on v1 and v2.
        """
        return self._request("POST", f"/data/{table}/batch", json=rows)

    def search(self, table: str, where: dict, limit: int = 10) -> dict:
        """Run a _search query to retrieve matching rows.

        Returns matching records from the specified table.
        """
        query = {
            "from": table,
            "where": where,
            "limit": limit,
        }
        return self._request("POST", "/_search", json=query)
