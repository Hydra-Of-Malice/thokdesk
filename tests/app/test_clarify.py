"""Applying a tapped answer to a rules clarification (``app.clarify``)."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal

import pytest

from thokdesk.app.clarify import apply_choice, find_choice, option_value, reading_key
from thokdesk.domain.catalogue import Catalogue, Sku
from thokdesk.domain.enums import InputKind, Intent, Language, MatchStatus, ReasonCode, UnitKind
from thokdesk.domain.orders import (
    Clarification,
    ExtractionResult,
    MatchResult,
    Order,
    OrderLine,
    OrderLineDraft,
)

R = ReasonCode
NOW = datetime(2026, 12, 3, tzinfo=UTC)


def sku(sku_id: str) -> Sku:
    return Sku(
        sku_id=sku_id,
        name=f"Item {sku_id}",
        brand="Brand",
        category="c",
        pack_size="1",
        mrp_paise=1000,
        pieces_per_case=24,
        pieces_per_inner=6,
        hsn="1",
        gst_bp=500,
    )


CATALOGUE = Catalogue(skus=[sku("A"), sku("B")])


def order(*codes: ReasonCode, line_codes: tuple[ReasonCode, ...] = ()) -> Order:
    draft = OrderLineDraft(raw_text="maggi 50 peti", product_text="maggi")
    line = OrderLine(
        line_no=1,
        draft=draft,
        sku_id="A",
        unit=UnitKind.CASE,
        qty_in_unit=Decimal(50),
        qty_pieces=1200,
        reason_codes=list(line_codes),
        match=MatchResult(status=MatchStatus.MATCHED, sku_id="A", confidence=0.9),
    )
    return Order(
        order_id="TD-ABCDEF",
        customer_id="C001",
        input_kind=InputKind.TEXT,
        language=Language.HINGLISH,
        lines=[line],
        reason_codes=list(codes),
        created_at=NOW,
        updated_at=NOW,
    )


def question(kind: str, values: list[str], line_no: int | None = 1) -> Clarification:
    return Clarification(
        line_no=line_no,
        kind=kind,
        heard_text="maggi 50 peti",
        options=[f"opt {v}" for v in values],
        option_values=values,
    )


class TestFindChoice:
    def test_by_action_line_and_option(self) -> None:
        asks = [
            question("quantity", ["50", "5"]),
            question("duplicate", ["new", "duplicate"], None),
        ]
        assert find_choice("clarify.1.1", None, asks) == (asks[0], 1)
        assert find_choice("clarify.0.1", None, asks) == (asks[1], 1)

    def test_by_unique_title_when_the_action_does_not_fit(self) -> None:
        asks = [question("quantity", ["50", "5"])]
        assert find_choice("clarify.9.9", "opt 5", asks) == (asks[0], 1)
        assert find_choice("clarify.9.9", "nothing", asks) is None

    def test_option_value_falls_back_to_the_label(self) -> None:
        ask = Clarification(kind="other", heard_text="x", options=["Yes"])
        assert option_value(ask, 0) == "Yes"


class TestApplyChoice:
    def test_quantity_is_in_the_line_unit_and_marks_it_confirmed(self) -> None:
        updated = apply_choice(order(), question("quantity", ["50", "5"]), "5", CATALOGUE)
        line = updated.lines[0]
        assert line.qty_in_unit == Decimal(5) and line.unit is UnitKind.CASE
        assert line.qty_pieces is None  # recomputed by rules.resolve_quantities
        assert R.CUSTOMER_CONFIRMED in line.reason_codes

    def test_confirming_the_same_quantity_stops_the_anomaly_loop(self) -> None:
        updated = apply_choice(order(), question("quantity", ["50", "5"]), "50", CATALOGUE)
        assert updated.lines[0].qty_in_unit == Decimal(50)
        assert R.CUSTOMER_CONFIRMED in updated.lines[0].reason_codes

    def test_asr_value_sets_quantity_and_unit_and_drops_the_reading_code(self) -> None:
        start = order(R.ASR_DISAGREEMENT, line_codes=(R.ASR_DISAGREEMENT,))
        updated = apply_choice(start, question("asr", ["1|2|inner"]), "1|2|inner", CATALOGUE)
        line = updated.lines[0]
        assert (line.qty_in_unit, line.unit) == (Decimal(2), UnitKind.INNER)
        assert R.ASR_DISAGREEMENT not in line.reason_codes
        assert R.ASR_DISAGREEMENT not in updated.reason_codes
        assert R.CUSTOMER_CONFIRMED in line.reason_codes

    @pytest.mark.parametrize("value", ["1|2", "x|2|case", "1|-2|case", "1|2|crate", "7|2|case"])
    def test_malformed_asr_values_are_refused(self, value: str) -> None:
        assert apply_choice(order(), question("asr", [value]), value, CATALOGUE) is None

    def test_unit_and_sku_answers(self) -> None:
        unit = apply_choice(order(), question("unit", ["inner"]), "inner", CATALOGUE)
        assert unit.lines[0].unit is UnitKind.INNER
        picked = apply_choice(
            order(line_codes=(R.AMBIGUOUS_MATCH,)), question("sku", ["B"]), "B", CATALOGUE
        )
        line = picked.lines[0]
        assert line.sku_id == "B" and line.match.status is MatchStatus.MATCHED
        assert line.match.confidence == 1.0
        assert R.AMBIGUOUS_MATCH not in line.reason_codes
        assert R.CUSTOMER_CONFIRMED not in line.reason_codes  # the quantity was not confirmed
        assert apply_choice(order(), question("sku", ["Z"]), "Z", CATALOGUE) is None

    def test_new_order_drops_both_duplicate_codes(self) -> None:
        start = order(R.FORWARDED_MESSAGE, R.POSSIBLE_DUPLICATE_ORDER, R.BELOW_MOV)
        ask = question("duplicate", ["new", "duplicate"], None)
        updated = apply_choice(start, ask, "new", CATALOGUE)
        assert updated.reason_codes == [R.BELOW_MOV]
        assert apply_choice(start, ask, "duplicate", CATALOGUE) is None  # caller cancels

    def test_bad_quantity_is_refused(self) -> None:
        for value in ("0", "abc", "NaN", ""):
            assert apply_choice(order(), question("quantity", [value]), value, CATALOGUE) is None


def reading(
    *items: tuple[str, int, UnitKind], codes: tuple[ReasonCode, ...] = ()
) -> ExtractionResult:
    lines = [
        OrderLineDraft(
            raw_text=f"{name} {qty} {unit}", product_text=name, quantity=Decimal(qty), unit=unit
        )
        for name, qty, unit in items
    ]
    return ExtractionResult(
        intent=Intent.ORDER, language=Language.HINGLISH, lines=lines, reason_codes=list(codes)
    )


class TestWholeReadingChoice:
    ASK = question("asr", ["reading:stt_primary", "reading:stt_crosscheck"], None)

    def test_reading_key_only_for_order_level_reading_values(self) -> None:
        assert reading_key(self.ASK, "reading:stt_crosscheck") == "stt_crosscheck"
        assert reading_key(self.ASK, "1|2|case") is None
        assert reading_key(self.ASK, "reading:") is None
        assert reading_key(question("sku", ["reading:x"]), "reading:x") is None

    def test_the_chosen_reading_replaces_every_line(self) -> None:
        start = order(R.ASR_DISAGREEMENT, R.FORWARDED_MESSAGE)
        chosen = reading(
            ("lifebuoy", 1, UnitKind.CASE),
            ("maggi", 2, UnitKind.INNER),
            codes=(R.INJECTION_SUSPECTED,),
        )
        updated = apply_choice(
            start,
            self.ASK,
            "reading:stt_crosscheck",
            CATALOGUE,
            readings={"stt_crosscheck": chosen},
        )
        assert updated is not None
        assert [line.line_no for line in updated.lines] == [1, 2]
        assert [line.draft.product_text for line in updated.lines] == ["lifebuoy", "maggi"]
        assert [(line.qty_in_unit, line.unit) for line in updated.lines] == [
            (Decimal(1), UnitKind.CASE),
            (Decimal(2), UnitKind.INNER),
        ]
        assert all(line.match is None and line.sku_id is None for line in updated.lines)
        assert all(R.CUSTOMER_CONFIRMED not in line.reason_codes for line in updated.lines)
        assert updated.reason_codes == [R.FORWARDED_MESSAGE, R.INJECTION_SUSPECTED]

    def test_a_reading_that_was_not_recorded_or_names_no_product_is_refused(self) -> None:
        start = order(R.ASR_DISAGREEMENT)
        value = "reading:stt_crosscheck"
        assert apply_choice(start, self.ASK, value, CATALOGUE) is None
        assert (
            apply_choice(start, self.ASK, value, CATALOGUE, readings={"other": reading()}) is None
        )
        empty = {"stt_crosscheck": reading(("  ", 1, UnitKind.CASE))}
        assert apply_choice(start, self.ASK, value, CATALOGUE, readings=empty) is None
