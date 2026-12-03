"""The runtime maps real demo phones from a local file onto the synthetic shops."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.app.support import make_settings
from thokdesk.app.runtime import load_world


def test_without_contacts_file_world_keeps_synthetic_numbers(tmp_path: Path) -> None:
    world = load_world(make_settings(f"sqlite:///{tmp_path / 'a.db'}"))
    assert all(c.wa_id.startswith("91999990") for c in world.customers if c.wa_id.isdigit())


def test_contacts_file_overrides_named_shop(tmp_path: Path) -> None:
    base = load_world(make_settings(f"sqlite:///{tmp_path / 'a.db'}"))
    shop = base.customers[0].customer_id
    contacts = tmp_path / "demo_contacts.json"
    contacts.write_text(json.dumps({shop: "919800000001"}), encoding="utf-8")

    world = load_world(
        make_settings(f"sqlite:///{tmp_path / 'b.db'}", demo_contacts_path=str(contacts))
    )

    assert world.customer(shop).wa_id == "919800000001"
    assert world.customer_by_wa_id("919800000001").customer_id == shop


def test_contacts_file_cannot_reuse_owner_number(tmp_path: Path) -> None:
    base = load_world(make_settings(f"sqlite:///{tmp_path / 'a.db'}"))
    contacts = tmp_path / "demo_contacts.json"
    contacts.write_text(json.dumps({base.customers[0].customer_id: "919800000001"}), "utf-8")
    settings = make_settings(
        f"sqlite:///{tmp_path / 'b.db'}",
        demo_contacts_path=str(contacts),
        owner_wa_id="919800000001",
    )
    with pytest.raises(ValueError):
        load_world(settings)
