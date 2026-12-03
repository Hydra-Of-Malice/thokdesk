# intake

`to_text(message, media_bytes, providers, *, keyterms=None) -> InputKindSummary` turns any
inbound WhatsApp message into text for extraction.

It never raises because a provider failed. Every outcome is recorded in `provider_notes`, and
`reason_codes` tells the pipeline when to ask the buyer instead of guessing.

## What happens per input kind

| Kind | Steps | `text` | `alt_texts` | Reason codes |
|---|---|---|---|---|
| TEXT, BUTTON | Passthrough | Body | (none) | (none) |
| VOICE | `stt_primary` and `stt_crosscheck` run in parallel, with `keyterms` (catalogue brand names) passed to both | Primary transcript; the cross-check reading if the primary failed; the caption if both failed | `stt_primary`, `stt_crosscheck` (whichever succeeded) | (none). Comparing the two readings happens after extraction. |
| IMAGE | `image_reader` (SIE LightOnOCR) | OCR Markdown | `caption` if one was sent | `OCR_LOW_CONFIDENCE` if OCR failed or the result is unreadable |
| PDF | `pdf_reader` (SIE docling) and the local pdfplumber text layer | docling's Markdown, unless it failed, is unreadable, or has fewer non-empty lines than the text layer | `pdf_reader`, `pdf_text_layer` (the readable ones), and `caption` | `OCR_LOW_CONFIDENCE` if neither reading is readable |

A media message without bytes keeps its caption. Images and PDFs without bytes get
`OCR_LOW_CONFIDENCE`.

### Why PDFs are read twice

In live tests, docling merged a three-line purchase order into one paragraph. In another test it
returned only the first line of a two-line PDF. Order extraction needs one line per item, so
intake also reads the text layer locally with pdfplumber (no network). It picks whichever reading
keeps more lines, and records both in `alt_texts`.

For scanned PDFs the text layer is empty, so docling's reading wins. If the configured
`pdf_reader` is already the pdfplumber reader, it is not run twice.

### Readability

`is_unreadable(text)` is True when fewer than 3 characters, or less than half of the visible
characters, are letters, digits or combining marks. Whitespace and Markdown table characters are
ignored, and Devanagari matras count as marks.

## Reply language

`language_of(text, *, default=HINGLISH)` builds on `thokdesk.parsing.detect_script`:

| Script | Language |
|---|---|
| Devanagari or mixed | HINDI |
| Latin with a Hindi cue word ("bhej", "peti", "chahiye", "kitne", ...) or any Devanagari character | HINGLISH |
| Other Latin | ENGLISH |
| No letters (emoji, digits) | `default` |

- **Voice notes:** the transcript's language is the default.
- **Photos and PDFs:** the caption decides when one exists, because an English printed PO sent with a Hinglish caption should get a Hinglish reply.

## `provider_notes`

Each provider call adds one line. Examples:

- `pdf_reader: sie:docling ok (812 ms)`
- `stt_crosscheck: sie:openai/whisper-large-v3-turbo failed (ProviderError: ...)`
- `image_reader: not configured`

Lines also explain each decision (`voice: single reading; ...`,
`pdf: the text layer keeps more lines than pdf_reader; using it`).

Notes contain no keys and no media bytes.

## Tests

```
PYTHONIOENCODING=utf-8 .venv/Scripts/python.exe -m pytest tests/intake -q
```

The tests use only the fakes in `thokdesk.providers.fakes` and synthetic PDFs from
`thokdesk.providers.samples`.
