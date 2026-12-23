#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

cmd_help() {
  cat <<EOF
Usage: ./do <command>

Commands:
  help            Show this help

  Data pipeline:
    fetch-companies   Download Finnish companies from PRH YTJ API
    generate-data     Generate fixture data (--small / --medium / default 1M)
    load-data         Upload fixture data to Aito (and optimize tables)
    reset-data        Drop all tables and reload from fixtures
    v2-build          Build the dataset as v2 collections in an env (Aito v2 API)
    optimize          Optimize Aito tables for faster queries
    warm-cache        Pre-warm API cache for top customers
    precompute        Pre-compute predictions for demo views
    precompute-v2     Same, computed through the v2 API (env v2-demo)

  Development:
    dev               Start the backend API server (port 8200)
    dev-v2            Same, but served against the Aito v2 API (env v2-demo)
    frontend-dev      Start Next.js dev server (port 3000)
    frontend-build    Build Next.js static export
    frontend-test     Frontend unit tests, incl. the customer-fetch scan (part of check)
    demo              Open the demo in browser

  Testing:
    test              Run unit tests (pytest)
    aito-check        Assert every Aito query pattern against live data (--v2)
    verify-demo       Walk the demo path against a running server
    eval-matching     Measure payment->invoice matching accuracy vs ground truth
    audit             Coherence audit across every view (--accuracy, --v2)
    book              Run book tests (Aito examination notebooks)
    book-update       Update book test HTTP snapshots (not the baselines)
    book-accept       Accept current output as the expected baseline (review first!)
                      Refuses a baseline where two entities share one
                      measurement; override with --i-know
    book-capture      Capture fresh snapshots from live Aito
    prove-assertions  Break every book assertion and require it to fail

  Deployment:
    docker-build      Build the Docker image (frontend + API + precomputed)
    docker-run        Run the image locally on http://localhost:8200
    azure-deploy      Push image + deploy to Azure (see docs/deploy-azure.md)

  Other:
    screenshots       Capture screenshots of all views (--mobile / -m for iPhone)
    fmt               Format code
    check             Pre-merge gate (test + fmt + aito-check)

EOF
}

cmd_dev() {
  echo "Starting Predictive Ledger API on http://localhost:8200"
  if [[ -d "$SCRIPT_DIR/frontend/out" ]]; then
    echo "  Frontend: serving Next.js build from frontend/out/"
  else
    echo "  Frontend: not built. Run ./do frontend-build first."
  fi
  cd "$SCRIPT_DIR"
  uv run uvicorn src.app:app --reload --port 8200
}

cmd_frontend_dev() {
  echo "Starting Next.js dev server on http://localhost:3000"
  echo "  API proxy → http://localhost:8200 (start ./do dev in another terminal)"
  cd "$SCRIPT_DIR/frontend"
  npx next dev -p 3000
}

# The scan in customer-fetch-gate.test.ts is what keeps a page from fetching
# for the default customer before the URL's is known; it must run in the gate,
# not only when someone remembers to. The browser tests (frontend/e2e/) need a
# build and a Chrome, so they are run by hand: see their header.
cmd_frontend_test() {
  cd "$SCRIPT_DIR/frontend"
  if [ ! -d node_modules/typescript ]; then
    echo "frontend/node_modules is missing: run 'npm ci' in frontend/ first." >&2
    return 1
  fi
  env -u PYTHONPATH node --test lib/__tests__/*.test.ts
}

cmd_frontend_build() {
  echo "Building Next.js static export..."
  cd "$SCRIPT_DIR/frontend"
  npx next build
  echo "Built to frontend/out/ — ./do dev will serve it."
}

cmd_demo() {
  if curl -s -o /dev/null http://localhost:8200/api/health 2>/dev/null; then
    echo "Opening http://localhost:8200"
    if command -v xdg-open &>/dev/null; then
      xdg-open "http://localhost:8200"
    elif command -v open &>/dev/null; then
      open "http://localhost:8200"
    else
      echo "Open manually: http://localhost:8200"
    fi
  else
    echo "Backend not running. Start with: ./do dev"
    echo "Start with: ./do dev"
  fi
}

cmd_fetch_companies() {
  echo "Downloading Finnish companies from PRH YTJ API..."
  cd "$SCRIPT_DIR"
  uv run python data/fetch_companies.py
}

cmd_optimize() {
  echo "Optimizing Aito tables..."
  cd "$SCRIPT_DIR"
  uv run python -c "
from src.config import load_config
from src.aito_client import AitoClient
from src.data_loader import optimize_table, SCHEMAS
client = AitoClient(load_config())
for table_name in SCHEMAS:
    optimize_table(client, table_name)
print('Done.')
"
}

cmd_warm_cache() {
  cd "$SCRIPT_DIR"
  uv run python scripts/warm_cache.py "$@"
}

cmd_load_data() {
  cd "$SCRIPT_DIR"
  uv run python -m src.data_loader
}

cmd_reset_data() {
  cd "$SCRIPT_DIR"
  uv run python -m src.data_loader --reset
}

cmd_generate_data() {
  cd "$SCRIPT_DIR"
  uv run python data/generate_fixtures.py "$@"
}

# Build the dataset as Aito v2 collections in an environment. Defaults to
# v2-demo; pass --reset to drop existing tables first, or e.g.
# `--only invoices --customer CUST-0000` for a fast slice. See ADR 0017.
# Note: env names may not start with `env.` — that prefix is reserved.
cmd_v2_build() {
  cd "$SCRIPT_DIR"
  uv run python -m src.data_loader_v2 --env "${AITO_V2_ENV:-v2-demo}" "$@"
}

# Serve the demo against the Aito v2 API (env `v2-demo` by default).
# The v1 path is untouched: `./do dev` runs exactly as before.
cmd_dev_v2() {
  export AITO_V2_ENV="${AITO_V2_ENV:-v2-demo}"
  echo "Serving against Aito v2 — env '$AITO_V2_ENV'"
  echo "  (help stays on v1; first load of a heavy view computes live)"
  cmd_dev
}

# Promote each tenant's currently-routing rules once, so routing is
# unchanged on the day governance lands (ADR 0025). Idempotent.
cmd_seed_rules() {
  cd "$SCRIPT_DIR"
  uv run python scripts/seed_promoted_rules.py "$@"
}

cmd_precompute() {
  cd "$SCRIPT_DIR"
  echo "Pre-computing predictions for all customers..."
  echo "  (~3min/customer sequentially; pass --workers 4 for ~4x speedup)"
  uv run python data/precompute_predictions.py "$@"
}

# Same pass, computed through the v2 API. Exports AITO_V2_ENV before the
# script imports, because the precompute store reads it at import time to
# choose its key namespace — set it late and v2 answers land under v1 keys.
cmd_precompute_v2() {
  # AITO_V2_ENV may name an env branch, or be `master` for v2 against
  # master with no /env/ segment — the end state of a cutover.
  export AITO_V2_ENV="${AITO_V2_ENV:-v2-demo}"
  echo "Pre-computing against Aito v2 — $AITO_V2_ENV"
  echo "  (writes v2:-prefixed keys and data/precomputed/v2/; v1 output untouched)"
  cmd_precompute --v2 "$@"
}

# AITO_V2_ENV is UNSET here on purpose. The unit tests are hermetic, but
# `precompute_store` reads that variable at import time to choose its key
# namespace, so an exported value makes the fallback-file tests look for
# `v2:`-prefixed keys and fail. A test suite must not depend on the shell
# it was launched from.
cmd_test() {
  cd "$SCRIPT_DIR"
  # PYTHONPATH is unset for the same reason the servers unset it: on a
  # NixOS host it puts python3.11 site-packages ahead of this venv, and
  # pydantic_core then fails to import Sentinel from a 4.11
  # typing_extensions. Harmless anywhere PYTHONPATH is already empty.
  env -u AITO_V2_ENV -u PYTHONPATH uv run pytest tests/ aito_why/tests/ -v
}

# ── Deployment ────────────────────────────────────────────────────

DOCKER_IMAGE="${DOCKER_IMAGE:-predictive-ledger}"
DOCKER_TAG="${DOCKER_TAG:-latest}"

cmd_docker_build() {
  cd "$SCRIPT_DIR"
  if [ ! -d "data/precomputed" ] || [ -z "$(ls -A data/precomputed 2>/dev/null)" ]; then
    echo "Warning: data/precomputed/ is empty. Run ./do precompute first," >&2
    echo "or the image will fall back to live Aito calls on every request." >&2
  fi
  docker build -t "${DOCKER_IMAGE}:${DOCKER_TAG}" .
  echo
  echo "Built ${DOCKER_IMAGE}:${DOCKER_TAG}"
  echo "Run with: ./do docker-run"
}

cmd_docker_run() {
  cd "$SCRIPT_DIR"
  if [ ! -f .env ]; then
    echo "Error: .env file not found. Aito credentials must be in .env." >&2
    exit 1
  fi
  docker run --rm -it \
    --env-file .env \
    -p 8200:8200 \
    "${DOCKER_IMAGE}:${DOCKER_TAG}"
}

cmd_azure_deploy() {
  cd "$SCRIPT_DIR"
  if [ ! -f docs/deploy-azure.md ]; then
    echo "See docs/deploy-azure.md for one-time Azure setup." >&2
    exit 1
  fi
  : "${AZURE_RESOURCE_GROUP:?set AZURE_RESOURCE_GROUP (e.g. predictive-ledger-rg)}"
  : "${AZURE_REGISTRY:?set AZURE_REGISTRY (your ACR name, no .azurecr.io suffix)}"
  : "${AZURE_APP_NAME:?set AZURE_APP_NAME (e.g. predictive-ledger)}"

  local full="${AZURE_REGISTRY}.azurecr.io/${DOCKER_IMAGE}:${DOCKER_TAG}"

  echo "→ Building image"
  docker build -t "$full" .

  echo "→ Pushing to ${AZURE_REGISTRY}.azurecr.io"
  az acr login --name "$AZURE_REGISTRY"
  docker push "$full"

  echo "→ Updating Container App ${AZURE_APP_NAME}"
  az containerapp update \
    --name "$AZURE_APP_NAME" \
    --resource-group "$AZURE_RESOURCE_GROUP" \
    --image "$full"

  echo
  echo "Deployed. Tail logs with:"
  echo "  az containerapp logs show -n $AZURE_APP_NAME -g $AZURE_RESOURCE_GROUP --follow"
}

cmd_fmt() {
  echo "No formatter configured yet."
}

cmd_screenshots() {
  # Pass --mobile or -m to capture at iPhone 13 viewport (390 x 844).
  # Default is desktop (1440 x 900). Either mode also captures the
  # help drawer overlay since it's a separate UI surface that
  # mobile-layout regressions can hit even when the underlying
  # routes look fine.
  local mode="desktop"
  for arg in "$@"; do
    case "$arg" in
      --mobile|-m) mode="mobile" ;;
    esac
  done

  echo "Capturing screenshots ($mode)..."
  echo "  Waiting for API and cache warmup..."
  local out_dir="$SCRIPT_DIR/screenshots"
  if [ "$mode" = "mobile" ]; then out_dir="$SCRIPT_DIR/screenshots/mobile"; fi
  mkdir -p "$out_dir"

  # Wait for server + full cache warmup by polling the slowest endpoints
  for ep in /api/invoices/pending /api/matching/pairs /api/rules/candidates /api/anomalies/scan /api/quality/overview; do
    for i in $(seq 1 60); do
      result=$(curl -s http://localhost:8200${ep} 2>/dev/null)
      if [ -n "$result" ] && echo "$result" | grep -qv '"Loading"'; then
        break
      fi
      sleep 2
    done
  done
  echo "  All endpoints ready."

  # Ensure playwright-core is available
  if [ ! -d "$SCRIPT_DIR/frontend/node_modules/playwright-core" ]; then
    (cd "$SCRIPT_DIR/frontend" && npm install --save-dev playwright-core@1.52.0 --silent)
  fi

  # Find chromium binary from nix
  local chrome="${PLAYWRIGHT_BROWSERS_PATH}/chromium-1169/chrome-linux/chrome"
  if [ ! -x "$chrome" ]; then
    echo "Error: chromium not found at $chrome" >&2
    echo "Set PLAYWRIGHT_BROWSERS_PATH or enter the nix shell." >&2
    exit 1
  fi

  MODE="$mode" OUT_DIR="$out_dir" CHROME="$chrome" node -e "
    const { chromium } = require('$SCRIPT_DIR/frontend/node_modules/playwright-core');
    const mode = process.env.MODE;
    const outDir = process.env.OUT_DIR;
    (async () => {
      const browser = await chromium.launch({ executablePath: process.env.CHROME, headless: true });
      const ctxOpts = mode === 'mobile'
        ? { viewport: { width: 390, height: 844 }, deviceScaleFactor: 2, isMobile: true, hasTouch: true, userAgent: 'iPhone' }
        : { viewport: { width: 1440, height: 900 } };
      const ctx = await browser.newContext(ctxOpts);
      const routes = [
        ['00-home','/'],
        ['01-invoices','/invoices/'],
        ['02-formfill','/formfill/'],
        ['03-matching','/matching/'],
        ['04-rulemining','/rulemining/'],
        ['05-anomalies','/anomalies/'],
        ['06-quality-overview','/quality/overview/'],
        ['07-quality-rules','/quality/rules/'],
        ['08-quality-predictions','/quality/predictions/'],
        ['09-quality-overrides','/quality/overrides/'],
      ];
      for (const [name, path] of routes) {
        const pg = await ctx.newPage();
        await pg.goto('http://localhost:8200' + path).catch(()=>{});
        await pg.waitForTimeout(2500);
        await pg.screenshot({ path: outDir + '/' + name + '.png' });
        console.log('  captured ' + name);
        await pg.close();
      }
      // Help drawer overlay — separate surface that has its own
      // mobile vs desktop layout. Captured against /invoices.
      const hp = await ctx.newPage();
      await hp.goto('http://localhost:8200/invoices/').catch(()=>{});
      await hp.waitForTimeout(2000);
      await hp.click('.help-fab').catch(()=>{});
      await hp.waitForTimeout(800);
      await hp.screenshot({ path: outDir + '/10-help-drawer.png' });
      console.log('  captured 10-help-drawer');
      await hp.close();
      await browser.close();
    })();
  "
  echo "Done. Screenshots in $out_dir/"
}

# The book baselines record ONE backend's output -- a `.md` cannot hold
# both v1's and v2's numbers -- and they are recorded against v2. Default
# the switch so `./do book` works without ceremony; override it to point
# at another environment, e.g. AITO_V2_ENV=master after the cutover.
cmd_book() {
  export AITO_V2_ENV="${AITO_V2_ENV:-v2-demo}"
  echo "Running book tests against Aito v2 — $AITO_V2_ENV"
  cd "$SCRIPT_DIR"
  uv run booktest -v book/ "$@"
}

# NOTE: `-u` updates the recorded HTTP snapshots, not the expected
# output. A test whose baseline is missing or stale still reports a diff
# after this — use `book-accept` for that.
cmd_book_update() {
  export AITO_V2_ENV="${AITO_V2_ENV:-v2-demo}"
  echo "Updating book test snapshots... ($AITO_V2_ENV)"
  cd "$SCRIPT_DIR"
  uv run booktest -v -u book/ "$@"
}

# Accept the current output as the new expected baseline, for the tests
# that currently differ (`-c` skips the passing ones).
#
# READ THE DIFF FIRST. A snapshot baseline records whatever the system
# did at capture time, defect included — a silently dropped filter
# returning 200 with extra rows snapshots perfectly cleanly. Review with
# `./do book` and the files under books/.out/ before running this.
# Before accepting, refuse a baseline in which two different entities
# share one measurement -- the shape a dropped condition leaves behind
# (8324912 removed two such baselines). `--i-know` accepts anyway.
cmd_book_accept() {
  export AITO_V2_ENV="${AITO_V2_ENV:-v2-demo}"
  cd "$SCRIPT_DIR"

  local check=1 args=()
  for arg in "$@"; do
    if [ "$arg" = "--i-know" ]; then check=0; else args+=("$arg"); fi
  done

  if [ "$check" -eq 1 ]; then
    if ! uv run python -u scripts/baseline_collisions.py books/.out/book; then
      echo ""
      echo "Refusing to accept. Read the diff before you decide: the numbers above"
      echo "are the same for subjects that cannot share them."
      echo "If the repetition is real, accept with: ./do book-accept --i-know"
      return 1
    fi
  else
    echo "Skipping the shared-measurement check (--i-know)."
  fi

  echo "Accepting current output as the expected baseline... ($AITO_V2_ENV)"
  uv run booktest -v -c -a book/ "${args[@]}"
}

# A book assertion that cannot fail is worse than none: it prints "ok"
# and the reader takes the invariant as checked. This breaks each one in
# turn and requires the run to notice. Replays snapshots, so no network.
cmd_prove_assertions() {
  export AITO_V2_ENV="${AITO_V2_ENV:-v2-demo}"
  cd "$SCRIPT_DIR"
  uv run python -u scripts/prove_book_assertions.py "$@"
}

cmd_book_capture() {
  echo "Capturing fresh snapshots from live Aito..."
  cd "$SCRIPT_DIR"
  uv run booktest -v -u -s book/ "$@"
}

# Assert the live Aito responses still match what the app assumes.
# Needs network and credentials; `--v2` checks the v2 env instead of v1.
# `--v2` comes from AITO_V2_ENV, the same way `./do book` and
# `./do precompute` take it. After the cutover the tables live in v2 and
# the v1 client cannot open them -- `_evaluate` and `_relate` answer
# "failed to open 'invoices'" with a 400 -- so a v1 default makes the
# merge gate fail for a reason that has nothing to do with the change
# under test. Unset AITO_V2_ENV to check v1.
cmd_aito_check() {
  cd "$SCRIPT_DIR"
  local v2_flag=()
  if [[ -n "${AITO_V2_ENV:-}" && "$*" != *--v2* ]]; then
    v2_flag=(--v2)
  fi
  uv run python -u scripts/aito_check.py "${v2_flag[@]}" "$@"
}

# Measure payment->invoice matching accuracy against ground truth
# (bank_transactions.invoice_id). The matching view's "match rate" only
# counts pairs produced, never whether they are right.
cmd_eval_matching() {
  cd "$SCRIPT_DIR"
  uv run python -u scripts/evaluate_matching.py "$@"
}

# Coherence audit: hunt for results that are WRONG but still return 200 —
# an explanation shown under a value it does not describe, parts that
# don't sum to their total, a ratio that contradicts its own counts.
cmd_audit() {
  cd "$SCRIPT_DIR"
  uv run python -u scripts/audit_portfolio.py "$@"
}

# End-to-end check of the demo path against an already-running server.
# Kept separate from `check` because it needs `./do dev` in another shell.
cmd_verify_demo() {
  cd "$SCRIPT_DIR"
  uv run python -u scripts/verify_demo.py "$@"
}

# The pre-merge gate. `verify-demo` is deliberately NOT here: it needs a
# running server, so requiring it would make the gate unrunnable from a
# clean checkout. Run it separately before merging anything that touches
# an endpoint.
cmd_check() {
  cmd_test
  cmd_frontend_test
  cmd_fmt
  # Default the query checks at the environment the demo actually serves,
  # so a clean checkout does not have to know about the cutover.
  ( export AITO_V2_ENV="${AITO_V2_ENV:-master}"; cmd_aito_check )
}

case "${1:-help}" in
  help)            cmd_help ;;
  dev)             cmd_dev ;;
  frontend-dev)    cmd_frontend_dev ;;
  frontend-build)  cmd_frontend_build ;;
  frontend-test)   cmd_frontend_test ;;
  demo)            cmd_demo ;;
  load-data)       cmd_load_data ;;
  reset-data)      cmd_reset_data ;;
  generate-data)   cmd_generate_data "${@:2}" ;;
  v2-build)        cmd_v2_build "${@:2}" ;;
  precompute)      cmd_precompute "${@:2}" ;;
  precompute-v2)   cmd_precompute_v2 "${@:2}" ;;
  seed-rules)      cmd_seed_rules "${@:2}" ;;
  screenshots)     cmd_screenshots "${@:2}" ;;
  test)            cmd_test ;;
  aito-check)      cmd_aito_check "${@:2}" ;;
  verify-demo)     cmd_verify_demo "${@:2}" ;;
  eval-matching)   cmd_eval_matching "${@:2}" ;;
  audit)           cmd_audit "${@:2}" ;;
  dev-v2)          cmd_dev_v2 ;;
  fetch-companies) cmd_fetch_companies ;;
  optimize)        cmd_optimize ;;
  warm-cache)      cmd_warm_cache "${@:2}" ;;
  book)            cmd_book ;;
  book-update)     cmd_book_update ;;
  book-accept)     cmd_book_accept "${@:2}" ;;
  book-capture)    cmd_book_capture ;;
  prove-assertions) cmd_prove_assertions "${@:2}" ;;
  docker-build)    cmd_docker_build ;;
  docker-run)      cmd_docker_run ;;
  azure-deploy)    cmd_azure_deploy ;;
  fmt)             cmd_fmt ;;
  check)           cmd_check ;;
  *)
    echo "Unknown command: $1" >&2
    cmd_help
    exit 1
    ;;
esac
