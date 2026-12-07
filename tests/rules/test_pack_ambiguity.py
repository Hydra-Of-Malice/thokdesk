"""An above-threshold match still needs a choice when its pack is unspecified."""

from tests.rules.factories import (
    CATALOGUE,
    LUX_JASMINE,
    LUX_ROSE,
    PARLE,
    StubQuoter,
    context,
    history,
    line,
    order,
)
from thokdesk.domain import MatchStatus, OrderAction, ReasonCode, UnitKind
from thokdesk.rules import decide


def test_bare_brand_asks_with_both_choices_even_if_match_confidence_is_high() -> None:
    draft = line(1, "Lux", LUX_ROSE, "2", UnitKind.CASE, candidates=[(LUX_ROSE, 0.95)])
    quoter = StubQuoter()

    decision = decide(order(draft), context(), quoter, CATALOGUE)

    assert decision.action is OrderAction.ASK
    assert ReasonCode.PACK_SIZE_AMBIGUOUS in decision.reason_codes
    assert decision.clarifications[0].kind == "sku"
    assert set(decision.clarifications[0].option_values) == {LUX_ROSE, LUX_JASMINE}
    assert decision.order.lines[0].sku_id is None
    assert quoter.calls == []


def test_written_pack_size_accepts() -> None:
    draft = line(1, "Parle 70 g", PARLE, "2", UnitKind.CASE)
    larger = CATALOGUE.get(PARLE).model_copy(
        update={"sku_id": "PARLEG-140G", "name": "Parle-G 140 g", "pack_size": "140 g"}
    )
    catalogue = CATALOGUE.model_copy(update={"skus": [*CATALOGUE.skus, larger]})
    stock = {PARLE: 10_000, larger.sku_id: 10_000}

    decision = decide(order(draft), context(stock=stock), StubQuoter(), catalogue)

    assert decision.action is OrderAction.ACCEPT
    assert decision.order.lines[0].sku_id == PARLE


def test_written_variant_accepts_when_pack_sizes_match() -> None:
    draft = line(1, "Lux Rose 100 g", LUX_ROSE, "2", UnitKind.CASE)

    decision = decide(order(draft), context(), StubQuoter(), CATALOGUE)

    assert decision.action is OrderAction.ACCEPT
    assert decision.order.lines[0].sku_id == LUX_ROSE


def test_dominant_variant_in_purchase_history_accepts() -> None:
    draft = line(1, "Lux Soap", LUX_ROSE, "2", UnitKind.CASE)
    hist = history({LUX_JASMINE: (12, 144, 144), LUX_ROSE: (1, 72, 72)})

    decision = decide(order(draft), context(hist=hist), StubQuoter(), CATALOGUE)

    assert decision.action is OrderAction.ACCEPT
    assert decision.order.lines[0].sku_id == LUX_JASMINE
    assert ReasonCode.MATCHED_FROM_HISTORY in decision.reason_codes


def test_learned_alias_takes_precedence_over_purchase_counts() -> None:
    draft = line(1, "Lux", LUX_ROSE, "2", UnitKind.CASE)
    hist = history({LUX_ROSE: (12, 144, 144)})
    hist.learned_aliases["lux"] = LUX_JASMINE

    decision = decide(order(draft), context(hist=hist), StubQuoter(), CATALOGUE)

    assert decision.action is OrderAction.ACCEPT
    assert decision.order.lines[0].sku_id == LUX_JASMINE


def test_single_in_stock_variant_accepts() -> None:
    draft = line(1, "Lux Soap", LUX_ROSE, "2", UnitKind.CASE)

    decision = decide(order(draft), context(stock={LUX_ROSE: 10_000}), StubQuoter(), CATALOGUE)

    assert decision.action is OrderAction.ACCEPT
    assert decision.order.lines[0].sku_id == LUX_ROSE


def test_exact_priced_alias_separates_products_with_the_same_price() -> None:
    plain = CATALOGUE.get(PARLE).model_copy(update={"aliases": ("Parle G 5 wala",)})
    gold = plain.model_copy(
        update={
            "sku_id": "PARLEG-GOLD-70G",
            "name": "Parle-G Gold 70 g",
            "aliases": ("Parle G Gold 5 wala",),
        }
    )
    catalogue = CATALOGUE.model_copy(update={"skus": [plain, gold]})
    stock = {plain.sku_id: 1000, gold.sku_id: 1000}
    draft = line(
        1,
        "Parle G 5 wala",
        None,
        "2",
        UnitKind.PIECE,
        status=MatchStatus.AMBIGUOUS,
        candidates=[(plain.sku_id, 0.7), (gold.sku_id, 0.25)],
    )

    decision = decide(order(draft), context(stock=stock), StubQuoter(), catalogue)

    assert decision.action is OrderAction.ACCEPT
    assert decision.order.lines[0].sku_id == plain.sku_id
    assert ReasonCode.MATCHED_PACK_CUE in decision.reason_codes


def test_generic_product_alias_does_not_distinguish_flavours() -> None:
    rose = CATALOGUE.get(LUX_ROSE).model_copy(update={"aliases": ("Lux Soap",)})
    jasmine = CATALOGUE.get(LUX_JASMINE)
    catalogue = CATALOGUE.model_copy(update={"skus": [rose, jasmine]})
    draft = line(1, "Lux Soap", LUX_ROSE, "2", UnitKind.CASE)

    decision = decide(order(draft), context(), StubQuoter(), catalogue)

    assert decision.action is OrderAction.ASK
    assert set(decision.clarifications[0].option_values) == {LUX_ROSE, LUX_JASMINE}


def test_brand_with_one_catalogue_variant_accepts() -> None:
    draft = line(1, "Parle", PARLE, "2", UnitKind.CASE)

    decision = decide(order(draft), context(), StubQuoter(), CATALOGUE)

    assert decision.action is OrderAction.ACCEPT
    assert decision.order.lines[0].sku_id == PARLE
