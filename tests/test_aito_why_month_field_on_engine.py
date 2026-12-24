"""`aito_why`'s month field, run on a real engine: it selects exactly the month's rows.

The package tests check the query body. What decides correctness is how
Aito answers it: whether `{"month": "2026-04"}` inside `$on` selects
exactly that month's rows. This test loads a small synthetic table that
holds each month twice, as a "YYYY-MM" field and as a "YYYY-MM-DD" date,
and checks that the month field and the date range give the same rows and
the same lifts.

It needs a throwaway engine on loopback, and is skipped without one:

    docker run -d --rm --name aito-why-month -p 127.0.0.1:19853:9005 \\
        -e AITO_DISABLE_AUTH=true ghcr.io/aitohq/aito:v2.14.1
    AITO_WHY_ENGINE_URL=http://127.0.0.1:19853 uv run pytest tests/test_aito_why_month_field_on_engine.py
    docker stop aito-why-month
"""

import os
import random
from urllib.parse import urlparse

import pytest

from aito_why import month_range, month_selector, relate_query, shift_month, unusual_this_month
from src.aito_v2_client import AitoV2Client

ENGINE = os.environ.get("AITO_WHY_ENGINE_URL")
TABLE = "aito_why_month_field_check"
MONTHS = ["2026-02", "2026-03", "2026-04", "2026-05"]
MONTH = "2026-04"

pytestmark = pytest.mark.skipif(not ENGINE, reason="set AITO_WHY_ENGINE_URL to a loopback engine")


def orders() -> list[dict]:
    """60 orders a month for two shops; in April shop S1 sells far more of product B."""
    rng = random.Random(20261224)
    rows = []
    for month in MONTHS:
        for i in range(60):
            shop = "S1" if i % 2 == 0 else "S2"
            weights = [1, 4, 1] if (month == MONTH and shop == "S1") else [3, 1, 2]
            rows.append({
                "order_id": f"{month}-{i:03d}",
                "shop_id": shop,
                "month": month,
                "day": f"{month}-{rng.randint(1, 28):02d}",
                "product": rng.choices(["A", "B", "C"], weights)[0],
            })
    return rows


@pytest.fixture(scope="module")
def engine():
    if urlparse(ENGINE).hostname not in ("127.0.0.1", "localhost", "::1"):
        pytest.fail(f"refusing a non-loopback engine: {ENGINE}")
    client = AitoV2Client(ENGINE, api_key="unused")
    client.create_collection(TABLE, {
        "order_id": {"type": "String"}, "shop_id": {"type": "String"},
        "month": {"type": "String"}, "day": {"type": "String"}, "product": {"type": "String"},
    })
    rows = orders()
    client.insert_batch(TABLE, rows)
    yield client, rows
    client.delete_collection(TABLE)


def test_the_month_field_selects_exactly_the_months_rows(engine):
    client, rows = engine
    scope = {"shop_id": "S1"}
    expected = sum(1 for r in rows if r["month"] == MONTH and r["shop_id"] == "S1")

    selected = client.query({"from": TABLE, "where": {"$and": [month_selector(MONTH, month_field="month"), scope]},
                             "limit": len(rows)})["hits"]
    response = client.query(relate_query(TABLE, scope, MONTH, "product", month_field="month"))

    # Every month has the same row count, so the count alone cannot tell
    # April from May: the months of the rows returned can.
    assert {h["month"] for h in selected} == {MONTH} and len(selected) == expected
    assert response["hits"], "the relate returned nothing"
    for hit in response["hits"]:
        assert int(hit["fs"]["fCondition"]) == expected, hit


def test_the_month_field_and_the_date_range_give_the_same_lifts(engine):
    client, rows = engine
    scope = {"shop_id": "S1"}
    in_month = sum(1 for r in rows if r["month"] == MONTH and r["shop_id"] == "S1")

    by_month = unusual_this_month(client.query, TABLE, scope, MONTH, "product",
                                  rows_in_month=in_month, month_field="month")
    by_date = unusual_this_month(client.query, TABLE, scope, MONTH, "product",
                                 rows_in_month=in_month, date_field="day")

    assert by_month == by_date
    assert by_month["lifts"]["B"]["lift"] > 1, "the planted April surge in B was not seen"


def test_a_date_range_on_a_month_field_selects_the_next_month_instead(engine):
    # The bug month_field exists for, measured on v2.14.1: "2026-04" sorts
    # before "2026-04-01" and "2026-05" between the bounds, so April's range
    # silently returns May's rows. No error, and every lift is May's.
    client, rows = engine
    where = {"$and": [month_range(MONTH, "month"), {"shop_id": "S1"}]}

    hits = client.query({"from": TABLE, "where": where, "limit": len(rows)})["hits"]

    assert {h["month"] for h in hits} == {shift_month(MONTH, 1)}
