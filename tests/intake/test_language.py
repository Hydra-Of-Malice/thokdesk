"""Reply-language detection from script and Hindi cue words."""

from __future__ import annotations

import pytest

from thokdesk.domain.enums import Language
from thokdesk.intake import language_of


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("मुझे दो पेटी मैगी चाहिए", Language.HINDI),
        ("मुझे Maggi दो पेटी चाहिए", Language.HINDI),  # Saaras codemix output
        ("2 peti Maggi bhej do", Language.HINGLISH),
        ("Maggi kitne ka hai?", Language.HINGLISH),
        ("Maggi 2 cases, Parle-G 5 cases, Surf Excel 1 case पेटी", Language.HINGLISH),
        ("Please send 2 cases of Maggi", Language.ENGLISH),
        ("PO-2211 Maggi Masala 70g x 2 case", Language.ENGLISH),
        ("👍", Language.HINGLISH),
        ("", Language.HINGLISH),
    ],
)
def test_language_of(text: str, expected: Language) -> None:
    assert language_of(text) is expected


def test_default_applies_only_without_letters() -> None:
    assert language_of("120", default=Language.HINDI) is Language.HINDI
    assert language_of("send 120", default=Language.HINDI) is Language.ENGLISH
