"""Cross-origin access is off unless CORS_ORIGINS names the origin.

The frontend is served by this same app (and proxied through Next.js in
development), so its requests are same-origin and need no CORS headers.
`allow_origins=["*"]` let any other site's script call the API from a
visitor's browser and read the answers. Now the allowed origins come from
CORS_ORIGINS (comma-separated) and the default is none.

The origin list is read when the app is built, so the case with
CORS_ORIGINS set runs the app in a fresh interpreter. It points the app at
an unroutable Aito URL and turns its background threads off: nothing here
talks to Aito.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

from fastapi.testclient import TestClient

import src.app as app_module

FOREIGN = "https://evil.example"
ROOT = Path(__file__).resolve().parent.parent

# A route that answers without Aito.
PATH = "/api/demo/today"


def test_a_foreign_origin_gets_no_allow_origin_header_by_default():
    response = TestClient(app_module.app).get(PATH, headers={"Origin": FOREIGN})

    assert response.status_code == 200
    assert "access-control-allow-origin" not in response.headers


def test_a_foreign_preflight_is_not_allowed_by_default():
    response = TestClient(app_module.app).options(PATH, headers={
        "Origin": FOREIGN, "Access-Control-Request-Method": "POST"})

    assert response.headers.get("access-control-allow-origin") != "*"
    assert response.headers.get("access-control-allow-origin") != FOREIGN


def test_a_same_origin_request_still_works():
    client = TestClient(app_module.app, base_url="https://accounting.aito.ai")

    response = client.get(PATH, headers={"Origin": "https://accounting.aito.ai"})

    assert response.status_code == 200
    assert "date" in response.json()


_PROBE = """
import json, sys
from fastapi.testclient import TestClient
import src.app as app_module
client = TestClient(app_module.app)
out = {}
for origin in sys.argv[1:]:
    r = client.get("%s", headers={"Origin": origin})
    out[origin] = r.headers.get("access-control-allow-origin")
print(json.dumps(out))
""" % PATH


def test_an_origin_listed_in_cors_origins_is_allowed():
    env = {
        **os.environ,
        "CORS_ORIGINS": "https://accounting.aito.ai, https://partner.example",
        # Unroutable on purpose, and set explicitly so a local dotenv file
        # cannot point this interpreter at a real instance.
        "AITO_API_URL": "http://aito.invalid",
        "AITO_API_KEY": "not-a-key",
        "AITO_SKIP_STARTUP_WARMUP": "1",
        "CACHE_WATCH_SECONDS": "0",
        "RULES_RESTORE_SECONDS": "0",
    }
    env.pop("AITO_V2_ENV", None)
    env.pop("PYTHONPATH", None)

    result = subprocess.run(
        [sys.executable, "-c", _PROBE, "https://partner.example", FOREIGN],
        cwd=ROOT, env=env, capture_output=True, text=True, timeout=60,
    )

    assert result.returncode == 0, result.stderr
    allowed = json.loads(result.stdout.strip().splitlines()[-1])
    assert allowed == {"https://partner.example": "https://partner.example", FOREIGN: None}
