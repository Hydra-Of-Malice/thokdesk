# providers

Every model call ThokDesk makes goes through the protocols in `base.py`. This package holds the
SIE and Sarvam implementations, offline fakes, and `build_providers`, which picks between them.
Nothing outside this package imports `sie_sdk` or `sarvamai`.

## Which provider does each step

| Step (`ProviderSet` slot) | Provider | Model (setting) | Why | When it fails |
|---|---|---|---|---|
| `stt_primary` | Sarvam Saaras | `saaras:v4`, `mode="codemix"` (`SARVAM_STT_MODEL`) | Built for Indian code-mixed speech. Codemix output keeps brand names in Latin script ("भैया, 2 पेटी Maggi भेज दो") and takes catalogue keyterms. Clips over 30 s go to the batch job API. | Intake falls back to the cross-check reading and records a note. |
| `stt_crosscheck` | SIE | `openai/whisper-large-v3-turbo` (`SIE_MODEL_STT`) | A second, independent reading. When the two transcripts disagree on a quantity or product, the order is confirmed with the buyer instead of guessed. | Intake uses the primary reading alone and notes "single reading". |
| `image_reader` | SIE | `lightonai/LightOnOCR-2-1B` (`SIE_MODEL_OCR`), called through `extract` | A small end-to-end OCR model that reads handwritten chits and returns Markdown. | Intake sets `OCR_LOW_CONFIDENCE` and asks the buyer. |
| `pdf_reader` | SIE | `docling` (`SIE_MODEL_PDF`) | Layout-aware conversion, with tables as Markdown. | Intake always reads the local pdfplumber text layer as well, and uses it when docling fails or merges lines. |
| `extractor_llm` | SIE | `Qwen/Qwen3.8-27B-FP8` (`SIE_MODEL_EXTRACTOR`), `chat_completions` with a `json_schema` `response_format` at temperature 0 | Strict structured output for order lines. The result is validated again locally. | Raises `ProviderError`; the caller should ask the buyer rather than guess. |
| `embedder` | SIE | `BAAI/bge-m3` (`SIE_MODEL_EMBEDDER`), dense, 1024 dimensions | Multilingual retrieval over the SKU catalogue (Hinglish query against English SKU names). | Matching falls back to fuzzy-only. The `no_sie` arm measures this. |
| `reranker` | SIE | `Qwen/Qwen3-Reranker-4B` (`SIE_MODEL_RERANKER`) | Separates near-duplicate SKUs (pack sizes, variants) after retrieval. | Same as the embedder. |
| `guard` | SIE | `Qwen/Qwen3Guard-Gen-4B` (`SIE_MODEL_GUARD`), response moderation | Checks every outbound reply. Output that can't be parsed fails closed, and `Controversial` is blocked by default. | Raises `ProviderError`; the caller must not send the reply. |
| `narrator_llm` | Sarvam | `sarvam-105b` (`SARVAM_LLM_MODEL`), reasoning off | Natural Hindi and Hinglish phrasing of facts that are already fixed. | Raises `ProviderError`; the caller can send its deterministic text. Without a Sarvam key, SIE's extractor model narrates. |
| `transliterator` | Sarvam | `/transliterate`, `hi-IN` to `hi-IN` | Roman Hinglish to Devanagari before TTS. Devanagari input is returned without a call. | `None` without a Sarvam key. |
| `tts` | Sarvam Bulbul | `bulbul:v3` (`SARVAM_TTS_MODEL`), Opus at 16 kHz | Hindi voice replies. Bulbul returns an OGG/Opus container directly, which WhatsApp plays as a voice note. | `None` without a Sarvam key, in which case replies are text only. |

The narrator only rephrases. Prices, quantities and totals are decided by code before the
narrator runs, and the guard checks the final text.

## Arms (`build_providers(settings, arm=...)`)

| Arm | What changes | Use |
|---|---|---|
| `default` | The table above. Fake mode (`THOKDESK_PROVIDER_MODE=fake`) returns the fakes. | Demo and normal runs. |
| `no_sie` | Same as `default` with `embedder=None` and `reranker=None`. Every other slot is unchanged. | Ablation: catalogue matching without SIE retrieval. |
| `fake` | `fakes.fake_provider_set()`, always offline. | Tests and CI. |

Live mode needs `SIE_API_KEY`. Without `SARVAM_API_KEY`, SIE Whisper becomes the only
transcript, SIE narrates, and transliteration and TTS are off. A warning is logged.

## Environment variables

Read only through `thokdesk.config.get_settings()`. Keys are never logged or printed.

| Variable | Default | Notes |
|---|---|---|
| `THOKDESK_PROVIDER_MODE` | `fake` | Set it to `live` to call SIE and Sarvam. |
| `SIE_API_KEY` | (empty) | Required in live mode. |
| `SIE_BASE_URL` | (empty) | Empty means SIE Serverless (`https://api.superlinked.com`). |
| `SIE_MODEL_EXTRACTOR`, `SIE_MODEL_EMBEDDER`, `SIE_MODEL_RERANKER`, `SIE_MODEL_GUARD`, `SIE_MODEL_STT`, `SIE_MODEL_OCR`, `SIE_MODEL_PDF` | See the table above | Model ids as `list_models` reports them. |
| `SARVAM_API_KEY` | (empty) | Turns on the Sarvam slots. |
| `SARVAM_STT_MODEL`, `SARVAM_LLM_MODEL`, `SARVAM_TTS_MODEL` | `saaras:v4`, `sarvam-105b`, `bulbul:v3` | Keyterms are only sent to `saaras:v4`. |

## Reliability

- Every failure reaches the caller as `ProviderError`, never as an SDK exception.
- **SIE** (`sie_client.SieClient`):
  - Retries 429 and 500/502/503 with backoff and jitter, honouring `Retry-After`. 504 and connection errors are retried only for idempotent calls (`encode`, `score`, `extract`). 4xx raises `SieRequestRejected`, which carries `status_code`.
  - Cold models: the SDK itself waits for a model to scale from zero, up to `provision_timeout_s` (180 s).
  - At most 4 `chat` or `generate` calls are in flight per client. The limit is a semaphore on each `SieClient`, and `build_providers` creates one client.
- **Sarvam:** the SDK retries 429, 408, 409 and 5xx (`max_retries=2`). On top of that, `sarvam_call` maps errors and makes one more attempt.
- **Structured output:**
  - SIE uses a `json_schema` `response_format`.
  - Sarvam puts the schema in the system prompt, gets one repair turn with the validation error, and can optionally send `response_format={"type": "json_object"}`.
  - Both validate locally with `jsonutil.validate_json`.

## ffmpeg (optional)

`media.ffmpeg_path()` looks for ffmpeg on `PATH`. It is used only when:

- SIE Whisper rejects an OGG (400/415/422), in which case the audio is retried once as 16 kHz mono WAV;
- Sarvam returns bare Opus that isn't in an OGG container.

In the live checks Whisper accepted OGG and Bulbul returned OGG, so neither case occurred.
Without ffmpeg, those two paths raise `ProviderError`.

## Live findings (3 Dec 2026, one tiny call each)

| Step | Result |
|---|---|
| Sarvam STT (`saaras:v4` codemix with keyterms) | "भैया, 2 पेटी Maggi भेज दो।", `language_probability` 1.0, 317 ms |
| SIE Whisper | "भाया दो पेटी मैगी भेजदो", 1.7 s, OGG accepted directly |
| OCR (LightOnOCR-2-1B) | Read "Maggi 2 peti / Parle-G 5 dabba". The first call took 174 s from cold, so run `scripts/warm_up.py` before a demo. |
| docling | Merges short lines into one paragraph. A three-line PO came back as one line, and one two-line probe returned only its first line. Intake therefore also keeps the local text layer. For scanned PDFs, SIE also lists a `docling:ocr` profile that is untested here. |
| Extractor | `{"ok": true}` with strict `json_schema`, 1.2 s |
| Embedder | 1024 dimensions, 1.5 s |
| Reranker | Scored the right SKU 0.80 and the wrong one 0.0008, 485 ms |
| Guard | Safe in 497 ms. A `Controversial` verdict is blocked. |
| Narrator | 330 ms |
| Transliteration | 796 ms |
| TTS | 19.8 KB OGG for about 2 s of speech |

## Files

| File | Contents |
|---|---|
| `base.py` | Protocols, `ProviderSet`, `ProviderError` (shared contract, not owned here) |
| `factory.py` | `build_providers`, `ARMS`, `PROBES`, `warm_up` |
| `sie_client.py` | `SieClient`: retry, error mapping, generation semaphore, Whisper over HTTP |
| `sie.py` | SIE embedder, reranker, LLMs, guard, Whisper, OCR and docling readers |
| `sarvam.py` | Sarvam STT (REST and batch), LLMs, transliterator, TTS |
| `fakes.py` | Offline fakes and `fake_provider_set()` |
| `local.py` | pdfplumber PDF reader (no network) |
| `media.py` | Audio duration, ffmpeg conversion, image preparation |
| `retry.py` | `call_with_retry` |
| `jsonutil.py` | JSON extraction from model output and a small JSON Schema validator |
| `samples.py` | Synthetic WAV, PNG and PDF inputs for probes and tests |

## Tests and scripts

```
PYTHONIOENCODING=utf-8 .venv/Scripts/python.exe -m pytest tests/providers -q
PYTHONIOENCODING=utf-8 .venv/Scripts/python.exe -m pytest -m live tests/providers/test_live.py
.venv/Scripts/python.exe scripts/warm_up.py
.venv/Scripts/python.exe scripts/smoke_live.py --only guard embedder
```

- **Normal tests** never touch the network. SDK wire formats are checked through the real `SIEClient` and `SarvamAI` over `httpx.MockTransport`.
- **Live tests** run only when `-m live` is given explicitly (see `tests/providers/conftest.py`). Each makes a single tiny call, so watch credits.
- **`scripts/warm_up.py`** runs one probe per slot and prints the latency of each.
