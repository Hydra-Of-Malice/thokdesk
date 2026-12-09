"""Write the synthetic media samples the web demo can send with one click.

    uv run python scripts/make_demo_samples.py

* ``web/public/samples/chit.png``: the handwritten-style chit of scenario ``photo-04``
  (``eval/datasets/scenario_media/chit-04.png``), copied byte for byte so the offline fakes
  read it with the same scripted text the scenario replay uses.
* ``web/public/samples/po-4471.pdf``: an English purchase order from FreshBasket Mini Mart
  (seed shop C027) that names items by the shop's own item codes, with a real text layer.
* ``web/public/samples/voice-hindi.ogg``: a Hindi order spoken by Sarvam Bulbul (OGG Opus)
  when ``SARVAM_API_KEY`` is set.  When it is not set, the script falls back to the macOS
  ``say -v Lekha`` command plus ``ffmpeg`` (OGG Opus mono 16 kHz) if both tools are
  available; otherwise this file is skipped with a note.

All three are synthetic: no real shop wrote, photographed or spoke them.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "web" / "public" / "samples"
CHIT_SOURCE = ROOT / "eval" / "datasets" / "scenario_media" / "chit-04.png"

PO_LINES = [
    "PURCHASE ORDER PO-4471",
    "FreshBasket Mini Mart, Malviya Nagar, New Delhi",
    "To: Lakshmi FMCG Distributors (synthetic demo)",
    "",
    "Item Code | Description | Qty | Unit",
    "FB-10101 | PG GLUCO BISC 65G | 2 | CS",
    "FB-10115 | MAGGI MAS NDL 280G | 1 | CS",
    "FB-10136 | SURF XL EASY WASH 1KG | 1 | CS",
    "",
    "Synthetic sample for the ThokDesk demo.",
]

VOICE_TEXT = "भैया दो पेटी पारले जी पाँच वाला और एक पेटी मैगी मसाला भेज दो"


def write_chit() -> Path:
    target = OUT / "chit.png"
    shutil.copyfile(CHIT_SOURCE, target)
    return target


def write_pdf() -> Path:
    from thokdesk.providers.samples import text_pdf

    target = OUT / "po-4471.pdf"
    target.write_bytes(text_pdf(PO_LINES))
    return target


def write_voice_macos() -> Path | None:
    """Synthesise voice-hindi.ogg using macOS ``say -v Lekha`` and ``ffmpeg``.

    Returns the output path on success, or ``None`` if either tool is unavailable.
    The temporary AIFF file is always removed before returning.
    """
    if not shutil.which("say"):
        print("macOS say not found: skipped voice-hindi.ogg offline fallback", file=sys.stderr)
        return None
    if not shutil.which("ffmpeg"):
        print("ffmpeg not found: skipped voice-hindi.ogg offline fallback", file=sys.stderr)
        return None

    target = OUT / "voice-hindi.ogg"
    tmp_aiff: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(suffix=".aiff", delete=False) as fh:
            tmp_aiff = Path(fh.name)

        subprocess.run(
            ["say", "-v", "Lekha", "-o", str(tmp_aiff), VOICE_TEXT],
            check=True,
        )
        subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-i",
                str(tmp_aiff),
                "-c:a",
                "libopus",
                "-ar",
                "16000",
                "-ac",
                "1",
                str(target),
            ],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    finally:
        if tmp_aiff is not None and tmp_aiff.exists():
            tmp_aiff.unlink()

    print("engine: macOS say (Lekha) + ffmpeg")
    return target


def write_voice() -> Path | None:
    from thokdesk.config import Settings

    settings = Settings()
    if not settings.sarvam_api_key:
        return write_voice_macos()

    from thokdesk.domain.enums import Language
    from thokdesk.providers.factory import _sarvam_slots

    tts = _sarvam_slots(settings)["tts"]  # Bulbul, already OGG/Opus
    target = OUT / "voice-hindi.ogg"
    target.write_bytes(tts.synthesize(VOICE_TEXT, language=Language.HINDI))
    print("engine: Sarvam Bulbul")
    return target


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    for path in (write_chit(), write_pdf(), write_voice()):
        if path is not None:
            print(f"wrote {path.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
