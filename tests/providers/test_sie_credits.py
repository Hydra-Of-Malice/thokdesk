"""SIE credits: read from response request blocks and tallied per metered call."""

from __future__ import annotations

from typing import Any

from thokdesk.app.metering import ACTIVE, CallLog, Metered
from thokdesk.providers import credits
from thokdesk.providers.sie_client import SieClient


def _response(request_id: str, charged: str) -> dict[str, Any]:
    return {"request": {"id": request_id, "credits_debited_decimal": charged}}


def test_credits_in_reads_request_then_usage() -> None:
    assert credits.credits_in(_response("r1", "2.000000")) == 2.0
    assert credits.credits_in({"usage": {"credits_charged_decimal": "1.5"}}) == 1.5
    assert credits.credits_in({"text": "no billing block"}) == 0.0
    assert credits.credits_in(None) == 0.0


def test_credits_in_counts_a_batched_request_once() -> None:
    batch = [_response("same", "1"), _response("same", "1"), _response("other", "3")]
    assert credits.credits_in(batch) == 4.0


def test_record_outside_a_tally_is_ignored() -> None:
    credits.record(5.0)  # no tally open: nothing to add to, nothing raised


def test_nested_tallies_roll_up() -> None:
    with credits.tally() as outer:
        credits.record(1.0)
        with credits.tally() as inner:
            credits.record(2.0)
            credits.record(3.0)
        assert sum(inner) == 5.0
    assert sum(outer) == 6.0


class _FakeSdk:
    def extract(self, model: str, items: list[dict[str, Any]], **_: Any) -> list[Any]:
        return [_response("x1", "2.000000") for _ in items]


class _Classifier:
    name = "sie:test"

    def __init__(self, client: SieClient) -> None:
        self._client = client

    def classify(self, text: str, labels: list[str]) -> dict[str, float]:
        self._client.extract("m", [{"text": text}], labels=labels)
        return {}


def test_metered_call_records_the_credits_sie_charged() -> None:
    client = SieClient(api_key="k", sdk=_FakeSdk())
    metered = Metered("intent_classifier", _Classifier(client))
    log = CallLog()
    token = ACTIVE.set(log)
    try:
        metered.classify("haan theek hai", ["a"])
    finally:
        ACTIVE.reset(token)
    assert [call.credits for call in log.calls] == [2.0]
    assert log.calls[0].as_dict()["credits"] == 2.0
