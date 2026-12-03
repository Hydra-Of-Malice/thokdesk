"""Which language and script to reply in, decided from the text a person sent or spoke.

Built on :func:`thokdesk.parsing.detect_script`:

* Devanagari, or mixed with at least 20 % Devanagari letters → ``HINDI`` (reply in Devanagari).
  Saaras ``codemix`` transcripts ("मुझे Maggi दो पेटी") land here.
* Latin with a Hindi cue word ("bhej do", "peti", "kitna") or any Devanagari letter →
  ``HINGLISH`` (reply in Roman Hindi).
* Latin without cues → ``ENGLISH``.
* No letters at all (digits, emoji) → the caller's default, ``HINGLISH`` unless given.
"""

from __future__ import annotations

import re

from thokdesk.domain.enums import Language, Script
from thokdesk.parsing import detect_script

_CUE_WORDS = (
    "aadha aaj abhi accha acha aur bhai bhaiya bhaiyya bhej bhejna bhejo bhejdo bori chahiye "
    "chaiye dabba darjan de dedh dedo dena dhai diya ek hai hain haan hazaar hoga jaldi ji ka "
    "kal kar kardo karo katta ke kitna kitne ki kya ladi lagao liya maal mein nahi nahin "
    "namaste paanch panch paune peti rupay rupaye rupye saade saamaan samaan sasta sau sawa "
    "shukriya teen theek thik wala wale wali"
)
HINDI_CUES = frozenset(_CUE_WORDS.split())
"""Roman-script words that mark a message as Hindi rather than English."""
_WORD_RE = re.compile(r"[a-z]+")
_DEVANAGARI_RE = re.compile(f"[{chr(0x0900)}-{chr(0x097F)}]")  # the Devanagari block


def language_of(text: str, *, default: Language = Language.HINGLISH) -> Language:
    """The reply language for ``text`` (see the module docstring for the rules)."""
    script = detect_script(text)
    if script in (Script.DEVANAGARI, Script.MIXED):
        return Language.HINDI
    if script is Script.UNKNOWN:
        return default
    if _DEVANAGARI_RE.search(text) or any(w in HINDI_CUES for w in _WORD_RE.findall(text.lower())):
        return Language.HINGLISH
    return Language.ENGLISH
