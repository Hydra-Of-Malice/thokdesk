"""Promise phrases and secret pricing terms, in Hinglish, Devanagari and English.

A *promise* is wording that commits the business to something only a person may approve:
credit ("udhaar pe bhej denge"), a discount ("discount de denge"), free goods, a guarantee,
an order being final ("pakka", "confirmed"), a payment being received, or a delivery date.
Each pattern belongs to one category so an approval record can unlock exactly that category.

All patterns run on canonical text (see ``replies.figures.canonical``): Latin lowercased,
digits ASCII, rupee words turned into ``₹``. A pattern never spans two sentences or lines.
"""

from __future__ import annotations

import re

CREDIT = "credit"
DISCOUNT = "discount"
FREE = "free"
GUARANTEE = "guarantee"
CONFIRMATION = "confirmation"
PAYMENT_RECEIVED = "payment_received"
DELIVERY = "delivery"

DEFAULT_SECRET_TERMS: tuple[str, ...] = (
    "cost",
    "margin",
    "landed",
    "floor",
    "लागत",
    "मार्जिन",
    "lagat",
    "laagat",
    "khareed",
    "kharid",
    "ghata",
    "घाटा",
    "खरीद",
    "कॉस्ट",
    "फ्लोर",
)

# A future-tense commitment: "de denge", "bhej denge", "kar denge", "chalega", "दे देंगे" ...
_WILL = (
    r"(?:(?:de|bhej|kar|laga|chhod|chod)\s*(?:denge|dege|dunga|doonga|dena\s+hai)|chalega"
    r"|(?:ho|mil)\s*ja(?:y|e)ga|(?:दे|भेज|कर|लगा|छोड़)\s*(?:देंगे|दूँगा|दूंगा)|चलेगा"
    r"|(?:हो|मिल)\s*जाएगा|will\s+(?:give|send|allow|waive)|can\s+give|we\s+give)"
)
_SAME = r"[^.!?।\n]{0,40}?"  # same sentence, short distance

_PATTERNS: dict[str, tuple[str, ...]] = {
    CREDIT: (
        rf"(?:udh?aa?r|credit|उधार|क्रेडिट){_SAME}{_WILL}",
        rf"{_WILL}{_SAME}(?:udh?aa?r|credit|उधार|क्रेडिट)",
        r"\bon\s+credit\b",
        r"\bbaad\s+mein\s+(?:de|dena)\s+(?:dena|dijiye|do)\b",
    ),
    DISCOUNT: (
        rf"(?:discount|chh?oo?t|\bkam\b|\bless\b|छूट|डिस्काउंट|कम){_SAME}{_WILL}",
        r"\d+(?:\.\d+)?\s*%\s*(?:off|discount|chh?oo?t|kam|छूट|कम)",
    ),
    FREE: (r"\bfree\b", r"\bmuft\b", r"मुफ़्त", r"मुफ्त", r"फ्री", r"\bfoc\b"),
    GUARANTEE: (r"\bguarant", r"गारंटी", r"\bwaada\b", r"\bvaada\b", r"वादा"),
    CONFIRMATION: (
        r"\bpakk[aei]\b",
        r"पक्क[ाी]",
        r"\bconfirmed\b",
        r"\bbooked\b",
        r"\b(?:confirm|book|final)\s+(?:ho\s+gaya|kar\s+diya)",
        r"(?:कन्फ़र्म|कन्फर्म|बुक|फाइनल)\s+(?:हो\s+गया|कर\s+दिया)",
    ),
    PAYMENT_RECEIVED: (
        r"\bpayment\s+(?:mil\s+gay|aa\s+gay|received|ho\s+gay|credit\s+ho)",
        r"\breceived\s+(?:your|the)\s+payment",
        r"(?:भुगतान|पेमेंट)\s+(?:मिल|आ)\s+गया",
        r"\b(?:you\s+have\s+)?paid\s+in\s+full\b",
    ),
    DELIVERY: (
        rf"(?:\bkal\b|\baaj\b|\bparso|\btomorrow\b|\btoday\b|कल|आज|परसों){_SAME}"
        r"(?:pahunch|deliver|bhej|पहुँच|पहुंच|भेज|डिलीवर)\w*\s*(?:denge|dunga|jayega|देंगे|जाएगा)",
        r"\bwill\s+be\s+delivered\b",
    ),
}
_COMPILED: dict[str, tuple[re.Pattern[str], ...]] = {
    category: tuple(re.compile(pattern) for pattern in patterns)
    for category, patterns in _PATTERNS.items()
}


def find_promises(canonical_text: str) -> list[tuple[str, str]]:
    """``(category, fragment)`` for every promise phrase in canonical text."""
    found = []
    for category, patterns in _COMPILED.items():
        for pattern in patterns:
            found.extend((category, match.group(0)) for match in pattern.finditer(canonical_text))
    return found


def secret_term_pattern(terms: tuple[str, ...] | list[str]) -> re.Pattern[str]:
    """One pattern for all secret terms. Latin terms match whole-word prefixes ("cost",
    "costing"); Devanagari terms match anywhere, since matras break ``\\b``."""
    parts = []
    for term in terms:
        lowered = term.lower()
        if lowered.isascii():
            parts.append(rf"\b{re.escape(lowered)}")
        else:
            parts.append(re.escape(lowered))
    return re.compile("|".join(parts)) if parts else re.compile(r"(?!x)x")
