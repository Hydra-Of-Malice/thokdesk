"""Keyword rules for what a message is trying to do (``Intent``).

Cue phrases are matched on folded tokens, so spelling variants and both scripts work the same
way ("bhej do", "भेज दो"). Checks run in a fixed order; the first that fires wins:

1. CANCEL ("cancel", "mat bhejo"; "nahi chahiye" only when no quantity is given)
2. PAYMENT_CLAIM, explicit ("payment kar diya", "paise bhej diye", "paid", "UTR 4521",
   "cheque salesman ko de diya")
3. PRICE_ASK ("116 lagao", "rate kam karo", "₹116 karo", "116 me do", "best rate", "2% extra")
4. CHANGE ("ki jagah", "hata do", "aur 2 dabba ... bhi" at the start)
5. ENQUIRY, explicit ("rate kya hai", "milega kya", "kab tak")
6. ORDER (a quantity, "same as last time", or an order verb with a product word)
7. PAYMENT_CLAIM, weak ("UPI", "paytm", "NEFT" alone)
8. CONFIRM ("haan", "ok", "theek hai", "sahi hai", 👍) when nothing else is said
9. GREETING ("namaste", "ram ram", "hi") when nothing else is said
10. ENQUIRY, weak (a question mark or "kya"/"kitna")
11. ORDER, weak (a product with a price point or spend amount: "Lux 10 wala", "₹500 ka kaju")
12. OTHER
"""

from __future__ import annotations

import re

from thokdesk.domain.enums import Intent
from thokdesk.parsing.lines import without_document_noise
from thokdesk.parsing.mentions import Mention, MentionKind, Scan, scan
from thokdesk.parsing.roles import has_product, token_roles
from thokdesk.parsing.tokens import fold


def _phrases(*phrases: str) -> tuple[str, ...]:
    return tuple(" " + " ".join(fold(word) for word in phrase.split()) + " " for phrase in phrases)


def _words(text: str) -> frozenset[str]:
    return frozenset(fold(word) for word in text.split())


_CANCEL = _phrases(
    "cancel",
    "cancal",
    "cansel",
    "mat bhejo",
    "mat bhejna",
    "mat bhejiye",
    "mat bhej",
    "rehne do",
    "rahne do",
    "रद्द",
    "कैंसिल",
    "कैंसल",
    "मत भेजो",
    "मत भेजना",
    "रहने दो",
)
_NOT_CANCEL = _phrases("cancel mat", "cancel nahi", "cancel na")
_NOT_WANTED = _phrases("nahi chahiye", "nahin chahiye", "nai chahiye", "नहीं चाहिए")
_PAYMENT_STRONG = _phrases(
    "payment kar diya",
    "payment kar di",
    "payment kardi",
    "payment kardiya",
    "payment ho gaya",
    "payment ho gayi",
    "payment ho gya",
    "payment done",
    "payment kiya",
    "paid",
    "pay kar diya",
    "pay kiya",
    "paise bhej diye",
    "paise bhej diya",
    "paise bhej di",
    "paisa bhej diya",
    "paise daal diye",
    "paisa daal diya",
    "paise dal diye",
    "paise transfer",
    "paisa transfer",
    "amount bhej diya",
    "transfer kar diya",
    "transfer kiya",
    "upi kar diya",
    "upi kiya",
    "gpay kar diya",
    "phonepe kar diya",
    "paytm kar diya",
    "cheque de diya",
    "cheque diya",
    "utr",
    "transaction id",
    "txn id",
    "txn",
    "भुगतान कर दिया",
    "पेमेंट कर दिया",
    "पेमेंट हो गया",
    "पैसे भेज दिए",
    "पैसे भेज दिये",
    "पैसा भेज दिया",
    "चेक दे दिया",
)
# A payment word anywhere plus a completed give/send verb: "cheque salesman ko de diya".
_PAYMENT_NOUNS = _words("payment paisa paise cheque chek upi neft rtgs imps पैसे पैसा चेक पेमेंट")
_PAID_VERBS = _phrases(
    "de diya",
    "de diye",
    "de di",
    "bhej diya",
    "bhej diye",
    "kar diya",
    "kar diye",
    "daal diya",
    "dal diya",
    "jama kar",
    "दे दिया",
    "दे दिए",
    "भेज दिया",
    "कर दिया",
    "जमा कर",
)
_PAYMENT_WEAK = _phrases(
    "upi",
    "gpay",
    "google pay",
    "phonepe",
    "phone pe",
    "paytm",
    "neft",
    "rtgs",
    "imps",
    "यूपीआई",
)
_PRICE_ASK = _phrases(
    "lagao",
    "laga do",
    "lagado",
    "lagana",
    "laga dena",
    "lagaiye",
    "rate kam",
    "kam rate",
    "thoda kam",
    "kuch kam",
    "kam karo",
    "kam kar do",
    "kam kardo",
    "kam kijiye",
    "kam ho jayega",
    "kam hoga",
    "best rate",
    "best price",
    "last rate",
    "last price",
    "final rate",
    "final price",
    "final karo",
    "net rate",
    "sasta",
    "saste",
    "discount",
    "chhoot",
    "chhut",
    "purane rate",
    "purana rate",
    "old rate",
    "zyada hai",
    "jyada hai",
    "bahut zyada",
    "bahut jyada",
    "mehenga",
    "mehnga",
    "mahenga",
    "costly",
    "लगाओ",
    "लगा दो",
    "रेट कम",
    "कम करो",
    "कम कर दो",
    "सस्ता",
    "डिस्काउंट",
    "महंगा",
    "ज्यादा है",
    "छूट",
)
_PERCENT_ASK = _words("extra discount off chhoot chhut cd kam scheme")
_CHANGE = _phrases(
    "change",
    "badal",
    "badlo",
    "badal do",
    "hata do",
    "hatao",
    "hata dena",
    "remove",
    "nikal do",
    "ki jagah",
    "ke jagah",
    "ke badle",
    "instead",
    "add kar",
    "add karo",
    "jod do",
    "jodo",
    "aur bhi",
    "update",
    "edit",
    "badha do",
    "badhao",
    "बदल",
    "हटा",
    "की जगह",
    "के बदले",
    "और भी",
    "जोड़ दो",
)
_ADD_ON_STARTS = _words("aur plus and also और")
_ENQUIRY_STRONG = _phrases(
    "rate kya",
    "kya rate",
    "rate batao",
    "rate bata",
    "rate bhejo",
    "price kya",
    "kya price",
    "bhav kya",
    "kya bhav",
    "kitne ka",
    "kitne ki",
    "kitne me",
    "kitna hai",
    "kitna lagega",
    "kitna padega",
    "kya hai",
    "hai kya",
    "milega kya",
    "milegi kya",
    "available hai",
    "available",
    "stock hai",
    "stock me",
    "stock mein",
    "kab tak",
    "kab aayega",
    "kab aaega",
    "kab milega",
    "kab bhejoge",
    "delivery kab",
    "price list",
    "rate list",
    "do you have",
    "how much",
    "what is the",
    "is there",
    "mila kya",
    "mil gaya kya",
    "रेट क्या",
    "क्या रेट",
    "कितने का",
    "कितना है",
    "है क्या",
    "मिलेगा क्या",
    "कब तक",
    "कब आएगा",
    "स्टॉक",
)
_ENQUIRY_WEAK = _words("kya kitna kitne kab kaise क्या कितना कितने कब")
_ORDER_CUES = _phrases(
    "bhej do",
    "bhejo",
    "bhejna",
    "bhejdo",
    "bhej dena",
    "bhijwa do",
    "chahiye",
    "chaiye",
    "order",
    "dena",
    "de dena",
    "de do",
    "send",
    "rakh dena",
    "rakh do",
    "daal dena",
    "dal dena",
    "likh lo",
    "note karo",
    "note kar lo",
    "lunga",
    "lenge",
    "need",
    "want",
    "भेज",
    "भेजो",
    "भेज दो",
    "भेज देना",
    "चाहिए",
    "ऑर्डर",
    "देना",
    "दे दो",
    "लिख लो",
)
REPEAT_PHRASES = _phrases(
    "pichhli baar",
    "pichli baar",
    "pichhle baar",
    "pichle baar",
    "pichhla order",
    "pichla order",
    "pichhle order",
    "last time",
    "last order",
    "same as last",
    "same order",
    "repeat order",
    "wahi order",
    "पिछली बार",
    "पिछला ऑर्डर",
    "पिछले बार",
)
_CONFIRM_CORE = _words(
    "haan han haa ha haanji hanji ji jee ok okay okk okey k kk theek thik sahi done yes yeah yup "
    "yep confirm confirmed chalega chalo accha acha achha bilkul pakka right correct perfect "
    "fine sure हाँ हां हा जी ठीक सही ओके बिल्कुल पक्का चलेगा अच्छा"
)
_CONFIRM_EXTRA = _words(
    "hai h he bhej bhejo do dena de kar karo kardo bhaiya bhai sir please pls hmm hm ye yeh "
    "order sab ko hi है भेज भेजो दो देना कर भैया भाई"
)
_GREETING_CORE = _words(
    "hi hii hiii hello helo hey namaste namaskar namskar pranam ram radhe salaam salam assalam "
    "adaab gm morning evening jai नमस्ते नमस्कार प्रणाम राम राधे जय"
)
_GREETING_EXTRA = _words(
    "bhaiya bhai ji sir kaise ho kaisa hai aap sab theek good alaikum walekum kya haal hal chal "
    "dost yaar shri siya sat sri akal bhaisahab भैया भाई जी कैसे हो आप सब ठीक हाल श्री सिया"
)
_CONFIRM_EMOJI = frozenset("👍✅👌✔☑🆗")
_GREETING_EMOJI = frozenset("🙏👋")
_EMOJI_NOISE_RE = re.compile("[\\s️‍\U0001f3fb-\U0001f3ff]+")

_COUNT_KINDS = frozenset(
    {MentionKind.COUNT, MentionKind.MULTIPLIER, MentionKind.AMBIGUOUS, MentionKind.MEASURE}
)
_PRODUCT_PRICE_KINDS = frozenset({MentionKind.PRICE_POINT, MentionKind.WALA, MentionKind.SPEND})


def key_line(parsed: Scan) -> str:
    """Folded word keys as " key1 key2 ... ", for phrase lookups."""
    return " " + " ".join(token.key for token in parsed.tokens if token.is_word) + " "


def _has_any(line: str, phrases: tuple[str, ...]) -> bool:
    return any(phrase in line for phrase in phrases)


def _only(words: list[str], core: frozenset[str], extra: frozenset[str]) -> bool:
    return bool(words) and any(w in core for w in words) and all(w in core | extra for w in words)


def _emoji_intent(text: str) -> Intent | None:
    chars = set(_EMOJI_NOISE_RE.sub("", text))
    if chars and chars <= _CONFIRM_EMOJI:
        return Intent.CONFIRM
    if chars and chars <= _GREETING_EMOJI:
        return Intent.GREETING
    return None


def _percent_ask(mentions: list[Mention], words: list[str]) -> bool:
    return any(m.kind is MentionKind.PERCENT for m in mentions) and any(
        w in _PERCENT_ASK for w in words
    )


def detect_intent(text: str) -> Intent:
    """Classify ``text`` with keyword rules (order of checks in the module docstring)."""
    if not text.strip():
        return Intent.OTHER
    emoji = _emoji_intent(text)
    if emoji is not None:
        return emoji
    text = without_document_noise(text)
    parsed = scan(text)
    line = key_line(parsed)
    words = line.split()
    mentions = parsed.mentions
    has_count = any(m.kind in _COUNT_KINDS and not m.descriptor for m in mentions)
    products = has_product(token_roles(parsed))
    cancelled = _has_any(line, _CANCEL) and not _has_any(line, _NOT_CANCEL)
    if cancelled or (_has_any(line, _NOT_WANTED) and not has_count):
        return Intent.CANCEL
    paid = any(w in _PAYMENT_NOUNS for w in words) and _has_any(line, _PAID_VERBS)
    if paid or _has_any(line, _PAYMENT_STRONG):
        return Intent.PAYMENT_CLAIM
    asks = any(m.kind is MentionKind.ASK for m in mentions)
    if asks or _has_any(line, _PRICE_ASK) or _percent_ask(mentions, words):
        return Intent.PRICE_ASK
    add_on = bool(words) and words[0] in _ADD_ON_STARTS and has_count
    if add_on or (_has_any(line, _CHANGE) and (has_count or products)):
        return Intent.CHANGE
    if _has_any(line, _ENQUIRY_STRONG):
        return Intent.ENQUIRY
    if has_count or _has_any(line, REPEAT_PHRASES) or (products and _has_any(line, _ORDER_CUES)):
        return Intent.ORDER
    if _has_any(line, _PAYMENT_WEAK):
        return Intent.PAYMENT_CLAIM
    if _only(words, _CONFIRM_CORE, _CONFIRM_EXTRA):
        return Intent.CONFIRM
    if _only(words, _GREETING_CORE, _GREETING_EXTRA):
        return Intent.GREETING
    if "?" in text or any(w in _ENQUIRY_WEAK for w in words):
        return Intent.ENQUIRY
    if products and any(m.kind in _PRODUCT_PRICE_KINDS for m in mentions):
        return Intent.ORDER
    return Intent.OTHER
