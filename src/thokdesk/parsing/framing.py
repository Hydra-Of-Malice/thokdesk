"""Drop the lines of a multi-line order that frame it rather than name an item.

Shops wrap their list in a header ("Agarwal ji ka order -", "Namaste ji, ye maal bhej dena:")
and pasted purchase orders carry the store's name and address. Such a line has no number and
no item code. It is dropped when the message also has lines that do carry a quantity:

* before the first such line, when it contains a framing word (order, list, maal, following);
* anywhere in a purchase order whose items carry buyer item codes.

Greetings, thanks and sign-offs ("Dhanyavaad", "Bill bhi bhej dena") are all filler words and
never become lines anyway. A quantity-less line that names a product in the middle or at the
end of a list ("maggi bhi bhejna") is kept, so the desk asks for its quantity.
"""

from __future__ import annotations

from dataclasses import dataclass

from thokdesk.parsing.codes import find_item_codes
from thokdesk.parsing.items import quantity_mentions
from thokdesk.parsing.mentions import QUANTITY_KINDS, MentionKind, scan
from thokdesk.parsing.roles import token_roles
from thokdesk.parsing.vocab import FRAMING_WORDS


@dataclass(frozen=True, slots=True)
class _Facts:
    quantity: bool  # an ordered quantity ("2 peti", "x 24")
    numbers: bool  # any quantity-like number, price point or asked price
    code: bool
    framing: bool


def _facts(line: str) -> _Facts:
    parsed = scan(line.replace("|", " "))
    mentions = parsed.mentions
    quantity = bool(quantity_mentions(mentions, token_roles(parsed)))
    numbers = any(m.kind in QUANTITY_KINDS or m.kind is MentionKind.ASK for m in mentions)
    framing = any(token.is_word and token.key in FRAMING_WORDS for token in parsed.tokens)
    return _Facts(quantity, numbers, bool(find_item_codes(line)), framing)


def drop_framing_lines(lines: list[str]) -> list[str]:
    """``lines`` without header and purchase-order address lines (see module docstring)."""
    facts = [_facts(line) for line in lines]
    body = [index for index, fact in enumerate(facts) if fact.quantity or fact.code]
    if len(lines) < 2 or not body:
        return lines
    has_codes = any(fact.code for fact in facts)
    kept: list[str] = []
    for index, (line, fact) in enumerate(zip(lines, facts, strict=True)):
        bare = not (fact.numbers or fact.code)
        header = index < body[0] and fact.framing
        if bare and (header or has_codes):
            continue
        kept.append(line)
    return kept
