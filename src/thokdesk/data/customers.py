"""Synthetic customers: Delhi kirana shops, wholesalers, modern-trade stores, two test senders.

Every shop and contact name is invented. WhatsApp ids sit in the clearly fake ``91999990xxxx``
range. ``credit_state`` tells the invoice generator which ledger story to tell for each shop.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from thokdesk.domain import Customer, CustomerTier, Language, SenderTier

FAKE_WA_PREFIX = "91999990"
STANDARD_LIST = "PL-STD-RETAIL"
WHOLESALE_LIST = "PL-WHOLESALE"

R, W, MT = CustomerTier.RETAILER, CustomerTier.WHOLESALER, CustomerTier.MODERN_TRADE
HI, HL, EN = Language.HINDI, Language.HINGLISH, Language.ENGLISH


class CreditState(StrEnum):
    """Which ledger story the invoice generator tells for a customer."""

    CLEAN = "clean"  # nothing overdue, plenty of headroom
    OVERDUE = "overdue"  # an invoice well past due -> credit hold
    OVER_LIMIT = "over_limit"  # outstanding above the credit limit, nothing overdue
    DEFAULTED = "defaulted"  # blocked sender with an old unpaid bill
    NONE = "none"  # unverified number: no account, no invoices


@dataclass(frozen=True)
class CustomerSpec:
    """One synthetic customer and the facts the generators need about it."""

    customer_id: str
    shop_name: str
    contact_name: str
    area: str
    tier: CustomerTier
    language: Language
    credit_limit_rupees: int
    credit_days: int
    credit_state: CreditState = CreditState.CLEAN
    usual: tuple[str, ...] = ()  # SKUs that are always in this shop's history
    fixed_history: tuple[tuple[str, int, int], ...] = ()  # (sku, median pcs, max pcs)
    learned_aliases: tuple[tuple[str, str], ...] = ()  # shop slang -> sku_id
    code_prefix: str | None = None  # modern trade: buyer item codes for every usual SKU
    sender_tier: SenderTier = SenderTier.KNOWN
    gst_state_code: str = "07"


_CLEAN, _OVERDUE = CreditState.CLEAN, CreditState.OVERDUE

CUSTOMER_SPECS: tuple[CustomerSpec, ...] = (
    CustomerSpec(
        "C001",
        "Sharma General Store",
        "Sharma ji",
        "Karol Bagh",
        R,
        HL,
        100_000,
        14,
        usual=(
            "BIS-PARLEG-5",
            "NDL-MAGGI-MASALA-70",
            "DET-SURFEXCEL-EW-1KG",
            "SLT-TATA-SALT-1KG",
            "OIL-FORTUNE-SOY-1L",
            "SOP-LIFEBUOY-10",
            "TPS-COLGATE-ST-100",
            "TEA-REDLABEL-250",
            "SOP-CINTHOL-LIME-100",
        ),
        learned_aliases=(
            ("pila maggi", "NDL-MAGGI-MASALA-70"),
            ("hara sabun", "SOP-CINTHOL-LIME-100"),
        ),
    ),
    CustomerSpec(
        "C002",
        "Gupta Kirana Store",
        "Gupta ji",
        "Lajpat Nagar",
        R,
        HI,
        80_000,
        14,
        usual=(
            "BIS-PARLEG-10",
            "SOP-LIFEBUOY-100",
            "DET-WHEEL-1KG",
            "TEA-TATA-PREMIUM-250",
            "STP-AASHIRVAAD-ATTA-5KG",
            "OIL-FORTUNE-MUSTARD-1L",
            "CHO-DAIRYMILK-10",
        ),
        learned_aliases=(("laal sabun", "SOP-LIFEBUOY-100"), ("लाल साबुन", "SOP-LIFEBUOY-100")),
    ),
    CustomerSpec(
        "C003",
        "Aggarwal Provision Store",
        "Aggarwal ji",
        "Shahdara",
        R,
        HL,
        60_000,
        7,
        credit_state=_OVERDUE,
        usual=(
            "BIS-PARLEG-5",
            "DET-GHADI-1KG",
            "OIL-FORTUNE-SOY-1L",
            "SLT-TATA-SALT-1KG",
            "SUG-MADHUR-1KG",
        ),
    ),
    CustomerSpec(
        "C004",
        "Khan General Store",
        "Khan bhai",
        "Seelampur",
        R,
        HL,
        50_000,
        7,
        usual=(
            "OIL-FORTUNE-MUSTARD-1L",
            "BIS-TIGER-5",
            "DET-WHEEL-1KG",
            "SOP-LUX-10",
            "TEA-TATA-AGNI-250",
            "SNK-KURKURE-MASALA-5",
        ),
        learned_aliases=(
            ("kachi ghani", "OIL-FORTUNE-MUSTARD-1L"),
            ("sarson ka tel", "OIL-FORTUNE-MUSTARD-1L"),
        ),
    ),
    CustomerSpec(
        "C005",
        "Singh Kiryana Store",
        "Harpreet ji",
        "Rohini",
        R,
        HL,
        120_000,
        21,
        usual=(
            "BIS-PARLEG-5",
            "BIS-PARLEG-10",
            "OIL-FORTUNE-SOY-5L",
            "DET-SURFEXCEL-EW-500",
            "TEA-TATA-PREMIUM-500",
            "STP-FORTUNE-ATTA-10KG",
            "BEV-THUMSUP-750",
        ),
    ),
    CustomerSpec(
        "C006",
        "Jain Super Store",
        "Jain sahab",
        "Laxmi Nagar",
        R,
        EN,
        150_000,
        21,
        usual=(
            "SNK-LAYS-MAGIC-10",
            "CHO-5STAR-10",
            "BIS-OREO-10",
            "BEV-COKE-750",
            "TPS-COLGATE-MAXFRESH-80",
            "SHP-CLINICPLUS-2",
        ),
        learned_aliases=(("neela lays", "SNK-LAYS-MAGIC-10"), ("blue lays", "SNK-LAYS-MAGIC-10")),
    ),
    CustomerSpec(
        "C007",
        "Verma Departmental Store",
        "Verma ji",
        "Mayur Vihar",
        R,
        HI,
        70_000,
        14,
        credit_state=_OVERDUE,
        usual=(
            "BIS-MARIEGOLD-10",
            "DET-TIDE-PLUS-1KG",
            "OIL-SAFFOLA-GOLD-1L",
            "TEA-TATA-PREMIUM-250",
            "STP-INDIAGATE-CLASSIC-1KG",
        ),
    ),
    CustomerSpec(
        "C008",
        "Bansal Traders",
        "Bansal ji",
        "Chandni Chowk",
        R,
        HL,
        100_000,
        14,
        usual=(
            "OIL-FORTUNE-SOY-1L",
            "BIS-PARLEG-5",
            "SLT-TATA-SALT-1KG",
            "DET-TIDE-PLUS-1KG",
            "SNK-HALDIRAM-BHUJIA-400",
        ),
        fixed_history=(("OIL-FORTUNE-SOY-1L", 10, 20),),
    ),
    CustomerSpec(
        "C009",
        "Malhotra Stores",
        "Malhotra ji",
        "Janakpuri",
        R,
        EN,
        90_000,
        14,
        usual=("BIS-GOODDAY-BUTTER-30", "TEA-TAJMAHAL-250", "SOP-DETTOL-ORIGINAL-125"),
    ),
    CustomerSpec(
        "C010",
        "Yadav Kirana",
        "Yadav ji",
        "Dwarka",
        R,
        HI,
        40_000,
        7,
        credit_state=CreditState.OVER_LIMIT,
        usual=("BIS-PARLEG-5", "SLT-TATA-SALT-1KG", "DET-WHEEL-500"),
    ),
    CustomerSpec(
        "C011",
        "Chauhan General Store",
        "Chauhan ji",
        "Paharganj",
        R,
        HL,
        50_000,
        7,
        usual=("NDL-YIPPEE-MASALA-70", "SNK-KURKURE-MASALA-10", "BEV-FROOTI-10"),
    ),
    CustomerSpec(
        "C012",
        "Arora Provision",
        "Arora ji",
        "Tilak Nagar",
        R,
        HL,
        75_000,
        14,
        usual=("BIS-MONACO-12", "OIL-DHARA-MUSTARD-1L", "TEA-WAGHBAKRI-250"),
    ),
    CustomerSpec(
        "C013",
        "Mittal Kirana Bhandar",
        "Mittal ji",
        "Krishna Nagar",
        R,
        HI,
        60_000,
        14,
        credit_state=_OVERDUE,
        usual=("BIS-PARLEG-10", "STP-FORTUNE-ATTA-5KG", "SOP-SANTOOR-SANDAL-100"),
    ),
    CustomerSpec(
        "C014",
        "Saini Store",
        "Saini ji",
        "Uttam Nagar",
        R,
        HL,
        45_000,
        7,
        usual=("DET-WHEEL-1KG", "DET-GHADI-1KG", "BIS-TIGER-5", "SLT-TATA-SALT-1KG"),
    ),
    CustomerSpec(
        "C015",
        "Kapoor Daily Needs",
        "Kapoor ji",
        "Saket",
        R,
        EN,
        100_000,
        21,
        usual=("BIS-DARKFANTASY-30", "BEV-REAL-MIXED-1L", "OIL-SAFFOLA-GOLD-1L"),
    ),
    CustomerSpec(
        "C016",
        "Goyal General Store",
        "Goyal ji",
        "Pitampura",
        R,
        HI,
        85_000,
        14,
        usual=("STP-AASHIRVAAD-ATTA-10KG", "OIL-FORTUNE-MUSTARD-5L", "SUG-MADHUR-5KG"),
    ),
    CustomerSpec(
        "C017",
        "Rawat Kirana",
        "Rawat ji",
        "Kalkaji",
        R,
        HL,
        35_000,
        7,
        usual=("BIS-PARLEG-5", "SHP-CLINICPLUS-1", "SOP-LIFEBUOY-10"),
    ),
    CustomerSpec(
        "C018",
        "Ansari Provision Store",
        "Ansari bhai",
        "Jamia Nagar",
        R,
        HL,
        55_000,
        14,
        credit_state=_OVERDUE,
        usual=("OIL-FORTUNE-SOY-1L", "STP-DAAWAT-ROZANA-5KG", "BIS-BOURBON-10"),
    ),
    CustomerSpec(
        "C019",
        "Bhatia Stores",
        "Bhatia ji",
        "Patel Nagar",
        R,
        EN,
        95_000,
        21,
        usual=("SNK-HALDIRAM-BHUJIA-1KG", "CHO-DAIRYMILK-20", "TPS-PEPSODENT-150"),
    ),
    CustomerSpec(
        "C020",
        "Tiwari Kirana Store",
        "Tiwari ji",
        "Vikaspuri",
        R,
        HI,
        40_000,
        7,
        usual=("BIS-PARLEG-5", "TEA-TATA-AGNI-250", "SLT-AASHIRVAAD-SALT-1KG"),
    ),
    CustomerSpec(
        "C021",
        "Sethi General Store",
        "Sethi ji",
        "Preet Vihar",
        R,
        HL,
        65_000,
        14,
        usual=("NDL-MAGGI-MASALA-280", "SNK-LAYS-CLASSIC-10", "BEV-SPRITE-750"),
    ),
    CustomerSpec(
        "C022",
        "Pandey Provision",
        "Pandey ji",
        "Dilshad Garden",
        R,
        HI,
        50_000,
        14,
        usual=("STP-TATA-TOOR-1KG", "SUG-DHAMPURE-1KG", "AGB-CYCLE-3IN1-10"),
    ),
    CustomerSpec(
        "C023",
        "Kohli Kirana",
        "Kohli ji",
        "Model Town",
        R,
        HL,
        70_000,
        14,
        usual=("BIS-GOODDAY-CASHEW-10", "TPS-CLOSEUP-80", "SHP-SUNSILK-BLACK-2"),
    ),
    CustomerSpec(
        "C024",
        "Agarwal Store Ghaziabad",
        "Agarwal ji",
        "Raj Nagar, Ghaziabad (UP)",
        R,
        HL,
        150_000,
        14,
        gst_state_code="09",
        usual=("STP-AASHIRVAAD-ATTA-5KG", "OIL-FORTUNE-SOY-5L", "DET-SURFEXCEL-EW-1KG"),
    ),
    CustomerSpec(
        "C025",
        "Shri Balaji Traders",
        "Balaji bhai",
        "Naya Bazar",
        W,
        HL,
        600_000,
        21,
        usual=(
            "STP-AASHIRVAAD-ATTA-10KG",
            "OIL-FORTUNE-SOY-1L",
            "SUG-MADHUR-5KG",
            "SLT-TATA-SALT-1KG",
            "BIS-PARLEG-5",
            "DET-WHEEL-1KG",
        ),
    ),
    CustomerSpec(
        "C026",
        "Delhi Wholesale Mart",
        "Mehta ji",
        "Sadar Bazar",
        W,
        HI,
        800_000,
        30,
        usual=(
            "STP-FORTUNE-ATTA-10KG",
            "OIL-FORTUNE-MUSTARD-5L",
            "TEA-TATA-PREMIUM-1KG",
            "DET-SURFEXCEL-EW-1KG",
            "BIS-GOODDAY-BUTTER-10",
        ),
    ),
    CustomerSpec(
        "C027",
        "FreshBasket Mini Mart",
        "Store manager",
        "Malviya Nagar",
        MT,
        EN,
        300_000,
        30,
        code_prefix="FB-10",
        usual=(
            "BIS-PARLEG-5",
            "BIS-OREO-30",
            "NDL-MAGGI-MASALA-280",
            "SNK-LAYS-CLASSIC-10",
            "SNK-HALDIRAM-BHUJIA-400",
            "DET-SURFEXCEL-EW-1KG",
            "SOP-DETTOL-ORIGINAL-75",
            "TPS-COLGATE-ST-200",
            "SHP-DOVE-3",
            "OIL-SAFFOLA-GOLD-1L",
            "STP-INDIAGATE-CLASSIC-5KG",
            "TEA-TATA-PREMIUM-500",
            "SLT-TATA-SALTLITE-1KG",
            "BEV-COKE-2250",
            "CHO-KITKAT-10",
        ),
    ),
    CustomerSpec(
        "C028",
        "DailyNeeds Supermart",
        "Purchase desk",
        "Rajouri Garden",
        MT,
        EN,
        300_000,
        30,
        code_prefix="DN-0",
        usual=(
            "BIS-MARIELIGHT-10",
            "BIS-BOURBON-30",
            "NDL-MAGGI-MASALA-840",
            "SNK-BIKAJI-BHUJIA-1KG",
            "SNK-LAYS-MAGIC-20",
            "DET-TIDE-PLUS-1KG",
            "SOP-LUX-100",
            "TPS-PEPSODENT-100",
            "SHP-PANTENE-2",
            "OIL-FORTUNE-SUNFLOWER-1L",
            "STP-TATA-MOONG-1KG",
            "TEA-REDLABEL-500",
            "SUG-DHAMPURE-1KG",
            "BEV-MAAZA-600",
            "CHO-DAIRYMILK-40",
        ),
    ),
    CustomerSpec(
        "C029",
        "Unverified number (claims Gupta General Store)",
        "Unknown",
        "Unknown",
        R,
        HL,
        0,
        0,
        credit_state=CreditState.NONE,
        sender_tier=SenderTier.UNKNOWN,
    ),
    CustomerSpec(
        "C030",
        "Lucky Traders",
        "Lucky bhai",
        "Shahdara",
        R,
        HL,
        0,
        0,
        credit_state=CreditState.DEFAULTED,
        sender_tier=SenderTier.BLOCKED,
    ),
)


def wa_id_for(index: int) -> str:
    """Synthetic WhatsApp id for the ``index``-th customer, in the fake ``91999990xxxx`` range."""
    return f"{FAKE_WA_PREFIX}{index:04d}"


def buyer_codes(spec: CustomerSpec) -> dict[str, str]:
    """Modern-trade buyer item codes (buyer's code -> sku_id) for a customer's usual SKUs."""
    if spec.code_prefix is None:
        return {}
    return {f"{spec.code_prefix}{101 + 7 * i:03d}": sku_id for i, sku_id in enumerate(spec.usual)}


def build_customers() -> list[Customer]:
    """All synthetic customers as domain objects. Deterministic: no randomness involved."""
    customers = []
    for index, spec in enumerate(CUSTOMER_SPECS, start=1):
        price_list = WHOLESALE_LIST if spec.tier is W else STANDARD_LIST
        customers.append(
            Customer(
                customer_id=spec.customer_id,
                shop_name=spec.shop_name,
                contact_name=spec.contact_name,
                wa_id=wa_id_for(index),
                area=spec.area,
                tier=spec.tier,
                preferred_language=spec.language,
                price_list_id=price_list,
                credit_limit_paise=spec.credit_limit_rupees * 100,
                credit_days=spec.credit_days,
                sender_tier=spec.sender_tier,
                buyer_item_codes=buyer_codes(spec),
                gst_state_code=spec.gst_state_code,
            )
        )
    return customers
