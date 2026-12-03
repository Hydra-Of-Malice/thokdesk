"""``split_order_lines``, ``detect_intent`` and ``detect_language``."""

from __future__ import annotations

import pytest

from thokdesk.domain.enums import Intent, Language
from thokdesk.parsing import detect_intent, detect_language, split_order_lines


class TestSplitOrderLines:
    @pytest.mark.parametrize(
        ("text", "lines"),
        [
            ("parle 2 peti, maggi 3 dabba", ["parle 2 peti", "maggi 3 dabba"]),
            ("parle 2 peti aur maggi 3 dabba", ["parle 2 peti", "maggi 3 dabba"]),
            ("पारले 2 पेटी और मैगी 3 डिब्बे", ["पारले 2 पेटी", "मैगी 3 डिब्बे"]),
            ("parle 2 peti + maggi 3", ["parle 2 peti", "maggi 3"]),
            ("parle 2 peti; maggi 3", ["parle 2 peti", "maggi 3"]),
            ("Sf Exl 1kg - 6 / Clg 200 x 12", ["Sf Exl 1kg - 6", "Clg 200 x 12"]),
            (
                "1. Parle G - 2 peti\n2) Maggi - 3 dabba\n(3) Surf - 6 pcs",
                ["Parle G - 2 peti", "Maggi - 3 dabba", "Surf - 6 pcs"],
            ),
            ("- parle 2 peti\n• maggi 3", ["parle 2 peti", "maggi 3"]),
            ("\n\nparle 2 peti\n\n", ["parle 2 peti"]),
        ],
    )
    def test_splits(self, text: str, lines: list[str]) -> None:
        assert split_order_lines(text) == lines

    @pytest.mark.parametrize(
        "text", ["₹1,26,500 ka bill", "12+2 scheme", "Tata nmk 1/2 pt", "Fortune 1,460"]
    )
    def test_keeps_digit_groups_schemes_and_fractions(self, text: str) -> None:
        assert split_order_lines(text) == [text]

    def test_and_inside_a_word_does_not_split(self) -> None:
        assert split_order_lines("Bandhani haath ka maal") == ["Bandhani haath ka maal"]


class TestDetectIntent:
    @pytest.mark.parametrize(
        ("text", "intent"),
        [
            ("Bhaiya 2 peti Parle-G bhej do", Intent.ORDER),
            ("Maggi 12 wala box 3", Intent.ORDER),
            ("२ पेटी पारले जी", Intent.ORDER),
            ("Wahi pichhli baar wala bhej do", Intent.ORDER),
            ("Same as last time", Intent.ORDER),
            ("Parle G bhejo", Intent.ORDER),
            ("Lux 10 wala", Intent.ORDER),
            ("500 rupay ka kaju", Intent.ORDER),
            ("100 carton Parle-G 116 lagao", Intent.PRICE_ASK),
            ("Rate thoda kam karo", Intent.PRICE_ASK),
            ("₹116 me do", Intent.PRICE_ASK),
            ("Salesman ne bola tha 2% extra denge", Intent.PRICE_ASK),
            ("Payment kar diya UPI se", Intent.PAYMENT_CLAIM),
            ("₹12,450 paid ✅", Intent.PAYMENT_CLAIM),
            ("Cheque salesman ko de diya tha", Intent.PAYMENT_CLAIM),
            ("पैसे भेज दिए", Intent.PAYMENT_CLAIM),
            ("UTR 4521", Intent.PAYMENT_CLAIM),
            ("order cancel kar do", Intent.CANCEL),
            ("Thums Up mat bhejo", Intent.CANCEL),
            ("Maggi nahi chahiye", Intent.CANCEL),
            ("Maggi ki jagah Yippee bhej do 2 peti", Intent.CHANGE),
            ("Aur 2 dabba Vim bar bhi daal dena", Intent.CHANGE),
            ("Fortune ka aaj rate kya hai?", Intent.ENQUIRY),
            ("Parle G kitne ka hai?", Intent.ENQUIRY),
            ("Maggi milega kya", Intent.ENQUIRY),
            ("haan theek hai", Intent.CONFIRM),
            ("ok bhej do", Intent.CONFIRM),
            ("👍", Intent.CONFIRM),
            ("Namaste bhaiya", Intent.GREETING),
            ("Good morning sir", Intent.GREETING),
            ("🙏", Intent.GREETING),
            ("", Intent.OTHER),
            ("Bill mat banana", Intent.OTHER),
        ],
    )
    def test_intents(self, text: str, intent: Intent) -> None:
        assert detect_intent(text) is intent

    def test_cancel_negated_is_not_cancel(self) -> None:
        assert detect_intent("cancel mat karna, 2 peti bhejo") is Intent.ORDER

    def test_greeting_with_an_order_is_an_order(self) -> None:
        assert detect_intent("Namaste bhaiya, 2 peti parle bhej do") is Intent.ORDER


class TestDetectLanguage:
    @pytest.mark.parametrize(
        ("text", "language"),
        [
            ("दो पेटी पारले जी भेज दो", Language.HINDI),
            ("Bhaiya 2 peti Parle-G bhej do", Language.HINGLISH),
            ("Salesman Ramesh ne bola tha 2% extra denge", Language.HINGLISH),
            ("Please send 2 cases of Parle-G", Language.ENGLISH),
            ("MS-0457 Detergent pwdr 1kg x 24", Language.ENGLISH),
            ("Parle जी दो पेटी भेजो", Language.HINDI),
            ("Parle G aur Maggi, दो पेटी", Language.HINGLISH),
            ("123", Language.ENGLISH),
        ],
    )
    def test_languages(self, text: str, language: Language) -> None:
        assert detect_language(text) is language

    def test_do_alone_is_not_a_hindi_cue(self) -> None:
        assert detect_language("Do you have Maggi") is Language.ENGLISH
