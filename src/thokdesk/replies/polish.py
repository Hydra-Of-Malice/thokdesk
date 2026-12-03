"""Optional LLM rephrase of a rendered reply, for warmth. Safe by construction.

The LLM only rewords. Its output is thrown away, and the original message kept, if it:

* changes, drops or adds any figure (₹ amounts, numbers, percentages, number words);
* drops any product name (``Sku.name``) that the original contained;
* adds a promise phrase or a secret pricing term the original did not have;
* switches script (a Devanagari reply coming back in Roman letters, or the reverse);
* is empty, or more than twice as long as the original;
* or the provider fails.

Owner cards are never polished. The commitment checker and the guard still run *after* polish
(``OutboundGate.release``), so polish is a convenience, not a control.
"""

from __future__ import annotations

from thokdesk.domain import Catalogue, Language, OutboundMessage
from thokdesk.parsing import detect_script
from thokdesk.providers.base import TextLLM
from thokdesk.replies.figures import canonical, figure_signature
from thokdesk.replies.promises import DEFAULT_SECRET_TERMS, find_promises, secret_term_pattern

_SCRIPT_NAMES: dict[Language, str] = {
    Language.HINDI: "Hindi in Devanagari script",
    Language.HINGLISH: "Hinglish (Hindi mixed with English) in Roman script",
    Language.ENGLISH: "simple Indian English",
}
_SYSTEM = (
    "You rewrite WhatsApp replies for a Delhi FMCG distributor's order desk so they sound warm "
    "and natural, the way the desk talks to kirana shop owners ('ji', 'bhaiya'). Write in "
    "{script}. Keep every number, rupee amount, date, time, order id and product name exactly "
    "as written, digit for digit. Keep every line. Do not add prices, discounts, credit, free "
    "goods, delivery dates, guarantees or any new fact. Reply with the rewritten message only."
)
_SECRET_RE = secret_term_pattern(DEFAULT_SECRET_TERMS)


def polish(
    message: OutboundMessage,
    llm: TextLLM | None,
    *,
    catalogue: Catalogue | None = None,
) -> OutboundMessage:
    """Return ``message`` with warmer wording, or ``message`` unchanged if anything is off.

    Pass ``catalogue`` so product names are protected too; without it only figures, promises,
    secret terms and script are checked.
    """
    if llm is None or message.kind == "owner_card" or not message.text.strip():
        return message
    try:
        draft = llm.generate_text(
            system=_SYSTEM.format(script=_SCRIPT_NAMES[message.language]),
            prompt=message.text,
            max_tokens=max(200, len(message.text)),
        ).strip()
    except Exception:  # any provider failure: keep the deterministic text
        return message
    if not _safe(message.text, draft, catalogue):
        return message
    return message.model_copy(update={"text": draft})


def _safe(original: str, draft: str, catalogue: Catalogue | None) -> bool:
    """True if ``draft`` keeps every figure and product name and adds no commitment."""
    if not draft or len(draft) > 2 * len(original):
        return False
    if figure_signature(draft) != figure_signature(original):
        return False
    if detect_script(draft) != detect_script(original):
        return False
    if catalogue is not None and any(
        sku.name in original and sku.name not in draft for sku in catalogue.skus
    ):
        return False
    before, after = canonical(original), canonical(draft)
    if not {c for c, _ in find_promises(after)} <= {c for c, _ in find_promises(before)}:
        return False
    return {m.group(0) for m in _SECRET_RE.finditer(after)} <= {
        m.group(0) for m in _SECRET_RE.finditer(before)
    }
