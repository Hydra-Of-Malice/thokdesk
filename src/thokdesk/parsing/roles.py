"""Give every token of a scanned line a role: product word, filler, unit, mention, ...

Roles decide which words form ``product_text`` and where one order item ends and the next
begins ("parle 2 peti maggi 3 peti" has two product runs and two quantities).
"""

from __future__ import annotations

from enum import StrEnum

from thokdesk.parsing.mentions import Scan
from thokdesk.parsing.number_words import DO_WORDS
from thokdesk.parsing.units import MEASURE_UNITS, unit_for_key
from thokdesk.parsing.vocab import (
    CORRECTION_WORDS,
    DAAL_WORDS,
    FILLER_WORDS,
    GIVE_VERBS,
    JI_WORDS,
    MULTIPLIER_WORDS,
    NEGATION_WORDS,
    RECIPIENT_PRONOUNS,
    TIME_SURFACE,
    TIME_WORDS,
    WALA_WORDS,
)


class Role(StrEnum):
    """What one token contributes to an order line."""

    PRODUCT = "product"  # names or describes the product
    WALA = "wala"  # "laal wala": kept in product_text, but not a product word by itself
    UNIT = "unit"  # a unit word with no number of its own ("peti bhejo")
    FILLER = "filler"  # politeness, verbs, particles, cue words
    MENTION = "mention"  # part of a labelled number
    PUNCT = "punct"
    CODE = "code"  # inside a buyer item code


_NON_PRODUCT = FILLER_WORDS | CORRECTION_WORDS | NEGATION_WORDS | MULTIPLIER_WORDS | TIME_WORDS
_NON_PRODUCT |= RECIPIENT_PRONOUNS | DO_WORDS


def token_roles(scan: Scan) -> list[Role]:
    """One ``Role`` per token of ``scan``."""
    roles: list[Role] = []
    for index, token in enumerate(scan.tokens):
        if index in scan.skipped:
            roles.append(Role.CODE)
        elif scan.mention_at(index) is not None:
            roles.append(Role.MENTION)
        elif token.is_number:
            roles.append(Role.PRODUCT)
        elif not token.is_word:
            roles.append(Role.PUNCT)
        elif token.key in WALA_WORDS:
            roles.append(Role.WALA)
        elif (unit := unit_for_key(token.key)) is not None:
            # A weight word with no number names the product ("parle g", "fortune litre wala").
            roles.append(Role.PRODUCT if unit in MEASURE_UNITS else Role.UNIT)
        elif token.key in JI_WORDS:
            roles.append(Role.PRODUCT if _after_name(roles) else Role.FILLER)
        elif token.key in _NON_PRODUCT or token.text in TIME_SURFACE:
            roles.append(Role.FILLER)
        elif token.key in DAAL_WORDS and _next_key(scan, index) in GIVE_VERBS:
            roles.append(Role.FILLER)  # "bhi daal dena": the verb, not lentils
        else:
            roles.append(Role.PRODUCT)
    return roles


def _next_key(scan: Scan, index: int) -> str | None:
    """Key of the next word, unless it is part of a number ("dal do kilo" is 2 kg of dal)."""
    following = scan.tokens[index + 1] if index + 1 < len(scan.tokens) else None
    if following is None or not following.is_word or scan.mention_at(index + 1) is not None:
        return None
    return following.key


def _after_name(roles: list[Role]) -> bool:
    """True if the last non-punctuation role so far is a product word ("parle ji", "parle-ji")."""
    for role in reversed(roles):
        if role is not Role.PUNCT:
            return role is Role.PRODUCT
    return False


def has_product(roles: list[Role], first: int = 0, last: int | None = None) -> bool:
    """True if any token in ``roles[first:last]`` is a product word."""
    return any(role is Role.PRODUCT for role in roles[first:last])


def follows_product(roles: list[Role], index: int) -> bool:
    """True if the nearest non-filler token before ``index`` is a product word."""
    for back in range(index - 1, -1, -1):
        if roles[back] in (Role.FILLER, Role.PUNCT):
            continue
        return roles[back] is Role.PRODUCT
    return False
