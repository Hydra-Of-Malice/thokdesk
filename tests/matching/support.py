"""Test data and doubles: a small synthetic catalogue with near-twins, a shop, fake providers.

All SKUs, prices, codes and aliases are invented for tests.
"""

from __future__ import annotations

import hashlib
from datetime import date
from typing import Literal

import numpy as np
from rapidfuzz import fuzz

from thokdesk.domain import (
    Catalogue,
    Customer,
    CustomerHistory,
    OrderLineDraft,
    PurchaseHistoryItem,
    Sku,
    UnitKind,
)
from thokdesk.providers.base import ProviderError


def _sku(sku_id: str, name: str, brand: str, pack: str, mrp: int, **extra: object) -> Sku:
    defaults: dict[str, object] = {
        "category": "grocery",
        "pieces_per_case": 24,
        "hsn": "0000",
        "gst_bp": 1800,
    }
    return Sku(
        sku_id=sku_id, name=name, brand=brand, pack_size=pack, mrp_paise=mrp, **(defaults | extra)
    )


CATALOGUE = Catalogue(
    skus=[
        # Biscuits: Parle-G in two packs (price point splits them), a Gold variant, two Good Days.
        _sku(
            "PARLEG-70",
            "Parle-G Glucose Biscuit 70 g",
            "Parle",
            "70 g",
            500,
            price_point_paise=500,
            pieces_per_case=144,
            pieces_per_inner=12,
            aliases=("parle g", "parle ji", "parley g", "पारले जी"),
        ),
        _sku(
            "PARLEG-250",
            "Parle-G Glucose Biscuit 250 g",
            "Parle",
            "250 g",
            2000,
            price_point_paise=2000,
            pieces_per_case=48,
            aliases=("parle g", "parle ji", "पारले जी", "parle g bada"),
        ),
        _sku(
            "PARLEG-GOLD-1KG",
            "Parle-G Gold Biscuit 1 kg",
            "Parle",
            "1 kg",
            15000,
            variant="Gold",
            pieces_per_case=12,
            aliases=("parle g gold", "lal wala biscuit", "लाल वाला बिस्कुट"),
        ),
        _sku(
            "MARIE-250",
            "Britannia Marie Gold 250 g",
            "Britannia",
            "250 g",
            4000,
            pieces_per_case=48,
            aliases=("marie", "मारी"),
        ),
        _sku(
            "GOODDAY-CASHEW-75",
            "Britannia Good Day Cashew Cookies 75 g",
            "Britannia",
            "75 g",
            1000,
            variant="Cashew",
            price_point_paise=1000,
            pieces_per_case=96,
            pieces_per_inner=12,
            aliases=("good day", "गुड डे"),
        ),
        _sku(
            "GOODDAY-BUTTER-75",
            "Britannia Good Day Butter Cookies 75 g",
            "Britannia",
            "75 g",
            1000,
            variant="Butter",
            price_point_paise=1000,
            pieces_per_case=96,
            pieces_per_inner=12,
            aliases=("good day",),
        ),
        _sku(
            "BOURBON-150",
            "Britannia Bourbon Chocolate Cream 150 g",
            "Britannia",
            "150 g",
            3500,
            variant="Chocolate",
            pieces_per_case=60,
            aliases=("bourbon", "borbon"),
        ),
        # Snacks: two Kurkure flavours and two Lay's flavours at the same price and pack.
        _sku(
            "KURKURE-MASALA-22",
            "Kurkure Masala Munch 22 g",
            "Kurkure",
            "22 g",
            500,
            variant="Masala Munch",
            price_point_paise=500,
            pieces_per_case=192,
            pieces_per_strip=12,
            aliases=("kurkure masala", "कुरकुरे मसाला"),
        ),
        _sku(
            "KURKURE-CHUTNEY-22",
            "Kurkure Green Chutney Style 22 g",
            "Kurkure",
            "22 g",
            500,
            variant="Green Chutney",
            price_point_paise=500,
            pieces_per_case=192,
            pieces_per_strip=12,
            aliases=("kurkure hari chutney",),
        ),
        _sku(
            "LAYS-MAGIC-26",
            "Lay's India's Magic Masala 26 g",
            "Lay's",
            "26 g",
            1000,
            variant="Magic Masala Blue",
            price_point_paise=1000,
            pieces_per_case=96,
            pieces_per_strip=8,
            aliases=("lays magic masala", "lays neela"),
        ),
        _sku(
            "LAYS-CLASSIC-26",
            "Lay's Classic Salted 26 g",
            "Lay's",
            "26 g",
            1000,
            variant="Classic Salted Yellow",
            price_point_paise=1000,
            pieces_per_case=96,
            pieces_per_strip=8,
            aliases=("lays classic", "lays peela"),
        ),
        # Detergents: Surf Excel in two packs, plus Wheel and Rin.
        _sku(
            "SURF-EW-500",
            "Surf Excel Easy Wash 500 g",
            "Surf Excel",
            "500 g",
            6500,
            variant="Easy Wash",
            pieces_per_case=24,
            pieces_per_inner=6,
            aliases=("surf", "surf excel", "सर्फ"),
        ),
        _sku(
            "SURF-EW-1KG",
            "Surf Excel Easy Wash 1 kg",
            "Surf Excel",
            "1 kg",
            13000,
            variant="Easy Wash",
            pieces_per_case=12,
            pieces_per_inner=6,
            aliases=("surf", "surf excel", "सर्फ"),
        ),
        _sku(
            "WHEEL-1KG",
            "Wheel Active 2 in 1 Detergent 1 kg",
            "Wheel",
            "1 kg",
            7000,
            pieces_per_case=24,
            aliases=("wheel", "व्हील"),
        ),
        _sku(
            "RIN-BAR-250",
            "Rin Detergent Bar 250 g",
            "Rin",
            "250 g",
            2500,
            pieces_per_case=72,
            aliases=("rin", "rin sabun"),
        ),
        # Staples and oils: Fortune in two packs of one oil plus a second oil at 1 L.
        _sku(
            "TATA-SALT-1KG",
            "Tata Salt 1 kg",
            "Tata",
            "1 kg",
            2800,
            pieces_per_case=20,
            aliases=("tata namak", "टाटा नमक"),
        ),
        _sku(
            "TATA-TEA-250",
            "Tata Tea Premium 250 g",
            "Tata",
            "250 g",
            14000,
            pieces_per_case=40,
            aliases=("tata tea", "tata chai", "टाटा चाय"),
        ),
        _sku(
            "FORTUNE-SUN-1L",
            "Fortune Sunlite Refined Sunflower Oil 1 L",
            "Fortune",
            "1 L",
            17500,
            variant="Sunflower",
            pieces_per_case=12,
            aliases=("fortune", "fortune sunflower", "फॉर्च्यून"),
        ),
        _sku(
            "FORTUNE-SUN-5L",
            "Fortune Sunlite Refined Sunflower Oil 5 L",
            "Fortune",
            "5 L",
            85000,
            variant="Sunflower",
            pieces_per_case=4,
            aliases=("fortune", "fortune sunflower"),
        ),
        _sku(
            "FORTUNE-SOYA-1L",
            "Fortune Soyabean Oil 1 L",
            "Fortune",
            "1 L",
            15500,
            variant="Soyabean",
            pieces_per_case=12,
            aliases=("fortune", "fortune soya"),
        ),
        _sku(
            "AASHIRVAAD-5KG",
            "Aashirvaad Shudh Chakki Atta 5 kg",
            "Aashirvaad",
            "5 kg",
            26000,
            pieces_per_case=4,
            aliases=("aashirvaad atta", "आशीर्वाद आटा"),
        ),
        _sku(
            "MAGGI-70",
            "Maggi 2-Minute Masala Noodles 70 g",
            "Maggi",
            "70 g",
            1400,
            variant="Masala",
            price_point_paise=1400,
            pieces_per_case=96,
            pieces_per_inner=12,
            aliases=("maggi", "मैगी"),
        ),
        _sku(
            "COLGATE-100",
            "Colgate Strong Teeth Toothpaste 100 g",
            "Colgate",
            "100 g",
            6000,
            pieces_per_case=72,
            aliases=("colgate", "कोलगेट"),
        ),
        _sku(
            "DETTOL-SOAP-75",
            "Dettol Original Soap 75 g",
            "Dettol",
            "75 g",
            4000,
            variant="Original",
            pieces_per_case=72,
            pieces_per_inner=4,
            aliases=("dettol sabun", "dettol"),
        ),
        _sku(
            "CLINICPLUS-5ML",
            "Clinic Plus Shampoo Sachet 5 ml",
            "Clinic Plus",
            "5 ml",
            100,
            price_point_paise=100,
            pieces_per_case=960,
            pieces_per_strip=16,
            aliases=("clinic plus", "clinic plus pouch"),
        ),
        _sku(
            "AMUL-BUTTER-100",
            "Amul Butter 100 g",
            "Amul",
            "100 g",
            5800,
            pieces_per_case=60,
            aliases=("amul makhan", "अमूल मक्खन"),
        ),
        # Discontinued: must never be matched.
        _sku(
            "NIRMA-OLD-1KG",
            "Nirma Washing Powder 1 kg",
            "Nirma",
            "1 kg",
            5000,
            active=False,
            aliases=("nirma",),
        ),
    ]
)

SHOP = Customer(
    customer_id="C-TEST-1",
    shop_name="Test Kirana Store",
    wa_id="910000000001",
    area="Test Nagar",
    price_list_id="PL-TEST",
    credit_limit_paise=5_000_000,
    credit_days=15,
    buyer_item_codes={"MS-0457": "SURF-EW-1KG", "MS-0999": "NIRMA-OLD-1KG"},
)

NO_HISTORY = CustomerHistory(customer_id=SHOP.customer_id)


def history_of(counts: dict[str, int], aliases: dict[str, str] | None = None) -> CustomerHistory:
    """A shop history where ``counts`` maps sku_id -> times ordered."""
    items = {
        sku_id: PurchaseHistoryItem(
            sku_id=sku_id,
            times_ordered=times,
            median_qty_pieces=12,
            max_qty_pieces=24,
            last_ordered_on=date(2026, 11, 30),
        )
        for sku_id, times in counts.items()
    }
    return CustomerHistory(customer_id=SHOP.customer_id, items=items, learned_aliases=aliases or {})


def draft(
    product_text: str, unit: UnitKind | None = UnitKind.CASE, **extra: object
) -> OrderLineDraft:
    """A draft line with a unit already read (pass ``unit=None`` for "no unit written")."""
    return OrderLineDraft(raw_text=product_text, product_text=product_text, unit=unit, **extra)


class HashingEmbedder:
    """Character 3-gram hashing embedder: deterministic, offline, works for both scripts."""

    name = "test-hashing"

    def __init__(self, dims: int = 512) -> None:
        self.dims = dims

    def embed(
        self, texts: list[str], *, kind: Literal["query", "document"] = "document"
    ) -> list[list[float]]:
        vectors = []
        for text in texts:
            padded = f"  {text.lower()}  "
            vector = np.zeros(self.dims)
            for i in range(len(padded) - 2):
                digest = hashlib.blake2b(padded[i : i + 3].encode(), digest_size=4).digest()
                vector[int.from_bytes(digest, "little") % self.dims] += 1.0
            vectors.append(vector.tolist())
        return vectors


class OverlapReranker:
    """Scores each document by rapidfuzz ``token_set_ratio`` with the query, scaled to 0-1."""

    name = "test-overlap"

    def rerank(self, query: str, documents: list[str]) -> list[float]:
        return [fuzz.token_set_ratio(query, doc.lower()) / 100.0 for doc in documents]


class LogitReranker:
    """Returns unbounded logits, like a cross-encoder without a sigmoid head."""

    name = "test-logit"

    def rerank(self, query: str, documents: list[str]) -> list[float]:
        return [(fuzz.WRatio(query, doc.lower()) - 50.0) / 5.0 for doc in documents]


class BrokenProvider:
    """Embedder and reranker that always fail, to test graceful degradation."""

    name = "test-broken"

    def embed(
        self, texts: list[str], *, kind: Literal["query", "document"] = "document"
    ) -> list[list[float]]:
        raise ProviderError("embedder down")

    def rerank(self, query: str, documents: list[str]) -> list[float]:
        raise ProviderError("reranker down")


class QueryFailingEmbedder(HashingEmbedder):
    """Embeds catalogue documents fine, then fails on every query (an outage mid-day)."""

    def embed(
        self, texts: list[str], *, kind: Literal["query", "document"] = "document"
    ) -> list[list[float]]:
        if kind == "query":
            raise ProviderError("embedder down")
        return super().embed(texts, kind=kind)
