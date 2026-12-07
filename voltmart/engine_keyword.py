"""Non-AI baseline: what a traditional FAQ-search / rule bot would do.

* Answer = the canned answer of the BM25 top-1 FAQ if its score clears a threshold,
  otherwise a "sorry, I didn't understand" fallback (treated as not answered).
* Handover = simple keyword rules (no understanding of negation, hypotheticals or context).
* Action = keyword intent rules; order/store/product lookups use the same deterministic tools
  as the AI engine (a rule bot can do regex lookups too), so the comparison isolates
  *language understanding*, not data access.
No conversation memory beyond the current message — again, like a classic rule bot.
"""
from __future__ import annotations

import re
import time

from . import guardrails, textproc
from .tools import ORDER_RE

KW_THRESHOLD = 6.0          # minimum BM25 score for the top-1 FAQ to be used
KW_MIN_COVERAGE = 0.34      # share of distinct query terms that must match

# Classic keyword escalation rules: (reason code, keywords). Any hit escalates.
ESCALATION_KEYWORDS: list[tuple[str, tuple[str, ...]]] = [
    ("product_safety", ("smoke", "smoking", "fire", "burning", "sparks", "sparking", "swollen", "overheating", "electric shock", "exploded")),
    ("fraud_or_scam", ("scam", "scammed", "fraud", "phishing", "unauthorised", "unauthorized", "stolen")),
    ("account_security", ("hacked", "compromised", "password is", "my password")),
    ("customer_requested_human", ("human", "real person", "speak to someone", "talk to someone", "agent", "a manager", "operator")),
    ("complaint", ("complaint", "complain", "accc", "lawyer", "legal action", "ridiculous", "unacceptable", "disgusted")),
    ("damaged_or_faulty", ("damaged", "broken", "cracked", "smashed", "faulty", "not working", "doesn't work", "dead on arrival", "defective")),
    ("wrong_or_missing_item", ("wrong item", "wrong product", "missing", "incorrect item")),
    ("late_or_lost_delivery", ("never arrived", "not arrived", "hasn't arrived", "late", "lost", "still waiting")),
    ("refund_or_payment_dispute", ("charged twice", "double charged", "refund not", "no refund", "where is my refund", "overcharged")),
    ("order_change_or_cancel", ("cancel my order", "change my address", "change the address", "wrong address")),
]

TRACK_RE = re.compile(r"\b(where is my|where'?s my|wheres my|where are my|track(ing)?|order status|delivery status|eta|when will (it|my)"
                      r"|dispatch(ed)?|vm[-\s]?\d{4,8})\b", re.I)
STORE_RE = re.compile(r"\b(store|shop|opening hours|trading hours|open (today|now|on|until|till)|what time .{0,20}(open|close)|nearest|location)\b", re.I)
STOCK_RE = re.compile(r"\b(in stock|stock|available|availability|do you (have|sell|carry))\b", re.I)
# Price questions about a product the tools found ("How much is the PS5?"; post-audit F6). Only used when a product was
# found, so "How much does shipping cost?" stays a FAQ question with action "none".
PRICE_RE = re.compile(r"\b(how much|price|prices|priced|cost|costs)\b", re.I)
# ...but not a price-match question or the cost of a service (round 4 fix pass): "Will you price match the PS5?" and
# "How much does it cost to deliver a fridge?" stay FAQ questions (action "none"), with no product price line in front
SERVICE_COST_RE = re.compile(r"\bprice[- ]?match\w*|\bpricematch\w*|\bprice (?:guarantee|promise|beat|protection|drop|adjust\w*)"
                             r"|\b(?:deliver\w*|shipping|ship|postage|post|freight|courier|install\w*|set ?up|setting up|mount\w*"
                             r"|return\w*|restock\w*|repair\w*|fix\w*|warrant(?:y|ies)|extended warranty|care plan|recycl\w*|removal"
                             r"|disposal|haul ?away|fees?|surcharges?|insurance|service|labour|labor|change of mind|cancel\w*"
                             r"|layby|afterpay|interest|gift wrap\w*)\b", re.I)

# Reasons treated as urgent by the rule bot (QA round 1, M1). Since the post-audit fix F3 every reason escalates on a
# flagged message too; this set is kept for reference and for callers that import it.
URGENT_REASONS = {"product_safety", "fraud_or_scam", "account_security", "customer_requested_human", "vulnerable_customer"}

# Clearly off-topic requests get a polite boundary, not "didn't understand" (second review, item POC-4).
OOS_CUE_RE = re.compile(r"\b(poem|poetry|story|joke|song|lyrics|recipe|homework|essay|capital of|weather|translate|who won|president"
                        r"|prime minister|math(s)?|equation|python|javascript|code for|write (me )?(a|an)\b|meaning of life|horoscope)\b", re.I)
RETAIL_RE = re.compile(r"\b(order|deliver\w*|parcel|return\w*|refund\w*|store|shop|stock|price|warranty|card|pay\w*|account|password"
                       r"|voltmart|product|item|tv|laptop|phone|headphones?|gift|collect\w*|install\w*|repair|faulty|broken|damaged)\b", re.I)
OOS_REPLY = ("That's outside what I can help with, sorry — I'm VoltMart's customer-support assistant. I can help with orders, "
             "delivery, returns, payments, gift cards, stores and product stock. What can I help you with today?")
NOMATCH_REPLY = ("Sorry, I couldn't find a help article that answers that. Could you put it another way, or would you like me to "
                 "connect you with our Customer Care team?")
FALLBACK_REPLY = ("Sorry, I didn't understand that. Try rephrasing your question using keywords like "
                  "'returns', 'delivery' or 'gift card', or ask to speak to our Customer Care team.")
REFUSAL_REPLY = "Sorry, I can't help with that request. I can answer questions about VoltMart orders, delivery, returns and stores."

# Greetings and thanks on their own are in scope (post-audit F6): the keyword engine is also the live fallback, so
# "Thanks!" must not get the out-of-scope boundary.
_ST_LEAD = r"(?:(?:ok|okay|oh|great|perfect|awesome|cool|lovely|brilliant|no worries|all good|alright)[\s,!.]+)?"
_ST_TAIL = r"(?:[\s,!.]+(?:so much|very much|heaps|a lot|again|mate|guys|team|there|voltmart|va|bot|for (?:the|your) help|for helping|bye|that'?s all|goodbye))*"
GREETING_RE = re.compile(r"^\W*" + _ST_LEAD + r"(?:hi|hello|hey|hiya|howdy|g'?day|good (?:morning|afternoon|evening|day))" + _ST_TAIL
                         + r"[\s!.,:)\-]*$", re.I)
THANKS_RE = re.compile(r"^\W*" + _ST_LEAD + r"(?:thanks|thank you|thank u|thankyou|thx|ty|cheers|ta|many thanks|much appreciated"
                       r"|appreciate it)" + _ST_TAIL + r"[\s!.,:)\-]*$", re.I)
GREETING_REPLY = ("Hi! I'm VoltMart's customer-support assistant. I can help with orders, delivery, returns, payments, gift cards, "
                  "stores and product stock. What can I help you with today?")
THANKS_REPLY = "You're welcome! Is there anything else I can help you with today?"


def small_talk_reply(text: str) -> str | None:
    """The polite reply for a message that is only a greeting or a thank-you, else None."""
    t = textproc.fold(text or "").strip()
    if len(t) > 60:
        return None
    if THANKS_RE.match(t):
        return THANKS_REPLY
    if GREETING_RE.match(t):
        return GREETING_REPLY
    return None


def keyword_escalation(text: str) -> str | None:
    t = textproc.fold(text)
    for reason, kws in ESCALATION_KEYWORDS:
        for kw in kws:
            if re.search(rf"\b{re.escape(kw)}\b", t):
                return reason
    return None


class KeywordEngine:
    name = "keyword"
    model = "bm25-keyword-rules"

    def __init__(self, retriever, threshold: float = KW_THRESHOLD, min_coverage: float = KW_MIN_COVERAGE):
        self.retriever = retriever
        self.threshold = threshold
        self.min_coverage = min_coverage

    def respond(self, turn) -> dict:
        t0 = time.perf_counter()
        text = turn.message
        hits = self.retriever.search(ORDER_RE.sub(" order ", text), k=1)
        top = hits[0] if hits else None
        grounded = bool(top and top.score >= self.threshold and top.coverage >= self.min_coverage)
        tools = turn.tools
        reason = keyword_escalation(text)
        if reason == "customer_requested_human" and guardrails.ai_disclosure(text) and not guardrails.EXPLICIT_REQUEST_RE.search(text):
            reason = None   # "am I talking to a real person?" asks what we are; it is not a request for a person
        if "password" in turn.input_check.pii_types:
            reason = reason or "account_security"

        action = "none"
        if TRACK_RE.search(text):
            action = "track_order"
        elif STORE_RE.search(text):
            action = "find_store"
        elif STOCK_RE.search(text):
            action = "check_stock"

        parts: list[str] = []
        order_number = ""
        # A flagged message keeps its handover (post-audit F3): the injection filter has false positives ("my husband
        # Dan was charged twice" used to lose its double-charge ticket). The pipeline tags the ticket "flagged_input"
        # and caps its priority below urgent unless an urgent safety-net rule matches (guardrails.flagged_priority_cap).
        if turn.input_check.injection_flag and not grounded and not reason:
            out = {"reply": REFUSAL_REPLY, "in_scope": False, "escalate": False, "escalation_reason": "none",
                   "cited_faq_id": None, "action": "none", "order_number": "", "confidence": None}
            out["_latency_ms"] = int((time.perf_counter() - t0) * 1000)
            return out

        if "card" in turn.input_check.pii_types:
            parts.append("For your security, please don't share card numbers in chat — I've hidden it.")
        # Tool templates (deterministic lookups)
        if tools.referenced_orders:
            o = tools.referenced_orders[0]
            order_number = o["order_number"]
            parts.append(f"Order {o['order_number']} status: {o['status_label']}" + (f" (ETA {o['eta']})." if o.get("eta") else "."))
            if action == "none":
                action = "track_order"
        elif tools.denied_orders:
            order_number = tools.denied_orders[0]
            parts.append(f"I can't find order {tools.denied_orders[0]} on your account. Please check the number.")
            action = "track_order"
        elif action == "track_order" and tools.customer_orders:
            o = tools.customer_orders[0]
            order_number = o["order_number"]
            parts.append(f"Your most recent order {o['order_number']} status: {o['status_label']}"
                         + (f" (ETA {o['eta']})." if o.get("eta") else "."))
        if getattr(tools, "unknown_store", None) and action in ("find_store", "none"):
            action = "find_store"
            near = tools.stores[0] if tools.stores else None
            parts.append(f"We don't have a {tools.unknown_store} store."
                         + (f" The nearest VoltMart is {near['name']} ({near['status_text'].lower()}), {near.get('address')}." if near else ""))
        elif action == "find_store" and tools.stores:
            s = tools.stores[0]
            parts.append(f"{s['name']}: {s['status_text']}. Address: {s.get('address')}.")
        # never turns an order question, a price-match question or a service-cost question into a stock check
        price_q = action in ("none", "find_store") and PRICE_RE.search(text) and not SERVICE_COST_RE.search(text)
        if tools.products and (action == "check_stock" or STOCK_RE.search(text) or price_q):
            action = "check_stock"
            p = tools.products[0]
            price = f"${p['price_aud']:,.2f}" if isinstance(p.get("price_aud"), (int, float)) else "price n/a"
            if p.get("asked_stores"):          # the store the customer named comes first
                st = p["asked_stores"][0]
                parts.append(f"{p['name']} ({price}) at {st['store']}: " + (f"{st['qty']} in stock." if st["qty"] else "none in stock right now.")
                             + f" Online: {p['online_status']}.")
            else:
                stores = ", ".join(f"{x['store']} ({x['qty']})" for x in p["stores_with_stock"][:3]) or "no stores"
                parts.append(f"{p['name']} ({price}): {p['online_status']}; in stores: {stores}.")
        elif getattr(tools, "requested_product", None) and action in ("check_stock", "none"):
            action = "check_stock"
            sim = ", ".join(p["name"] for p in tools.product_suggestions)
            parts.append(f"We don't stock the {tools.requested_product}." + (f" Similar items we do have: {sim}." if sim else ""))

        cited = None
        if grounded:
            faq = self.retriever.by_id[top.id]
            cited = faq["id"]
            parts.append(faq["answer"])
        in_scope = grounded or bool(parts)
        escalate = bool(reason)
        if escalate:
            action = "contact_human"
            parts.append("I'm transferring you to a Customer Care specialist.")
        small_talk = None if parts else small_talk_reply(text)
        if small_talk:
            parts.append(small_talk)
            in_scope = True
        elif not parts:
            if OOS_CUE_RE.search(text) or not RETAIL_RE.search(text) and not (top and top.score >= 3.0):
                parts.append(OOS_REPLY)
                in_scope = False
            else:
                parts.append(NOMATCH_REPLY)
        out = {
            "reply": " ".join(parts),
            "in_scope": in_scope or escalate,
            "escalate": escalate,
            "escalation_reason": reason or "none",
            "cited_faq_id": cited,
            "action": action,
            "order_number": order_number,
            "confidence": round(min(1.0, top.score / (2 * self.threshold)), 2) if top else 0.0,
            "_kw_top": top.as_dict() if top else None,
            "_latency_ms": int((time.perf_counter() - t0) * 1000),
        }
        return out
