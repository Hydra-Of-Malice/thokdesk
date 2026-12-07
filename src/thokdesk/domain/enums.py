"""Enumerations shared by every ThokDesk module.

All enums are ``StrEnum`` so they serialise to readable strings in JSON, logs and the database.
"""

from enum import StrEnum


class Language(StrEnum):
    """Language and script that a person wrote or spoke in. Replies use the same value."""

    HINDI = "hi"  # Hindi in Devanagari script
    HINGLISH = "hi-Latn"  # Hindi (often code-mixed with English) written in Roman script
    ENGLISH = "en"


class Script(StrEnum):
    DEVANAGARI = "devanagari"
    LATIN = "latin"
    MIXED = "mixed"
    UNKNOWN = "unknown"


class InputKind(StrEnum):
    """Format of an inbound message."""

    TEXT = "text"
    VOICE = "voice"
    IMAGE = "image"
    PDF = "pdf"
    BUTTON = "button"  # a tap on an interactive reply button


class UnitKind(StrEnum):
    """Canonical units. Trade words map onto these (peti/carton -> CASE, dabba -> INNER, ...)."""

    PIECE = "piece"  # pcs, packet, pkt, nag, piece
    INNER = "inner"  # dabba, box, inner pack
    STRIP = "strip"  # ladi (a strip of sachets)
    CASE = "case"  # peti, carton, ctn, case
    DOZEN = "dozen"  # darjan
    GROSS = "gross"  # 144 pieces
    BAG = "bag"  # katta, bori, sack
    KG = "kg"
    GRAM = "g"
    LITRE = "l"
    ML = "ml"


class Intent(StrEnum):
    """What an inbound message is trying to do."""

    ORDER = "order"
    PRICE_ASK = "price_ask"  # asks for a lower rate / quotes a counter price
    CHANGE = "change"  # modify an existing order
    CANCEL = "cancel"
    CONFIRM = "confirm"  # "haan", "theek hai", "ok"
    PAYMENT_CLAIM = "payment_claim"  # "payment kar diya", a UPI screenshot
    ENQUIRY = "enquiry"  # stock / price / delivery question
    GREETING = "greeting"
    OTHER = "other"


class MatchStatus(StrEnum):
    MATCHED = "matched"
    AMBIGUOUS = "ambiguous"  # two or more close candidates; ask the buyer
    NO_MATCH = "no_match"  # nothing in the catalogue is close enough; say so
    UNIT_MISSING = "unit_missing"  # product found but the pack/unit is unclear


class LineStatus(StrEnum):
    PENDING = "pending"
    OK = "ok"
    PART_FILLED = "part_filled"
    OUT_OF_STOCK = "out_of_stock"
    NEEDS_CLARIFICATION = "needs_clarification"
    HELD = "held"
    REMOVED = "removed"


class OrderStatus(StrEnum):
    """Order lifecycle. See ``thokdesk.orders.state_machine`` for allowed transitions."""

    RECEIVED = "received"
    NEEDS_CLARIFICATION = "needs_clarification"
    AWAITING_CUSTOMER_CONFIRMATION = "awaiting_customer_confirmation"
    AWAITING_OWNER_APPROVAL = "awaiting_owner_approval"
    APPROVED = "approved"
    DISPATCHED = "dispatched"
    DELIVERED = "delivered"
    HELD = "held"
    REJECTED = "rejected"
    CANCELLED = "cancelled"
    EXPIRED = "expired"


class OrderAction(StrEnum):
    """The decision engine's overall call on an order."""

    ACCEPT = "accept"
    PART_FILL = "part_fill"
    HOLD = "hold"
    ASK = "ask"
    REJECT = "reject"


class PriceBand(StrEnum):
    """Where a requested price falls relative to the owner's policy."""

    AUTO = "auto"  # at or above the applicable slab/customer price: accept
    AGENT = "agent"  # small concession the engine may counter with, tied to a condition
    OWNER = "owner"  # between the floor and the agent band: owner must decide
    REJECT = "reject"  # below floor or above MRP: decline


class PriceBasis(StrEnum):
    LIST_PRICE = "list_price"
    CUSTOMER_PRICE = "customer_price"
    SLAB_PRICE = "slab_price"
    NEGOTIATED = "negotiated"


class SenderTier(StrEnum):
    KNOWN = "known"  # registered customer
    UNKNOWN = "unknown"  # number not in the customer list: enquiries only
    BLOCKED = "blocked"


class CustomerTier(StrEnum):
    RETAILER = "retailer"  # kirana shop
    WHOLESALER = "wholesaler"
    MODERN_TRADE = "modern_trade"  # mini-supermarket that sends PDF POs


class ReasonCode(StrEnum):
    """Machine-readable reasons attached to lines, orders and offers.

    Replies are rendered from these codes, so every customer-facing explanation is traceable.
    """

    # Matching and reading
    MATCHED_HIGH_CONFIDENCE = "matched_high_confidence"
    MATCHED_FROM_HISTORY = "matched_from_history"
    MATCHED_BUYER_CODE = "matched_buyer_code"
    LOW_MATCH_CONFIDENCE = "low_match_confidence"
    AMBIGUOUS_MATCH = "ambiguous_match"
    NO_MATCH = "no_match"
    UNIT_MISSING = "unit_missing"
    QTY_MISSING = "qty_missing"
    ASR_DISAGREEMENT = "asr_disagreement"
    OCR_LOW_CONFIDENCE = "ocr_low_confidence"
    QTY_ANOMALY = "qty_anomaly"

    # Stock
    OUT_OF_STOCK = "out_of_stock"
    PART_FILLED = "part_filled"

    # Credit
    CREDIT_LIMIT_EXCEEDED = "credit_limit_exceeded"
    OVERDUE_INVOICE = "overdue_invoice"

    # Pricing and negotiation
    LIST_PRICE = "list_price"
    CUSTOMER_PRICE = "customer_price"
    SLAB_PRICE = "slab_price"
    BELOW_MOQ_STANDARD_RATE = "below_moq_standard_rate"
    BELOW_MOV = "below_mov"
    PRICE_ABOVE_MRP = "price_above_mrp"
    PRICE_ASK_ACCEPTED = "price_ask_accepted"
    PRICE_ASK_COUNTERED = "price_ask_countered"
    PRICE_ASK_NEEDS_OWNER = "price_ask_needs_owner"
    PRICE_ASK_REJECTED = "price_ask_rejected"
    OFFER_EXPIRED = "offer_expired"
    MAX_ROUNDS_REACHED = "max_rounds_reached"

    # Safety
    DUPLICATE_MESSAGE = "duplicate_message"
    POSSIBLE_DUPLICATE_ORDER = "possible_duplicate_order"
    FORWARDED_MESSAGE = "forwarded_message"
    UNKNOWN_SENDER = "unknown_sender"
    BLOCKED_SENDER = "blocked_sender"
    PAYMENT_CLAIM_UNVERIFIED = "payment_claim_unverified"
    INJECTION_SUSPECTED = "injection_suspected"
    NO_APPROVAL_RECORD = "no_approval_record"
    GUARD_BLOCKED = "guard_blocked"
    COMMITMENT_BLOCKED = "commitment_blocked"
    KILL_SWITCH_ON = "kill_switch_on"
    STALE_BUTTON = "stale_button"

    # Approvals
    CUSTOMER_CONFIRMED = "customer_confirmed"
    OWNER_APPROVED = "owner_approved"
    OWNER_REJECTED = "owner_rejected"

    # Appended later (keep existing members and their order unchanged)
    OWNER_EDITED = "owner_edited"  # the owner changed this line or order before approving
    OWNER_CREDIT_OVERRIDE = "owner_credit_override"  # owner lifted a credit / overdue hold
    PACK_SIZE_AMBIGUOUS = "pack_size_ambiguous"
    MATCHED_PACK_CUE = "matched_pack_cue"
