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
    def __init__(self, error: AitoError | None):
        self.error = error

    def _request(self, method, path, json=None, **kwargs):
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
