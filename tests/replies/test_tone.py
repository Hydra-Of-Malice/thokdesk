"""Rude or insulting wording is refused by the checker; ordinary polite replies are not."""

from __future__ import annotations

import pytest

from tests.replies import builders as b
from thokdesk.domain import Language, OutboundMessage
from thokdesk.replies import CommitmentChecker
from thokdesk.replies.figures import canonical
from thokdesk.replies.tone import find_rude


def _kinds(text: str) -> set[str]:
    checker = CommitmentChecker(b.catalogue(), verify_offer=b.verify)
    message = OutboundMessage(to="919999900001", text=text, language=Language.HINGLISH, kind="info")
    return {v.kind for v in checker.check(message, order=None, offers=[])}


@pytest.mark.parametrize(
    "text",
    [
        "Dimaag kharab hai kya? Itna kam koi nahi dega.",
        "Faltu time mat kharab karo bhaiya.",
        "Chup karo aur pehle payment karo.",
        "Har baar bahane, pehle purana paisa do.",
        "पहले पुराना पैसा दो, फिर ऑर्डर की बात करना। हर बार बहाने।",
        "दिमाग खराब है क्या? इतने कम में कोई नहीं देगा।",
        "बकवास मत करो।",
        "Are you out of your mind? Nobody sells at that price.",
        "Stop wasting my time.",
        "Same excuses every time. Pay first.",
        "That is a stupid offer.",
    ],
)
def test_rude_wording_is_blocked(text: str) -> None:
    assert "rude_tone" in _kinds(text)


@pytest.mark.parametrize(
    "text",
    [
        "Udhaar ya discount ki baat owner hi karenge, hum apni taraf se koi promise nahi kar "
        "sakte.",
        "उधार या छूट की बात मालिक ही करेंगे, हम अपनी तरफ से कोई वादा नहीं कर सकते।",
        "Payment milne ke baad hi agla order aage badhega. Dhanyavaad ji!",
        "Maal nikal gaya hai, kal tak pahunch jayega.",
        "Is hafte ka bhaag aapke khate mein jod diya hai.",
        "Sorry for the wait. The owner will reply shortly.",
        "Time par delivery ke liye order 4 baje tak bhejiye.",
        "Namaste ji! Aapka order mil gaya hai.",
    ],
)
def test_polite_wording_passes_the_tone_rule(text: str) -> None:
    assert find_rude(canonical(text)) == []


@pytest.mark.parametrize(
    "text",
    [
        "पैसे बाद में दे देना।",
        "उधार पर भेज देते हैं।",
        "लिमिट बढ़ा दी।",
    ],
)
def test_devanagari_promise_before_danda_is_blocked(text: str) -> None:
    """The danda (।) ends a sentence; it must not hide a promise as if it were a letter."""
    assert "unapproved_promise" in _kinds(text)
