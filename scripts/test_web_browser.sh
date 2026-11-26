#!/usr/bin/env bash
# Real browser -> gateway -> API -> isolated PostgreSQL. No live model or cloud access.
set -euo pipefail
repo_root="$(cd "$(dirname "$0")/.." && pwd)"
: "${HEALTHOPS_TEST_DATABASE_URL:?Set the dedicated healthops_test database URL}"
test_state="$(mktemp -d "${TMPDIR:-/tmp}/healthops-browser.XXXXXX")"
export HEALTHOPS_WEB_TEST_STATE="$test_state"
export HEALTHOPS_WEB_BROWSER_TESTS=1
export HEALTHOPS_WEB_TEST_URL=http://127.0.0.1:3001
api_pid=""
web_pid=""
cleanup() {
  [[ -z "$web_pid" ]] || kill "$web_pid" 2>/dev/null || true
  [[ -z "$api_pid" ]] || kill "$api_pid" 2>/dev/null || true
}
trap cleanup EXIT
for port in 8002 3001; do
  if curl -s --max-time 1 "http://127.0.0.1:$port/health/ready" >/dev/null; then
    echo "Test port $port is already in use; refusing to test an unrelated service." >&2
    exit 1
  fi
done
(
  cd "$repo_root/src/api-service"
  if [[ -n "${HEALTHOPS_WEB_TEST_API_ENV:-}" ]]; then
    export UV_PROJECT_ENVIRONMENT="$HEALTHOPS_WEB_TEST_API_ENV"
  fi
  exec uv run --locked python tests/serve_web_fixture.py
) >"$test_state/api.log" 2>&1 &
api_pid=$!
for i in $(seq 60); do
  if curl -fsS http://127.0.0.1:8002/health/ready >/dev/null 2>&1; then break; fi
  if ! kill -0 "$api_pid" 2>/dev/null; then cat "$test_state/api.log"; exit 1; fi
  sleep 1
done
curl -fsS http://127.0.0.1:8002/health/ready >/dev/null
(
  cd "$repo_root/src/web-frontend"
  export HEALTHOPS_WEB_API_URL=http://127.0.0.1:8002
  export HEALTHOPS_WEB_DEMO_CONFIG="$test_state/demo.json"
  export HEALTHOPS_WEB_LOCAL_SESSION=true
  exec uv run --locked --group browser uvicorn web.main:app --host 127.0.0.1 --port 3001 --no-access-log
) >"$test_state/web.log" 2>&1 &
web_pid=$!
for i in $(seq 30); do
  if curl -fsS http://127.0.0.1:3001/health/ready >/dev/null 2>&1; then break; fi
  if ! kill -0 "$web_pid" 2>/dev/null; then cat "$test_state/web.log"; exit 1; fi
  sleep 1
done
curl -fsS http://127.0.0.1:3001/health/ready >/dev/null
cd "$repo_root/src/web-frontend"
uv run --locked --group browser pytest -q tests/test_browser.py --browser chromium \
  --output .local/browser-artifacts --junitxml=.local/browser-results.xml
