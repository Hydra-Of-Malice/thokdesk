"""Map real WhatsApp numbers onto synthetic shops for a live demo, without committing them.

The seed world only has fake numbers (``91999990xxxx``). For a live demo on the Meta test number,
the demo phones have to be real. They live in a local JSON file that is git-ignored (by default
``var/demo_contacts.json``, see ``Settings.demo_contacts_path``)::

    {"C001": "9198XXXXXXXX", "C002": "9197XXXXXXXX"}

Keys are ``customer_id`` values from ``data/seed/customers.json``; values are WhatsApp ids
(country code and number, digits only, no ``+``). The owner's number is set separately with
``OWNER_WA_ID``.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from pathlib import Path

from thokdesk.domain import World

_WA_ID_RE = re.compile(r"^\d{8,15}$")


def load_contact_overrides(path: str | Path) -> dict[str, str]:
    """Read ``{customer_id: wa_id}`` from ``path``; a missing file means no overrides."""
    file = Path(path)
    if not file.is_file():
        return {}
    raw = json.loads(file.read_text(encoding="utf-8"))
    if not isinstance(raw, dict) or not all(
        isinstance(k, str) and isinstance(v, str) for k, v in raw.items()
    ):
        raise ValueError(f"{file}: expected a JSON object of customer_id -> wa_id strings")
    return {k: v.strip().lstrip("+") for k, v in raw.items()}


def apply_contact_overrides(
    world: World, overrides: Mapping[str, str], *, owner_wa_id: str = ""
) -> World:
    """Return a copy of ``world`` with the given shops' ``wa_id`` replaced.

    Raises ``ValueError`` for an unknown ``customer_id``, a malformed number, a number used twice,
    or a shop number equal to the owner's (the pipeline routes the owner's number separately).
    """
    if not overrides:
        return world
    known = {c.customer_id for c in world.customers}
    unknown = sorted(set(overrides) - known)
    if unknown:
        raise ValueError(f"demo contacts name unknown customers: {', '.join(unknown)}")
    bad = sorted(cid for cid, wa_id in overrides.items() if not _WA_ID_RE.match(wa_id))
    if bad:
        raise ValueError(f"demo contacts have malformed WhatsApp ids for: {', '.join(bad)}")
    owner = owner_wa_id.strip().lstrip("+")
    if owner and owner in overrides.values():
        raise ValueError("a demo shop uses the owner's WhatsApp number")

    customers = [
        c.model_copy(update={"wa_id": overrides[c.customer_id]})
        if c.customer_id in overrides
        else c
        for c in world.customers
    ]
    numbers = [c.wa_id for c in customers]
    if len(numbers) != len(set(numbers)):
        raise ValueError("demo contacts give two customers the same WhatsApp number")
    return world.model_copy(update={"customers": customers})
