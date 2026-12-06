"""Promise phrases and secret pricing terms, in Hinglish, Devanagari and English.

A *promise* is wording that commits the business to something only a person may approve:
credit ("udhaar pe bhej denge"), a discount ("discount de denge"), free goods, a guarantee,
an order being final ("pakka", "confirmed"), a payment being received, or a delivery date.
Each pattern belongs to one category so an approval record can unlock exactly that category.

All patterns run on canonical text (see ``replies.figures.canonical``): Latin lowercased,
digits ASCII, rupee words turned into ``₹``. A pattern never spans two sentences or lines.

Two kinds of wording are not promises:

* **Negated** phrases, where the negation sits right at the promise: "कोई वादा नहीं",
  "udhaar nahi chalega", "free nahi hai", "not confirmed yet". The negation must directly follow
  the promise word (or the whole phrase), at most one particle apart ("free to nahi"), or an
  English "no" / "not" must directly precede it. "nahi to" ("otherwise") does not negate, and a
  negation elsewhere in the sentence ("chinta mat kijiye, udhaar pe bhej denge") does not count.
* **Asking to confirm** the read-back, or saying it is being confirmed: "पक्का करें?",
  "pakka kar dijiye", "पक्का करते हैं". Saying it *is* final ("pakka ho gaya", "pakka kar diya",
  "pakka kar denge") still is a promise.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterator

CREDIT = "credit"
DISCOUNT = "discount"
FREE = "free"
GUARANTEE = "guarantee"
CONFIRMATION = "confirmation"
DISPATCH = "dispatch"
DELIVERY_RECORDED = "delivery_recorded"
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
    "lagath",
    "laagath",
    "marjin",
    "maarjin",
    "landing",
    "khareed",
    "kharid",
    "ghata",
    "घाटा",
    "खरीद",
    "कॉस्ट",
    "फ्लोर",
)

# End of a word. Devanagari letters and matras are not ``\w``; the danda (।, ॥) is punctuation.
_END = r"(?![\wऀ-ॣ०-ॿ])"

# A future-tense commitment: "de denge", "bhej dete hain", "chalega", "दे देंगे" ...
_WILL = (
    r"(?:(?:de|bhej|kar|laga|chhod|chod)\s*(?:denge|dege|dunga|doonga|dena\s+hai|dete\s+hain"
    r"|deta\s+hoon)|chalega|(?:ho|mil)\s*ja(?:y|e)ga"
    r"|(?:दे|भेज|कर|लगा|छोड़)\s*(?:देंगे|दूँगा|दूंगा|देते\s+हैं)|चलेगा"
    r"|(?:हो|मिल)\s*जाएगा|will\s+(?:give|send|allow|waive)|can\s+give|we\s+give)"
)
_SAME = r"[^.!?।\n]{0,40}?"  # same sentence, short distance
# Paying later: "baad mein", "agle mahine", "बाद में" ...
_LATER = r"(?:baad\s+m(?:ein|e|ai|ain)|agle\s+(?:mahine|hafte))"
_LATER_HI = r"(?:बाद\s+में|अगले\s+(?:महीने|हफ्ते|हफ़्ते))"
_PAY_LATER = r"(?:(?:de|chuka)\s+(?:dena|dijiye|dijiyega|do|dein)|dena|dein|dijiye|dijiyega)\b"
_PAY_LATER_HI = rf"(?:(?:दे|चुका)\s+(?:देना|दीजिए|दीजिये|दीजिएगा|दो|दें)|देना|दें|दीजिए|दीजिये|दीजिएगा){_END}"
# "pakka karein?", "पक्का करते हैं": asking to confirm the read-back, or confirming it now.
_CONFIRM_ASK = (
    r"(?!\s+(?:kar(?:ein|en|e|iye|o|na|ne|te|ta|ti)|kijiye"
    r"|kar\s+(?:dijiye|lijiye|dein|den|lein|rahe|raha|rahi)"
    r"|करें|करे|कीजिए|कीजिये|करिए|करिये|करो|करना|करने|करते|करता|करती"
    rf"|कर\s+(?:दीजिए|दीजिये|लीजिए|लीजिये|दें|लें|रहे|रहा|रही)){_END})"
)

_PATTERNS: dict[str, tuple[str, ...]] = {
    CREDIT: (
        rf"(?:udh?aa?r|credit|उधार|क्रेडिट){_SAME}{_WILL}",
        rf"{_WILL}{_SAME}(?:udh?aa?r|credit|उधार|क्रेडिट)",
        r"\bon\s+credit\b",
        r"\budh?aa?r\w*\s+(?:pe|par|mein|me)\b",
        r"\bcredit\s+(?:pe|par)\b",
        rf"(?:उधार|क्रेडिट)\s+(?:पे|पर|में){_END}",
        rf"\b{_LATER}\s+{_PAY_LATER}",
        rf"{_LATER_HI}\s+{_PAY_LATER_HI}",
        rf"\b(?:paise|paisa|payment|bill|bhugtaan)\s+(?:\w+\s+)?{_LATER}\b",
        rf"(?:पैसे|पैसा|बिल|भुगतान|पेमेंट)\s+(?:[^\s.!?।]+\s+)?{_LATER_HI}{_END}",
        r"\b(?:pay|settle)\b(?:\s+[\w']+){0,4}?\s+(?:later|next\s+(?:week|month))\b",
        r"\blimit\s+(?:badha|badhaa|increase|raise)\s*(?:kar\s+)?"
        r"(?:di|diya|denge|dunga|de\s+(?:di|diya|denge))\b",
        rf"लिमिट\s+बढ़ा\s*(?:दी|दिया|देंगे|दूंगा|दूँगा|दे\s+(?:दी|दिया|देंगे)){_END}",
        r"\b(?:raised|increased|extended)\s+(?:your\s+)?credit\b",
        r"\bwill\s+(?:raise|increase|extend)\s+(?:your\s+)?credit\b",
        r"\bcredit\s+limit\s+(?:has\s+been\s+|is\s+(?:now\s+)?|was\s+)?"
        r"(?:raised|increased|extended)\b",
    ),
    DISCOUNT: (
        rf"(?:discount|chh?oo?t|\bkam\b|\bless\b|छूट|डिस्काउंट|कम){_SAME}{_WILL}",
        r"\d+(?:\.\d+)?\s*%\s*(?:off|discount|chh?oo?t|kam|छूट|कम)",
    ),
    FREE: (r"\bfree\b", r"\bmuft\b", r"मुफ़्त", r"मुफ्त", r"फ्री", r"\bfoc\b"),
    GUARANTEE: (r"\bguarant", r"गारंटी", r"\bwaada\b", r"\bvaada\b", r"वादा"),
    CONFIRMATION: (
        rf"\bpakk[aei]\b{_CONFIRM_ASK}",
        rf"पक्क[ाी]{_CONFIRM_ASK}",
        r"\bconfirmed\b",
        r"\bbooked\b",
        r"\b(?:confirm|book|final)\s+(?:ho\s+gaya|kar\s+diya)",
        r"(?:कन्फ़र्म|कन्फर्म|बुक|फाइनल)\s+(?:हो\s+गया|कर\s+दिया)",
    ),
    DISPATCH: (
        r"\b(?:has\s+been|was|is)\s+dispatched\b",
        r"\brawana\s+ho\s+gaya\b",
        r"रवाना\s+हो\s+गया",
    ),
    DELIVERY_RECORDED: (
        r"\b(?:has\s+been|was|is)\s+delivered\b",
        r"\bpahunch\s+gaya\b",
        r"पहुँच\s+गया",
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
_COMPILED: dict[str, tuple[re.Pattern[str], ...]] = {  # NFC, like the canonical text
    category: tuple(re.compile(unicodedata.normalize("NFC", pattern)) for pattern in patterns)
    for category, patterns in _PATTERNS.items()
}

_NEGATION = r"(?:nahi|nahin|nhi|नहीं|नही)"
_PARTICLE = r"(?:to|toh|bhi|abhi|pe|par|mein|तो|भी|अभी|पे|पर|में)"
# A negation right after a promise word or phrase ("वादा नहीं", "free to nahi"); "nahi to"
# means "otherwise" and negates nothing.
_NEGATED_AFTER = re.compile(
    rf"\s+(?:{_PARTICLE}{_END}\s+)?{_NEGATION}{_END}(?!\s+(?:to|toh|तो){_END})"
)
# An English negation right before a promise ("no guarantee", "not confirmed", "can't pay later").
_NEGATED_BEFORE = re.compile(r"(?:\bno|\bnot|\bnever|\bcannot|n't)\s+(?:(?:yet|a|an|any)\s+)?$")
_WORD = re.compile(r"[\wऀ-ॣ०-ॿ]+")
_LOOKBACK = 24  # characters searched for an English negation before a promise


def find_promises(canonical_text: str) -> list[tuple[str, str]]:
    """``(category, fragment)`` for every promise phrase in canonical text.

    Negated phrases and requests to confirm the read-back are skipped (see the module
    docstring).
    """
    found = []
    for category, patterns in _COMPILED.items():
        for pattern in patterns:
            found.extend(
                (category, match.group(0)) for match in _unnegated(pattern, canonical_text)
            )
    return found


def _unnegated(pattern: re.Pattern[str], text: str) -> Iterator[re.Match[str]]:
    """Matches of ``pattern`` that are not negated. After a negated match the search resumes
    one character later, so "kam nahi chalega, par thoda kam kar denge" still finds the second
    promise."""
    pos = 0
    while (match := pattern.search(text, pos)) is not None:
        if _negated(text, match):
            pos = match.start() + 1
            continue
        yield match
        pos = max(match.end(), match.start() + 1)


def _negated(text: str, match: re.Match[str]) -> bool:
    """True if a negation sits right at the promise: directly after its first word or after
    the whole phrase (one particle may come between), or an English negation directly before
    it."""
    first_word = _WORD.match(text, match.start())
    after_first = first_word.end() if first_word else match.start()
    return bool(
        _NEGATED_AFTER.match(text, after_first)
        or _NEGATED_AFTER.match(text, match.end())
        or _NEGATED_BEFORE.search(text, max(0, match.start() - _LOOKBACK), match.start())
    )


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
