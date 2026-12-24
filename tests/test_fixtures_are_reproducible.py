"""The generated fixture is the same on every run.

`generate_fixtures.py` seeded each customer's generator with Python's
built-in `hash(customer_id)`, which is salted per process
(PYTHONHASHSEED). Two runs of the same commit produced different bank
transactions, overrides and employee names: two remote runs on 24.12
drew 8,459 and 8,475 bank transactions from the same seed. A seed must
be a stable function of the customer id.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

GENERATE_ONE_CUSTOMER = """
import json, sys
sys.path.insert(0, "data")
import generate_fixtures as g
customer = {"customer_id": "CUST-0001", "invoice_count": 40, "size_tier": "enterprise",
            "industry": "Financial services", "name": "Example Oy", "employee_count": 12}
vendors = [{"business_id": f"700000{i}-{i}", "name": f"Vendor {i} Oy", "industry": "Wholesale trade",
            "city": "Helsinki", "industry_code": "", "registration_date": "2000-01-01"} for i in range(8)]
rng = __import__("random").Random(1)
assigned = g.assign_vendors_to_customer(customer, vendors, rng)
employees = g.generate_employees(customer)
invoices, bank, overrides = g.generate_invoices_for_customer(customer, assigned, employees)
print(json.dumps([employees, invoices, bank, overrides], sort_keys=True, default=str))
"""


def generate(hash_seed: str) -> list:
    env = {**os.environ, "PYTHONHASHSEED": hash_seed}
    env.pop("PYTHONPATH", None)
    out = subprocess.run([sys.executable, "-c", GENERATE_ONE_CUSTOMER], cwd=ROOT, env=env,
                         capture_output=True, text=True, check=True)
    return json.loads(out.stdout.strip().splitlines()[-1])


def test_one_customer_is_generated_the_same_whatever_the_hash_salt():
    assert generate("1") == generate("2")
