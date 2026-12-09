# Requirements: demo-voice-sample

## Background

The Track 1 brief requires a voice note among the five demo inputs shown to judges.
`scripts/make_demo_samples.py` already synthesises `voice-hindi.ogg` via Sarvam Bulbul when
`SARVAM_API_KEY` is set, but that key is not available on the development machine.  The
script must gain an offline fallback using macOS `say -v Lekha` and `ffmpeg`, and the
resulting file must be wired into the web demo the same way `chit.png` and `po-4471.pdf` are.

## User stories

**US-1 (offline synthesis)**
As a developer working without a Sarvam API key,
I want `scripts/make_demo_samples.py` to produce `web/public/samples/voice-hindi.ogg`
using the macOS `say -v Lekha` command and `ffmpeg`,
so that the demo file is available for local development and CI without calling a paid API.

**US-2 (engine transparency)**
As a developer running the script,
I want to know which engine produced the file,
so that I can tell whether it was synthesised by Sarvam or by the local macOS fallback.

**US-3 (graceful skip)**
As a developer on a non-macOS machine without Sarvam credentials,
I want the script to skip voice synthesis and print a clear message,
so that the script does not error and the other samples are still written.

**US-4 (voice sample in demo)**
As a judge viewing the ThokDesk demo,
I want to select a "Hindi voice note" scenario and send it,
so that I can see the full pipeline handle a spoken Hindi order.

**US-5 (catalogue-matched order text)**
As a demo reviewer,
I want the order text in the voice note to reference only products that exist in the
synthetic catalogue (`data/seed/catalogue.json`),
so that the matching pipeline can resolve the items and the demo does not silently fail.

---

## Acceptance criteria (EARS form)

### Script — offline synthesis

**AC-1** WHEN `SARVAM_API_KEY` is absent AND `say -v Lekha` is available AND `ffmpeg` is
available, THE SYSTEM SHALL synthesise `VOICE_TEXT` with `say -v Lekha`, convert the output
to OGG Opus mono 16 kHz with `ffmpeg`, and write the result to
`web/public/samples/voice-hindi.ogg`.

**AC-2** WHEN the voice file is written via the macOS fallback, THE SYSTEM SHALL print a
message that names the engine used (e.g. "macOS say (Lekha)") to stdout.

**AC-3** WHEN the voice file is written via the Sarvam path, THE SYSTEM SHALL print a
message that names "Sarvam Bulbul" as the engine to stdout (consistent with AC-2).

**AC-4** WHEN `SARVAM_API_KEY` is absent AND either `say -v Lekha` or `ffmpeg` is
unavailable, THE SYSTEM SHALL skip voice synthesis and print an explanatory message,
leaving no partial file at the output path.

**AC-5** WHEN the macOS fallback runs, THE SYSTEM SHALL NOT leave temporary files in the
repository after the function returns.

### Voice text content

**AC-6** The `VOICE_TEXT` constant SHALL reference only product names that exist in
`data/seed/catalogue.json` (specifically Parle-G ₹5 pack and Maggi Masala Noodles, both
confirmed present).

### Web demo wiring

**AC-7** WHEN the SAMPLES array in `web/src/demo/data.ts` is loaded, THE SYSTEM SHALL
include a scenario with key `'voice'`, label `'Hindi voice note'`, and
`file.url` equal to `'/samples/voice-hindi.ogg'`.

**AC-8** WHEN a user selects the `'voice'` scenario in the demo, THE SYSTEM SHALL attach
`voice-hindi.ogg` as an audio file of type `audio/ogg`, matching the pattern used for
`chit.png` and `po-4471.pdf`.

**AC-9** The `shows` field of the voice scenario SHALL describe what the demo illustrates
(Hindi speech → pipeline) without inventing numbers, prices or customer claims.

### Non-regression

**AC-10** The Sarvam path SHALL remain the first choice; the macOS fallback is only
attempted when `SARVAM_API_KEY` is absent.

**AC-11** No existing SAMPLES entries SHALL be removed or reordered.

**AC-12** `uv run pytest -q`, `npm run lint`, and `npm run build` SHALL all pass after the
changes.
