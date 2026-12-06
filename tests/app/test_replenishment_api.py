"""Warehouse draft API with the real planner, owner authentication and stock store."""

from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import pytest

from tests.app.support import WebClient
from tests.replenishment.factories import make_order
from thokdesk.app.runtime import Runtime, build_runtime
from thokdesk.domain import LineStatus, OrderStatus, StockLevel
from thokdesk.pricing import format_inr

DRAFTS = "/api/v1/replenishment/drafts"


@pytest.fixture
def terms(runtime: Runtime) -> list[dict]:
    """Orderable demand for one SKU and a second SKU with mismatched pack sizes."""
    sku, held = runtime.world.catalogue.skus[:2]
    today = max(runtime.world.today, runtime.pipeline.now().date())
    for offset in range(35):
        runtime.store.save_order(
            make_order(
                f"sales-{offset}",
                [
                    (
                        sku.sku_id,
                        sku.pieces_per_case * 2,
                        sku.pieces_per_case,
                        LineStatus.PART_FILLED,
                    )
                ],
                status=OrderStatus.APPROVED,
                created=today - timedelta(days=offset),
            )
        )
    runtime.store.seed_stock([StockLevel(sku_id=sku.sku_id, on_hand_pieces=2, reserved_pieces=2)])
    return [
        {
            "sku_id": sku.sku_id,
            "supplier_id": "supplier-1",
            "case_pack": sku.pieces_per_case,
            "lead_time_days": 2,
            "price_per_case_paise": 10000,
            "shelf_life_days": 365,
        },
        {
            "sku_id": held.sku_id,
            "supplier_id": "supplier-1",
            "case_pack": held.pieces_per_case + 1,
            "lead_time_days": 2,
            "price_per_case_paise": 10000,
        },
    ]


def test_create_list_and_get_draft(client: WebClient, terms: list[dict]) -> None:
    response = client.post(
        DRAFTS, json={"terms": terms, "trigger_order_id": "sales-0", "cash_budget_paise": 50000}
    )
    assert response.status_code == 201, response.text
    draft = response.json()
    assert draft["status"] == "awaiting_approval"
    assert draft["lines"][0]["forecast"]["source"] == "orders"
    assert draft["lines"][0]["forecast"]["mean_per_day"] == terms[0]["case_pack"] * 2
    assert draft["lines"][0]["math"]["on_hand_pieces"] == 0
    assert draft["lines"][0]["math"]["backorder_pieces"] == terms[0]["case_pack"]
    assert draft["held_lines"][0]["sku_id"] == terms[0]["sku_id"]
    assert draft["held_lines"][0]["reason_en"] and draft["held_lines"][0]["reason_hi"]
    paise = draft["total_cases"] * terms[0]["price_per_case_paise"]
    assert draft["total"] == {"paise": paise, "display": format_inr(paise)}
    assert client.get(DRAFTS, params={"limit": 1}).json()["items"] == [draft]
    assert client.get(DRAFTS, params={"offset": 1}).json()["items"] == []
    detail = client.get(f"{DRAFTS}/{draft['po_draft_id']}").json()
    event = detail.pop("audit")[0]
    assert event["event"] == "replenishment_created"
    assert detail == draft


def test_approve_receive_and_retry(client: WebClient, runtime: Runtime, terms: list[dict]) -> None:
    draft = client.post(DRAFTS, json={"terms": terms}).json()
    url = f"{DRAFTS}/{draft['po_draft_id']}"
    sku_id = terms[0]["sku_id"]
    before = runtime.store.stock_snapshot()[sku_id]
    assert client.post(f"{url}/receive").status_code == 409
    approved = client.post(f"{url}/approve", json={"note": "Checked"}).json()
    assert approved["status"] == "approved"
    assert (approved["decided_by"], approved["decision_note"]) == ("owner", "Checked")
    assert runtime.store.stock_snapshot()[sku_id] == before
    assert client.post(f"{url}/approve").status_code == 409
    assert client.post(f"{url}/reject").status_code == 409

    next_draft = client.post(DRAFTS, json={"terms": terms}).json()
    assert next_draft["total_cases"] < approved["total_cases"]
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(client.post, f"{url}/receive") for _ in range(2)]
        receipts = [f.result() for f in futures]
    assert all(r.status_code == 200 for r in receipts)
    assert receipts[0].json() == receipts[1].json()
    assert receipts[0].json()["received_at"]
    pieces = approved["lines"][0]["pieces"]
    after = runtime.store.stock_snapshot()[sku_id]
    assert after.on_hand_pieces == before.on_hand_pieces + pieces
    assert after.reserved_pieces == before.reserved_pieces
    events = client.get(url).json()["audit"]
    assert [event["event"] for event in events] == [
        "replenishment_created",
        "replenishment_approved",
        "replenishment_received",
    ]
    assert events[-1]["payload"]["pieces"] == {sku_id: pieces}
    assert runtime.store.verify_audit_chain()
    restarted = build_runtime(runtime.settings, world=runtime.world)
    try:
        assert restarted.store.get_replenishment_draft(draft["po_draft_id"])[1] is not None
        assert restarted.store.stock_snapshot()[sku_id] == after
    finally:
        restarted.store.close()


def test_reject_empty_draft(client: WebClient, terms: list[dict]) -> None:
    draft = client.post(DRAFTS, json={"terms": terms, "cash_budget_paise": 0}).json()
    assert draft["status"] == "draft"
    url = f"{DRAFTS}/{draft['po_draft_id']}"
    assert client.post(f"{url}/approve").status_code == 409
    assert client.post(f"{url}/reject").json()["status"] == "rejected"
    assert client.post(f"{url}/reject").status_code == 409
    assert client.post(f"{url}/receive").status_code == 409
    assert client.get(url).json()["audit"][-1]["event"] == "replenishment_rejected"


def test_validation_and_missing_drafts(client: WebClient, terms: list[dict]) -> None:
    assert client.post(DRAFTS, json={"terms": []}).status_code == 422
    other = terms[1] | {"supplier_id": "other"}
    assert client.post(DRAFTS, json={"terms": [terms[0], other]}).status_code == 422
    assert client.post(DRAFTS, json={"terms": [terms[0]] * 2}).status_code == 422
    assert (
        client.post(DRAFTS, json={"terms": terms, "trigger_order_id": "absent"}).status_code == 404
    )
    assert client.get(f"{DRAFTS}/absent").status_code == 404
    for action in ("approve", "reject", "receive"):
        assert client.post(f"{DRAFTS}/absent/{action}").status_code == 404


def test_requires_owner(client: WebClient, runtime: Runtime) -> None:
    runtime.settings.owner_dashboard_token = "secret"
    assert client.post(DRAFTS, json={}).status_code == 401
    assert client.get(DRAFTS).status_code == 401
    assert client.get(DRAFTS, headers={"Authorization": "Bearer secret"}).status_code == 200
