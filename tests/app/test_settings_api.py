"""Policy and credit endpoints exercise validation, live decisions and persistence."""

from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Event

import pytest

from tests.app.support import WebClient, inbound
from thokdesk.app.demo import order_text, pick_shop
from thokdesk.app.runtime import Runtime, build_runtime
from thokdesk.domain.customers import Invoice
from thokdesk.domain.enums import OrderStatus, ReasonCode
from thokdesk.domain.messages import InboundMessage
from thokdesk.domain.world import World
from thokdesk.pricing import format_inr

PRICING = "/api/v1/settings/pricing-policy"
RULES = "/api/v1/settings/rules-policy"


def test_pricing_update_refreshes_engine(client: WebClient, runtime: Runtime) -> None:
    shop = pick_shop(runtime)
    before = client.get(PRICING).json()
    engine = runtime.pipeline.engine
    assert engine.check_mov(shop, 100_000_000) == []
    changes = {
        "agent_band_bp": 200,
        "max_negotiation_rounds": 2,
        "offer_validity_hours": 12,
        "mov_paise_by_tier": {shop.tier.value: 100_000_001},
    }
    result = client.put(PRICING, json=changes)
    assert result.status_code == 200, result.text
    after = result.json()
    assert set(after) == {
        "agent_band_bp",
        "max_negotiation_rounds",
        "offer_validity_hours",
        "mov_by_tier",
    }
    assert after == client.get(PRICING).json()
    assert after["agent_band_bp"] == 200
    assert after["max_negotiation_rounds"] == 2
    assert after["offer_validity_hours"] == 12
    assert after["mov_by_tier"] == before["mov_by_tier"] | {
        shop.tier.value: {"paise": 100_000_001, "display": format_inr(100_000_001)}
    }
    assert runtime.pipeline.engine is not engine
    assert runtime.pipeline.engine.check_mov(shop, 100_000_000) == [ReasonCode.BELOW_MOV]


def test_rules_update_affects_next_order(client: WebClient, runtime: Runtime) -> None:
    shop = pick_shop(runtime)
    world = runtime.world
    invoice = Invoice(
        invoice_id="test-overdue",
        customer_id=shop.customer_id,
        issued_on=world.today - timedelta(days=7),
        due_on=world.today - timedelta(days=1),
        amount_paise=100,
    )
    runtime.store.initialize_ledger([invoice], world.customers, world.catalogue, world.today)
    before = client.get(RULES).json()
    assert before["overdue_grace_days"] == 7
    response = client.put(RULES, json={"overdue_grace_days": 0, "ask_on_forwarded": False})
    assert response.status_code == 200, response.text
    assert client.get(RULES).json() == before | {
        "overdue_grace_days": 0,
        "ask_on_forwarded": False,
    }
    runtime.pipeline.handle(inbound(shop.wa_id, order_text(runtime, shop)))
    order = runtime.store.list_orders(customer_id=shop.customer_id)[0]
    assert order.status is OrderStatus.HELD
    assert ReasonCode.OVERDUE_INVOICE in order.reason_codes


def test_credit_update_affects_next_order(client: WebClient, runtime: Runtime) -> None:
    shop = pick_shop(runtime)
    url = f"/api/v1/customers/{shop.customer_id}"
    response = client.put(f"{url}/credit", json={"credit_limit_paise": 0, "credit_days": 2})
    assert response.status_code == 200, response.text
    assert response.json() == {
        "customer_id": shop.customer_id,
        "credit_limit": {"paise": 0, "display": format_inr(0)},
        "credit_days": 2,
    }
    profile = client.get(url).json()["ledger"]
    assert profile["credit_limit"]["paise"] == 0
    assert profile["credit_days"] == 2
    assert runtime.world.customer(shop.customer_id).credit_limit_paise == 0
    runtime.pipeline.handle(inbound(shop.wa_id, order_text(runtime, shop)))
    order = runtime.store.list_orders(customer_id=shop.customer_id)[0]
    assert order.status is OrderStatus.HELD
    assert ReasonCode.CREDIT_LIMIT_EXCEEDED in order.reason_codes


def test_overrides_are_audited_and_loaded_at_startup(
    client: WebClient, runtime: Runtime, world: World
) -> None:
    shop = pick_shop(runtime)
    pricing = client.put(PRICING, json={"agent_band_bp": 333}).json()
    rules = client.put(RULES, json={"overdue_grace_days": 21}).json()
    credit = {"credit_limit_paise": 123_456, "credit_days": 14}
    assert (
        client.put(f"/api/v1/customers/{shop.customer_id}/credit", json=credit).status_code == 200
    )
    client.put(PRICING, json={"agent_band_bp": 222})
    pricing["agent_band_bp"] = 222
    events = [
        e["payload"] for e in runtime.store.audit_log() if e["event"] == "owner_setting_changed"
    ]
    assert [e["key"] for e in events] == ["pricing_policy", "rules_policy", "pricing_policy"]
    assert events[0]["old"]["agent_band_bp"] == world.price_book.policy.agent_band_bp
    assert events[1]["old"]["overdue_grace_days"] == 7
    assert events[2]["old"]["agent_band_bp"] == 333
    assert events[2]["new"]["agent_band_bp"] == 222
    (credit_event,) = [
        e["payload"] for e in runtime.store.audit_log() if e["event"] == "customer_updated"
    ]
    assert credit_event["customer_id"] == shop.customer_id
    old = {"credit_limit_paise": shop.credit_limit_paise, "credit_days": shop.credit_days}
    changed = sorted(k for k in credit if credit[k] != old[k])
    assert changed
    assert credit_event["changed"] == changed
    assert credit_event["old"] == {k: old[k] for k in changed}
    assert credit_event["new"] == {k: credit[k] for k in changed}
    assert runtime.store.verify_audit_chain()
    seed_policy = world.price_book.policy.model_copy(update={"offer_validity_hours": 36})
    seed_book = world.price_book.model_copy(update={"policy": seed_policy})
    revised_seed = world.model_copy(update={"price_book": seed_book})
    restarted = build_runtime(runtime.settings, world=revised_seed)
    try:
        assert restarted.world.price_book.policy.agent_band_bp == pricing["agent_band_bp"]
        assert restarted.world.price_book.policy.offer_validity_hours == 36
        assert restarted.pipeline.rules_policy.model_dump() == rules
        customer = restarted.world.customer(shop.customer_id)
        assert customer.credit_limit_paise == 123_456
        assert customer.credit_days == 14
        assert restarted.world.invoices == world.invoices
        assert restarted.world.price_book.costs == world.price_book.costs
    finally:
        restarted.store.close()


def test_in_flight_message_keeps_its_policy_snapshot(
    client: WebClient, runtime: Runtime, monkeypatch: pytest.MonkeyPatch
) -> None:
    started, resume = Event(), Event()
    pipeline = runtime.pipeline
    engine = pipeline.engine
    original = pipeline.world.price_book.policy.agent_band_bp
    shop = pick_shop(runtime)

    def paused_route(message: InboundMessage, media: bytes | None) -> list:
        started.set()
        assert resume.wait(timeout=5)
        return [pipeline.world.price_book.policy.agent_band_bp, pipeline.engine]

    monkeypatch.setattr(pipeline, "_route", paused_route)
    with ThreadPoolExecutor(max_workers=1) as pool:
        result = pool.submit(pipeline.handle, inbound(shop.wa_id, "Hi"))
        try:
            assert started.wait(timeout=5)
            assert client.put(PRICING, json={"agent_band_bp": original + 1}).status_code == 200
            assert pipeline.engine is not engine
        finally:
            resume.set()
        assert result.result() == [original, engine]


@pytest.mark.parametrize(
    ("path", "body"),
    [
        (PRICING, {"costs": []}),
        (PRICING, {"agent_band_bp": 10001}),
        (PRICING, {"max_negotiation_rounds": "3"}),
        (PRICING, {"mov_paise_by_tier": {"retailer": -1}}),
        (PRICING, {"mov_paise_by_tier": {"unknown": 2}}),
        (PRICING, {"offer_validity_hours": 0}),
        (RULES, {"overdue_grace_days": -1}),
        (RULES, {"overdue_grace_days": 366}),
        (RULES, {"max_clarification_options": 4}),
        (RULES, {"ask_on_forwarded": 1}),
        ("/api/v1/customers/unknown/credit", {"credit_limit_paise": 10.25, "credit_days": 1}),
        ("/api/v1/customers/unknown/credit", {"credit_limit_paise": 10, "credit_days": -1}),
    ],
)
def test_invalid_settings(client: WebClient, runtime: Runtime, path: str, body: dict) -> None:
    assert client.put(path, json=body).status_code == 422
    assert runtime.store.settings_snapshot() == {}


def test_unknown_customer_and_owner_auth(client: WebClient, runtime: Runtime) -> None:
    path = "/api/v1/customers/unknown/credit"
    assert client.put(path, json={"credit_limit_paise": 0, "credit_days": 0}).status_code == 404
    runtime.settings.owner_dashboard_token = "secret"
    for url in (PRICING, RULES):
        assert client.get(url).status_code == 401
        assert client.put(url, json={}).status_code == 401
        assert client.get(url, headers={"Authorization": "Bearer secret"}).status_code == 200
    assert client.put(path, json={}).status_code == 401
