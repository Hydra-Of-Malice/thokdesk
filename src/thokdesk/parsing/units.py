"""Trade-unit words (peti, dabba, ladi, darjan, katta ...) mapped onto ``UnitKind``.

How many pieces a unit holds is SKU-specific (a Parle-G peti is not a Fortune peti), so this
module only names the unit. Conversion to pieces lives in the catalogue (``Sku.pieces_per``).
"""

from __future__ import annotations

from thokdesk.domain.enums import UnitKind
from thokdesk.parsing.text import normalize
from thokdesk.parsing.tokens import fold

_UNIT_WORDS: dict[UnitKind, tuple[str, str]] = {
    UnitKind.CASE: (
        "peti petti pethi petee pety petiyan carton cartons cartoon cartoons ctn ctns case cases "
        "cs crate crates pt pti",
        "पेटी पेटियां पेटियों कार्टन कार्टून केस क्रेट",
    ),
    UnitKind.INNER: (
        "dabba dabbe dabbo dibba dibbe daba box boxes bx inner inners",
        "डब्बा डब्बे डब्बों डिब्बा डिब्बे डिब्बों बॉक्स बोक्स बाक्स इनर",
    ),
    UnitKind.STRIP: (
        "ladi ladiyan ladiya ladee lari lariyan strip strips",
        "लड़ी लड़ियां लड़ियों लरी",
    ),
    UnitKind.DOZEN: ("darjan darjen darzan dozen dozens dzn doz dz", "दर्जन"),
    UnitKind.GROSS: ("gross gros", "ग्रोस ग्रॉस"),
    UnitKind.BAG: (
        "katta katte kaata kaate bori boriyan bora bore bag bags sack sacks",
        "कट्टा कट्टे बोरी बोरियां बोरा बोरे बैग",
    ),
    UnitKind.PIECE: (
        "pcs pc piece pieces peice pis nag nug packet packets pakit pkt pkts pack packs pkg "
        "pouch pouches bottle bottles btl sachet sachets nos ea unit units",
        "पीस नग पैकेट पैकेट्स पाकेट पैक पैक्स पाउच बोतल",
    ),
    UnitKind.KG: ("kg kgs kilo kilos kilogram kilograms kgm", "किलो किग्रा किलोग्राम"),
    UnitKind.GRAM: ("g gm gms gram grams gramme gr grm grms", "ग्राम ग्रा"),
    UnitKind.LITRE: ("l lt ltr ltrs litre litres liter liters lit", "लीटर लिटर ली"),
    UnitKind.ML: ("ml mls millilitre milliliter", "मिली एमएल मिलीलीटर"),
}

MEASURE_UNITS: frozenset[UnitKind] = frozenset(
    {UnitKind.KG, UnitKind.GRAM, UnitKind.LITRE, UnitKind.ML}
)


def _build() -> dict[str, UnitKind]:
    out: dict[str, UnitKind] = {}
    for unit, (roman, deva) in _UNIT_WORDS.items():
        for spelling in (*roman.split(), *deva.split()):
            key = fold(spelling)
            if key in out and out[key] is not unit:
                raise ValueError(f"unit word {spelling!r} folds onto two units")
            out[key] = unit
    return out


_UNITS_BY_KEY: dict[str, UnitKind] = _build()


def unit_for_key(key: str) -> UnitKind | None:
    """Look up an already-folded token key (fast path for the tokenizer)."""
    return _UNITS_BY_KEY.get(key)


def normalize_unit(token: str) -> UnitKind | None:
    """Map one unit word to its ``UnitKind``, or ``None`` if it is not a unit.

    >>> normalize_unit("peti"), normalize_unit("पेटी"), normalize_unit("Ctn.")
    (<UnitKind.CASE: 'case'>, <UnitKind.CASE: 'case'>, <UnitKind.CASE: 'case'>)
    >>> normalize_unit("dabba"), normalize_unit("ladi"), normalize_unit("darjan")
    (<UnitKind.INNER: 'inner'>, <UnitKind.STRIP: 'strip'>, <UnitKind.DOZEN: 'dozen'>)
    """
    word = normalize(token).strip(" .,:;!?()[]-")
    if not word or " " in word:
        return None
    return _UNITS_BY_KEY.get(fold(word))
