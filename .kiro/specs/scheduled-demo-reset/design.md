# Design: scheduled-demo-reset

## Overview

Four small, contained changes: a new script, tests for it, a Render cron entry, and two
documentation updates. No existing code changes. No new dependencies.

---

## 1. `scripts/demo_reset.py`

### Responsibilities

- Read `THOKDESK_URL` (default `https://thokdesk.onrender.com`) and `DEMO_RESET_TOKEN` from
  `os.environ`.
- Send `POST {url}/api/v1/demo/reset` with `Authorization: Bearer {token}` and a 60-second
  timeout, using only `urllib.request` and `urllib.error` from the standard library.
- On connection error or HTTP 5xx: sleep 30 seconds and retry exactly once.
- On success (HTTP 2xx): print the JSON response body and exit 0.
- On failure (non-2xx after retries, or second connection error): print an error message that
  does not contain the token, and exit 1.
- Never write the token to stdout, stderr, or any log line.

### Module structure

```
scripts/demo_reset.py
  _post(url, token, timeout) -> tuple[int, bytes]   # one HTTP POST; raises on network error
  call_reset(base_url, token, timeout, sleep_fn)     # retry logic; injectable sleep for tests
  main()                                              # reads env, calls call_reset, sys.exit
  if __name__ == "__main__": main()
```

`call_reset` accepts an optional `sleep_fn` parameter (default `time.sleep`) so tests can
pass a no-op without patching `time.sleep` globally.

### Error output rules

Error messages say `HTTP {status}` or `connection error` but never include the token string.
The URL is safe to print (it contains no secret).

---

## 2. `tests/scripts/__init__.py` and `tests/scripts/test_demo_reset_script.py`

Tests use `monkeypatch` to replace `scripts.demo_reset._post` with a stub that returns
controlled `(status, body)` pairs. This avoids patching deep into `urllib` internals and
keeps tests fast and deterministic.

### Test cases

| Test | Scenario | REQ |
|---|---|---|
| `test_success` | `_post` returns `(200, b'{"expired":[],...}')` | REQ-1 |
| `test_401_exits_nonzero` | `_post` returns `(401, b'...')` | REQ-2 |
| `test_retry_on_503_then_success` | First call returns `(503, b'')`, second returns `(200, b'{}')` | REQ-3 |
| `test_retry_on_503_then_503_exits_nonzero` | Both calls return 503 | REQ-3 |
| `test_retry_on_connection_error_then_success` | First call raises `urllib.error.URLError`, second returns `(200, b'{}')` | REQ-3 |
| `test_token_never_in_stdout` | Any call; capture stdout and assert token absent | REQ-4 |
| `test_default_url` | No `THOKDESK_URL` set; check the URL passed to `_post` | REQ-5 |

The `sleep_fn` is replaced by a no-op lambda so tests run in milliseconds.

### Directory layout

```
tests/
  scripts/
    __init__.py
    test_demo_reset_script.py
```

---

## 3. `render.yaml` — new cron job

Appended to the `services` list:

```yaml
  # Resets the shared demo every 6 hours so it does not drift while judges use it.
  # The API service (thokdesk) also needs DEMO_RESET_TOKEN set to the same value.
  - type: cron
    name: thokdesk-demo-reset
    runtime: python
    region: singapore
    schedule: "0 */6 * * *"
    buildCommand: "pip install --quiet --no-deps ."
    startCommand: "python scripts/demo_reset.py"
    envVars:
      - key: THOKDESK_URL
        value: https://thokdesk.onrender.com
      - key: DEMO_RESET_TOKEN
        sync: false
```

`buildCommand` installs only the package itself (no deps) so the script can import nothing
beyond the standard library.  Since the script uses only `urllib`, it actually needs no
install at all, but Render's Python cron runtime requires a build command; `pip install
--quiet --no-deps .` is the lightest option that satisfies the requirement without pulling
dependencies.

**Alternative considered:** `buildCommand: "echo ok"` — simpler, but `pip install .` is more
explicit about what is running and mirrors how the other services are built.

---

## 4. Documentation updates

### `.env.example`

Add after the existing `DEMO_RESET_TOKEN=` block:

```
# Base URL for the demo-reset cron script (scripts/demo_reset.py).
# Defaults to https://thokdesk.onrender.com when not set.
THOKDESK_URL=
```

### `README.md`

Extend the **Deploy** section (which references `render.yaml`) to mention that
`render.yaml` includes a `thokdesk-demo-reset` cron job and that `DEMO_RESET_TOKEN` must be
set on both the API service and the cron job in the Render dashboard.

---

## Error handling

| Failure mode | Behaviour |
|---|---|
| `DEMO_RESET_TOKEN` not set | `call_reset` posts with an empty token; the server returns 401; the script exits 1 |
| Network timeout on both attempts | Treated as connection error; exits 1 after the retry |
| Non-JSON 2xx body | `json.loads` raises; script prints the parse error and exits 1 |
| `THOKDESK_URL` has a trailing slash | `_post` strips it before appending the path |

---

## Files touched

| File | Change |
|---|---|
| `scripts/demo_reset.py` | New |
| `tests/scripts/__init__.py` | New (empty) |
| `tests/scripts/test_demo_reset_script.py` | New |
| `render.yaml` | Add cron job entry |
| `.env.example` | Add `THOKDESK_URL` |
| `README.md` | Extend Deploy section |

No existing source files are modified. No new package dependencies are introduced.
