"""Short fixed notices the pipeline sends outside ``replies.render``.

They cover plumbing situations (receipts, unsupported file, cancelled, ...) and carry
no amounts, quantities or product names, so they always pass the commitment checker. Each
notice exists in Devanagari Hindi, Roman Hinglish and English.
"""

from __future__ import annotations

from thokdesk.domain.enums import InputKind, Language, ReasonCode
from thokdesk.domain.messages import OutboundMessage

_TEXTS: dict[str, dict[Language, str]] = {
    "ack_voice": {
        Language.HINDI: "🎤 आपका वॉइस नोट मिल गया, सुन रहे हैं…",
        Language.HINGLISH: "🎤 Voice note mil gaya, sun rahe hain…",
        Language.ENGLISH: "🎤 Got your voice note, listening…",
    },
    "ack_document": {
        Language.HINDI: "📄 मिल गया, पढ़ रहे हैं…",
        Language.HINGLISH: "📄 Mil gaya, padh rahe hain…",
        Language.ENGLISH: "📄 Got it, reading it now…",
    },
    "unsupported": {
        Language.HINDI: "माफ़ कीजिए, यह फ़ाइल हम नहीं पढ़ पाते। ऑर्डर टेक्स्ट, वॉइस नोट, पर्ची की "
        "फ़ोटो या PDF में भेजिए।",
        Language.HINGLISH: "Maaf kijiye, yeh file hum nahi padh paate. Order text, voice note, "
        "parchi ki photo ya PDF mein bhejiye.",
        Language.ENGLISH: "Sorry, we cannot read this file. Please send the order as text, a "
        "voice note, a photo of the chit or a PDF.",
    },
    "not_allowed": {
        Language.HINDI: "यह बटन आपके लिए नहीं है।",
        Language.HINGLISH: "Yeh button aapke liye nahi hai.",
        Language.ENGLISH: "That button is not meant for you.",
    },
    "customer_confirmed": {
        Language.HINDI: "धन्यवाद! ऑर्डर मालिक की मंज़ूरी के लिए भेज दिया है। मंज़ूरी मिलते ही बताएँगे।",
        Language.HINGLISH: "Shukriya! Order owner ki approval ke liye bhej diya hai. Approval "
        "milte hi batayenge.",
        Language.ENGLISH: "Thank you! The order has gone to the owner for approval. We will "
        "confirm as soon as it is approved.",
    },
    "change_howto": {
        Language.HINDI: "ठीक है, पुराना सारांश रद्द कर दिया। सही ऑर्डर पूरा दोबारा भेजिए।",
        Language.HINGLISH: "Theek hai, purana summary radd kar diya. Sahi order poora dobara "
        "bhejiye.",
        Language.ENGLISH: "OK, that summary is cancelled. Please send the full corrected order.",
    },
    "cancelled": {
        Language.HINDI: "ऑर्डर रद्द कर दिया गया है।",
        Language.HINGLISH: "Order cancel kar diya gaya hai.",
        Language.ENGLISH: "The order has been cancelled.",
    },
    "repeat_none": {
        Language.HINDI: "आपका कोई पिछला मंज़ूर ऑर्डर नहीं मिला। सामान और मात्रा लिखकर भेजिए।",
        Language.HINGLISH: "Aapka koi pichhla approved order nahi mila. Saaman aur quantity likh "
        "kar bhejiye.",
        Language.ENGLISH: "We could not find an earlier approved order from you. Please send the "
        "items and quantities.",
    },
    "guest_full": {
        Language.HINDI: "ThokDesk डेमो अभी भरा हुआ है। ThokDesk की वेबसाइट पर वेब डेमो आज़माइए।",
        Language.HINGLISH: "ThokDesk demo abhi bhara hua hai. ThokDesk ki website par web demo "
        "try kijiye.",
        Language.ENGLISH: "The ThokDesk demo is full right now. Please try the web demo on the "
        "ThokDesk website.",
    },
    "guest_left": {
        Language.HINDI: "हो गया। यह नंबर डेमो से हटा दिया गया है और अब किसी डेमो दुकान से जुड़ा नहीं है।",
        Language.HINGLISH: "Ho gaya. Yeh number demo se hata diya gaya hai aur ab kisi demo "
        "dukaan se juda nahi hai.",
        Language.ENGLISH: "Done. This number is removed from the demo and is no longer linked "
        "to any demo shop or order.",
    },
    "guest_rate_limited": {
        Language.HINDI: "इस घंटे के डेमो संदेश पूरे हो गए। थोड़ी देर बाद फिर भेजिए।",
        Language.HINGLISH: "Is ghante ke demo messages poore ho gaye. Thodi der baad phir bhejiye.",
        Language.ENGLISH: "That is all the demo messages for this hour. Please try again a "
        "little later.",
    },
    "rejected": {
        Language.HINDI: "माफ़ कीजिए, यह ऑर्डर अभी नहीं हो पाएगा। ज़्यादा जानकारी के लिए हमारी टीम "
        "आपसे बात करेगी।",
        Language.HINGLISH: "Maaf kijiye, yeh order abhi nahi ho payega. Hamari team aapse baat "
        "karegi.",
        Language.ENGLISH: "Sorry, we cannot take this order right now. Our team will get in touch.",
    },
    "offer_declined": {
        Language.HINDI: "मालिक ने यह रेट मंज़ूर नहीं किया। ऑर्डर सामान्य रेट पर ही रहेगा।",
        Language.HINGLISH: "Owner ne yeh rate approve nahi kiya. Order normal rate par hi rahega.",
        Language.ENGLISH: "The owner did not approve that price. The order stays at the "
        "standard rate.",
    },
    "use_buttons": {
        Language.HINDI: "पक्का करने या रद्द करने के लिए सारांश के नीचे वाले बटन दबाइए।",
        Language.HINGLISH: "Confirm ya cancel karne ke liye summary ke neeche wale button dabaiye.",
        Language.ENGLISH: "Please use the buttons under the summary to confirm or cancel.",
    },
    "greeting": {
        Language.HINDI: "नमस्ते! ऑर्डर भेजिए - टेक्स्ट, वॉइस नोट, पर्ची की फ़ोटो या PDF, कुछ भी चलेगा।",
        Language.HINGLISH: "Namaste! Order bhejiye - text, voice note, parchi ki photo ya PDF, "
        "kuch bhi chalega.",
        Language.ENGLISH: "Hello! Send your order as text, a voice note, a photo of the chit or "
        "a PDF.",
    },
    "enquiry": {
        Language.HINDI: "संदेश मिल गया। हमारी टीम जल्दी जवाब देगी। ऑर्डर हो तो सामान और मात्रा लिखिए।",
        Language.HINGLISH: "Message mil gaya. Hamari team jaldi jawab degi. Order ho to saaman "
        "aur quantity likhiye.",
        Language.ENGLISH: "Message received. Our team will reply soon. For an order, list the "
        "items and quantities.",
    },
    "price_which_item": {
        Language.HINDI: "किस सामान का रेट? सामान और मात्रा के साथ लिखिए।",
        Language.HINGLISH: "Kis item ka rate? Item aur quantity ke saath likhiye.",
        Language.ENGLISH: "Which item is the price for? Please include the item and quantity.",
    },
    "fallback": {
        Language.HINDI: "संदेश मिल गया। हमारी टीम जाँच करके जल्दी जवाब देगी।",
        Language.HINGLISH: "Message mil gaya. Hamari team check karke jaldi jawab degi.",
        Language.ENGLISH: "Message received. Our team will check and reply soon.",
    },
}

_REASONS: dict[str, list[ReasonCode]] = {
    "customer_confirmed": [ReasonCode.CUSTOMER_CONFIRMED],
    "rejected": [ReasonCode.OWNER_REJECTED],
}

_KIND = {"not_allowed": "refusal", "rejected": "refusal"}


def notice(
    name: str, *, to: str, language: Language, order_id: str | None = None
) -> OutboundMessage:
    """Build the fixed notice ``name`` for ``to`` in ``language``."""
    return OutboundMessage(
        to=to,
        text=_TEXTS[name][language],
        language=language,
        kind=_KIND.get(name, "info"),
        order_id=order_id,
        reason_codes=list(_REASONS.get(name, [])),
    )


def ack_for(kind: InputKind) -> str | None:
    """The receipt notice for slow inputs (voice, photo, PDF), or ``None`` for text."""
    if kind is InputKind.VOICE:
        return "ack_voice"
    if kind in (InputKind.IMAGE, InputKind.PDF):
        return "ack_document"
    return None


def owner_note(text: str, *, to: str, order_id: str | None = None) -> OutboundMessage:
    """An English note to the owner (internal, never sent to a customer)."""
    return OutboundMessage(
        to=to, text=text, language=Language.ENGLISH, kind="info", order_id=order_id
    )
