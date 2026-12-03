"""Lexicon of Hindi, Hinglish and English number words (0-100, scales and fractions).

Hindustani numbers 11-99 are irregular, so every value is listed. Roman spellings include the
common by-ear variants; ``tokens.fold`` absorbs vowel-length and doubled-letter differences, so
only genuinely different spellings need listing. The tables are folded once at import, and a
spelling that folds onto two different values raises ``ValueError`` (a guard against typos).
"""

from __future__ import annotations

from decimal import Decimal

from thokdesk.parsing.tokens import fold

# value -> (Roman spellings, Devanagari spellings)
_CARDINALS: dict[int, tuple[str, str]] = {
    0: ("shunya sunya zero", "शून्य"),
    1: ("ek ik one", "एक"),
    2: ("do two", "दो"),
    3: ("teen tin tinn three", "तीन"),
    4: ("chaar char four", "चार"),
    5: ("paanch panch panj five", "पांच पाँच"),
    6: ("chhe chhah chheh chhey chah six", "छह छः छे छै"),
    7: ("saat seven", "सात"),
    8: ("aath ath eight", "आठ"),
    9: ("nau nine", "नौ"),
    10: ("das dus dass ten", "दस"),
    11: ("gyarah gyara gyaarah gyarha igyarah eleven", "ग्यारह"),
    12: ("barah baarah bara barha twelve", "बारह"),
    13: ("terah tera tehra thirteen", "तेरह"),
    14: ("chaudah chauda chaudha chodah choudah chouda fourteen", "चौदह"),
    15: ("pandrah pandra pandhra pundrah fifteen", "पंद्रह पन्द्रह"),
    16: ("solah sola solha sixteen", "सोलह"),
    17: ("satrah satra sattrah seventeen", "सत्रह"),
    18: ("atharah athara attharah athrah eighteen", "अठारह"),
    19: ("unnees unnis unees unis unnish nineteen", "उन्नीस"),
    20: ("bees bis twenty", "बीस"),
    21: ("ikkees ikkis ikis", "इक्कीस"),
    22: ("baees bais baaees baais", "बाईस"),
    23: ("teyees teis teyis", "तेईस"),
    24: ("chaubees chaubis chobis chaubbis", "चौबीस"),
    25: ("pachees pachchees pachis pacchis pachhis", "पच्चीस"),
    26: ("chhabbees chhabbis chabbis chhabis", "छब्बीस"),
    27: ("sattaees sattais satais sattayis", "सत्ताईस"),
    28: ("atthaees atthais athais athaees atthayis", "अट्ठाईस अठ्ठाईस"),
    29: ("untees untis unatis", "उनतीस"),
    30: ("tees tis thirty", "तीस"),
    31: ("iktees iktis ikattis ikatis", "इकतीस इकत्तीस"),
    32: ("battees battis batis", "बत्तीस"),
    33: ("taintees taintis tetis taitis tentis", "तैंतीस"),
    34: ("chauntees chauntis chontis chautis", "चौंतीस"),
    35: ("paintees paintis pentis paitis", "पैंतीस"),
    36: ("chhattees chhattis chattis chhatis", "छत्तीस"),
    37: ("saintees saintis sentis saitis", "सैंतीस"),
    38: ("adtees adtis artis artees adhtis", "अड़तीस"),
    39: ("untaalees untalis unchalis", "उनतालीस"),
    40: ("chaalees chalis chaalis forty", "चालीस"),
    41: ("iktaalees iktalis", "इकतालीस"),
    42: ("bayaalees bayalis byalis", "बयालीस"),
    43: ("taintaalees taintalis tetalis", "तैंतालीस"),
    44: ("chavaalees chavalis chauvalis", "चवालीस चौवालीस"),
    45: ("paintaalees paintalis pentalis", "पैंतालीस"),
    46: ("chhiyaalees chhiyalis chiyalis", "छियालीस"),
    47: ("saintaalees saintalis sentalis", "सैंतालीस"),
    48: ("adtaalees adtalis artalis", "अड़तालीस"),
    49: ("unchaas unchas unanchas", "उनचास"),
    50: ("pachaas pachas fifty", "पचास"),
    51: ("ikyaavan ikyavan ikyawan", "इक्यावन"),
    52: ("baavan bavan", "बावन"),
    53: ("tirepan tirpan trepan", "तिरपन"),
    54: ("chauvan chowan chauwan", "चौवन"),
    55: ("pachpan", "पचपन"),
    56: ("chhappan chappan chhapan", "छप्पन"),
    57: ("sattaavan sattavan satavan", "सत्तावन"),
    58: ("atthaavan atthavan athavan", "अट्ठावन"),
    59: ("unsath unsaath unsaanth", "उनसठ"),
    60: ("saath sath saanth sixty", "साठ"),
    61: ("iksath iksaath eksath", "इकसठ"),
    62: ("baasath basath", "बासठ"),
    63: ("tirsath tirasath tresath", "तिरसठ"),
    64: ("chaunsath chausath chonsath", "चौंसठ"),
    65: ("painsath pensath", "पैंसठ"),
    66: ("chhiyaasath chhiyasath chiyasath", "छियासठ"),
    67: ("sadsath sarsath sadasath", "सड़सठ"),
    68: ("adsath arsath", "अड़सठ"),
    69: ("unhattar unhatar", "उनहत्तर"),
    70: ("sattar seventy", "सत्तर"),
    71: ("ikhattar ikahattar", "इकहत्तर"),
    72: ("bahattar bahatar", "बहत्तर"),
    73: ("tihattar tihatar", "तिहत्तर"),
    74: ("chauhattar chohattar", "चौहत्तर"),
    75: ("pachhattar pachattar", "पचहत्तर"),
    76: ("chhihattar chihattar", "छिहत्तर"),
    77: ("satahattar sathattar", "सतहत्तर"),
    78: ("athhattar athattar", "अठहत्तर"),
    79: ("unyaasi unasi unnasi", "उनासी उन्यासी"),
    80: ("assi asi ussi eighty", "अस्सी"),
    81: ("ikyaasi ikyasi ikkasi", "इक्यासी"),
    82: ("bayaasi bayasi byasi", "बयासी"),
    83: ("tiraasi tirasi", "तिरासी"),
    84: ("chauraasi chaurasi chorasi", "चौरासी"),
    85: ("pachaasi pachasi", "पचासी"),
    86: ("chhiyaasi chhiyasi chiyasi", "छियासी"),
    87: ("sattaasi sattasi satasi", "सत्तासी"),
    88: ("atthaasi atthasi athasi", "अट्ठासी"),
    89: ("navaasi navasi nawasi", "नवासी"),
    90: ("nabbe nabe nabbey ninety", "नब्बे"),
    91: ("ikyaanave ikyanve ikyanave", "इक्यानवे"),
    92: ("baanave banave baanve banve", "बानवे"),
    93: ("tiraanave tiranve tiranave", "तिरानवे"),
    94: ("chauraanave chauranve chauranave", "चौरानवे"),
    95: ("pachaanave pachanve pachanave", "पचानवे"),
    96: ("chhiyaanave chhiyanve chiyanve", "छियानवे"),
    97: ("sattaanave sattanve sattanave", "सत्तानवे"),
    98: ("atthaanave atthanve athanve", "अट्ठानवे"),
    99: ("ninyaanave ninyanve ninyanave", "निन्यानवे"),
    100: ("sau hundred", "सौ"),
}

# Multipliers that follow a head number: "do sau" = 200, "dedh hazaar" = 1500.
_SCALES: dict[int, tuple[str, str]] = {
    100: ("sau hundred", "सौ"),
    1000: ("hazaar hazar hajaar hajar hazzar thousand", "हज़ार हजार"),
    100000: ("lakh laakh lac lakhs", "लाख"),
}

# Stand-alone fractions.
_FRACTIONS: dict[str, tuple[str, str]] = {
    "1.5": ("dedh derh dedhh", "डेढ़ डेढ"),
    "2.5": ("dhai dhaai dhaee dhayi adhai", "ढाई अढ़ाई"),
    "0.5": ("aadha aadhi aadhe adha adhi adhe half", "आधा आधी आधे"),
    "0.25": ("paav pav pao pau paw quarter", "पाव पौआ"),
}

# Prefixes that modify the next number: sawa X = X + 1/4, saade X = X + 1/2, paune X = X - 1/4.
_PREFIXES: dict[str, tuple[str, str]] = {
    "0.25": ("sawa sava swa", "सवा"),
    "0.5": ("saade sade saadhe sadhe saarhe", "साढ़े साढे"),
    "-0.25": ("paune pone paone pauney", "पौने"),
}

# Surface forms that are numbers only when a unit word follows ("saath packet" = 60 packets),
# because the same spelling is an everyday word: saath/sath "with", tera "your", bara "big",
# tin a container, pav/pao "bread".
RISKY_NUMBER_WORDS: frozenset[str] = frozenset(
    {"saath", "sath", "tin", "tera", "bara", "baara", "pav", "paav", "pao", "pau", "paw"}
)

# Possessives before "saath" that make it the postposition "with" ("iske saath").
_POSSESSIVES = "ke ki ka kay iske uske inke unke sabke hamare humare aapke apne mere tere"
SAATH_POSSESSIVES: frozenset[str] = frozenset(fold(word) for word in _POSSESSIVES.split())


def _build(table: dict[str, tuple[str, str]], kind: str) -> dict[str, Decimal]:
    out: dict[str, Decimal] = {}
    for value_text, (roman, deva) in table.items():
        value = Decimal(value_text)
        for spelling in (*roman.split(), *deva.split()):
            key = fold(spelling)
            if key in out and out[key] != value:
                raise ValueError(f"{kind}: {spelling!r} folds onto two values")
            out[key] = value
    return out


CARDINALS: dict[str, Decimal] = _build(
    {str(value): spellings for value, spellings in _CARDINALS.items()}, "cardinal"
)
SCALES: dict[str, Decimal] = _build(
    {str(value): spellings for value, spellings in _SCALES.items()}, "scale"
)
FRACTIONS: dict[str, Decimal] = _build(_FRACTIONS, "fraction")
PREFIXES: dict[str, Decimal] = _build(_PREFIXES, "prefix")

# English "two" vs Hindi "do" is fine; "do" as a verb is handled in ``numbers``.
DO_WORDS: frozenset[str] = frozenset({fold("do"), fold("दो")})
