"""HTTP routes: webhook handshake and intake, health, dashboard, approvals, kill switch, chat."""

from __future__ import annotations

import base64
from typing import Any

import pytest

from tests.app.support import (
    APP_SECRET,
    OWNER,
    VERIFY_TOKEN,
    WebClient,
    button_for,
    inbound,
    make_settings,
    sign_body,
    webhook_payload,
)
from thokdesk.app.demo import order_text, pick_shop
from thokdesk.app.main import create_app
from thokdesk.app.runtime import Runtime
from thokdesk.app.security import KILL_SWITCH_SUBJECT
from thokdesk.app.views import order_actions
from thokdesk.channels.buttons import sign_button
from thokdesk.domain.enums import OrderStatus
from thokdesk.domain.orders import Order


def record_handled(runtime: Runtime, monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Replace the pipeline with a recorder of handled message ids."""
    handled: list[str] = []

    def handle(
        message: Any, media: bytes | None = None, *, already_claimed: bool = False
    ) -> list[Any]:
        handled.append(message.message_id)
        return []

    monkeypatch.setattr(runtime.pipeline, "handle", handle)
    return handled


def confirmed_order(runtime: Runtime) -> Order:
    """A shop orders and confirms the read-back, so the order waits for the owner."""
    shop = pick_shop(runtime)
    results = runtime.pipeline.handle(inbound(shop.wa_id, order_text(runtime, shop)))
    confirm = button_for(results, shop.wa_id)
    assert confirm is not None, [r.message.text for r in results]
    runtime.pipeline.handle(inbound(shop.wa_id, button=confirm))
    order = runtime.store.list_orders(OrderStatus.AWAITING_OWNER_APPROVAL)[0]
    assert order.customer_id == shop.customer_id
    return order


class TestWebhook:
    def test_handshake_echoes_the_challenge(self, client: WebClient) -> None:
        params = {
            "hub.mode": "subscribe",
            "hub.verify_token": VERIFY_TOKEN,
            "hub.challenge": "1158201444",
        }
        response = client.get("/webhook/whatsapp", params=params)
        assert response.status_code == 200
        assert response.text == "1158201444"

    def test_handshake_with_a_wrong_token_is_refused(self, client: WebClient) -> None:
        params = {"hub.mode": "subscribe", "hub.verify_token": "nope", "hub.challenge": "1"}
        assert client.get("/webhook/whatsapp", params=params).status_code == 403

    def test_bad_signature_is_403(self, client: WebClient) -> None:
        body = webhook_payload("919800000001", "2 peti parle", "wamid.BAD")
        headers = {
            "X-Hub-Signature-256": sign_body(body, "wrong-secret"),
            "Content-Type": "application/json",
        }
        assert client.post("/webhook/whatsapp", content=body, headers=headers).status_code == 403
        assert client.post("/webhook/whatsapp", content=body).status_code == 403

    def test_a_redelivered_message_is_processed_once(
        self, client: WebClient, runtime: Runtime, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        handled = record_handled(runtime, monkeypatch)
        body = webhook_payload("919800000001", "2 peti parle", "wamid.SAME")
        headers = {
            "X-Hub-Signature-256": sign_body(body, APP_SECRET),
            "Content-Type": "application/json",
        }
        for _ in range(3):
            response = client.post("/webhook/whatsapp", content=body, headers=headers)
            assert response.status_code == 200
        assert runtime.worker.wait_idle(5)
        assert handled == ["wamid.SAME"]

    def test_status_updates_are_acknowledged_without_work(
        self, client: WebClient, runtime: Runtime, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        handled = record_handled(runtime, monkeypatch)
        body = (
            b'{"object":"whatsapp_business_account","entry":[{"id":"1","changes":[{"field":'
            b'"messages","value":{"statuses":[{"id":"wamid.X","status":"delivered"}]}}]}]}'
        )
        headers = {"X-Hub-Signature-256": sign_body(body), "Content-Type": "application/json"}
        assert client.post("/webhook/whatsapp", content=body, headers=headers).status_code == 200
        assert runtime.worker.wait_idle(5)
        assert handled == []


class TestHealth:
    def test_health_reports_the_runtime(self, client: WebClient) -> None:
        response = client.get("/health")
        assert response.status_code == 200
        body = response.json()
        assert body["status"] in {"ok", "warming"}
        assert body["mode"] == "fake"
        assert body["kill_switch"] is False

    def test_health_is_503_when_the_runtime_cannot_be_built(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Any
    ) -> None:
        def broken(settings: Any) -> Runtime:
            raise RuntimeError("seed data missing")

        monkeypatch.setattr("thokdesk.app.main.build_runtime", broken)
        app = create_app(make_settings(f"sqlite:///{(tmp_path / 'x.db').as_posix()}"))
        with WebClient(app) as web:
            response = web.get("/health")
        assert response.status_code == 503
        assert "seed data missing" in response.json()["error"]


class TestDashboard:
    def test_dashboard_renders(self, client: WebClient, runtime: Runtime) -> None:
        response = client.get("/owner")
        assert response.status_code == 200
        assert runtime.world.distributor_name in response.text
        assert "Kill switch" in response.text

    def test_queue_detail_json_and_approval(self, client: WebClient, runtime: Runtime) -> None:
        order = confirmed_order(runtime)
        dashboard = client.get("/owner")
        assert order.order_id in dashboard.text
        detail = client.get(f"/owner/orders/{order.order_id}")
        assert detail.status_code == 200
        assert "Audit trail" in detail.text
        as_json = client.get(f"/orders/{order.order_id}.json")
        assert as_json.status_code == 200
        assert as_json.json()["status"] == OrderStatus.AWAITING_OWNER_APPROVAL.value

        approve = next(
            a for a in order_actions(order, runtime.pipeline.secret) if a["route"] == "approve"
        )
        response = client.post(
            f"/owner/orders/{order.order_id}/approve",
            data={"token": approve["token"]},
            follow_redirects=False,
        )
        assert response.status_code == 303
        assert runtime.worker.wait_idle(5)
        assert runtime.store.get_order(order.order_id).status is OrderStatus.APPROVED

    def test_a_forged_or_mismatched_token_is_403(self, client: WebClient, runtime: Runtime) -> None:
        order = confirmed_order(runtime)
        forged = sign_button(order.order_id, order.version, "approve", b"another-secret")
        reject = sign_button(order.order_id, order.version, "reject", runtime.pipeline.secret)
        for token in (forged, reject, "garbage"):
            response = client.post(
                f"/owner/orders/{order.order_id}/approve",
                data={"token": token},
                follow_redirects=False,
            )
            assert response.status_code == 403
        assert runtime.store.get_order(order.order_id).status is OrderStatus.AWAITING_OWNER_APPROVAL

    def test_unknown_order_is_404(self, client: WebClient) -> None:
        assert client.get("/orders/TD-NOSUCH.json").status_code == 404
        assert client.get("/owner/orders/TD-NOSUCH").status_code == 404

    def test_kill_switch_toggle(self, client: WebClient, runtime: Runtime) -> None:
        secret = runtime.pipeline.secret
        on = sign_button(KILL_SWITCH_SUBJECT, 0, "on", secret)
        response = client.post("/owner/kill-switch", data={"token": on}, follow_redirects=False)
        assert response.status_code == 303
        assert runtime.pipeline.kill_switch is True
        assert client.get("/health").json()["kill_switch"] is True
        off = sign_button(KILL_SWITCH_SUBJECT, 0, "off", secret)
        client.post("/owner/kill-switch", data={"token": off})
        assert runtime.pipeline.kill_switch is False
        bad = sign_button("TD-ABCDEF", 0, "on", secret)
        assert client.post("/owner/kill-switch", data={"token": bad}).status_code == 403


class TestAccess:
    def test_an_exposed_server_without_a_token_refuses_the_owner_pages(
        self, runtime: Runtime, tmp_path: Any
    ) -> None:
        live = make_settings(
            f"sqlite:///{(tmp_path / 'y.db').as_posix()}", thokdesk_provider_mode="live"
        )
        with WebClient(create_app(live, runtime=runtime)) as web:
            assert web.get("/owner").status_code == 503
            assert web.get("/chat").status_code == 503
            assert web.get("/health").status_code == 200

    def test_basic_auth_with_the_dashboard_token(self, runtime: Runtime, tmp_path: Any) -> None:
        guarded = make_settings(
            f"sqlite:///{(tmp_path / 'z.db').as_posix()}", owner_dashboard_token="s3cret-pass"
        )
        with WebClient(create_app(guarded, runtime=runtime)) as web:
            assert web.get("/owner").status_code == 401
            good = base64.b64encode(b"owner:s3cret-pass").decode()
            bad = base64.b64encode(b"owner:wrong").decode()
            assert web.get("/owner", headers={"Authorization": f"Basic {bad}"}).status_code == 401
            assert web.get("/owner", headers={"Authorization": f"Basic {good}"}).status_code == 200

    def test_owner_login_off_opens_everything_without_a_password(
        self, runtime: Runtime, tmp_path: Any
    ) -> None:
        open_demo = make_settings(
            f"sqlite:///{(tmp_path / 'o.db').as_posix()}",
            thokdesk_provider_mode="live",
            owner_dashboard_token="s3cret-pass",
            owner_login=False,
        )
        with WebClient(create_app(open_demo, runtime=runtime)) as web:
            assert web.get("/owner").status_code == 200
            assert web.get("/chat").status_code == 200
            assert web.get("/api/v1/meta").status_code == 200
            assert web.get("/api/v1/meta", headers={"Authorization": "Bearer"}).status_code == 200


class TestWebChat:
    def test_chat_page_is_labelled_as_the_demo_fallback(self, client: WebClient) -> None:
        response = client.get("/chat")
        assert response.status_code == 200
        assert "Demo web chat (fallback for WhatsApp)" in response.text
        assert "Owner (approvals)" in response.text

    def test_a_typed_message_gets_a_reply(self, client: WebClient, runtime: Runtime) -> None:
        shop = pick_shop(runtime)
        response = client.post(f"/chat/{shop.wa_id}", data={"text": order_text(runtime, shop)})
        assert response.status_code == 200
        assert response.json()["accepted"] is True
        assert runtime.worker.wait_idle(10)
        entries = client.get(f"/chat/{shop.wa_id}/messages").json()["entries"]
        assert entries[0]["direction"] == "in"
        assert any(e["direction"] == "out" for e in entries)

    def test_owner_persona_can_ask_for_status(self, client: WebClient, runtime: Runtime) -> None:
        client.post(f"/chat/{OWNER}", data={"text": "status"})
        assert runtime.worker.wait_idle(5)
        entries = client.get(f"/chat/{OWNER}/messages").json()["entries"]
        assert any("Nothing waits for you" in (e["text"] or "") for e in entries)

    def test_empty_and_unsupported_posts_are_refused(self, client: WebClient) -> None:
        assert client.post("/chat/919999900001", data={"text": "  "}).status_code == 422
        files = {"file": ("prices.xlsx", b"PK\x03\x04", "application/vnd.ms-excel")}
        assert client.post("/chat/919999900001", files=files).status_code == 415
