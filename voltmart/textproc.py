"""Text normalisation shared by BM25 retrieval, tool matching and keyword rules.

Deliberately simple and dependency-free: lower-casing, word tokenising,
English stop-word removal, a light suffix stemmer and a small retail synonym map
(so "parcel" can match FAQs that say "order"/"delivery"). The same functions are
used for documents and queries, so the transformations only need to be consistent,
not linguistically perfect.
"""
from __future__ import annotations

import re
import unicodedata

WORD_RE = re.compile(r"[a-z0-9]+(?:['’][a-z]+)?")

STOPWORDS = frozenset(
    """
    a about above after again against all am an and any are aren't as at be because been before being below
    between both but by can can't cannot could couldn't did didn't do does doesn't doing don't down during each
    few for from further had hadn't has hasn't have haven't having he he'd he'll he's her here here's hers herself
    him himself his how how's i i'd i'll i'm i've if in into is isn't it it's its itself let's me more most mustn't
    my myself no nor not of off on once only or other ought our ours ourselves out over own same shan't she she'd
    she'll she's should shouldn't so some such than that that's the their theirs them themselves then there there's
    these they they'd they'll they're they've this those through to too under until up very was wasn't we we'd we'll
    we're we've were weren't what what's when when's where where's which while who who's whom why why's with won't
    would wouldn't you you'd you'll you're you've your yours yourself yourselves hi hello hey please thanks thank
    pls plz just also get got want wanted need needs like would could voltmart va im ive dont cant wont
    """.split()
)

# Retail synonyms: query term -> extra terms added to the query (not to documents).
SYNONYMS: dict[str, tuple[str, ...]] = {
    "parcel": ("order", "delivery"),
    "package": ("order", "delivery"),
    "shipment": ("order", "delivery"),
    "ship": ("delivery",),
    "shipping": ("delivery",),
    "postage": ("delivery",),
    "courier": ("delivery",),
    "eta": ("delivery", "track"),
    "arrive": ("delivery", "track"),
    "money": ("refund",),
    "reimburse": ("refund",),
    "exchange": ("return", "change"),
    "send": ("return",),
    "broken": ("faulty", "damaged"),
    "busted": ("faulty",),
    "dead": ("faulty",),
    "cracked": ("damaged",),
    "crack": ("damaged",),
    "smashed": ("damaged",),
    "dented": ("damaged",),
    "dent": ("damaged",),
    "crushed": ("damaged",),
    "shattered": ("damaged",),
    "status": ("track",),
    "tracking": ("track",),
    "shipped": ("track", "delivery"),
    "defective": ("faulty",),
    "warrantee": ("warranty",),
    "guarantee": ("warranty",),
    "shop": ("store",),
    "branch": ("store",),
    "hours": ("opening", "trading"),
    "open": ("opening", "hours"),
    "close": ("hours",),
    "pickup": ("collect", "click"),
    "pick": ("collect",),
    "collection": ("collect",),
    "giftcard": ("gift", "card"),
    "voucher": ("gift", "card"),
    "afterpay": ("pay", "later"),
    "zip": ("pay", "later"),
    "paypal": ("payment",),
    "login": ("account", "sign"),
    "log": ("account", "sign"),
    "signin": ("account", "sign"),
    "pw": ("password",),
    "pwd": ("password",),
    "cheaper": ("price", "match"),
    "pricematch": ("price", "match"),
    "unsubscribe": ("email", "newsletter"),
    "spam": ("email", "newsletter"),
    "cancel": ("cancel",),
    "install": ("installation",),
    "setup": ("installation", "set"),
    "recycle": ("recycling", "ewaste"),
    "ewaste": ("recycling",),
    "trade": ("trade-in",),
    "laybuy": ("lay-by",),
    "ps5": ("playstation", "5"),
    "ps4": ("playstation", "4"),
    "xbox": ("xbox",),
    "tele": ("tv",),
    "telly": ("tv",),
    "television": ("tv",),
    "layby": ("lay-by",),
}

_SUFFIXES = ("ational", "ization", "fulness", "ousness", "iveness", "ations", "ation", "ments", "ment", "ness",
             "ings", "ing", "edly", "ied", "ies", "ed", "ers", "er", "es", "ly", "s")


def fold(text: str) -> str:
    """Lower-case and strip accents/curly quotes."""
    text = unicodedata.normalize("NFKD", text or "")
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    return text.replace("’", "'").replace("‘", "'").lower()


def stem(word: str) -> str:
    """Very light suffix stripper (keeps words >= 3 chars)."""
    if len(word) <= 3 or word.isdigit():
        return word
    for suf in _SUFFIXES:
        if word.endswith(suf) and len(word) - len(suf) >= 3:
            base = word[: -len(suf)]
            if suf in ("ies", "ied"):
                base += "y"
            # undouble final consonant: "shipped" -> "shipp" -> "ship"
            if len(base) > 3 and base[-1] == base[-2] and base[-1] not in "aeiouls":
                base = base[:-1]
            return base
    if word.endswith("e") and len(word) > 4:
        return word[:-1]  # "arrive"/"arrived" -> "arriv", "store"/"stores" -> "stor"
    return word


# Common retail/intent words: never typo-corrected into something else ("stock" -> "stick").
PROTECTED = frozenset(stem(w) for w in """
    stock available availability price cost sell sells buy order orders store stores shop open opening close hours return returns
    refund refunds delivery deliver track tracking ship shipping warranty repair cancel change exchange account password login
    gift card cards payment pay paid charge charged human person agent help phone email address collect pickup pick still have
    much many sale sales deal deals new used box boxes item items product products model models size colour color safe
""".split())

# Words that express *intent* in a product question; stripped before searching the product catalogue.
PRODUCT_INTENT_WORDS = frozenset(stem(w) for w in """
    stock available availability price cost costs sell sells selling buy have has got carry carries much many still in out
    any there one ones how is are do does can could you your the a an at store stores shop online today now get order
""".split())

# Words that say *where* or *for how much* rather than *which product* (post-audit F6, 30 Nov 2026): price
# comparisons and "the shop down the road". Stripped from catalogue searches only, so "JB Hi-Fi has the PS5 cheaper"
# and "another store down the road has it for less" still find the PS5. FAQ retrieval keeps them: "cheaper" -> price
# match is how the price-match FAQ is found. Competitor, store and state names are removed by Tools.product_query.
PRODUCT_NOISE_WORDS = frozenset(stem(w) for w in """
    cheap cheaper cheapest match matched matches matching pricematch deal deals better best less lower lowest beat beats
    bargain sale sales discount discounted special specials offer offers promo promos
    another elsewhere somewhere else instead across street road corner around near nearby nearest closest local branch
    branches showroom competitor competitors retailer retailers place places go going will
""".split())


def words(text: str) -> list[str]:
    return WORD_RE.findall(fold(text))


def tokens(text: str, keep_stopwords: bool = False) -> list[str]:
    out = []
    for raw in words(text):
        w = raw.replace("'", "")
        if not keep_stopwords and (raw in STOPWORDS or w in STOPWORDS or (len(w) < 2 and not w.isdigit())):
            continue
        out.append(stem(w))
    return out


def synonyms_for(word: str, plurals: bool = False) -> tuple[str, ...]:
    """Synonyms of one raw query word. With plurals=True a simple plural uses its singular's entry
    ("PS5s" -> PS5 -> playstation 5, "tellies" -> telly -> tv); post-audit F6."""
    if word in SYNONYMS or not plurals or len(word) < 4 or not word.endswith("s") or word.endswith("ss"):
        return SYNONYMS.get(word, ())
    for singular in (word[:-3] + "y" if word.endswith("ies") else None, word[:-1], word[:-2] if word.endswith("es") else None):
        if singular and singular in SYNONYMS:
            return SYNONYMS[singular]
    return ()


def query_tokens(text: str, plurals: bool = False) -> list[str]:
    """Tokens plus synonym expansion (for queries only). plurals=True also expands simple plurals (product search)."""
    base = []
    ws = words(text)
    # "where is my order/parcel" style questions are tracking questions
    if "where" in ws and any(w in ws for w in ("order", "parcel", "package", "delivery", "shipment", "stuff", "item", "items")):
        base.append(stem("track"))
    for raw in ws:
        w = raw.replace("'", "")
        if raw in STOPWORDS or w in STOPWORDS or (len(w) < 2 and not w.isdigit()):
            continue
        base.append(stem(w))
        for syn in synonyms_for(w, plurals):
            base.extend(tokens(syn))
    return base


def contains_any(text: str, phrases) -> bool:
    t = fold(text)
    return any(p in t for p in phrases)
