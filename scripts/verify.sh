#!/usr/bin/env bash
# Run every check CI runs, from a clean checkout, in one command:
#
#   scripts/verify.sh               # Python, web, reproducibility and Docker
#   SKIP_DOCKER=1 scripts/verify.sh
#
# Needs Python 3.12 with uv, Node.js 24 with npm, and (unless SKIP_DOCKER=1) Docker.
# No API keys: the example environment runs the fake providers on synthetic data.
set -euo pipefail

root="$(cd "$(dirname "$0")/.." && pwd)"
cd "$root"

step() { printf '\n==> %s\n' "$*"; }
pass() { printf 'PASS  %s\n' "$*"; }

step "Python dependencies (locked)"
uv sync --frozen
pass "uv sync"

step "Lint and format"
uv run ruff check src tests scripts
uv run ruff format --check src tests scripts
pass "ruff"

step "Kiro specs and manifest"
uv run python scripts/check_kiro_specs.py
uv run python scripts/kiro_manifest.py --check
pass "Kiro checks"

step "Backend tests (offline)"
uv run pytest -q
pass "pytest"

step "Published scenario replay reproduces"
uv run python scripts/run_scenarios.py
git diff --exit-code eval/runs/scenarios-fake.md
pass "eval/runs/scenarios-fake.md unchanged: 32/32 conversations"

step "Frozen eval sets match their manifest"
uv run python scripts/run_eval.py --arm fake --split test >/dev/null
rm -f eval/runs/fake-test.json eval/runs/fake-test.md
pass "eval datasets match MANIFEST.json"

step "Web: lint, unit tests, typecheck and build"
(cd web && npm ci --no-audit --no-fund && npm run lint && npm test && npm run build)
pass "web"

if [ "${SKIP_DOCKER:-0}" != "1" ]; then
  step "Docker image builds and serves /health"
  docker build -q -t thokdesk:verify .
  docker rm -f thokdesk-verify >/dev/null 2>&1 || true
  docker run -d --name thokdesk-verify --env-file .env.example -p 8765:8000 thokdesk:verify >/dev/null
  trap 'docker rm -f thokdesk-verify >/dev/null 2>&1 || true' EXIT
  ok=0
  for _ in $(seq 1 60); do
    if curl -sf http://localhost:8765/health; then ok=1; break; fi
    sleep 2
  done
  [ "$ok" = 1 ] || { docker logs thokdesk-verify; exit 1; }
  echo
  pass "docker /health"
fi

printf '\nAll checks passed.\n'
