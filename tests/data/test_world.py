"""Tests for the synthetic world generator and its seed files."""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from pathlib import Path

import pytest

from thokdesk.data import (
    alias_conflicts,
    family_id,
    generate_world,
    load_world,
    world_problems,
    write_world,
)
from thokdesk.data.activity import LOW_STOCK_PIECES, OUT_OF_STOCK
from thokdesk.domain import (
    Catalogue,
    CustomerTier,
    SenderTier,
    Sku,
    UnitKind,
    World,
)

SEED_DIR = Path(__file__).resolve().parents[2] / "data" / "seed"
DEVANAGARI = re.compile("[ऀ-ॿ]")
REQUIRED_CATEGORIES = {
    "biscuits",
    "noodles",
    "namkeen_chips",
    "detergent",
    "bath_soap",
    "toothpaste",
    "shampoo_sachets",
    "edible_oil",
    "atta_rice_dal",
    "tea",
    "salt_sugar",
    "cold_drinks_juices",
    "chocolates",
    "agarbatti",
}


@pytest.fixture(scope="module")
def world() -> World:
    return generate_world(7)


def test_generation_is_deterministic(world: World) -> None:
    again = generate_world(7)
    assert again == world
    assert again.model_dump_json() == world.model_dump_json()


def test_seed_changes_random_parts_only(world: World) -> None:
    other = generate_world(8)
    assert other.catalogue == world.catalogue
    assert other.customers == world.customers
    assert other.stock != world.stock


def test_committed_seed_matches_generator(world: World) -> None:
    assert load_world(SEED_DIR) == world


def test_write_then_load_round_trips(world: World, tmp_path: Path) -> None:
    write_world(world, tmp_path)
    assert load_world(tmp_path) == world
    assert "costs" not in (tmp_path / "price_book.json").read_text(encoding="utf-8")


def test_world_validates_against_domain_models(world: World) -> None:
    assert World.model_validate(world.model_dump()) == world
    assert world_problems(world) == []


def test_sizes_and_categories(world: World) -> None:
    assert 140 <= len(world.catalogue.skus) <= 170
    assert {s.category for s in world.catalogue.skus} == REQUIRED_CATEGORIES
    assert len(world.customers) == 30
    assert str(world.today) == "2026-12-07"
    assert len(world.histories) >= 25
    assert len(world.invoices) >= 60


def test_aliases_are_unique_enough(world: World) -> None:
    assert alias_conflicts(world.catalogue) == []


def test_alias_check_catches_collisions() -> None:
    def sku(sku_id: str, aliases: tuple[str, ...]) -> Sku:
        return Sku(
            sku_id=sku_id,
            name=sku_id,
            brand="B",
            category="c",
            pack_size="1",
            mrp_paise=100,
            pieces_per_case=1,
            hsn="1",
            gst_bp=500,
            aliases=aliases,
        )

    bad = Catalogue(skus=[sku("A-X-1", ("parle g", "Surf")), sku("A-X-2", ("Parle  G", "ok one"))])
    problems = alias_conflicts(bad)
    assert any("shared" in p for p in problems)
    assert any("bare category word" in p for p in problems)


def test_every_sku_has_a_devanagari_alias(world: World) -> None:
    missing = [
        s.sku_id for s in world.catalogue.skus if not any(DEVANAGARI.search(a) for a in s.aliases)
    ]
    assert missing == []


def test_no_real_looking_phone_numbers(world: World) -> None:
    assert all(re.fullmatch(r"91999990\d{4}", c.wa_id) for c in world.customers)
    mobile = re.compile(r"(?<!\d)(?:91)?[6-9]\d{9}(?!\d)")
    for path in SEED_DIR.glob("*.json"):
        found = [
            m
            for m in mobile.findall(path.read_text(encoding="utf-8"))
            if not m.startswith("91999990")
        ]
        assert found == [], path.name


def test_near_twins_exist(world: World) -> None:
    families: dict[str, list[Sku]] = defaultdict(list)
    for sku in world.catalogue.skus:
        families[family_id(sku.sku_id)].append(sku)
    assert sum(len(v) >= 2 for v in families.values()) >= 25
    parle = {s.price_point_paise for s in families["BIS-PARLEG"]}
    assert {500, 1000, 2000} <= parle
    kurkure = {s.price_point_paise for s in families["SNK-KURKURE-MASALA"]}
    assert {500, 1000, 2000} <= kurkure
    assert {s.pack_size for s in families["DET-SURFEXCEL-EW"]} == {"500 g", "1 kg"}
    for oil in ("OIL-FORTUNE-SOY", "OIL-FORTUNE-MUSTARD"):
        assert {"1 L", "5 L"} <= {s.pack_size for s in families[oil]}


def test_pack_hierarchy_is_realistic(world: World) -> None:
    for sku in world.catalogue.skus:
        assert sku.pieces_per(UnitKind.CASE) == sku.pieces_per_case
        if sku.pieces_per_inner:
            assert sku.pieces_per_case % sku.pieces_per_inner == 0
        if sku.pieces_per_strip:
            assert sku.pieces_per_case % sku.pieces_per_strip == 0
    sachet = world.catalogue.get("SHP-CLINICPLUS-1")
    assert sachet.pieces_per_strip == 16 and sachet.price_point_paise == 100


def test_gst_rates_follow_gst_2_0(world: World) -> None:
    rates = {s.sku_id: s.gst_bp for s in world.catalogue.skus}
    assert rates["BIS-PARLEG-5"] == 500
    assert rates["SOP-LUX-10"] == 500
    assert rates["DET-SURFEXCEL-EW-1KG"] == 1800
    assert rates["BEV-THUMSUP-750"] == 4000
    assert rates["BEV-FROOTI-10"] == 500
    assert rates["SLT-TATA-SALT-1KG"] == 0
    assert Counter(rates.values())[500] > len(rates) / 2


def test_customer_mix(world: World) -> None:
    tiers = Counter(c.tier for c in world.customers)
    assert tiers[CustomerTier.WHOLESALER] == 2
    assert tiers[CustomerTier.MODERN_TRADE] == 2
    senders = Counter(c.sender_tier for c in world.customers)
    assert senders[SenderTier.UNKNOWN] == 1 and senders[SenderTier.BLOCKED] == 1
    assert [c.customer_id for c in world.customers if c.gst_state_code != "07"] == ["C024"]
    assert len({c.preferred_language for c in world.customers}) == 3
    for customer in world.customers:
        if customer.tier is CustomerTier.MODERN_TRADE:
            assert len(customer.buyer_item_codes) >= 10
        if customer.tier is CustomerTier.WHOLESALER:
            assert customer.price_list_id == "PL-WHOLESALE"


def test_ledger_stories(world: World) -> None:
    outstanding: dict[str, int] = defaultdict(int)
    overdue: dict[str, int] = defaultdict(int)
    for invoice in world.invoices:
        outstanding[invoice.customer_id] += invoice.outstanding_paise
        overdue[invoice.customer_id] = max(
            overdue[invoice.customer_id], invoice.days_overdue(world.today)
        )
    by_id = {c.customer_id: c for c in world.customers}
    for cid in ("C003", "C007", "C013", "C018"):
        assert overdue[cid] >= by_id[cid].credit_days + 25
        assert outstanding[cid] <= by_id[cid].credit_limit_paise
    assert outstanding["C007"] == 3_800_000
    assert outstanding["C010"] > by_id["C010"].credit_limit_paise and overdue["C010"] == 0
    clean = [c for c in by_id if c not in {"C003", "C007", "C010", "C013", "C018", "C029", "C030"}]
    for cid in clean:
        assert overdue[cid] == 0
        assert outstanding[cid] <= by_id[cid].credit_limit_paise // 4


def test_stock_has_low_and_out_items(world: World) -> None:
    stock = {s.sku_id: s for s in world.stock}
    assert all(stock[s].available_pieces == 0 for s in OUT_OF_STOCK)
    assert stock["OIL-FORTUNE-SOY-1L"].available_pieces == 200
    assert all(stock[s].on_hand_pieces == n for s, n in LOW_STOCK_PIECES.items())
    assert stock["BEV-COKE-750"].reserved_pieces > 0


def test_histories_and_learned_aliases(world: World) -> None:
    learned = [h for h in world.histories if h.learned_aliases]
    assert 3 <= len(learned) <= 4
    assert world.history("C001").learned_aliases["pila maggi"] == "NDL-MAGGI-MASALA-70"
    item = world.history("C008").items["OIL-FORTUNE-SOY-1L"]
    assert (item.median_qty_pieces, item.max_qty_pieces) == (10, 20)
    for history in world.histories:
        for item in history.items.values():
            assert 0 < item.median_qty_pieces <= item.max_qty_pieces
            assert item.last_ordered_on < world.today


def test_price_stack_is_realistic(world: World) -> None:
    standard = world.price_book.price_lists[0]
    case_price = {e.sku_id: e.price_paise for e in standard.entries if e.unit is UnitKind.CASE}
    landed = {
        c.sku_id: c.landed_cost_paise for c in world.price_book.costs if c.unit is UnitKind.CASE
    }
    for sku in world.catalogue.skus:
        mrp_value = sku.mrp_paise * sku.pieces_per_case
        retailer_margin = 1 - case_price[sku.sku_id] / mrp_value
        distributor_margin = 1 - landed[sku.sku_id] / case_price[sku.sku_id]
        assert 0.02 <= retailer_margin <= 0.30, sku.sku_id
        assert 0.05 <= distributor_margin <= 0.13, sku.sku_id


def test_research_worked_example_prices(world: World) -> None:
    standard = world.price_book.price_lists[0]
    assert {(e.unit, e.price_paise) for e in standard.entries if e.sku_id == "BIS-MONACO-12"} >= {
        (UnitKind.CASE, 13000)
    }
    slabs = sorted(
        (s.min_qty, s.price_paise) for s in standard.slabs if s.sku_id == "BIS-MONACO-12"
    )
    assert slabs == [(10, 12850), (50, 12750), (100, 12650)]
    cost = next(
        c for c in world.price_book.costs if c.sku_id == "BIS-MONACO-12" and c.unit is UnitKind.CASE
    )
    floor = cost.landed_cost_paise * (10_000 + cost.min_margin_bp) / 10_000
    assert 11600 < floor < 12650 * 0.99
    assert any(o.valid_until and o.valid_until < world.today for o in world.price_book.overrides)
