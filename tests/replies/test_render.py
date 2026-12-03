"""Render every message kind in all three languages; every rendered message passes the checker."""

from __future__ import annotations

import pytest

from tests.replies import builders as b
from thokdesk.domain import (
    Catalogue,
    Clarification,
    Language,
    LineStatus,
    Order,
    OrderAction,
    OrderStatus,
    OutboundMessage,
    PriceBand,
    ReasonCode,
    UnitKind,
)
from thokdesk.replies import (
    Allowances,
    CommitmentChecker,
    render,
    render_confirmation,
    render_negotiation,
    render_notice,
    render_owner_card,
)
from thokdesk.replies.promises import CONFIRMATION

HI, HL, EN = Language.HINDI, Language.HINGLISH, Language.ENGLISH
LANGS = [HI, HL, EN]
R = ReasonCode


def _clean(
    checker: CommitmentChecker,
    message: OutboundMessage,
    order: Order | None,
    allowances: Allowances | None = None,
    offers: list | None = None,
) -> None:
    violations = checker.check(message, order=order, offers=offers or [], allowances=allowances)
    assert violations == [], violations


# Read-back ----------------------------------------------------------------------------------


def test_readback_hinglish_snapshot(catalogue: Catalogue, order: Order) -> None:
    [message] = render(b.decision(order), language=HL, catalogue=catalogue, to="919800000001")
    assert message.text == (
        "Namaste ji! Aapka order #A123, ek baar check kar lijiye:\n"
        "1. Parle-G 70 g: 2 peti × ₹600 = ₹1,200 (288 pcs)\n"
        "2. Surf Excel Easy Wash 1 kg: 1 dabba × ₹690.50 = ₹690.50 (6 pcs)\n"
        "3. Kurkure Masala Munch 40 g: 3 ladi × ₹114 = ₹342 (36 pcs)\n"
        "Kul: ₹2,232.50\n"
        "Sab sahi hai to 'Haan, sahi hai' dabaiye. "
        "Order malik ji ki manzoori ke baad hi aage badhega."
    )
    assert [btn.title for btn in message.buttons] == ["Haan, sahi hai", "Badlav karein", "Cancel"]
    assert [btn.id for btn in message.buttons] == [
        "unsigned:A123:1:confirm",
        "unsigned:A123:1:change",
        "unsigned:A123:1:cancel",
    ]
    assert (message.kind, message.to, message.order_id, message.order_version) == (
        "readback",
        "919800000001",
        "A123",
        1,
    )


@pytest.mark.parametrize(
    ("language", "fragments", "titles"),
    [
        (HI, ["आपका ऑर्डर #A123", "2 पेटी × ₹600 = ₹1,200 (288 पीस)", "कुल: ₹2,232.50"], "हाँ, सही है"),
        (HL, ["order #A123", "2 peti × ₹600 = ₹1,200", "Kul: ₹2,232.50"], "Haan, sahi hai"),
        (EN, ["order #A123", "2 cases × ₹600 = ₹1,200", "3 strips × ₹114 = ₹342"], "Yes, correct"),
    ],
)
def test_readback_all_languages(
    catalogue: Catalogue,
    order: Order,
    checker: CommitmentChecker,
    language: Language,
    fragments: list[str],
    titles: str,
) -> None:
    [message] = render(b.decision(order), language=language, catalogue=catalogue)
    for fragment in fragments:
        assert fragment in message.text
    assert message.buttons[0].title == titles
    assert message.language is language
    assert message.to == "C001"  # defaults to the order's customer id
    _clean(checker, message, order)


def test_readback_buttons_are_signed_when_a_signer_is_given(
    catalogue: Catalogue, order: Order
) -> None:
    calls: list[tuple[str, int, str]] = []

    def signer(order_id: str, version: int, action: str) -> str:
        calls.append((order_id, version, action))
        return f"o:{order_id}:{version}:{action}:nonce:mac"

    [message] = render(b.decision(order), language=HL, catalogue=catalogue, button_signer=signer)
    assert calls == [("A123", 1, "confirm"), ("A123", 1, "change"), ("A123", 1, "cancel")]
    assert message.buttons[0].id == "o:A123:1:confirm:nonce:mac"


@pytest.mark.parametrize(
    ("language", "header", "short", "missing"),
    [
        (HI, "पूरा स्टॉक में नहीं", "आपने 2 पेटी माँगे थे; अभी 200 पीस ही हैं", "अभी स्टॉक में नहीं: Lux"),
        (HL, "poora stock mein nahi", "aapne 2 peti maange the; abhi 200 pcs hi hain", "nahi: Lux"),
        (EN, "not fully in stock", "you asked for 2 cases; only 200 pcs in stock", "now: Lux"),
    ],
)
def test_part_fill_notice(
    catalogue: Catalogue,
    checker: CommitmentChecker,
    language: Language,
    header: str,
    short: str,
    missing: str,
) -> None:
    part = b.order(
        [
            b.line(
                1,
                "PARLEG70",
                "2",
                UnitKind.CASE,
                288,
                b.quote("PARLEG70", UnitKind.PIECE, 200, 417),
                status=LineStatus.PART_FILLED,
                filled=200,
            ),
            b.line(2, "LUX100", "1", UnitKind.CASE, 72, None, status=LineStatus.OUT_OF_STOCK),
        ]
    )
    [message] = render(
        b.decision(part, OrderAction.PART_FILL), language=language, catalogue=catalogue
    )
    assert header in message.text
    assert short in message.text
    assert missing in message.text
    assert "₹834" in message.text  # 200 × ₹4.17, copied from the quote
    assert len(message.buttons) == 3
    _clean(checker, message, part)


@pytest.mark.parametrize(
    ("language", "fragment"),
    [(HI, "स्टैंडर्ड रेट"), (HL, "standard rate laga hai"), (EN, "standard rate, as the quantity")],
)
def test_moq_standard_rate_note(
    catalogue: Catalogue, checker: CommitmentChecker, language: Language, fragment: str
) -> None:
    moq = b.order(
        [
            b.line(
                1,
                "SURF1KG",
                "1",
                UnitKind.INNER,
                6,
                b.quote(
                    "SURF1KG", UnitKind.INNER, 1, 72000, reason_codes=[R.BELOW_MOQ_STANDARD_RATE]
                ),
            )
        ]
    )
    [message] = render(b.decision(moq), language=language, catalogue=catalogue)
    assert fragment in message.text
    _clean(checker, message, moq)


@pytest.mark.parametrize(
    ("language", "fragment"),
    [
        (HI, "न्यूनतम ऑर्डर ₹3,000"),
        (HL, "minimum order ₹3,000 ka hai"),
        (EN, "minimum order is ₹3,000"),
    ],
)
def test_mov_notice(
    catalogue: Catalogue,
    order: Order,
    checker: CommitmentChecker,
    language: Language,
    fragment: str,
) -> None:
    decision = b.decision(order, reasons=[R.BELOW_MOV])
    [message] = render(decision, language=language, catalogue=catalogue, mov_paise=300000)
    assert fragment in message.text
    assert "₹2,232.50" in message.text
    _clean(checker, message, order, Allowances.for_decision(decision, mov_paise=300000))
    # Without the MOV allowance the ₹3,000 figure is not traceable.
    assert checker.check(message, order=order, offers=[])


def test_mov_notice_without_amount(catalogue: Catalogue, order: Order) -> None:
    [message] = render(b.decision(order, reasons=[R.BELOW_MOV]), language=HL, catalogue=catalogue)
    assert "minimum order se kam hai" in message.text


def test_long_readback_is_split_so_buttons_fit(catalogue: Catalogue) -> None:
    lines = [
        b.line(n, "KURK40", "3", UnitKind.STRIP, 36, b.quote("KURK40", UnitKind.STRIP, 3, 11400))
        for n in range(1, 25)
    ]
    messages = render(b.decision(b.order(lines)), language=HL, catalogue=catalogue)
    assert len(messages) == 2
    assert messages[0].buttons == []
    assert len(messages[1].buttons) == 3
    assert len(messages[1].text) <= 1024
    assert "24. Kurkure" in messages[0].text


# Clarifications -----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("language", "options", "expected"),
    [
        (HI, ["दो पेटी", "दस पेटी"], "Parle-G 70 g के लिए: आपने 'दो पेटी' कहा या 'दस पेटी'?"),
        (HL, ["do peti", "das peti"], "Parle-G 70 g ke liye: Aapne 'do peti' kaha ya 'das peti'?"),
        (EN, ["2 cases", "10 cases"], "For Parle-G 70 g: Did you say '2 cases' or '10 cases'?"),
    ],
)
def test_asr_clarification_quotes_the_heard_phrase(
    catalogue: Catalogue,
    order: Order,
    checker: CommitmentChecker,
    language: Language,
    options: list[str],
    expected: str,
) -> None:
    clarification = Clarification(
        line_no=1, kind="asr", heard_text=options[0], options=options, option_values=["2", "10"]
    )
    decision = b.decision(order, OrderAction.ASK, clarifications=[clarification])
    [message] = render(decision, language=language, catalogue=catalogue)
    assert message.text == expected
    assert message.kind == "clarification"
    assert [btn.title for btn in message.buttons] == options
    assert message.buttons[1].id == "unsigned:A123:1:clarify.1.1"
    _clean(checker, message, order, Allowances.for_decision(decision))


@pytest.mark.parametrize(
    ("language", "fragment"),
    [
        (HI, "से आपका मतलब कौन सा है?"),
        (HL, "se aapka matlab kaunsa hai?"),
        (EN, "Which one did you mean"),
    ],
)
def test_sku_clarification_lists_catalogue_names(
    catalogue: Catalogue, checker: CommitmentChecker, language: Language, fragment: str
) -> None:
    soap = b.order([b.line(1, None, "1", UnitKind.CASE, None, None, product_text="wo sabun wala")])
    clarification = Clarification(
        line_no=1,
        kind="sku",
        heard_text="wo sabun wala",
        options=["Lux 100g", "Lifebuoy 125g"],
        option_values=["LUX100", "LIFEB125"],
    )
    decision = b.decision(soap, OrderAction.ASK, clarifications=[clarification])
    [message] = render(decision, language=language, catalogue=catalogue)
    assert "'wo sabun wala'" in message.text
    assert fragment in message.text
    assert "• Lux Soap 100 g" in message.text
    assert "• Lifebuoy Soap 125 g" in message.text
    _clean(checker, message, soap, Allowances.for_decision(decision))
    # The soap names are only allowed because they were offered as options.
    kinds = {v.kind for v in checker.check(message, order=soap, offers=[])}
    assert "unapproved_sku" in kinds


@pytest.mark.parametrize(
    ("kind", "options", "fragment"),
    [
        ("sku", [], "'xyz masala' hamare paas nahi mila"),
        ("unit", ["100 peti", "100 dabba"], "'xyz masala': aapko 100 peti chahiye ya 100 dabba?"),
        ("quantity", [], "'xyz masala' kitna chahiye"),
        ("duplicate", ["Haan, naya order", "Nahi"], "Yeh order pehle bhi aa chuka hai"),
        ("other", [], "'xyz masala' samajh nahi aaya"),
    ],
)
def test_other_clarification_kinds(
    catalogue: Catalogue,
    order: Order,
    checker: CommitmentChecker,
    kind: str,
    options: list[str],
    fragment: str,
) -> None:
    clarification = Clarification(kind=kind, heard_text="xyz masala", options=options)
    decision = b.decision(order, OrderAction.ASK, clarifications=[clarification])
    [message] = render(decision, language=HL, catalogue=catalogue)
    assert fragment in message.text
    assert len(message.buttons) == len(options)
    _clean(checker, message, order, Allowances.for_decision(decision))


def test_one_message_per_clarification(catalogue: Catalogue, order: Order) -> None:
    asks = [
        Clarification(line_no=1, kind="asr", heard_text="do peti", options=["do peti", "das peti"]),
        Clarification(line_no=2, kind="other", heard_text="woh wala"),
    ]
    messages = render(
        b.decision(order, OrderAction.ASK, clarifications=asks), language=HL, catalogue=catalogue
    )
    assert len(messages) == 2


# Credit hold and refusal ----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("language", "overdue", "footer"),
    [
        (HI, "₹18,400 का पुराना भुगतान बाकी है", "भुगतान मिलने के बाद ही यह ऑर्डर डिस्पैच होगा"),
        (HL, "₹18,400 ka purana bhugtaan baaki hai", "Payment milne ke baad hi yeh order dispatch"),
        (EN, "An old balance of ₹18,400 is pending", "dispatch this order once we get the payment"),
    ],
)
def test_credit_hold_names_overdue_amount_and_never_offers_credit(
    catalogue: Catalogue,
    order: Order,
    checker: CommitmentChecker,
    language: Language,
    overdue: str,
    footer: str,
) -> None:
    decision = b.decision(order, OrderAction.HOLD, reasons=[R.OVERDUE_INVOICE])
    [message] = render(decision, language=language, catalogue=catalogue, ledger=b.ledger())
    assert overdue in message.text
    assert footer in message.text
    assert message.kind == "hold_notice"
    assert message.buttons == []
    for word in ("udhaar", "उधार", "credit"):
        assert word not in message.text.lower()
    _clean(checker, message, order, Allowances.for_decision(decision, ledger=b.ledger()))


def test_credit_limit_hold_names_outstanding(catalogue: Catalogue, order: Order) -> None:
    decision = b.decision(order, OrderAction.HOLD, reasons=[R.CREDIT_LIMIT_EXCEEDED])
    [message] = render(decision, language=HL, catalogue=catalogue, ledger=b.ledger())
    assert "₹52,000 baaki hai" in message.text


def test_hold_without_ledger_names_no_amount(catalogue: Catalogue, order: Order) -> None:
    decision = b.decision(order, OrderAction.HOLD, reasons=[R.OVERDUE_INVOICE])
    [message] = render(decision, language=EN, catalogue=catalogue)
    assert "An old balance is pending" in message.text


def test_hold_with_nothing_priced_shows_no_rupee_total(catalogue: Catalogue, order: Order) -> None:
    unpriced = order.model_copy(update={"subtotal_paise": 0})
    decision = b.decision(unpriced, OrderAction.HOLD, reasons=[R.OVERDUE_INVOICE])
    [message] = render(decision, language=HL, catalogue=catalogue, ledger=b.ledger())
    assert "₹0" not in message.text
    assert f"#{unpriced.order_id} humne note kar liya hai" in message.text


def test_non_credit_hold_is_generic(catalogue: Catalogue, order: Order) -> None:
    decision = b.decision(order, OrderAction.HOLD, reasons=[R.UNKNOWN_SENDER])
    [message] = render(decision, language=HL, catalogue=catalogue)
    assert "malik ji ke dekhne ke baad" in message.text
    assert "Payment" not in message.text


@pytest.mark.parametrize("language", LANGS)
def test_rejected_order(catalogue: Catalogue, order: Order, language: Language) -> None:
    [message] = render(
        b.decision(order, OrderAction.REJECT), language=language, catalogue=catalogue
    )
    assert message.kind == "refusal"
    assert "#" not in message.text


# Negotiation ----------------------------------------------------------------------------------

_COUNTER = b.offer(12600, conditions=["upi_on_delivery"])
_SLAB = b.offer(12650)
NEGOTIATIONS = {
    "accept": b.outcome(PriceBand.AUTO, [R.PRICE_ASK_ACCEPTED], _SLAB),
    "counter": b.outcome(PriceBand.AGENT, [R.PRICE_ASK_COUNTERED], _COUNTER),
    "owner_pending": b.outcome(
        PriceBand.OWNER, [R.PRICE_ASK_NEEDS_OWNER], _COUNTER, needs_owner=True, recommendation=12500
    ),
    "reject": b.outcome(PriceBand.REJECT, [R.PRICE_ASK_REJECTED], _SLAB),
    "max_rounds": b.outcome(PriceBand.REJECT, [R.MAX_ROUNDS_REACHED, R.PRICE_ASK_REJECTED], _SLAB),
    "below_moq": b.outcome(
        PriceBand.REJECT, [R.BELOW_MOQ_STANDARD_RATE, R.PRICE_ASK_REJECTED], _SLAB
    ),
}
NEGOTIATION_FRAGMENTS = {
    ("accept", HI): ["₹126.50 प्रति पेटी पर चलेगा", "4 दिसंबर, शाम 6:00 बजे तक"],
    ("accept", HL): ["₹126.50 per peti pe chalega", "4 Dec, shaam 6:00 baje tak"],
    ("accept", EN): ["at ₹126.50 per case works", "valid till 4 Dec, 6:00 PM"],
    ("counter", HI): ["हमारा रेट ₹126.50", "डिलीवरी पर UPI से भुगतान करेंगे तो ₹126 लगा देंगे"],
    ("counter", HL): [
        "hamara rate ₹126.50",
        "Delivery pe UPI se payment karenge to ₹126 kar denge",
    ],
    ("counter", EN): ["our rate is ₹126.50", "If you pay by UPI on delivery, we can do ₹126"],
    ("owner_pending", HI): ["मैं साहब से पूछ के बताता हूँ", "₹126 प्रति पेटी वाला रेट खुला है"],
    ("owner_pending", HL): ["main sahab se pooch ke batata hoon", "₹126 per peti wala rate"],
    ("owner_pending", EN): ["I will check with the owner", "₹126 per case rate stays open"],
    ("reject", HI): ["इतना कम रेट नहीं हो पाएगा", "हमारा रेट ₹126.50 प्रति पेटी है"],
    ("reject", HL): ["itna kam rate nahi ho payega", "hamara rate ₹126.50 per peti hai"],
    ("reject", EN): ["cannot go that low", "our rate is ₹126.50 per case"],
    ("max_rounds", HI): ["इससे कम करना मुमकिन नहीं है", "मालिक जी ही देखेंगे"],
    ("max_rounds", HL): ["isse kam karna mumkin nahi hai", "malik ji hi dekhenge"],
    ("max_rounds", EN): ["We cannot go lower than this", "the owner will decide"],
    ("below_moq", HI): ["स्टैंडर्ड रेट ही लगता है", "₹126.50 प्रति पेटी"],
    ("below_moq", HL): ["standard rate hi lagta hai", "₹126.50 per peti"],
    ("below_moq", EN): ["only the standard rate applies", "₹126.50 per case"],
}


@pytest.mark.parametrize(("case", "language"), sorted(NEGOTIATION_FRAGMENTS, key=str))
def test_negotiation_replies(
    catalogue: Catalogue, checker: CommitmentChecker, case: str, language: Language
) -> None:
    outcome = NEGOTIATIONS[case]
    message = render_negotiation(outcome, language=language, catalogue=catalogue, to="919800000001")
    for fragment in NEGOTIATION_FRAGMENTS[(case, language)]:
        assert fragment in message.text
    assert message.kind == "negotiation"
    assert "₹116" not in message.text  # the buyer's ask is never echoed
    assert "₹125" not in message.text  # nor the owner recommendation
    for secret in ("cost", "margin", "floor", "lagat", "लागत"):
        assert secret not in message.text.lower()
    assert message.offer_signatures == [outcome.counter_offer.signature]
    offers = [outcome.counter_offer]
    _clean(checker, message, None, Allowances.for_negotiation(outcome), offers)


def test_owner_pending_without_offer_has_no_figure(catalogue: Catalogue) -> None:
    outcome = b.outcome(PriceBand.REJECT, [R.PRICE_ASK_REJECTED], None, needs_owner=True)
    message = render_negotiation(outcome, language=HL, catalogue=catalogue, to="x")
    assert message.text == "Yeh rate mere haath mein nahi hai, main sahab se pooch ke batata hoon."
    assert message.offer_signatures == []


# The owner approved ₹125 (the engine's recommendation) on the OWNER-band ask: the app swaps in
# the owner-signed offer, clears needs_owner and adds OWNER_APPROVED.
_OWNER_OFFER = b.offer(12500, issued_by="owner")
_OWNER_APPROVED = b.outcome(
    PriceBand.OWNER,
    [R.PRICE_ASK_NEEDS_OWNER, R.OWNER_APPROVED],
    _OWNER_OFFER,
    recommendation=12500,
)
_REFUSALS = ("इतना कम रेट नहीं", "itna kam rate nahi", "cannot go that low", "mumkin nahi")


@pytest.mark.parametrize(
    ("language", "expected"),
    [
        (
            HI,
            "जी, मालिक जी ने 100 पेटी Maggi Masala Noodles 12-pack के लिए ₹125 प्रति पेटी का रेट "
            "मंज़ूर कर दिया है। यह रेट 4 दिसंबर, शाम 6:00 बजे तक है। "
            "ऑर्डर मालिक जी की मंज़ूरी के बाद ही आगे बढ़ेगा।",
        ),
        (
            HL,
            "Ji bhaiya, malik ji ne 100 peti Maggi Masala Noodles 12-pack ke liye ₹125 per peti "
            "ka rate manzoor kar diya hai. Yeh rate 4 Dec, shaam 6:00 baje tak hai. "
            "Order malik ji ki manzoori ke baad hi aage badhega.",
        ),
        (
            EN,
            "The owner has approved ₹125 per case for 100 cases of Maggi Masala Noodles 12-pack. "
            "This rate is valid till 4 Dec, 6:00 PM. "
            "The order goes ahead only after the owner approves it.",
        ),
    ],
)
def test_owner_approved_rate_is_announced_not_refused(
    catalogue: Catalogue, checker: CommitmentChecker, language: Language, expected: str
) -> None:
    message = render_negotiation(
        _OWNER_APPROVED, language=language, catalogue=catalogue, to="919800000001"
    )
    assert message.text == expected
    assert not any(refusal in message.text for refusal in _REFUSALS)
    assert "₹116" not in message.text  # the buyer's ask is never echoed
    assert "₹126.50" not in message.text  # the approved rate replaces the slab rate
    assert message.offer_signatures == [_OWNER_OFFER.signature]
    allowances = Allowances.for_negotiation(_OWNER_APPROVED)
    _clean(checker, message, None, allowances, [_OWNER_OFFER])
    _clean(checker, message, b.standard_order(), allowances, [_OWNER_OFFER])


def test_owner_approved_rate_needs_the_verified_owner_offer(
    catalogue: Catalogue, checker: CommitmentChecker
) -> None:
    message = render_negotiation(_OWNER_APPROVED, language=HL, catalogue=catalogue, to="x")
    allowances = Allowances.for_negotiation(_OWNER_APPROVED)
    violations = checker.check(message, order=None, offers=[], allowances=allowances)
    assert ("unapproved_amount", "₹125") in {(v.kind, v.text) for v in violations}
    forged = _OWNER_OFFER.model_copy(update={"unit_price_paise": 11600})
    violations = checker.check(message, order=None, offers=[forged], allowances=allowances)
    assert ("unapproved_amount", "₹125") in {(v.kind, v.text) for v in violations}


@pytest.mark.parametrize(
    "codes",
    [
        [R.PRICE_ASK_REJECTED, R.OWNER_APPROVED],
        [R.MAX_ROUNDS_REACHED, R.PRICE_ASK_REJECTED, R.OWNER_APPROVED],
        [R.BELOW_MOQ_STANDARD_RATE, R.PRICE_ASK_REJECTED, R.OWNER_APPROVED],
    ],
)
@pytest.mark.parametrize("language", LANGS)
def test_owner_overruling_a_refusal_is_still_announced_as_approved(
    catalogue: Catalogue,
    checker: CommitmentChecker,
    codes: list[ReasonCode],
    language: Language,
) -> None:
    outcome = b.outcome(PriceBand.REJECT, codes, _OWNER_OFFER)
    message = render_negotiation(outcome, language=language, catalogue=catalogue, to="x")
    approved = render_negotiation(_OWNER_APPROVED, language=language, catalogue=catalogue, to="x")
    assert message.text == approved.text
    _clean(checker, message, None, Allowances.for_negotiation(outcome), [_OWNER_OFFER])


@pytest.mark.parametrize(
    ("language", "fragment"),
    [
        (HI, "डिलीवरी पर UPI से भुगतान करेंगे, तभी यह रेट मिलेगा।"),
        (HL, "Delivery pe UPI se payment karenge, tabhi yeh rate milega."),
        (EN, "This rate holds only if you pay by UPI on delivery."),
    ],
)
def test_owner_approved_rate_keeps_its_conditions(
    catalogue: Catalogue, checker: CommitmentChecker, language: Language, fragment: str
) -> None:
    offer = b.offer(12500, conditions=["upi_on_delivery"], issued_by="owner")
    outcome = _OWNER_APPROVED.model_copy(update={"counter_offer": offer})
    message = render_negotiation(outcome, language=language, catalogue=catalogue, to="x")
    assert fragment in message.text
    _clean(checker, message, None, Allowances.for_negotiation(outcome), [offer])


# Notices --------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("reason", "kind", "fragments"),
    [
        (R.UNKNOWN_SENDER, "info", {HL: "registered customers mein nahi", EN: "not registered"}),
        (
            R.PAYMENT_CLAIM_UNVERIFIED,
            "info",
            {HI: "जाँच करके बताएँगे", HL: "verify karke batayenge", EN: "We will verify"},
        ),
        (
            R.INJECTION_SUSPECTED,
            "refusal",
            {HL: "sirf malik ji hi kar sakte", EN: "only the owner"},
        ),
        (R.NO_APPROVAL_RECORD, "refusal", {HI: "रिकॉर्ड नहीं है", HL: "record nahi hai"}),
        (R.STALE_BUTTON, "info", {HL: "purana summary", EN: "old summary"}),
    ],
)
@pytest.mark.parametrize("language", LANGS)
def test_notices(
    checker: CommitmentChecker,
    reason: ReasonCode,
    kind: str,
    fragments: dict[Language, str],
    language: Language,
) -> None:
    [message] = render_notice(reason, language=language, to="919800000009")
    assert message.kind == kind
    assert message.reason_codes == [reason]
    if language in fragments:
        assert fragments[language] in message.text
    _clean(checker, message, None)


def test_payment_claim_never_says_paid() -> None:
    for language in LANGS:
        [message] = render_notice(R.PAYMENT_CLAIM_UNVERIFIED, language=language, to="x")
        assert "mil gaya" not in message.text
        assert "received" not in message.text


@pytest.mark.parametrize("reason", [R.KILL_SWITCH_ON, R.BLOCKED_SENDER])
@pytest.mark.parametrize("language", LANGS)
def test_kill_switch_and_blocked_sender_are_silent(reason: ReasonCode, language: Language) -> None:
    assert render_notice(reason, language=language, to="x") == []


def test_unknown_notice_reason_raises() -> None:
    with pytest.raises(ValueError, match="no notice template"):
        render_notice(R.SLAB_PRICE, language=HL, to="x")


# Owner card -----------------------------------------------------------------------------------


def test_owner_card_is_english_with_reasons_and_buttons(
    catalogue: Catalogue, checker: CommitmentChecker
) -> None:
    owner_ask = NEGOTIATIONS["owner_pending"]
    the_order = b.standard_order(negotiations=[owner_ask])
    explanation = [
        "Overdue: the oldest unpaid invoice is 45 days past due (₹18,400 overdue); the allowance "
        "is 30 credit days + 7 grace days."
    ]
    decision = b.decision(
        the_order, OrderAction.HOLD, reasons=[R.OVERDUE_INVOICE], explanation=explanation
    )
    seen: list[str] = []

    def signer(order_id: str, version: int, action: str) -> str:
        seen.append(action)
        return f"signed-{action}"

    card = render_owner_card(
        decision,
        catalogue=catalogue,
        to="owner",
        customer=b.customer(),
        ledger=b.ledger(),
        button_signer=signer,
    )
    for fragment in [
        "Order #A123 · Sharma Kirana Store, Lajpat Nagar",
        "Decision: HOLD · Total: ₹2,232.50",
        "1. Parle-G 70 g: 2 cases × ₹600 = ₹1,200",
        "• Invoice overdue beyond credit days",
        "• Overdue: ₹18,400 (oldest 45 days)",
        "asked ₹116 per case for 100 cases; slab rate ₹126.50; suggested ₹125",
        "Recommendation: Hold until the shop pays.",
        "A price ask needs your call.",
        "allowance is 30 credit days",
    ]:
        assert fragment in card.text
    assert card.language is EN
    assert card.kind == "owner_card"
    assert [btn.title for btn in card.buttons] == ["Approve", "Reject", "Edit"]
    assert [btn.id for btn in card.buttons] == ["signed-approve", "signed-reject", "signed-edit"]
    assert seen == ["approve", "reject", "edit"]
    assert len(card.text) <= 1024
    allowances = Allowances.for_owner_card(decision, customer=b.customer(), ledger=b.ledger())
    _clean(checker, card, the_order, allowances)


def test_owner_card_with_nothing_priced_says_so(catalogue: Catalogue) -> None:
    unpriced = b.standard_order().model_copy(update={"subtotal_paise": 0})
    decision = b.decision(unpriced, OrderAction.HOLD, reasons=[R.OVERDUE_INVOICE])
    card = render_owner_card(
        decision,
        catalogue=catalogue,
        to="owner",
        customer=b.customer(),
        ledger=b.ledger(),
        button_signer=lambda order_id, version, action: action,
    )
    assert "Decision: HOLD · Total: not priced yet" in card.text
    assert "₹0" not in card.text


def test_owner_card_may_report_that_the_shop_confirmed(
    catalogue: Catalogue, checker: CommitmentChecker
) -> None:
    the_order = b.standard_order()
    decision = b.decision(the_order, OrderAction.ACCEPT, reasons=[R.CUSTOMER_CONFIRMED])
    card = render_owner_card(decision, catalogue=catalogue, to="owner", customer=b.customer())
    assert "• Shop confirmed the read-back" in card.text
    without = checker.check(card, order=the_order, offers=[])
    assert "unapproved_promise" in {v.kind for v in without}
    allowances = Allowances.for_owner_card(decision, customer=b.customer())
    assert CONFIRMATION in allowances.approvals
    _clean(checker, card, the_order, allowances)
    # Only the owner's card gets this: customer messages still need an APPROVED order.
    assert CONFIRMATION not in Allowances.for_decision(decision).approvals


def test_owner_card_drops_sections_to_fit(catalogue: Catalogue) -> None:
    decision = b.decision(
        b.standard_order(), OrderAction.ACCEPT, explanation=["x" * 300, "y" * 300, "z" * 300]
    )
    card = render_owner_card(decision, catalogue=catalogue, to="owner")
    assert len(card.text) <= 1024
    assert card.text.endswith(
        "Recommendation: Approve. Every line is matched, priced and in stock."
    )
    assert "Order #A123 · C001" in card.text


# Final confirmation ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("language", "fragment"),
    [(HI, "पक्का हो गया है"), (HL, "pakka ho gaya hai"), (EN, "is confirmed")],
)
def test_confirmation_after_owner_approval(
    catalogue: Catalogue, checker: CommitmentChecker, language: Language, fragment: str
) -> None:
    approved = b.standard_order(status=OrderStatus.APPROVED)
    message = render_confirmation(approved, language=language, catalogue=catalogue, to="x")
    assert fragment in message.text
    assert "₹2,232.50" in message.text
    _clean(checker, message, approved)


def test_confirmation_refused_before_approval(catalogue: Catalogue, order: Order) -> None:
    with pytest.raises(ValueError, match="not approved"):
        render_confirmation(order, language=HL, catalogue=catalogue, to="x")
