"""The WhatsApp demo menu: "hi" asks whether the sender is a buyer or a seller.

* **Buyer.** The sender becomes a guest shop (see :mod:`thokdesk.app.guests`), picks one of the
  demo storefronts by number, sees what it stocks with today's case price, and orders by item
  number ("3 x 2") or in their own words. The order then runs through the normal pipeline.
* **Seller.** The sender types the demo seller code (shown in the same message: it is a demo,
  not a secret) and then sees the guest orders waiting for a decision, with Approve and Reject
  buttons. A seller may decide guest demo orders only, never a registered shop's order.

Storefronts are views of the one distributor catalogue, grouped by category, so every order
still goes through the same matching, pricing, rules and gates. Menu state is kept in memory
and written through to the store (``demo_menu_sessions``), so a restart or deploy keeps each
number's place, its seller login and which storefront each order was placed at.
"""

from __future__ import annotations

import logging
import re
import threading
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from thokdesk.domain.enums import UnitKind
from thokdesk.pricing import format_inr
from thokdesk.replies import Allowances

if TYPE_CHECKING:
    from collections.abc import Callable

    from thokdesk.config import Settings
    from thokdesk.domain.catalogue import Sku
    from thokdesk.domain.customers import Customer
    from thokdesk.domain.world import World
    from thokdesk.pricing import PriceEngine

ROLE = "role"
SHOPS = "shops"
SHOP = "shop"
SELLER_CODE = "seller_code"
SELLER = "seller"
BUTTON_PREFIX = "demo:"
ITEMS_PER_SHOP = 8

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Storefront:
    """A demo seller: a name and the catalogue categories it stocks."""

    key: str
    name: str
    blurb: str
    categories: tuple[str, ...]


STOREFRONTS: tuple[Storefront, ...] = (
    Storefront(
        "sharma",
        "Sharma Wholesale Mart",
        "biscuits, namkeen and chocolates",
        ("biscuits", "namkeen_chips", "chocolates"),
    ),
    Storefront(
        "gupta",
        "Gupta Kirana Traders",
        "atta, rice, dal, oil, salt, sugar and tea",
        ("atta_rice_dal", "edible_oil", "salt_sugar", "tea"),
    ),
    Storefront(
        "agarwal",
        "Agarwal Home Care",
        "soap, shampoo, detergent and toothpaste",
        ("bath_soap", "shampoo_sachets", "detergent", "toothpaste"),
    ),
    Storefront(
        "bansal",
        "Bansal Drinks and Noodles",
        "cold drinks, juices and noodles",
        ("cold_drinks_juices", "noodles"),
    ),
    Storefront("mittal", "Mittal Pooja Store", "agarbatti", ("agarbatti",)),
)


@dataclass(frozen=True)
class ShopItem:
    """One numbered line of a storefront's list, priced per case for a given shop."""

    number: int
    sku_id: str
    name: str
    pieces_per_case: int
    case_price_paise: int


def shop_items(
    front: Storefront,
    world: World,
    engine: PriceEngine,
    customer: Customer,
    *,
    limit: int = ITEMS_PER_SHOP,
) -> list[ShopItem]:
    """The first ``limit`` active items of ``front`` by category order then name, each priced
    for one case by the price engine (never by a model)."""
    order = {category: i for i, category in enumerate(front.categories)}
    skus: list[Sku] = sorted(
        (s for s in world.catalogue.skus if s.active and s.category in order),
        key=lambda s: (order[s.category], s.name),
    )
    items: list[ShopItem] = []
    for sku in skus:
        try:
            quote = engine.quote_line(customer, sku.sku_id, UnitKind.CASE, 1)
        except Exception:  # an item without a price for this shop is left out
            continue
        items.append(
            ShopItem(
                len(items) + 1, sku.sku_id, sku.name, sku.pieces_per_case, quote.unit_price_paise
            )
        )
        if len(items) >= limit:
            break
    return items


@dataclass
class Session:
    """Where one WhatsApp number is in the demo menu."""

    mode: str = ROLE
    shop: int | None = None
    seller_until: datetime | None = None
    orders_shop: dict[str, str] = field(default_factory=dict)  # order id -> storefront name


def _dump(session: Session) -> dict[str, Any]:
    return {
        "mode": session.mode,
        "shop": session.shop,
        "seller_until": session.seller_until.isoformat() if session.seller_until else None,
        "orders_shop": dict(session.orders_shop),
    }


def _load(data: dict[str, Any]) -> Session:
    until = data.get("seller_until")
    return Session(
        mode=str(data.get("mode") or ROLE),
        shop=data.get("shop"),
        seller_until=datetime.fromisoformat(until) if until else None,
        orders_shop={str(k): str(v) for k, v in (data.get("orders_shop") or {}).items()},
    )


class DemoMenu:
    """Menu state per WhatsApp number (in memory, written through to ``store`` when given),
    and the texts the menu sends."""

    def __init__(
        self,
        settings: Settings,
        *,
        now: Callable[[], datetime] | None = None,
        store: Any = None,
    ) -> None:
        self.settings = settings
        self._now = now or (lambda: datetime.now(tz=UTC))
        self._lock = threading.Lock()
        self._store = store
        self._sessions: dict[str, Session] = {}
        if store is not None:
            try:
                self._sessions = {w: _load(d) for w, d in store.menu_sessions().items()}
            except Exception:  # a broken row must not stop the desk; the menu starts fresh
                log.exception("could not load demo menu sessions")

    def _save(self, wa_id: str) -> None:
        """Write one number's session through to the store (call with the lock held)."""
        if self._store is None:
            return
        session = self._sessions.get(wa_id)
        try:
            if session is None:
                self._store.delete_menu_session(wa_id)
            else:
                self._store.put_menu_session(wa_id, _dump(session))
        except Exception:  # the in-memory state still serves this process
            log.exception("could not save the demo menu session")

    # ------------------------------------------------------------------ state

    def has(self, wa_id: str) -> bool:
        with self._lock:
            return wa_id in self._sessions

    def get(self, wa_id: str) -> Session | None:
        with self._lock:
            return self._sessions.get(wa_id)

    def forget(self, wa_id: str) -> None:
        """Drop the number's menu state (it left the demo)."""
        with self._lock:
            self._sessions.pop(wa_id, None)
            self._save(wa_id)

    def start(self, wa_id: str) -> Session:
        """Back to the buyer-or-seller question; a seller login stays valid."""
        with self._lock:
            session = self._sessions.setdefault(wa_id, Session())
            session.mode, session.shop = ROLE, None
            self._save(wa_id)
            return session

    def set_mode(self, wa_id: str, mode: str, *, shop: int | None = None) -> Session:
        with self._lock:
            session = self._sessions.setdefault(wa_id, Session())
            session.mode, session.shop = mode, shop
            self._save(wa_id)
            return session

    def login(self, wa_id: str, code: str) -> bool:
        """True (and the number becomes a seller for ``seller_session_hours``) when ``code`` is
        the demo seller code."""
        if " ".join(code.split()) != self.settings.demo_seller_code:
            return False
        with self._lock:
            session = self._sessions.setdefault(wa_id, Session())
            session.mode = SELLER
            session.seller_until = self._now() + timedelta(hours=self.settings.seller_session_hours)
            self._save(wa_id)
        return True

    def is_seller(self, wa_id: str) -> bool:
        with self._lock:
            session = self._sessions.get(wa_id)
            return bool(session and session.seller_until and session.seller_until > self._now())

    def sellers(self) -> list[str]:
        now = self._now()
        with self._lock:
            return [w for w, s in self._sessions.items() if s.seller_until and s.seller_until > now]

    def note_order(self, wa_id: str, order_id: str) -> str | None:
        """Remember which storefront a buyer's order was for; returns its name."""
        with self._lock:
            session = self._sessions.get(wa_id)
            if session is None or session.shop is None:
                return None
            name = STOREFRONTS[session.shop - 1].name
            session.orders_shop[order_id] = name
            self._save(wa_id)
            return name

    def shop_of(self, order_id: str) -> str | None:
        with self._lock:
            for session in self._sessions.values():
                if order_id in session.orders_shop:
                    return session.orders_shop[order_id]
        return None

    # ------------------------------------------------------------------ parsing

    @staticmethod
    def choice(text: str | None) -> str:
        """Normalised reply: lower case, words only."""
        return " ".join(re.sub(r"[^\w\s]", " ", text or "").lower().split())

    @staticmethod
    def is_exit(text: str | None) -> bool:
        return DemoMenu.choice(text) in {"exit", "menu", "back", "0", "wapas"}

    @staticmethod
    def picks(text: str | None, items: list[ShopItem]) -> str | None:
        """Turn item-number lines ("3 x 2", "3*2", "3 2", "3") into an order in words, using
        the item names, or ``None`` when the text is not item numbers."""
        parts = [p for p in re.split(r"[,\n;]+", text or "") if p.strip()]
        if not parts:
            return None
        lines: list[str] = []
        by_number = {i.number: i for i in items}
        for part in parts:
            m = re.fullmatch(
                r"\s*(\d{1,2})\s*(?:[x×*]\s*|\s+)?(\d{1,3})?\s*(?:peti|case|cases)?\s*", part, re.I
            )
            if not m or int(m.group(1)) not in by_number:
                return None
            qty = int(m.group(2) or 1)
            lines.append(f"{by_number[int(m.group(1))].name} {qty} peti")
        return ", ".join(lines)

    # ------------------------------------------------------------------ texts

    def role_prompt(self, *, owner: bool = False) -> tuple[str, Allowances]:
        options = [
            "1. Buyer: pick a shop, see its list and place an order",
            "2. Seller: enter the passcode, then approve or reject the orders that came in "
            f"(demo passcode: {self.settings.demo_seller_code})",
        ]
        if owner:
            options.append("3. Owner: your real order queue, as before")
        text = (
            "Welcome to ThokDesk, a WhatsApp order desk for distributors. This is a demo with "
            "synthetic shops and prices.\n\n"
            "Who are you?\n" + "\n".join(options) + "\n\n"
            "Reply with a number or tap a button. Send EXIT any time to come back here."
        )
        numbers = frozenset(Decimal(i) for i in range(1, len(options) + 1))
        return text, _code_allowances(self.settings.demo_seller_code).merged(
            Allowances(numbers=numbers)
        )

    def shops_text(self) -> tuple[str, Allowances]:
        lines = ["Choose a shop. Reply with its number:"]
        lines += [f"{i}. {f.name}: {f.blurb}" for i, f in enumerate(STOREFRONTS, start=1)]
        lines.append("\nSend EXIT to go back.")
        numbers = frozenset(Decimal(i) for i in range(1, len(STOREFRONTS) + 1))
        return "\n".join(lines), Allowances(numbers=numbers)

    def shop_text(self, front: Storefront, items: list[ShopItem]) -> tuple[str, Allowances]:
        lines = [f"{front.name} has:"]
        for item in items:
            lines.append(
                f"{item.number}. {item.name}: {format_inr(item.case_price_paise)} per case "
                f"of {item.pieces_per_case}"
            )
        lines += [
            "",
            'Order by item number and cases, for example "1 x 2, 3 x 1", or in your own words, '
            "text or voice note. The desk reads it back with prices first, and nothing moves "
            "until you tap Yes.",
            "Send EXIT to go back.",
        ]
        numbers = {Decimal(i.number) for i in items} | {Decimal(i.pieces_per_case) for i in items}
        numbers |= {Decimal(1), Decimal(2), Decimal(3)}
        return "\n".join(lines), Allowances(
            amounts_paise=frozenset(i.case_price_paise for i in items),
            numbers=frozenset(numbers),
            sku_ids=frozenset(i.sku_id for i in items),
        )

    def code_prompt(self) -> tuple[str, Allowances]:
        code = self.settings.demo_seller_code
        text = (
            "Seller login. Type the seller passcode to see the orders.\n"
            f"Demo passcode: {code}\n\n"
            "Send EXIT to go back."
        )
        return text, _code_allowances(code)

    def wrong_code(self) -> tuple[str, Allowances]:
        code = self.settings.demo_seller_code
        return (
            f"That passcode is not right. The demo passcode is {code}. Send EXIT to go back.",
            _code_allowances(code),
        )

    def seller_summary(self, rows: list[tuple[str, str, int, bool]]) -> tuple[str, Allowances]:
        """``rows`` are (order id, shop label, subtotal paise, on hold) for waiting orders."""
        hours = self.settings.seller_session_hours
        if not rows:
            text = (
                "You are in as the seller. No demo order is waiting right now. When a buyer "
                "confirms an order, its card comes here with Approve and Reject.\n"
                "Send EXIT for the menu."
            )
            return text, Allowances()
        lines = [f"You are in as the seller for {hours} hours. Orders waiting for you:"]
        for order_id, label, paise, held in rows:
            state = "on credit hold" if held else "to approve"
            lines.append(f"• {order_id}: {label}, {format_inr(paise)} ({state})")
        lines.append("Each card is below. Tap Approve or Reject; the buyer hears back on WhatsApp.")
        lines.append("Send EXIT for the menu.")
        return "\n".join(lines), Allowances(
            amounts_paise=frozenset(r[2] for r in rows),
            numbers=frozenset({Decimal(hours)}),
            phrases=tuple(r[0] for r in rows) + tuple(r[1] for r in rows),
        )


def _code_allowances(code: str) -> Allowances:
    """The demo seller code may appear as a phrase and, when it is all digits, as a number."""
    numbers = frozenset({Decimal(code)}) if code.isdigit() else frozenset()
    return Allowances(phrases=(code,), numbers=numbers)


__all__ = [
    "BUTTON_PREFIX",
    "ROLE",
    "SELLER",
    "SELLER_CODE",
    "SHOP",
    "SHOPS",
    "STOREFRONTS",
    "DemoMenu",
    "Session",
    "ShopItem",
    "Storefront",
    "shop_items",
]
