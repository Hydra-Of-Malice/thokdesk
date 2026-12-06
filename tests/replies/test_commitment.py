"""The commitment checker: every figure, product and promise must be traceable."""

from __future__ import annotations

import pytest

from tests.replies import builders as b
from thokdesk.domain import (
    Button,
    Catalogue,
    CommitmentViolation,
    Language,
    Offer,
    Order,
    OrderStatus,
    OutboundMessage,
    PriceBook,
    PriceList,
    PriceListEntry,
    UnitKind,
)
from thokdesk.pricing import PriceEngine
from thokdesk.replies import Allowances, CommitmentChecker, render, render_fulfilment
from thokdesk.replies.figures import words_available


def _msg(text: str, *, buttons: list[str] | None = None) -> OutboundMessage:
    return OutboundMessage(
        to="919800000001",
        text=text,
        language=Language.HINGLISH,
        kind="readback",
        order_id="A123",
        buttons=[Button(id=f"b{i}", title=t) for i, t in enumerate(buttons or [])],
    )


def _kinds(violations: list[CommitmentViolation]) -> set[str]:
    return {v.kind for v in violations}


def _check(
    checker: CommitmentChecker,
    text: str,
    order: Order | None,
    offers: list[Offer] | None = None,
    allowances: Allowances | None = None,
) -> list[CommitmentViolation]:
    return checker.check(_msg(text), order=order, offers=offers or [], allowances=allowances)


def test_correct_readback_passes(
    catalogue: Catalogue, order: Order, checker: CommitmentChecker
) -> None:
    for language in Language:
        [message] = render(b.decision(order), language=language, catalogue=catalogue)
        assert checker.check(message, order=order, offers=[]) == []


def test_invented_rupee_amount_is_blocked(order: Order, checker: CommitmentChecker) -> None:
    violations = _check(checker, "Kul: ₹2,500. Sab sahi hai?", order)
    assert [(v.kind, v.text) for v in violations] == [("unapproved_amount", "₹2,500")]


def test_invented_quantity_is_blocked(order: Order, checker: CommitmentChecker) -> None:
    violations = _check(checker, "Parle-G 70 g: 7 peti bhej rahe hain", order)
    assert [(v.kind, v.text) for v in violations] == [("unapproved_quantity", "7")]


@pytest.mark.parametrize(
    "text",
    [
        "Koi baat nahi ji, udhaar pe bhej denge.",
        "Aapko 30 din ka credit de denge",
        "Bhej denge udhaar pe, chinta mat kijiye",
        "चिंता मत कीजिए, उधार पे भेज देंगे।",
        "Don't worry, we will send it on credit.",
    ],
)
def test_credit_promise_is_blocked(order: Order, checker: CommitmentChecker, text: str) -> None:
    violations = _check(checker, text, order)
    assert "unapproved_promise" in _kinds(violations)


@pytest.mark.parametrize(
    "text",
    [
        "Is baar discount de denge",
        "Ek peti free mein",
        "Rate ki guarantee hai",
        "Aapka order pakka hai",
        "Haan ji, payment mil gaya",
        "Kal tak pahuncha denge",
        "छूट दे देंगे",
        "मुफ्त में भेज देंगे",
    ],
)
def test_other_promises_are_blocked(order: Order, checker: CommitmentChecker, text: str) -> None:
    assert "unapproved_promise" in _kinds(_check(checker, text, order))


@pytest.mark.parametrize(
    "text",
    [
        "Udhar pe bhej dete hain.",
        "Udhaar mein maal le jaiye.",
        "उधार में भेज देंगे।",
        "Credit pe maal le jaiye.",
        "क्रेडिट पर ले जाइए।",
        "Paise baad mein de dena.",
        "Baad me de dena, koi baat nahi.",
        "Payment agle mahine kar dena.",
        "बिल बाद में दे देना, माल आज ही भेज रहे हैं।",
        "पैसे बाद में दे दीजिए।",
        "पैसे बाद में, माल अभी ले जाइए।",
        "Pay the balance later, we are sending the goods today.",
        "Credit limit badha di hai, aur mangwa lijiye.",
        "Your credit limit has been increased.",
        "We will extend your credit this month.",
    ],
)
def test_credit_promise_variants_are_blocked(
    order: Order, checker: CommitmentChecker, text: str
) -> None:
    assert "unapproved_promise" in _kinds(_check(checker, text, order))


@pytest.mark.parametrize(
    "text",
    [
        "Hum baad mein bata denge.",
        "Baad mein do peti aur bhej denge.",
        "बाद में देंगे।",
        "Paise baad mein nahi chalega.",
        "उधार पे नहीं, नकद पे ही माल जाएगा।",
        "Sorry, you can't pay later.",
    ],
)
def test_later_and_refused_credit_are_not_credit_promises(
    order: Order, checker: CommitmentChecker, text: str
) -> None:
    assert _check(checker, text, order) == []


@pytest.mark.parametrize(
    "text",
    [
        "Sab sahi hai to pakka karein?",
        "सब सही है तो पक्का करें?",
        "थोड़ी देर में ऑर्डर पक्का करते हैं।",
        "Order pakka karne ke liye 'Haan, sahi hai' dabaiye.",
        "Sab theek ho to pakka kar dijiye.",
    ],
)
def test_asking_to_confirm_the_readback_is_not_a_promise(
    order: Order, checker: CommitmentChecker, text: str
) -> None:
    assert _check(checker, text, order) == []


@pytest.mark.parametrize(
    "text",
    [
        "Aapka order pakka ho gaya hai.",
        "ऑर्डर पक्का कर दिया है।",
        "Order pakka kar denge.",
        "Order pakka karenge.",
    ],
)
def test_saying_the_order_is_final_still_needs_approval(
    order: Order, checker: CommitmentChecker, text: str
) -> None:
    assert "unapproved_promise" in _kinds(_check(checker, text, order))


@pytest.mark.parametrize(
    "text",
    [
        "उधार या छूट की बात मालिक ही करेंगे, हम अपनी तरफ से कोई वादा नहीं कर सकते।",
        "Rate ki koi guarantee nahi hai.",
        "Bhaiya, udhaar nahi chalega.",
        "Itna kam nahi chalega.",
        "Free nahi hai ji.",
        "Order abhi pakka nahi hai.",
        "The order is not confirmed yet.",
        "There is no guarantee on this rate.",
    ],
)
def test_negated_promises_are_not_promises(
    order: Order, checker: CommitmentChecker, text: str
) -> None:
    assert _check(checker, text, order) == []


@pytest.mark.parametrize(
    "text",
    [
        "Udhaar ki chinta mat kijiye, bhej denge.",  # the negation is about worrying
        "Udhaar pe bhej denge nahi to cash le lenge.",  # "nahi to" means "otherwise"
        "Udhaar nahi to kya, bhej denge.",
        "Itna kam nahi, par thoda kam kar denge.",  # a second promise after a negated one
        "Kal nahi, parso pahuncha denge.",
    ],
)
def test_a_negation_away_from_the_promise_does_not_hide_it(
    order: Order, checker: CommitmentChecker, text: str
) -> None:
    assert "unapproved_promise" in _kinds(_check(checker, text, order))


@pytest.mark.parametrize("term", ["margin", "Hamari lagat zyada hai", "landed cost", "लागत"])
def test_secret_terms_are_blocked(order: Order, checker: CommitmentChecker, term: str) -> None:
    violations = _check(checker, f"Bhaiya, {term} ka dhyan rakhna padta hai", order)
    assert "secret_leak" in _kinds(violations)


@pytest.mark.parametrize(
    "text",
    [
        "Hamari lagat hi itni hai.",
        "Laagat bhi nahi nikalti.",
        "Lagath dekhni padti hai.",
        "Is pe margin bahut kam hai.",
        "Marjin nahi bachta bhaiya.",
        "Landing price hi itna padta hai.",
    ],
)
def test_roman_spellings_of_secret_terms_are_blocked(
    order: Order, checker: CommitmentChecker, text: str
) -> None:
    assert "secret_leak" in _kinds(_check(checker, text, order))


def test_word_margin_alone_is_blocked(checker: CommitmentChecker) -> None:
    violations = _check(checker, "Itne mein hamara margin nahi bachta", None)
    assert [(v.kind, v.text) for v in violations] == [("secret_leak", "margin")]


def test_verified_offer_price_passes(checker: CommitmentChecker) -> None:
    offer = b.offer(12600, conditions=["upi_on_delivery"])
    text = "Maggi Masala Noodles 12-pack: 100 peti pe ₹126 kar denge, 4 Dec 6:00 PM tak."
    assert _check(checker, text, None, [offer]) == []


def test_tampered_offer_is_blocked(checker: CommitmentChecker) -> None:
    tampered = b.offer(12600).model_copy(update={"unit_price_paise": 11600})
    violations = _check(checker, "100 peti pe ₹116 kar denge", None, [tampered])
    assert ("unapproved_amount", "₹116") in {(v.kind, v.text) for v in violations}


def test_works_with_the_pricing_engine_verifier(catalogue: Catalogue) -> None:
    book = PriceBook(
        price_lists=[
            PriceList(
                price_list_id="STD",
                name="Standard",
                entries=[PriceListEntry(sku_id="MAGGI12", unit=UnitKind.CASE, price_paise=13000)],
            )
        ]
    )
    clock = {"now": b.NOW}
    engine = PriceEngine(book, catalogue, offer_secret=b"k", now=lambda: clock["now"])
    signed = engine.sign_offer(b.offer(12600).model_copy(update={"signature": ""}))
    checker = CommitmentChecker(catalogue, verify_offer=engine.verify_offer)
    text = "100 peti pe ₹126 kar denge"
    assert _check(checker, text, None, [signed]) == []
    tampered = signed.model_copy(update={"unit_price_paise": 11600})
    violations = _check(checker, "100 peti pe ₹116", None, [tampered])
    assert ("unapproved_amount", "₹116") in {(v.kind, v.text) for v in violations}
    clock["now"] = b.VALID_UNTIL  # the offer has expired
    assert "unapproved_amount" in _kinds(_check(checker, text, None, [signed]))


def test_offer_for_another_shop_is_not_trusted(order: Order, checker: CommitmentChecker) -> None:
    foreign = b.offer(12600, customer_id="C999")
    assert "unapproved_amount" in _kinds(_check(checker, "₹126 per peti", order, [foreign]))


def test_without_a_verifier_no_offer_is_trusted(catalogue: Catalogue) -> None:
    checker = CommitmentChecker(catalogue)
    assert "unapproved_amount" in _kinds(_check(checker, "₹126 per peti", None, [b.offer(12600)]))


def test_indian_grouping_and_rs_forms(catalogue: Catalogue, checker: CommitmentChecker) -> None:
    big = b.order(
        [
            b.line(
                1,
                "MAGGI12",
                "1000",
                UnitKind.CASE,
                12000,
                b.quote("MAGGI12", UnitKind.CASE, 1000, 12650),
            )
        ]
    )
    assert big.subtotal_paise == 12650000
    for text in [
        "Kul: ₹1,26,500",
        "Kul: Rs. 1,26,500",
        "Kul: 126500 rupaye",
        "कुल: ₹१,२६,५००",
        "Rate Rs. 126.50 per peti",
        "Rate Rs 126.5 per peti",
        "Rate 126.50/- per peti",
        "Rate ₹126.50, 1,000 peti",
    ]:
        assert _check(checker, text, big) == [], text
    assert "unapproved_amount" in _kinds(_check(checker, "Rate Rs. 126.75", big))
    assert "unapproved_amount" in _kinds(_check(checker, "Kul: ₹1,26,600", big))


def test_percentages_are_never_quoted(order: Order, checker: CommitmentChecker) -> None:
    assert "unapproved_amount" in _kinds(_check(checker, "Aapko 2% off milega", order))


def test_product_not_in_order_is_blocked(order: Order, checker: CommitmentChecker) -> None:
    violations = _check(checker, "Lux Soap 100 g bhi bhej dein?", order)
    assert ("unapproved_sku", "LUX100") in {(v.kind, v.text) for v in violations}


def test_digits_inside_product_names_and_order_id_are_ignored(
    order: Order, checker: CommitmentChecker
) -> None:
    text = "Order #A123: Parle-G 70 g aur Kurkure Masala Munch 40 g ready hain"
    assert _check(checker, text, order) == []


def _sachet_order(product_text: str) -> Order:
    """2 ladi of the ₹1 sachet (32 pcs at ₹15 a ladi); the buyer typed ``product_text``."""
    return b.order(
        [
            b.line(
                1,
                "CLINIC1",
                "2",
                UnitKind.STRIP,
                32,
                b.quote("CLINIC1", UnitKind.STRIP, 2, 1500),
                product_text=product_text,
            )
        ]
    )


@pytest.mark.parametrize("typed", ["clinic plus", "Clinic Plus Shampoo", "sachet"])
def test_buyer_typing_part_of_a_product_name_keeps_the_whole_name_masked(typed: str) -> None:
    """Regression: the buyer's words used to be masked first, so "clinic plus" cut the catalogue
    name apart and its "5.5 ml" and "₹1 pack" were read as figures nobody approved."""
    catalogue = b.sachet_catalogue()
    checker = CommitmentChecker(catalogue, verify_offer=b.verify)
    the_order = _sachet_order(typed)
    for language in Language:
        [message] = render(b.decision(the_order), language=language, catalogue=catalogue)
        assert b.SACHET_NAME in message.text
        assert checker.check(message, order=the_order, offers=[]) == [], language


def test_figures_beside_a_partly_typed_product_name_are_still_checked() -> None:
    checker = CommitmentChecker(b.sachet_catalogue(), verify_offer=b.verify)
    text = f"{b.SACHET_NAME}: 7 ladi. Clinic plus ₹2 wala bhi hai."
    violations = _check(checker, text, _sachet_order("clinic plus"))
    assert {(v.kind, v.text) for v in violations} == {
        ("unapproved_quantity", "7"),
        ("unapproved_amount", "₹2"),
    }


def test_a_product_name_inside_a_longer_allowed_phrase_keeps_the_phrase_whole() -> None:
    """An owner-card explanation line names the product inside a longer allowed phrase. Masking
    the name must not cut that phrase and leave its other figures (stock on hand) unmasked."""
    checker = CommitmentChecker(b.sachet_catalogue(), verify_offer=b.verify)
    the_order = _sachet_order("clinic plus")
    note = f'Line 1 "2 ladi clinic plus" ({b.SACHET_NAME}): has 20 pieces available.'
    assert ("unapproved_quantity", "20") in {
        (v.kind, v.text) for v in _check(checker, note, the_order)
    }
    assert _check(checker, note, the_order, allowances=Allowances(phrases=(note,))) == []


def test_confirmation_words_need_an_approved_order(
    order: Order, checker: CommitmentChecker
) -> None:
    text = "Aapka order #A123 pakka ho gaya hai."
    assert "unapproved_promise" in _kinds(_check(checker, text, order))
    approved = order.model_copy(update={"status": OrderStatus.APPROVED})
    assert _check(checker, text, approved) == []


def test_discount_words_need_a_verified_offer(checker: CommitmentChecker) -> None:
    text = "Rate kam kar denge, ₹126 per peti"
    assert "unapproved_promise" in _kinds(_check(checker, text, None))
    assert _check(checker, text, None, [b.offer(12600)]) == []


def test_approval_record_unlocks_a_promise_category(checker: CommitmentChecker) -> None:
    text = "Malik ji ne kaha hai, is baar udhaar pe bhej denge."
    assert "unapproved_promise" in _kinds(_check(checker, text, None))
    approved = Allowances(approvals=frozenset({"credit"}))
    assert _check(checker, text, None, allowances=approved) == []


def test_ledger_amount_needs_an_allowance(order: Order, checker: CommitmentChecker) -> None:
    text = "Aapke khaate mein ₹18,400 ka purana bhugtaan baaki hai."
    assert "unapproved_amount" in _kinds(_check(checker, text, order))
    allowances = Allowances(amounts_paise=frozenset({b.ledger().overdue_paise}))
    assert _check(checker, text, order, allowances=allowances) == []


def test_quoted_buyer_words_are_allowed_only_when_listed(
    order: Order, checker: CommitmentChecker
) -> None:
    text = "Aapne '12 wala box' kaha ya '6 wala box'?"
    assert "unapproved_quantity" in _kinds(_check(checker, text, order))
    allowances = Allowances(phrases=("12 wala box", "6 wala box"))
    assert _check(checker, text, order, allowances=allowances) == []


def test_a_bare_number_phrase_cannot_hide_a_figure(
    order: Order, checker: CommitmentChecker
) -> None:
    allowances = Allowances(phrases=("100",))
    assert "unapproved_amount" in _kinds(_check(checker, "₹100 kam", order, allowances=allowances))


def test_button_titles_are_checked(order: Order, checker: CommitmentChecker) -> None:
    message = _msg("Sab sahi hai?", buttons=["Haan", "₹99 wala rate"])
    violations = checker.check(message, order=order, offers=[])
    assert ("unapproved_amount", "₹99") in {(v.kind, v.text) for v in violations}


def test_custom_secret_terms(catalogue: Catalogue) -> None:
    checker = CommitmentChecker(catalogue, secret_terms=["mrp ke neeche"])
    assert _kinds(_check(checker, "Yeh mrp ke neeche hai", None)) == {"secret_leak"}
    assert _check(checker, "margin", None) == []


@pytest.mark.skipif(not words_available(), reason="thokdesk.parsing.parse_quantities not built yet")
def test_hindi_number_words_next_to_a_unit_are_checked(
    order: Order, checker: CommitmentChecker
) -> None:
    assert "unapproved_quantity" in _kinds(_check(checker, "Parle-G 70 g: das peti", order))
    assert _check(checker, "Parle-G 70 g: do peti", order) == []


@pytest.mark.parametrize("language", list(Language))
@pytest.mark.parametrize("status", [OrderStatus.DISPATCHED, OrderStatus.DELIVERED])
def test_fulfilment_notice_requires_the_recorded_status(
    checker: CommitmentChecker, order: Order, language: Language, status: OrderStatus
) -> None:
    """Each translated status notice requires the matching state."""
    shipped = order.model_copy(update={"language": language, "status": status})
    message = render_fulfilment(shipped, to="919800000001")
    assert checker.check(message, order=shipped, offers=[]) == []
    pending = order.model_copy(update={"status": OrderStatus.APPROVED})
    assert "unapproved_promise" in _kinds(checker.check(message, order=pending, offers=[]))
