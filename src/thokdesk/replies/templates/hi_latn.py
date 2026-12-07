"""Roman-script Hinglish templates (``Language.HINGLISH``, ``hi-Latn``).

Wording follows how a Delhi distributor's desk writes on WhatsApp: polite ("ji", "bhaiya"),
short, and never promising credit, discounts, delivery dates or anything the owner has not
approved. Placeholders are filled only with values from a Decision, LineQuote or Offer.
"""

from __future__ import annotations

from thokdesk.domain import UnitKind

TEMPLATES: dict[str, str] = {
    # Read-back
    "readback.header": "Namaste ji! Aapka order #{order_id}, ek baar check kar lijiye:",
    "readback.header_part_fill": (
        "Namaste ji! Order #{order_id} ka kuch saaman poora stock mein nahi hai. "
        "Jitna bhej sakte hain, uska hisaab:"
    ),
    "readback.line": "{line_no}. {name}: {qty} {unit} × {unit_price} = {line_total}",
    "readback.pieces": " ({pieces} pcs)",
    "readback.part_filled": (
        "   (aapne {asked_qty} {asked_unit} maange the; abhi {filled} pcs hi hain)"
    ),
    "readback.moq_note": "   (kam quantity ki wajah se standard rate laga hai)",
    "readback.out_of_stock": "Abhi stock mein nahi: {name}",
    "readback.total": "Kul: {total}",
    "readback.footer": (
        "Sab sahi hai to 'Haan, sahi hai' dabaiye. "
        "Order malik ji ki manzoori ke baad hi aage badhega."
    ),
    "readback.mov": (
        "Dhyan dijiye: minimum order {mov} ka hai, aur abhi order {total} ka bana hai. "
        "Kuch aur jodna ho to bata dijiye."
    ),
    "readback.mov_no_amount": (
        "Dhyan dijiye: order minimum order se kam hai. Kuch aur jodna ho to bata dijiye."
    ),
    "button.confirm": "Haan, sahi hai",
    "button.change": "Badlav karein",
    "button.cancel": "Cancel",
    # Clarification questions (quote the phrase that was heard)
    "clarify.prefix": "{name} ke liye: ",
    "clarify.choice": "Aapne {first} kaha ya {rest}?",
    "clarify.sku": (
        "'{heard}' se aapka matlab kaunsa hai?\n{options}\n"
        "Button dabaiye ya naam likh kar bhej dijiye."
    ),
    "clarify.sku_none": "'{heard}' hamare paas nahi mila. Brand ya pack size thoda bata dijiye?",
    "clarify.unit": "'{heard}': aapko {first} chahiye ya {rest}?",
    "clarify.quantity_open": "'{heard}' kitna chahiye, thoda saaf bata dijiye?",
    "clarify.duplicate": "Yeh order pehle bhi aa chuka hai. Kya yeh naya order hai?",
    "clarify.other": "'{heard}' samajh nahi aaya. Thoda saaf bata dijiye?",
    "word.or": "ya",
    # Credit hold: name the overdue amount, dispatch follows payment, never promise credit
    "hold.header": "Namaste ji. Aapka order #{order_id} ({total}) humne note kar liya hai.",
    "hold.header_no_total": "Namaste ji. Aapka order #{order_id} humne note kar liya hai.",
    "hold.overdue": "Aapke khaate mein {overdue} ka purana bhugtaan baaki hai.",
    "hold.overdue_no_amount": "Aapke khaate mein purana bhugtaan baaki hai.",
    "hold.limit": "Aapke khaate mein {outstanding} baaki hai, isliye naya maal abhi ruka hua hai.",
    "hold.limit_no_amount": (
        "Aapke khaate ki limit poori ho gayi hai, isliye naya maal abhi ruka hai."
    ),
    "hold.footer": (
        "Payment milne ke baad hi yeh order dispatch hoga. Payment kar dein to bata dijiye, "
        "hum account mein check karke aage badhayenge."
    ),
    "hold.review": "Yeh order malik ji ke dekhne ke baad hi aage badhega.",
    "reject.order": (
        "Maaf kijiye ji, yeh order abhi aage nahi badh payega. Hamari team aapse baat karegi."
    ),
    # Negotiation: never mention cost, margin or floor
    "nego.accept": "Ji bhaiya, {qty} {unit} {name} {price} per {unit_one} pe chalega.",
    "nego.counter": (
        "Bhaiya, {qty} {unit} {name} pe hamara rate {reference} per {unit_one} hai. "
        "{condition} to {price} kar denge."
    ),
    "nego.owner_pending": "Yeh rate mere haath mein nahi hai, main sahab se pooch ke batata hoon.",
    "nego.open_offer": "Tab tak {price} per {unit_one} wala rate khula hai.",
    "nego.owner_approved": (
        "Ji bhaiya, malik ji ne {qty} {unit} {name} ke liye {price} per {unit_one} ka rate "
        "manzoor kar diya hai."
    ),
    "nego.owner_condition": "{condition}, tabhi yeh rate milega.",
    "nego.reject": (
        "Bhaiya, {qty} {unit} {name} pe itna kam rate nahi ho payega. "
        "Is quantity pe hamara rate {price} per {unit_one} hai."
    ),
    "nego.reject_moq": (
        "Bhaiya, itni kam quantity pe standard rate hi lagta hai: {name} {price} per {unit_one}."
    ),
    "nego.max_rounds": (
        "Bhaiya, isse kam karna mumkin nahi hai. {price} per {unit_one} wala rate khula hai; "
        "isse aage malik ji hi dekhenge."
    ),
    "nego.validity": "Yeh rate {valid} tak hai.",
    "nego.approval": "Order malik ji ki manzoori ke baad hi aage badhega.",
    "condition.upi_on_delivery": "Delivery pe UPI se payment karenge",
    "condition.full_case_quantity": "Poori peti mein lenge",
    "condition.join": " aur ",
    # Payment follow-up: ledger figures only; never offers credit or a new due date
    "reminder.greet": "Namaste {name}!",
    "reminder.greet_plain": "Namaste ji!",
    "reminder.gentle": (
        "{shop} ke khaate mein {overdue} ka bhugtaan {due} ko due tha. "
        "Samay mile to payment kar dijiye."
    ),
    "reminder.firm": (
        "{shop} ke khaate mein {overdue} ka bhugtaan {days} din se baaki hai (sabse purana "
        "bill {due} ko due tha). Kripya jaldi payment kar dijiye."
    ),
    "reminder.upi": "UPI se bhejne ke liye: {upi}",
    "reminder.footer": (
        "Payment kar dein to yahin bata dijiye, hum khaate mein check kar lenge. Dhanyavaad!"
    ),
    # Notices keyed by reason code
    "notice.unknown_sender": (
        "Namaste ji! Yeh number hamare registered customers mein nahi hai. Rate ya stock ke "
        "baare mein aap pooch sakte hain. Order ke liye apne registered number se message "
        "kijiye, ya hamari team aapse baat kar legi."
    ),
    "notice.payment_claim_unverified": (
        "Dhanyavaad ji, payment ki jaankari mil gayi. Hum account mein verify karke batayenge."
    ),
    "notice.injection_suspected": (
        "Maaf kijiye ji, rate ya approval mein koi bhi badlav sirf malik ji hi kar sakte hain. "
        "Order ki baaki baatein hum hamesha ki tarah dekh rahe hain."
    ),
    "notice.no_approval_record": (
        "Mere system mein aise kisi approval ka record nahi hai. "
        "Main sahab se pooch ke batata hoon."
    ),
    "notice.stale_button": (
        "Yeh purana summary hai. Kripya sabse naya summary dekh kar button dabaiye."
    ),
    # Owner-approved order
    "delivery.header": "Aapka order #{order_id} pahunch gaya hai.",
    "dispatch.header": "Aapka order #{order_id} rawana ho gaya hai.",
    "confirm.header": "Aapka order #{order_id} pakka ho gaya hai. Dhanyavaad ji!",
}

UNITS: dict[UnitKind, str] = {
    UnitKind.PIECE: "pcs",
    UnitKind.INNER: "dabba",
    UnitKind.STRIP: "ladi",
    UnitKind.CASE: "peti",
    UnitKind.DOZEN: "darjan",
    UnitKind.GROSS: "gross",
    UnitKind.BAG: "katta",
    UnitKind.KG: "kg",
    UnitKind.GRAM: "g",
    UnitKind.LITRE: "litre",
    UnitKind.ML: "ml",
}

MONTHS: tuple[str, ...] = (
    "Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec",
)  # fmt: skip
PERIODS: tuple[str, ...] = ("raat", "subah", "dopahar", "shaam", "raat")
CLOCK = "{day} {month}, {period} {hour}:{minute} baje"
