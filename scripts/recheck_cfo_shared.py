"""Re-check the CFO step of the demo script against shared Aito: read only, and Antti runs it.

The Aito figures in the CFO step of docs/demo-script.md were checked on
23.12.2026 against a local v2.14.0 engine holding only CUST-0001 and
CUST-0063 (scripts/check_cfo_local.py). Shared Aito holds all 255 tenants,
and a `customer_id` condition is evidence, not a boundary (ADR 0012), so
its flags and `$p` can differ. This script asks shared the same questions
the page asks and says, per sentence of the script, whether shared gives
the same answer as local.

Two modes:

    uv run python scripts/recheck_cfo_shared.py          # plan: sends nothing
    uv run python scripts/recheck_cfo_shared.py --run    # Antti only: asks shared

The plan runs the app's own code against a stand-in that answers reads
from the local fixture, and prints every request the run would send, with
what "same as local" means for each check. It opens no connection.

`--run` is read only by construction: its client refuses every request
but `POST /_query`, so no schema, data or index call can leave it, even by
a bug in the code it calls. It refuses 08:00-10:00 Helsinki time, when
nothing runs on shared. It reads the target from the app's own settings
(`AITO_API_URL`, `AITO_API_KEY`, `AITO_V2_ENV`) and exits 1 if any check
differs from local.

Internal, synthetic data only. Any figure used outside the repo needs
Antti's OK.
"""

import json
import os
import sys
import threading
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Callable
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.aito_v2_client import AitoV2Client, AitoV2Error, resolve_env  # noqa: E402
from src.cfo_report import build_report, driver_lines  # noqa: E402
from src.data_loader import load_fixture  # noqa: E402

QUIET_HOURS = (8, 10)  # Helsinki: nothing runs on shared
MONTH = "2025-12"
P_TOLERANCE = 0.05
# The page's grey band for a lift too close to 1 to call unusual, as in
# frontend/lib/lift-display.ts (#123); a test keeps the two the same.
NEAR_ONE = {"low": 0.8, "high": 1.25}


class ReadOnlyClient(AitoV2Client):
    """The app's v2 client, allowed one route: `POST /_query`. Every read the CFO view makes is one."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.sent: list[dict] = []
        self._lock = threading.Lock()

    def _request(self, method: str, path: str, json: Any | None = None, timeout: float | None = 120.0) -> Any:
        if (method, path) != ("POST", "/_query"):
            raise PermissionError(f"read-only re-check refused {method} {path}")
        with self._lock:
            self.sent.append(json)
        return super()._request(method, path, json=json, timeout=timeout)


class PlanClient(ReadOnlyClient):
    """Records what would be sent and answers from the local fixture. Opens no connection.

    Reads (`from` + `where`, no `predict`/`relate`) are served from
    data/*.json by equality on the plain conditions. Predictions and
    relations answer empty, so every line reads as flagged and the plan
    counts the follow-up reads a flag triggers: an upper bound.
    """

    def __init__(self):
        AitoV2Client.__init__(self, "http://plan.invalid", api_key="plan")
        self.sent, self._lock = [], threading.Lock()
        self._tables: dict[str, list[dict]] = {}

    def _request(self, method: str, path: str, json: Any | None = None, timeout: float | None = 120.0) -> Any:
        if (method, path) != ("POST", "/_query"):
            raise PermissionError(f"read-only re-check refused {method} {path}")
        with self._lock:
            self.sent.append(json)
        if "predict" in json or "relate" in json:
            return {"offset": 0, "total": 0, "hits": []}
        if json["from"] not in self._tables:
            self._tables[json["from"]] = load_fixture(json["from"])
        where = {k: v for k, v in json.get("where", {}).items() if not isinstance(v, dict) and "." not in k}
        hits = [r for r in self._tables[json["from"]] if all(r.get(k) == v for k, v in where.items())]
        return {"offset": 0, "total": len(hits), "hits": hits[:json.get("limit", 10)]}


@dataclass
class Check:
    sentence: str          # what the presenter says, from docs/demo-script.md
    same_as_local: str     # the rule, stated before anything is asked
    local: Any             # the 23.12.2026 local answer
    observe: Callable[[dict], Any]
    same: Callable[[Any, Any], bool]


def flagged(lines: dict) -> list[dict]:
    return [{"invoice_id": x["line"]["invoice_id"], "why_value": x["flag"].get("why_value"),
             "why_p": x["flag"].get("why_p"), "overridden": x["overridden"],
             "assistant": (x["assistant"] or {}).get("mode")}
            for x in lines["lines"] if x["flag"]]


def strongest_pattern_fields(lines: dict) -> dict[str, list[str]]:
    out = {}
    for x in lines["lines"]:
        patterns = [f for f in (x["flag"] or {}).get("why") or [] if f.get("type") == "pattern"]
        if patterns:
            top = max(patterns, key=lambda f: f["lift"])
            out[x["line"]["invoice_id"]] = sorted(p["field"] for p in top["propositions"])
    return out


def same_flags(local: list[dict], shared: list[dict]) -> bool:
    by_id = {f["invoice_id"]: f for f in shared}
    return (set(by_id) == {f["invoice_id"] for f in local}
            and all(by_id[f["invoice_id"]]["why_value"] == f["why_value"]
                    and by_id[f["invoice_id"]]["assistant"] == f["assistant"]
                    and (f["why_p"] is None or abs(by_id[f["invoice_id"]]["why_p"] - f["why_p"]) <= P_TOLERANCE)
                    for f in local))


def band(lift: float) -> str:
    return "grey" if NEAR_ONE["low"] <= lift <= NEAR_ONE["high"] else "bold"


def vendor_bands(report: dict) -> dict[str, str]:
    return {r["key"]: band(r["unusual"]["lift"]) for r in report["drivers"]["vendor"]["rows"]
            if r["unusual"]}


MEDICAL_FILMS, AJ_DESIGN, EL_FINANCE = "Oy Finnish Medical Films Ltd", "AJ-Design Oy", "EL Finance Oy"
CHECKS = {
    "default_month": Check(
        "The page opens on the latest month with at least 90% of its invoices coded (2026-02).",
        "the same month: it is a sum over the tenant's rows, so any difference means the rows differ",
        "2026-02", lambda r: r["default"]["month"], lambda a, b: a == b),
    "spend": Check(
        "Spend is up about 21% (+€360k) on 271 booked invoices in 2025-12.",
        "exactly the same spend, change and invoice count: sums, not predictions",
        {"spend": 2105738.96, "change": 360429.62, "invoices": 271},
        lambda r: {"spend": r["dec"]["spend"]["spend"], "change": r["dec"]["spend"]["previous_month"]["change"],
                   "invoices": r["dec"]["spend"]["invoices"]},
        lambda a, b: a == b),
    "vendor_lifts": Check(
        "In 2025-12 nothing is unusual: the Vendor tab's large changes are regular vendors billing more.",
        f"every vendor shown falls in the same display band as local (grey inside ×{NEAR_ONE['low']}-"
        f"×{NEAR_ONE['high']}, bold outside); the exact lift may move",
        {"EL Finance Oy": "grey", "Oy Finnish Medical Films Ltd": "grey", "Koy Tampereen Harjuntausta 12-14": "grey",
         "Schuravleff Oy": "grey", "Orkla Suomi Finland Oy Ab": "grey", "Food Systems Oy": "bold"},
        lambda r: vendor_bands(r["dec"]),
        lambda a, b: all(b.get(k) == v for k, v in a.items())),
    "medical_films": Check(
        "Two Medical Films lines are booked to 5100 where Aito expects 4600 at about 95%; €37,430.50 at stake.",
        f"the same flagged invoices, the same expected account and assistant mode, each $p within "
        f"±{P_TOLERANCE} of local, and exactly the same euros at stake",
        {"flags": [{"invoice_id": "CUST-0001-INV-007976", "why_value": "4600", "why_p": 0.9641,
                    "overridden": False, "assistant": "act"},
                   {"invoice_id": "CUST-0001-INV-002964", "why_value": "4600", "why_p": 0.9368,
                    "overridden": False, "assistant": "act"},
                   {"invoice_id": "CUST-0001-INV-000980", "why_value": None, "why_p": None,
                    "overridden": True, "assistant": "quiet"}],
         "at_stake": 37430.5},
        lambda r: {"flags": flagged(r[MEDICAL_FILMS]), "at_stake": r[MEDICAL_FILMS]["at_stake"]["euros"]},
        lambda a, b: same_flags(a["flags"], b["flags"]) and a["at_stake"] == b["at_stake"]),
    "medical_films_why": Check(
        "Open a line's ? for its $why: the vendor together with its category (logistics) points to 4600.",
        "each flag's strongest pattern rests on the same fields as local. With developer view off, a "
        "pattern that includes `category` folds into 'Other signals' (frontend/lib/why-display.ts)",
        {"CUST-0001-INV-007976": ["category", "vendor"], "CUST-0001-INV-002964": ["category", "vendor"]},
        lambda r: strongest_pattern_fields(r[MEDICAL_FILMS]),
        lambda a, b: all(b.get(k) == v for k, v in a.items())),
    "aj_design": Check(
        "All three AJ-Design lines are flagged, €47,353.99 at stake, one of them a person always looks at.",
        "three flagged lines, exactly the same euros at stake, and one line for a person",
        {"flagged": 3, "at_stake": 47353.99, "person": 1},
        lambda r: {"flagged": len(flagged(r[AJ_DESIGN])), "at_stake": r[AJ_DESIGN]["at_stake"]["euros"],
                   "person": r[AJ_DESIGN]["assistant_summary"]["person"]["lines"]},
        lambda a, b: a == b),
    "el_finance": Check(
        "EL Finance Oy's lines all fit the pattern (so the presenter does not click it).",
        "no flagged line",
        0, lambda r: len(flagged(r[EL_FINANCE])), lambda a, b: a == b),
    "small_tenant": Check(
        "CUST-0063 opens on a month with 6 invoices and reads 'too few invoices to say'.",
        "the same month and count, and no lift shown",
        {"month": "2026-02", "invoices": 6, "too_few_invoices": True},
        lambda r: {"month": r["small"]["month"], "invoices": r["small"]["spend"]["invoices"],
                   "too_few_invoices": r["small"]["drivers"]["vendor"]["too_few_invoices"]},
        lambda a, b: a == b),
}


def ask(client) -> dict:
    """The page's own calls, in the order the demo script clicks through them."""
    answers = {"default": build_report(client, "CUST-0001"), "dec": build_report(client, "CUST-0001", MONTH)}
    for vendor in (MEDICAL_FILMS, AJ_DESIGN, EL_FINANCE):
        answers[vendor] = driver_lines(client, "CUST-0001", MONTH, "vendor", vendor)
    answers["small"] = build_report(client, "CUST-0063")
    return answers


def kind(body: dict) -> str:
    return "relate" if "relate" in body else f"predict {body['predict']}" if "predict" in body else "read"


def plan() -> int:
    client = PlanClient()
    ask(client)
    print("PLAN: nothing was sent. With --run, this script sends these requests to shared, all POST /_query.\n")
    for i, body in enumerate(client.sent, 1):
        print(f"{i:4}  {kind(body):18} {json.dumps(body, ensure_ascii=False)}")
    counts: dict[str, int] = {}
    for body in client.sent:
        counts[kind(body)] = counts.get(kind(body), 0) + 1
    print(f"\nAt most {len(client.sent)} requests: {counts}. Reads after a flag are counted for every line,"
          " so the run sends this many or fewer.\n")
    print_checks()
    return 0


def print_checks(results: dict | None = None) -> None:
    for name, check in CHECKS.items():
        print(f"[{name}] {check.sentence}")
        print(f"    same as local: {check.same_as_local}")
        print(f"    local (23.12.2026): {json.dumps(check.local, ensure_ascii=False)}")
        if results is not None:
            observed, ok = results[name]
            print(f"    shared: {json.dumps(observed, ensure_ascii=False)}")
            print(f"    {'SAME' if ok else 'DIFFERENT'}")
        print()


def run() -> int:
    hour = datetime.now(ZoneInfo("Europe/Helsinki")).hour
    if QUIET_HOURS[0] <= hour < QUIET_HOURS[1]:
        sys.exit(f"refusing: {QUIET_HOURS[0]:02d}:00-{QUIET_HOURS[1]:02d}:00 Helsinki time is shared's quiet window")
    from src.config import load_config
    config = load_config()
    use_v2, env = resolve_env(os.environ.get("AITO_V2_ENV", "").strip())
    if not use_v2:
        sys.exit("refusing: AITO_V2_ENV is not set; the lift column is a v2 `_relate` and the page asks v2")
    client = ReadOnlyClient(config.aito_api_url, config.aito_api_key, env=env)
    try:
        answers = ask(client)
    except AitoV2Error as exc:
        sys.exit(f"shared answered with an error after {len(client.sent)} requests: {exc}")
    results = {}
    for name, check in CHECKS.items():
        observed = check.observe(answers)
        results[name] = (observed, check.same(check.local, observed))
    print(f"RUN: {len(client.sent)} requests sent to shared, all POST /_query.\n")
    print_checks(results)
    differing = [n for n, (_, ok) in results.items() if not ok]
    print("All checks same as local." if not differing else f"DIFFERENT from local: {', '.join(differing)}")
    return 1 if differing else 0


if __name__ == "__main__":
    raise SystemExit(run() if "--run" in sys.argv[1:] else plan())
