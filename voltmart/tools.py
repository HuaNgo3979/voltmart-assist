"""Deterministic tools the assistant can use: order lookup, store lookup, product/stock lookup.

Design decision (docs/ARCHITECTURE.md, decision D1): tools run server-side BEFORE the
model call and their results are injected as a TOOL RESULTS block ("single-call
tool grounding"), instead of a function-calling round trip. One Gemini call per
message keeps latency and free-tier quota predictable, and the model can only
ever see data the signed-in customer is entitled to.

Access control: an order is only returned if `order.customer_id` equals the
signed-in customer. Orders that belong to someone else and orders that do not
exist produce the SAME "not available on your account" result, so the bot cannot
be used to confirm whether another person's order number exists.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
import logging
from datetime import datetime, timedelta, tzinfo
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from . import guardrails, textproc
from .data import DAYS, STATUS_LABELS, DataStore, normalise_order_number
from .retrieval import BM25Index

SKU_RE = re.compile(r"\b(?!VM-)[A-Z]{2,5}-?\d{3,6}[A-Z0-9-]*\b")
ORDER_RE = re.compile(r"(?<![A-Za-z0-9])#?\s?VM[\s\-_]?(\d{4,8})(?!\d)", re.I)
BARE_ORDER_RE = re.compile(r"\border(?:\s+(?:number|no\.?|#))?\s*#?\s*(\d{5})\b", re.I)

ORDER_INTENT_RE = re.compile(
    r"\b(orders?|parcels?|packages?|deliver(y|ies|ed)?|ship(ped|ping|ment)?|track(ing)?|arriv(e|ed|al|ing)|eta|dispatch(ed)?|courier|on its way|when will .{0,20} (come|get here))\b", re.I)
MY_ORDER_RE = re.compile(r"\b(my|the|our)\s+(last |latest |recent |current |new |online |click (&|and) collect )?(order|parcel|package|delivery|purchase)s?\b", re.I)
STORE_INTENT_RE = re.compile(
    r"\b(stores?|shops?|branch(es)?|showrooms?|(opening|trading|store|shop) hours|hours|opening times?"
    r"|open (now|today|tomorrow|tonight|on|till|until|late|right now|at)|(do|does|are|is) (you|the store|the shop|it|they) open"
    r"|still open|clos(e|es|ing) (time|today|tonight|at)|what time .{0,30}(open|close)|nearest|near me|nearby"
    r"|locations?|click\s*(&|and|n)\s*collect|pick\s?up)\b", re.I)
OPEN_NOW_RE = re.compile(r"\b(open (now|right now|today|at the moment|currently|still)|still open|are you open|is .{0,40} open|closing time|close today|open till|open until|what time .{0,30}(close|open))\b", re.I)
STOCK_INTENT_RE = re.compile(
    r"\b(in stock|out of stock|stock|available|availability|do you (have|sell|carry|stock)|have any|price of|how much (is|are|does)|cost of|got any)\b", re.I)

STATE_TZ = {"VIC": "Australia/Melbourne", "NSW": "Australia/Sydney", "ACT": "Australia/Sydney",
            "TAS": "Australia/Hobart", "QLD": "Australia/Brisbane", "SA": "Australia/Adelaide",
            "NT": "Australia/Darwin", "WA": "Australia/Perth"}
STATE_NAMES = {"victoria": "VIC", "new south wales": "NSW", "queensland": "QLD", "south australia": "SA",
               "western australia": "WA", "tasmania": "TAS", "northern territory": "NT",
               "australian capital territory": "ACT", "canberra": "ACT", "melbourne": "VIC", "sydney": "NSW",
               "brisbane": "QLD", "adelaide": "SA", "perth": "WA", "hobart": "TAS", "darwin": "NT"}

TRACK_STEPS = ["processing", "packed", "shipped", "out_for_delivery", "delivered"]

# Product ranking when the customer names a model family only (post-audit F6, 30 Nov 2026): "the PS5" means the base
# console, not the Pro or a game that runs on it. Stems, as in the product index.
VARIANT_WORDS = frozenset(textproc.stem(w) for w in ("pro", "max", "ultra", "plus", "slim", "lite", "bundle"))
PLATFORM_WORDS = frozenset(textproc.stem(w) for w in ("playstation", "ps5", "ps4", "xbox", "nintendo", "switch", "iphone",
                                                      "ipad", "galaxy", "pixel", "macbook", "android", "ios", "ipados"))
# games and accessories that are bought *for* another product
COMPANION_TAGS = frozenset({"game", "controller", "phone-case", "screen-protector", "charger", "cable", "stylus", "tv-bracket"})
STATE_CODE_RE = re.compile(r"\b(VIC|NSW|QLD|SA|WA|TAS|NT|ACT)\b")
STORE_CONTACT_RE = re.compile(r"\b(?:(?:tele)?phone|contact|mobile|landline|store|shop|fax)\s+(?:number|no\.?|#|details)s?\b", re.I)
STORE_DETAIL_RE = re.compile(r"\b(?:numbers?|call|contact|address|addresses|directions?|parking|email|hours|open(?:ing)?|clos(?:e|es|ing)"
                             r"|times?|located|location)\b", re.I)
# a capitalised question or filler word at the start of a candidate model name ("How much is the Sony WH-1000XM6?")
QUESTION_WORDS = frozenset("""how what which is are do does did can could have has will would when where why who whats
    any got hi hey hello please ok okay so and but also i""".split())
MODEL_NAME_RE = re.compile(r"\b([A-Z][A-Za-z]+(?:\s+[A-Za-z0-9][A-Za-z0-9\-+]*){1,3})")   # "Sony WH-1000XM6", "Galaxy S99"


def postcode_state(postcode) -> str | None:
    try:
        pc = int(str(postcode).strip())
    except (TypeError, ValueError):
        return None
    if 200 <= pc <= 299 or 2600 <= pc <= 2618 or 2900 <= pc <= 2920:
        return "ACT"
    if 800 <= pc <= 999:
        return "NT"
    first = pc // 1000
    return {1: "NSW", 2: "NSW", 3: "VIC", 4: "QLD", 5: "SA", 6: "WA", 7: "TAS", 8: "VIC", 9: "QLD"}.get(first)


class _AUFallbackTZ(tzinfo):
    """Fixed rules for Australian zones when the system has no tz database (e.g. Windows without `tzdata`).

    Standard offsets per zone; daylight saving (+1 h) from 2 am on the first Sunday in October to 3 am on the
    first Sunday in April for NSW/ACT/VIC/TAS/SA (QA round 1, m22)."""

    STD = {"Australia/Melbourne": 600, "Australia/Sydney": 600, "Australia/Hobart": 600, "Australia/Brisbane": 600,
           "Australia/Adelaide": 570, "Australia/Darwin": 570, "Australia/Perth": 480}
    DST = {"Australia/Melbourne", "Australia/Sydney", "Australia/Hobart", "Australia/Adelaide"}

    def __init__(self, name: str):
        self.key = name if name in self.STD else "Australia/Melbourne"

    @staticmethod
    def _first_sunday(year: int, month: int) -> datetime:
        d = datetime(year, month, 1)
        return d + timedelta(days=(6 - d.weekday()) % 7)

    def _is_dst(self, dt: datetime) -> bool:
        if self.key not in self.DST or dt is None:
            return False
        naive = dt.replace(tzinfo=None)
        start = self._first_sunday(naive.year, 10).replace(hour=2)
        end = self._first_sunday(naive.year, 4).replace(hour=3)
        return naive >= start or naive < end

    def utcoffset(self, dt):
        return timedelta(minutes=self.STD[self.key] + (60 if self._is_dst(dt) else 0))

    def dst(self, dt):
        return timedelta(minutes=60 if self._is_dst(dt) else 0)

    def tzname(self, dt):
        return self.key

    def fromutc(self, dt):
        std = dt + timedelta(minutes=self.STD[self.key])
        return std + timedelta(minutes=60) if self._is_dst(std.replace(tzinfo=self)) else std


TZ_FALLBACK_USED = False


def tz_for(name: str):
    global TZ_FALLBACK_USED
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):  # system without tzdata
        if not TZ_FALLBACK_USED:
            logging.getLogger("voltmart.tools").warning("[tools] no tz database for %s; using built-in Australian rules "
                                                        "(install `tzdata` for exact zone history)", name)
        TZ_FALLBACK_USED = True
        return _AUFallbackTZ(name)


def parse_hours(value) -> tuple[int, int] | None:
    """'9:00-17:30' -> (540, 1050) minutes; 'closed'/invalid -> None."""
    if not value or str(value).strip().lower() in ("closed", "-", "n/a", ""):
        return None
    m = re.match(r"\s*(\d{1,2})(?::(\d{2}))?\s*(am|pm)?\s*[-–to]+\s*(\d{1,2})(?::(\d{2}))?\s*(am|pm)?\s*$", str(value), re.I)
    if not m:
        return None
    h1, m1, ap1, h2, m2, ap2 = m.groups()
    def mins(h, mm, ap):
        h = int(h); mm = int(mm or 0)
        if ap:
            ap = ap.lower()
            if ap == "pm" and h < 12:
                h += 12
            if ap == "am" and h == 12:
                h = 0
        return h * 60 + mm
    a, b = mins(h1, m1, ap1), mins(h2, m2, ap2)
    if b <= a and not ap2:
        b += 12 * 60  # "9-5" style
    return (a, b)


def fmt_minutes(m: int) -> str:
    h, mm = divmod(m, 60)
    suffix = "am" if h < 12 else "pm"
    h12 = h % 12 or 12
    return f"{h12}:{mm:02d}{suffix}" if mm else f"{h12}{suffix}"


@dataclass
class ToolContext:
    customer: dict | None = None
    customer_orders: list[dict] = field(default_factory=list)      # summaries of the signed-in customer's orders
    referenced_orders: list[dict] = field(default_factory=list)    # own orders explicitly mentioned (full summary)
    denied_orders: list[str] = field(default_factory=list)         # mentioned numbers not on this account
    stores: list[dict] = field(default_factory=list)
    products: list[dict] = field(default_factory=list)
    intents: list[str] = field(default_factory=list)
    now_local: str = ""
    unknown_store: str | None = None          # a store name the customer used that VoltMart doesn't have ("Chadstone")
    requested_product: str | None = None      # a model we don't stock ("Sony WH-1000XM5")
    product_suggestions: list[dict] = field(default_factory=list)

    def referenced_statuses(self) -> list[str]:
        return [o["status"] for o in self.referenced_orders]

    def as_dict(self) -> dict:
        return {"customer": self.customer, "customer_orders": self.customer_orders,
                "referenced_orders": self.referenced_orders, "denied_orders": self.denied_orders,
                "stores": self.stores, "products": self.products, "intents": self.intents, "now_local": self.now_local,
                "unknown_store": self.unknown_store, "requested_product": self.requested_product,
                "product_suggestions": self.product_suggestions}


class Tools:
    def __init__(self, data: DataStore, tz_name: str = "Australia/Melbourne"):
        self.data = data
        self.tz_name = tz_name
        self.product_index = BM25Index([
            (str(p.get("sku", "")).upper(), textproc.tokens(" ".join([
                str(p.get("name", "")), (" " + str(p.get("brand", ""))) * 2, str(p.get("category", "")),
                " ".join(map(str, p.get("tags", []))), str(p.get("sku", ""))])))
            for p in data.products if p.get("sku")
        ])
        self.store_index = BM25Index([
            (str(s.get("store_id")), textproc.tokens(" ".join([
                str(s.get("name", "")), (" " + str(s.get("suburb", ""))) * 2, str(s.get("state", "")), str(s.get("address", ""))])))
            for s in data.stores if s.get("store_id")
        ])
        self.product_profile = {str(p.get("sku", "")).upper(): self._profile(p) for p in data.products if p.get("sku")}
        # VoltMart store names, suburbs and state names: where the customer wants it, never what (post-audit F6)
        places = {textproc.fold(str(s.get(k, ""))).replace("voltmart ", "").strip() for s in data.stores for k in ("name", "suburb")}
        places |= set(STATE_NAMES)
        places = sorted((p for p in places if len(p) >= 3), key=len, reverse=True)
        self._place_re = re.compile(r"\b(?:" + "|".join(re.escape(p) for p in places) + r")\b", re.I) if places else None

    @staticmethod
    def _profile(p: dict) -> tuple[frozenset, bool, frozenset]:
        """(variant words in the name, is a game/accessory, its platform words) for ranking."""
        name = str(p.get("name", ""))
        name_toks = set(textproc.tokens(name))
        tags = {str(t).lower() for t in p.get("tags", [])}
        companion = bool(tags & COMPANION_TAGS) or str(p.get("category", "")).strip().lower() == "accessories"
        platform: set[str] = set()
        if companion:   # "Galactic Racers 2 (PS5)", "Case for iPhone 6.1-inch", "Xbox Wireless Controller" + tag xbox
            for part in re.findall(r"\(([^)]*)\)", name):
                platform.update(textproc.tokens(part))
            m = re.search(r"\bfor\b(.*)$", name, re.I)
            if m:
                platform.update(textproc.tokens(m.group(1)))
            platform.update(t for tag in tags for t in textproc.tokens(tag) if t in PLATFORM_WORDS)
            platform.update(name_toks & PLATFORM_WORDS)
        return frozenset(name_toks & VARIANT_WORDS), companion, frozenset(platform)

    def _rank_tier(self, hit, query: set[str]) -> int:
        """0 = what the customer named; 1 = a variant they did not name (Pro, Slim, Max, bundle); 2 = a game or accessory
        that matched only on its platform ("PS5" -> "Galactic Racers 2 (PS5)")."""
        variants, companion, platform = self.product_profile.get(hit.id, (frozenset(), False, frozenset()))
        if companion and hit.matched and set(hit.matched) <= platform:
            return 2
        return 1 if variants - query else 0

    def product_query(self, text: str) -> list[str]:
        """Catalogue search terms: the product words only. Competitor names, VoltMart store, suburb and state names, order
        numbers, intent words ("in stock", "how much") and price-comparison words ("cheaper", "for less", "match") are
        removed, and simple plurals get their singular's synonyms ("PS5s")."""
        t = guardrails.remove_competitor_names(ORDER_RE.sub(" ; ", text or ""))
        t = STATE_CODE_RE.sub(" ; ", t)
        folded = textproc.fold(t)
        if self._place_re is not None:
            folded = self._place_re.sub(" ; ", folded)
        # "What's the phone number for your Perth store?" asks for a store's contact details, not for phones (round 4 fix
        # pass); on a store question the contact and opening-hours words go too
        folded = STORE_CONTACT_RE.sub(" ; ", folded)
        if STORE_INTENT_RE.search(folded) or OPEN_NOW_RE.search(folded):
            folded = STORE_DETAIL_RE.sub(" ; ", folded)
        return [w for w in textproc.query_tokens(folded, plurals=True)
                if w not in textproc.PRODUCT_INTENT_WORDS and w not in textproc.PRODUCT_NOISE_WORDS]

    # ------------------------------------------------------------------ orders
    def order_summary(self, order: dict, full: bool = True) -> dict:
        items = []
        for it in order.get("items", []):
            sku = it.get("sku") if isinstance(it, dict) else str(it)
            qty = it.get("qty", 1) if isinstance(it, dict) else 1
            items.append({"sku": sku, "name": self.data.product_name(sku), "qty": qty})
        status = order.get("status", "processing")
        store = self.data.store_by_id.get(str(order.get("store_id"))) if order.get("store_id") else None
        out = {
            "order_number": order["order_number"],
            "status": status,
            "status_label": STATUS_LABELS.get(status, status.replace("_", " ").title()),
            "placed_date": order.get("placed_date"),
            "eta": order.get("eta"),
            "delivery_method": order.get("delivery_method"),
            "carrier": order.get("carrier"),
            "store": store.get("name") if store else None,
            "items": items,
            "total_aud": order.get("total_aud"),
            "status_note": order.get("status_note") or None,
            "original_eta": order.get("original_eta") if order.get("original_eta") != order.get("eta") else None,
            "collect_by": order.get("collect_by") or None,
            "last_update": order.get("last_update") or None,
        }
        if full:
            out["timeline"] = self.timeline(status, order.get("delivery_method"))
        return out

    @staticmethod
    def timeline(status: str, method: str | None = None) -> list[dict]:
        steps = list(TRACK_STEPS)
        if status == "ready_for_collection" or (method and "collect" in str(method).lower()):
            steps = ["processing", "packed", "ready_for_collection", "delivered"]
        if status in steps:
            idx = steps.index(status)
        elif status in ("delayed", "lost_in_transit"):
            idx = steps.index("shipped") if "shipped" in steps else 1
        elif status in ("cancelled", "returned"):
            return [{"step": status, "label": STATUS_LABELS.get(status, status), "state": "exception"}]
        else:
            idx = 0
        out = []
        for i, st in enumerate(steps):
            state = "done" if i < idx else ("current" if i == idx else "todo")
            label = STATUS_LABELS.get(st, st)
            if st == "delivered" and "collect" in str(method or "").lower():
                label = "Collected"
            out.append({"step": st, "label": label, "state": state})
        if status in ("delayed", "lost_in_transit"):
            out.insert(idx + 1, {"step": status, "label": STATUS_LABELS[status], "state": "exception"})
        return out

    def customer_orders(self, customer_id: str | None) -> list[dict]:
        if not customer_id:
            return []
        orders = [o for o in self.data.orders if str(o.get("customer_id")) == str(customer_id)]
        orders.sort(key=lambda o: str(o.get("placed_date") or ""), reverse=True)
        return [self.order_summary(o, full=False) for o in orders]

    def lookup_order(self, customer_id: str | None, order_number: str) -> dict:
        """Access-controlled lookup. Never reveals whether someone else's order exists."""
        num = normalise_order_number(order_number)
        order = self.data.order_by_number.get(num)
        if order and customer_id and str(order.get("customer_id")) == str(customer_id):
            return {"status": "ok", "order": self.order_summary(order)}
        return {"status": "not_available", "order_number": num,
                "message": "This order number is not linked to the signed-in customer's account."}

    @staticmethod
    def extract_order_numbers(text: str) -> list[str]:
        nums = [normalise_order_number("VM-" + m.group(1)) for m in ORDER_RE.finditer(text or "")]
        nums += [normalise_order_number("VM-" + m.group(1)) for m in BARE_ORDER_RE.finditer(text or "")]
        seen, out = set(), []
        for n in nums:
            if n not in seen:
                seen.add(n)
                out.append(n)
        return out

    # ------------------------------------------------------------------ stores
    def now(self, override: str | None = None) -> datetime:
        tz = tz_for(self.tz_name)
        if override:
            try:
                dt = datetime.fromisoformat(override)
                return dt.astimezone(tz) if dt.tzinfo else dt.replace(tzinfo=tz)
            except ValueError:
                pass
        return datetime.now(tz)

    def store_status(self, store: dict, now: datetime) -> dict:
        tz = tz_for(store.get("timezone") or STATE_TZ.get(str(store.get("state", "")).upper(), self.tz_name))
        local = now.astimezone(tz)
        day = DAYS[local.weekday()]
        today = parse_hours(store.get("hours", {}).get(day))
        minute = local.hour * 60 + local.minute
        open_now = bool(today and today[0] <= minute < today[1])
        if open_now:
            detail = f"Open now — closes {fmt_minutes(today[1])} today"
        elif today and minute < today[0]:
            detail = f"Closed now — opens {fmt_minutes(today[0])} today"
        else:
            detail = "Closed now"
            for add in range(1, 8):
                d = DAYS[(local.weekday() + add) % 7]
                h = parse_hours(store.get("hours", {}).get(d))
                if h:
                    when = "tomorrow" if add == 1 else d.capitalize()
                    detail = f"Closed now — opens {fmt_minutes(h[0])} {when}"
                    break
        return {"open_now": open_now, "status_text": detail, "local_time": local.strftime("%a %H:%M"),
                "timezone": getattr(tz, "key", str(tz)), "today_hours": store.get("hours", {}).get(day, "unknown")}

    def store_summary(self, store: dict, now: datetime) -> dict:
        out = {k: store.get(k) for k in ("store_id", "name", "state", "suburb", "address", "phone")}
        out["hours"] = {d: store.get("hours", {}).get(d, "unknown") for d in DAYS}
        out["services"] = store.get("services", [])
        out.update(self.store_status(store, now))
        return out

    def mentioned_stores(self, text: str) -> list[dict]:
        """Stores named in the text by suburb or store name (e.g. "Box Hill", "Perth CBD")."""
        folded = textproc.fold(text)
        direct = []
        for s in self.data.stores:
            names = {textproc.fold(str(s.get("suburb", ""))), textproc.fold(str(s.get("name", ""))).replace("voltmart ", "")}
            if any(n and re.search(rf"\b{re.escape(n)}\b", folded) for n in names):
                direct.append(s)
        return direct

    _NOT_A_STORE_NAME = {"the", "a", "an", "your", "my", "our", "this", "that", "which", "what", "any", "every", "each", "nearest",
                         "closest", "local", "online", "voltmart", "main", "big", "new", "other", "same", "physical", "retail",
                         "flagship", "nearby", "near", "best", "biggest", "next", "one", "two", "store", "shop", "app", "web",
                         "website", "electronics", "apple", "samsung", "is", "are", "in", "at", "of", "to", "do", "does", "you",
                         "open", "close", "nearer", "city", "cbd", "it", "there", "here", "i", "me", "we",
                         # determiners and comparatives (post-audit F6): "Another store down the road…" is not a store
                         # called "Another"
                         "another", "some", "others", "different", "certain", "these", "those", "their", "his", "her", "its",
                         "all", "no", "few", "several", "many", "most", "either", "neither", "both", "whichever", "whatever",
                         "usual", "regular", "favourite", "favorite", "competitor", "competing", "rival", "cheaper",
                         "cheapest", "closer", "bigger", "larger", "smaller", "first", "last", "previous", "second",
                         "department"}

    def unknown_store_name(self, text: str) -> str | None:
        """'Is the Chadstone store open?' / 'store in Chadstone' -> 'Chadstone' when VoltMart has no such store."""
        cands = re.findall(r"\b([A-Z][a-z]{2,}(?:\s+[A-Z][a-z]{2,})?)\s+(?:store|shop|branch|showroom)\b", text or "")
        cands += re.findall(r"\b(?:store|shop|branch)\s+(?:in|at|near)\s+([A-Z][a-z]{2,}(?:\s+[A-Z][a-z]{2,})?)\b", text or "")
        for c in cands:
            if guardrails.competitor_names(c):
                continue   # "the Harvey Norman store" is another retailer, not a VoltMart store to deny by name (F6)
            words = [w for w in c.split() if w.lower() not in self._NOT_A_STORE_NAME]
            if not words:
                continue
            name = " ".join(words)
            folded = textproc.fold(name)
            if folded in STATE_NAMES or name.upper() in STATE_TZ:
                continue
            if any(folded in textproc.fold(f"{s.get('suburb', '')} {s.get('name', '')}") for s in self.data.stores):
                continue
            return name
        return None

    def find_stores(self, text: str, customer: dict | None, now: datetime, k: int = 3) -> list[dict]:
        if not self.data.stores:
            return []
        folded = textproc.fold(text)
        direct = self.mentioned_stores(text)
        if direct:
            return [self.store_summary(s, now) for s in direct[:k]]
        # an explicit postcode wins over the customer's preferred store
        m = re.search(r"\b(?:postcode|post code|near|around|close to|closest to|nearest to|in)\s*(\d{4})\b", folded)
        if m and postcode_state(m.group(1)):
            pc = int(m.group(1))
            st = postcode_state(m.group(1))
            pool = [s for s in self.data.stores if str(s.get("state", "")).upper() == st] or self.data.stores
            pool = sorted(pool, key=lambda s: abs(int(s["postcode"]) - pc) if str(s.get("postcode", "")).isdigit() else 9999)
            return [self.store_summary(s, now) for s in pool[:k]]
        names_a_state = any(re.search(rf"\b{name}\b", folded) for name in STATE_NAMES) or bool(
            re.search(r"\b(VIC|NSW|QLD|SA|WA|TAS|NT|ACT)\b", text or ""))
        if (customer and customer.get("preferred_store_id") in self.data.store_by_id and not names_a_state
                and re.search(r"\b(my|nearest|closest|local|near me|nearby|close to me)\b", folded)):
            pref = self.data.store_by_id[customer["preferred_store_id"]]
            others = [s for s in self.data.stores if s is not pref and s.get("state") == pref.get("state")]
            return [self.store_summary(s, now) for s in [pref, *others][:k]]
        state = None
        for name, code in STATE_NAMES.items():
            if re.search(rf"\b{name}\b", folded):
                state = code
                break
        if not state:
            m = re.search(r"\b(VIC|NSW|QLD|SA|WA|TAS|NT|ACT)\b", text or "")
            state = m.group(1) if m else None
        if not state:
            m = re.search(r"\b(\d{4})\b", text or "")
            if m and re.search(r"\b(postcode|near|nearest|around|in)\b", folded):
                state = postcode_state(m.group(1))
        hits = self.store_index.search(textproc.query_tokens(text), k=k)
        if hits and hits[0].score > 3.0 and not state:
            return [self.store_summary(self.data.store_by_id[h.id], now) for h in hits[:k]]
        if not state and customer:
            state = postcode_state(customer.get("postcode"))
        pool = [s for s in self.data.stores if str(s.get("state", "")).upper() == (state or "")] or self.data.stores
        return [self.store_summary(s, now) for s in pool[:k]]

    # ------------------------------------------------------------------ products
    def product_summary(self, p: dict, asked_store_ids: list[str] | None = None) -> dict:
        stock = p.get("stock", {})
        online = int(stock.get("online", 0))
        stores = []
        for sid, qty in stock.items():
            if sid == "online":
                continue
            st = self.data.store_by_id.get(sid)
            stores.append({"store_id": sid, "store": st.get("name") if st else sid, "qty": int(qty)})
        stores.sort(key=lambda s: -s["qty"])
        in_store_total = sum(s["qty"] for s in stores)
        label = p.get("availability_label")   # data v3: In stock | Limited stock | Awaiting stock | Back order available | Pre-order online | No longer available
        if label:
            status = f"{label} ({online} online)" if online and label in ("In stock", "Limited stock") else label
        else:
            status = "In stock online" if online > 5 else (f"Low stock online ({online} left)" if online > 0 else "Out of stock online")
        return {"sku": p.get("sku"), "name": p.get("name"), "brand": p.get("brand"), "category": p.get("category"),
                "price_aud": p.get("price_aud"), "warranty_months": p.get("warranty_months"),
                "online_stock": online, "availability_label": label,
                "recalled": bool(p.get("recall_faq_id")), "recall_faq_id": p.get("recall_faq_id") or None,
                "release_date": p.get("release_date") or None,
                "online_status": status,
                "stores_with_stock": [s for s in stores if s["qty"] > 0][:5], "in_store_total": in_store_total,
                "asked_stores": [s for s in stores if s["store_id"] in (asked_store_ids or [])]}

    def find_products(self, text: str, k: int = 3, min_score: float = 2.5, asked_store_ids: list[str] | None = None) -> list[dict]:
        if not self.data.products:
            return []
        skus = SKU_RE.findall(text or "")
        out = [self.data.product_by_sku[s.upper()] for s in skus if s.upper() in self.data.product_by_sku]
        if not out:
            # search the catalogue with the *product* words only ("is the PS5 Pro in stock?" -> ps5 pro)
            q = self.product_query(text)
            if not q:
                return []
            numeric = {t for t in q if any(ch.isdigit() for ch in t)}
            hits = self.product_index.search(q, k=k + 3)
            if hits:
                top = hits[0].score
                kept = []
                for h in hits:
                    if h.score < max(min_score, top * 0.6) or h.coverage < 0.5:
                        continue
                    if numeric and not (numeric & set(h.matched)):
                        continue   # "iPhone 99" must not return an iPhone 16 case
                    kept.append(h)
                # the product matching most of the customer's words first; among equally good matches, the base model,
                # then variants the customer didn't name, then games/accessories for it (F6). Round 4 fix pass: coverage
                # comes before the tier, so "Galaxy Buds" finds the Galaxy Buds Pro, not the Galaxy S phone.
                qset = set(q)
                kept.sort(key=lambda h: (-round(h.coverage, 2), self._rank_tier(h, qset), -h.score, h.id))
                out.extend(self.data.product_by_sku[h.id] for h in kept)
        return [self.product_summary(p, asked_store_ids) for p in out[:k]]

    # ------------------------------------------------------------------ context
    def gather(self, message: str, history_user_texts: list[str], customer_id: str | None, now: datetime) -> ToolContext:
        ctx = ToolContext()
        ctx.now_local = now.strftime("%A %d %B %Y, %H:%M %Z")
        customer = self.data.customer(customer_id)
        if customer:
            ctx.customer = {"customer_id": customer.get("customer_id"), "display_name": customer.get("display_name"),
                            "postcode": customer.get("postcode"), "preferred_store_id": customer.get("preferred_store_id")}
        ctx.customer_orders = self.customer_orders(customer_id)

        nums = self.extract_order_numbers(message)
        follow_up = bool(ORDER_INTENT_RE.search(message) or MY_ORDER_RE.search(message)
                         or re.search(r"\b(it|it's|its|that|this|the same one|that one|the delayed one)\b", message, re.I))
        if not nums and follow_up:
            # follow-up turns: "when will it arrive?" refers to the order discussed earlier
            for prev in reversed(history_user_texts[-4:]):
                nums = self.extract_order_numbers(prev)
                if nums:
                    break
        for n in nums:
            res = self.lookup_order(customer_id, n)
            if res["status"] == "ok":
                ctx.referenced_orders.append(res["order"])
            else:
                ctx.denied_orders.append(n)   # also for follow-ups ("it's my order, just tell me") — still refused

        if nums or ORDER_INTENT_RE.search(message) or MY_ORDER_RE.search(message):
            ctx.intents.append("order")
        named = self.mentioned_stores(message)
        if STORE_INTENT_RE.search(message) or OPEN_NOW_RE.search(message) or named:
            ctx.intents.append("store")
            ctx.stores = self.find_stores(message, customer, now)
        if "store" in ctx.intents and not named:
            ctx.unknown_store = self.unknown_store_name(message)
            if ctx.unknown_store:   # nearest real stores: the customer's preferred store and its state first
                ctx.stores = self.find_stores("nearest store", customer, now)
        asked = [s.get("store_id") for s in named]
        identity_only = bool(re.search(r"\b(am i (talking|speaking|chatting) (to|with)|are you (a |an )?(real|human|bot|robot|ai|person|machine))\b",
                                       message, re.I)) and not STOCK_INTENT_RE.search(message)
        products = [] if identity_only else self.find_products(message, asked_store_ids=asked)
        # elliptical follow-up ("is there one at Box Hill?"): reuse the product from the previous user turn
        prev_texts = [t for t in history_user_texts if not ORDER_RE.fullmatch(t.strip())]
        if prev_texts and re.search(r"\b(one|it|that|them|those|this one)\b", message, re.I) and not SKU_RE.search(message):
            prev_products = self.find_products(prev_texts[-1], asked_store_ids=asked)
            if prev_products:
                products = prev_products
        if STOCK_INTENT_RE.search(message) or (products and not ctx.referenced_orders and "order" not in ctx.intents):
            if products:
                ctx.intents.append("product")
                ctx.products = products
            elif STOCK_INTENT_RE.search(message):
                ctx.intents.append("product")
                ctx.requested_product, ctx.product_suggestions = self.unstocked_model(message, asked)
        return ctx

    def unstocked_model(self, text: str, asked_store_ids=None) -> tuple[str | None, list[dict]]:
        """A specific model we don't carry -> (name as typed, up to 2 similar products from the same brand/category)."""
        # competitor, store and state names are not model names (post-audit F6); "; " breaks a candidate in two
        text = guardrails.remove_competitor_names(ORDER_RE.sub(" ; ", text or ""))
        text = STATE_CODE_RE.sub(" ; ", text)
        if self._place_re is not None:
            text = self._place_re.sub(" ; ", text)
        m, pos = None, 0
        while True:
            m = MODEL_NAME_RE.search(text, pos)
            first = m.group(1).split()[0] if m else ""
            if not m or first.lower() not in QUESTION_WORDS:
                break
            pos = m.start(1) + len(first)   # "How much is the Sony WH-1000XM6?": skip "How", look again from "much"
        requested = None
        if m:
            words = [w for w in m.group(1).split() if textproc.stem(w.lower()) not in textproc.PRODUCT_INTENT_WORDS
                     and textproc.stem(w.lower()) not in textproc.PRODUCT_NOISE_WORDS]
            if words and any(any(ch.isdigit() for ch in w) for w in words):
                requested = " ".join(words)
        if not requested:
            return None, []
        q = [t for t in textproc.query_tokens(requested) if not any(ch.isdigit() for ch in t)]
        hits = self.product_index.search(q, k=3) if q else []
        sugg = [self.product_summary(self.data.product_by_sku[h.id], asked_store_ids) for h in hits if h.score >= 2.0][:2]
        return requested, sugg
