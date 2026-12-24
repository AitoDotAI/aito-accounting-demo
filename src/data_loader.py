"""Upload data to Aito.

Creates table schemas and uploads fixture data. Designed to be
idempotent — safe to run multiple times.

Usage: python -m src.data_loader [--reset]
"""

import json
import sys
from pathlib import Path

from src.aito_client import AitoClient, AitoError
from src.config import load_config

DATA_DIR = Path(__file__).resolve().parent.parent / "data"

# Multi-tenant schema — all tables have customer_id for isolation.
# Links connect tables for _match and _predict traversal.
SCHEMAS = {
    "customers": {
        "type": "table",
        "columns": {
            "customer_id": {"type": "String", "nullable": False},
            "name": {"type": "String", "nullable": False},
            "size_tier": {"type": "String", "nullable": False},
            "invoice_count": {"type": "Int", "nullable": False},
            "employee_count": {"type": "Int", "nullable": False},
        },
    },
    "corporate_entities": {
        "type": "table",
        "columns": {
            "business_id": {"type": "String", "nullable": False},
            "name": {"type": "Text", "nullable": False},
            "industry_code": {"type": "String", "nullable": True},
            "industry": {"type": "String", "nullable": True},
            "city": {"type": "String", "nullable": True},
        },
    },
    "employees": {
        "type": "table",
        "columns": {
            "employee_id": {"type": "String", "nullable": False},
            "customer_id": {"type": "String", "nullable": False, "link": "customers.customer_id"},
            "name": {"type": "String", "nullable": False},
            "role": {"type": "String", "nullable": False},
            "department": {"type": "String", "nullable": False},
            "supervisor_id": {"type": "String", "nullable": True, "link": "employees.employee_id"},
            "active": {"type": "Boolean", "nullable": False},
        },
    },
    "invoices": {
        "type": "table",
        "columns": {
            "invoice_id": {"type": "String", "nullable": False},
            "customer_id": {"type": "String", "nullable": False, "link": "customers.customer_id"},
            "vendor_business_id": {"type": "String", "nullable": False, "link": "corporate_entities.business_id"},
            "vendor": {"type": "String", "nullable": False},
            # The SAME name, tokenized. Two features want this column with
            # two different types and cannot both be served by one.
            #
            # Rule mining needs String: on a Text column `$patterns` returns
            # the vendor decomposed into per-token clauses --
            # `vendor $has "re" AND vendor $has "copiers"` in place of
            # `vendor = "Re - Copiers Oy"` -- which is not a business rule,
            # and parse_conjunction drops it. Retyping `vendor` alone took
            # CUST-0007 from 20 mined rules to 0.
            #
            # Payment matching needs Text: the engine uses a linked table's
            # column as a feature only if it is tokenized. With `vendor` as
            # String, a bank line naming a settlement entity carries ZERO
            # signal -- $p for the right invoice is identical to five
            # decimals whether the payment names the vendor's own factoring
            # house or an unrelated one. Tokenized, the same comparison
            # moves it from rank 19 to rank 1. See ADR 0021.
            "vendor_text": {"type": "Text", "nullable": False},
            "vendor_country": {"type": "String", "nullable": False},
            "category": {"type": "String", "nullable": False},
            "amount": {"type": "Decimal", "nullable": False},
            # Derived at intake from `amount` (small/medium/large). A
            # categorical band lets rule discovery mine amount-conditional
            # rules — e.g. capitalization and approval-escalation
            # thresholds — which $patterns can't express over raw Decimal.
            "amount_band": {"type": "String", "nullable": False},
            "gl_code": {"type": "String", "nullable": False},
            "cost_centre": {"type": "String", "nullable": False},
            "approver": {"type": "String", "nullable": False, "link": "employees.employee_id"},
            "processor": {"type": "String", "nullable": False, "link": "employees.employee_id"},
            # A tax CODE, not a quantity: "0" / "14" / "24" / "25.5", a
            # `predict` target alongside gl_code. Int could not hold the
            # 25.5% standard rate Finland moved to on 2024-09-01.
            "vat_pct": {"type": "String", "nullable": False},
            "payment_method": {"type": "String", "nullable": False},
            "due_days": {"type": "Int", "nullable": False},
            "description": {"type": "Text", "nullable": False},
            "invoice_date": {"type": "String", "nullable": False},
            # The reference the vendor printed on this invoice (a Finnish
            # `viite`, or an ISO 11649 `RF` for foreign creditors). A
            # payment can only quote a reference that exists here first —
            # see `invoice_reference` in data/generate_fixtures.py. Text,
            # not String, so the analyzer tokenizes it the same way the
            # bank description's copy is tokenized and the two can match.
            "reference": {"type": "Text", "nullable": False},
            "routed": {"type": "Boolean", "nullable": False},
            "routed_by": {"type": "String", "nullable": False},
        },
    },
    "bank_transactions": {
        "type": "table",
        "columns": {
            "transaction_id": {"type": "String", "nullable": False},
            "customer_id": {"type": "String", "nullable": False, "link": "customers.customer_id"},
            "description": {"type": "Text", "nullable": False},
            "vendor_name": {"type": "Text", "nullable": True},
            "amount": {"type": "Decimal", "nullable": False},
            "bank": {"type": "String", "nullable": False},
            "invoice_id": {"type": "String", "nullable": True, "link": "invoices.invoice_id"},
        },
    },
    "overrides": {
        "type": "table",
        "columns": {
            "override_id": {"type": "String", "nullable": False},
            "customer_id": {"type": "String", "nullable": False, "link": "customers.customer_id"},
            "invoice_id": {"type": "String", "nullable": False, "link": "invoices.invoice_id"},
            "field": {"type": "String", "nullable": False},
            "predicted_value": {"type": "String", "nullable": False},
            "corrected_value": {"type": "String", "nullable": False},
            "confidence_was": {"type": "Decimal", "nullable": False},
            "corrected_by": {"type": "String", "nullable": False},
        },
    },
    "prediction_log": {
        "type": "table",
        "columns": {
            "log_id": {"type": "String", "nullable": False},
            "customer_id": {"type": "String", "nullable": False, "link": "customers.customer_id"},
            "field": {"type": "String", "nullable": False},
            "predicted_value": {"type": "String", "nullable": True},
            "user_value": {"type": "String", "nullable": True},
            "source": {"type": "String", "nullable": False},  # "user" / "predicted" / "derived"
            "confidence": {"type": "Decimal", "nullable": False},
            "accepted": {"type": "Boolean", "nullable": False},
            "timestamp": {"type": "Int", "nullable": False},
        },
    },
    # Per-rule history for SOX audit. Every time a mined rule changes
    # (new vendor enters, support_ratio drops below 0.95, approver
    # shifts), a new row goes here. valid_from..valid_to bracket each
    # rule version. Querying "rules as of date X" = WHERE valid_from
    # <= X AND (valid_to IS NULL OR valid_to > X).
    # Help system: contextual articles ranked by Aito click-through.
    # category in {app, legal, internal}. customer_id is set only for
    # internal articles (company-specific guidance); app and legal are
    # global (customer_id="*").
    "help_articles": {
        "type": "table",
        "columns": {
            "article_id": {"type": "String", "nullable": False},
            "title": {"type": "Text", "nullable": False, "analyzer": "english"},
            "body": {"type": "Text", "nullable": False, "analyzer": "english"},
            "category": {"type": "String", "nullable": False},  # app / legal / internal
            "customer_id": {"type": "String", "nullable": False},  # "*" for global
            "tags": {"type": "Text", "nullable": True, "analyzer": "english"},
            "page_context": {"type": "String", "nullable": True},  # which app page is most relevant
        },
    },
    # Impressions: every time an article was shown to a user (through
    # search results, contextual recommendations, or the FAQ list).
    # The same row used as a click-through training signal: Aito's
    # _predict article_id WHERE page=X, customer_id=Y, query=Z then
    # ranks by historical click rate.
    "help_impressions": {
        "type": "table",
        "columns": {
            "impression_id": {"type": "String", "nullable": False},
            "article_id": {"type": "String", "nullable": False, "link": "help_articles.article_id"},
            "customer_id": {"type": "String", "nullable": False},
            "page": {"type": "String", "nullable": False},  # the URL the user was on
            "query": {"type": "Text", "nullable": True, "analyzer": "english"},
            "clicked": {"type": "Boolean", "nullable": False},
            "timestamp": {"type": "Int", "nullable": False},
            # The article the user was viewing immediately before this
            # impression, if any. Drives "related articles" — _recommend
            # WHERE prev_article_id=A surfaces what users tend to click
            # next from A.
            "prev_article_id": {"type": "String", "nullable": True, "link": "help_articles.article_id"},
        },
    },
    # Append-only record of which rules route invoices and why. A rule's
    # current state is its latest row; nothing here is ever rewritten, so
    # the table is the audit trail. See ADR 0025 and src/rule_governance.py.
    "rule_revisions": {
        "type": "table",
        "columns": {
            "revision_id": {"type": "String", "nullable": False},
            "customer_id": {"type": "String", "nullable": False, "link": "customers.customer_id"},
            # Identity of the rule: its conditions and the field it sets.
            # Set on governance events; absent on older snapshot rows.
            "rule_key": {"type": "String", "nullable": True},
            "conditions": {"type": "String", "nullable": True},  # JSON [{field, value}]
            "target_field": {"type": "String", "nullable": True},
            "target_value": {"type": "String", "nullable": True},
            "rule_name": {"type": "String", "nullable": False},
            # vendor / gl_code are kept for the history and drift readers,
            # which predate generic rules; null when a rule has neither.
            "vendor": {"type": "String", "nullable": True},
            "gl_code": {"type": "String", "nullable": True},
            "approver": {"type": "String", "nullable": True, "link": "employees.employee_id"},
            "support_match": {"type": "Int", "nullable": False},
            "support_total": {"type": "Int", "nullable": False},
            "support_ratio": {"type": "Decimal", "nullable": False},
            "lift": {"type": "Decimal", "nullable": False},
            "valid_from": {"type": "Int", "nullable": False},
            "valid_to": {"type": "Int", "nullable": True},
            # Event: "promoted" / "demoted" / "seed" … or "snapshot" / "drift"
            # for the older point-in-time reports.
            "change_reason": {"type": "String", "nullable": True},
            "note": {"type": "String", "nullable": True},       # the person's reason
            "changed_by": {"type": "String", "nullable": True},
        },
    },
}

# Table deletion order — linked tables first
DELETE_ORDER = ["help_impressions", "help_articles", "rule_revisions", "prediction_log", "overrides", "bank_transactions", "invoices", "employees", "customers", "corporate_entities", "cache_entries"]


def load_fixture(name: str) -> list[dict]:
    """Load a JSON fixture file from the data directory."""
    path = DATA_DIR / f"{name}.json"
    if not path.exists():
        raise FileNotFoundError(
            f"Fixture file not found: {path}. "
            f"Run 'python data/generate_fixtures.py' first."
        )
    with open(path) as f:
        return json.load(f)


def create_schema(client: AitoClient, table_name: str, schema: dict) -> None:
    """Create or replace a table schema in Aito."""
    print(f"  Creating schema for '{table_name}'...")
    client._request("PUT", f"/schema/{table_name}", json=schema)


def upload_data(client: AitoClient, table_name: str, records: list[dict]) -> None:
    """Upload records to an Aito table in batches."""
    batch_size = 1000
    total = len(records)
    for i in range(0, total, batch_size):
        batch = records[i : i + batch_size]
        client._request("POST", f"/data/{table_name}/batch", json=batch)
        uploaded = min(i + batch_size, total)
        if uploaded % 10000 == 0 or uploaded == total:
            print(f"  Uploaded {uploaded}/{total} records to '{table_name}'")


def optimize_table(client: AitoClient, table_name: str) -> None:
    """Optimize an Aito table for faster query performance.

    Compacts the table's index — speeds up _predict, _relate, and
    _evaluate. Critical after bulk ingest: without it, a fresh
    1 M-row table answers `_search limit:1` in 25 s instead of
    250 ms.

    Uses the **jobs-based** endpoint (POST /jobs/data/{table}/optimize)
    so the call doesn't race the still-running ingest jobs. The sync
    POST /data/{table}/optimize used to time out client-side at
    120 s when called immediately after a 1 M-row bulk ingest, with
    the loader's best-effort try/except swallowing the error and
    leaving the table un-optimized.

    Best-effort: if the job submit / poll fails, log loudly and move
    on — the data is still correct, just slow.
    """
    import time as _time
    print(f"  Optimizing '{table_name}' (jobs-based)...")
    t0 = _time.monotonic()
    try:
        job = client._request(
            "POST", f"/jobs/data/{table_name}/optimize", json={},
        )
        job_id = job.get("id")
        if not job_id:
            raise AitoError(f"optimize job submit returned no id: {job}")

        # Poll until the job finishes. /jobs/{id} returns finishedAt
        # once the optimize is done; absent until then.
        while True:
            status = client._request("GET", f"/jobs/{job_id}", timeout=60)
            if status.get("finishedAt"):
                break
            _time.sleep(2)
        elapsed = _time.monotonic() - t0
        print(f"    optimized in {elapsed:.1f}s (job {job_id[:8]})")
    except AitoError as exc:
        elapsed = _time.monotonic() - t0
        print(f"    !! optimize FAILED for '{table_name}' after {elapsed:.1f}s: {exc}")
        print(f"    !! queries against '{table_name}' will be slow until you re-run optimize.")


def delete_table(client: AitoClient, table_name: str) -> None:
    """Delete a table and its data from Aito."""
    print(f"  Deleting table '{table_name}'...")
    try:
        client._request("DELETE", f"/schema/{table_name}")
    except AitoError as exc:
        if exc.status_code == 404:
            print(f"  Table '{table_name}' does not exist, skipping.")
        else:
            raise


def preflight(client: AitoClient) -> str:
    """Can this instance be loaded? "ready" (it has tables), "empty", or exit.

    The probe reads `customers`, the first table the loader creates. On a
    fresh engine that table does not exist yet and Aito answers 400 ("no
    such table 'customers': this database lists no tables", v2.14.2). A 400
    can mean other things too, so it counts as "empty" only when the schema
    then reads (200) and lists no `customers`: the engine answered, with the
    key accepted. The schema is read only after a 400, because on a large
    instance it can be slow. Anything else stops the load.
    """
    try:
        client._request("POST", "/_search", json={"from": "customers", "limit": 1})
        return "ready"
    except AitoError as exc:
        if exc.status_code != 400:
            print(f"Error: cannot load Aito: {exc}")
            sys.exit(1)
        probe_error = exc
    try:
        tables = client._request("GET", "/schema").get("schema", {})
    except AitoError as exc:
        print(f"Error: cannot load Aito: reading customers gave {probe_error}, "
              f"and the schema did not read either: {exc}")
        sys.exit(1)
    if "customers" in tables:
        print(f"Error: cannot load Aito: customers exists, yet reading it gave {probe_error}")
        sys.exit(1)
    return "empty"


def run(reset: bool = False) -> None:
    """Main entry point for the data loader."""
    config = load_config()
    client = AitoClient(config)

    state = preflight(client)
    print(f"Connected to Aito at {config.aito_api_url}"
          + (" (no tables yet)" if state == "empty" else ""))

    if reset:
        print("\nResetting — deleting existing tables...")
        for table_name in DELETE_ORDER:
            delete_table(client, table_name)

    print("\nCreating schemas...")
    for table_name, schema in SCHEMAS.items():
        create_schema(client, table_name, schema)

    # Load and upload each table that has fixture data
    print("\nUploading data...")
    fixture_names = [
        "customers", "corporate_entities", "employees",
        "invoices", "bank_transactions", "overrides",
        "help_articles", "help_impressions",
    ]
    total_records = 0
    uploaded_tables = []
    for table_name in fixture_names:
        try:
            records = load_fixture(table_name)
            upload_data(client, table_name, records)
            total_records += len(records)
            uploaded_tables.append(table_name)
        except FileNotFoundError:
            print(f"  Skipping '{table_name}' (no fixture file)")

    # Optimize tables for faster query performance after bulk upload
    print("\nOptimizing tables...")
    for table_name in uploaded_tables:
        optimize_table(client, table_name)

    print(f"\nDone. Loaded {total_records} total records.")


if __name__ == "__main__":
    reset = "--reset" in sys.argv
    run(reset=reset)
