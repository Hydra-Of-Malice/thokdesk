"""Decide whether a message is Hindi (Devanagari), Hinglish (Roman Hindi) or English.

Replies go out in the same language, so a wrong call is visible to the shop owner. The rule:

* mostly Devanagari letters -> ``HINDI``;
* Roman letters with at least one Hindi cue word ("bhaiya", "peti", "dhai", "chahiye") ->
  ``HINGLISH``; a mixed-script message goes to whichever script has more letters;
* otherwise ``ENGLISH`` (also for messages with no letters at all).
"""

from __future__ import annotations

from thokdesk.domain.enums import Language, Script
from thokdesk.parsing.text import detect_script, normalize
from thokdesk.parsing.tokens import fold, tokenize

_ROMAN_HINDI_NUMBERS = (
    "ek do teen chaar char paanch panch chhe chheh saat aath nau das dus gyarah barah terah "
    "chaudah pandrah solah satrah atharah unnees bees ikkees baees teyees chaubees pachees "
    "chhabbees sattaees atthaees untees tees battees chhattees chaalees chalis pachaas pachas "
    "saath sattar assi nabbe sau hazaar hazar lakh dedh dhai dhaai sawa saade paune aadha adha "
    "paav pav"
)
_ROMAN_HINDI_WORDS = (
    "bhaiya bhaiyya bhai bhej bhejo bhejna bhejdo bhijwa dena dedo dijiye chahiye chaiye "
    "karo kardo kar aur bhi wala wali wale hai hain nahi nahin haan theek thik sahi kitna kitne "
    "kya kal aaj abhi jaldi lagao lagana paisa paise mat mein ka ki ke ko se tak accha achha "
    "ji sab kuch wahi pichhli pichli baar lena lunga dunga milega rakh rakhna daal sasta "
    "mehenga zyada jyada namaste namaskar dukaan maal udhaar yaar kab kaise kaisa kyun mujhe "
    "hume humein aap aapka tum mera hamara diya kiya gaya hua raha rahe hoga peti petti dabba "
    "dibba ladi darjan katta bori nag khula ne bola bol tha thi denge doge karenge lenge "
    "milenge hoga kaha rahi kyunki lekin magar agar batao bata bataiye bhaiyya"
)
_HINDI_CUES: frozenset[str] = frozenset(
    fold(word) for word in f"{_ROMAN_HINDI_NUMBERS} {_ROMAN_HINDI_WORDS}".split()
) - {fold("do")}  # "do" is also English


def _devanagari_share(text: str) -> float:
    deva = sum(1 for ch in text if "ऀ" <= ch <= "ॿ" and ch.isalpha())
    latin = sum(1 for ch in text if ch.isascii() and ch.isalpha())
    return deva / (deva + latin) if deva + latin else 0.0


def detect_language(text: str) -> Language:
    """``HINDI`` if mostly Devanagari, ``ENGLISH`` if no Hindi cues, else ``HINGLISH``."""
    script = detect_script(text)
    if script is Script.DEVANAGARI:
        return Language.HINDI
    if script is Script.MIXED:
        return Language.HINDI if _devanagari_share(text) >= 0.5 else Language.HINGLISH
    if script is Script.UNKNOWN:
        return Language.ENGLISH
    keys = {token.key for token in tokenize(normalize(text)) if token.is_word}
    return Language.HINGLISH if keys & _HINDI_CUES else Language.ENGLISH
