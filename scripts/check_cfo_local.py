"""Check the CFO view's Aito answers on the demo's real tenants, on a throwaway local engine.

Every Aito figure in the CFO step of docs/demo-script.md is so far verified
on synthetic probe rows only. This loads the two demo tenants (CUST-0001,
CUST-0063) from the local fixture into a local engine and prints what the
demo script needs: the top drivers with their `_relate` lift for CUST-0001
in 2025-12, the "too few invoices" state for CUST-0063, and the flagged
lines behind the top vendor with their `$why`.

The engine must be on loopback (the script refuses any other URL), so the
fixture never leaves the machine:

    docker run -d --rm --name aito-cfo-check -p 127.0.0.1:19851:9005 \\
        -e AITO_DISABLE_AUTH=true ghcr.io/aitohq/aito:v2.12.0
    uv run python scripts/check_cfo_local.py
    docker stop aito-cfo-check

About 10,200 rows: within the free image's 10,000 rows per table and 50,000
in all.
"""

import json
import os
import sys
import time
import urllib.request
from pathlib import Path
from urllib.parse import urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.aito_v2_client import AitoV2Client  # noqa: E402
from src.data_loader import SCHEMAS, load_fixture  # noqa: E402

ENGINE = os.environ.get("AITO_LOCAL_URL", "http://127.0.0.1:19851")
TENANTS = ("CUST-0001", "CUST-0063")
DEMO_MONTH = "2025-12"
ORDER = ["customers", "corporate_entities", "employees", "invoices", "overrides"]


def refuse_non_loopback(url: str) -> None:
    if urlparse(url).hostname not in ("127.0.0.1", "localhost", "::1"):
        sys.exit(f"refusing a non-loopback engine: {url} (this script loads the local fixture)")


def wait_for(url: str, seconds: int = 120) -> None:
    deadline = time.time() + seconds
    while time.time() < deadline:
        try:
            urllib.request.urlopen(f"{url}/api/v2/schema", timeout=5)
            return
        except OSError:
            time.sleep(2)
    sys.exit(f"no engine answered at {url} within {seconds} s; start the container first (see the docstring)")


def slice_rows(name: str) -> list[dict]:
    rows = load_fixture(name)
    if name == "corporate_entities":
        return rows
    return [r for r in rows if r.get("customer_id") in TENANTS]


def load(client: AitoV2Client) -> None:
    for name in ORDER:
        client.create_collection(name, SCHEMAS[name]["columns"])
        rows = slice_rows(name)
        client.insert_batch(name, rows)
        client.optimize(name)
        print(f"  {name}: {len(rows):,} rows")


def main() -> int:
    refuse_non_loopback(ENGINE)
    wait_for(ENGINE)
    client = AitoV2Client(ENGINE, api_key="local-auth-disabled")
    print(f"Loading the demo tenants into {ENGINE}")
    load(client)

    from src.cfo_report import build_report, driver_lines
    out = {}
    report = build_report(client, "CUST-0001", DEMO_MONTH)
    out["CUST-0001"] = {
        "month": report["month"], "spend": report["spend"]["spend"], "invoices": report["spend"]["invoices"],
        "change_vs_previous": report["spend"]["previous_month"]["change"],
        "drivers": {field: [{"key": r["key"], "change": r["change"], "unusual": r["unusual"]}
                            for r in d["rows"][:6]] for field, d in report["drivers"].items()},
    }
    top = next(r["key"] for r in report["drivers"]["vendor"]["rows"] if r["key"])
    lines = driver_lines(client, "CUST-0001", DEMO_MONTH, "vendor", top)
    out["CUST-0001"]["lines_behind_top_vendor"] = {
        "vendor": top, "checked": lines["checked"], "at_stake": lines["at_stake"],
        "assistant": lines["assistant_summary"],
        "flagged": [{"invoice_id": x["line"]["invoice_id"], "amount": x["line"]["amount"],
                     "title": x["flag"]["title"], "why_value": x["flag"].get("why_value"),
                     "why_p": x["flag"].get("why_p"), "why": x["flag"].get("why"),
                     "overridden": x["overridden"], "assistant": x["assistant"]}
                    for x in lines["lines"] if x["flag"]][:5],
    }
    small = build_report(client, "CUST-0063")
    out["CUST-0063"] = {"month": small["month"], "invoices": small["spend"]["invoices"],
                        "too_few_invoices": small["drivers"]["vendor"]["too_few_invoices"]}
    print(json.dumps(out, indent=1, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
