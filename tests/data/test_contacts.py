"""Real demo numbers are overlaid on synthetic shops from a local, git-ignored file."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from thokdesk.data import generate_world
from thokdesk.data.contacts import apply_contact_overrides, load_contact_overrides


@pytest.fixture(scope="module")
def world():
    return generate_world(seed=7)


def _first_two(world) -> tuple[str, str]:
    a, b = world.customers[0].customer_id, world.customers[1].customer_id
    return a, b


def test_missing_file_means_no_overrides(tmp_path: Path) -> None:
    assert load_contact_overrides(tmp_path / "absent.json") == {}


def test_load_strips_plus_sign(tmp_path: Path) -> None:
    path = tmp_path / "contacts.json"
    path.write_text(json.dumps({"C001": "+911234567890"}), encoding="utf-8")
    assert load_contact_overrides(path) == {"C001": "911234567890"}


def test_load_rejects_non_mapping(tmp_path: Path) -> None:
    path = tmp_path / "contacts.json"
    path.write_text("[1, 2]", encoding="utf-8")
    with pytest.raises(ValueError):
        load_contact_overrides(path)


def test_overrides_replace_only_named_shops(world) -> None:
    a, b = _first_two(world)
    updated = apply_contact_overrides(world, {a: "911234567890"})
    assert updated.customer(a).wa_id == "911234567890"
    assert updated.customer(b).wa_id == world.customer(b).wa_id
    assert updated.customer_by_wa_id("911234567890").customer_id == a
    assert world.customer(a).wa_id != "911234567890"  # the original world is untouched


def test_empty_overrides_return_same_world(world) -> None:
    assert apply_contact_overrides(world, {}) is world


@pytest.mark.parametrize(
    "overrides_for",
    [
        lambda a, b: {"NOPE": "911234567890"},  # unknown customer
        lambda a, b: {a: "12ab"},  # malformed number
        lambda a, b: {a: "911234567890", b: "911234567890"},  # same number twice
    ],
)
def test_bad_overrides_raise(world, overrides_for) -> None:
    a, b = _first_two(world)
    with pytest.raises(ValueError):
        apply_contact_overrides(world, overrides_for(a, b))


def test_shop_cannot_use_owner_number(world) -> None:
    a, _ = _first_two(world)
    with pytest.raises(ValueError):
        apply_contact_overrides(world, {a: "911234567890"}, owner_wa_id="+911234567890")
