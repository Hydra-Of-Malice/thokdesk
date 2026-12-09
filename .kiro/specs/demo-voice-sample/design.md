# Design: demo-voice-sample

## Overview

Two changes are needed:

1. **`scripts/make_demo_samples.py`** — add a `write_voice_macos()` helper and update
   `write_voice()` to call it as a fallback when Sarvam is unavailable.
2. **`web/src/demo/data.ts`** — add a `'voice'` entry to `SAMPLES` with the correct
   `file` descriptor.

A third step — running the script — produces the actual file at
`web/public/samples/voice-hindi.ogg`.

---

## 1. Script changes (`scripts/make_demo_samples.py`)

### New helper: `write_voice_macos() -> Path | None`

```
say -v Lekha <VOICE_TEXT>  →  AIFF (temp file)
ffmpeg -i <temp.aiff> -c:a libopus -ar 16000 -ac 1 <target.ogg>
```

Steps:
1. `shutil.which("say")` and `shutil.which("ffmpeg")` — if either is missing, return `None`
   with a message printed to stderr.
2. Create a `tempfile.NamedTemporaryFile` with suffix `.aiff` in `OUT` (or system temp).
3. Run `say -v Lekha -o <tmp_aiff> <VOICE_TEXT>` via `subprocess.run(..., check=True)`.
   Pass the text as a command-line argument; no shell=True to avoid quoting issues.
4. Run `ffmpeg -y -i <tmp_aiff> -c:a libopus -ar 16000 -ac 1 <target.ogg>` via
   `subprocess.run(..., check=True)`.
5. Delete the temp AIFF regardless of success or failure (try/finally).
6. Return `target`.

### Updated `write_voice() -> Path | None`

```
if sarvam_api_key:
    … existing Sarvam path … (prints "Sarvam Bulbul")
else:
    result = write_voice_macos()
    if result:
        return result
    # else already printed; return None
```

The Sarvam branch gains a `print(f"wrote {path.relative_to(ROOT)} [Sarvam Bulbul]")` call
so engine identity is visible (AC-3).  The main() loop already prints paths, so the engine
tag goes in the return value's print statement in `write_voice` itself to avoid duplicating
the path.

Actually, to keep the existing `main()` loop working (it prints `wrote <path>` for every
non-None return), the engine name will be printed inside `write_voice` / `write_voice_macos`
before returning, using a separate `print(f"[engine] …")` line.  `main()` continues to print
the path.

### No new imports beyond stdlib (`subprocess`, `tempfile`) — already-stdlib.

---

## 2. Web demo wiring (`web/src/demo/data.ts`)

Insert a new entry after the `pdf` entry and before `unsure`:

```ts
{
  key: 'voice',
  label: 'Hindi voice note',
  shop: '919999900022',   // same shop as the existing 'hindi' text scenario
  text: '',
  shows: 'Synthetic Hindi voice note: Parle-G and Maggi order spoken in Hindi',
  file: { url: '/samples/voice-hindi.ogg', name: 'voice-hindi.ogg', type: 'audio/ogg' },
},
```

`text` is empty because the message content is entirely in the audio file, matching the
`pdf` entry pattern.  `shop` reuses an existing registered shop so credit and stock rules
apply normally.

The `checkUpload` function already handles `audio/ogg` via the `AUDIO_EXT` map, so no
changes are needed there.

---

## 3. File produced

`web/public/samples/voice-hindi.ogg` — OGG Opus, mono, 16 kHz, synthesised from
`VOICE_TEXT = "भैया दो पेटी पारले जी पाँच वाला और एक पेटी मैगी मसाला भेज दो"`.

Both products (`BIS-PARLEG-5`, `NDL-MAGGI-MASALA-70`) are confirmed present in
`data/seed/catalogue.json`.

---

## 4. Files touched

| File | Change |
|---|---|
| `scripts/make_demo_samples.py` | Add `write_voice_macos()`, update `write_voice()`, add `subprocess`/`tempfile` imports |
| `web/src/demo/data.ts` | Add `'voice'` entry to `SAMPLES` |
| `web/public/samples/voice-hindi.ogg` | Generated artefact (not source-controlled if .gitignore matches `*.ogg`) |

---

## 5. Error handling

| Situation | Behaviour |
|---|---|
| `say` missing | Print message, skip, return `None` |
| `ffmpeg` missing | Print message, skip, return `None` |
| `say` subprocess fails | Exception propagates; temp file cleaned up in `finally` |
| `ffmpeg` subprocess fails | Exception propagates; temp file cleaned up in `finally` |
| `voice-hindi.ogg` already exists | `ffmpeg -y` overwrites it |

---

## 6. Testing

No new automated test is needed for the script (it invokes macOS and ffmpeg, both
unavailable in CI).  The existing test suite must continue to pass unmodified.  After
running the script, the OGG file's presence can be verified manually or in a local
integration check.

The web demo change (`data.ts`) is a data-only addition; existing snapshot or unit tests
are unaffected.  `npm run lint` and `npm run build` validate the TypeScript change.
