"""Guard: tenant filters through a link keep other tenants' rows out of the answer.

A v2 engine bug (v2.12.0-v2.14.0, fixed in v2.14.1) made a `get` through a
link ignore a `where` on the linked table and return other tenants' rows
with a 200. The demo has no `get`, but four call sites filter through a link
in `_predict` without a dedicated live check:

- src/invoice_service.py   predict_invoice   "approver.customer_id"
- src/anomaly_service.py   scan_invoice      "approver.customer_id"
- src/quality_service.py   mine_rules_for_customer -> approver predict
- src/matching_service.py  ranking_query     "invoice_id.customer_id"

This runs the real service code against two synthetic tenants that buy from
the same vendors, records every raw answer, and fails if any hit names a row
of the other tenant. A control runs the approver query WITHOUT the tenant
clause and must show the other tenant's staff; otherwise the guard could not
see a leak at all. Loopback engine only; synthetic rows only.
"""

import json
import os
import random
import sys
from pathlib import Path
from urllib.parse import urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.aito_v2_client import AitoV2Client  # noqa: E402
from src.data_loader import SCHEMAS  # noqa: E402

BASE = os.environ.get("AITO_PROBE_URL", "http://127.0.0.1:19851")
if urlparse(BASE).hostname not in ("127.0.0.1", "localhost", "::1"):
    sys.exit(f"refusing a non-loopback engine: {BASE}")

TENANTS = ("A", "B")
VENDORS = [("1000001-1", "Kesko Oyj", "supplies", "4400"), ("1000002-2", "Telia Finland Oyj", "telecom", "6200"),
           ("1000003-3", "Lassila & Tikanoja Oyj", "facilities", "5100"),
           ("1000004-4", "Fazer Oy", "food_bev", "4100")]


class RecordingClient(AitoV2Client):
    """The app's own client, recording each request body and raw answer."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.log = []

    def _request(self, method, path, json=None, timeout=120.0):
        answer = super()._request(method, path, json=json, timeout=timeout)
        if path in ("/_query", "/_predict"):
            self.log.append({"path": path, "body": json, "answer": answer})
        return answer


def rows():
    rng = random.Random(14)
    customers = [{"customer_id": t, "name": f"Tenant {t} Oy", "size_tier": "small", "invoice_count": 200,
                  "employee_count": 6} for t in TENANTS]
    entities = [{"business_id": b, "name": n} for b, n, _, _ in VENDORS]
    employees = [{"employee_id": f"{t}-EMP-{i}", "customer_id": t, "name": f"Person {t}{i}",
                  "role": "approver" if i < 3 else "processor", "department": "finance", "active": True}
                 for t in TENANTS for i in range(6)]
    invoices, bank = [], []
    for t in TENANTS:
        for i in range(200):
            b, vendor, category, gl = VENDORS[i % len(VENDORS)]
            # Tenant B's approvals are strongly patterned, so an unscoped
            # approver query has every reason to rank B's staff.
            approver = f"{t}-EMP-{(i % 3) if t == 'A' else 0}"
            amount = round(rng.uniform(50, 5000), 2)
            invoices.append({
                "invoice_id": f"{t}-INV-{i:04d}", "customer_id": t, "vendor_business_id": b, "vendor": vendor,
                "vendor_text": vendor, "vendor_country": "FI", "category": category, "amount": amount,
                "amount_band": "medium", "gl_code": gl, "cost_centre": "CC-100", "approver": approver,
                "processor": f"{t}-EMP-4", "vat_pct": "25.5", "payment_method": "SEPA Credit Transfer",
                "due_days": 14, "description": f"{category} {vendor} {i}", "invoice_date": f"2025-{1 + i % 12:02d}-10",
                "reference": f"RF{t}{i:06d}", "routed": True, "routed_by": "aito"})
            if i < 150:
                bank.append({"transaction_id": f"{t}-TXN-{i:04d}", "customer_id": t,
                             "description": f"{vendor.upper()} RF{t}{i:06d}", "vendor_name": vendor,
                             "amount": amount, "bank": "Nordea", "invoice_id": f"{t}-INV-{i:04d}"})
    return {"customers": customers, "corporate_entities": entities, "employees": employees,
            "invoices": invoices, "bank_transactions": bank}


def foreign_ids(answer, other):
    """Every string in the hits that names a row of the other tenant."""
    found = []

    def walk(value):
        if isinstance(value, str) and value.startswith(f"{other}-"):
            found.append(value)
        elif isinstance(value, dict):
            for v in value.values():
                walk(v)
        elif isinstance(value, list):
            for v in value:
                walk(v)

    for hit in (answer or {}).get("hits", []):
        # $why can mention other rows as evidence; only the answer itself counts.
        walk({k: v for k, v in hit.items() if k != "$why"})
    return found


def main() -> int:
    client = RecordingClient(BASE, api_key="local-auth-disabled")
    data = rows()
    for name in ("customers", "corporate_entities", "employees", "invoices", "bank_transactions"):
        client.create_collection(name, SCHEMAS[name]["columns"])
        client.insert_batch(name, data[name])
        client.optimize(name)
    print("loaded:", {k: len(v) for k, v in data.items()})

    from src import anomaly_service, invoice_service, matching_service, quality_service
    invoice = next(i for i in data["invoices"] if i["customer_id"] == "A")
    results = {}

    def sends(body, key):
        """Whether a request's where carries `key`, directly or inside $on/$and."""
        def walk(value):
            if isinstance(value, dict):
                return key in value or any(walk(v) for v in value.values())
            if isinstance(value, list):
                return any(walk(v) for v in value)
            return False
        return walk((body or {}).get("where"))

    def run(site, call, link_key):
        start = len(client.log)
        call()
        calls = client.log[start:]
        scoped = [c for c in calls if sends(c["body"], link_key)]
        leaks = [f for c in scoped for f in foreign_ids(c["answer"], "B")]
        # A pass only counts if the site actually sent its tenant-through-link filter.
        results[site] = {"queries": len(calls), "queries_with_link_filter": len(scoped),
                         "foreign_rows": sorted(set(leaks))}

    run("invoice_service.predict_invoice", lambda: invoice_service.predict_invoice(client, invoice),
        "approver.customer_id")
    run("anomaly_service.scan_invoice", lambda: anomaly_service.scan_invoice(client, {**invoice, "gl_code": "9999"}),
        "approver.customer_id")
    run("quality_service.mine_rules_for_customer", lambda: quality_service.mine_rules_for_customer(client, "A"),
        "approver.customer_id")
    open_ids = {i["invoice_id"] for i in data["invoices"] if i["customer_id"] == "A" and int(i["invoice_id"][-4:]) >= 150}
    txn = {"customer_id": "A", "description": "KESKO OYJ", "amount": 1234.5, "vendor_name": "Kesko Oyj"}
    run("matching_service.ranking_query", lambda: client.query(matching_service.ranking_query(txn, open_ids)),
        "invoice_id.customer_id")

    # Control: without the tenant clause, B's staff must show up, or this
    # guard could not see a leak.
    control = client.predict("invoices", {"customer_id": "A", "vendor": invoice["vendor"]}, "approver", limit=50)
    control_foreign = sorted(set(foreign_ids(control, "B")))

    report = {"sites": results, "control_without_tenant_clause": control_foreign}
    print(json.dumps(report, indent=1))
    problems = [s for s, r in results.items() if r["foreign_rows"] or r["queries_with_link_filter"] == 0]
    if not control_foreign:
        problems.append("control saw no foreign rows: the guard cannot detect a leak")
    print("RESULT:", "PASS" if not problems else f"FAIL {problems}")
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
