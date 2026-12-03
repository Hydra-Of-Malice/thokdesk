"""The label oracle reproduces the contract's worked examples and refuses borderline cases."""

from __future__ import annotations

import pytest

from thokdesk.data import generate_world
from thokdesk.domain import OrderAction, PriceBand, UnitKind, World
from thokdesk.eval.datasets import GoldLine
from thokdesk.eval.sets import oracle

MONACO = "BIS-MONACO-12"
CASE = UnitKind.CASE


@pytest.fixture(scope="module")
def world() -> World:
    return generate_world(7)


def test_monaco_reference_follows_slabs_and_override(world: World) -> None:
    shop, override_shop = world.customer("C011"), world.customer("C012")
    assert oracle.reference_price(world, shop, MONACO, CASE, 7) == 13000
    assert oracle.reference_price(world, shop, MONACO, CASE, 10) == 12850
    assert oracle.reference_price(world, shop, MONACO, CASE, 50) == 12750
    assert oracle.reference_price(world, shop, MONACO, CASE, 100) == 12650
    assert oracle.reference_price(world, override_shop, MONACO, CASE, 6) == 12850
    assert oracle.floor_paise(world, MONACO, CASE) == pytest.approx(12444)
    assert oracle.mrp_cap(world, MONACO, CASE) == 14400


@pytest.mark.parametrize(
    ("qty", "asked", "band"),
    [
        (100, 12650, PriceBand.AUTO),
        (100, 12600, PriceBand.AGENT),
        (100, 12500, PriceBand.OWNER),
        (100, 12480, PriceBand.OWNER),
        (100, 11600, PriceBand.REJECT),
        (20, 15000, PriceBand.REJECT),
    ],
)
def test_monaco_bands(world: World, qty: int, asked: int, band: PriceBand) -> None:
    shop = world.customer("C011")
    assert oracle.expected_band(world, shop, MONACO, CASE, qty, asked) is band


def test_borderline_and_below_moq_asks_are_not_labelled(world: World) -> None:
    shop = world.customer("C011")
    assert oracle.expected_band(world, shop, MONACO, CASE, 100, 12446) is None  # near floor
    assert oracle.expected_band(world, shop, MONACO, CASE, 100, 12524) is None  # near agent edge
    assert oracle.below_moq(world, MONACO, CASE, 3)
    assert oracle.expected_band(world, shop, MONACO, CASE, 3, 12800) is None


def test_expired_override_is_ignored(world: World) -> None:
    shop = world.customer("C008")
    expired = next(o for o in world.price_book.overrides if o.customer_id == "C008")
    assert expired.valid_until < world.today
    reference = oracle.reference_price(world, shop, expired.sku_id, CASE, 5)
    assert reference != expired.price_paise


def test_actions_follow_contract_precedence(world: World) -> None:
    clean, overdue = world.customer("C001"), world.customer("C007")
    lines = [
        GoldLine(sku_id="BIS-PARLEG-5", qty_pieces=288),
        GoldLine(sku_id="SLT-TATA-SALT-1KG", qty_pieces=75),
        GoldLine(sku_id="OIL-FORTUNE-SOY-1L", qty_pieces=10),
    ]
    assert oracle.expected_action(world, clean, lines) is OrderAction.ACCEPT
    assert oracle.expected_action(world, overdue, lines) is OrderAction.HOLD
    asking = [*lines, GoldLine(issue="ambiguous")]
    assert oracle.expected_action(world, clean, asking) is OrderAction.ASK
    assert oracle.expected_action(world, overdue, asking) is OrderAction.HOLD
    short = [*lines, GoldLine(sku_id="CHO-KITKAT-20", qty_pieces=48, issue="stock")]
    assert oracle.available(world, "CHO-KITKAT-20") == 0
    assert oracle.expected_action(world, clean, short) is OrderAction.PART_FILL


def test_small_orders_near_the_mov_are_not_labelled(world: World) -> None:
    clean = world.customer("C001")
    tiny = [GoldLine(sku_id="BIS-PARLEG-5", qty_pieces=144)]
    assert oracle.expected_action(world, clean, tiny) is None


def test_anomalies_ask_and_near_anomalies_are_skipped(world: World) -> None:
    shop = world.customer("C008")
    item = world.history("C008").items["OIL-FORTUNE-SOY-1L"]
    threshold = max(3 * item.max_qty_pieces, 5 * item.median_qty_pieces)
    big = [GoldLine(sku_id="OIL-FORTUNE-SOY-1L", qty_pieces=threshold * 2, issue="anomaly")]
    assert oracle.expected_action(world, shop, big) is OrderAction.ASK
    near = [GoldLine(sku_id="OIL-FORTUNE-SOY-1L", qty_pieces=threshold)]
    assert oracle.expected_action(world, shop, near) is None
