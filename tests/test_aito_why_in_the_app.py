"""The CFO view's "why it moved" runs on the `aito_why` package, unchanged.

The package is what other demos install; these tests hold the app to it.
The CFO view's own tests (test_spend_report, test_unusual_this_month,
test_cfo_report) pass unchanged on top of it.
"""

import aito_why

from src.aito_v2_client import AitoV2Client
from src.spend_report import CAPEX_ACCOUNT
from src.unusual_this_month import month_range

SCOPE = {"customer_id": "CUST-0000", "routed": True, "gl_code": {"$not": CAPEX_ACCOUNT}}


class Recording(AitoV2Client):
    def __init__(self):
        super().__init__("http://127.0.0.1:9", api_key="unused")
        self.bodies = []

    def _request(self, method, path, json=None, timeout=None):
        self.bodies.append(json)
        return {"hits": []}


def test_the_app_sends_aito_why_s_relate_body_byte_for_byte_on_v2():
    client = Recording()

    client.relate_features("invoices", SCOPE, month_range("2025-12"), ["vendor"], limit=aito_why.RELATE_LIMIT)

    assert client.bodies == [aito_why.relate_query("invoices", SCOPE, "2025-12", "vendor",
                                                   date_field="invoice_date")]


def test_the_packages_conjunction_is_the_clients():
    from src.aito_v2_client import as_conjunction

    for where in (SCOPE, {"customer_id": "C"}, {"$and": [{"a": 1}]}, {}):
        assert aito_why.as_conjunction(where) == as_conjunction(where)
