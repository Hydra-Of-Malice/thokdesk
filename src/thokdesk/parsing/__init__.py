"""Deterministic Hinglish/Hindi text handling: scripts, normalisation, numbers, units, lines.

The public API is listed in ``docs/module-contracts.md``. Nothing here calls a model.
Beyond the contract: ``resolve_quantity`` and ``parse_price_paise`` (used by
``thokdesk.extraction`` to re-parse spans an LLM proposes) and ``devanagari_key`` (the
Devanagari twin of ``phonetic_key``).
"""

from thokdesk.parsing.intent import detect_intent
from thokdesk.parsing.language import detect_language
from thokdesk.parsing.lines import split_order_lines
from thokdesk.parsing.numbers import parse_number_word
from thokdesk.parsing.quantities import parse_price_paise, parse_quantities, resolve_quantity
from thokdesk.parsing.rule_extract import rule_extract
from thokdesk.parsing.text import detect_script, devanagari_key, normalize, phonetic_key
from thokdesk.parsing.units import normalize_unit

__all__ = [
    "detect_intent",
    "detect_language",
    "detect_script",
    "devanagari_key",
    "normalize",
    "normalize_unit",
    "parse_number_word",
    "parse_price_paise",
    "parse_quantities",
    "phonetic_key",
    "resolve_quantity",
    "rule_extract",
    "split_order_lines",
]
