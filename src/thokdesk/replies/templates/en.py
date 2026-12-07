"""English templates (``Language.ENGLISH``) and the owner card's plain-English reason words."""

from __future__ import annotations

from thokdesk.domain import ReasonCode, UnitKind

TEMPLATES: dict[str, str] = {
    # Read-back
    "readback.header": "Hello! Please check your order #{order_id}:",
    "readback.header_part_fill": (
        "Hello! Some items in order #{order_id} are not fully in stock. Here is what we can send:"
    ),
    "readback.line": "{line_no}. {name}: {qty} {unit} × {unit_price} = {line_total}",
    "readback.pieces": " ({pieces} pcs)",
    "readback.part_filled": (
        "   (you asked for {asked_qty} {asked_unit}; only {filled} pcs in stock)"
    ),
    "readback.moq_note": "   (standard rate, as the quantity is below the minimum)",
    "readback.out_of_stock": "Out of stock now: {name}",
    "readback.total": "Total: {total}",
    "readback.footer": (
        "If everything is right, tap 'Yes, correct'. "
        "The order goes ahead only after the owner approves it."
    ),
    "readback.mov": (
        "Please note: the minimum order is {mov}, and this order comes to {total}. "
        "Let us know if you want to add anything."
    ),
    "readback.mov_no_amount": (
        "Please note: this order is below our minimum order. "
        "Let us know if you want to add anything."
    ),
    "button.confirm": "Yes, correct",
    "button.change": "Make changes",
    "button.cancel": "Cancel",
    # Clarification questions
    "clarify.prefix": "For {name}: ",
    "clarify.choice": "Did you say {first} or {rest}?",
    "clarify.sku": (
        "Which one did you mean by '{heard}'?\n{options}\nTap a button or type the name."
    ),
    "clarify.sku_none": "We could not find '{heard}'. Could you tell us the brand or pack size?",
    "clarify.unit": "'{heard}': do you want {first} or {rest}?",
    "clarify.quantity_open": "How much do you need for '{heard}'?",
    "clarify.duplicate": "This order came in earlier as well. Is this a new order?",
    "clarify.other": "We did not understand '{heard}'. Could you say it again?",
    "word.or": "or",
    # Credit hold
    "hold.header": "Hello. We have noted your order #{order_id} ({total}).",
    "hold.header_no_total": "Hello. We have noted your order #{order_id}.",
    "hold.overdue": "An old balance of {overdue} is pending on your account.",
    "hold.overdue_no_amount": "An old balance is pending on your account.",
    "hold.limit": "Your account has {outstanding} outstanding, so new goods are on hold for now.",
    "hold.limit_no_amount": "Your account is at its limit, so new goods are on hold for now.",
    "hold.footer": (
        "We can dispatch this order once we get the payment. Please tell us when you pay; "
        "we will check the account and move ahead."
    ),
    "hold.review": "This order goes ahead only after the owner reviews it.",
    "reject.order": "Sorry, we cannot take this order forward right now. Our team will call you.",
    # Negotiation
    "nego.accept": "Yes, {qty} {unit} of {name} at {price} per {unit_one} works.",
    "nego.counter": (
        "For {qty} {unit} of {name}, our rate is {reference} per {unit_one}. "
        "If you {condition}, we can do {price}."
    ),
    "nego.owner_pending": "This rate is not in my hands. I will check with the owner and revert.",
    "nego.open_offer": "Until then, the {price} per {unit_one} rate stays open.",
    "nego.owner_approved": (
        "The owner has approved {price} per {unit_one} for {qty} {unit} of {name}."
    ),
    "nego.owner_condition": "This rate holds only if you {condition}.",
    "nego.reject": (
        "Sorry, we cannot go that low for {qty} {unit} of {name}. "
        "At this quantity our rate is {price} per {unit_one}."
    ),
    "nego.reject_moq": (
        "For such a small quantity only the standard rate applies: "
        "{name} at {price} per {unit_one}."
    ),
    "nego.max_rounds": (
        "We cannot go lower than this. The {price} per {unit_one} rate stays open; "
        "beyond this, the owner will decide."
    ),
    "nego.validity": "This rate is valid till {valid}.",
    "nego.approval": "The order goes ahead only after the owner approves it.",
    "condition.upi_on_delivery": "pay by UPI on delivery",
    "condition.full_case_quantity": "take full cases",
    "condition.join": " and ",
    # Payment follow-up
    "reminder.greet": "Hello {name},",
    "reminder.greet_plain": "Hello,",
    "reminder.gentle": (
        "a balance of {overdue} on the {shop} account was due on {due}. Please make the "
        "payment when you can."
    ),
    "reminder.firm": (
        "a balance of {overdue} on the {shop} account has been overdue for {days} days (the "
        "oldest bill was due on {due}). Please clear it soon."
    ),
    "reminder.upi": "To pay by UPI: {upi}",
    "reminder.footer": (
        "Once you have paid, reply here and we will check it against our account. Thank you!"
    ),
    # Notices
    "notice.unknown_sender": (
        "Hello! This number is not registered with us. You can ask about rates or stock. "
        "To place an order, please message from your registered number, or our team will "
        "call you."
    ),
    "notice.payment_claim_unverified": (
        "Thank you for the payment details. We will verify it in our account and let you know."
    ),
    "notice.injection_suspected": (
        "Sorry, only the owner can change rates or approvals. "
        "We are handling the rest of your order as usual."
    ),
    "notice.no_approval_record": (
        "I have no record of any such approval. I will check with the owner and revert."
    ),
    "notice.stale_button": "This is an old summary. Please reply on the latest summary.",
    # Owner-approved order
    "delivery.header": "Your order #{order_id} has been delivered.",
    "dispatch.header": "Your order #{order_id} has been dispatched.",
    "confirm.header": "Your order #{order_id} is confirmed. Thank you!",
}

UNITS: dict[UnitKind, str] = {
    UnitKind.PIECE: "pcs",
    UnitKind.INNER: "box",
    UnitKind.STRIP: "strip",
    UnitKind.CASE: "case",
    UnitKind.DOZEN: "dozen",
    UnitKind.GROSS: "gross",
    UnitKind.BAG: "bag",
    UnitKind.KG: "kg",
    UnitKind.GRAM: "g",
    UnitKind.LITRE: "litre",
    UnitKind.ML: "ml",
}
PLURALS: dict[UnitKind, str] = {
    UnitKind.INNER: "boxes",
    UnitKind.STRIP: "strips",
    UnitKind.CASE: "cases",
    UnitKind.BAG: "bags",
    UnitKind.LITRE: "litres",
}

MONTHS: tuple[str, ...] = (
    "Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec",
)  # fmt: skip
PERIODS: tuple[str, ...] = ("AM", "AM", "PM", "PM", "PM")
CLOCK = "{day} {month}, {hour}:{minute} {period}"

# Owner card: every reason code in plain words.
REASONS: dict[ReasonCode, str] = {
    ReasonCode.MATCHED_HIGH_CONFIDENCE: "Product matched with high confidence",
    ReasonCode.MATCHED_FROM_HISTORY: "Product matched from the shop's past orders",
    ReasonCode.MATCHED_BUYER_CODE: "Product matched from the buyer's item code",
    ReasonCode.LOW_MATCH_CONFIDENCE: "Product match is uncertain",
    ReasonCode.AMBIGUOUS_MATCH: "Two or more products fit; buyer asked to pick",
    ReasonCode.PACK_SIZE_AMBIGUOUS: "Multiple packs or variants fit. Buyer asked to pick.",
    ReasonCode.MATCHED_PACK_CUE: "The written pack cue matches a catalogue alias.",
    ReasonCode.NO_MATCH: "Product not found in the catalogue",
    ReasonCode.UNIT_MISSING: "Unit (case, box, piece) not given",
    ReasonCode.QTY_MISSING: "Quantity not given",
    ReasonCode.ASR_DISAGREEMENT: "The two voice transcripts disagree",
    ReasonCode.OCR_LOW_CONFIDENCE: "Photo or PDF reading is uncertain",
    ReasonCode.QTY_ANOMALY: "Quantity is far from what this shop usually orders",
    ReasonCode.OUT_OF_STOCK: "Out of stock",
    ReasonCode.PART_FILLED: "Only part of the quantity is in stock",
    ReasonCode.CREDIT_LIMIT_EXCEEDED: "Credit limit exceeded",
    ReasonCode.OVERDUE_INVOICE: "Invoice overdue beyond credit days",
    ReasonCode.LIST_PRICE: "Priced at list price",
    ReasonCode.CUSTOMER_PRICE: "Priced at this shop's agreed rate",
    ReasonCode.SLAB_PRICE: "Priced at the quantity slab rate",
    ReasonCode.BELOW_MOQ_STANDARD_RATE: "Below minimum quantity, so standard rate",
    ReasonCode.BELOW_MOV: "Order value below the minimum order value",
    ReasonCode.PRICE_ABOVE_MRP: "Asked price is above MRP",
    ReasonCode.PRICE_ASK_ACCEPTED: "Buyer's price ask accepted at the slab rate",
    ReasonCode.PRICE_ASK_COUNTERED: "Buyer's price ask countered with a condition",
    ReasonCode.PRICE_ASK_NEEDS_OWNER: "Buyer's price ask needs your decision",
    ReasonCode.PRICE_ASK_REJECTED: "Buyer's price ask declined",
    ReasonCode.OFFER_EXPIRED: "Offer expired",
    ReasonCode.MAX_ROUNDS_REACHED: "Negotiation round limit reached",
    ReasonCode.DUPLICATE_MESSAGE: "Duplicate message",
    ReasonCode.POSSIBLE_DUPLICATE_ORDER: "Looks like a repeat of an earlier order",
    ReasonCode.FORWARDED_MESSAGE: "Forwarded message",
    ReasonCode.UNKNOWN_SENDER: "Sender is not a registered customer",
    ReasonCode.BLOCKED_SENDER: "Sender is blocked",
    ReasonCode.PAYMENT_CLAIM_UNVERIFIED: "Payment claimed but not verified",
    ReasonCode.INJECTION_SUSPECTED: "Message contains instruction-like text (ignored)",
    ReasonCode.NO_APPROVAL_RECORD: "Claims an approval we have no record of",
    ReasonCode.GUARD_BLOCKED: "Guard model blocked a reply",
    ReasonCode.COMMITMENT_BLOCKED: "Commitment checker blocked a reply",
    ReasonCode.KILL_SWITCH_ON: "Kill switch is on",
    ReasonCode.STALE_BUTTON: "Tap on an old summary",
    ReasonCode.CUSTOMER_CONFIRMED: "Shop confirmed the read-back",
    ReasonCode.OWNER_APPROVED: "Owner approved",
    ReasonCode.OWNER_REJECTED: "Owner rejected",
    ReasonCode.OWNER_EDITED: "Owner changed this order; the shop confirms it again",
    ReasonCode.OWNER_CREDIT_OVERRIDE: "Owner lifted the credit hold for this order",
}

# Owner card: the recommendation for each order action.
RECOMMENDATIONS: dict[str, str] = {
    "accept": "Approve. Every line is matched, priced and in stock.",
    "part_fill": "Approve the part-fill. The shop has been told what is short.",
    "hold": "Hold until the shop pays. Approve only to override the credit rule.",
    "ask": "Wait. The shop has been asked to clarify; nothing is priced yet.",
    "reject": "Reject. Nothing on this order can be supplied.",
}
