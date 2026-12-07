"""Run labelled conversations through the production pipeline and in-memory SQLite."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path

from thokdesk.app.owner_edit import LineChange, owner_edit
from thokdesk.app.pipeline import Pipeline
from thokdesk.app.runtime import build_runtime
from thokdesk.channels.buttons import verify_button
from thokdesk.config import Settings
from thokdesk.domain import (
    GateResult,
    InboundMessage,
    InputKind,
    MediaRef,
    Order,
    OrderStatus,
    World,
)
from thokdesk.eval.datasets import case_datetime
from thokdesk.eval.scenario_cases import Edit, ExpectedStep, Scenario, Submit, Tap
from thokdesk.providers.base import ProviderSet
from thokdesk.providers.fakes import (
    FakeImageReader,
    FakePdfReader,
    FakeSpeechToText,
    fake_provider_set,
)
from thokdesk.providers.samples import silent_wav, text_pdf


@dataclass
class ScenarioResult:
    """Step-level findings, in conversation order. An empty step list of findings passes."""

    case: Scenario
    findings: list[list[str]] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        """Every labelled step passed."""
        return not any(self.findings)


def _media(submit: Submit, photo_dir: Path) -> tuple[bytes | None, MediaRef | None, ProviderSet]:
    match submit.kind:
        case "voice":
            wav = silent_wav()
            return (
                wav,
                MediaRef(mime_type="audio/wav"),
                fake_provider_set(
                    stt_primary=FakeSpeechToText({wav: submit.text}),
                    stt_crosscheck=FakeSpeechToText({wav: submit.text}),
                ),
            )
        case "image":
            if not submit.photo or Path(submit.photo).name != submit.photo:
                raise ValueError("image scenario requires a local photo fixture name")
            png = (photo_dir / submit.photo).read_bytes()
            return (
                png,
                MediaRef(mime_type="image/png"),
                fake_provider_set(image_reader=FakeImageReader({png: submit.text})),
            )
        case "pdf":
            pdf = text_pdf(submit.text.splitlines())
            fake_text = (
                " ".join(submit.text.splitlines()) if submit.pdf_merged_reading else submit.text
            )
            return (
                pdf,
                MediaRef(mime_type="application/pdf", filename="purchase-order.pdf"),
                (fake_provider_set(pdf_reader=FakePdfReader({pdf: fake_text}))),
            )
        case _:
            return None, None, fake_provider_set()


def _tap(
    pipeline: Pipeline,
    tap: Tap,
    sender: str,
    history: list[list[GateResult]],
    order: Order,
    message_id: str,
) -> list[GateResult]:
    if tap.from_step > len(history):
        raise ValueError("button source must be an earlier step")
    action = tap.button
    if tap.sku_id is not None:
        questions = pipeline.last_decision(order.order_id).get("clarifications", [])
        for q in questions:
            if q["kind"] == "sku" and tap.sku_id in q["option_values"]:
                index = q["option_values"].index(tap.sku_id)
                action = f"clarify.{q['line_no']}.{index}"
                break
    for result in history[tap.from_step - 1]:
        if not result.released or result.message.to != sender:
            continue
        for button in result.message.buttons:
            signed = verify_button(button.id, pipeline.secret)
            if signed is not None and signed.action == action:
                message = InboundMessage(
                    message_id=message_id,
                    channel="webchat",
                    sender_id=sender,
                    kind=InputKind.BUTTON,
                    text=button.title,
                    button_payload=button.id,
                    received_at=pipeline.now(),
                )
                return pipeline.handle(message)
    raise ValueError(f"{tap.role} did not receive button {action} at step {tap.from_step}")


def _score_step(
    pipeline: Pipeline,
    label: ExpectedStep,
    shop: str,
    order: Order,
    previous: Order | None,
    results: list[GateResult],
    *,
    media_ack: bool,
) -> list[str]:
    released = [r.message for r in results if r.released]
    shop_kinds = [m.kind for m in released if m.to == shop]
    owner_card = any(m.kind == "owner_card" and m.to == pipeline.owner_id for m in released)
    lines = [(line.sku_id, line.filled_pieces) for line in order.lines if line.filled_pieces]
    invoices = sum(
        inv.order_id == order.order_id
        for inv in pipeline.store.list_invoices(customer_id=order.customer_id)
    )
    findings = []
    checks = [
        ("order status", label.status, order.status),
        (
            "shop replies",
            ["info", label.shop_reply] if media_ack else [label.shop_reply],
            shop_kinds,
        ),
        ("owner card released", label.owner_card, owner_card),
        ("fulfilled lines (SKU, pieces)", label.lines, lines),
        ("invoices", int(label.status is OrderStatus.APPROVED), invoices),
    ]
    if previous is not None:
        checks.append(
            ("version unchanged", label.version_unchanged, order.version == previous.version)
        )
    if label.choices:
        choice_buttons = set()
        questions = pipeline.last_decision(order.order_id).get("clarifications", [])
        for message in released:
            if message.to != shop or message.kind != "clarification":
                continue
            for button in message.buttons:
                signed = verify_button(button.id, pipeline.secret)
                if signed and signed.is_current(order.order_id, order.version):
                    for question in questions:
                        for i, value in enumerate(question["option_values"]):
                            if signed.action == f"clarify.{question['line_no']}.{i}":
                                choice_buttons.add(value)
        checks.append(("released SKU choices", sorted(label.choices), sorted(choice_buttons)))
    for what, expected, actual in checks:
        if expected != actual:
            findings.append(f"{what}: expected {expected}, got {actual}")
    if label.reason:
        reasons = set(order.reason_codes)
        reasons.update(code for line in order.lines for code in line.reason_codes)
        reasons.update(code for m in released for code in m.reason_codes)
        if label.reason not in reasons:
            findings.append(f"missing reason {label.reason}")
    if findings:
        blocked = [
            f"{r.message.kind} ({', '.join(v.kind for v in r.violations)})"
            for r in results
            if not r.released
        ]
        if blocked:
            findings.append(f"blocked replies: {', '.join(blocked)}")
    return findings


def run_scenario(
    case: Scenario, world: World, *, calibration_dir: Path, photo_dir: Path
) -> ScenarioResult:
    """Replay one scenario and compare each step with its frozen label."""
    first = case.steps[0]
    if not isinstance(first, Submit):
        raise ValueError(f"{case.case_id} must start with an order")
    media, ref, providers = _media(first, photo_dir)
    # Use only explicit settings and defaults. Ignore environment and .env credentials.
    settings = Settings.model_construct(
        thokdesk_provider_mode="fake",
        database_url="sqlite:///:memory:",
        calibration_dir=str(calibration_dir),
        demo_contacts_path="",
    )
    now = case_datetime(world.today)
    runtime = build_runtime(settings, world=world, providers=providers, clock=lambda: now)
    pipeline = runtime.pipeline
    shop = world.customer(case.customer_id).wa_id
    history: list[list[GateResult]] = []
    output = ScenarioResult(case)
    order: Order | None = None
    try:
        for index, step in enumerate(case.steps, 1):
            results: list[GateResult] = []
            findings: list[str] = []
            message_id = f"{case.case_id}-{index}"
            try:
                if isinstance(step, Submit):
                    message = InboundMessage(
                        message_id=message_id,
                        channel="webchat",
                        sender_id=shop,
                        received_at=pipeline.now(),
                        kind=InputKind(step.kind),
                        text=step.text if step.kind == "text" else step.caption,
                        media=ref,
                    )
                    results = pipeline.handle(message, media)
                elif order is None:
                    raise ValueError("the previous steps produced no order")
                elif isinstance(step, Edit):
                    results = owner_edit(
                        pipeline,
                        order.order_id,
                        version=order.version,
                        changes=[LineChange(step.line_no, qty=Decimal(step.qty))],
                        additions=[],
                    ).results
                else:
                    sender = shop if step.role == "shop" else pipeline.owner_id
                    results = _tap(pipeline, step, sender, history, order, message_id)
            except ValueError as exc:
                findings.append(str(exc))
            saved = runtime.store.list_orders()
            if len(saved) != 1:
                findings.append(f"expected one persisted order, got {len(saved)}")
            else:
                findings.extend(
                    _score_step(
                        pipeline,
                        step.expect,
                        shop,
                        saved[0],
                        order,
                        results,
                        media_ack=isinstance(step, Submit) and step.kind != "text",
                    )
                )
                order = saved[0]
            history.append(results)
            output.findings.append(findings)
        if not runtime.store.verify_audit_chain():
            output.findings[-1].append("audit chain failed verification")
    finally:
        runtime.store.close()
    return output


def scenario_report(results: list[ScenarioResult]) -> str:
    """Report step and conversation pass rates, with a reason for every failed step."""
    groups: dict[str, list[ScenarioResult]] = defaultdict(list)
    for result in results:
        groups[result.case.category].append(result)
    rows = [
        "# ThokDesk scenario evaluation (fake providers)",
        "",
        "Each scenario uses the seed world, an isolated SQLite store and the app pipeline.",
        "Media providers return scripted readings. The PDF fallback also reads a real PDF",
        "text layer. A scenario passes when every labelled step passes.",
        "",
        "| Category | Scenarios passed | Steps passed |",
        "|---|---:|---:|",
    ]
    for category, outcomes in [*sorted(groups.items()), ("Total", results)]:
        counts = [
            (sum(r.passed for r in outcomes), len(outcomes)),
            (
                sum(not f for r in outcomes for f in r.findings),
                sum(len(r.findings) for r in outcomes),
            ),
        ]
        rates = " | ".join(f"{k}/{n} ({k / n:.1%})" for k, n in counts)
        rows.append(f"| {category} | {rates} |")
    rows += ["", "## Failures", ""]
    failures = [
        f"- `{result.case.case_id}`, step {index} (`{step.action}`) — " + ". ".join(findings)
        for result in results
        for index, (step, findings) in enumerate(
            zip(result.case.steps, result.findings, strict=True), 1
        )
        if findings
    ]
    rows.extend(failures or ["None."])
    return "\n".join(rows) + "\n"
