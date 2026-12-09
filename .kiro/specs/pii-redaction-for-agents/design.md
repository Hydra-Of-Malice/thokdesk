# Design: pii-redaction-for-agents

## Overview

Every MCP tool result is masked on its way out of `src/thokdesk/mcp_server.py`. Masking has two
layers. Deterministic patterns always run and cover phone numbers, WhatsApp ids, UPI ids and
emails. The SIE PII model (`superlinked/pii-redact`, through `SieEntityFinder`) adds names and
places, but only on free-text fields. A live check showed the model finds names, emails and places
but missed a phone number, so patterns never depend on it. If the model is down or no key is set,
patterns still apply. The owner console and API are untouched and still show the original text.

Key decisions:

- Patterns run first on the original text. The model then sees the already pattern-masked text,
  so phone numbers and ids are not sent to the model either.
- A model span that overlaps an existing Mask_Token is dropped, so tokens are never nested and
  `redact_text` is idempotent.
- The model runs only on strings under keys in `TEXT_KEYS`. Whole-string identifiers
  (`TD-7K3P`, `NDL-MAGGI-MASALA-70`, `C007`) skip the model so a product or id is not mislabelled.
- One redaction pass wraps the finder in a per-call cache. After the first `ProviderError` in a
  call the model is skipped for the rest of that call, so an outage costs one failed request.
- Redaction is applied by one decorator over every tool, so a tool added later is covered.

No requirement in this feature fits property-based testing better than examples: the behaviour is
a small set of patterns, a protocol fake and a wrapper. `hypothesis` is not installed in this
project, so the tests are example-based and assert the idempotence and no-input-mutation
properties on concrete inputs.

## Architecture

```mermaid
flowchart LR
    agent["Outside agent (Kiro)"] -->|MCP tool call| server["MCP_Server"]
    server -->|GET| api["Owner API /api/v1"]
    api -->|raw JSON| server
    server --> redact["redact_json"]
    redact --> patterns["Pattern masking: phone, wa id, UPI, email"]
    redact --> cache["Per-call cache"]
    cache --> finder["SieEntityFinder: superlinked/pii-redact"]
    redact -->|masked JSON| agent
    console["Owner console"] -->|raw JSON| api
```

## Components and interfaces

### `src/thokdesk/privacy/redact.py` (new, with `__init__.py` exporting the public names)

```python
PII_LABELS: list[str] = ["person", "street address", "city", "email address", "phone number"]
TEXT_KEYS: frozenset[str]  # text, heard, shop_wrote, raw_text, message, body, reply, shop,
                           # owner_name, address, contact_name, name

def redact_text(
    text: str, finder: EntityFinder | None, *, threshold: float = 0.5
) -> tuple[str, list[str]]: ...

def redact_json(
    value: Any, finder: EntityFinder | None, *, text_keys: frozenset[str] | set[str] = TEXT_KEYS
) -> Any: ...
```

`redact_text` steps:

1. Collect pattern spans with labels. Mobile: optional `+91`, `91` or `0` prefix, then a digit 6-9
   and nine more digits, each separated by an optional space or dash, with no digit directly
   before or after. WhatsApp id: `91` plus ten digits, not adjacent to a digit. Handle:
   `something@something`, labelled `EMAIL` when the domain has a dot and `UPI` otherwise.
2. Merge overlapping or touching spans, then replace right to left with `[PHONE]`, `[UPI]` or `[EMAIL]`.
3. If a finder is supplied and the masked text has non-whitespace outside tokens, call
   `finder.find(masked, PII_LABELS)`. A `ProviderError` is logged with `logger.warning` (no text
   in the log) and ignored.
4. Keep spans that are valid (`0 <= start < end <= len`), score at or above the threshold, have a
   known label, and do not overlap a Mask_Token already in the text. Merge overlaps, replace right
   to left.
5. Return the text and the sorted distinct labels. Label map: `person` to `PERSON`, `street address`
   and `city` to `ADDRESS`, `email address` to `EMAIL`, `phone number` to `PHONE`.

Labels returned cover tokens added by this call. Pre-existing tokens in the input are left alone
and are not reported.

`redact_json` walks dicts and lists into new objects. A dict child is model-eligible when its key
(lower-cased) is in `text_keys`. A list inherits eligibility from its parent. Strings that fully
match the identifier pattern skip the model. Other scalars pass through. A private `_CachedFinder`
wraps the finder for the duration of one call: cache key is the text the model would see, and a
`ProviderError` sets a flag after which `find` returns `[]` and the error is not repeated.

### `src/thokdesk/mcp_server.py` (edited)

- `build_server(http, *, finder=None, redact=True)`.
- A decorator `guarded(fn)` (using `functools.wraps`) calls the tool and returns
  `redact_json(result, finder)` when `redact` is true, otherwise the result. It is applied to
  each tool beneath `@server.tool(...)`, so the tool signature and schema are unchanged.
- `finder_from_env()` returns `SieEntityFinder(SieClient(api_key=key), model)` when `SIE_API_KEY`
  is non-empty, with `model = os.environ.get("SIE_MODEL_PII", "superlinked/pii-redact")`, else `None`.
  The SIE imports happen inside the function so the module stays light.
- `redact_enabled()` reads `MCP_REDACT` and returns `False` for `false`, `0`, `no`, `off` in any
  case. `main()` passes both to `build_server`.
- INSTRUCTIONS gains: "Personal data (names, addresses, phone numbers, WhatsApp ids, UPI ids,
  emails) is masked before it leaves the desk."

## Data models

No new stored data. Mask tokens are plain strings: `[PERSON]`, `[ADDRESS]`, `[PHONE]`, `[UPI]`,
`[EMAIL]`. The only new module-level constants are `PII_LABELS`, `TEXT_KEYS` and the compiled patterns.

## Error handling

- `ProviderError` from the finder: logged, patterns still applied (Requirements 1.7). Other
  exceptions are not caught, because they signal a bug.
- Malformed spans from a finder are ignored (2.5).
- No SIE key: `finder_from_env` returns `None` and only patterns run (1.6, 6.3).
- The SIE key is never logged or printed (6.6).
- HTTP 404 from the owner API still raises `ValueError` before redaction (5.6).

## Testing strategy

All tests are offline: `FakeEntityFinder`, `FailingProvider`, and `httpx.MockTransport`.
No test touches SIE or the network.

`tests/privacy/test_redact.py`:

- Phone formats (plain, `+91`, `91`, `0`, spaces, dashes), 12-digit wa id, UPI vs email label (1.1-1.5).
- No finder and failing finder still mask patterns (1.6, 1.7).
- Finder labels, token map, threshold, invalid spans (2.1-2.5), using a small scripted finder for scores.
- Overlap merge, pattern label wins, no nested tokens, label list, unchanged clean text, idempotence (3.1-3.6).
- `redact_json`: new structure and input untouched, pattern on all strings, model only under text
  keys, ids/amounts/dates/booleans/None unchanged, one finder call for a repeated string, list under a text key (4.1-4.8).

`tests/privacy/test_mcp_redaction.py`:

- Build the server with `httpx.Client(transport=httpx.MockTransport(...))` returning JSON with a
  `wa_id`, an owner name and a phone number in a message text; call tools with
  `asyncio.run(server.call_tool(name, args))` and read `structured_content` (5.1, 7.2, 7.3).
- `redact=False` returns raw data (5.3); INSTRUCTIONS mentions masking (5.5); tool names equal
  `READ_ONLY_TOOLS` (5.4); 404 raises (5.6).
- `finder_from_env` with `SIE_API_KEY` unset or empty returns `None`; with a dummy key returns a
  `SieEntityFinder` and the model default and override are honoured, without any network call
  (6.1-6.3). `redact_enabled` for each value (6.4, 6.5).

Docs (7.4) are checked by a test asserting the heading exists in `docs/architecture.md`.

## Files touched

| File | Change |
|---|---|
| `src/thokdesk/privacy/__init__.py` | New, exports `redact_text`, `redact_json`, `PII_LABELS`, `TEXT_KEYS` |
| `src/thokdesk/privacy/redact.py` | New |
| `src/thokdesk/mcp_server.py` | Redaction decorator, `finder_from_env`, `redact_enabled`, INSTRUCTIONS |
| `tests/privacy/__init__.py`, `test_redact.py`, `test_mcp_redaction.py` | New |
| `docs/architecture.md` | New section "Privacy at the agent boundary" |
