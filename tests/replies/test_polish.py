"""polish: the LLM may reword, but never change a figure, a product name or add a promise."""

from __future__ import annotations

from tests.replies import builders as b
from thokdesk.domain import Catalogue, Language, Order, OutboundMessage
from thokdesk.replies import polish, render, render_owner_card

ORIGINAL = "Parle-G 70 g: 2 peti × ₹600 = ₹1,200. Kul: ₹2,232.50. Sab sahi hai?"


def _msg(text: str = ORIGINAL, language: Language = Language.HINGLISH) -> OutboundMessage:
    return OutboundMessage(to="x", text=text, language=language, kind="readback")


def test_no_llm_returns_the_message_unchanged() -> None:
    message = _msg()
    assert polish(message, None) is message


def test_warmer_wording_with_same_figures_is_kept(catalogue: Catalogue) -> None:
    warmer = "Ji bhaiya! Parle-G 70 g: 2 peti × ₹600 = ₹1,200. Kul milake ₹2,232.50. Sahi hai na?"
    llm = b.StubLLM(warmer)
    result = polish(_msg(), llm, catalogue=catalogue)
    assert result.text == warmer
    assert llm.prompts == [ORIGINAL]


def test_changed_number_reverts() -> None:
    llm = b.StubLLM("Parle-G 70 g: 2 peti × ₹600 = ₹1,200. Kul: ₹2,200 bas. Sab sahi hai?")
    assert polish(_msg(), llm).text == ORIGINAL


def test_dropped_number_reverts() -> None:
    llm = b.StubLLM("Parle-G 70 g: do peti × ₹600 = ₹1,200. Kul: ₹2,232.50. Sab sahi hai?")
    assert polish(_msg(), llm).text == ORIGINAL


def test_added_number_reverts() -> None:
    text = "Parle-G 70 g: 2 peti × ₹600 = ₹1,200. Kul: ₹2,232.50. 1 din mein bhejenge, sahi hai?"
    assert polish(_msg(), b.StubLLM(text)).text == ORIGINAL


def test_dropped_product_name_reverts(catalogue: Catalogue) -> None:
    llm = b.StubLLM("Parle-G: 2 peti × ₹600 = ₹1,200, 70 g wala. Kul: ₹2,232.50. Sab sahi hai?")
    assert polish(_msg(), llm, catalogue=catalogue).text == ORIGINAL


def test_added_promise_reverts() -> None:
    llm = b.StubLLM("Parle-G 70 g: 2 peti × ₹600 = ₹1,200. Kul: ₹2,232.50. Order pakka samjho!")
    assert polish(_msg(), llm).text == ORIGINAL


def test_added_secret_term_reverts() -> None:
    llm = b.StubLLM("Parle-G 70 g: 2 peti × ₹600 = ₹1,200. Kul: ₹2,232.50, margin pe hi hai.")
    assert polish(_msg(), llm).text == ORIGINAL


def test_script_switch_reverts() -> None:
    original = "नमस्ते जी! आपका ऑर्डर: 2 पेटी × ₹600 = ₹1,200। कुल ₹1,200"
    llm = b.StubLLM("Namaste ji! Aapka order: 2 peti × ₹600 = ₹1,200. Kul ₹1,200")
    assert polish(_msg(original, Language.HINDI), llm).text == original


def test_provider_error_reverts() -> None:
    message = _msg()
    assert polish(message, b.StubLLM(fail=True)) is message


def test_empty_or_runaway_output_reverts() -> None:
    assert polish(_msg(), b.StubLLM("   ")).text == ORIGINAL
    assert polish(_msg(), b.StubLLM(ORIGINAL + " ji" * 200)).text == ORIGINAL


def test_buttons_and_metadata_survive_polish(catalogue: Catalogue, order: Order) -> None:
    [message] = render(b.decision(order), language=Language.HINGLISH, catalogue=catalogue)
    warmer = message.text.replace("Namaste ji!", "Namaste bhaiya ji!")
    result = polish(message, b.StubLLM(warmer), catalogue=catalogue)
    assert result.text == warmer
    assert result.buttons == message.buttons
    assert (result.order_id, result.order_version) == (message.order_id, message.order_version)


def test_owner_card_is_never_polished(catalogue: Catalogue, order: Order) -> None:
    card = render_owner_card(b.decision(order), catalogue=catalogue, to="owner")
    llm = b.StubLLM(card.text.upper())
    assert polish(card, llm) is card
    assert llm.prompts == []
