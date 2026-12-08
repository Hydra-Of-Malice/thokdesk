""" "Mera order kahan hai?": a shop asks where its order is, and gets its latest order's state.

The answer is read from the stored order only (its status and, for a hold, its reason codes).
It never names a delivery time, because none is stored, and it carries no amounts. The pipeline
sends it through the outbound gate like every other reply.
"""

from __future__ import annotations

import re

from thokdesk.domain.enums import Language, OrderStatus, ReasonCode
from thokdesk.domain.orders import Order

ANSWERED = (
    OrderStatus.NEEDS_CLARIFICATION,
    OrderStatus.AWAITING_CUSTOMER_CONFIRMATION,
    OrderStatus.AWAITING_OWNER_APPROVAL,
    OrderStatus.HELD,
    OrderStatus.APPROVED,
    OrderStatus.DISPATCHED,
    OrderStatus.DELIVERED,
)
"""Statuses a status question is answered about (cancelled, rejected and expired are not)."""

_ASK = re.compile(
    r"(?:\b(?:mera|meri|hamara|humara|my|our)\s+(?:order|maal|saaman|saman)\b.{0,24}"
    r"\b(?:kahan|kaha|kidhar|kab|status|kya hua|aaya|aayega|ayega|where)\b)"
    r"|(?:\border\s+(?:kahan|kaha|kidhar|kab|ka status|status)\b)"
    r"|(?:\b(?:where\s+is|status\s+of)\s+(?:my|our|the)\s+order\b)"
    r"|(?:^\s*(?:order\s+)?status\s*\??\s*$)"
    r"|(?:(?:ऑर्डर|आर्डर|माल|सामान)\s*(?:का\s+)?(?:कहाँ|कहां|कब|स्टेटस))",
    re.IGNORECASE,
)
_MAX_CHARS = 80
_HINGLISH_ASK = frozenset(
    [
        "mera",
        "meri",
        "hamara",
        "humara",
        "kahan",
        "kaha",
        "kidhar",
        "kab",
        "aayega",
        "ayega",
        "aaya",
        "kya",
        "hua",
    ]
)


def reply_language(text: str | None, detected: Language) -> Language:
    """The detector's language, except that a Roman status question in Hindi words
    ("mera order kab aayega") is answered in Hinglish, not English."""
    words = set((text or "").lower().split())
    if detected is Language.ENGLISH and words & _HINGLISH_ASK:
        return Language.HINGLISH
    return detected


def is_status_question(text: str | None) -> bool:
    """True for a short question about where an order is ("mera order kahan hai")."""
    cleaned = " ".join((text or "").split())
    return bool(cleaned) and len(cleaned) <= _MAX_CHARS and _ASK.search(cleaned) is not None


_STATUS: dict[OrderStatus, dict[Language, str]] = {
    OrderStatus.NEEDS_CLARIFICATION: {
        Language.ENGLISH: "Order #{id} is waiting for your answer to our question. Please reply "
        "to it so we can go ahead.",
        Language.HINGLISH: "Order #{id} mein humne ek sawaal poocha hai. Uska jawab dijiye, phir "
        "aage badhenge.",
        Language.HINDI: "ऑर्डर #{id} में हमने एक सवाल पूछा है। उसका जवाब दीजिए, फिर आगे बढ़ेंगे।",
    },
    OrderStatus.AWAITING_CUSTOMER_CONFIRMATION: {
        Language.ENGLISH: "Order #{id} is waiting for you to check the summary we sent and tap "
        "the button.",
        Language.HINGLISH: "Order #{id} aapki taraf se check hona baaki hai. Bheja hua summary "
        "dekh kar button dabaiye.",
        Language.HINDI: "ऑर्डर #{id} आपकी तरफ़ से जाँच होना बाकी है। भेजा हुआ सारांश देखकर बटन दबाइए।",
    },
    OrderStatus.AWAITING_OWNER_APPROVAL: {
        Language.ENGLISH: "Order #{id} is with the owner for approval. We will message you as "
        "soon as it is approved.",
        Language.HINGLISH: "Order #{id} owner ke paas approval ke liye hai. Approval milte hi "
        "batayenge.",
        Language.HINDI: "ऑर्डर #{id} मालिक के पास मंज़ूरी के लिए है। मंज़ूरी मिलते ही बताएँगे।",
    },
    OrderStatus.APPROVED: {
        Language.ENGLISH: "Order #{id} is approved and will be packed for dispatch.",
        Language.HINGLISH: "Order #{id} approve ho gaya hai, dispatch ke liye pack hoga.",
        Language.HINDI: "ऑर्डर #{id} मंज़ूर हो गया है, डिस्पैच के लिए पैक होगा।",
    },
    OrderStatus.DISPATCHED: {
        Language.ENGLISH: "Order #{id} has been dispatched.",
        Language.HINGLISH: "Order #{id} dispatch ho gaya hai.",
        Language.HINDI: "ऑर्डर #{id} डिस्पैच हो गया है।",
    },
    OrderStatus.DELIVERED: {
        Language.ENGLISH: "Order #{id} is recorded as delivered.",
        Language.HINGLISH: "Order #{id} deliver ho chuka hai, aisa record mein hai.",
        Language.HINDI: "ऑर्डर #{id} रिकॉर्ड के अनुसार डिलीवर हो चुका है।",
    },
    OrderStatus.HELD: {
        Language.ENGLISH: "Order #{id} is on hold{why}. The owner will get in touch.",
        Language.HINGLISH: "Order #{id} abhi ruka hua hai{why}. Owner aapse baat karenge.",
        Language.HINDI: "ऑर्डर #{id} अभी रुका हुआ है{why}। मालिक आपसे बात करेंगे।",
    },
}

_HOLD_WHY: dict[ReasonCode, dict[Language, str]] = {
    ReasonCode.OVERDUE_INVOICE: {
        Language.ENGLISH: " because an earlier bill is overdue",
        Language.HINGLISH: " kyunki purana bill baaki hai",
        Language.HINDI: " क्योंकि पुराना बिल बाकी है",
    },
    ReasonCode.CREDIT_LIMIT_EXCEEDED: {
        Language.ENGLISH: " because the credit limit is used up",
        Language.HINGLISH: " kyunki khaate ki limit poori ho gayi hai",
        Language.HINDI: " क्योंकि खाते की लिमिट पूरी हो गई है",
    },
}

_NONE = {
    Language.ENGLISH: "We have no open order from you right now. Send the items and quantities "
    "and we will prepare one.",
    Language.HINGLISH: "Abhi aapka koi khula order nahi hai. Saaman aur quantity bhejiye, hum "
    "order bana denge.",
    Language.HINDI: "अभी आपका कोई खुला ऑर्डर नहीं है। सामान और मात्रा भेजिए, हम ऑर्डर बना देंगे।",
}


def status_text(order: Order | None, language: Language) -> str:
    """The reply for ``order`` (the shop's latest answered order), or the no-order reply."""
    if order is None or order.status not in _STATUS:
        return _NONE.get(language, _NONE[Language.ENGLISH])
    texts = _STATUS[order.status]
    why = ""
    if order.status is OrderStatus.HELD:
        code = next((c for c in order.reason_codes if c in _HOLD_WHY), None)
        if code is not None:
            why = _HOLD_WHY[code].get(language, _HOLD_WHY[code][Language.ENGLISH])
    template = texts.get(language, texts[Language.ENGLISH])
    return template.format(id=order.order_id, why=why)


__all__ = ["ANSWERED", "is_status_question", "reply_language", "status_text"]
