"""What does Aito v2 answer to a search on a table that does not exist?

The margin card (src/margin_report.py) must tell "the step-2 books are not
loaded" apart from "the query is wrong". This records both answers through
the app's own v2 client: a search on a missing table, and a search naming a
missing field on an existing table. Loopback engine only; synthetic rows.
"""

import json
import os
import sys
from pathlib import Path
from urllib.parse import urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.aito_client import AitoError  # noqa: E402
from src.aito_v2_client import AitoV2Client  # noqa: E402

BASE = os.environ.get("AITO_PROBE_URL", "http://127.0.0.1:19851")
if urlparse(BASE).hostname not in ("127.0.0.1", "localhost", "::1"):
    sys.exit(f"refusing a non-loopback engine: {BASE}")


def answer(call):
    try:
        result = call()
        return {"status": 200, "hits": len(result.get("hits", []))}
    except AitoError as exc:
        return {"status": exc.status_code, "message": str(exc)[:400], "body": exc.body}


def main() -> int:
    client = AitoV2Client(BASE, api_key="local-auth-disabled")
    client.create_collection("payroll_present", {"customer_id": {"type": "String"}, "amount": {"type": "Decimal"}})
    client.insert_batch("payroll_present", [{"customer_id": "A", "amount": 1.0}])
    results = {
        "missing_table": answer(lambda: client.search("sales_invoices", {"customer_id": "A"}, limit=10)),
        "missing_field": answer(lambda: client.search("payroll_present", {"no_such_field": "A"}, limit=10)),
        "control_present": answer(lambda: client.search("payroll_present", {"customer_id": "A"}, limit=10)),
    }
    print(json.dumps(results, indent=1, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
