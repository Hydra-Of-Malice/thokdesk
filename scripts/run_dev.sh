#!/usr/bin/env sh
# Run ThokDesk locally with auto-reload.
#   Owner dashboard: http://127.0.0.1:8000/owner    Demo web chat: http://127.0.0.1:8000/chat
# Extra arguments go to `thokdesk serve` (e.g. --host 0.0.0.0 for a tunnel).
set -eu
cd "$(dirname "$0")/.."
if [ ! -f .env ]; then
  cp .env.example .env
  echo "Created .env from .env.example (offline fake mode). Add keys there for live mode."
fi
uv sync
exec uv run thokdesk serve --reload --port "${PORT:-8000}" "$@"
