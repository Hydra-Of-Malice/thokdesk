"""Public quantity and price readers built on the mention scanner.

* ``parse_quantities``: every quantity-like number in a text (contract API).
* ``resolve_quantity``: the one ordered quantity in a short phrase, or ``None`` if unclear.
  ``extraction`` uses it to re-parse the ``quantity_text`` spans an LLM proposes.
* ``parse_price_paise``: a rupee amount ("₹116", "116 rupay", "ek sau solah") in paise.
"""

from __future__ import annotations

from thokdesk.domain.orders import QuantityMention
from thokdesk.parsing.items import choose_quantity
from thokdesk.parsing.mentions import (
    PRICE_KINDS,
    QUANTITY_KINDS,
    Mention,
    MentionKind,
    scan,
)
from thokdesk.parsing.numbers import rupees_to_paise


def _to_quantity_mention(mention: Mention, value_index: int = 0) -> QuantityMention:
    value = mention.alternatives[value_index] if mention.alternatives else mention.value
    return QuantityMention(
        text=mention.text,
        value=value,
        unit=mention.unit,
        unit_text=mention.unit_text,
        price_point_paise=mention.price_point_paise,
        start=mention.start,
        end=mention.end,
    )


def parse_quantities(text: str) -> list[QuantityMention]:
    """Every quantity-like number in ``text``, in order of appearance.

    Returned: counts ("2 peti", "teen"), weights/volumes ("5 kg"), multipliers ("x 24"), price
    points ("₹5 wala" -> ``price_point_paise=500``) and ambiguous "N wala" descriptors
    ("12 wala box": ``value=12``, no unit, no price point, because it may be a box of 12 or the
    ₹12 pack). A range or conflict ("do-teen peti", "do (3) peti") yields one mention per value
    with the same span. Asked or referenced prices ("116 lagao"), percentages, dates and item
    codes are not quantities and are left out.

    ``start``/``end`` index into ``normalize(text)``; ``text`` is that slice.
    """
    result: list[QuantityMention] = []
    for mention in scan(text).mentions:
        if mention.kind not in QUANTITY_KINDS:
            continue
        count = len(mention.alternatives) or 1
        result.extend(_to_quantity_mention(mention, index) for index in range(count))
    return result


def resolve_quantity(text: str) -> QuantityMention | None:
    """The single ordered quantity in a short phrase such as "dhai peti" or "x 24 pcs".

    Returns ``None`` when there is no quantity or it is unclear (a range, a conflict, or two
    different quantities). Price points and "N wala" descriptors are never the quantity.
    """
    chosen = choose_quantity(scan(text))
    return _to_quantity_mention(chosen) if chosen is not None else None


def parse_price_paise(text: str) -> int | None:
    """A single rupee amount in integer paise ("₹116" -> 11600, "116.50" -> 11650).

    Reads digits or number words, with or without ``₹``/"rupay". Returns ``None`` if there is
    no amount or there are two different ones.
    """
    readable = PRICE_KINDS | {MentionKind.COUNT, MentionKind.PRICE_POINT}
    values = {
        mention.value
        for mention in scan(text).mentions
        if mention.kind in readable and (mention.kind is not MentionKind.COUNT or not mention.unit)
    }
    if len(values) != 1:
        return None
    return rupees_to_paise(values.pop())
