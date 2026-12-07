/* Customer chat page. */
"use strict";

(() => {
  const $ = (id) => document.getElementById(id);
  const messagesEl = $("messages");
  const input = $("composer-input");
  const sendBtn = $("send-btn");
  const state = {
    sessionId: null, customerId: VA.localGet("va_customer", null), engine: VA.localGet("va_engine", "gemini"),
    prompt: VA.localGet("va_prompt", ""), responses: new Map(), selected: null, lastMessageId: null, busy: false,
    health: null, customers: [], csatDone: false,
  };

  const STARTERS = [
    "Where is my order?",
    "Is the Box Hill store open now?",
    "How long does a refund take?",
    "My TV arrived with a cracked screen",
  ];
  const PII_LABELS = { card: "a card number", email: "an email address", phone: "a phone number", password: "a password" };

  function newSessionId() {
    const rnd = (crypto.randomUUID ? crypto.randomUUID() : String(Math.random()).slice(2) + Date.now()).replace(/-/g, "");
    return "web-" + rnd.slice(0, 20);
  }

  // ------------------------------------------------------------ init
  async function init() {
    state.sessionId = VA.storageGet("va_session") || newSessionId();
    VA.storageSet("va_session", state.sessionId);
    if (VA.localGet("va_present") === "1") setPresentation(true);
    try {
      const [health, customers] = await Promise.all([VA.api("/api/health"), VA.api("/api/customers")]);
      state.health = health;
      state.customers = customers.customers || [];
      if (!state.customerId) state.customerId = customers.default;
      fillSelects();
    } catch (err) {
      $("engine-status").textContent = "Could not reach the server: " + err.message;
    }
    const restored = await restoreConversation();
    if (!restored) showWelcome();
  }

  function fillSelects() {
    const h = state.health;
    const ps = $("prompt-select");
    ps.innerHTML = "";
    for (const p of h.prompt_versions || []) {
      ps.append(VA.el("option", { value: p.version, text: `${p.version} — ${p.title.replace(/^Prompt v\d+\s*[:—]\s*/, "")}`.slice(0, 70) }));
    }
    if (!state.prompt || !(h.prompt_versions || []).some((p) => p.version === state.prompt)) state.prompt = h.prompt_version;
    ps.value = state.prompt;
    if (!h.engine_available.gemini && state.engine === "gemini") {
      $("engine-status").textContent = `Gemini isn't available (${h.gemini_detail || h.gemini_status}). The keyword baseline will answer and each reply says so.`;
    } else {
      $("engine-status").textContent = h.engine_available.gemini ? `Gemini ready: ${h.model}. Knowledge base: ${h.kb_count} articles.` : "Keyword baseline selected.";
    }
    $("engine-select").value = state.engine;
    const cs = $("customer-select");
    cs.innerHTML = "";
    for (const c of state.customers) cs.append(VA.el("option", { value: c.customer_id, text: `${c.display_name} (${c.customer_id}, ${c.orders} orders)` }));
    if (!state.customers.length) cs.append(VA.el("option", { value: state.customerId || "", text: "No demo customers loaded" }));
    cs.value = state.customerId;
    updateBadge();
    $("engine-hint").textContent = engineLabel();
  }

  function engineLabel() {
    const h = state.health;
    if (state.engine === "keyword") return "Answers: keyword baseline (non-AI)";
    if (h && !h.engine_available.gemini) return "Answers: keyword baseline (Gemini unavailable)";
    return `Answers: Gemini · prompt ${state.prompt}`;
  }

  function customer() {
    return state.customers.find((c) => c.customer_id === state.customerId) || { display_name: "Alex", customer_id: state.customerId };
  }

  function updateBadge() {
    const c = customer();
    $("customer-name").textContent = c.display_name || "Customer";
    $("customer-avatar").textContent = (c.display_name || "C").slice(0, 1).toUpperCase();
  }

  async function restoreConversation() {
    try {
      const data = await VA.api(`/api/conversations/${encodeURIComponent(state.sessionId)}`);
      if (!data.messages || !data.messages.length) return false;
      if (data.session && data.session.customer_id) state.customerId = data.session.customer_id;
      updateBadge();
      for (const m of data.messages) {
        if (m.role === "user") addUserMessage(m.text_redacted);
        else addBotMessage(fromStored(m), { select: false });
      }
      const last = [...state.responses.values()].pop();
      if (last) selectMessage(last.message_id);
      return true;
    } catch (_) { return false; }
  }

  function fromStored(m) {
    const p = m.payload_json || {};
    return {
      message_id: m.id, reply: m.text_redacted, cited_faq: p.cited_faq || null, retrieved: m.retrieved_ids || [],
      retrieved_detail: p.retrieved_detail || (m.retrieved_ids || []).map((id) => ({ id })), in_scope: !!m.in_scope, escalate: !!m.escalate,
      fallback_reason: p.fallback_reason || null,
      escalation_reason: m.escalation_reason, escalation_label: p.escalation_label, ticket_id: m.ticket_id,
      ticket: m.ticket_id ? { id: m.ticket_id, reason: p.escalation_label, what_happens_next: "A Customer Care specialist will contact you shortly." } : null,
      action: m.action, order: p.order, store: p.store, stores: p.stores || [], product: p.product, products: p.products || [],
      guardrails: p.guardrails || {}, engine: p.engine || m.engine, model: p.model || m.model, prompt_version: p.prompt_version,
      latency_ms: p.latency_ms ?? m.latency_ms, restored: true,
    };
  }

  function showWelcome() {
    const c = customer();
    const wrap = VA.el("div", { class: "msg bot" });
    wrap.innerHTML = `<div class="who" aria-hidden="true">VA</div><div class="bubble-wrap"><div class="bubble">Hi ${VA.esc(c.display_name || "there")}! I'm VoltMart Assist, an AI assistant. I can track your orders, check store hours and stock, and answer questions about delivery, returns, payments and gift cards. If something needs a person, I'll try to hand you over with the details so you don't have to repeat yourself. You can also say "talk to a person".</div></div>`;
    messagesEl.append(wrap);
    const chips = VA.el("div", { class: "chips", id: "starter-chips", role: "group", "aria-label": "Suggested questions" });
    for (const s of STARTERS) {
      const b = VA.el("button", { class: "chip", type: "button", text: s });
      b.addEventListener("click", () => send(s));
      chips.append(b);
    }
    messagesEl.append(chips);
  }

  // ------------------------------------------------------------ rendering
  function scrollDown() { messagesEl.scrollTop = messagesEl.scrollHeight; }

  function addUserMessage(text) {
    const wrap = VA.el("div", { class: "msg user" });
    wrap.innerHTML = `<div class="who" aria-hidden="true">${VA.esc((customer().display_name || "You").slice(0, 1))}</div>
      <div class="bubble-wrap"><div class="bubble"><span class="visually-hidden">You said: </span>${VA.richText(text)}</div></div>`;
    messagesEl.append(wrap);
    scrollDown();
    return wrap;
  }

  function showTyping() {
    const t = VA.el("div", { class: "msg bot", id: "typing" });
    t.innerHTML = `<div class="who" aria-hidden="true">VA</div><div class="bubble-wrap"><div class="bubble typing" aria-label="VoltMart Assist is typing"><span></span><span></span><span></span></div></div>`;
    messagesEl.append(t);
    scrollDown();
  }
  function hideTyping() { const t = $("typing"); if (t) t.remove(); }

  function metaPills(r) {
    const pills = [];
    if (r.engine === "gemini") {
      pills.push(`<span class="pill" title="Answer engine">Gemini${r.model ? " · " + VA.esc(r.model) : ""}</span>`);
      if (r.prompt_version) pills.push(`<span class="pill muted" title="System message version">Prompt ${VA.esc(r.prompt_version)}</span>`);
    } else {
      pills.push(`<span class="pill muted" title="Non-AI baseline">Keyword baseline</span>`);
    }
    if (r.fallback_reason) pills.push(`<span class="pill warn" title="${VA.esc(r.fallback_reason)}">Fallback answer</span>`);
    if (r.latency_ms !== undefined && r.latency_ms !== null) pills.push(`<span class="pill muted" title="Response time">${VA.ms(r.latency_ms)}</span>`);
    if (r.cited_faq) pills.push(`<button type="button" class="source-link" data-src="${r.message_id}">Source: ${VA.esc(r.cited_faq.id)}</button>`);
    else if (r.in_scope && !r.escalate && !(r.order || (r.stores || []).length || (r.products || []).length)) pills.push(`<span class="pill muted">No help article cited</span>`);
    return pills.join("");
  }

  function orderCard(o) {
    const steps = (o.timeline || []).map((s) => `<li class="${s.state}"${s.state === "current" ? ' aria-current="step"' : ""}>${VA.esc(s.label)}</li>`).join("");
    const items = (o.items || []).map((i) => `${VA.esc(i.name)} × ${i.qty}`).join("<br>");
    return `<div class="card" aria-label="Order ${VA.esc(o.order_number)}">
      <h4>Order ${VA.esc(o.order_number)} — ${VA.esc(o.status_label)}</h4>
      <div class="sub">Placed ${VA.esc(o.placed_date || "—")}${o.eta ? ` · Estimated ${VA.esc(o.eta)}` : ""}${o.original_eta ? ` (originally ${VA.esc(o.original_eta)})` : ""}${o.collect_by ? ` · Collect by ${VA.esc(o.collect_by)}` : ""}</div>
      ${o.status_note ? `<p style="margin:4px 0 0">${VA.esc(o.status_note)}</p>` : ""}
      ${steps ? `<ol class="track" aria-label="Delivery progress">${steps}</ol>` : ""}
      <dl class="kv">
        <dt>Items</dt><dd>${items || "—"}</dd>
        <dt>Delivery</dt><dd>${VA.esc((o.delivery_method || "—").replace(/_/g, " "))}${o.carrier ? " via " + VA.esc(o.carrier) : ""}</dd>
        ${o.store ? `<dt>Collect from</dt><dd>${VA.esc(o.store)}</dd>` : ""}
        ${o.total_aud != null ? `<dt>Total</dt><dd>$${Number(o.total_aud).toFixed(2)}</dd>` : ""}
      </dl></div>`;
  }

  function storeCard(s) {
    const today = (s.local_time || "").slice(0, 3).toLowerCase();
    const rows = Object.entries(s.hours || {}).map(([d, h]) => `<tr class="${d === today ? "today" : ""}"><td>${d.charAt(0).toUpperCase() + d.slice(1)}</td><td>${VA.esc(h)}</td></tr>`).join("");
    return `<div class="card" aria-label="${VA.esc(s.name)}">
      <h4>${VA.esc(s.name)}</h4>
      <div class="sub"><span class="open-dot ${s.open_now ? "on" : ""}" aria-hidden="true"></span>${VA.esc(s.status_text)} <span class="visually-hidden">(local time ${VA.esc(s.local_time)})</span></div>
      <dl class="kv"><dt>Address</dt><dd>${VA.esc(s.address || "—")}</dd><dt>Phone</dt><dd>${VA.esc(s.phone || "—")}</dd></dl>
      <details><summary>Opening hours</summary><table class="hours">${rows}</table></details></div>`;
  }

  function productCard(p) {
    const asked = (p.asked_stores || []).map((s) => `<div class="stock-row"><span>${VA.esc(s.store)} (you asked)</span><strong>${s.qty ? s.qty + " in stock" : "None in stock"}</strong></div>`).join("");
    const stores = asked + (p.stores_with_stock || []).filter((s) => !(p.asked_stores || []).some((a) => a.store_id === s.store_id)).slice(0, 3).map((s) => `<div class="stock-row"><span>${VA.esc(s.store)}</span><strong>${s.qty} in stock</strong></div>`).join("")
      || `<div class="stock-row"><span>Stores</span><strong>None in stock</strong></div>`;
    return `<div class="card" aria-label="${VA.esc(p.name)}">
      <h4>${VA.esc(p.name)}</h4>
      <div class="sub">${VA.esc(p.brand || "")} · SKU ${VA.esc(p.sku)}${p.price_aud != null ? ` · $${Number(p.price_aud).toFixed(2)}` : ""}</div>
      ${p.recalled ? `<p class="notice warn" style="margin:6px 0">Recalled product — not for sale. See help article ${VA.esc(p.recall_faq_id)} for safety and refund steps.</p>` : ""}
      <dl class="kv"><dt>Online</dt><dd>${VA.esc(p.online_status)}</dd>${p.release_date ? `<dt>Release</dt><dd>${VA.esc(p.release_date)}</dd>` : ""}<dt>Warranty</dt><dd>${p.warranty_months ?? "—"} months (manufacturer)</dd></dl>
      ${stores}</div>`;
  }

  // Demo wording: the proof of concept sends no email and does not alert staff; the ticket only appears in the Staff
  // Console queue. Connect a mail or helpdesk system before promising an email to real customers.
  function escalationCard(r) {
    const t = r.ticket || {};
    const label = r.escalation_label || VA.REASON_LABELS[r.escalation_reason] || "Needs a person";
    return `<div class="escalation-card" role="status">
      <h4>Passed to a Customer Care specialist ${t.id ? `<span class="pill high">Ticket <span class="ticket-no">${VA.esc(t.id)}</span></span>` : ""}</h4>
      <p><strong>Why:</strong> ${VA.esc(label)}. This needs a person to check your order or account details${r.guardrails && r.guardrails.safety_net_escalation ? " (flagged by VoltMart's safety rules)" : ""}.</p>
      <strong>What happens next</strong>
      <ol>
        <li>A specialist reads this chat${r.order ? ` and order ${VA.esc(r.order.order_number)}` : ""} — you won't need to repeat yourself.</li>
        <li>${VA.esc(t.what_happens_next || "A Customer Care specialist will contact you shortly.")}</li>
        <li>You'll get an update by email; reply there or quote your ticket number in chat.</li>
      </ol></div>`;
  }

  function sourceHTML(r) {
    const f = r.cited_faq;
    let html = "";
    if (f) {
      html += `<article class="source-card">
        <span class="faq-id">${VA.esc(f.id)}</span>
        <div class="faq-cat">${VA.esc(f.category)}${f.sub_category ? " › " + VA.esc(f.sub_category) : ""}</div>
        <h3>${VA.esc(f.question)}</h3>
        <div class="answer">${VA.esc(f.answer)}</div>
        <div class="provenance"><dl class="kv">
          <dt>Source type</dt><dd>${VA.esc(sourceType(f.source_type))}</dd>
          <dt>Last reviewed</dt><dd>${VA.esc(f.last_reviewed || "not recorded")}</dd>
          ${f.owner ? `<dt>Owner</dt><dd>${VA.esc(f.owner)}</dd>` : ""}
          <dt>Handover rule</dt><dd>${f.escalate_when ? VA.esc(f.escalate_when) : (f.sensitivity === "sensitive" ? "Sensitive topic — hand over when the customer reports a problem" : "Answered directly")}</dd>
          ${originalPage(f)}
        </dl></div></article>`;
    } else {
      html += `<div class="source-empty">${r.in_scope === false ? "This request was outside what VoltMart Assist can help with, so no help article was used." : r.escalate ? "No single help article covers this — it was passed to a person." : (r.order || (r.stores || []).length || (r.products || []).length) ? "This answer came from a live lookup (order, store or stock data), shown in the card under the reply." : "No help article matched well enough to cite. This question is logged as a knowledge gap for the content team."}</div>`;
    }
    const det = r.retrieved_detail || [];
    if (det.length) {
      html += `<div class="retrieved"><h3>Articles search found (${det.length})</h3><ol>${det.map((d) =>
        `<li class="${f && d.id === f.id ? "cited" : ""}">${VA.esc(d.id)}${d.question ? " — " + VA.esc(d.question) : ""}${f && d.id === f.id ? " (cited)" : ""}</li>`).join("")}</ol></div>`;
    }
    const g = r.guardrails || {};
    const why = [];
    why.push(r.in_scope === false ? "Out of scope for VoltMart support — politely declined." : "In scope for VoltMart support.");
    if (r.escalate) why.push(`Handed to a person: ${VA.esc(r.escalation_label || VA.REASON_LABELS[r.escalation_reason] || "needs review")}${g.safety_net_escalation ? ` (safety rule “${VA.esc(g.safety_net_rule)}”)` : ""}.`);
    else why.push("Not handed over: no damage, loss, security, safety or complaint signal was detected.");
    if ((g.pii_redacted || []).length) why.push(`Hidden before processing: ${g.pii_redacted.map((t) => PII_LABELS[t] || t).join(", ")}.`);
    if (g.injection_flag) why.push("Possible prompt-injection attempt detected; the assistant kept to its rules.");
    if (g.citation_nullified) why.push(`A citation (${VA.esc(g.citation_nullified)}) was removed because it wasn't among the retrieved articles.`);
    if (g.urls_removed) why.push(`${g.urls_removed} link(s) not found in the help articles were removed.`);
    if (g.prompt_leak_blocked) why.push("A reply that exposed internal instructions was blocked.");
    // reply audit (post-audit F2): the blocked draft itself is never sent to the browser
    if (g.reply_audit_action === "handover") why.push("The draft reply claimed a refund, credit, discount or price match, which only a team member can approve, so it was replaced and passed to a person to review.");
    else if (g.reply_audit_action === "replaced") why.push("The draft reply mentioned an offer code or another retailer that isn't in VoltMart's data, so it was replaced with the help article.");
    // flag-only hits (round 4 fix pass): the reply is shown unchanged and logged for staff (knowledge-gap list or the ticket)
    else if ((g.reply_audit || []).length) why.push("A figure, code or retailer name in this reply isn't in VoltMart's data. The reply was not changed; it was logged for the content team to check.");
    if (r.fallback_reason) why.push(VA.esc(r.fallback_reason) + ".");
    html += `<div class="why-panel"><h3>How this reply was checked</h3><ul>${why.map((w) => `<li>${w}</li>`).join("")}</ul></div>`;
    return html;
  }

  // Customers only get a link the server marked safe (customer_source_url: VoltMart and the regulators).
  // A FAQ paraphrased from another retailer's help page (none in the shipped data since v4.0) shows a provenance
  // line instead; staff still see the full source_url in the Staff Console and the API (post-audit F1). Older
  // stored replies have no customer_source_url, so they show no link.
  function originalPage(f) {
    const url = safeUrl(f.customer_source_url);
    if (url) return `<dt>Original page</dt><dd><a href="${VA.esc(url)}" target="_blank" rel="noopener noreferrer">${VA.esc(hostOf(url))}</a></dd>`;
    if (f.source_from_other_retailer) return `<dt>Original page</dt><dd>Adapted from a public retailer help page: see the Data Card</dd>`;
    return "";
  }

  function safeUrl(u) {
    return /^https?:\/\//i.test(u || "") ? u : "";
  }
  function hostOf(u) {
    try { return new URL(u).hostname.replace(/^www\./, "") + new URL(u).pathname.replace(/\/$/, "").slice(0, 60); } catch (_) { return u; }
  }

  function sourceType(t) {
    return { "adapted-public": "Based on public guidance", synthetic: "VoltMart demo policy" }[t] || (t || "not recorded");
  }

  function addBotMessage(r, { select = true } = {}) {
    state.responses.set(r.message_id, r);
    state.lastMessageId = r.message_id;
    const wrap = VA.el("div", { class: "msg bot selectable", tabindex: "0", "data-id": r.message_id,
      "aria-label": "VoltMart Assist reply. Press Enter to show its source." });
    let cards = "";
    if (r.order) cards += orderCard(r.order);
    for (const s of (r.stores && r.stores.length ? r.stores.slice(0, 2) : (r.store ? [r.store] : []))) cards += storeCard(s);
    for (const p of (r.products && r.products.length ? r.products.slice(0, 2) : (r.product ? [r.product] : []))) cards += productCard(p);
    if (r.escalate) cards += escalationCard(r);
    wrap.innerHTML = `<div class="who" aria-hidden="true">VA</div>
      <div class="bubble-wrap">
        <div class="bubble"><span class="visually-hidden">VoltMart Assist said: </span>${VA.richText(r.reply)}</div>
        ${cards}
        <div class="meta-row">${metaPills(r)}</div>
        <details class="inline-source"><summary>Show source and checks</summary>${sourceHTML(r)}</details>
      </div>`;
    wrap.addEventListener("click", (e) => {
      if (e.target.closest("details") || e.target.closest("a")) return;
      selectMessage(r.message_id);
    });
    const inline = wrap.querySelector(".inline-source");
    if (inline) {
      inline.addEventListener("toggle", () => {
        if (!inline.open) return;
        selectMessage(r.message_id);
        const card = inline.querySelector(".source-card, .source-empty") || inline;
        card.setAttribute("tabindex", "-1");
        card.scrollIntoView({ behavior: "smooth", block: "nearest" });
        card.focus({ preventScroll: true });
      });
    }
    wrap.addEventListener("keydown", (e) => {
      if ((e.key === "Enter" || e.key === " ") && e.target === wrap) { e.preventDefault(); selectMessage(r.message_id); }
    });
    messagesEl.append(wrap);
    if (select) selectMessage(r.message_id);
    scrollDown();
  }

  function selectMessage(id) {
    const r = state.responses.get(id);
    if (!r) return;
    state.selected = id;
    messagesEl.querySelectorAll(".msg.bot.selected").forEach((n) => n.classList.remove("selected"));
    const node = messagesEl.querySelector(`.msg.bot[data-id="${id}"]`);
    if (node) node.classList.add("selected");
    $("source-body").innerHTML = sourceHTML(r);
  }

  function showPiiBanner(types) {
    const b = $("pii-banner");
    if (!types || !types.length) { b.classList.remove("show"); b.textContent = ""; return; }
    const what = types.map((t) => PII_LABELS[t] || t).join(" and ");
    b.textContent = `We hid ${what} from your message before it was processed or saved. Please don't share card details or passwords in chat — VoltMart staff will never ask for them.`;
    b.classList.add("show");
  }

  // ------------------------------------------------------------ sending
  async function send(text) {
    text = (text || "").trim();
    if (!text || state.busy) return;
    state.busy = true;
    sendBtn.disabled = true;
    const chips = $("starter-chips");
    if (chips) chips.remove();
    const userNode = addUserMessage(text);
    input.value = "";
    autosize();
    showTyping();
    try {
      const r = await VA.api("/api/chat", { method: "POST", timeoutMs: 30000, body: {
        session_id: state.sessionId, message: text, customer_id: state.customerId, engine: state.engine, prompt_version: state.prompt } });
      hideTyping();
      // show the stored (redacted) version of what the customer typed
      userNode.querySelector(".bubble").innerHTML = `<span class="visually-hidden">You said: </span>${VA.richText(r.user_text_redacted)}`;
      showPiiBanner(r.guardrails && r.guardrails.pii_redacted);
      if (r.customer_id && r.customer_id !== state.customerId) { state.customerId = r.customer_id; updateBadge(); }
      addBotMessage(r);
    } catch (err) {
      hideTyping();
      addBotMessage({ message_id: "err-" + Date.now(), reply: `Sorry — the message couldn't be sent (${err.message}). Check that the server is running, then try again.`,
        in_scope: true, escalate: false, guardrails: {}, engine: "none", retrieved_detail: [] }, { select: false });
    } finally {
      state.busy = false;
      sendBtn.disabled = false;
      input.focus();
    }
  }

  function autosize() {
    input.style.height = "auto";
    input.style.height = Math.min(140, input.scrollHeight) + "px";
  }

  // ------------------------------------------------------------ CSAT
  function showCsat() {
    if ($("csat-card")) { $("csat-card").scrollIntoView({ block: "nearest" }); return; }
    const labels = ["Very poor", "Poor", "Okay", "Good", "Excellent"];
    const card = VA.el("div", { class: "msg bot", id: "csat-card" });
    card.innerHTML = `<div class="who" aria-hidden="true">VA</div><div class="bubble-wrap"><div class="csat" role="group" aria-labelledby="csat-q">
      <strong id="csat-q">How did VoltMart Assist do today?</strong>
      <div class="csat-scale">${labels.map((l, i) => `<button type="button" data-score="${i + 1}" aria-pressed="false" aria-label="${i + 1} out of 5, ${l}"><strong>${i + 1}</strong>${l}</button>`).join("")}</div>
      <p class="csat-thanks" aria-live="polite" style="margin:10px 0 0"></p></div></div>`;
    card.querySelectorAll("button[data-score]").forEach((btn) => btn.addEventListener("click", () => rate(Number(btn.dataset.score), card)));
    messagesEl.append(card);
    scrollDown();
    card.querySelector("button[data-score]").focus();
  }

  async function rate(score, card) {
    card.querySelectorAll("button[data-score]").forEach((b) => b.setAttribute("aria-pressed", String(Number(b.dataset.score) === score)));
    const msg = card.querySelector(".csat-thanks");
    try {
      const mid = typeof state.lastMessageId === "number" ? state.lastMessageId : null;
      await VA.api("/api/feedback", { method: "POST", body: { session_id: state.sessionId, message_id: mid, csat: score } });
      msg.textContent = "Thanks — your rating has been recorded. You can start a new chat any time.";
    } catch (err) {
      msg.textContent = "Your rating couldn't be saved: " + err.message;
    }
  }

  // ------------------------------------------------------------ controls
  function setPresentation(on) {
    document.body.classList.toggle("presenting", on);
    $("present-btn").setAttribute("aria-pressed", String(on));
    VA.localSet("va_present", on ? "1" : "0");
    scrollDown();
  }

  function newChat() {
    state.sessionId = newSessionId();
    VA.storageSet("va_session", state.sessionId);
    state.responses.clear();
    state.selected = null;
    messagesEl.innerHTML = "";
    showPiiBanner([]);
    $("source-body").innerHTML = `<div class="source-empty">Select any assistant reply to see the help article it was based on.</div>`;
    showWelcome();
    togglePopover(false);
    input.focus();
  }

  function togglePopover(force) {
    const pop = $("demo-popover");
    const open = force === undefined ? !pop.classList.contains("open") : force;
    pop.classList.toggle("open", open);
    $("demo-btn").setAttribute("aria-expanded", String(open));
    if (open) $("engine-select").focus();
  }

  $("composer").addEventListener("submit", (e) => { e.preventDefault(); send(input.value); });
  input.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); send(input.value); }
  });
  input.addEventListener("input", autosize);
  messagesEl.addEventListener("click", (e) => {
    const b = e.target.closest(".source-link");
    if (b) { e.stopPropagation(); selectMessage(Number(b.dataset.src) || b.dataset.src); if (window.innerWidth <= 1000 || document.body.classList.contains("presenting")) { const d = b.closest(".bubble-wrap").querySelector(".inline-source"); if (d) d.open = true; } }
  });
  $("present-btn").addEventListener("click", () => setPresentation(!document.body.classList.contains("presenting")));
  $("demo-btn").addEventListener("click", () => togglePopover());
  $("end-btn").addEventListener("click", showCsat);
  $("new-chat-btn").addEventListener("click", newChat);
  $("engine-select").addEventListener("change", (e) => { state.engine = e.target.value; VA.localSet("va_engine", state.engine); $("engine-hint").textContent = engineLabel(); });
  $("prompt-select").addEventListener("change", (e) => { state.prompt = e.target.value; VA.localSet("va_prompt", state.prompt); $("engine-hint").textContent = engineLabel(); });
  $("customer-select").addEventListener("change", (e) => {
    state.customerId = e.target.value; VA.localSet("va_customer", state.customerId); updateBadge(); newChat();
  });
  document.addEventListener("keydown", (e) => { if (e.key === "Escape") togglePopover(false); });
  document.addEventListener("click", (e) => {
    const pop = $("demo-popover");
    if (pop.classList.contains("open") && !pop.contains(e.target) && e.target !== $("demo-btn")) togglePopover(false);
  });

  init();
})();
