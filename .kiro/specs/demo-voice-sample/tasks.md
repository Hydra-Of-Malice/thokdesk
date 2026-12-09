# Tasks: demo-voice-sample

## Task list

- [x] **T1** Add `subprocess` and `tempfile` imports to `scripts/make_demo_samples.py`
  — *Req: AC-1, AC-5*

- [x] **T2** Add `write_voice_macos()` helper in `scripts/make_demo_samples.py` that uses
  `say -v Lekha` + `ffmpeg` to synthesise OGG Opus mono 16 kHz, cleans up the temp AIFF,
  and returns the output path or `None`
  — *Req: AC-1, AC-2, AC-4, AC-5*

- [x] **T3** Update `write_voice()` in `scripts/make_demo_samples.py` to call
  `write_voice_macos()` as a fallback when `SARVAM_API_KEY` is absent, and add an engine
  label to the Sarvam path's printed output
  — *Req: AC-2, AC-3, AC-10*

- [x] **T4** Run `uv run python scripts/make_demo_samples.py` to produce
  `web/public/samples/voice-hindi.ogg`
  — *Req: AC-1, AC-7 (file must exist for browser to fetch it)*

- [x] **T5** Add a `'voice'` entry to `SAMPLES` in `web/src/demo/data.ts` with
  `key: 'voice'`, `label: 'Hindi voice note'`, `file.url: '/samples/voice-hindi.ogg'`,
  `file.type: 'audio/ogg'`
  — *Req: AC-7, AC-8, AC-9, AC-11*

- [x] **T6** Run `uv run pytest -q`, `npm run lint`, and `npm run build`; fix any failures
  caused by this feature
  — *Req: AC-12*
