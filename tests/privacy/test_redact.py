"""Offline tests for ``thokdesk.privacy.redact``: patterns, model spans and JSON walking."""

from __future__ import annotations

import copy

import pytest

from thokdesk.privacy import PII_LABELS, TEXT_KEYS, redact_json, redact_text
from thokdesk.providers.fakes import FailingProvider, FakeEntityFinder


class ScriptedFinder:
    """Returns fixed spans (start, end, label, score) for any text; counts its calls."""

    def __init__(self, spans: list[tuple[int, int, str, float]]) -> None:
        self.spans = spans
        self.calls = 0

    def find(self, text: str, labels: list[str]) -> list[tuple[int, int, str, float]]:
        self.calls += 1
        return list(self.spans)


@pytest.mark.parametrize(
    "number",
    [
        "9812345678",
        "+919812345678",
        "919812345678",
        "09812345678",
        "+91 98123 45678",
        "98123-45678",
        "98 1234 5678",
    ],
)
def test_mobile_formats_are_masked_without_a_model(number: str) -> None:
    masked, labels = redact_text(f"call {number} now", None)
    assert masked == "call [PHONE] now"
    assert labels == ["PHONE"]


def test_twelve_digit_whatsapp_id_is_masked() -> None:
    assert redact_text("wa 910000000000 ok", None)[0] == "wa [PHONE] ok"


def test_numbers_that_are_not_mobiles_are_kept() -> None:
    text = "5812345678 and 98123456789012 and 12345"
    assert redact_text(text, None) == (text, [])


def test_upi_and_email_get_different_labels() -> None:
    masked, labels = redact_text("pay ramesh@okicici or mail ramesh@shop.in", None)
    assert masked == "pay [UPI] or mail [EMAIL]"
    assert labels == ["EMAIL", "UPI"]


def test_phone_inside_upi_id_merges_into_one_mask() -> None:
    assert redact_text("9812345678@ybl", None) == ("[UPI]", ["UPI"])


def test_failing_finder_still_masks_patterns(caplog: pytest.LogCaptureFixture) -> None:
    text = "Ramesh 9812345678"
    with caplog.at_level("WARNING"):
        masked, labels = redact_text(text, FailingProvider())  # type: ignore[arg-type]
    assert masked == "Ramesh [PHONE]"
    assert labels == ["PHONE"]
    assert "PII model unavailable" in caplog.text
    assert "Ramesh" not in caplog.text


def test_model_masks_names_and_places_and_sees_masked_numbers() -> None:
    finder = FakeEntityFinder(
        words={"Ramesh": "person", "Lajpat Nagar Delhi": "city", "ramesh@okicici": "email address"}
    )
    text = "Ramesh ka number 9812345678 hai, UPI ramesh@okicici, Lajpat Nagar Delhi"
    masked, labels = redact_text(text, finder)
    assert masked == "[PERSON] ka number [PHONE] hai, UPI [UPI], [ADDRESS]"
    assert labels == ["ADDRESS", "PERSON", "PHONE", "UPI"]
    assert finder.calls[0]["labels"] == PII_LABELS
    assert "9812345678" not in finder.calls[0]["text"]


def test_label_map_and_threshold() -> None:
    text = "Anil Rao, 12 Main Road, Pune"
    finder = ScriptedFinder(
        [
            (0, 8, "person", 0.9),
            (10, 22, "street address", 0.9),
            (24, 28, "city", 0.49),
            (0, 3, "unknown label", 0.99),
        ]
    )
    masked, labels = redact_text(text, finder)
    assert masked == "[PERSON], [ADDRESS], Pune"
    assert labels == ["ADDRESS", "PERSON"]
    assert redact_text(text, finder, threshold=0.95)[0] == text


def test_invalid_spans_are_ignored() -> None:
    text = "hello"
    finder = ScriptedFinder([(3, 3, "person", 0.9), (4, 99, "person", 0.9), (-1, 2, "person", 0.9)])
    assert redact_text(text, finder) == (text, [])


def test_overlapping_model_spans_merge_into_one_token() -> None:
    finder = ScriptedFinder([(0, 8, "city", 0.9), (6, 12, "street address", 0.9)])
    assert redact_text("Lajpat Nagar", finder)[0] == "[ADDRESS]"


def test_model_span_over_a_pattern_token_is_dropped() -> None:
    finder = ScriptedFinder([(5, 12, "person", 0.9)])
    masked, labels = redact_text("call 9812345678", finder)
    assert masked == "call [PHONE]"
    assert labels == ["PHONE"]


def test_clean_text_is_unchanged_and_model_is_not_called_for_blank() -> None:
    finder = ScriptedFinder([])
    assert redact_text("Maggi 10 peti chahiye", finder) == ("Maggi 10 peti chahiye", [])
    redact_text("   ", finder)
    redact_text("[PHONE]", finder)
    assert finder.calls == 1


def test_redaction_is_idempotent() -> None:
    finder = FakeEntityFinder(words={"Ramesh": "person"})
    once, _ = redact_text("Ramesh 9812345678 ramesh@okicici", finder)
    assert redact_text(once, finder) == (once, [])


def test_redact_json_returns_new_structure_and_leaves_input_alone() -> None:
    original = {"shop": "Ramesh Store", "rows": [{"text": "9812345678"}], "n": 3}
    snapshot = copy.deepcopy(original)
    result = redact_json(original, None)
    assert original == snapshot
    assert result == {"shop": "Ramesh Store", "rows": [{"text": "[PHONE]"}], "n": 3}
    assert result["rows"] is not original["rows"]


def test_redact_json_uses_model_only_under_text_keys() -> None:
    finder = FakeEntityFinder(words={"Ramesh": "person"})
    data = {"shop": "Ramesh General", "note": "Ramesh", "sku": "Ramesh"}
    result = redact_json(data, finder)
    assert result == {"shop": "[PERSON] General", "note": "Ramesh", "sku": "Ramesh"}
    assert [call["text"] for call in finder.calls] == ["Ramesh General"]


def test_redact_json_patterns_apply_to_every_string() -> None:
    result = redact_json({"anything": ["wa 919812345678", {"x": "a@upi"}]}, None)
    assert result == {"anything": ["wa [PHONE]", {"x": "[UPI]"}]}


def test_list_under_a_text_key_is_model_masked() -> None:
    finder = FakeEntityFinder(words={"Ramesh": "person"})
    assert redact_json({"message": ["hi Ramesh", "bye"]}, finder) == {
        "message": ["hi [PERSON]", "bye"]
    }


def test_custom_text_keys() -> None:
    finder = FakeEntityFinder(words={"Ramesh": "person"})
    result = redact_json({"shop": "Ramesh", "memo": "Ramesh"}, finder, text_keys={"memo"})
    assert result == {"shop": "Ramesh", "memo": "[PERSON]"}


def test_ids_amounts_dates_and_scalars_are_unchanged() -> None:
    finder = FakeEntityFinder(words={"Ramesh": "person"})
    data = {
        "order_id": "TD-7K3P",
        "name": "NDL-MAGGI-MASALA-70",
        "shop": "C007",
        "customer_id": "C007",
        "subtotal": 1250000,
        "display": "₹12,500.00",
        "created_at": "2026-12-09T10:30:00+05:30",
        "ok": True,
        "gone": None,
        "ratio": 0.5,
    }
    assert redact_json(data, finder) == data
    assert finder.calls == []


def test_repeated_string_costs_one_model_call() -> None:
    finder = ScriptedFinder([])
    redact_json({"shop": ["Ramesh Store", "Ramesh Store"], "shop_name": "Ramesh Store"}, finder)
    assert finder.calls == 1


def test_model_outage_is_tried_once_per_call_and_patterns_still_apply() -> None:
    failing = FailingProvider()
    data = {"text": ["a 9812345678", "b 9876543210", "c"]}
    result = redact_json(data, failing)  # type: ignore[arg-type]
    assert result == {"text": ["a [PHONE]", "b [PHONE]", "c"]}
    assert len(failing.calls) == 1


def test_text_keys_cover_the_documented_fields() -> None:
    expected = {
        "text",
        "heard",
        "shop_wrote",
        "raw_text",
        "message",
        "body",
        "reply",
        "shop",
        "owner_name",
        "address",
        "contact_name",
        "shop_name",
        "area",
        "explanation",  # the rules engine quotes the shop's words back
        "notes",
    }
    assert expected <= TEXT_KEYS
    assert "name" not in TEXT_KEYS  # bare product names: the model tags brands as people


def test_product_names_get_patterns_but_not_the_model() -> None:
    finder = ScriptedFinder([])
    data = {"usual_items": [{"name": "Zed Black 3 in 1 Agarbatti 20 sticks (₹10 pack)"}]}
    assert redact_json(data, finder) == data
    assert finder.calls == 0
