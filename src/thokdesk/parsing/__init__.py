"""Deterministic Hinglish/Hindi text handling: scripts, normalisation, numbers, units, lines.

The public API is listed in ``docs/module-contracts.md``. Nothing here calls a model.
"""

from thokdesk.parsing.text import detect_script, normalize, phonetic_key

__all__ = ["detect_script", "normalize", "phonetic_key"]
