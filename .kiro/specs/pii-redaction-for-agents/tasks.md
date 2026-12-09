# Implementation Plan: pii-redaction-for-agents

## Overview

Build the `privacy` package, wire it into the MCP server, prove it offline and document it.

## Tasks

- [x] 1. Create the privacy package
  - [x] 1.1 Write `src/thokdesk/privacy/redact.py` with `PII_LABELS`, `TEXT_KEYS`, the patterns and `redact_text`
    - Patterns first, then model spans on the masked text, merge, no nested tokens, `ProviderError` caught and logged
    - _Requirements: 1.1, 1.2, 1.3, 1.4, 1.5, 1.6, 1.7, 2.1, 2.2, 2.3, 2.4, 2.5, 3.1, 3.2, 3.3, 3.4, 3.5, 3.6_
  - [x] 1.2 Add `redact_json` with the per-call cache and identifier skip, and `src/thokdesk/privacy/__init__.py`
    - _Requirements: 4.1, 4.2, 4.3, 4.4, 4.5, 4.6, 4.7, 4.8_

- [x] 2. Wire redaction into the MCP server
  - [x] 2.1 Change `build_server` to `build_server(http, *, finder=None, redact=True)` and wrap every tool with `guarded`
    - _Requirements: 5.1, 5.2, 5.3, 5.4, 5.6_
  - [x] 2.2 Add `finder_from_env`, `redact_enabled`, update `main`, and add the masking sentence to INSTRUCTIONS
    - Never print or log the SIE key
    - _Requirements: 5.5, 6.1, 6.2, 6.3, 6.4, 6.5, 6.6_

- [x] 3. Write offline tests
  - [x] 3.1 Write `tests/privacy/__init__.py` and `tests/privacy/test_redact.py`
    - _Requirements: 1.1, 1.2, 1.3, 1.4, 1.5, 1.6, 1.7, 2.1, 2.2, 2.3, 2.4, 2.5, 3.1, 3.2, 3.3, 3.4, 3.5, 3.6, 4.1, 4.2, 4.3, 4.4, 4.5, 4.6, 4.7, 4.8, 7.1, 7.3_
  - [x] 3.2 Write `tests/privacy/test_mcp_redaction.py` using `httpx.MockTransport`
    - _Requirements: 5.1, 5.3, 5.4, 5.5, 5.6, 6.1, 6.2, 6.3, 6.4, 6.5, 7.1, 7.2, 7.3_

- [x] 4. Document the boundary
  - [x] 4.1 Add "Privacy at the agent boundary" (4-6 sentences) to `docs/architecture.md`
    - _Requirements: 7.4_

- [x] 5. Checkpoint: run the checks
  - Run `uv run ruff check src tests`, `uv run ruff format src/thokdesk/privacy src/thokdesk/mcp_server.py tests/privacy` and `uv run pytest -q tests/privacy` until they pass

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1.1"] },
    { "id": 1, "tasks": ["1.2"] },
    { "id": 2, "tasks": ["2.1"] },
    { "id": 3, "tasks": ["2.2", "3.1", "4.1"] },
    { "id": 4, "tasks": ["3.2"] },
    { "id": 5, "tasks": ["5"] }
  ]
}
```
