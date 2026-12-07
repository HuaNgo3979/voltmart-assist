/* Shared helpers for all three pages (no frameworks, no CDN). */
"use strict";

const VA = (() => {
  async function api(path, options = {}) {
    const { timeoutMs, ...rest } = options;
    const opts = { headers: { "Content-Type": "application/json" }, ...rest };
    if (opts.body && typeof opts.body !== "string") opts.body = JSON.stringify(opts.body);
    let timer = null;
    if (timeoutMs && typeof AbortController !== "undefined") {
      const ctrl = new AbortController();
      opts.signal = ctrl.signal;
      timer = setTimeout(() => ctrl.abort(), timeoutMs);
    }
    let res;
    try {
      res = await fetch(path, opts);
    } catch (e) {
      throw new Error(e && e.name === "AbortError" ? "the server took too long to answer" : "the server could not be reached");
    } finally {
      if (timer) clearTimeout(timer);
    }
    let data = null;
    try { data = await res.json(); } catch (_) { data = null; }
    if (!res.ok) {
      const msg = (data && data.error) || `Request failed (${res.status})`;
      const err = new Error(msg);
      err.status = res.status;
      throw err;
    }
    return data;
  }

  function esc(value) {
    return String(value == null ? "" : value)
      .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;").replace(/'/g, "&#39;");
  }

  /* Escape, then style redaction tokens like [CARD REDACTED ••••1111] */
  function richText(text) {
    return esc(text).replace(/\[(CARD REDACTED[^\]]*|EMAIL REDACTED|PHONE REDACTED|PASSWORD REDACTED|link removed)\]/g,
      '<span class="redaction" title="Hidden for your privacy">[$1]</span>');
  }

  function el(tag, attrs = {}, html = "") {
    const node = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs)) {
      if (v === null || v === undefined || v === false) continue;
      if (k === "class") node.className = v;
      else if (k === "text") node.textContent = v;
      else node.setAttribute(k, v === true ? "" : v);
    }
    if (html) node.innerHTML = html;
    return node;
  }

  function ago(iso) {
    if (!iso) return "—";
    const s = Math.max(0, (Date.now() - new Date(iso).getTime()) / 1000);
    if (s < 60) return `${Math.round(s)}s ago`;
    if (s < 3600) return `${Math.round(s / 60)} min ago`;
    if (s < 86400) return `${(s / 3600).toFixed(1)} h ago`;
    return `${Math.round(s / 86400)} d ago`;
  }

  function until(iso) {
    if (!iso) return { text: "—", cls: "" };
    const s = (new Date(iso).getTime() - Date.now()) / 1000;
    const m = Math.round(Math.abs(s) / 60);
    const label = m >= 120 ? `${(m / 60).toFixed(1)} h` : `${m} min`;
    if (s < 0) return { text: `SLA breached ${label} ago`, cls: "breach" };
    return { text: `First reply due in ${label}`, cls: s < 900 ? "soon" : "" };
  }

  function pct(v, digits = 1) {
    return v === null || v === undefined ? "n/a" : `${(v * 100).toFixed(digits)}%`;
  }

  function ms(v) {
    if (v === null || v === undefined) return "n/a";
    return v >= 1000 ? `${(v / 1000).toFixed(2)} s` : `${Math.round(v * 10) / 10} ms`;
  }

  function storageGet(key, fallback = null) {
    try { const v = sessionStorage.getItem(key); return v === null ? fallback : v; } catch (_) { return fallback; }
  }
  function storageSet(key, value) {
    try { sessionStorage.setItem(key, value); } catch (_) { /* private mode: ignore */ }
  }
  function localGet(key, fallback = null) {
    try { const v = localStorage.getItem(key); return v === null ? fallback : v; } catch (_) { return fallback; }
  }
  function localSet(key, value) {
    try { localStorage.setItem(key, value); } catch (_) { /* ignore */ }
  }

  const REASON_LABELS = {
    damaged_or_faulty: "Damaged or faulty item", wrong_or_missing_item: "Wrong or missing item",
    late_or_lost_delivery: "Late or lost delivery", refund_or_payment_dispute: "Refund or payment problem",
    order_change_or_cancel: "Order change or cancellation", account_security: "Account security",
    fraud_or_scam: "Suspected scam or fraud", product_safety: "Product safety risk", complaint: "Complaint",
    customer_requested_human: "Customer asked for a person", privacy_request: "Privacy request", vulnerable_customer: "Customer may be vulnerable", other: "Needs review",
  };

  /* Large-text Presentation Mode, remembered per page (chat, staff, lab). */
  function setupPresentation(buttonId, key) {
    const btn = document.getElementById(buttonId);
    if (!btn) return;
    const apply = (on) => {
      document.body.classList.toggle("presenting", on);
      btn.setAttribute("aria-pressed", String(on));
      localSet(key, on ? "1" : "0");
    };
    apply(localGet(key) === "1");
    btn.addEventListener("click", () => apply(!document.body.classList.contains("presenting")));
  }

  return { api, esc, richText, el, ago, until, pct, ms, storageGet, storageSet, localGet, localSet, REASON_LABELS, setupPresentation };
})();
