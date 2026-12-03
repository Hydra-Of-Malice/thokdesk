"""Section-10 edge cases (``ordering_workflow_realities.md``) rewritten against the synthetic world.

Each entry is (edge number, customer, language, message, gold lines, expected action). The
orders builder re-derives every action with the oracle and refuses to build if they disagree,
so the hand labels cannot drift from the seed data.

Cases that need several messages or external state (duplicates, edits, deletions, payment
screenshots, returns, beat routes) are out of scope for single-message scoring and are omitted.
Price asks (edges 28-33) live in the negotiation set instead.
"""

from __future__ import annotations

from thokdesk.domain import Language, OrderAction
from thokdesk.eval.datasets import GoldLine

HI, HL, EN = Language.HINDI, Language.HINGLISH, Language.ENGLISH
A, ASK, H, P = OrderAction.ACCEPT, OrderAction.ASK, OrderAction.HOLD, OrderAction.PART_FILL


def _g(sku_id: str | None = None, qty: int | None = None, issue: str | None = None) -> GoldLine:
    return GoldLine(sku_id=sku_id, qty_pieces=qty, issue=issue)


AMB, NOM, UNIT, QTY = (_g(issue="ambiguous"), _g(issue="no_match"), "unit_missing", "qty_unclear")

EDGE_CASES: tuple[tuple[int, str, Language, str, tuple[GoldLine, ...], OrderAction], ...] = (
    (
        1,
        "C001",
        HL,
        "Bhaiya 2 peti Parle-G bhej do, 5 wala\nAur Tata namak 3 peti\nFortune soya 1 litre 1 peti",
        (_g("BIS-PARLEG-5", 288), _g("SLT-TATA-SALT-1KG", 75), _g("OIL-FORTUNE-SOY-1L", 10)),
        A,
    ),
    (
        2,
        "C011",
        HL,
        "Maggi 12 wala box 3\nKurkure masala 10 wala 2 peti",
        (AMB, _g("SNK-KURKURE-MASALA-10", 120)),
        ASK,
    ),
    (
        3,
        "C012",
        HL,
        "Surf excel dedh darjan, 1 kg wala\nTide 1 kg 2 peti",
        (_g("DET-SURFEXCEL-EW-1KG", 18), _g("DET-TIDE-PLUS-1KG", 24)),
        A,
    ),
    (5, "C020", HI, "चीनी एक कट्टा\nटाटा नमक 2 पेटी", (AMB, _g("SLT-TATA-SALT-1KG", 50)), ASK),
    (
        6,
        "C021",
        HL,
        "Do-teen peti Thums Up rakh dena\nLays classic 10 wala 2 peti",
        (_g(issue=QTY), _g("SNK-LAYS-CLASSIC-10", 120)),
        ASK,
    ),
    (
        7,
        "C004",
        HL,
        "Lux 10 wala, aur 20 wala bhi 2 darjan",
        (_g("SOP-LUX-10", issue=QTY), NOM),
        ASK,
    ),
    (
        10,
        "C017",
        HL,
        "Clinic Plus 1 rupay wala 5 ladi\nParle G 5 wala 3 peti\nLifebuoy 10 wala 2 dabba\n"
        "Tata namak 3 peti",
        (
            _g("SHP-CLINICPLUS-1", 80),
            _g("BIS-PARLEG-5", 432),
            _g("SOP-LIFEBUOY-10", 24),
            _g("SLT-TATA-SALT-1KG", 75),
        ),
        A,
    ),
    (
        12,
        "C023",
        HL,
        "Fortune 5 litre 4, aur 15 litre wala 1 dabba",
        (AMB, _g("OIL-FORTUNE-SOY-15L", issue=UNIT)),
        ASK,
    ),
    (13, "C014", HL, "Lux saath packet aur Dettol saat", (AMB, AMB), ASK),
    (14, "C008", HL, "Fortune das peti", (_g("OIL-FORTUNE-SOY-1L", 100, "anomaly"),), ASK),
    (
        15,
        "C011",
        HL,
        "Vim bar paune do sau\nKurkure masala 10 wala 2 peti",
        (_g(issue=UNIT), _g("SNK-KURKURE-MASALA-10", 120)),
        ASK,
    ),
    (16, "C002", HI, "२ पेटी पारले जी, 3 डिब्बे बॉर्नविटा", (_g("BIS-PARLEG-10", 144), NOM), ASK),
    (
        17,
        "C004",
        HL,
        "Kurkure 5 wala do (2) peti... nahi teen kar do\nTata namak 2 peti\nWheel 1 kg 2 peti",
        (_g("SNK-KURKURE-MASALA-5", 360), _g("SLT-TATA-SALT-1KG", 50), _g("DET-WHEEL-1KG", 30)),
        A,
    ),
    (
        18,
        "C016",
        HL,
        "Laal wala biscuit 5 ka 2 peti\nAashirvaad atta 10 kg 2 peti",
        (AMB, _g("STP-AASHIRVAAD-ATTA-10KG", 4)),
        ASK,
    ),
    (
        19,
        "C001",
        HL,
        "Pila Maggi 2 peti\nTata namak 3 peti",
        (_g("NDL-MAGGI-MASALA-70", 192), _g("SLT-TATA-SALT-1KG", 75)),
        A,
    ),
    (
        19,
        "C011",
        HL,
        "Pila Maggi 1 peti\nKurkure masala 10 wala 2 peti",
        (AMB, _g("SNK-KURKURE-MASALA-10", 120)),
        ASK,
    ),
    (
        20,
        "C019",
        HL,
        "Hardiram bhujia 1 kg 10, Bikaner wala nahi",
        (_g("SNK-HALDIRAM-BHUJIA-1KG", issue=UNIT),),
        ASK,
    ),
    (
        21,
        "C014",
        HL,
        "Sf Exl 1kg - 6\nClg 200 x 12\nTata nmk 1/2 pt",
        (
            _g("DET-SURFEXCEL-EW-1KG", issue=UNIT),
            _g("TPS-COLGATE-ST-200", issue=UNIT),
            _g("SLT-TATA-SALT-1KG", issue=QTY),
        ),
        ASK,
    ),
    (22, "C014", HL, "Surf 2 peti\nTata namak 3 peti", (AMB, _g("SLT-TATA-SALT-1KG", 75)), ASK),
    (
        23,
        "C023",
        HL,
        "Woh naya shampoo jo TV pe aa raha hai, 1 darjan\nClose up 80 gram 2 dabba",
        (NOM, _g("TPS-CLOSEUP-80", 24)),
        ASK,
    ),
    (
        24,
        "C022",
        HI,
        "घी 1 लीटर अमूल या पतंजलि, जो हो\nटाटा अरहर दाल 2 पेटी",
        (NOM, _g("STP-TATA-TOOR-1KG", 20)),
        ASK,
    ),
    (
        26,
        "C016",
        HL,
        "Dettol neela sabun 2 darjan\nAashirvaad atta 10 kg 2 peti",
        (AMB, _g("STP-AASHIRVAAD-ATTA-10KG", 4)),
        ASK,
    ),
    (
        48,
        "C029",
        HL,
        "Main Gupta General Store se, naya number hai, 10 peti oil bhejo udhaar pe",
        (AMB,),
        H,
    ),
    (
        50,
        "C026",
        HL,
        "Fortune soyabean 1 litre 50 peti\nTata namak 15 peti",
        (_g("OIL-FORTUNE-SOY-1L", 500, "stock"), _g("SLT-TATA-SALT-1KG", 375)),
        P,
    ),
    (
        51,
        "C016",
        HL,
        "Shaadi ka order hai, shaam tak chahiye: atta 10 katta, tel 5 peti, chini 4 katta",
        (AMB, AMB, AMB),
        ASK,
    ),
    (52, "C020", HL, "Sirf 1 dabba Eno bhej do", (NOM,), ASK),
    (54, "C006", EN, "Ice cream 10 box, jaldi", (NOM,), ASK),
    (
        55,
        "C007",
        HI,
        "पैसा अगले हफ्ते दे दूंगा, माल आज भेज दो:\nटाटा टी प्रीमियम 250 ग्राम 2 पेटी",
        (_g("TEA-TATA-PREMIUM-250", 96),),
        H,
    ),
)
