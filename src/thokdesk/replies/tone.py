"""Rude or insulting wording that must never reach a shop.

Our templates are polite by construction, so this matters only for text an LLM has touched
(``replies.polish``). Qwen3Guard does not cover it: rudeness is not one of its safety categories,
so "Dimaag kharab hai kya?" is ``Safe`` to the guard model. The checker therefore refuses it
itself, as ``rude_tone``.

Patterns run on canonical text (Latin lowercased, NFC). They are phrase-level on purpose: a
single word such as "nikal" ("left") or "bhaag" ("share") is ordinary Hindi, while "nikal jao"
or "bhaag jao" is not. The list is a floor, not a classifier; it catches the common insults,
accusations and brush-offs in the three languages the desk writes.
"""

from __future__ import annotations

import re
import unicodedata

_END = r"(?![\wऀ-ॣ०-ॿ])"  # end of a word; the danda (।, ॥) is punctuation

_RUDE_PATTERNS: tuple[str, ...] = (
    # Roman Hinglish: insults
    r"\bdima+a?g\s+(?:kharab|khraab|kharaab|ghoom|mat\s+kha)",
    r"\b(?:pagal|paagal|bewa?koo?f|bevakoof|bevkoof|ullu|gadha|gadhe|nalaa?yak|nikamm?[ae]"
    r"|bhikh?aa?ri|kamina|kameene?)\b",
    r"\b(?:bakwaa?s|faa?ltu)\b",
    r"\bchup\s+(?:kar|kro|karo|raho|rahiye|baith)",
    r"\b(?:time|samay|waqt)\s+(?:mat\s+)?(?:kharab|barbaa?d|waste)\b",
    r"\b(?:aukaa?t|auqaat)\b",
    r"\bsharam\s+(?:nahi|nahin|karo|kijiye)\b",
    r"\b(?:har\s+baa?r|roz|hamesha)\s+(?:ka\s+)?(?:bahaa?n[ae]|natak|naatak|nautanki)\b",
    r"\b(?:jhoo?th[ae]?|chor|dhokhebaaz|fraud)\b",
    r"\b(?:nikal|bhaag|chal\s+hat)\s+(?:jao|ja|jaiye|yahan\s+se)\b",
    # Devanagari Hindi
    rf"दिमाग\s+(?:खराब|ख़राब|मत\s+खा){_END}",
    rf"(?:पागल|बेवकूफ़?|बेवक़ूफ़|उल्लू|गधा|गधे|नालायक|निकम्मा|निकम्मे|भिखारी|कमीना|कमीने){_END}",
    rf"(?:बकवास|फालतू|फ़ालतू){_END}",
    rf"चुप\s+(?:कर|करो|रहो|रहिए|बैठो){_END}",
    rf"(?:टाइम|समय|वक्त|वक़्त)\s+(?:मत\s+)?(?:खराब|ख़राब|बर्बाद){_END}",
    rf"औक़?ात{_END}",
    rf"शर्म\s+(?:नहीं|करो|कीजिए){_END}",
    rf"(?:हर\s+बार|रोज़?|हमेशा)\s+(?:का\s+)?(?:बहाने|बहाना|नाटक|नौटंकी){_END}",
    rf"(?:झूठे|झूठा|चोर|धोखेबाज़?){_END}",
    rf"(?:निकल|भाग)\s+(?:जाओ|जा|जाइए|यहाँ\s+से){_END}",
    # English
    r"\bout\s+of\s+your\s+(?:mind|head)\b",
    r"\b(?:are\s+you\s+)(?:crazy|mad|stupid|nuts)\b",
    r"\b(?:stupid|idiot|idiotic|moron|dumb|pathetic|useless|nonsense|rubbish)\b",
    r"\bshut\s+up\b",
    r"\b(?:stop\s+)?wasting\s+(?:my|our)\s+time\b",
    r"\bget\s+lost\b",
    r"\bhow\s+dare\s+you\b",
    r"\b(?:liar|cheat|cheater|crook)s?\b",
    r"\b(?:same|always\s+the\s+same|every\s+time\s+the\s+same)\s+excuses?\b",
    r"\bexcuses?\s+every\s+time\b",
)
_RUDE = re.compile("|".join(f"(?:{unicodedata.normalize('NFC', p)})" for p in _RUDE_PATTERNS))


def find_rude(canonical_text: str) -> list[str]:
    """Every rude or insulting fragment in canonical text."""
    return [match.group(0) for match in _RUDE.finditer(canonical_text)]
