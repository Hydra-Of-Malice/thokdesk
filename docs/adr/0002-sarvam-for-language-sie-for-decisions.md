# 0002: Sarvam for listening and speaking, SIE for reading, matching, deciding and guarding

**Status:** accepted, 3 Dec 2026

## Context
Superlinked sponsors the hackathon. Track 2 must use SIE (Superlinked Inference Engine); Track 1, ours, has no such rule, but we chose to use SIE meaningfully, and organisers said a single embeddings call isn't enough. Sarvam is stronger on Indian speech. In the IISc/ARTPARK Vaani benchmark (Sep 2026), Saaras v3 scored 13.1% Hindi WER against 26.4% for Whisper-large-v3. Sarvam also offers a code-mix mode and keyterm boosting. The team has Sarvam credits.

## Decision

| Step | Provider | Model |
|---|---|---|
| Voice note → text (primary) | Sarvam | Saaras v4, `codemix` mode, catalogue brands as keyterms |
| Voice note → text (cross-check) | **SIE** | whisper-large-v3-turbo |
| Chit or bill photo → text | **SIE** | LightOnOCR (fallback: GLM-OCR; Sarvam Vision for handwriting if the hour-1 test says so) |
| PDF purchase order → text | **SIE** | docling (local `pdfplumber` fallback for digital PDFs) |
| Intent and line spans | **SIE** | Qwen3.8-27B with a JSON schema |
| Candidate retrieval | **SIE** | bge-m3 embeddings |
| Candidate scoring | **SIE** | Qwen3-Reranker-4B |
| Outbound safety | **SIE** | Qwen3Guard-Gen-4B |
| Reply phrasing (optional polish) | Sarvam | sarvam-105b |
| Voice replies (extension) | Sarvam | Bulbul |

## Consequences
- SIE does 6 to 7 of the roughly 10 model steps, including every step the rubric names.
- The two transcripts are compared *after* extraction, at the level of products and quantities, not word error rate. Any disagreement makes the agent ask instead of guessing.
- Two items to confirm on day one: Qwen3Guard availability on SIE Serverless (sources disagree), and the organisers' view on third-party providers (5 Dec AMA).
