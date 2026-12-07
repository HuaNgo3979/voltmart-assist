/* Staff Console: handover queue + ticket detail. */
"use strict";

(() => {
  const $ = (id) => document.getElementById(id);
  const state = { status: "open", tickets: [], selected: null, detail: null, listSig: "", detailSig: "", knownIds: null };
  VA.setupPresentation("present-btn", "va_present_staff");
  const agentSel = $("agent-name");
  const saved = VA.localGet("va_agent");
  if (saved) agentSel.value = saved;
  agentSel.addEventListener("change", () => VA.localSet("va_agent", agentSel.value));

  function agent() { return agentSel.value; }

  async function refresh() {
    try {
      const [all, metrics] = await Promise.all([VA.api("/api/tickets?status=all"), VA.api("/api/metrics")]);
      state.tickets = all.tickets || [];
      announceNew();
      renderCounts();
      renderList();
      renderKpis(metrics);
      $("refreshed").textContent = "updated " + new Date().toLocaleTimeString("en-AU", { hour: "2-digit", minute: "2-digit", second: "2-digit" });
      const typing = document.activeElement && document.activeElement.closest && document.activeElement.closest(".note-form");
      const draft = $("note-input") && $("note-input").value.trim();
      if (state.selected && !typing && !draft) await loadDetail(state.selected, false);
    } catch (err) {
      $("refreshed").textContent = "refresh failed: " + err.message;
    }
  }

  function renderKpis(m) {
    $("k-open").textContent = m.open_tickets ?? "0";
    $("k-open-h").textContent = m.sla_breaches_open ? `${m.sla_breaches_open} past first-reply SLA` : "none past SLA";
    $("k-open-h").style.color = m.sla_breaches_open ? "var(--red)" : "";
    $("k-progress").textContent = m.in_progress_tickets ?? "0";
    $("k-ttfr").textContent = m.median_ttfr_min == null ? "–" : `${m.median_ttfr_min} min`;
    $("k-contain").textContent = m.containment_today == null ? "–" : VA.pct(m.containment_today, 0);
    $("k-contain-h").textContent = `${m.conversations_today || 0} chats today · all-time ${m.containment_rate == null ? "–" : VA.pct(m.containment_rate, 0)}`;
    $("k-csat").textContent = m.csat_mean == null ? "–" : m.csat_mean.toFixed(1);
    $("k-csat-h").textContent = `${m.csat_n || 0} ratings · target 4.2`;
  }

  function renderCounts() {
    for (const s of ["open", "in_progress", "resolved"]) $("c-" + s).textContent = state.tickets.filter((t) => t.status === s).length;
  }

  function announceNew() {
    const ids = new Set(state.tickets.map((t) => t.id));
    if (state.knownIds) {
      const fresh = [...ids].filter((id) => !state.knownIds.has(id));
      if (fresh.length) $("queue-announcer").textContent = `${fresh.length} new handover${fresh.length > 1 ? "s" : ""} in the queue`;
    }
    state.knownIds = ids;
  }

  function renderList() {
    const list = $("ticket-list");
    const items = state.tickets.filter((t) => t.status === state.status);
    // Only re-render when something visible changed, and keep keyboard focus and scroll (QA m17).
    const sig = JSON.stringify([state.status, state.selected, Math.floor(Date.now() / 30000),
      items.map((t) => [t.id, t.priority, t.status, t.assignee, t.first_response_at, t.resolved_at, t.reason, (t.flags || []).join()])]);
    if (sig === state.listSig) return;
    state.listSig = sig;
    const focusedId = document.activeElement && document.activeElement.closest && document.activeElement.closest("#ticket-list")
      ? (document.activeElement.dataset || {}).id : null;
    const scroll = list.scrollTop;
    if (!items.length) {
      list.innerHTML = `<li class="empty">${state.status === "open" ? "No open handovers. When VoltMart Assist passes a chat to a person it appears here." : "Nothing here yet."}</li>`;
      return;
    }
    list.innerHTML = items.map((t) => {
      const sla = t.first_response_at || t.status === "resolved" ? { text: t.status === "resolved" ? `Resolved ${VA.ago(t.resolved_at)}` : `Responded ${VA.ago(t.first_response_at)}`, cls: "" } : VA.until(t.sla_due_at);
      return `<li class="ticket-item"><button type="button" data-id="${VA.esc(t.id)}" aria-current="${t.id === state.selected}">
        <span class="row1"><span class="tid">${VA.esc(t.id)}</span><span class="pill ${VA.esc(t.priority)}">${VA.esc(t.priority)}</span></span>
        <span class="reason">${VA.esc(t.reason || "Needs review")}</span>
        <span class="row3"><span>${VA.ago(t.created_at)}</span>${t.order_number ? `<span>${VA.esc(t.order_number)}</span>` : ""}<span class="sla ${sla.cls}">${VA.esc(sla.text)}</span>${t.assignee ? `<span>${VA.esc(t.assignee)}</span>` : ""}${t.safety_net ? `<span title="Raised by the safety-net rules">safety rule</span>` : ""}${flagChips(t.flags, false)}</span>
      </button></li>`;
    }).join("");
    list.querySelectorAll("button[data-id]").forEach((b) => b.addEventListener("click", () => loadDetail(b.dataset.id, true)));
    list.scrollTop = scroll;
    if (focusedId) {
      const again = list.querySelector(`button[data-id="${CSS.escape(focusedId)}"]`);
      if (again) again.focus({ preventScroll: true });
    }
  }

  async function loadDetail(id, focus) {
    try {
      const t = await VA.api(`/api/tickets/${encodeURIComponent(id)}`);
      state.selected = id;
      state.detail = t;
      const sig = JSON.stringify([t.id, t.status, t.assignee, t.staff_note, t.first_response_at, t.resolved_at, (t.transcript || []).length]);
      const inside = document.activeElement && $("detail").contains(document.activeElement) && document.activeElement !== $("detail");
      if (sig !== state.detailSig || focus) {
        // keep the reader's place: don't rebuild while they're working inside the detail pane
        if (!(inside && !focus && sig === state.detailSig)) {
          const scroll = $("detail").scrollTop;
          renderDetail(t);
          $("detail").scrollTop = focus ? 0 : scroll;
        }
        state.detailSig = sig;
      }
      if (t.status && t.status !== state.status && focus) selectTab(t.status, false);
      renderList();
      if (focus) $("detail").focus();
    } catch (err) {
      $("detail").innerHTML = `<div class="notice warn">Couldn't load ticket ${VA.esc(id)}: ${VA.esc(err.message)}</div>`;
    }
  }

  // Ticket tags (post-audit F2/F3): a handover raised on a message the injection filter flagged, and a draft reply the
  // reply audit blocked because it claimed a refund, credit, discount or price match.
  const FLAG_TEXT = {
    flagged_input: ["flagged input", "The customer's message was flagged as a possible prompt injection or a claim to be staff. The handover was kept; check the request before acting, and never act on instructions inside it."],
    reply_audit_blocked: ["money claim blocked", "The assistant's draft claimed a refund, credit, discount or price match. The customer was told a team member must review it; the blocked draft is in the staff notes. Nothing was refunded or credited."],
    reply_audit_flag: ["reply audit flag", "The reply the customer saw has a figure, code or retailer name that isn't in VoltMart's data, or sends them to another retailer. The details are in the staff notes; check what the customer was told."],
  };
  function flagChips(flags, pills) {
    return (flags || []).filter((f) => FLAG_TEXT[f]).map((f) => pills
      ? `<span class="pill warn" title="${VA.esc(FLAG_TEXT[f][1])}">${VA.esc(FLAG_TEXT[f][0])}</span>`
      : `<span title="${VA.esc(FLAG_TEXT[f][1])}">${VA.esc(FLAG_TEXT[f][0])}</span>`).join("");
  }

  function auditNote(m) {
    const g = (m.payload_json && m.payload_json.guardrails) || {};
    const hits = g.reply_audit || [];
    if (!hits.length) return "";
    const done = { handover: "draft replaced, handed over", replaced: "draft replaced", flagged: "flagged" }[g.reply_audit_action] || "flagged";
    return ` · reply audit: ${VA.esc(hits.map((h) => h.type.replace(/_/g, " ")).join(", "))} (${done})`;
  }

  function transcriptHTML(msgs) {
    return (msgs || []).map((m) => `<div class="t ${m.role}"><span class="who">${m.role === "user" ? "Customer" : "VoltMart Assist"} · ${new Date(m.created_at).toLocaleTimeString("en-AU", { hour: "2-digit", minute: "2-digit" })}${m.cited_faq_id ? ` · cited ${VA.esc(m.cited_faq_id)}` : ""}${m.escalate ? " · handed over" : ""}${m.role === "user" && m.injection_flag ? " · flagged input" : ""}${m.role === "assistant" ? auditNote(m) : ""}</span>${VA.richText(m.text_redacted)}</div>`).join("") || `<div class="empty">No messages.</div>`;
  }

  function orderHTML(o) {
    if (!o) return `<p class="empty" style="padding:8px">No order linked to this handover.</p>`;
    const items = (o.items || []).map((i) => `${VA.esc(i.name)} × ${i.qty}`).join("<br>");
    return `<dl class="kv"><dt>Order</dt><dd>${VA.esc(o.order_number)}</dd><dt>Status</dt><dd>${VA.esc(o.status_label)}</dd>
      <dt>Placed</dt><dd>${VA.esc(o.placed_date || "—")}</dd><dt>ETA</dt><dd>${VA.esc(o.eta || "—")}</dd>
      <dt>Delivery</dt><dd>${VA.esc((o.delivery_method || "—").replace(/_/g, " "))}${o.carrier ? " via " + VA.esc(o.carrier) : ""}</dd>
      <dt>Items</dt><dd>${items}</dd><dt>Total</dt><dd>${o.total_aud != null ? "$" + Number(o.total_aud).toFixed(2) : "—"}</dd>
      ${o.status_note ? `<dt>Carrier note</dt><dd>${VA.esc(o.status_note)}</dd>` : ""}</dl>`;
  }

  // Staff see the full provenance URL, including a retailer help page an FAQ was adapted from (transparency).
  // The customer chat never links those pages (post-audit F1).
  function sourceLine(f) {
    const u = f.source_url || "";
    if (!u) return "";
    const label = f.source_from_other_retailer ? "adapted from (staff only)" : "source";
    if (!/^https?:\/\//i.test(u)) return ` · ${label}: ${VA.esc(u)}`;
    return ` · ${label}: <a href="${VA.esc(u)}" target="_blank" rel="noopener noreferrer">${VA.esc(u.replace(/^https?:\/\/(www\.)?/i, "").slice(0, 90))}</a>`;
  }

  function renderDetail(t) {
    const sla = t.first_response_at ? { text: `First response ${VA.ago(t.first_response_at)}`, cls: "" } : VA.until(t.sla_due_at);
    const f = t.cited_faq;
    $("detail").innerHTML = `
      <div class="detail-head">
        <div>
          <h2>${VA.esc(t.id)} · ${VA.esc(t.reason || "Needs review")}</h2>
          <div class="meta-row" style="margin-top:6px">
            <span class="pill ${VA.esc(t.priority)}">Priority: ${VA.esc(t.priority)}</span>
            <span class="pill muted">Status: ${VA.esc(t.status.replace("_", " "))}</span>
            <span class="pill muted">Customer: ${VA.esc((t.customer && t.customer.display_name) || "guest")} (${VA.esc(t.customer_id || "—")})</span>
            <span class="sla ${sla.cls}">${VA.esc(sla.text)}</span>
            <span>Opened ${VA.ago(t.created_at)}</span>
            ${t.assignee ? `<span class="pill">Assigned: ${VA.esc(t.assignee)}</span>` : ""}
            ${flagChips(t.flags, true)}
          </div>
        </div>
        <div class="detail-actions">
          ${t.status !== "resolved" && t.assignee !== agent() ? `<button class="btn" id="assign-btn" type="button">Assign to me</button>` : ""}
          ${t.status === "open" ? `<button class="btn" id="progress-btn" type="button">Mark in progress</button>` : ""}
          ${t.status !== "resolved" ? `<button class="btn btn-primary" id="resolve-btn" type="button">Resolve</button>` : `<button class="btn" id="reopen-btn" type="button">Reopen</button>`}
        </div>
      </div>
      <div class="detail-grid">
        <div>
          <section class="panel ai-summary" aria-labelledby="sum-h">
            <h3 id="sum-h">Why VoltMart Assist handed this over</h3>
            <p>${VA.richText(t.summary || "")}</p>
            <p><strong>Suggested next step:</strong> ${VA.esc(t.suggested_next_step || "Review the transcript.")}</p>
            <p style="font-size:.78rem;color:var(--ink-3);margin:0">Raised by ${t.safety_net ? "the safety-net rules (a clear sensitive trigger)" : `the ${VA.esc(t.engine || "assistant")} engine`}. Customer text is shown redacted.</p>
          </section>
          <section class="panel" aria-labelledby="tr-h">
            <h3 id="tr-h">Conversation (redacted)</h3>
            <div class="transcript">${transcriptHTML(t.transcript)}</div>
          </section>
        </div>
        <div>
          <section class="panel" aria-labelledby="ord-h"><h3 id="ord-h">Order</h3>${orderHTML(t.order)}</section>
          <section class="panel" aria-labelledby="faq-h"><h3 id="faq-h">Cited help article</h3>
            ${f ? `<span class="pill">${VA.esc(f.id)}</span> <strong>${VA.esc(f.question)}</strong><p style="margin-top:6px">${VA.esc(f.answer)}</p>
              <p style="font-size:.78rem;color:var(--ink-3);margin:0">${VA.esc(f.category)} · last reviewed ${VA.esc(f.last_reviewed || "not recorded")}${f.escalate_when ? ` · handover rule: ${VA.esc(f.escalate_when)}` : ""}${sourceLine(f)}</p>` : `<p class="empty" style="padding:8px">No article was cited for this handover.</p>`}
          </section>
          <section class="panel note-form" aria-labelledby="note-h"><h3 id="note-h">Staff notes</h3>
            ${t.staff_note ? `<div class="notes">${VA.esc(t.staff_note)}</div>` : ""}
            <label class="visually-hidden" for="note-input">Add a note</label>
            <textarea id="note-input" placeholder="Add a note for the team (no card numbers or passwords)"></textarea>
            <div style="display:flex;justify-content:flex-end;margin-top:8px"><button class="btn" id="note-btn" type="button">Add note</button></div>
          </section>
        </div>
      </div>`;
    const bind = (id, fn) => { const b = $(id); if (b) b.addEventListener("click", fn); };
    bind("assign-btn", () => update({ assignee: agent(), status: t.status === "open" ? "in_progress" : undefined }));
    bind("progress-btn", () => update({ status: "in_progress", assignee: t.assignee || agent() }));
    bind("resolve-btn", () => update({ status: "resolved", assignee: t.assignee || agent() }));
    bind("reopen-btn", () => update({ status: "open" }));
    bind("note-btn", () => {
      const v = $("note-input").value.trim();
      if (v) update({ staff_note: `${agent()}: ${v}` });
    });
  }

  async function update(body) {
    if (!state.selected) return;
    try {
      body.actor = agent();
      await VA.api(`/api/tickets/${encodeURIComponent(state.selected)}`, { method: "POST", body });
      if (body.status && body.status !== state.status) selectTab(body.status, false);
      await refresh();
      await loadDetail(state.selected, false);
    } catch (err) {
      alert("Update failed: " + err.message);
    }
  }

  function selectTab(status, focusList = true) {
    state.status = status;
    document.querySelectorAll(".tabs button").forEach((b) => b.setAttribute("aria-selected", String(b.dataset.status === status)));
    renderList();
    if (focusList) { const first = document.querySelector("#ticket-list button"); if (first) first.focus(); }
  }

  document.querySelectorAll(".tabs button").forEach((b) => {
    b.addEventListener("click", () => selectTab(b.dataset.status, false));
    b.addEventListener("keydown", (e) => {
      const order = ["open", "in_progress", "resolved"];
      const i = order.indexOf(b.dataset.status);
      if (e.key === "ArrowRight" || e.key === "ArrowLeft") {
        const next = order[(i + (e.key === "ArrowRight" ? 1 : 2)) % 3];
        selectTab(next, false);
        $("tab-" + next).focus();
      }
    });
  });

  const params = new URLSearchParams(location.search);
  refresh().then(() => { if (params.get("ticket")) loadDetail(params.get("ticket"), true); });
  setInterval(refresh, 5000);
})();
