"""Hard rules R1-R9 for drafting purchase orders (research notes, section 5).

Each rule returns a ``RuleFinding`` (or ``None`` when it does not fire): a reason code, the facts
it used, and plain-language reasons in English and Hindi. Rules never compute order quantities
(``planner`` and ``policy`` do); they decide *keep or hold* and say *why*.

* R1 never auto-send, R2 cash budget: ``approval``
* R3 max cover and shelf-life cap, R4 expiry-prone SKUs: ``cover``
* R5 push detection: ``push``
* R6 price events (pre-buy, pause): ``price``
* R7 data quality, R8 new or discontinued SKU: ``data``
* R9 inbound invoice mismatch hook: ``invoice``
"""

from thokdesk.replenishment.rules.approval import budget_deferral, never_auto_send
from thokdesk.replenishment.rules.cover import case_exceeds_cap, cover_cap, expiry_prone
from thokdesk.replenishment.rules.data import (
    case_pack_mismatch,
    discontinued,
    estimated_history,
    is_new_trial,
    low_history,
    missing_terms_for_ask,
    missing_terms_for_shortfall,
    new_sku_trial,
    not_in_catalogue,
)
from thokdesk.replenishment.rules.invoice import check_inbound_invoice
from thokdesk.replenishment.rules.price import prebuy_blocked, price_drop_pause, price_hike_prebuy
from thokdesk.replenishment.rules.push import company_ask

__all__ = [
    "budget_deferral",
    "case_exceeds_cap",
    "case_pack_mismatch",
    "check_inbound_invoice",
    "company_ask",
    "cover_cap",
    "discontinued",
    "estimated_history",
    "expiry_prone",
    "is_new_trial",
    "low_history",
    "missing_terms_for_ask",
    "missing_terms_for_shortfall",
    "never_auto_send",
    "new_sku_trial",
    "not_in_catalogue",
    "prebuy_blocked",
    "price_drop_pause",
    "price_hike_prebuy",
]
