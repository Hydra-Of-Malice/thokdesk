"""Owner-maintained master data on top of the seed world: new shops, shop edits and taught
phrases ("laal wala" means this SKU for this shop).

Changes are stored in the ``master_records`` table (audited there) and published to the running
pipeline as a new ``World`` snapshot (``Pipeline.refresh_policies``), so the next message from
that shop already sees them while a message in flight keeps the snapshot it started with. At
startup :meth:`MasterData.apply_overlay` re-applies every stored record over the seed. All
publishing happens under ``Pipeline.policy_lock``, shared with the owner settings.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any

from thokdesk.domain.customers import Customer, CustomerHistory
from thokdesk.domain.enums import CustomerTier, Language, SenderTier
from thokdesk.domain.world import World
from thokdesk.parsing import normalize

if TYPE_CHECKING:
    from thokdesk.app.pipeline import Pipeline

CUSTOMER = "customer"
ALIAS = "alias"
_ID = re.compile(r"^C(\d+)$")
_WA_ID = re.compile(r"^\d{8,15}$")


class MasterDataError(ValueError):
    """A master-data change that cannot be applied (duplicate, unknown id, bad value)."""


class MasterData:
    """Applies and persists owner edits to customers and shop phrases."""

    def __init__(self, pipeline: Pipeline, store: Any, *, owner_wa_id: str = "") -> None:
        """Publish through ``pipeline``; keep the records in ``store``."""
        self.pipeline = pipeline
        self.store = store
        self.owner_wa_id = owner_wa_id
        self._lock = pipeline.policy_lock

    @property
    def world(self) -> World:
        """The latest published world."""
        return self.pipeline.world

    def _publish(self, **update: Any) -> None:
        self.pipeline.refresh_policies(
            self.world.model_copy(update=update), self.pipeline.rules_policy
        )

    # ----------------------------------------------------------------- startup

    def apply_overlay(self) -> int:
        """Apply every stored record to the world; returns how many were applied."""
        with self._lock:
            return self._apply_overlay()

    def _apply_overlay(self) -> int:
        customers = self.store.master(CUSTOMER)
        for data in customers.values():
            self._put_customer(Customer.model_validate(data))
        aliases = self.store.master(ALIAS)
        for data in aliases.values():
            self._put_alias(data["customer_id"], data["phrase"], data["sku_id"])
        return len(customers) + len(aliases)

    # ----------------------------------------------------------------- customers

    def next_customer_id(self) -> str:
        """``C`` followed by one more than the highest numeric id, zero-padded to three."""
        numbers = [int(m.group(1)) for c in self.world.customers if (m := _ID.match(c.customer_id))]
        return f"C{(max(numbers, default=0) + 1):03d}"

    def create_customer(self, fields: dict[str, Any], *, actor: str) -> Customer:
        """Register a new shop. ``wa_id`` must be unique and digits only (country code first)."""
        with self._lock:
            wa_id = str(fields.get("wa_id", ""))
            from thokdesk.app.guests import GUEST_AREA

            # The owner may try the buyer side of the demo from their own phone.
            self._check_wa_id(wa_id, exclude=None, allow_owner=fields.get("area") == GUEST_AREA)
            price_list_id = fields.get("price_list_id") or self._default_price_list()
            self._check_price_list(price_list_id)
            customer = Customer(
                customer_id=self.next_customer_id(),
                shop_name=fields["shop_name"],
                contact_name=fields.get("contact_name"),
                wa_id=wa_id,
                area=fields["area"],
                tier=CustomerTier(fields.get("tier") or CustomerTier.RETAILER),
                preferred_language=Language(fields.get("preferred_language") or Language.HINGLISH),
                price_list_id=price_list_id,
                credit_limit_paise=int(fields.get("credit_limit_paise") or 0),
                credit_days=int(fields.get("credit_days") or 0),
                sender_tier=SenderTier.KNOWN,
                gst_state_code=fields.get("gst_state_code") or "07",
                gstin=fields.get("gstin") or None,
            )
            self._save_customer(customer, "customer_created", actor, before=None)
            return customer

    def update_customer(self, customer_id: str, changes: dict[str, Any], *, actor: str) -> Customer:
        """Change fields of an existing shop (seeded or created). Unknown fields are refused."""
        allowed = {
            "shop_name",
            "contact_name",
            "wa_id",
            "area",
            "tier",
            "preferred_language",
            "price_list_id",
            "credit_limit_paise",
            "credit_days",
            "sender_tier",
            "gst_state_code",
            "gstin",
        }
        unknown = set(changes) - allowed
        if unknown:
            raise MasterDataError(f"cannot change: {', '.join(sorted(unknown))}")
        with self._lock:
            current = self._customer(customer_id)
            if "wa_id" in changes:
                self._check_wa_id(str(changes["wa_id"]), exclude=customer_id)
            if "price_list_id" in changes:
                self._check_price_list(changes["price_list_id"])
            updated = Customer.model_validate({**current.model_dump(), **changes})
            if updated == current:
                return current
            self._save_customer(updated, "customer_updated", actor, before=current)
            return updated

    def retire_guest(self, customer_id: str, *, actor: str) -> Customer:
        """Remove a guest demo shop's phone number and block the record.

        Only shops in the guest area qualify; a seeded or owner-created shop is refused. The
        record itself stays, so the guest's orders and invoices still name a shop. The audit
        entry lists the changed fields without their values: the old value is a phone number.
        """
        from thokdesk.app.guests import GUEST_AREA

        with self._lock:
            current = self._customer(customer_id)
            if current.area != GUEST_AREA:
                raise MasterDataError(f"{customer_id} is not a guest demo shop")
            retired = current.model_copy(
                update={"wa_id": f"removed-{customer_id}", "sender_tier": SenderTier.BLOCKED}
            )
            self.store.put_master(
                CUSTOMER,
                customer_id,
                retired.model_dump(mode="json"),
                audit_event="guest_number_removed",
                audit_payload={
                    "customer_id": customer_id,
                    "actor": actor,
                    "changed": ["sender_tier", "wa_id"],
                },
            )
            self._put_customer(retired)
            return retired

    def _save_customer(
        self, customer: Customer, event: str, actor: str, *, before: Customer | None
    ) -> None:
        after = customer.model_dump(mode="json")
        prior = before.model_dump(mode="json") if before is not None else {}
        keys = after.keys() | prior.keys()  # a cleared GSTIN drops out of the dump
        changed = sorted(k for k in keys if prior.get(k) != after.get(k)) if before else None
        self.store.put_master(
            CUSTOMER,
            customer.customer_id,
            customer.model_dump(mode="json"),
            audit_event=event,
            audit_payload={
                "customer_id": customer.customer_id,
                "actor": actor,
                "changed": changed,
                "old": {k: prior.get(k) for k in changed} if changed else None,
                "new": {k: after.get(k) for k in changed} if changed else None,
            },
        )
        self._put_customer(customer)

    def _put_customer(self, customer: Customer) -> None:
        others = [c for c in self.world.customers if c.customer_id != customer.customer_id]
        self._publish(customers=[*others, customer])

    def _customer(self, customer_id: str) -> Customer:
        found = next((c for c in self.world.customers if c.customer_id == customer_id), None)
        if found is None:
            raise MasterDataError(f"no customer {customer_id}")
        return found

    def _check_wa_id(self, wa_id: str, *, exclude: str | None, allow_owner: bool = False) -> None:
        if not _WA_ID.match(wa_id):
            raise MasterDataError("wa_id must be 8 to 15 digits, country code first, no '+'")
        clash = next(
            (c for c in self.world.customers if c.wa_id == wa_id and c.customer_id != exclude),
            None,
        )
        if clash is not None:
            raise MasterDataError(f"wa_id already belongs to {clash.customer_id}")
        if self.owner_wa_id and wa_id == self.owner_wa_id and not allow_owner:
            raise MasterDataError("that is the owner's number")

    def _default_price_list(self) -> str:
        lists = self.world.price_book.price_lists
        if not lists:
            raise MasterDataError("no price lists")
        retail = next((p for p in lists if "retail" in p.price_list_id.lower()), None)
        return (retail or lists[0]).price_list_id

    def _check_price_list(self, price_list_id: str) -> None:
        if price_list_id not in {p.price_list_id for p in self.world.price_book.price_lists}:
            raise MasterDataError(f"no price list {price_list_id}")

    # ----------------------------------------------------------------- phrases

    def teach_alias(self, customer_id: str, phrase: str, sku_id: str, *, actor: str) -> str:
        """Teach that ``phrase`` from this shop means ``sku_id``. Returns the stored phrase."""
        with self._lock:
            self._customer(customer_id)
            if sku_id not in self.world.catalogue.by_id():
                raise MasterDataError(f"no SKU {sku_id}")
            key_phrase = normalize(phrase).strip()
            if not key_phrase:
                raise MasterDataError("phrase is empty")
            self.store.put_master(
                ALIAS,
                f"{customer_id}|{key_phrase}",
                {"customer_id": customer_id, "phrase": key_phrase, "sku_id": sku_id},
                audit_event="alias_taught",
                audit_payload={
                    "customer_id": customer_id,
                    "phrase": key_phrase,
                    "sku_id": sku_id,
                    "actor": actor,
                },
            )
            self._put_alias(customer_id, key_phrase, sku_id)
            return key_phrase

    def forget_alias(self, customer_id: str, phrase: str, *, actor: str) -> bool:
        """Remove a taught phrase (seeded phrases can be removed too). False if absent."""
        with self._lock:
            key_phrase = normalize(phrase).strip()
            history = self.world.history(customer_id)
            stored = self.store.delete_master(
                ALIAS,
                f"{customer_id}|{key_phrase}",
                audit_event="alias_forgotten",
                audit_payload={"customer_id": customer_id, "phrase": key_phrase, "actor": actor},
            )
            if key_phrase not in history.learned_aliases and not stored:
                return False
            aliases = {k: v for k, v in history.learned_aliases.items() if k != key_phrase}
            self._put_history(history.model_copy(update={"learned_aliases": aliases}))
            return True

    def _put_alias(self, customer_id: str, phrase: str, sku_id: str) -> None:
        history = self.world.history(customer_id)
        aliases = {**history.learned_aliases, phrase: sku_id}
        self._put_history(history.model_copy(update={"learned_aliases": aliases}))

    def _put_history(self, history: CustomerHistory) -> None:
        others = [h for h in self.world.histories if h.customer_id != history.customer_id]
        self._publish(histories=[*others, history])
