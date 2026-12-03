"""Hand-written phrase lists for the eval sets.

* ``AMBIGUOUS_PHRASES``: family- or brand-level names that fit several SKUs, with the SKUs they
  fit and whether a shop's history may legitimately resolve them. Generic category phrases
  ("atta 5 kg") are never resolved by history alone.
* ``LEARNED_CROSS``: what one shop's slang could mean for any other shop.
* ``OUT_OF_CATALOGUE``: products the distributor does not stock, including brand collisions
  (Maggi ketchup, Colgate toothbrush) that look close to catalogue items.
"""

from __future__ import annotations

_PARLEG = ["BIS-PARLEG-5", "BIS-PARLEG-10", "BIS-PARLEG-20"]
_MAGGI_MASALA = [
    "NDL-MAGGI-MASALA-70",
    "NDL-MAGGI-MASALA-140",
    "NDL-MAGGI-MASALA-280",
    "NDL-MAGGI-MASALA-840",
]
_MAGGI = [*_MAGGI_MASALA, "NDL-MAGGI-ATTA-75", "NDL-MAGGI-CHICKEN-71"]
_SURF = ["DET-SURFEXCEL-EW-500", "DET-SURFEXCEL-EW-1KG"]
_KURKURE_MASALA = ["SNK-KURKURE-MASALA-5", "SNK-KURKURE-MASALA-10", "SNK-KURKURE-MASALA-20"]
_FORTUNE_OIL = [
    "OIL-FORTUNE-SOY-1L",
    "OIL-FORTUNE-SOY-5L",
    "OIL-FORTUNE-SOY-15L",
    "OIL-FORTUNE-MUSTARD-1L",
    "OIL-FORTUNE-MUSTARD-5L",
    "OIL-FORTUNE-SUNFLOWER-1L",
]
_TATA_TEA = [
    "TEA-TATA-PREMIUM-250",
    "TEA-TATA-PREMIUM-500",
    "TEA-TATA-PREMIUM-1KG",
    "TEA-TATA-AGNI-250",
]
_COLGATE = [
    "TPS-COLGATE-ST-10",
    "TPS-COLGATE-ST-100",
    "TPS-COLGATE-ST-200",
    "TPS-COLGATE-MAXFRESH-80",
]
_DETTOL = [
    "SOP-DETTOL-ORIGINAL-75",
    "SOP-DETTOL-ORIGINAL-125",
    "SOP-DETTOL-COOL-75",
    "SOP-DETTOL-COOL-125",
]
_DAIRY_MILK = ["CHO-DAIRYMILK-10", "CHO-DAIRYMILK-20", "CHO-DAIRYMILK-40"]
_THUMSUP = ["BEV-THUMSUP-250", "BEV-THUMSUP-750", "BEV-THUMSUP-2250"]
_LIFEBUOY = ["SOP-LIFEBUOY-10", "SOP-LIFEBUOY-100"]
_HALDIRAM_BHUJIA = ["SNK-HALDIRAM-BHUJIA-200", "SNK-HALDIRAM-BHUJIA-400", "SNK-HALDIRAM-BHUJIA-1KG"]
_AASHIRVAAD = ["STP-AASHIRVAAD-ATTA-5KG", "STP-AASHIRVAAD-ATTA-10KG"]
_CLINIC = ["SHP-CLINICPLUS-1", "SHP-CLINICPLUS-2"]
_MUSTARD_OIL = [
    "OIL-FORTUNE-MUSTARD-1L",
    "OIL-FORTUNE-MUSTARD-5L",
    "OIL-DHARA-MUSTARD-1L",
    "OIL-PATANJALI-MUSTARD-1L",
]
_LAYS_MAGIC = ["SNK-LAYS-MAGIC-10", "SNK-LAYS-MAGIC-20"]

# (phrase, SKUs it fits, may a shop's history resolve it?)
AMBIGUOUS_PHRASES: tuple[tuple[str, list[str], bool], ...] = (
    ("parle g", _PARLEG, True),
    ("parle ji biscuit", _PARLEG, True),
    ("पारले जी", _PARLEG, True),
    ("maggi masala", _MAGGI_MASALA, True),
    ("मैगी मसाला", _MAGGI_MASALA, True),
    ("maggi", _MAGGI, True),
    ("मैगी", _MAGGI, True),
    ("surf excel", _SURF, True),
    ("सर्फ एक्सेल", _SURF, True),
    ("surf", _SURF, False),
    ("kurkure masala", _KURKURE_MASALA, True),
    ("kurkure 10 wala", ["SNK-KURKURE-MASALA-10", "SNK-KURKURE-CHILLI-10"], True),
    ("lays magic masala", _LAYS_MAGIC, True),
    ("lays 10 wala", ["SNK-LAYS-CLASSIC-10", "SNK-LAYS-MAGIC-10", "SNK-LAYS-CREAMONION-10"], True),
    ("लेज़ 20 वाला", ["SNK-LAYS-CLASSIC-20", "SNK-LAYS-MAGIC-20"], True),
    ("fortune soyabean", ["OIL-FORTUNE-SOY-1L", "OIL-FORTUNE-SOY-5L", "OIL-FORTUNE-SOY-15L"], True),
    (
        "fortune 1 litre",
        ["OIL-FORTUNE-SOY-1L", "OIL-FORTUNE-MUSTARD-1L", "OIL-FORTUNE-SUNFLOWER-1L"],
        True,
    ),
    ("fortune 5 litre", ["OIL-FORTUNE-SOY-5L", "OIL-FORTUNE-MUSTARD-5L"], True),
    ("fortune tel", _FORTUNE_OIL, True),
    ("tata tea premium", _TATA_TEA[:3], True),
    ("tata chai", _TATA_TEA, True),
    ("टाटा चाय", _TATA_TEA, True),
    ("red label", ["TEA-REDLABEL-250", "TEA-REDLABEL-500"], True),
    ("colgate", _COLGATE, True),
    ("कोलगेट", _COLGATE, True),
    ("colgate strong teeth", _COLGATE[:3], True),
    ("dettol sabun", _DETTOL, True),
    ("dettol neela sabun", _DETTOL[2:], True),
    ("dettol original", _DETTOL[:2], True),
    ("lux sabun", ["SOP-LUX-10", "SOP-LUX-100"], True),
    ("lifebuoy", _LIFEBUOY, True),
    ("लाइफबॉय", _LIFEBUOY, True),
    ("santoor sabun", ["SOP-SANTOOR-SANDAL-100", "SOP-SANTOOR-WHITE-100"], True),
    ("dairy milk", _DAIRY_MILK, True),
    ("डेरी मिल्क", _DAIRY_MILK, True),
    ("5 star", ["CHO-5STAR-5", "CHO-5STAR-10"], True),
    ("kitkat", ["CHO-KITKAT-10", "CHO-KITKAT-20"], True),
    ("munch chocolate", ["CHO-MUNCH-5", "CHO-MUNCH-10"], True),
    ("thums up", _THUMSUP, True),
    ("थम्स अप", _THUMSUP, True),
    ("coke", ["BEV-COKE-750", "BEV-COKE-2250"], True),
    ("frooti", ["BEV-FROOTI-10", "BEV-FROOTI-600"], True),
    ("maaza", ["BEV-MAAZA-250", "BEV-MAAZA-600"], True),
    ("haldiram bhujia", _HALDIRAM_BHUJIA, True),
    ("bhujia 1 kg", ["SNK-HALDIRAM-BHUJIA-1KG", "SNK-BIKAJI-BHUJIA-1KG"], False),
    ("bikaji bhujia", ["SNK-BIKAJI-BHUJIA-200", "SNK-BIKAJI-BHUJIA-1KG"], True),
    ("aashirvaad atta", _AASHIRVAAD, True),
    ("आशीर्वाद आटा", _AASHIRVAAD, True),
    ("fortune atta", ["STP-FORTUNE-ATTA-5KG", "STP-FORTUNE-ATTA-10KG"], True),
    ("atta 5 kg", ["STP-AASHIRVAAD-ATTA-5KG", "STP-FORTUNE-ATTA-5KG"], False),
    ("india gate basmati", ["STP-INDIAGATE-CLASSIC-1KG", "STP-INDIAGATE-CLASSIC-5KG"], True),
    ("fortune besan", ["STP-FORTUNE-BESAN-500", "STP-FORTUNE-BESAN-1KG"], True),
    ("besan 500 gram", ["STP-FORTUNE-BESAN-500", "STP-RAJDHANI-BESAN-500"], False),
    ("madhur chini", ["SUG-MADHUR-1KG", "SUG-MADHUR-5KG"], True),
    ("chini 1 kg", ["SUG-MADHUR-1KG", "SUG-DHAMPURE-1KG"], False),
    ("clinic plus", _CLINIC, True),
    ("क्लिनिक प्लस", _CLINIC, True),
    ("sunsilk", ["SHP-SUNSILK-BLACK-2", "SHP-SUNSILK-PINK-2"], True),
    (
        "shampoo 2 rupay wala",
        [
            "SHP-CLINICPLUS-2",
            "SHP-SUNSILK-BLACK-2",
            "SHP-SUNSILK-PINK-2",
            "SHP-HEADSHOULDERS-2",
            "SHP-PANTENE-2",
        ],
        False,
    ),
    ("pepsodent", ["TPS-PEPSODENT-100", "TPS-PEPSODENT-150"], True),
    ("closeup", ["TPS-CLOSEUP-80", "TPS-CLOSEUP-150"], True),
    ("dabur red", ["TPS-DABURRED-100", "TPS-DABURRED-200"], True),
    ("vim bar", ["DET-VIMBAR-10", "DET-VIMBAR-200"], True),
    ("wheel", ["DET-WHEEL-1KG", "DET-WHEEL-500", "DET-WHEELBAR-10"], True),
    ("tide", ["DET-TIDE-PLUS-1KG", "DET-TIDE-PLUS-500"], True),
    ("good day butter", ["BIS-GOODDAY-BUTTER-10", "BIS-GOODDAY-BUTTER-30"], True),
    ("good day", ["BIS-GOODDAY-BUTTER-10", "BIS-GOODDAY-BUTTER-30", "BIS-GOODDAY-CASHEW-10"], True),
    ("marie 10 wala", ["BIS-MARIEGOLD-10", "BIS-MARIELIGHT-10"], True),
    ("marie gold", ["BIS-MARIEGOLD-10", "BIS-MARIEGOLD-30"], True),
    ("oreo", ["BIS-OREO-10", "BIS-OREO-30"], True),
    ("bourbon", ["BIS-BOURBON-10", "BIS-BOURBON-30"], True),
    ("mangaldeep", ["AGB-MANGALDEEP-SANDAL-10", "AGB-MANGALDEEP-SANDAL-30"], True),
    ("cycle agarbatti", ["AGB-CYCLE-3IN1-10", "AGB-CYCLE-WOODS-50"], True),
    ("saffola gold", ["OIL-SAFFOLA-GOLD-1L", "OIL-SAFFOLA-GOLD-5L"], True),
    ("biscuit 5 wala", ["BIS-PARLEG-5", "BIS-TIGER-5"], False),
    ("chocolate 5 wala", ["CHO-5STAR-5", "CHO-MUNCH-5", "CHO-PERK-5"], False),
)

# What another shop's learned slang could mean for everyone else.
LEARNED_CROSS: dict[str, list[str]] = {
    "pila maggi": _MAGGI_MASALA,
    "hara sabun": ["SOP-CINTHOL-LIME-100", "SOP-GODREJNO1-10"],
    "laal sabun": _LIFEBUOY,
    "लाल साबुन": _LIFEBUOY,
    "kachi ghani": _MUSTARD_OIL,
    "sarson ka tel": _MUSTARD_OIL,
    "neela lays": _LAYS_MAGIC,
    "blue lays": _LAYS_MAGIC,
}

# Not stocked. Phrases starting with a capital letter are written as English.
OUT_OF_CATALOGUE: tuple[str, ...] = (
    "amul butter 100 gram",
    "amul taaza doodh",
    "mother dairy dahi",
    "maggi ketchup",
    "maggi masala-e-magic",
    "colgate toothbrush",
    "surf excel matic liquid",
    "dettol handwash",
    "harpic",
    "lizol",
    "good knight refill",
    "all out machine",
    "odonil",
    "vicks vaporub",
    "eno sachet",
    "bournvita 500 gram",
    "horlicks",
    "nescafe classic",
    "bru coffee",
    "kissan jam",
    "tata sampann chana dal",
    "fortune rice bran oil",
    "dabur honey",
    "patanjali ghee",
    "amul ghee 1 litre",
    "kaju 500 gram",
    "khula jeera",
    "maachis",
    "mombatti",
    "pears sabun",
    "medimix",
    "vaseline",
    "sensodyne",
    "head and shoulders 180 ml bottle",
    "thums up can",
    "aashirvaad multigrain atta",
    "woh naya shampoo jo tv pe aa raha hai",
    "अमूल बटर",
    "हार्पिक",
    "बोर्नविटा",
    "माचिस",
    "देसी घी",
    "काजू",
    "Nutella",
    "Kellogg's Corn Flakes",
    "Dettol liquid 500 ml",
    "Lifebuoy handwash refill",
)
