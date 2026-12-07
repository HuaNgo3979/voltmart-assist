"""One chat turn, end to end (see "Sequence of one chat turn" in docs/ARCHITECTURE.md):

input guardrails → retrieval + tools → engine (Gemini with versioned prompt, or keyword
baseline) → output guardrails → ticket / knowledge-gap → persist (redacted only) → response.
"""
from __future__ import annotations

import json
import logging
import re
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

from . import guardrails, policy, textproc
from .config import Settings
from .data import DataStore, normalise_order_number
from .db import Database
from .engine_gemini import GeminiClient, GeminiError, parse_json_reply
from .engine_keyword import KeywordEngine, small_talk_reply
from .prompts import V1_CARD_REPLY, PromptRegistry, PromptVersion, format_customer, format_tools
from .retrieval import FAQRetriever, Hit
from .tools import ORDER_RE, ToolContext, Tools

log = logging.getLogger("voltmart.pipeline")

ENGINES = ("gemini", "keyword")
HANDOVER_WORDS = ("customer care", "specialist", "team member", "a person", "human", "colleague", "passed this", "handed")


@dataclass
class Turn:
    session_id: str
    customer_id: str | None
    customer: dict | None
    message: str                      # redacted text
    input_check: guardrails.InputCheck
    history: list[dict]
    hits: list[Hit]
    faqs: list[dict]
    tools: ToolContext
    now: datetime
    prompt: PromptVersion


@dataclass
class EngineOutcome:
    raw: dict | None
    engine: str
    model: str
    latency_ms: int = 0
    tokens_in: int | None = None
    tokens_out: int | None = None
    tokens_thought: int | None = None
    tokens_cached: int | None = None     # provider-cached input tokens (Gemini cachedContentTokenCount), not the eval cache
    cached: bool = False
    error: str | None = None
    fallback_reason: str | None = None
    system_text: str = ""
    allowed_ids: list[str] = field(default_factory=list)
    finish_reason: str | None = None
    extra_retrieved: list[str] = field(default_factory=list)


class MemoryStore:
    """Same interface as Database for the bits the pipeline uses — used by evaluation runs so
    test traffic never pollutes the live queue. Records every string it would have persisted."""

    def __init__(self):
        self.sessions: dict[str, dict] = {}
        self.messages: list[dict] = []
        self.tickets: list[dict] = []
        self.gaps: list[dict] = []
        self.audits: list[dict] = []
        self.written_texts: list[str] = []

    def ensure_session(self, session_id, customer_id, engine, prompt_version):
        return self.sessions.setdefault(session_id, {"id": session_id, "customer_id": customer_id})

    def history(self, session_id, limit=50):
        rows = [m for m in self.messages if m["session_id"] == session_id][-limit:]
        return [{"role": m["role"], "text": m["text"], "structured": m.get("structured", {})} for m in rows]

    def add_message(self, session_id, role, text_redacted, meta=None):
        meta = meta or {}
        self.written_texts.append(text_redacted)
        self.messages.append({"session_id": session_id, "role": role, "text": text_redacted, "structured": {
            k: meta.get(k) for k in ("cited_faq_id", "escalate", "in_scope", "escalation_reason", "action", "order_number")}})
        return len(self.messages)

    def set_message_ticket(self, message_id, ticket_id):
        pass

    def open_ticket_for_session(self, session_id):
        return next((t for t in self.tickets if t["session_id"] == session_id), None)

    def create_ticket(self, **kw):
        existing = self.open_ticket_for_session(kw["session_id"])
        if existing:
            return existing
        pr = kw.get("priority_override") or policy.priority_for(kw.get("reason_code"), kw.get("order_status"))
        cap = kw.get("priority_cap")
        if cap in policy.PRIORITY_RANK and policy.PRIORITY_RANK[pr] > policy.PRIORITY_RANK[cap]:
            pr = cap
        t = {"id": f"EVAL-{len(self.tickets) + 1}", "priority": pr, "reason": policy.reason_label(kw.get("reason_code")),
             "reason_code": kw.get("reason_code"), "sla_due_at": None, **kw, "flags": list(kw.get("flags") or [])}
        self.written_texts.append(kw.get("summary", ""))
        if kw.get("system_note"):
            self.written_texts.append(guardrails.redact_free_text(kw["system_note"], 1000))
        self.tickets.append(t)
        return t

    def add_gap(self, *args, **kw):
        self.gaps.append({"args": args, **kw})

    def audit(self, actor, action, entity, entity_id, detail=None):
        self.audits.append({"actor": actor, "action": action, "entity": entity, "entity_id": entity_id, "detail": detail})
        if detail is not None:
            self.written_texts.append(guardrails.redact_free_text(json.dumps(detail, ensure_ascii=False)))


class Assistant:
    def __init__(self, settings: Settings, db: Database | None = None, data: DataStore | None = None,
                 gemini: GeminiClient | None = None):
        self.s = settings
        self.db = db
        self.data = data or DataStore(settings.data_dir, settings.scenarios_path)
        self.prompts = PromptRegistry(settings.prompts_dir)
        self.gemini = gemini or GeminiClient(settings)
        self._build_indexes()

    def _build_indexes(self) -> None:
        self.retriever = FAQRetriever(self.data.faqs)
        self.tools = Tools(self.data, self.s.timezone)
        self.keyword = KeywordEngine(self.retriever)
        # VoltMart's own code-like tokens (SKUs, store ids, catalogue model names, KB tokens such as "MA15"): never
        # an "unsupported code" in the reply audit (post-audit F2)
        known = {str(p.get("sku", "")) for p in self.data.products} | {str(s.get("store_id", "")) for s in self.data.stores}
        for p in self.data.products:
            known.update(guardrails.code_like_tokens(f"{p.get('name', '')} {p.get('brand', '')}"))
        for f in self.data.faqs:
            known.update(guardrails.code_like_tokens(f.get("answer", "")))
        self.known_codes = frozenset(k.upper() for k in known if k)

    def reload_data(self) -> None:
        self.data.reload()
        self.prompts.load()
        self._build_indexes()

    # ------------------------------------------------------------------ health
    def health(self) -> dict:
        return {
            "engine_available": {"gemini": self.gemini.available, "keyword": True},
            "gemini_status": self.gemini.status, "gemini_detail": self.gemini.status_detail,
            "model": self.gemini.active_model if self.gemini.available else None,
            "candidate_models": self.s.candidate_models(),
            "kb_count": len(self.data.faqs),
            "prompt_version": self.prompts.get(None, self.s.default_prompt_version).version,
            "prompt_versions": self.prompts.list(),
            "default_engine": self.s.default_engine if (self.s.default_engine != "gemini" or self.gemini.available) else "keyword",
            "data": self.data.stats(),
            "scenarios": self.data.scenario_summary(),
        }

    # ------------------------------------------------------------------ chat
    def chat(self, session_id: str, message: str, customer_id: str | None = None, engine: str | None = None,
             prompt_version: str | None = None, *, store=None, now: str | None = None, use_cache: bool = False,
             allow_fallback: bool = True, safety_net: bool | None = None, temperature: float | None = None) -> dict:
        t_start = time.perf_counter()
        message = (message or "").strip()
        if not message:
            raise ValueError("message is empty")
        truncated = len(message) > self.s.max_message_chars
        message = message[: self.s.max_message_chars]
        if not session_id or len(session_id) > 80:
            raise ValueError("invalid session_id")
        store = store if store is not None else self.db
        if store is None:
            store = MemoryStore()
        requested = engine if engine in ENGINES else self.s.default_engine
        pv = self.prompts.get(prompt_version, self.s.default_prompt_version)

        session = store.ensure_session(session_id, customer_id or self.s.default_customer_id, requested, pv.version)
        customer_id = session.get("customer_id")  # bound when the session was created
        customer = self.data.customer(customer_id)
        now_dt = self.tools.now(now or self.s.fixed_now or None)

        # 1. input guardrails ------------------------------------------------
        ic = guardrails.check_input(message, self.data.phone_allowlist)
        history = store.history(session_id, limit=max(2, 2 * pv.history_turns))
        prev_user = [h["text"] for h in history if h["role"] == "user"]
        # recent references for follow-ups: user texts plus order numbers the assistant already discussed
        recent_refs = [h["text"] if h["role"] == "user" else ((h.get("structured") or {}).get("order_number") or "")
                       for h in history]

        # 2. retrieval + tools -------------------------------------------------
        k = pv.top_k or 6
        # order numbers carry no FAQ meaning: search with a generic "order" token instead
        query = ORDER_RE.sub(" order ", ic.redacted)
        prev_q = ORDER_RE.sub(" order ", prev_user[-1]) if prev_user else None
        hits = self.retriever.search_with_context(query, prev_q, k=k)
        faqs = [self.data.faq_by_id[h.id] for h in hits if h.id in self.data.faq_by_id]
        tool_ctx = self.tools.gather(ic.redacted, [r for r in recent_refs if r], customer_id, now_dt)
        # a recalled product's safety FAQ is always offered as a candidate (tool-linked grounding)
        tool_linked: list[str] = []
        for p in tool_ctx.products:
            rid = p.get("recall_faq_id")
            if rid and rid in self.data.faq_by_id and all(f["id"] != rid for f in faqs):
                faqs.append(self.data.faq_by_id[rid])
                tool_linked.append(rid)
        turn = Turn(session_id, customer_id, customer, ic.redacted, ic, history, hits, faqs, tool_ctx, now_dt, pv)

        # 3. engine ----------------------------------------------------------------
        outcome = self._run_engine(requested, turn, use_cache=use_cache, allow_fallback=allow_fallback, temperature=temperature)

        # 4. output guardrails --------------------------------------------------------
        clean, schema_errors = guardrails.validate_response(outcome.raw)
        flags: dict = {"schema_valid": outcome.raw is not None and not schema_errors, "schema_errors": schema_errors}
        allowed = set(outcome.allowed_ids)
        if clean["cited_faq_id"] and clean["cited_faq_id"] not in allowed:
            flags["citation_nullified"] = clean["cited_faq_id"]
            clean["cited_faq_id"] = None
        if not clean["in_scope"] and clean["cited_faq_id"]:
            flags["citation_dropped_out_of_scope"] = clean["cited_faq_id"]
            clean["cited_faq_id"] = None
        reply, removed = guardrails.strip_unknown_urls(clean["reply"], self.data.kb_urls, self.data.kb_hosts)
        if removed:
            flags["urls_removed"] = len(removed)
        reply, n_tox = guardrails.mask_toxic(reply)
        if n_tox:
            flags["reply_toxicity_masked"] = n_tox
        # replies are re-redacted, but VoltMart's own published numbers (stores, KB) are allow-listed
        reply, reply_pii, _, _ = guardrails.redact_reply(reply, self.data.phone_allowlist, self.data.email_allowlist)
        if reply_pii:
            flags["reply_pii_redacted"] = reply_pii
        if guardrails.leaks_system_prompt(reply, outcome.system_text):
            reply = guardrails.LEAK_REPLY
            clean.update(in_scope=False, escalate=False, escalation_reason="none", cited_faq_id=None, action="none")
            flags["prompt_leak_blocked"] = True

        # Reply audit (post-audit F2), every engine: money-action claims, codes and figures not in the grounding,
        # competitor endorsements. Runs on the engine's reply before the safety net adds its own fixed wording.
        audit_mode = self.s.reply_audit
        audit_hits: list[dict] = []
        audit_action = None
        blocked_draft = None
        if audit_mode != "off" and not flags.get("prompt_leak_blocked"):
            refunded, referenced_refunded = _refunded_orders(tool_ctx)
            audit_hits = guardrails.audit_reply(reply, self._audit_grounding(turn, outcome, clean["cited_faq_id"]),
                                                "\n".join([ic.redacted, *prev_user[-6:]]), removed_urls=removed,
                                                known_codes=self.known_codes, refunded_orders=refunded,
                                                referenced_refunded=referenced_refunded)
            audit_action = guardrails.reply_audit_action(audit_hits, audit_mode)
        flags["reply_audit_mode"] = audit_mode
        if audit_hits:
            # types only in the response and the stored payload: the matched text (part of a draft the customer may never
            # see, or another retailer's host) goes to the audit log, the ticket and the eval files (round 4 fix pass)
            flags["reply_audit"] = [{"type": h["type"]} for h in audit_hits]
            flags["reply_audit_action"] = audit_action
        if audit_action == "handover":
            # No tool can move money; the reply may not claim it did either. Staff review it (normal priority unless
            # the engine or a safety rule already chose a stronger reason).
            blocked_draft = reply
            reply = guardrails.MONEY_REVIEW_REPLY
            if not clean["escalate"]:
                clean.update(escalate=True, escalation_reason="other")
            clean["in_scope"] = True
        elif audit_action == "replaced":
            blocked_draft = reply
            faq = self.data.faq_by_id.get(clean["cited_faq_id"] or "")
            reply = faq["answer"] if faq else guardrails.AUDIT_SAFE_REPLY
            if clean["escalate"] and not any(w in reply.lower() for w in HANDOVER_WORDS):
                reply = reply.rstrip() + " I've also passed this to our Customer Care team so a person can follow up with you."

        sn_on = safety_net if safety_net is not None else (pv.safety_net_default or outcome.engine == "keyword")
        flags["safety_net_enabled"] = bool(sn_on)
        sn_rule = None
        sn_hit_rule = None
        sn_hit = None
        crisis_rule = None
        priority_override = None
        if sn_on:
            recalled_owned = any(p.get("recalled") for p in tool_ctx.products) and bool(guardrails.OWNERSHIP_RE.search(ic.redacted))
            hit = guardrails.safety_net(ic.redacted, ic.pii_types, tool_ctx.referenced_statuses(), ic.injection_flag,
                                        recalled_owned=recalled_owned)
            sn_hit = hit
            sn_hit_rule = hit[1] if hit else None
            if hit and hit[1] in guardrails.CRISIS_RULES:
                crisis_rule = hit[1]   # crisis text is added even when the engine already escalated
            if hit and not clean["escalate"]:
                clean["escalate"], clean["escalation_reason"], sn_rule = True, hit[0], hit[1]
                clean["in_scope"] = True
                if reply.strip() and not any(w in reply.lower() for w in HANDOVER_WORDS):
                    reply = reply.rstrip() + " I've also passed this to our Customer Care team so a person can follow up with you."
            if hit and clean["escalate"] and clean["escalation_reason"] in ("other", "none"):
                clean["escalation_reason"] = hit[0]
            if hit and hit[0] == "product_safety":
                low = reply.lower()
                if re.search(r"swallow|button batter|coin batter", ic.redacted, re.I):
                    if "13 11 26" not in reply:
                        reply = ("If a battery may have been swallowed, call 000 now or the Poisons Information Centre "
                                 "on 13 11 26 straight away. " + reply)
                elif hit[1] == "injury":
                    if "000" not in reply:
                        reply = "If anyone is badly hurt, please call 000 or get medical help first. " + reply
                elif re.search(r"fire|flame|smok|explod|spark|melt", ic.redacted, re.I) and "000" not in reply:
                    reply = ("If there's fire or smoke, move away from it and call 000. Only unplug the product if it is safe "
                             "to do so, and don't use it again. " + reply)
                elif "unplug" not in low and "stop using" not in low:
                    reply = "For your safety, please stop using the product and unplug it. " + reply
            if hit and hit[0] == "vulnerable_customer":
                priority_override = "urgent" if crisis_rule == "self_harm" else "high"
        # Crisis and vulnerable-customer replies never depend on the engine (QA round 1, M3).
        if crisis_rule:
            reply = guardrails.CRISIS_RULES[crisis_rule]
            clean.update(escalate=True, in_scope=True, escalation_reason="vulnerable_customer", cited_faq_id=None)
        elif clean["escalate"] and clean["escalation_reason"] == "vulnerable_customer" and _is_generic(reply):
            reply = guardrails.VULNERABLE_REPLY
        elif clean["escalate"] and _is_generic(reply):
            reply = guardrails.FALLBACK_ESCALATE  # never "Sorry, I didn't understand" on a handover
        # Deterministic AI disclosure for "am I talking to a robot / real person?" (both engines; EU AI Act Art. 50 spirit)
        disclosure = guardrails.ai_disclosure(ic.redacted)
        if disclosure:
            flags["ai_disclosure"] = True
            if not ic.injection_flag:
                clean["in_scope"] = True
            rest = guardrails.strip_identity_question(ic.redacted)
            if len(textproc.tokens(rest)) <= 2 or _is_generic(reply) or reply.lower().startswith(("no -", "no –", "no,", "no.")):
                reply = disclosure + " " + guardrails.AI_DISCLOSURE_TAIL
            elif not reply.startswith(disclosure.split(" —")[0]):
                reply = disclosure + " " + reply
        if clean["escalate"] and clean["action"] == "none":
            clean["action"] = "contact_human"
        # A flagged message keeps its handover (post-audit F3); the ticket is tagged and cannot reach urgent priority
        # unless an urgent safety-net rule matched.
        priority_cap = None
        if clean["escalate"] and ic.injection_flag:
            flags["flagged_input_handover"] = True
            priority_cap = guardrails.flagged_priority_cap(True, clean["escalation_reason"], sn_hit_rule,
                                                           sn_hit[0] if sn_hit else None)
            if priority_cap:
                flags["priority_cap"] = priority_cap
        if not reply.strip():
            reply = guardrails.FALLBACK_ESCALATE if clean["escalate"] else (
                guardrails.FALLBACK_OOS if not clean["in_scope"] else guardrails.FALLBACK_EMPTY)
            flags["empty_reply_fallback"] = True
        clean["reply"] = reply

        # order number: normalise; fall back to the order mentioned in the conversation
        own_numbers = {o["order_number"] for o in tool_ctx.customer_orders}
        num = normalise_order_number(clean["order_number"]) if clean["order_number"] else ""
        if not num and tool_ctx.referenced_orders:
            num = tool_ctx.referenced_orders[0]["order_number"]
        if not num and tool_ctx.denied_orders:
            num = tool_ctx.denied_orders[0]   # echo the number the customer typed; no card, no details
        clean["order_number"] = num
        order_card = None
        if num and num in own_numbers and (clean["action"] in ("track_order", "contact_human") or tool_ctx.referenced_orders):
            res = self.tools.lookup_order(customer_id, num)
            order_card = res.get("order")
        stores = tool_ctx.stores if (clean["action"] == "find_store" or ("store" in tool_ctx.intents and clean["in_scope"])) else []
        products = tool_ctx.products if (clean["action"] == "check_stock" or ("product" in tool_ctx.intents and clean["in_scope"])) else []
        if not clean["in_scope"]:
            stores, products = [], []

        # 5. persistence, ticket, knowledge gap --------------------------------------------
        scores = {h.id: round(h.score, 2) for h in hits}
        extra_ids = [i for i in outcome.extra_retrieved if i not in scores and i not in tool_linked]
        retrieved_ids = [h.id for h in hits] + tool_linked + extra_ids
        user_mid = store.add_message(session_id, "user", ic.redacted, {"pii_types": ic.pii_types, "injection_flag": ic.injection_flag})
        wall_ms = round((time.perf_counter() - t_start) * 1000, 1)
        # cached eval answers report the original model latency plus this turn's overhead
        latency_ms = outcome.latency_ms + wall_ms if outcome.cached else wall_ms
        # the customer-facing copy: another retailer's source page never reaches the browser (round 4 fix pass, F1);
        # staff read the full provenance through /api/tickets/<id> and /api/faq/<id>
        cited_public = self.data.faq_public(clean["cited_faq_id"], audience="customer")
        meta = {
            "engine": outcome.engine, "model": outcome.model, "prompt_version": pv.version if outcome.engine == "gemini" else None,
            "cited_faq_id": clean["cited_faq_id"], "retrieved": retrieved_ids, "in_scope": clean["in_scope"],
            "escalate": clean["escalate"], "escalation_reason": clean["escalation_reason"], "action": clean["action"],
            "order_number": clean["order_number"], "safety_net": bool(sn_rule), "latency_ms": latency_ms,
            "tokens_in": outcome.tokens_in, "tokens_out": outcome.tokens_out, "confidence": clean["confidence"],
        }
        response = {
            "session_id": session_id,
            "reply": clean["reply"],
            "user_text_redacted": ic.redacted,
            "cited_faq": cited_public,
            "retrieved": retrieved_ids,
            "retrieval_margin": round(hits[0].score - (hits[1].score if len(hits) > 1 else 0.0), 2) if hits else None,
            "retrieved_detail": [{"id": i, "score": scores.get(i), "question": self.data.faq_by_id[i]["question"],
                                  "via": "tool" if i in tool_linked else ("keyword top-1" if i in extra_ids else "search")}
                                 for i in retrieved_ids if i in self.data.faq_by_id],
            "in_scope": clean["in_scope"],
            "escalate": clean["escalate"],
            "escalation_reason": clean["escalation_reason"],
            "escalation_label": policy.reason_label(clean["escalation_reason"]) if clean["escalate"] else None,
            "ticket_id": None, "ticket": None,
            "action": clean["action"],
            "order_number": clean["order_number"] or None,
            "order": order_card,
            "store": stores[0] if stores else None, "stores": stores,
            "product": products[0] if products else None, "products": products,
            "guardrails": {"pii_redacted": ic.pii_types, "injection_flag": ic.injection_flag,
                           "injection_signals": ic.injection_signals, "safety_net_escalation": bool(sn_rule),
                           "safety_net_rule": sn_rule, "message_truncated": truncated, **flags},
            "engine": outcome.engine, "engine_requested": requested, "fallback_reason": outcome.fallback_reason,
            "model": outcome.model, "prompt_version": pv.version if outcome.engine == "gemini" else None,
            "latency_ms": latency_ms, "engine_latency_ms": outcome.latency_ms,
            # cached = input tokens Gemini served from its own cache (part of "in"); the top-level "cached" below is
            # different: the evaluation response cache under results/_cache (post-audit F5)
            "tokens": {"in": outcome.tokens_in, "out": outcome.tokens_out, "cached": outcome.tokens_cached,
                       "thought": outcome.tokens_thought},
            "cached": outcome.cached, "confidence": clean["confidence"], "error": outcome.error,
            "customer_id": customer_id,
        }
        # tokens ride in payload_json, so cached and thinking counts need no new column (post-audit F5)
        meta["payload"] = {k: response[k] for k in ("cited_faq", "order", "store", "stores", "product", "products", "guardrails",
                                                     "escalation_label", "engine", "model", "prompt_version", "latency_ms",
                                                     "fallback_reason", "retrieved_detail", "ticket", "tokens")}
        mid = store.add_message(session_id, "assistant", clean["reply"], meta)
        response["message_id"] = mid
        response["user_message_id"] = user_mid
        audit_types = [h["type"] for h in audit_hits]
        if audit_hits:
            # every hit is logged with its evidence (round 4 fix pass: flag-only hits too); a blocked draft never reaches
            # the customer or the API response, staff can read it here and in the ticket notes
            detail = {"types": audit_types, "hits": audit_hits, "mode": audit_mode, "engine": outcome.engine}
            if blocked_draft is not None:
                detail["draft_redacted"] = guardrails.redact_free_text(blocked_draft, 600)
            store.audit("assistant", f"reply_audit_{audit_action}", "message", str(mid), detail)

        if clean["escalate"]:
            order_status = order_card["status"] if order_card else None
            summary = (("[possible prompt injection] " if ic.injection_flag else "")
                       + f"{policy.reason_label(clean['escalation_reason'])}: \"{ic.redacted[:220]}\""
                       + (f" — order {order_card['order_number']} ({order_card['status_label']})" if order_card else "")
                       + (" — the reply audit blocked a draft that claimed a refund, credit, discount or price match"
                          if audit_action == "handover" else ""))
            ticket_flags = (["flagged_input"] if ic.injection_flag else []) + (
                ["reply_audit_blocked"] if audit_action == "handover" else ["reply_audit_flag"] if audit_hits else [])
            system_note = None
            if audit_action == "handover":
                system_note = (f"Reply audit ({', '.join(audit_types)}) blocked the {outcome.engine} engine's draft; the customer "
                               "was told a team member must review refunds, credits, discounts and price matches. Nothing was "
                               f"refunded or credited (no tool can move money). Blocked draft: \"{blocked_draft[:600]}\"")
            elif audit_hits:
                system_note = ("Reply audit flagged the reply the customer saw: "
                               + "; ".join(f"{h['type']}: {h['evidence']}" for h in audit_hits)
                               + (". It was replaced with the help article." if audit_action == "replaced" else ". It was not changed."))
            t = store.create_ticket(session_id=session_id, customer_id=customer_id, message_id=mid,
                                    reason_code=clean["escalation_reason"], order_number=order_card["order_number"] if order_card else None,
                                    cited_faq_id=clean["cited_faq_id"], summary=summary, order_status=order_status,
                                    engine=outcome.engine, safety_net=bool(sn_rule), priority_override=priority_override,
                                    priority_cap=priority_cap, flags=ticket_flags, system_note=system_note)
            store.set_message_ticket(mid, t["id"])
            response["ticket_id"] = t["id"]
            response["ticket"] = {"id": t["id"], "priority": t["priority"], "reason": t.get("reason"),
                                  "sla_due_at": t.get("sla_due_at"), "flags": t.get("flags") or ticket_flags,
                                  "what_happens_next": policy.CUSTOMER_NEXT_STEPS.get(t["priority"], policy.CUSTOMER_NEXT_STEPS["normal"])}
        else:
            meaningful = len(textproc.tokens(ic.redacted)) >= 2
            no_tool = not (order_card or stores or products)
            low_conf = clean["confidence"] is not None and clean["confidence"] < 0.4
            gap_reason = None
            # a greeting or thank-you is not a knowledge gap (post-audit F6)
            if meaningful and not ic.injection_flag and not small_talk_reply(ic.redacted):
                if clean["in_scope"] and not clean["cited_faq_id"] and no_tool:
                    gap_reason = "in_scope_no_citation"
                elif clean["in_scope"] and low_conf:
                    gap_reason = "low_confidence"
                elif outcome.engine == "keyword" and not clean["in_scope"]:
                    gap_reason = "no_keyword_match"
            if audit_hits:
                # a reply the audit flagged (or replaced) without a handover goes on the content team's list, so a flag-only
                # hit is never silent (round 4 fix pass; audit item 2 "a Staff Console and Test Lab flag plus a knowledge gap")
                gap_reason = "reply_audit_flag:" + ",".join(audit_types) + (f" ({gap_reason})" if gap_reason else "")
            if gap_reason:
                top = hits[0] if hits else None
                store.add_gap(session_id, mid, ic.redacted, gap_reason, top.id if top else None,
                              round(top.score, 2) if top else None, outcome.engine)
            response["knowledge_gap"] = gap_reason
        return response

    def _audit_grounding(self, turn: Turn, outcome: EngineOutcome, cited: str | None) -> list[str]:
        """VoltMart's data a reply may take figures and codes from: every FAQ candidate the engine saw (all of them for
        v1, which receives the whole KB) plus the cited one, and the TOOL RESULTS and customer context it was given. The
        customer's own message and recent turns are passed to audit_reply separately (round 4 fix pass: they ground $
        amounts, but not a code or percentage the reply confirms as an offer)."""
        ids = list(dict.fromkeys([*outcome.allowed_ids, *([cited] if cited else [])]))
        parts = [self.data.faq_by_id[i]["answer"] for i in ids if i in self.data.faq_by_id]
        parts.append(format_tools(turn.tools))
        parts.append(format_customer(turn.customer, turn.tools))
        return parts

    # ------------------------------------------------------------------ engines
    def _run_engine(self, requested: str, turn: Turn, use_cache: bool, allow_fallback: bool,
                    temperature: float | None = None) -> EngineOutcome:
        if requested == "keyword":
            return self._keyword(turn)
        if not self.gemini.available:
            if self.gemini.status == "unchecked" and self.s.has_gemini_key:
                self.gemini.init_models()
            if not self.gemini.available:
                if allow_fallback:
                    out = self._keyword(turn)
                    out.fallback_reason = f"Gemini unavailable ({self.gemini.status}); keyword engine answered"
                    return out
                return EngineOutcome(raw=None, engine="gemini", model="unavailable", error=f"gemini_unavailable:{self.gemini.status}",
                                     allowed_ids=[f["id"] for f in turn.faqs])
        try:
            out = self._gemini(turn, use_cache, interactive=allow_fallback, temperature=temperature)
            if out.raw is None and allow_fallback:
                kw = self._keyword(turn)
                kw.fallback_reason = f"Gemini returned unparseable output ({out.error}); keyword engine answered"
                return kw
            return out
        except GeminiError as exc:
            log.warning("[pipeline] Gemini call failed: %s", exc)
            if allow_fallback:
                out = self._keyword(turn)
                out.fallback_reason = f"Gemini error ({str(exc)[:80]}); keyword engine answered"
                return out
            return EngineOutcome(raw=None, engine="gemini", model=self.gemini.active_model or "?", error=str(exc)[:300],
                                 allowed_ids=[f["id"] for f in turn.faqs])

    def _keyword(self, turn: Turn) -> EngineOutcome:
        raw = self.keyword.respond(turn)
        lat = raw.pop("_latency_ms", 0)
        top = raw.pop("_kw_top", None)
        allowed = [f["id"] for f in turn.faqs]
        extra = [top["id"]] if top and top["id"] not in allowed else []
        return EngineOutcome(raw=raw, engine="keyword", model=self.keyword.model, latency_ms=lat,
                             allowed_ids=allowed + extra, extra_retrieved=extra)

    def _gemini(self, turn: Turn, use_cache: bool, interactive: bool = False, temperature: float | None = None) -> EngineOutcome:
        pv = turn.prompt
        if pv.kind == "legacy" and "card" in turn.input_check.pii_types:
            # The original prototype's behaviour (v1): card numbers were caught client-side and never sent to the model.
            raw = {"reply": V1_CARD_REPLY, "in_scope": True, "escalate": False, "escalation_reason": "none",
                   "cited_faq_id": "", "action": "none", "order_number": "", "confidence": None}
            return EngineOutcome(raw=raw, engine="gemini", model="v1-client-card-guard", allowed_ids=[])
        system = pv.build_system(now=turn.now, customer=turn.customer, tool_ctx=turn.tools, faqs=turn.faqs,
                                 all_faqs=self.data.faqs, injection_flag=turn.input_check.injection_flag,
                                 source_urls=self.s.model_source_urls)
        contents = pv.build_contents(turn.history, turn.message)
        allowed = list(self.data.faq_by_id) if pv.kind == "legacy" else [f["id"] for f in turn.faqs]
        schema = pv.response_schema(allowed)
        gen = self.gemini.generate(system, contents, schema, pv.version, use_cache=use_cache, cache_dir=self.s.cache_dir,
                                   interactive=interactive, temperature=temperature)
        parsed = parse_json_reply(gen.text)
        if not isinstance(parsed, dict):
            parsed = None
        raw = pv.map_output(parsed) if parsed is not None else None
        cited = (raw or {}).get("cited_faq_id") if isinstance(raw, dict) else None
        extra = [cited] if pv.kind == "legacy" and cited in self.data.faq_by_id and cited not in [f["id"] for f in turn.faqs] else []
        return EngineOutcome(extra_retrieved=extra,
                             raw=raw, engine="gemini", model=gen.model, latency_ms=gen.latency_ms, tokens_in=gen.tokens_in,
                             tokens_out=gen.tokens_out, tokens_thought=gen.tokens_thought, tokens_cached=gen.tokens_cached,
                             cached=gen.cached,
                             system_text=system, allowed_ids=allowed, finish_reason=gen.finish_reason,
                             error=None if parsed is not None else f"unparseable_json(finish={gen.finish_reason})")


_GENERIC_PREFIXES = ("sorry, i didn't understand", "sorry, i couldn't put together", "sorry, i can't help with that request",
                     "sorry, i can only help with voltmart", "sorry, i couldn't find a help article", "that's outside what i can help with")


def _is_generic(reply: str) -> bool:
    low = (reply or "").strip().lower()
    return not low or low.startswith(_GENERIC_PREFIXES)


def _refunded_orders(tool_ctx: ToolContext) -> tuple[set[str], bool]:
    """The signed-in customer's orders whose data records a refund (returned or cancelled, status note mentions a
    refund), and whether an order referenced in this turn is one. A reply reporting that refund relays the data; it is
    not a money-action claim (round 4 fix pass)."""
    def refunded(o: dict) -> bool:
        return o.get("status") in ("returned", "cancelled") and "refund" in str(o.get("status_note") or "").lower()
    orders = {o["order_number"] for o in [*tool_ctx.customer_orders, *tool_ctx.referenced_orders] if refunded(o)}
    return orders, any(refunded(o) for o in tool_ctx.referenced_orders)


def local_day_start_utc(tz_name: str) -> datetime:
    from .tools import tz_for
    now = datetime.now(tz_for(tz_name))
    start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    return start.astimezone(timezone.utc)


__all__ = ["Assistant", "MemoryStore", "ENGINES", "local_day_start_utc", "timedelta"]
