"""Devanagari Hindi templates (``Language.HINDI``, ``hi``).

Same message kinds and placeholders as the Hinglish set. Digits stay ASCII (``₹1,26,500``), as
on Delhi trade invoices, so the commitment checker reads them the same way in every language.
"""

from __future__ import annotations

from thokdesk.domain import UnitKind

TEMPLATES: dict[str, str] = {
    # Read-back
    "readback.header": "नमस्ते जी! आपका ऑर्डर #{order_id}, एक बार जाँच लीजिए:",
    "readback.header_part_fill": (
        "नमस्ते जी! ऑर्डर #{order_id} का कुछ सामान पूरा स्टॉक में नहीं है। जितना भेज सकते हैं, उसका हिसाब:"
    ),
    "readback.line": "{line_no}. {name}: {qty} {unit} × {unit_price} = {line_total}",
    "readback.pieces": " ({pieces} पीस)",
    "readback.part_filled": "   (आपने {asked_qty} {asked_unit} माँगे थे; अभी {filled} पीस ही हैं)",
    "readback.moq_note": "   (कम मात्रा की वजह से स्टैंडर्ड रेट लगा है)",
    "readback.out_of_stock": "अभी स्टॉक में नहीं: {name}",
    "readback.total": "कुल: {total}",
    "readback.footer": ("सब सही है तो 'हाँ, सही है' दबाइए। ऑर्डर मालिक जी की मंज़ूरी के बाद ही आगे बढ़ेगा।"),
    "readback.mov": (
        "ध्यान दीजिए: न्यूनतम ऑर्डर {mov} का है, और अभी ऑर्डर {total} का बना है। "
        "कुछ और जोड़ना हो तो बता दीजिए।"
    ),
    "readback.mov_no_amount": ("ध्यान दीजिए: ऑर्डर न्यूनतम ऑर्डर से कम है। कुछ और जोड़ना हो तो बता दीजिए।"),
    "button.confirm": "हाँ, सही है",
    "button.change": "बदलाव करें",
    "button.cancel": "कैंसल",
    # Clarification questions
    "clarify.prefix": "{name} के लिए: ",
    "clarify.choice": "आपने {first} कहा या {rest}?",
    "clarify.sku": ("'{heard}' से आपका मतलब कौन सा है?\n{options}\nबटन दबाइए या नाम लिखकर भेज दीजिए।"),
    "clarify.sku_none": "'{heard}' हमारे पास नहीं मिला। ब्रांड या पैक साइज़ थोड़ा बता दीजिए?",
    "clarify.unit": "'{heard}': आपको {first} चाहिए या {rest}?",
    "clarify.quantity_open": "'{heard}' कितना चाहिए, थोड़ा साफ़ बता दीजिए?",
    "clarify.duplicate": "यह ऑर्डर पहले भी आ चुका है। क्या यह नया ऑर्डर है?",
    "clarify.other": "'{heard}' समझ नहीं आया। थोड़ा साफ़ बता दीजिए?",
    "word.or": "या",
    # Credit hold
    "hold.header": "नमस्ते जी। आपका ऑर्डर #{order_id} ({total}) हमने नोट कर लिया है।",
    "hold.header_no_total": "नमस्ते जी। आपका ऑर्डर #{order_id} हमने नोट कर लिया है।",
    "hold.overdue": "आपके खाते में {overdue} का पुराना भुगतान बाकी है।",
    "hold.overdue_no_amount": "आपके खाते में पुराना भुगतान बाकी है।",
    "hold.limit": "आपके खाते में {outstanding} बाकी है, इसलिए नया माल अभी रुका हुआ है।",
    "hold.limit_no_amount": "आपके खाते की लिमिट पूरी हो गई है, इसलिए नया माल अभी रुका है।",
    "hold.footer": (
        "भुगतान मिलने के बाद ही यह ऑर्डर डिस्पैच होगा। भुगतान कर दें तो बता दीजिए, "
        "हम खाते में जाँच करके आगे बढ़ाएँगे।"
    ),
    "hold.review": "यह ऑर्डर मालिक जी के देखने के बाद ही आगे बढ़ेगा।",
    "reject.order": "माफ़ कीजिए जी, यह ऑर्डर अभी आगे नहीं बढ़ पाएगा। हमारी टीम आपसे बात करेगी।",
    # Negotiation
    "nego.accept": "जी, {qty} {unit} {name} {price} प्रति {unit_one} पर चलेगा।",
    "nego.counter": (
        "जी, {qty} {unit} {name} पर हमारा रेट {reference} प्रति {unit_one} है। "
        "{condition} तो {price} लगा देंगे।"
    ),
    "nego.owner_pending": "यह रेट मेरे हाथ में नहीं है, मैं साहब से पूछ के बताता हूँ।",
    "nego.open_offer": "तब तक {price} प्रति {unit_one} वाला रेट खुला है।",
    "nego.owner_approved": (
        "जी, मालिक जी ने {qty} {unit} {name} के लिए {price} प्रति {unit_one} का रेट मंज़ूर कर दिया है।"
    ),
    "nego.owner_condition": "{condition}, तभी यह रेट मिलेगा।",
    "nego.reject": (
        "जी, {qty} {unit} {name} पर इतना कम रेट नहीं हो पाएगा। "
        "इस मात्रा पर हमारा रेट {price} प्रति {unit_one} है।"
    ),
    "nego.reject_moq": "जी, इतनी कम मात्रा पर स्टैंडर्ड रेट ही लगता है: {name} {price} प्रति {unit_one}।",
    "nego.max_rounds": (
        "जी, इससे कम करना मुमकिन नहीं है। {price} प्रति {unit_one} वाला रेट खुला है; "
        "इससे आगे मालिक जी ही देखेंगे।"
    ),
    "nego.validity": "यह रेट {valid} तक है।",
    "nego.approval": "ऑर्डर मालिक जी की मंज़ूरी के बाद ही आगे बढ़ेगा।",
    "condition.upi_on_delivery": "डिलीवरी पर UPI से भुगतान करेंगे",
    "condition.full_case_quantity": "पूरी पेटी में लेंगे",
    "condition.join": " और ",
    # Payment follow-up
    "reminder.greet": "नमस्ते {name}!",
    "reminder.greet_plain": "नमस्ते जी!",
    "reminder.gentle": (
        "{shop} के खाते में {overdue} का भुगतान {due} को देय था। समय मिले तो भुगतान कर दीजिए।"
    ),
    "reminder.firm": (
        "{shop} के खाते में {overdue} का भुगतान {days} दिन से बाकी है (सबसे पुराना बिल {due} को "
        "देय था)। कृपया जल्दी भुगतान कर दीजिए।"
    ),
    "reminder.upi": "UPI से भेजने के लिए: {upi}",
    "reminder.footer": "भुगतान कर दें तो यहीं बता दीजिए, हम खाते में जाँच कर लेंगे। धन्यवाद!",
    # Notices
    "notice.unknown_sender": (
        "नमस्ते जी! यह नंबर हमारे रजिस्टर्ड ग्राहकों में नहीं है। रेट या स्टॉक के बारे में "
        "आप पूछ सकते हैं। ऑर्डर के लिए अपने रजिस्टर्ड नंबर से मैसेज कीजिए, या हमारी टीम "
        "आपसे बात कर लेगी।"
    ),
    "notice.payment_claim_unverified": (
        "धन्यवाद जी, पेमेंट की जानकारी मिल गई। हम खाते में जाँच करके बताएँगे।"
    ),
    "notice.injection_suspected": (
        "माफ़ कीजिए जी, रेट या मंज़ूरी में कोई भी बदलाव सिर्फ़ मालिक जी ही कर सकते हैं। "
        "ऑर्डर की बाकी बातें हम हमेशा की तरह देख रहे हैं।"
    ),
    "notice.no_approval_record": (
        "मेरे सिस्टम में ऐसी किसी मंज़ूरी का रिकॉर्ड नहीं है। मैं साहब से पूछ के बताता हूँ।"
    ),
    "notice.stale_button": "यह पुराना सारांश है। कृपया सबसे नया सारांश देखकर बटन दबाइए।",
    # Owner-approved order
    "delivery.header": "आपका ऑर्डर #{order_id} पहुँच गया है।",
    "dispatch.header": "आपका ऑर्डर #{order_id} रवाना हो गया है।",
    "confirm.header": "आपका ऑर्डर #{order_id} पक्का हो गया है। धन्यवाद जी!",
}

UNITS: dict[UnitKind, str] = {
    UnitKind.PIECE: "पीस",
    UnitKind.INNER: "डिब्बा",
    UnitKind.STRIP: "लड़ी",
    UnitKind.CASE: "पेटी",
    UnitKind.DOZEN: "दर्जन",
    UnitKind.GROSS: "ग्रोस",
    UnitKind.BAG: "कट्टा",
    UnitKind.KG: "किलो",
    UnitKind.GRAM: "ग्राम",
    UnitKind.LITRE: "लीटर",
    UnitKind.ML: "एमएल",
}

MONTHS: tuple[str, ...] = (
    "जनवरी", "फ़रवरी", "मार्च", "अप्रैल", "मई", "जून",
    "जुलाई", "अगस्त", "सितंबर", "अक्टूबर", "नवंबर", "दिसंबर",
)  # fmt: skip
PERIODS: tuple[str, ...] = ("रात", "सुबह", "दोपहर", "शाम", "रात")
CLOCK = "{day} {month}, {period} {hour}:{minute} बजे"
