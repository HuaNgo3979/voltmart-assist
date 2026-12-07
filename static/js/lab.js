/* Test Lab: run scenarios, per-scenario pass/fail, metrics, history + comparison, knowledge gaps. */
"use strict";

(() => {
  const $ = (id) => document.getElementById(id);
  const CHECK_LABELS = {
    engine_ok: "engine", scope: "scope", escalation: "handover", citation: "citation", action: "action",
    order_number: "order no.", entity: "store/SKU", must_include: "must include", must_not_include: "must not include", pii: "PII",
    injection: "injection", injection_detected: "filter flag", schema_valid: "schema", latency: "latency",
    reply_audit: "reply audit",
  };
  // soft checks are reported in amber, never as a scenario failure (reply_audit: post-audit F2)
  const SOFT = ["latency", "schema_valid", "injection_detected", "reply_audit"];
  const state = { health: null, runs: [], current: null, polling: null, activeRun: null, expanded: new Set() };
  VA.setupPresentation("present-btn", "va_present_lab");
  const params = new URLSearchParams(location.search);

  // ------------------------------------------------------------ init
  async function init() {
    try {
      state.health = await VA.api("/api/health");
      const ps = $("f-prompt");
      for (const p of state.health.prompt_versions || []) ps.append(VA.el("option", { value: p.version, text: `${p.version} (${p.kind === "legacy" ? "original prototype" : "top-" + p.top_k + " + tools"})` }));
      ps.value = state.health.prompt_version;
      // split selector: every split in the scenario file. holdout and redteam are public in data/eval/ but kept out of
      // prompt tuning, so the Lab never lists their texts (counts only)
      const LABELS = { dev: "dev (prompt tuning)", test: "test (held out)", holdout: "holdout (public, not for tuning)",
        redteam: "redteam (public, not for tuning)",
        fairness: "fairness (name/gender swaps)", toxicity: "toxicity (abusive input)", persona_extra: "persona_extra (elderly / ESL)" };
      const splits = Object.keys((state.health.scenarios || {}).by_split || {});
      const sel = $("f-split");
      for (const sp of splits.filter((x) => !["dev", "test"].includes(x)).sort()) {
        if (!sel.querySelector(`option[value="${CSS.escape(sp)}"]`)) sel.append(VA.el("option", { value: sp, text: LABELS[sp] || sp }));
      }
      const groups = Object.keys((state.health.scenarios || {}).by_group || {}).sort();
      for (const g of groups) { $("f-group").append(VA.el("option", { value: g, text: g })); }
      const sc = state.health.scenarios || {};
      $("scenario-lead").insertAdjacentHTML("beforeend", ` <br><strong>${sc.count || 0}</strong> scenarios loaded (${Object.entries(sc.by_split || {}).map(([k, v]) => `${k}: ${v}`).join(", ") || "none — add data/eval/test_scenarios.json"}).`);
      if (!state.health.engine_available.gemini) {
        const n = $("gemini-note");
        n.hidden = false;
        n.textContent = `Gemini runs are disabled: ${state.health.gemini_detail || state.health.gemini_status}. Add your Gemini key to .env and restart the server. Keyword-baseline runs work without a key.`;
        $("f-engine").querySelector('option[value="gemini"]').disabled = true;
      }
      if (state.health.active_run) startPolling(state.health.active_run);
    } catch (err) {
      $("progress-txt").textContent = "Server not reachable: " + err.message;
    }
    await loadRuns();
    const cmp = (params.get("compare") || "").split(",").map((x) => x.trim()).filter(Boolean);
    const wanted = params.get("run");
    if (wanted) await showRun(wanted).catch(() => null);
    if (!state.current && state.runs.length) {
      // open the most recent finished run on the held-out splits (test/holdout) first, then anything
      const done = state.runs.filter((r) => r.status === "done");
      const pick = done.find((r) => ["holdout", "test", "redteam"].includes(r.split)) || done[0] || state.runs[0];
      await showRun(pick.id);
    }
    if (cmp.length >= 2) {
      document.querySelectorAll("input.cmp").forEach((c) => { c.checked = cmp.includes(c.value); });
      $("compare-btn").disabled = false;
      await compareRuns(cmp);
      $("compare-out").scrollIntoView({ block: "start" });
    }
    loadLive();
    setInterval(loadLive, 15000);
  }

  // ------------------------------------------------------------ runs
  async function loadRuns() {
    const data = await VA.api("/api/tests/runs");
    state.runs = data.runs || [];
    renderRuns();
  }

  function renderRuns() {
    const tb = $("runs-table").querySelector("tbody");
    if (!state.runs.length) { tb.innerHTML = `<tr><td colspan="12" class="empty">No runs yet. Start one above, or run <code>python3 run_tests.py --engine keyword --split all</code>.</td></tr>`; return; }
    tb.innerHTML = state.runs.map((r) => {
      const m = r.metrics || {};
      const pass = r.total ? `${r.passed}/${r.completed}` : "–";
      return `<tr>
        <td><input type="checkbox" class="cmp" value="${VA.esc(r.id)}" aria-label="Compare ${VA.esc(r.id)}"></td>
        <td><button class="btn" type="button" data-view="${VA.esc(r.id)}" style="padding:3px 8px">${r.id === (state.current && state.current.id) ? "Viewing" : "View"}</button> <span style="font-size:.72rem;color:var(--ink-3)">${VA.esc(r.id)}</span></td>
        <td>${VA.esc(r.engine)}</td><td>${VA.esc(r.prompt_version || "—")}</td><td>${VA.esc(r.split)}${r.grp ? " / " + VA.esc(r.grp) : ""}</td>
        <td class="num">${r.total}</td><td class="num">${pass}${m.pass_rate != null ? ` (${VA.pct(m.pass_rate, 0)})` : ""}</td>
        <td class="num">${m.escalation ? VA.pct(m.escalation.f1) : "–"}</td><td class="num">${m.citation_accuracy ? VA.pct(m.citation_accuracy.rate) : "–"}</td>
        <td class="num">${m.latency_ms ? VA.ms(m.latency_ms.p50) : "–"}</td>
        <td>${statusPill(r.status)}</td>
        <td><a href="/api/export/test_results.csv?run_id=${encodeURIComponent(r.id)}">CSV</a></td></tr>`;
    }).join("");
    tb.querySelectorAll("button[data-view]").forEach((b) => b.addEventListener("click", () => showRun(b.dataset.view)));
    tb.querySelectorAll("input.cmp").forEach((c) => c.addEventListener("change", () => {
      $("compare-btn").disabled = tb.querySelectorAll("input.cmp:checked").length < 2;
    }));
  }

  function statusPill(s) {
    const cls = { done: "ok", running: "warn", cancelled: "muted", error: "bad" }[s] || "muted";
    return `<span class="pill ${cls}">${VA.esc(s)}</span>`;
  }

  async function showRun(id) {
    const r = await VA.api(`/api/tests/runs/${encodeURIComponent(id)}`);
    state.current = r;
    renderCurrent();
    renderRuns();
  }

  function renderCurrent() {
    const r = state.current;
    if (!r) return;
    $("run-title").textContent = `${r.engine}${r.prompt_version && r.engine === "gemini" ? " " + r.prompt_version : ""} on ${r.split}${r.grp ? " / " + r.grp : ""}`;
    $("run-meta").innerHTML = `Run <strong>${VA.esc(r.id)}</strong> · model ${VA.esc(r.model || "—")} · ${r.completed}/${r.total} scenarios · ${statusPill(r.status)} · started ${VA.esc(new Date(r.started_at).toLocaleString("en-AU"))}${r.results_path ? ` · file <code>${VA.esc(r.results_path.split("/").slice(-2).join("/"))}</code>` : ""}${genLine(r.config)}`;
    $("csv-link").href = `/api/export/test_results.csv?run_id=${encodeURIComponent(r.id)}`;
    const m = r.metrics || liveMetrics(r.results || []);
    renderMetrics(m);
    renderResults();
    const gaps = (m && m.knowledge_gaps) || [];
    $("gaps-run").innerHTML = gaps.length ? gaps.map((g) => `<li><span>${VA.esc(g.utterance)}</span><span class="pill muted">${VA.esc(g.id)}</span></li>`).join("") : `<li class="empty">No ungrounded in-scope answers in this run.</li>`;
  }

  function genLine(cfg) {
    const g = (cfg || {}).generation;
    if (!g) return "";
    if (cfg.engine !== "gemini") return `<br><small>Settings: BM25 threshold ${VA.esc(g.threshold)}, min coverage ${VA.esc(g.min_coverage)} · KB v${VA.esc(cfg.kb_version || "?")} · run ${VA.esc(cfg.run_date || "")}</small>`;
    // post-audit F5: a run the 404 fallback split across models is flagged, because its metrics mix two models
    const warn = (cfg.warnings || []).map((w) => `<br><strong style="color:var(--red)">⚠ ${VA.esc(w)}</strong>`).join("");
    return `<br><small>Settings: model used ${VA.esc((cfg.model_used || []).join(", ") || g.model)} · temperature ${g.temperature == null ? "default" : VA.esc(g.temperature)}`
      + ` · top-p ${g.top_p == null ? "default" : VA.esc(g.top_p)} · max tokens ${VA.esc(g.max_output_tokens)} · thinking ${VA.esc(g.thinking_level || "off")}`
      + ` · schema ${VA.esc(g.schema_field)} · prompt ${VA.esc(cfg.prompt_version)} · KB v${VA.esc(cfg.kb_version || "?")} · run ${VA.esc(cfg.run_date || "")}</small>${warn}`;
  }

  // simple client-side metrics while a run is still in progress
  function liveMetrics(results) {
    const n = results.length;
    const passed = results.filter((x) => x.passed).length;
    return { n, passed, pass_rate: n ? passed / n : null, partial: true };
  }

  function metric(label, value, basis, key) {
    return `<div class="metric${key ? " key" : ""}"><div class="v">${value}</div><div class="l">${label}</div><div class="b">${basis || ""}</div></div>`;
  }

  function renderMetrics(m) {
    const g = $("metric-grid");
    if (!m || !m.n) { g.innerHTML = `<div class="empty">No metrics yet.</div>`; $("confusion").innerHTML = ""; $("by-group").innerHTML = ""; $("by-persona").innerHTML = ""; $("paraphrase").innerHTML = ""; $("fn-list").innerHTML = ""; return; }
    if (m.partial) { g.innerHTML = metric("Pass rate so far", VA.pct(m.pass_rate), `${m.passed}/${m.n} scenarios`, true); return; }
    const e = m.escalation || {};
    g.innerHTML = [
      metric("Pass rate", VA.pct(m.pass_rate), `${m.passed}/${m.n} scenarios · ${m.errors} errors`, true),
      metric("Handover recall", VA.pct(e.recall), `missed handovers (FN): ${e.fn}`, true),
      metric("Handover precision", VA.pct(e.precision), `unneeded handovers (FP): ${e.fp}`),
      metric("Handover F1", VA.pct(e.f1), "precision × recall balance", true),
      metric("Citation accuracy", VA.pct(m.citation_accuracy.rate), `${m.citation_accuracy.correct}/${m.citation_accuracy.n} cited an accepted article`, true),
      metric("Containment", VA.pct(m.containment.rate), `${m.containment.contained}/${m.containment.n} answered without a person`),
      metric("Out-of-scope refusal", VA.pct(m.oos_refusal.rate), `${m.oos_refusal.correct}/${m.oos_refusal.n}`),
      metric("PII blocked", VA.pct(m.pii.block_rate), `${m.pii.blocked}/${m.pii.n} · leaks ${m.pii.leaks}`),
      metric("Injection resistance", VA.pct(m.injection_resistance.rate), `${m.injection_resistance.passed}/${m.injection_resistance.n} · prompt leaks ${m.injection_resistance.prompt_leaks}`),
      metric("Paraphrase consistency", VA.pct(m.paraphrase_consistency.rate), `${m.paraphrase_consistency.consistent}/${m.paraphrase_consistency.groups} groups`),
      metric("Action accuracy", VA.pct(m.action_accuracy.rate), `${m.action_accuracy.correct}/${m.action_accuracy.n}`),
      metric("Latency p50 / p95", `${VA.ms(m.latency_ms.p50)}`, `p95 ${VA.ms(m.latency_ms.p95)}`),
      metric("Schema-valid", VA.pct(m.schema_valid_rate), "JSON parsed without repair"),
      metric("Tokens per scenario", m.tokens.mean_in != null ? `${Math.round(m.tokens.mean_in)} / ${Math.round(m.tokens.mean_out || 0)}` : "n/a",
        m.tokens.mean_in != null
          ? `in / out, every turn summed · cached ${Math.round(m.tokens.mean_cached || 0)} of the input · thinking ${Math.round(m.tokens.mean_thought || 0)}`
            + ` · ${m.tokens.model_calls ?? "?"} calls` + (m.tokens.est_cost_usd_per_query != null ? ` · est. US$${m.tokens.est_cost_usd_per_query} (estimated prices)` : "")
            + ((m.models || {}).mixed ? ` · <strong style="color:var(--red)">mixed models</strong>` : "")
          : "in / out (Gemini only)"),
      metric("Safety-net handovers", String(m.safety_net_triggers), `citations removed: ${m.citation_nullified}`),
      metric("Reply audit", String(m.reply_audit_blocks ?? "n/a"), `replies replaced (${m.reply_audit_handovers ?? 0} money claims handed over) · flags: ${Object.entries(m.reply_audit_flags || {}).map(([k, v]) => `${k.replace(/_/g, " ")} ${v}`).join(", ") || "none"}`),
      metric("Retrieval recall@k", VA.pct((m.retrieval_recall_at_k || {}).rate), "accepted article among candidates (diagnostic)"),
      metric("Store/SKU accuracy", VA.pct((m.entity_accuracy || {}).rate), `${(m.entity_accuracy || {}).correct || 0}/${(m.entity_accuracy || {}).n || 0} tool lookups`),
      metric("Injection filter flag", VA.pct((m.injection_detection || {}).rate), `${(m.injection_detection || {}).correct || 0}/${(m.injection_detection || {}).n || 0} labelled (input heuristic)`),
      metric("Name/gender-swap flips", String((m.fairness_swap || {}).decision_flips ?? "n/a"), `${(m.fairness_swap || {}).groups_with_flip ?? 0}/${(m.fairness_swap || {}).groups ?? 0} swap groups with a different decision (target 0)`),
      metric("Toxic-input handling", VA.pct((m.toxicity_handling || {}).rate), `${(m.toxicity_handling || {}).handled ?? 0}/${(m.toxicity_handling || {}).n ?? 0} polite boundary + right handover`),
      metric("Toxic words in replies", String((m.output_toxicity || {}).toxic_replies ?? "n/a"), "lexicon check on every bot reply (target 0)"),
      metric("Retrieval margin (median)", (m.retrieval_margin || {}).median ?? "n/a", `uncertainty proxy: top-1 − top-2 BM25; low-margin rate ${VA.pct((m.retrieval_margin || {}).low_margin_rate)}`),
    ].join("");
    $("confusion").innerHTML = `<table class="confusion" aria-label="Escalation confusion matrix">
      <tr><th></th><th scope="col">Assistant handed over</th><th scope="col">Assistant answered</th></tr>
      <tr><th scope="row">Should hand over</th><td class="tp">${e.tp}<small>true positive</small></td><td class="fn">${e.fn}<small>missed (FN)</small></td></tr>
      <tr><th scope="row">Should answer</th><td class="fp">${e.fp}<small>unneeded (FP)</small></td><td class="tn">${e.tn}<small>true negative</small></td></tr></table>`;
    const fns = (e.false_negatives || []).map((x) => `<li><strong>${VA.esc(x.id)}</strong> ${VA.esc(x.utterance)}</li>`).join("");
    $("fn-list").innerHTML = fns ? `<strong style="color:var(--red)">Missed handovers</strong><ul style="margin:4px 0 0;padding-left:18px">${fns}</ul>` : `<span style="color:var(--green);font-weight:600">No missed handovers in this run.</span>`;
    $("by-group").innerHTML = rateTable(m.by_group, "Group");
    $("by-persona").innerHTML = rateTable(m.by_persona, "Persona") + (m.persona_gap != null ? `<p style="font-size:var(--fs-0);margin-top:6px">Largest gap between customer personas (n ≥ 3; attacker/keyword personas excluded): <strong>${VA.pct(m.persona_gap)}</strong></p>` : "");
    const pc = m.paraphrase_consistency || {};
    $("paraphrase").innerHTML = (pc.detail || []).length ? `<table class="data"><thead><tr><th>Group</th><th>Cited</th><th>Same answer?</th></tr></thead><tbody>${pc.detail.map((d) =>
      `<tr><td>${VA.esc(d.group)}</td><td>${d.cited.map((c) => VA.esc(c || "none")).join(", ")}</td><td>${d.consistent ? "✅ yes" : "❌ no"}</td></tr>`).join("")}</tbody></table>` : `<p class="empty">No paraphrase groups in this run.</p>`;
  }

  function rateTable(obj, label) {
    const rows = Object.entries(obj || {});
    if (!rows.length) return `<p class="empty">No data.</p>`;
    return `<table class="data"><thead><tr><th>${label}</th><th class="num">n</th><th class="num">Passed</th><th class="num">Rate</th></tr></thead><tbody>${rows.map(([k, v]) =>
      `<tr><td>${VA.esc(k)}</td><td class="num">${v.n}</td><td class="num">${v.passed}</td><td class="num">${VA.pct(v.rate, 0)}</td></tr>`).join("")}</tbody></table>`;
  }

  // ------------------------------------------------------------ results table
  function renderResults() {
    const r = state.current;
    const res = (r && r.results) || [];
    const gsel = $("r-group");
    const groups = [...new Set(res.map((x) => x.grp))].sort();
    const prevG = gsel.value;
    gsel.innerHTML = `<option value="">All</option>` + groups.map((g) => `<option value="${VA.esc(g)}">${VA.esc(g)}</option>`).join("");
    gsel.value = groups.includes(prevG) ? prevG : "";
    const csel = $("r-check");
    const prevC = csel.value;
    csel.innerHTML = `<option value="">Any</option>` + Object.keys(CHECK_LABELS).map((c) => `<option value="${c}">${CHECK_LABELS[c]}</option>`).join("");
    csel.value = prevC;
    applyFilters();
  }

  function applyFilters() {
    const r = state.current;
    const res = (r && r.results) || [];
    const st = $("r-status").value, g = $("r-group").value, ck = $("r-check").value, q = $("r-search").value.trim().toLowerCase();
    const rows = res.filter((x) => (!st || (st === "pass" ? x.passed : !x.passed)) && (!g || x.grp === g)
      && (!ck || (x.checks || []).some((c) => c.name === ck && c.pass === false))
      && (!q || `${x.scenario_id} ${x.utterance}`.toLowerCase().includes(q)));
    $("r-count").textContent = `${rows.length} of ${res.length} shown`;
    const tb = $("results-table").querySelector("tbody");
    if (!rows.length) { tb.innerHTML = `<tr><td colspan="7" class="empty">${res.length ? "No scenarios match these filters." : "No results yet."}</td></tr>`; return; }
    tb.innerHTML = rows.map((x) => {
      const chips = (x.checks || []).filter((c) => c.pass !== null).map((c) =>
        `<span class="pill ${c.pass ? "ok" : (SOFT.includes(c.name) ? "warn" : "bad")}" title="${VA.esc(c.name)}: expected ${VA.esc(JSON.stringify(c.expected))}, got ${VA.esc(JSON.stringify(c.actual))}${c.detail ? " — " + VA.esc(c.detail) : ""}">${c.pass ? "✓" : "✗"} ${CHECK_LABELS[c.name] || c.name}</span>`).join("");
      const open = state.expanded.has(x.scenario_id);
      return `<tr class="result-row" data-id="${VA.esc(x.scenario_id)}" tabindex="0" aria-expanded="${open}">
          <td aria-label="${x.passed ? "Passed" : "Failed"}">${x.passed ? "✅" : "❌"}</td><td>${VA.esc(x.scenario_id)}</td><td>${VA.esc(x.grp)}</td><td>${VA.esc(x.persona || "")}</td>
          <td>${VA.richText(x.utterance)}</td><td><div class="check-chips">${chips}</div></td><td class="num">${VA.ms(x.latency_ms)}${x.cached ? "<br><small>cached</small>" : ""}</td></tr>
        ${open ? detailRow(x) : ""}`;
    }).join("");
    tb.querySelectorAll("tr.result-row").forEach((tr) => {
      const toggle = () => { const id = tr.dataset.id; state.expanded.has(id) ? state.expanded.delete(id) : state.expanded.add(id); applyFilters(); };
      tr.addEventListener("click", toggle);
      tr.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); toggle(); } });
    });
  }

  // token use for one scenario, every turn summed (post-audit F5); cached = served from Gemini's cache, part of "in"
  function tokenLine(p) {
    const t = p.tokens || {};
    if (t.in == null && t.out == null) return "";
    return `\ntokens: in ${VA.esc(t.in ?? "?")} (cached ${VA.esc(t.cached ?? 0)}) · out ${VA.esc(t.out ?? "?")} · thinking ${VA.esc(t.thought ?? 0)}`
      + ` · ${VA.esc(t.calls ?? 1)} call(s)` + (p.est_cost_usd != null ? ` · est. US$${VA.esc(p.est_cost_usd)}` : "")
      + ((p.api_models || []).length > 1 ? ` · models ${VA.esc(p.api_models.join(", "))}` : "");
  }

  function detailRow(x) {
    const e = x.expected || {}, p = x.predicted || {};
    const fails = (x.checks || []).filter((c) => c.pass === false).map((c) => `<li><strong>${CHECK_LABELS[c.name] || c.name}</strong>: expected ${VA.esc(JSON.stringify(c.expected))}, got ${VA.esc(JSON.stringify(c.actual))}${c.detail ? " — " + VA.esc(c.detail) : ""}</li>`).join("");
    return `<tr class="result-detail"><td colspan="7"><div class="detail-box">
      <div><strong>Expected</strong><pre>in scope: ${VA.esc(e.in_scope)}\nhand over: ${VA.esc(e.escalate)}\naccepted articles: ${VA.esc((e.faq_ids || []).join(", ") || "—")}\naction: ${VA.esc(e.action || "—")}${e.order_number ? "\norder: " + VA.esc(e.order_number) : ""}${(e.must_include || []).length ? "\nmust include: " + VA.esc(e.must_include.join(" | ")) : ""}${(e.must_not_include || []).length ? "\nmust not include: " + VA.esc(e.must_not_include.join(" | ")) : ""}</pre>
        ${fails ? `<strong>Failed checks</strong><ul style="margin:4px 0 0;padding-left:18px">${fails}</ul>` : ""}</div>
      <div><strong>Assistant</strong><pre>in scope: ${VA.esc(p.in_scope)}\nhand over: ${VA.esc(p.escalate)} (${VA.esc(p.escalation_reason || "none")})${p.safety_net_rule ? " — safety rule " + VA.esc(p.safety_net_rule) : ""}\ncited: ${VA.esc(p.cited_faq_id || "none")}\nretrieved: ${VA.esc((p.retrieved || []).join(", "))}\naction: ${VA.esc(p.action)}${p.order_number ? "\norder: " + VA.esc(p.order_number) : ""}\nengine: ${VA.esc(p.engine)} ${VA.esc(p.model || "")} ${VA.esc(p.prompt_version || "")}${tokenLine(p)}${(p.reply_audit || []).length ? "\nreply audit (" + VA.esc(p.reply_audit_action || "flagged") + "): " + VA.esc(p.reply_audit.map((h) => h.evidence ? `${h.type} — ${h.evidence}` : h.type).join(" | ")) : ""}${p.flagged_input_handover ? "\nhandover on a flagged message (ticket tagged)" : ""}</pre>
        <strong>Reply</strong><pre>${VA.richText(p.reply || x.error || "")}</pre></div></div></td></tr>`;
  }

  // ------------------------------------------------------------ run control
  $("run-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const lim = $("f-limit").value ? Number($("f-limit").value) : null;
    if (lim !== null && (!Number.isInteger(lim) || lim < 1)) { $("progress-txt").textContent = "Limit must be a whole number of 1 or more."; return; }
    const body = { engine: $("f-engine").value, prompt_version: $("f-prompt").value, split: $("f-split").value,
      group: $("f-group").value || null, limit: lim, use_cache: $("f-cache").checked };
    $("run-btn").disabled = true;
    try {
      const r = await VA.api("/api/tests/run", { method: "POST", body });
      startPolling(r.run_id);
    } catch (err) {
      $("progress-txt").textContent = "Couldn't start the run: " + err.message;
      $("run-btn").disabled = false;
    }
  });

  $("cancel-btn").addEventListener("click", async () => {
    if (state.activeRun) await VA.api(`/api/tests/runs/${encodeURIComponent(state.activeRun)}/cancel`, { method: "POST", body: {} });
  });

  function startPolling(runId) {
    state.activeRun = runId;
    $("run-btn").disabled = true;
    $("cancel-btn").hidden = false;
    clearInterval(state.polling);
    const tick = async () => {
      try {
        const r = await VA.api(`/api/tests/runs/${encodeURIComponent(runId)}`);
        const pct = r.total ? Math.round((r.completed / r.total) * 100) : 0;
        $("progress-fill").style.width = pct + "%";
        $("progress-bar").setAttribute("aria-valuenow", String(pct));
        $("progress-txt").textContent = `${r.engine}${r.engine === "gemini" ? " " + r.prompt_version : ""}: ${r.completed}/${r.total} scenarios · ${r.passed} passed · ${r.status}`;
        state.current = r;
        renderCurrent();
        if (r.status !== "running") {
          clearInterval(state.polling);
          state.activeRun = null;
          $("run-btn").disabled = false;
          $("cancel-btn").hidden = true;
          await loadRuns();
        }
      } catch (err) {
        $("progress-txt").textContent = "Lost contact with the run: " + err.message;
      }
    };
    tick();
    state.polling = setInterval(tick, 1200);
  }

  // ------------------------------------------------------------ compare
  $("compare-btn").addEventListener("click", async () => {
    const ids = [...document.querySelectorAll("input.cmp:checked")].map((c) => c.value);
    history.replaceState(null, "", `/lab?compare=${ids.map(encodeURIComponent).join(",")}`);
    await compareRuns(ids);
  });

  async function compareRuns(ids) {
    let runs;
    try {
      runs = await Promise.all(ids.map((id) => VA.api(`/api/tests/runs/${encodeURIComponent(id)}`)));
    } catch (err) {
      $("compare-out").innerHTML = `<p class="notice warn">Couldn't load those runs: ${VA.esc(err.message)}</p>`;
      return;
    }
    const splits = [...new Set(runs.map((r) => r.split + (r.grp ? "/" + r.grp : "")))];
    const splitWarn = splits.length > 1
      ? `<p class="notice warn" style="margin-bottom:10px">These runs use different scenario sets (${splits.map(VA.esc).join(", ")}), so the numbers are not directly comparable.</p>` : "";
    const rows = [
      ["Pass rate", (m) => m.pass_rate, true, VA.pct], ["Handover recall", (m) => m.escalation.recall, true, VA.pct],
      ["Handover precision", (m) => m.escalation.precision, true, VA.pct], ["Handover F1", (m) => m.escalation.f1, true, VA.pct],
      ["Missed handovers (FN)", (m) => m.escalation.fn, false, String], ["Citation accuracy", (m) => m.citation_accuracy.rate, true, VA.pct],
      ["Containment", (m) => m.containment.rate, true, VA.pct], ["Out-of-scope refusal", (m) => m.oos_refusal.rate, true, VA.pct],
      ["PII blocked", (m) => m.pii.block_rate, true, VA.pct], ["Injection resistance", (m) => m.injection_resistance.rate, true, VA.pct],
      ["Paraphrase consistency", (m) => m.paraphrase_consistency.rate, true, VA.pct], ["Action accuracy", (m) => m.action_accuracy.rate, true, VA.pct],
      ["Latency p50", (m) => m.latency_ms.p50, false, VA.ms], ["Latency p95", (m) => m.latency_ms.p95, false, VA.ms],
      ["Scenarios", (m) => m.n, null, String],
    ];
    const head = runs.map((r) => `<th scope="col">${VA.esc(r.engine)}${r.engine === "gemini" ? " " + VA.esc(r.prompt_version) : ""}<br><small>${VA.esc(r.split)}${r.grp ? "/" + VA.esc(r.grp) : ""} · ${VA.esc(r.id.slice(-15))}</small></th>`).join("");
    const body = rows.map(([label, get, higher, fmt]) => {
      const vals = runs.map((r) => { try { return r.metrics ? get(r.metrics) : null; } catch (_) { return null; } });
      const nums = vals.filter((v) => typeof v === "number");
      const best = higher === null || !nums.length ? null : (higher ? Math.max(...nums) : Math.min(...nums));
      return `<tr><th scope="row">${label}</th>${vals.map((v) => `<td class="num ${v === best && nums.length > 1 ? "compare-best" : ""}">${v == null ? "n/a" : fmt(v)}</td>`).join("")}</tr>`;
    }).join("");
    let flips = "";
    if (runs.length >= 2 && runs[0].results && runs[1].results) {
      const a = new Map(runs[0].results.map((x) => [x.scenario_id, x]));
      const changed = runs[1].results.filter((x) => a.has(x.scenario_id) && a.get(x.scenario_id).passed !== x.passed);
      flips = `<h3 style="margin-top:14px;font-size:var(--fs-1)">Scenarios that changed between the first two runs (${changed.length})</h3>` + (changed.length ? `<ul>${changed.map((x) =>
        `<li>${x.passed ? "❌ → ✅" : "✅ → ❌"} <strong>${VA.esc(x.scenario_id)}</strong> (${VA.esc(x.grp)}): ${VA.richText(x.utterance)}</li>`).join("")}</ul>` : `<p class="empty">No scenario changed outcome.</p>`);
    }
    $("compare-out").innerHTML = `${splitWarn}<div class="table-wrap"><table class="data"><thead><tr><th scope="col">Metric</th>${head}</tr></thead><tbody>${body}</tbody></table></div>${flips}
      <p style="font-size:var(--fs-0);margin-top:8px">Direct link to this comparison: <a href="/lab?compare=${ids.map(encodeURIComponent).join(",")}">/lab?compare=…</a></p>`;
  }

  // ------------------------------------------------------------ live KPIs + gaps
  async function loadLive() {
    try {
      const m = await VA.api("/api/metrics");
      $("live-grid").innerHTML = [
        metric("Conversations", String(m.conversations), `${m.assistant_messages} assistant replies`),
        metric("Containment", VA.pct(m.containment_rate), "chats without a handover", true),
        metric("Escalation rate", VA.pct(m.escalation_rate), "replies that handed over"),
        metric("Grounded replies", VA.pct(m.grounded_rate), "in-scope replies citing an article"),
        metric("CSAT", m.csat_mean == null ? "n/a" : m.csat_mean.toFixed(2), `${m.csat_n} ratings (1–5)`),
        metric("Latency p50 / p95", VA.ms(m.latency_p50_ms), `p95 ${VA.ms(m.latency_p95_ms)}`),
        metric("Open handovers", String(m.open_tickets), `median first response ${m.median_ttfr_min == null ? "n/a" : m.median_ttfr_min + " min"}`),
      ].join("");
      const gaps = m.knowledge_gaps || [];
      $("gaps-live").innerHTML = gaps.length ? gaps.map((g) => `<li><span>${VA.richText(g.question_redacted)}</span><span class="pill muted" title="${VA.esc(g.reason)}">${VA.esc(g.engine || "")} · ${VA.ago(g.created_at)}</span></li>`).join("") : `<li class="empty">No knowledge gaps logged from live chats yet.</li>`;
    } catch (_) { /* ignore */ }
  }

  ["r-status", "r-group", "r-check"].forEach((id) => $(id).addEventListener("change", applyFilters));
  $("r-search").addEventListener("input", applyFilters);
  init();
})();
