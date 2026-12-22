"""PUBLIC_DEMO: the deployment anyone on the internet can use.

Every visitor of the public demo writes to and reads from the same Aito
instance, so in this mode nothing a visitor types is stored: a Form Fill
submit logs its outcome without the values, a help impression logs the
article and page without the search, and a Form Fill prediction (whose
cache key is the typed input) is not cached, nor is a help search kept in
the shared cache table (its key is the typed query). Set PUBLIC_DEMO=1 (or true,
yes) in the deployment's environment; it is off by default, as in the
ERP and e-commerce demos.

The same flag hides what the API would otherwise say about the Aito behind
it: /api/health leaves out the instance URL, /api/schema is a 404, and an
Aito failure reaches the client as `GENERIC_ERROR` -- its message carries
the method, the path and up to 500 characters of Aito's response body. The
detail is printed to stderr, where the operator reads it.
"""

import os
import sys

ENABLED = os.environ.get("PUBLIC_DEMO", "").strip().lower() in ("1", "true", "yes")

GENERIC_ERROR = "Aito request failed"


def error_text(exc: Exception, detail: str | None = None) -> str:
    """What a client is told about a failure: the detail, or in public mode
    a generic message, with the detail sent to the server log instead."""
    detail = str(exc) if detail is None else detail
    if not ENABLED:
        return detail
    print(f"error withheld from the client: {detail}", file=sys.stderr)
    return GENERIC_ERROR
