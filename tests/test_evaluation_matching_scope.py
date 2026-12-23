"""Evaluating Payment Matching's linked invoice ranks only the tenant's own invoices.

`bank_transactions.invoice_id` links to `invoices`, whose rows belong to
every tenant. With `customer_id` in the where as evidence only, Aito ranks
every tenant's invoices as candidates, and `cases[].predicted`, which the
quality page prints verbatim, can name another tenant's invoice. The
filter on the linked row (`invoice_id.customer_id`) is the bound, as the
live matcher has it (src/matching_service.py) and as the approver target
has it here (tests/test_evaluation_approver_scope.py). Found by the audit
of linked-field queries, 23.12.2026 (td-20261217084440719210).
"""

from src.evaluation_service import run_evaluation

TENANT_A, TENANT_B = "CUST-0001", "CUST-0002"


class CandidateClient:
    """Answers _evaluate the way Aito ranks a link: from whichever invoices the where allows.

    Tenant B's invoice is the better candidate here, so it wins whenever it
    is allowed to compete.
    """

    INVOICES = [(f"{TENANT_B}-INV-000001", TENANT_B, 0.7), (f"{TENANT_A}-INV-000001", TENANT_A, 0.6)]

    def __init__(self):
        self.bodies: list[dict] = []

    def evaluate(self, body, timeout=None):
        self.bodies.append(body)
        where = body["evaluate"]["where"]
        allowed = [i for i in self.INVOICES
                   if "invoice_id.customer_id" not in where or where["invoice_id.customer_id"] == i[1]]
        top_id, _, p = max(allowed, key=lambda i: i[2])
        return {
            "accuracy": 0.0, "baseAccuracy": 0.0, "accuracyGain": 0.0, "meanRank": 2.0,
            "geomMeanP": p, "testSamples": 1, "trainSamples": 40,
            "cases": [{"testCase": {"transaction_id": "TXN-1", "invoice_id": f"{TENANT_A}-INV-000001"},
                       "accurate": top_id == f"{TENANT_A}-INV-000001",
                       "top": {"feature": top_id, "$p": p, "field": "invoice_id"}}],
        }


def test_tenant_as_evaluation_never_prints_tenant_bs_invoice_id():
    client = CandidateClient()

    result = run_evaluation(client, TENANT_A, "matching", "invoice_id", ["description", "amount"], limit=50)

    predicted = [c["predicted"] for c in result["cases"]]
    assert predicted and not any(p.startswith(TENANT_B) for p in predicted), predicted
    assert client.bodies[0]["evaluate"]["where"]["invoice_id.customer_id"] == TENANT_A


def test_the_vendor_name_target_is_not_given_the_invoice_filter():
    client = CandidateClient()
    client.evaluate = lambda body, timeout=None: (client.bodies.append(body) or
                                                  {"accuracy": 1.0, "testSamples": 0, "cases": []})

    run_evaluation(client, TENANT_A, "matching", "vendor_name", ["description", "amount"], limit=50)

    assert "invoice_id.customer_id" not in client.bodies[0]["evaluate"]["where"]
