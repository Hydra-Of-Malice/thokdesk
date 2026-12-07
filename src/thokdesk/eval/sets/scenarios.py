"""Build scripted conversations with independent labels from the synthetic seed."""

from __future__ import annotations

from thokdesk.domain import OrderStatus as S
from thokdesk.domain import ReasonCode as R
from thokdesk.domain import World
from thokdesk.eval.scenario_cases import Category, Edit, ExpectedStep, Scenario, Step, Submit, Tap

# Different shops and familiar or explicitly sized catalogue products.
_ORDERS = (
    ("C006", "NDL-MAGGI-MASALA-70", "Maggi Masala 70 g", "BIS-PARLEG-5", "Parle G 5 wala"),
    ("C019", "BIS-MONACO-12", "Monaco", "DET-SURFEXCEL-EW-500", "Surf Excel 500 g"),
    ("C021", "SOP-DETTOL-ORIGINAL-75", "Dettol Original 75 g", "BIS-OREO-30", "Oreo 120 g"),
    ("C026", "SNK-KURKURE-MASALA-5", "Kurkure Masala 5 wala", "BIS-PARLEG-10", "Parle G 10 wala"),
)
_CHOICES = (
    ("C006", "Maaza", ("BEV-MAAZA-250", "BEV-MAAZA-600")),
    ("C019", "Oreo", ("BIS-OREO-30", "BIS-OREO-10")),
    ("C021", "Lux", ("SOP-LUX-100", "SOP-LUX-10")),
    ("C026", "Dettol Original", ("SOP-DETTOL-ORIGINAL-125", "SOP-DETTOL-ORIGINAL-75")),
)
_HELD = (
    ("C003", R.OVERDUE_INVOICE),
    ("C007", R.OVERDUE_INVOICE),
    ("C010", R.CREDIT_LIMIT_EXCEEDED),
    ("C013", R.OVERDUE_INVOICE),
)


def _readback(lines: list[tuple[str, int]], *, reason: R | None = None) -> ExpectedStep:
    return ExpectedStep(
        status=S.AWAITING_CUSTOMER_CONFIRMATION, shop_reply="readback", lines=lines, reason=reason
    )


def _confirm(source: int, lines: list[tuple[str, int]]) -> Tap:
    return Tap(
        role="shop",
        from_step=source,
        button="confirm",
        expect=ExpectedStep(
            status=S.AWAITING_OWNER_APPROVAL,
            shop_reply="info",
            lines=lines,
            owner_card=True,
            reason=R.CUSTOMER_CONFIRMED,
        ),
    )


def _approve(source: int, lines: list[tuple[str, int]]) -> Tap:
    return Tap(
        role="owner",
        from_step=source,
        button="approve",
        expect=ExpectedStep(
            status=S.APPROVED, shop_reply="confirmation", lines=lines, reason=R.OWNER_APPROVED
        ),
    )


def _complete(after: int, lines: list[tuple[str, int]]) -> list[Tap]:
    return [_confirm(after, lines), _approve(after + 1, lines)]


def _po(world: World, index: int) -> tuple[str, str, list[tuple[str, int]]]:
    customer_id = ("C027", "C028")[index % 2]
    customer = world.customer(customer_id)
    codes = list(customer.buyer_item_codes.items())[index : index + 2]
    text = ["PURCHASE ORDER", "Item Code | Description | Qty | Unit"]
    lines = []
    for code, sku_id in codes:
        sku = world.catalogue.get(sku_id)
        description = sku.name.split(" (")[0]
        text.append(f"{code} | {description} | 1 | CS")
        lines.append((sku_id, sku.pieces_per_case))
    if len(lines) != 2:
        raise ValueError(f"need two seed buyer codes for {customer_id}")
    return customer_id, "\n".join(text), lines


def build_scenarios(world: World) -> list[Scenario]:
    """Return four conversations per category, without calling the app or scorer."""
    scenarios: list[Scenario] = []

    def add(category: Category, i: int, shop: str, *steps: Step) -> None:
        world.customer(shop)
        for step in steps:
            for sku_id in [*(sku for sku, _ in step.expect.lines), *step.expect.choices]:
                world.catalogue.get(sku_id)
        scenarios.append(
            Scenario(
                case_id=f"{category}-{i + 1:02d}",
                category=category,
                customer_id=shop,
                steps=list(steps),
            )
        )

    for i, (shop, sku, name, second, second_name) in enumerate(_ORDERS):
        text = f"2 pcs {name}"
        original = [(sku, 2)]
        edited = [(sku, 4)]
        two_lines = [*original, (second, 3)]
        submit = Submit(kind="text", text=text, expect=_readback(original))
        edit = Edit(line_no=1, qty=4, expect=_readback(edited, reason=R.OWNER_EDITED))

        voice_text = f"bhaiya do piece {name} aur teen piece {second_name} bhejo"
        add(
            "voice",
            i,
            shop,
            Submit(kind="voice", text=voice_text, expect=_readback(two_lines)),
            *_complete(1, two_lines),
        )
        photo_text = f"{text}\n3 pcs {second_name}"
        add(
            "photo",
            i,
            shop,
            Submit(
                kind="image",
                text=photo_text,
                caption="yeh bhejna",
                photo=f"chit-{i + 1:02d}.png",
                expect=_readback(two_lines),
            ),
            *_complete(1, two_lines),
        )
        po_shop, po_text, po_lines = _po(world, i)
        add(
            "pdf",
            i,
            po_shop,
            Submit(
                kind="pdf", text=po_text, expect=_readback(po_lines), pdf_merged_reading=i % 2 == 1
            ),
            *_complete(1, po_lines),
        )

        asking_shop, ambiguous, choices = _CHOICES[i]
        chosen = [(choices[0], 2)]
        add(
            "clarification",
            i,
            asking_shop,
            Submit(
                kind="text",
                text=f"2 pcs {ambiguous}",
                expect=ExpectedStep(
                    status=S.NEEDS_CLARIFICATION,
                    shop_reply="clarification",
                    lines=[],
                    reason=R.PACK_SIZE_AMBIGUOUS,
                    choices=list(choices),
                ),
            ),
            Tap(
                role="shop",
                from_step=1,
                button="choose_sku",
                sku_id=choices[0],
                expect=_readback(chosen),
            ),
            *_complete(2, chosen),
        )

        add("owner_edit", i, shop, submit, _confirm(1, original), edit, *_complete(3, edited))
        add(
            "owner_reject",
            i,
            shop,
            submit,
            _confirm(1, original),
            Tap(
                role="owner",
                from_step=2,
                button="reject",
                expect=ExpectedStep(
                    status=S.REJECTED, shop_reply="refusal", lines=original, reason=R.OWNER_REJECTED
                ),
            ),
        )

        held_shop, hold_reason = _HELD[i]
        add(
            "credit_hold",
            i,
            held_shop,
            Submit(
                kind="text",
                text=text,
                expect=ExpectedStep(
                    status=S.HELD,
                    shop_reply="hold_notice",
                    lines=original,
                    owner_card=True,
                    reason=hold_reason,
                ),
            ),
            Tap(
                role="owner",
                from_step=1,
                button="approve",
                expect=_readback(original, reason=R.OWNER_CREDIT_OVERRIDE),
            ),
            *_complete(2, original),
        )

        add(
            "stale_tap",
            i,
            shop,
            submit,
            edit,
            Tap(
                role="shop",
                from_step=1,
                button="confirm",
                expect=ExpectedStep(
                    status=S.AWAITING_CUSTOMER_CONFIRMATION,
                    shop_reply="info",
                    lines=edited,
                    reason=R.STALE_BUTTON,
                    version_unchanged=True,
                ),
            ),
            _confirm(2, edited),
            _approve(4, edited),
        )
    return scenarios
