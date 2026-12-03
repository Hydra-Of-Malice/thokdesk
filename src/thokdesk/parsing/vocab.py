"""Word lists that steer the parsers: fillers, verb stems, cue words and connectors.

Every set holds *folded* keys (see ``tokens.fold``), so look words up with ``token.key``.
Lists are deliberately small and explicit; each one is used by exactly one decision.
"""

from __future__ import annotations

from thokdesk.parsing.tokens import fold


def _words(text: str) -> frozenset[str]:
    return frozenset(fold(word) for word in text.split())


# "wala" and friends: "5 wala", "laal wala", "वो साबुन वाला".
WALA_WORDS = _words("wala wali wale waala waali waale vala vali vale वाला वाली वाले")

# "N ka" reads like "N wala" ("biscuit 5 ka 2 peti").
KA_WORDS = _words("ka ki का की")

# Verb stems after which "do"/"दो" is the verb "give", not the number 2 ("bhej do", "kar do").
VERB_STEMS = _words(
    "bhej bhij bhijwa bhejwa kar kr de dey rakh daal dal dalwa bata batla likh bol laga lagwa "
    "mangwa manga nikal nikaal hata jod jor chhod chod dikha pahuncha pahucha bana pack send "
    "kara karwa dila dilwa utha uthwa bhar bharwa badha badal ghata rok bula sun chala check "
    "confirm cancel note add update change ship deliver load chadha "
    "भेज भिजवा कर दे रख डाल बता लिख बोल लगा मंगवा निकाल हटा जोड़ छोड़ दिखा पहुंचा बना"
)

# Words right after "do" that show it is the verb ("do na", "do bhaiya", "do you have").
DO_VERB_FOLLOWERS = _words(
    "na naa please pls plz bhai bhaiya bhaiyya ji jaldi abhi aaj kal yaar sir boss "
    "you u not it the this that we i us me "
    "ना जल्दी अभी आज कल भाई भैया जी"
)

# Recipient pronouns: "mujhe maggi do" means "give me Maggi".
RECIPIENT_PRONOUNS = _words(
    "mujhe muje mujhko hume humein hamein hame mereko humko hamko isko usko मुझे हमें हमको मुझको"
)

# Words after a number that make it an asked price ("116 lagao", "125 final", "116 chalega").
ASK_AFTER = _words(
    "lagao lagado lagana lagaiye lagaao laga final chalega chalegi लगाओ लगा फाइनल चलेगा"
)
# "116 me do", "1460 mein do": a postposition then a give-verb.
ASK_POSTPOSITIONS = _words("me mein mai main mei pe par में पे पर")
GIVE_VERBS = _words(
    "do de dedo dena doge denge dijiye dijie milega milegi chalega दो दे देना दोगे देंगे दीजिए मिलेगा"
)
# "116 me chahiye": wanting at a price reads like "116 me do".
WANT_VERBS = _words("chahiye chaiye chahie chahiyen chaahiye चाहिए चाहिये")
# "₹116 karo", "rate 116 kar do".
DO_IT_VERBS = _words("karo kardo kar kijiye kariye करो कर कीजिए")
# Words before a number that make it a price ("rate 130", "final 125").
PRICE_BEFORE = _words("rate price bhav bhaav final रेट भाव दाम")
# Words after a number that make it a referenced price ("130 bahut zyada hai").
PRICE_COMPLAINT_AFTER = _words(
    "bahut zyada jyada jada mehenga mehnga mahenga costly expensive sasta saste "
    "बहुत ज्यादा ज़्यादा महंगा सस्ता"
)

# Multiplier markers in purchase orders: "1kg x 24", "qty 24".
MULTIPLIER_WORDS = _words("x qty quantity")
MULTIPLIER_PUNCT = frozenset({"×", "*"})

# Range connectors: "2-3 peti", "do ya teen", "2 se 3".
RANGE_WORDS = _words("ya se or to या से")
RANGE_PUNCT = frozenset({"-", "–", "/"})

# Words after a number that make it a time or date, not a quantity ("15 tareekh", "2 din").
TIME_WORDS = _words(
    "din dino dinon ghante ghanta baje bje minute minutes min mins hafte hafta mahine mahina "
    "tareekh tarikh tarik date saal am pm दिन घंटे बजे तारीख हफ्ते महीने बार"
)
# Matched on the unfolded text: "baar" (times) folds onto "bar" ("Vim bar").
TIME_SURFACE: frozenset[str] = frozenset({"baar"})

# Self-correction cues: "do peti... nahi teen kar do".
CORRECTION_WORDS = _words("nahi nahin nai nhi sorry matlab galat galti balki नहीं नही मतलब सॉरी")

# Negation that marks an exclusion when no quantity follows ("Bikaner wala nahi").
NEGATION_WORDS = _words("nahi nahin nai nhi mat नहीं नही मत")

# "maggi 12 pack - 1 peti": a count in packs next to a trade-unit count is a pack size.
PACK_WORDS = _words("pack packs pk पैक पैक्स")

# Loose-goods cue: a weight is then clearly the ordered amount.
LOOSE_WORDS = _words("khula khulla khule loose खुला खुले")

# Words that never name a product. Kept out of ``product_text``.
FILLER_WORDS = _words(
    # address and politeness
    "bhaiya bhaiyaa bhaiyya bhaia bhai bhaisahab bhaisaab sir boss yaar please pls plz plzz "
    "kindly thanks thank thanku thankyou regards dear sirf bas only just dhanyavaad dhanyawad "
    "dhanyavad dhanyabad shukriya shukria "
    # verbs of sending, giving and wanting
    "bhej bhejo bhejna bhejiye bhejdo bhejdena bhijwa bhijwado bhijwana bhijwa dena de dedo "
    "dijiye dijie chahiye chaiye chahie chaahiye chahiyen lena lunga lenge le lo leni dunga denge "
    "kar karo kardo karna kariye kijiye karke rakh rakhna rakho rakhdo dalna dalo daalna "
    "send need want supply deliver delivery dispatch order likh likho likhna likhiye likhlo "
    "following below list bill bills too"
    # copulas and particles
    " hai hain he ho hoga tha thi hi bhi aur and also ka ki ke ko se me mein mai pe par tak "
    "to toh the a an of for by we i us you is are please "
    # time and urgency
    "kal aaj abhi jaldi turant urgent asap subah shaam sham raat today tomorrow "
    "monday tuesday wednesday thursday friday saturday sunday somvar mangalvar budhvar "
    "guruvar shukravar shanivar ravivar itvaar "
    # quantifiers and pointers that are not products
    "sab sabhi kuch jo koi wo woh vo voh ye yeh is us maal saman samaan item items "
    "agar wahi vahi saath sath pichhli pichli pichhle pichle pichhla pichla same repeat double "
    "paisa paise agle agla aaya aayi aaye udhaar udhar credit cash cheque cd dukaan dukan "
    "as previous usual "
    # price, negotiation, payment, confirmation and question words
    "rate price bhav kya kitna kitne batao bata bolo thoda kam zyada jyada bahut sasta saste "
    "mehenga mehnga discount lagao lagado lagana laga final best last net chalega chalegi "
    "cancel payment paid kiya diya diye di hua gaya gayi bheja bheje mila mile milega milegi "
    "haan han ok okay theek thik sahi namaste hello hi ya "
    # Devanagari
    "भैया भइया भाई भेज भेजो भेजना भेजिए भेजिये भेजदो देना दे दीजिए दीजिये चाहिए चाहिये "
    "है हैं था थी कर करो करना करके और भी का की के को से में पे पर तक कल आज अभी जल्दी "
    "सब कुछ जो कोई वो वह ये यह प्लीज़ मुझे हमें रख रखना माल सामान ऑर्डर आर्डर साथ "
    "पिछली पिछले पिछला वही वैसा वैसे धन्यवाद शुक्रिया नमस्ते नमस्कार प्रणाम लिख लिखो लिखिए "
    "लिखना लिस्ट बिल सोमवार मंगलवार बुधवार गुरुवार शुक्रवार शनिवार रविवार"
)

# "daal"/"dal" before a give-verb is the verb "put in" ("bhi daal dena"), otherwise lentils.
DAAL_WORDS = _words("daal dal डाल")

# Words that make a quantity-less first line a header ("Agarwal ji ka order -",
# "ye maal bhej dena:", "please send the following:").
FRAMING_WORDS = _words("order list maal saman samaan following below ऑर्डर आर्डर लिस्ट माल सामान")

# "ji"/"जी" is filler after a filler ("bhaiya ji") but part of a name after a product word
# ("parle ji" is how many people spell Parle-G).
JI_WORDS = _words("ji jee जी")

# Header and metadata rows of purchase orders, skipped by ``rule_extract``.
PO_HEADER_WORDS = _words(
    "item code description desc qty quantity unit uom rate price amount sr sno no mrp total "
    "hsn gst tax value sku product name pack size purchase order invoice quotation challan"
)
PO_METADATA_KEYS = _words(
    "po date supplier vendor buyer gstin address phone mobile email notes remarks delivery "
    "deliver bill ship invoice ref reference terms payment subject from to instructions"
)
PO_TOTAL_WORDS = _words("total subtotal grand")
