"""Shared test setup.

The per-IP rate limiter in src/rate_limit.py is process-wide, and every
TestClient request comes from the same address ("testclient"). Without a
reset, whether a test sees a 429 depends on how many requests the tests
before it made in the last minute -- that is, on suite size and speed.
"""

import pytest

from src import rate_limit


@pytest.fixture(autouse=True)
def _fresh_rate_limit_window():
    rate_limit._requests.clear()
    yield
    rate_limit._requests.clear()
