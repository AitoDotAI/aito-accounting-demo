"""`./do load-data` loads into an empty engine.

The loader checked that Aito is reachable with a v1 `_search` on
`customers`, the first table it is about to create. On a fresh engine
that table cannot exist yet, so v2.14.2 answers 400 "no such table
'customers': this database lists no tables", and the loader said "Cannot
connect to Aito" and created nothing (a dry run, 24.12). A 400 means the
engine answered and accepted the key; only no answer, or a refused key,
means it cannot be loaded.
"""

import pytest

from src import data_loader
from src.aito_client import AitoError


class Answers:
    """`_search` raises `error` (or answers); `GET /schema` answers `schema` or raises it."""

    def __init__(self, error: AitoError | None, schema=None):
        self.error = error
        self.schema = {"schema": {}} if schema is None else schema
        self.asked = []

    def _request(self, method, path, json=None, **kwargs):
        self.asked.append((method, path))
        if path == "/schema":
            if isinstance(self.schema, AitoError):
                raise self.schema
            return self.schema
        if self.error:
            raise self.error
        return {"hits": []}


EMPTY_ENGINE = AitoError(
    "Aito returned 400 for POST /_search: no such table 'customers': this database lists no tables",
    status_code=400, body={"status": 400})


def test_an_engine_with_tables_is_ready():
    assert data_loader.preflight(Answers(None)) == "ready"


def test_an_empty_engine_is_reachable_and_can_be_loaded():
    assert data_loader.preflight(Answers(EMPTY_ENGINE)) == "empty"


@pytest.mark.parametrize("error", [
    AitoError("Aito request failed: POST /_search: Connection refused"),       # no answer
    AitoError("Aito returned 401 for POST /_search", status_code=401),        # key refused
    AitoError("Aito returned 403 for POST /_search", status_code=403),
    AitoError("Aito returned 503 for POST /_search", status_code=503),
])
def test_no_answer_or_a_refused_key_stops_the_load(error):
    with pytest.raises(SystemExit):
        data_loader.preflight(Answers(error))


def test_a_400_counts_as_empty_only_when_the_schema_answers_and_lists_no_customers():
    # A 400 can also mean a malformed body or a future validation change.
    # The schema read proves the engine answered with the key accepted.
    unreadable = AitoError("Aito returned 500 for GET /schema", status_code=500)
    with pytest.raises(SystemExit):
        data_loader.preflight(Answers(EMPTY_ENGINE, schema=unreadable))

    with pytest.raises(SystemExit):   # customers exists, yet the read failed: not "empty"
        data_loader.preflight(Answers(EMPTY_ENGINE, schema={"schema": {"customers": {"type": "table"}}}))


def test_an_engine_with_tables_is_not_asked_for_its_schema():
    # /schema can be slow on a large instance; it is read only after a 400.
    client = Answers(None)
    data_loader.preflight(client)
    assert ("GET", "/schema") not in client.asked
