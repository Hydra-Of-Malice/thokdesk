"""Order-up-to arithmetic, case rounding, MOQ, cover caps and cash-budget allocation."""

from __future__ import annotations

import pytest

from tests.replenishment.factories import make_sku, make_terms
from thokdesk.replenishment import AbcClass, ReplenishmentPolicy, StockPosition
from thokdesk.replenishment.policy import (
    BudgetItem,
    allocate_budget,
    apply_moq,
    cases_for,
    cover_cap_days,
    cover_days,
    expiry_exposure,
    max_cases_under_cap,
    net_need,
    order_up_to_level,
    z_value,
)


def test_z_values_for_class_service_levels() -> None:
    assert z_value(0.95) == pytest.approx(1.645, abs=1e-3)
    assert z_value(0.90) == pytest.approx(1.282, abs=1e-3)
    assert z_value(0.85) == pytest.approx(1.036, abs=1e-3)


def test_order_up_to_level() -> None:
    # S = 10 x 4 + 1.645 x 2 x sqrt(4) = 40 + 6.58 = 46.58 -> 47
    s = order_up_to_level(10.0, 2.0, 4, 1.645)
    assert s.cycle_stock == pytest.approx(40.0)
    assert s.safety_stock == pytest.approx(6.58)
    assert s.extra_stock == 0.0
    assert s.level == 47


def test_order_up_to_level_with_prebuy_days() -> None:
    s = order_up_to_level(10.0, 2.0, 4, 1.645, extra_days=5)
    assert s.extra_stock == pytest.approx(50.0)
    assert s.level == 97


def test_order_up_to_ignores_float_noise() -> None:
    assert order_up_to_level(0.1, 0.0, 30, 1.0).level == 3  # 0.1 x 30 = 3.0000000000000004


def test_net_need() -> None:
    assert net_need(47, 20) == 27
    assert net_need(47, 60) == 0
    assert net_need(47, -10) == 57  # backorders push the position below zero


@pytest.mark.parametrize(
    ("pieces", "pack", "cases"), [(27, 12, 3), (24, 12, 2), (1, 12, 1), (0, 12, 0)]
)
def test_case_rounding_goes_up(pieces: int, pack: int, cases: int) -> None:
    assert cases_for(pieces, pack) == cases


def test_moq() -> None:
    assert apply_moq(1, 3) == 3
    assert apply_moq(5, 3) == 5
    assert apply_moq(0, 3) == 0


def test_cover_days() -> None:
    assert cover_days(50, 10.0) == pytest.approx(5.0)
    assert cover_days(50, 0.0) is None


def test_max_cases_under_cap() -> None:
    # room = 10 x 21 - 50 = 160 pieces -> 6 cases of 24
    assert max_cases_under_cap(10.0, 21, 50, 24) == 6
    assert max_cases_under_cap(10.0, 21, 500, 24) == 0


def test_shelf_life_cap_for_expiry_prone() -> None:
    policy = ReplenishmentPolicy()
    sku = make_sku("RUSK", "Rusk 200 g", "bakery", 50)
    short = make_terms("RUSK", 50, 10_000, shelf=45)
    exposure = expiry_exposure(sku, short, StockPosition(sku_id="RUSK"), policy)
    assert exposure.prone and exposure.short_shelf_life
    assert cover_cap_days(policy, short, exposure) == (13, True)  # floor(45 x 0.3)


def test_shelf_life_cap_only_when_lower_than_max_cover() -> None:
    policy = ReplenishmentPolicy()
    sku = make_sku("BISC", "Biscuit", "biscuits", 72)
    terms = make_terms("BISC", 72, 10_000, shelf=120)
    exposure = expiry_exposure(sku, terms, StockPosition(sku_id="BISC"), policy)
    assert cover_cap_days(policy, terms, exposure) == (21, False)  # 36 days > 21


def test_expiry_signals() -> None:
    policy = ReplenishmentPolicy(expiry_prone_categories=("dairy",))
    sku = make_sku("SOAP", "Soap", "soap", 48)
    terms = make_terms("SOAP", 48, 10_000, shelf=900)
    clean = expiry_exposure(sku, terms, StockPosition(sku_id="SOAP"), policy)
    assert not clean.prone
    returned = StockPosition(sku_id="SOAP", expiry_returns_90d_pieces=6)
    assert expiry_exposure(sku, terms, returned, policy).prone
    dairy = make_sku("CURD", "Curd", "dairy", 12)
    assert expiry_exposure(dairy, terms, StockPosition(sku_id="CURD"), policy).category


def _item(
    sku_id: str,
    abc: AbcClass,
    core: int,
    *,
    extra: int = 0,
    cover: float | None = 1.0,
    moq: int = 1,
    price: int = 100,
) -> BudgetItem:
    return BudgetItem(sku_id, abc, cover, core, extra, moq, price)


def test_budget_none_funds_everything() -> None:
    items = [_item("a", AbcClass.A, 2, extra=1), _item("c", AbcClass.C, 3)]
    assert allocate_budget(items, None) == {"a": 3, "c": 3}


def test_budget_trims_c_then_b() -> None:
    items = [
        _item("c", AbcClass.C, 1),
        _item("b", AbcClass.B, 1),
        _item("a", AbcClass.A, 2),
    ]
    assert allocate_budget(items, 300) == {"a": 2, "b": 1, "c": 0}
    assert allocate_budget(items, 200) == {"a": 2, "b": 0, "c": 0}


def test_budget_funds_a_prebuy_before_b_and_core_before_prebuy() -> None:
    items = [_item("a", AbcClass.A, 2, extra=1), _item("b", AbcClass.B, 1)]
    assert allocate_budget(items, 300) == {"a": 3, "b": 0}
    assert allocate_budget(items, 150) == {"a": 1, "b": 0}


def test_budget_prefers_lowest_cover_within_class() -> None:
    items = [_item("calm", AbcClass.A, 1, cover=9.0), _item("urgent", AbcClass.A, 1, cover=0.5)]
    assert allocate_budget(items, 100) == {"calm": 0, "urgent": 1}


def test_budget_respects_moq() -> None:
    items = [_item("m", AbcClass.A, 3, moq=3), _item("n", AbcClass.B, 1)]
    # 2 cases of m fit but the MOQ is 3, so m gets nothing and n is funded
    assert allocate_budget(items, 250) == {"m": 0, "n": 1}


def test_budget_never_exceeds_cash() -> None:
    items = [_item(f"s{i}", AbcClass.B, i + 1, price=137 * (i + 1)) for i in range(6)]
    for budget in (0, 500, 1_000, 3_333, 10_000):
        allowed = allocate_budget(items, budget)
        spent = sum(allowed[it.sku_id] * it.price_per_case_paise for it in items)
        assert spent <= budget
