"""Guest WhatsApp demo: a stranger who texts the join word ("THOK demo") becomes a temporary
synthetic shop and can take one order from message to invoice on their own phone.

A guest is an ordinary ``Customer`` (``SenderTier.KNOWN``) in the area :data:`GUEST_AREA`, created
through :class:`~thokdesk.app.master_data.MasterData`, so every message runs through the normal
pipeline. Two things differ, both in the pipeline: the owner approval card for a guest's order
goes back to the guest (they also play the owner), and a guest may tap Approve or Reject on
their own orders only.

Phone numbers are personal data. The guest's number lives only in the ``master_records`` row of
its customer; audit entries carry ``hash_id(number)``. ``STOP``, or the time limit, removes the
number: the shop record stays, renamed to no number and blocked, so its orders and invoices
still resolve to a shop name.
"""

from __future__ import annotations

import re
import secrets
import threading
from collections import defaultdict, deque
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from thokdesk.domain.customers import Customer
from thokdesk.domain.enums import Language, SenderTier
from thokdesk.pricing import format_inr
from thokdesk.replies import Allowances

if TYPE_CHECKING:
    from thokdesk.app.master_data import MasterData
    from thokdesk.config import Settings

GUEST_AREA = "Demo guests"
GUEST_ACTOR = "guest-demo"
GUEST_KIND = "guest"
"""``master_records`` kind holding ``{"joined_at": iso}`` per guest ``customer_id``."""
_STOP = frozenset({"stop", "stop demo", "रोको", "बंद"})
OWNER_LINE = "You are also the owner in this demo. Approve or reject your own order below."
SAMPLES = (
    "lifebuoy 10 wala 1 peti, maggi masala 70 gram 3 peti",
    "टॉप रामेन 1 पेटी, लाइफबॉय 100 ग्राम 2 पेटी",
    "1 peti fortune tel",
)
"""Sample orders in the welcome. With the seed catalogue and a shop with no history the first
two are read back and the third gets a question (which pack), as the welcome says."""


class GuestsFull(RuntimeError):
    """``guest_max_active`` guests are already registered."""


def _utcnow() -> datetime:
    return datetime.now(tz=UTC)


class GuestDesk:
    """Registers, rate-limits and removes guest demo shops."""

    def __init__(
        self,
        master: MasterData,
        store: Any,
        settings: Settings,
        *,
        now: Callable[[], datetime] = _utcnow,
    ) -> None:
        self.master = master
        self.store = store
        self.settings = settings
        self._now = now
        word = re.escape(settings.guest_join_word.strip().lower())
        self._join = re.compile(rf"(?<![\w]){word}(?![\w])", re.IGNORECASE) if word else None
        self._lock = threading.Lock()
        self._recent: defaultdict[str, deque[datetime]] = defaultdict(deque)
        self._warned: set[str] = set()

    @property
    def enabled(self) -> bool:
        """True when ``GUEST_DEMO`` is on."""
        return self.settings.guest_demo

    def is_join(self, text: str | None) -> bool:
        """True when the guest demo is on and ``text`` holds the join word as a whole word."""
        if not self.enabled or not text or self._join is None:
            return False
        return self._join.search(text) is not None

    @staticmethod
    def is_guest(customer: Customer | None) -> bool:
        """True for a guest demo shop (registered by :meth:`join`)."""
        return customer is not None and customer.area == GUEST_AREA

    @staticmethod
    def is_stop(text: str | None) -> bool:
        """True when the whole message asks to leave the demo."""
        return " ".join((text or "").lower().split()) in _STOP

    def guest_for(self, wa_id: str) -> Customer | None:
        """The active guest shop on ``wa_id``, if there is one."""
        customer = self.master.world.customer_by_wa_id(wa_id)
        if self.is_guest(customer) and customer.sender_tier is SenderTier.KNOWN:
            return customer
        return None

    def join(self, wa_id: str, *, language: Language = Language.ENGLISH) -> Customer:
        """Register ``wa_id`` as a guest shop, or return its existing guest shop.

        Raises ``GuestsFull`` at ``guest_max_active`` and ``MasterDataError`` when the number
        already belongs to a registered shop or the owner.
        """
        with self._lock:
            existing = self.guest_for(wa_id)
            if existing is not None:
                return existing
            if self.active_count() >= self.settings.guest_max_active:
                raise GuestsFull("guest demo is full")
            taken = {c.shop_name for c in self.master.world.customers}
            name = _shop_name()
            while name in taken:
                name = _shop_name()
            customer = self.master.create_customer(
                {
                    "shop_name": name,
                    "wa_id": wa_id,
                    "area": GUEST_AREA,
                    "preferred_language": language,
                    "credit_limit_paise": self.settings.guest_credit_limit_paise,
                    "credit_days": 14,
                },
                actor=GUEST_ACTOR,
            )
            self.store.put_master(
                GUEST_KIND,
                customer.customer_id,
                {"joined_at": self._now().isoformat()},
                audit_event="guest_registered",
                audit_payload={"customer_id": customer.customer_id},
            )
            return customer

    def leave(self, wa_id: str) -> bool:
        """Remove the number of the guest shop on ``wa_id``. True if there was one."""
        with self._lock:
            customer = self.guest_for(wa_id)
            if customer is None:
                return False
            self._retire(customer.customer_id)
            self._recent.pop(wa_id, None)
            return True

    def purge_expired(self) -> int:
        """Remove every guest number older than ``guest_ttl_hours``. Returns how many."""
        limit = self._now() - timedelta(hours=self.settings.guest_ttl_hours)
        removed = 0
        with self._lock:
            for customer_id, data in self.store.master(GUEST_KIND).items():
                joined = datetime.fromisoformat(str(data.get("joined_at")))
                if joined.tzinfo is None:
                    joined = joined.replace(tzinfo=UTC)
                if joined <= limit:
                    self._retire(customer_id)
                    removed += 1
        return removed

    def allow(self, wa_id: str) -> bool:
        """Count one message from ``wa_id``; False once it passes the hourly limit."""
        now = self._now()
        start = now - timedelta(hours=1)
        with self._lock:
            recent = self._recent[wa_id]
            while recent and recent[0] <= start:
                recent.popleft()
            if len(recent) >= self.settings.guest_messages_per_hour:
                return False
            recent.append(now)
            self._warned.discard(wa_id)
            return True

    def first_refusal(self, wa_id: str) -> bool:
        """True the first time ``wa_id`` is refused in a run of refusals (warn once)."""
        with self._lock:
            if wa_id in self._warned:
                return False
            self._warned.add(wa_id)
            return True

    def active_count(self) -> int:
        """Guest shops that still hold a number."""
        return len(self.store.master(GUEST_KIND))

    def _retire(self, customer_id: str) -> None:
        self.master.retire_guest(customer_id, actor=GUEST_ACTOR)
        self.store.delete_master(
            GUEST_KIND,
            customer_id,
            audit_event="guest_removed",
            audit_payload={"customer_id": customer_id},
        )


_WELCOME = {
    Language.ENGLISH: (
        'Welcome to the ThokDesk demo. You are now "{shop}", a kirana shop ordering from a '
        "synthetic Delhi distributor. Nothing here is a real order.\n\n"
        "Send an order the way a shop would:\n"
        "• {s1}\n• {s2}\n• {s3}   (unclear on purpose: watch it ask)\n\n"
        "You can also send a voice note, a photo of a handwritten list, or a PDF order.\n"
        "Your credit limit is {limit}: order more than that to see a hold.\n\n"
        "You also play the owner: after you confirm, the approval card comes to you.\n"
        "Send STOP to remove this number from the demo. It is removed after {ttl} hours anyway."
    ),
    Language.HINGLISH: (
        'ThokDesk demo mein swagat hai. Ab aap "{shop}" hain, ek kirana dukaan jo ek synthetic '
        "Delhi distributor se maal mangati hai. Yahan koi order asli nahi hai.\n\n"
        "Order waise hi bhejiye jaise dukaan bhejti hai:\n"
        "• {s1}\n• {s2}\n• {s3}   (jaan-boojh kar adhoora: dekhiye yeh poochhta hai)\n\n"
        "Voice note, haath se likhi parchi ki photo ya PDF order bhi bhej sakte hain.\n"
        "Aapki credit limit {limit} hai: isse bada order bhejiye aur hold dekhiye.\n\n"
        "Owner bhi aap hi hain: confirm karne ke baad approval card aapko hi aayega.\n"
        "Demo se yeh number hatane ke liye STOP bhejiye. {ttl} ghante baad yeh waise bhi "
        "hat jaata hai."
    ),
    Language.HINDI: (
        'ThokDesk डेमो में स्वागत है। अब आप "{shop}" हैं, एक किराना दुकान जो एक synthetic दिल्ली '
        "डिस्ट्रीब्यूटर से माल मँगाती है। यहाँ कोई ऑर्डर असली नहीं है।\n\n"
        "ऑर्डर वैसे ही भेजिए जैसे दुकान भेजती है:\n"
        "• {s1}\n• {s2}\n• {s3}   (जान-बूझकर अधूरा: देखिए यह पूछता है)\n\n"
        "वॉइस नोट, हाथ से लिखी पर्ची की फ़ोटो या PDF ऑर्डर भी भेज सकते हैं।\n"
        "आपकी क्रेडिट लिमिट {limit} है: इससे बड़ा ऑर्डर भेजिए और होल्ड देखिए।\n\n"
        "मालिक भी आप ही हैं: कन्फ़र्म करने के बाद मंज़ूरी का कार्ड आपको ही आएगा।\n"
        "डेमो से यह नंबर हटाने के लिए STOP भेजिए। {ttl} घंटे बाद यह वैसे भी हट जाता है।"
    ),
}


_EXTRA = {
    "status": {
        Language.ENGLISH: 'Ask "mera order kahan hai" any time to see where your order is.',
        Language.HINGLISH: 'Order kahan hai, jaanne ke liye kabhi bhi "mera order kahan hai" '
        "likhiye.",
        Language.HINDI: 'ऑर्डर कहाँ है, जानने के लिए कभी भी "मेरा ऑर्डर कहाँ है" लिखिए।',
    },
    "repeat": {
        Language.ENGLISH: 'Send "pichhla order dobara bhej do" to repeat your last approved '
        "order, priced again today.",
        Language.HINGLISH: 'Pichhla approved order dobara chahiye to "pichhla order dobara bhej '
        'do" likhiye; aaj ke rate se dobara banega.',
        Language.HINDI: 'पिछला मंज़ूर ऑर्डर दोबारा चाहिए तो "पिछला ऑर्डर दोबारा भेज दो" लिखिए; आज के '
        "रेट से दोबारा बनेगा।",
    },
}


def welcome(
    customer: Customer, settings: Settings, language: Language, *, has_booked: bool = False
) -> tuple[str, Allowances]:
    """The welcome for a new guest and what it may mention (the samples it quotes, its credit
    limit and time limit), so the commitment checker can verify it like any other reply. A
    guest who already has an approved order also hears how to repeat it."""
    limit = settings.guest_credit_limit_paise
    text = _WELCOME.get(language, _WELCOME[Language.ENGLISH]).format(
        shop=customer.shop_name,
        s1=SAMPLES[0],
        s2=SAMPLES[1],
        s3=SAMPLES[2],
        limit=format_inr(limit),
        ttl=settings.guest_ttl_hours,
    )
    extras = ["status", "repeat"] if has_booked else ["status"]
    for key in extras:
        text += "\n" + _EXTRA[key].get(language, _EXTRA[key][Language.ENGLISH])
    allowances = Allowances(
        amounts_paise=frozenset({limit}),
        numbers=frozenset({Decimal(settings.guest_ttl_hours)}),
        phrases=(customer.shop_name, *SAMPLES),
    )
    return text, allowances


def order_links(base_url: str, order_id: str) -> str:
    """Two lines pointing a guest at their approved order's page and its JSON record."""
    base = base_url.rstrip("/")
    return (
        f"See it on the desk: {base}/console/orders/{order_id}\n"
        f"Order record (JSON): {base}/orders/{order_id}.json"
    )


def _shop_name() -> str:
    return f"Guest shop {secrets.randbelow(9000) + 1000}"


__all__ = [
    "GUEST_ACTOR",
    "GUEST_AREA",
    "GUEST_KIND",
    "OWNER_LINE",
    "SAMPLES",
    "GuestDesk",
    "GuestsFull",
    "order_links",
    "welcome",
]
