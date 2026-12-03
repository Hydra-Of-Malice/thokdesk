# Run ThokDesk locally with auto-reload.
#   Owner dashboard: http://127.0.0.1:8000/owner    Demo web chat: http://127.0.0.1:8000/chat
# Extra arguments go to `thokdesk serve` (e.g. --host 0.0.0.0 for a tunnel).
$ErrorActionPreference = "Stop"
Set-Location (Join-Path $PSScriptRoot "..")
if (-not (Test-Path ".env")) {
    Copy-Item ".env.example" ".env"
    Write-Host "Created .env from .env.example (offline fake mode). Add keys there for live mode."
}
$env:PYTHONIOENCODING = "utf-8"
$port = if ($env:PORT) { $env:PORT } else { "8000" }
uv sync
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
uv run thokdesk serve --reload --port $port @args
exit $LASTEXITCODE
