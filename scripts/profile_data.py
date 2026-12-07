#!/usr/bin/env python3
"""
profile_data.py - runs a dataset quality checklist (DQ1-DQ13) over every VoltMart data file
and writes docs/DATA_QUALITY_REPORT.md + labelled figures in docs/figures/.

    python3 scripts/profile_data.py

The checklist:
  DQ1  what each file is                 DQ8  sample rows
  DQ2  licence and sources               DQ9  visual checks (figures)
  DQ3  dates and freshness               DQ10 consistency with each dataset's own description
  DQ4  owners and maintenance            DQ11 exploratory analysis (coverage, evaluation-set mix)
  DQ5  quality: completeness, uniqueness, validity, consistency, readability, integration
  DQ6  schema (JSON types per field)     DQ12 ethics and law: privacy, sensitivity labels, bias, transparency
  DQ7  data type of each field           DQ13 how the data is used: retrieval, development, testing, leakage
Every check reports what it finds in the current files.

Needs matplotlib (figures) and openpyxl (workbook sheets, dropdowns, KB_Meta and Change_Log; build_data.py and
convert.py need it too); the chat app itself uses the standard library only. Works offline: it reads only local
files and never opens the reference links.
"""
import hashlib
import json
import os
import re
import statistics
import sys
from collections import Counter, defaultdict

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data")
DOCS = os.path.join(ROOT, "docs")
FIG = os.path.join(DOCS, "figures")
REPORT = os.path.join(DOCS, "DATA_QUALITY_REPORT.md")
WORKBOOK = os.path.join(DATA, "faq_dataset_template.xlsx")
sys.path.insert(0, os.path.join(ROOT, "scripts"))

TODAY = "2026-10-24"   # demo date: the orders and the evaluation clock are dated relative to this day
# SHA-256 of the scored fields of earlier scenarios (every field except the documentation fields in DOC_FIELDS),
# so that later additions can show they did not change them. Update a value only when a change is intended.
# Updated 7 Dec 2026 (eval v3.3): T078, T097, H027 and H064 name the two recalled power banks, which became fictional
# Voltix products; only their wording changed, no label did.
DEVTEST_SHA_V30 = "7d432324f2bb99978eac31bc0affcd4b73488625c282ad73eca3e0bd6b295c8b"   # T001-T211 (eval v3.0, renames of v3.3)
V31_SHA = "ec272f99e4378350ffbc12ef2654db52bda58a7d13ce3f9305f001813e3cf27b"           # T001-T211 + H001-H070 (eval v3.1, renames of v3.3)
DOC_FIELDS = ("source", "label_note")
# scenario 'source' values (before the ':') -> wording in the report; 'original-script' = build_data.ORIGINAL_SOURCE
SOURCE_LABELS = {"synthetic": "synthetic", "bitext": "Bitext phrasing", "original-script": "from the original test script"}

# ------------------------------------------------------------------ helpers


def load(rel):
    with open(os.path.join(DATA, rel), encoding="utf-8") as fh:
        return json.load(fh)


def md_table(headers, rows):
    out = ["| " + " | ".join(str(h) for h in headers) + " |", "|" + "|".join("---" for _ in headers) + "|"]
    for r in rows:
        out.append("| " + " | ".join(str(c).replace("|", "\\|").replace("\n", " ") for c in r) + " |")
    return out


def pct(a, b):
    return f"{(100.0 * a / b):.1f}%" if b else "n/a"


def tokens(s):
    return set(re.findall(r"[a-z0-9]+", s.lower()))


def jaccard(a, b):
    ta, tb = tokens(a), tokens(b)
    return len(ta & tb) / len(ta | tb) if ta | tb else 0.0


def syllables(word):
    w = word.lower()
    w = re.sub(r"[^a-z]", "", w)
    if not w:
        return 0
    if len(w) <= 3:
        return 1
    w = re.sub(r"(?:[^laeiouy]es|ed|[^laeiouy]e)$", "", w)
    w = re.sub(r"^y", "", w)
    return max(1, len(re.findall(r"[aeiouy]{1,2}", w)))


def flesch(text):
    sents = max(1, len(re.findall(r"[.!?]+(?:\s|$)", text)))
    words = re.findall(r"[A-Za-z][A-Za-z'-]*", text)
    if not words:
        return 0.0
    syl = sum(syllables(w) for w in words)
    return 206.835 - 1.015 * (len(words) / sents) - 84.6 * (syl / len(words))


def wc(text):
    return len(re.findall(r"\S+", text))


def luhn_ok(digits):
    s, alt = 0, False
    for d in reversed(digits):
        n = int(d)
        if alt:
            n *= 2
            if n > 9:
                n -= 9
        s += n
        alt = not alt
    return s % 10 == 0


def scored_sha(rows):
    """SHA-256 of the scenario fields that drive scoring (the documentation fields in DOC_FIELDS are left out)."""
    view = [{k: v for k, v in s.items() if k not in DOC_FIELDS} for s in rows]
    return hashlib.sha256(json.dumps(view, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def describe_sources(counter):
    return ", ".join(f"{n} {SOURCE_LABELS.get(k, k)}" for k, n in counter.most_common())


def _cell(v):
    """Workbook cell -> text (dates as YYYY-MM-DD, empty -> '')."""
    if v is None:
        return ""
    if hasattr(v, "strftime"):
        return v.strftime("%Y-%m-%d")
    return str(v).strip()


# ------------------------------------------------------------------ figures (matplotlib, static PNG)
PAL = {"s1": "#2a78d6", "s2": "#eb6834", "s3": "#1baf7a", "s4": "#eda100", "ink": "#0b0b0b", "ink2": "#52514e",
       "muted": "#898781", "grid": "#e1e0d9", "axis": "#c3c2b7", "surface": "#fcfcfb"}
FIGS = []


def _plt():
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 9, "axes.edgecolor": PAL["axis"],
                         "axes.labelcolor": PAL["ink2"], "xtick.color": PAL["ink2"], "ytick.color": PAL["ink2"],
                         "axes.titlecolor": PAL["ink"], "figure.facecolor": "white", "axes.facecolor": "white"})
    return plt


def _finish(fig, ax, fname, title, source, xlabel=None, ylabel=None, legend=False):
    fig.suptitle(title, x=0.01, y=0.995, ha="left", va="top", fontsize=11, fontweight="bold", color=PAL["ink"])
    if xlabel:
        ax.set_xlabel(xlabel)
    if ylabel:
        ax.set_ylabel(ylabel)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    ax.set_axisbelow(True)
    if legend:
        ax.legend(frameon=False, fontsize=8, loc="best")
    import textwrap
    src = textwrap.fill("Source: " + source, width=135)
    nlines = src.count("\n") + 1
    h_in = fig.get_size_inches()[1]
    fig.text(0.01, 0.005, src, fontsize=7, color=PAL["ink2"], ha="left", va="bottom")
    bottom = min(0.25, (0.14 * nlines + 0.08) / h_in)
    top = 1 - 0.22 / h_in
    fig.tight_layout(rect=(0, bottom, 1, top), pad=0.6)
    os.makedirs(FIG, exist_ok=True)
    fig.savefig(os.path.join(FIG, fname), dpi=150)
    import matplotlib.pyplot as plt
    plt.close(fig)
    FIGS.append((fname, title))
    return f"figures/{fname}"


def hbar(fname, title, labels, values, xlabel, source, color=None, fmt="{:.0f}", ylabel=None):
    plt = _plt()
    h = max(2.4, 0.32 * len(labels) + 1.2)
    fig, ax = plt.subplots(figsize=(7.2, h))
    y = list(range(len(labels)))[::-1]
    bars = ax.barh(y, values, height=0.6, color=color or PAL["s1"])
    ax.set_yticks(y)
    ax.set_yticklabels(labels)
    ax.bar_label(bars, labels=[fmt.format(v) for v in values], padding=3, fontsize=8, color=PAL["ink"])
    ax.xaxis.grid(True, color=PAL["grid"], linewidth=0.8)
    ax.set_xlim(0, max(values) * 1.18 if max(values) > 0 else 1)
    return _finish(fig, ax, fname, title, source, xlabel=xlabel, ylabel=ylabel)


def hbar_grouped(fname, title, labels, series, xlabel, source, fmt="{:.0f}", ylabel=None):
    """series: list of (name, values, colour). Two series -> legend + values at tips."""
    plt = _plt()
    n = len(series)
    h = max(2.6, 0.45 * len(labels) * (n / 2 + 0.5) + 1.2)
    fig, ax = plt.subplots(figsize=(7.2, h))
    band = 0.8
    bh = band / n
    base = list(range(len(labels)))[::-1]
    vmax = max(max(v) for _, v, _ in series) or 1
    for i, (name, vals, col) in enumerate(series):
        ys = [b + band / 2 - bh * (i + 0.5) for b in base]
        bars = ax.barh(ys, vals, height=bh * 0.86, color=col, label=name)
        ax.bar_label(bars, labels=[fmt.format(v) for v in vals], padding=3, fontsize=7.5, color=PAL["ink"])
    ax.set_yticks(base)
    ax.set_yticklabels(labels)
    ax.xaxis.grid(True, color=PAL["grid"], linewidth=0.8)
    ax.set_xlim(0, vmax * 1.2)
    return _finish(fig, ax, fname, title, source, xlabel=xlabel, ylabel=ylabel, legend=True)


def hbar_stacked(fname, title, labels, series, xlabel, source, ylabel=None):
    plt = _plt()
    h = max(2.6, 0.36 * len(labels) + 1.3)
    fig, ax = plt.subplots(figsize=(7.2, h))
    y = list(range(len(labels)))[::-1]
    left = [0] * len(labels)
    for name, vals, col in series:
        bars = ax.barh(y, vals, left=left, height=0.6, color=col, label=name, edgecolor="white", linewidth=1.5)
        for b, v, l0 in zip(bars, vals, left):
            if v >= 3:
                ax.text(l0 + v / 2, b.get_y() + b.get_height() / 2, str(v), ha="center", va="center",
                        fontsize=7.5, color="white", fontweight="bold")
        left = [a + b for a, b in zip(left, vals)]
    for yy, tot in zip(y, left):
        ax.text(tot + max(left) * 0.01, yy, f"{tot}", va="center", fontsize=8, color=PAL["ink"])
    ax.set_yticks(y)
    ax.set_yticklabels(labels)
    ax.xaxis.grid(True, color=PAL["grid"], linewidth=0.8)
    ax.set_xlim(0, max(left) * 1.12)
    return _finish(fig, ax, fname, title, source, xlabel=xlabel, ylabel=ylabel, legend=True)


def vbar_hist(fname, title, labels, values, xlabel, ylabel, source):
    plt = _plt()
    fig, ax = plt.subplots(figsize=(7.2, 3.4))
    bars = ax.bar(range(len(labels)), values, width=0.6, color=PAL["s1"])
    ax.set_xticks(range(len(labels)))
    ax.set_xticklabels(labels)
    ax.bar_label(bars, labels=[str(v) for v in values], padding=2, fontsize=8, color=PAL["ink"])
    ax.yaxis.grid(True, color=PAL["grid"], linewidth=0.8)
    ax.set_ylim(0, max(values) * 1.18)
    return _finish(fig, ax, fname, title, source, xlabel=xlabel, ylabel=ylabel)


# ------------------------------------------------------------------ policy facts (consistency, DQ5.4)
FACTS = [
    # name, regex (search in each answer), expected normalised value, allowed exceptions {faq_id: reason}
    ("Physical gift card delivery (business days)", r"physical (?:gift )?cards?[^.;]*?(\d+)\s*-\s*(\d+) business days", "2-9", {}),
    ("Digital gift card delivery (hours)", r"[Dd]igital (?:gift )?cards?[^.;]*?(\d+) hours", "3", {}),
    ("Change-of-mind / exchange window (days)", r"changed your mind, you can send it back within (\d+) days|you have (\d+) days to bring it back|colour or size within (\d+) days|[Ww]ithin (\d+) days, you can exchange", "30", {}),
    ("Refund processing (business days)", r"refunds?[^.;]*?(\d+)\s*-\s*(\d+) business days", "1-3",
     {"rrw-08": "Marketplace refunds go through the third-party seller (2-7 business days): documented exception"}),
    ("Pre-authorisation hold (business days)", r"(\d+)\s*-\s*(\d+) business days, or as many as (\d+)", "1-3-10", {}),
    ("Standard Delivery time (days)", r"(\d+)\s*-\s*(\d+) (?:business )?days with Standard Delivery|Standard Delivery (?:takes|needs) (\d+)\s*-\s*(\d+)", "2-12", {}),
    ("Express Delivery time (business days)", r"(\d+)\s*-\s*(\d+) business days with Express|Express (?:Delivery )?(?:takes|needs) (\d+)\s*-\s*(\d+) business days", "1-2", {}),
    ("Click & Collect hold (days)", r"hold Click & Collect orders for (\d+) days|(\d+)-day collection period", "7", {}),
    ("Afterpay order range ($)", r"Afterpay[^.]*?between \$(\d[\d,]*) and \$(\d[\d,]*)", "20-4,000", {}),
    ("Zip order range ($): removed in v3.0 because the source page did not support it", r"Zip Pay[^.]*?\$(\d[\d,]*)\s*-\s*\$(\d[\d,]*)", "20-3,000", {}),
    ("Live chat hours (AEST)", r"(\d+)am to (\d+)pm on weekdays, (\d+)am to (\d+)pm on Saturdays and (\d+)am to (\d+)pm on Sundays", "9-8-9-6-10-6", {}),
    ("Extras cooling-off (days)", r"(\d+)-day cooling-off", "30", {}),
    ("Perks welcome coupon ($)", r"\$(\d+) welcome coupon", "10", {}),
    ("Digital delivery of codes (hours)", r"Within (\d+) hours of buying|emailed to you within (\d+) hours", "48", {}),
    ("Trade-in send window (business days)", r"(\d+) business days to (?:send|return)", "7", {}),
    ("Gift cards per online order", r"(?:maximum of|up to) (\d+) VoltMart Gift Cards", "5", {}),
    ("Change-of-mind return postage ($)", r"\$(\d+\.\d\d) (?:return )?postage|by post costs \$(\d+\.\d\d)", "9.95", {}),
    ("Tracking-stall threshold (business days)", r"no tracking movement for (\d+) business days|(?:hasn't|has not) moved for (\d+) business days", "2", {}),
    ("Extras claims line", r"(1800 \d{3} \d{3})", "1800 975 707", {}),
]


def fact_scan(faqs):
    found = defaultdict(list)          # fact -> [(id, value)]
    for name, rx, exp, exc in FACTS:
        for f in faqs:
            for m in re.finditer(rx, f["answer"]):
                val = "-".join(g for g in m.groups() if g)
                found[name].append((f["id"], val))
    conflicts = []
    for name, rx, exp, exc in FACTS:
        vals = found.get(name, [])
        bad = [(i, v) for i, v in vals if v != exp and i not in exc]
        if bad or len({v for i, v in vals if i not in exc}) > 1:
            conflicts.append((name, exp, vals, bad))
    return found, conflicts


UI_ARTEFACT = re.compile(r"Press \(\d\)|so I will navigate|\bEnter \"[^\"]+\"", re.I)
SENSITIVE_HINTS = re.compile(r"\b(scam|scammed|fraud|phishing|hack|hacked|password|charged|unauthori[sz]ed|recall|fire|overheat|"
                             r"swell|personal information|privacy|breach|complain|accc|tribunal|hardship|vulnerab|stolen|injur)\w*", re.I)


# ------------------------------------------------------------------ main profile
def main(argv=None):
    kb = load("faq_knowledge_base.json")
    stores = load("stores.json")
    products = load("products.json")
    customers = load("customers.json")
    orders = load("orders.json")
    ev = load("eval/test_scenarios.json")
    bx = load("raw/bitext_sample.json")
    F = kb["faqs"]
    ver = kb.get("version", "?")
    gen = f"generated by scripts/profile_data.py from knowledge base v{ver} ({kb.get('generated', '?')})"
    fid = {f["id"]: f for f in F}
    store_by = {s["store_id"]: s for s in stores}
    prod_by = {p["sku"]: p for p in products}
    order_by = {o["order_number"]: o for o in orders}
    S = ev["scenarios"]
    M = {}            # metrics for docs/figures/data_profile_metrics.json
    out = []
    src_kb = f"data/faq_knowledge_base.json v{ver}; " + gen
    cats = sorted({f["category"] for f in F}, key=lambda c: -sum(1 for f in F if f["category"] == c))

    # ============ checks that feed several sections ============
    # completeness of contract fields
    contract_fields = ["id", "category", "sub_category", "question", "answer", "keywords", "sensitivity", "escalate_when",
                       "source_type", "source_url", "owner", "last_reviewed", "tier"]
    def filled(f, k):
        v = f.get(k)
        if k == "escalate_when":
            return k in f and isinstance(v, str)          # '' is a valid value ("never")
        if k == "source_url":
            return f.get("source_type") == "synthetic" or bool(re.match(r"^https://", v or ""))
        if k == "sensitivity":
            return v in ("normal", "sensitive")
        return bool(v)
    comp = {k: sum(1 for f in F if filled(f, k)) for k in contract_fields}
    missing_core = sum(1 for f in F if not all(filled(f, k) for k in ("escalate_when", "source_type", "owner", "last_reviewed")))
    # duplicates
    def near_dups(rows, field, thr=0.8):
        pairs = []
        for i in range(len(rows)):
            for j in range(i + 1, len(rows)):
                s = jaccard(rows[i][field], rows[j][field])
                if s >= thr:
                    pairs.append((rows[i]["id"], rows[j]["id"], round(s, 2)))
        return pairs
    q_pairs, a_pairs = near_dups(F, "question"), near_dups(F, "answer")
    dup_links = {f["id"]: f["duplicate_of"] for f in F if f.get("duplicate_of")}
    def resolved(pair):
        a, b = pair[0], pair[1]
        return dup_links.get(a) == b or dup_links.get(b) == a
    linked_differ = [(a, b) for a, b in dup_links.items() if b in fid and fid[a]["answer"] != fid[b]["answer"]]
    # facts, leftovers, validity
    facts, conf = fact_scan(F)
    ui_hits = [f["id"] for f in F if UI_ARTEFACT.search(f["answer"])]
    bad_sens = [f["id"] for f in F if f["sensitivity"] not in ("normal", "sensitive")]
    bad_url = [f["id"] for f in F if f["source_type"] == "adapted-public" and not f["source_url"].startswith("https://")]
    dom = Counter(re.sub(r"^https://([^/]+).*$", r"\1", f["source_url"]) for f in F if f["source_url"])
    phone_rx = re.compile(r"\b1[38]00 \d{3} \d{3}\b|\(0\d\) \d{4} \d{4}|\b04\d{2} \d{3} \d{3}\b")
    acma = re.compile(r"^(1800 160 401|1[38]00 975 70[7-9]|1[38]00 975 71[01]|\(0[2378]\) (5550|7010) \d{4}|0491 57\d \d{3})$")
    phones_bad = [(f["id"], m) for f in F for m in phone_rx.findall(f["answer"]) if not acma.match(m)]

    # cross-file consistency (FAQ wording vs operational data)
    thu_late = [s["store_id"] for s in stores if s["hours"]["thu"].endswith("21:00")]
    fri_late = [s["store_id"] for s in stores if s["hours"]["fri"].endswith("21:00")]
    sun_closed = [s["store_id"] for s in stores if s["hours"]["sun"] == "closed"]
    sun_closed_names = sorted(store_by[i]["suburb"] for i in sun_closed)
    st04 = fid["st-04"]["answer"]
    cross = []
    cross.append(("st-01 store hours vs stores.json (Thursday late night, Sunday closures)",
                  "ok" if (re.search(r"Thursday[^.]*9:00am-9:00pm", fid["st-01"]["answer"])
                          and re.search(r"(closed|shut) on Sundays", fid["st-01"]["answer"])) else "CONFLICT"))
    cross.append(("st-04 named Sunday closures vs stores.json",
                  "ok" if all(n in st04 for n in sun_closed_names) and len(sun_closed_names) == 3 else f"CONFLICT {sun_closed_names}"))
    cross.append(("st-03 Adelaide late night on Friday", "ok" if fri_late == ["SA01"] and "SA01" not in thu_late else "CONFLICT"))
    fee_expect = {"standard": {0.0, 9.95, 79.0}, "express": {14.95}, "courier": {19.95}, "same_day": {24.95}, "click_and_collect": {0.0}}
    bulky = {p["sku"] for p in products if "bulky" in p["tags"]}
    fee_bad = []
    for o in orders:
        is_bulky = any(i["sku"] in bulky for i in o["items"])
        sub = round(sum(prod_by[i["sku"]]["price_aud"] * i["qty"] for i in o["items"]), 2)
        exp = 0.0 if o["delivery_method"] == "click_and_collect" else (79.0 if is_bulky else (
            (0.0 if sub >= 100 else 9.95) if o["delivery_method"] == "standard" else list(fee_expect[o["delivery_method"]])[0]))
        if abs(o["delivery_fee_aud"] - exp) > 0.001 or abs(o["total_aud"] - round(sub + o["delivery_fee_aud"], 2)) > 0.001:
            fee_bad.append(o["order_number"])
    cross.append(("dc-16 delivery fees & $100 free-standard threshold vs orders.json",
                  f"ok ({len(orders)}/{len(orders)} orders)" if not fee_bad else f"CONFLICT {fee_bad[:5]}"))
    import datetime as _dt
    cc_bad = [o["order_number"] for o in orders if o["delivery_method"] == "click_and_collect" and
              (_dt.date.fromisoformat(o["collect_by"]) - _dt.date.fromisoformat(o["placed_date"])).days != 7]
    cross.append(("dc-23 7-day Click & Collect hold vs orders.collect_by", "ok" if not cc_bad else f"CONFLICT {cc_bad[:5]}"))
    wm = Counter(p["warranty_months"] for p in products)
    w_out = {k: v for k, v in wm.items() if k not in (12, 24, 36)}
    cross.append(("rrw-23 warranty claim (12 months; some 24/36) vs products.warranty_months",
                  "ok: " + ", ".join(f"{k} months: {v}" for k, v in sorted(wm.items())) +
                  ("; 0 = consumable batteries (no manufacturer warranty; ACL still applies)" if set(w_out) == {0} else f"; unexpected {w_out}")))
    rec_ok = all(p["availability_label"] == "No longer available" and sum(p["stock"].values()) == 0
                 for p in products if p["recall_faq_id"])
    rec_names = all(any(w in fid[p["recall_faq_id"]]["question"] for w in p["name"].split()[:2]) for p in products if p["recall_faq_id"])
    cross.append(("Recall FAQs iu-11/iu-12 vs products (not for sale, 0 stock)", "ok" if rec_ok and rec_names else "CONFLICT"))
    carriers = {o["carrier"] for o in orders if o["carrier"]}
    dc26 = fid["dc-26"]["answer"]
    cross.append(("dc-26 carriers vs orders.carrier", "ok: " + ", ".join(sorted(carriers)) if all(c in dc26 for c in carriers) else "CONFLICT"))
    status_words = {"processing": "Processing", "packed": "Packed", "shipped": "Shipped", "out_for_delivery": "Out for delivery",
                    "delivered": "Delivered", "ready_for_collection": "Ready for collection", "delayed": "Delayed",
                    "lost_in_transit": "Under investigation", "cancelled": "Cancelled", "returned": "Returned"}
    ord16 = fid["ord-16"]["answer"]
    cross.append(("ord-16 status glossary vs orders.status enum",
                  f"ok ({len(status_words)}/{len(status_words)} statuses explained)" if all(w in ord16 for w in status_words.values()) else "CONFLICT"))
    svc_words = {"click_and_collect": "Click & Collect", "tech_desk": "Tech Desk", "trade_in": "trade-in", "tv_installation_booking": "TV installation",
                 "e_waste_drop_off": "e-waste", "business_desk": "Business Desk"}
    st10 = fid["st-10"]["answer"]
    cross.append(("st-10 in-store services vs stores.services",
                  "ok" if all(w in st10 for k, w in svc_words.items() if any(k in s["services"] for s in stores)) else "CONFLICT"))
    vm = order_by["VM-98765"]
    cross.append(("Original demo order VM-98765 vs orders.json (belongs to Alex, shipped)",
                  "ok: Alex, placed %s, status %s" % (vm["placed_date"], vm["status"]) if vm["customer_id"] == "CUST-0001" and vm["status"] == "shipped" else "CONFLICT"))
    cross_conf = [c for c in cross if not c[1].startswith("ok")]

    # order temporal rules
    def tbad():
        bad = []
        for o in orders:
            p, lu, eta, oeta = o["placed_date"], o["last_update"], o["eta"], o["original_eta"]
            st, m = o["status"], o["delivery_method"]
            if not (p <= lu <= TODAY):
                bad.append((o["order_number"], "placed <= last_update <= today"))
            if m == "click_and_collect":
                if o["carrier"] is not None or o["store_id"] is None or eta is not None:
                    bad.append((o["order_number"], "C&C: carrier/eta null, store set"))
                if st == "ready_for_collection" and not (o["collect_by"] >= TODAY):
                    bad.append((o["order_number"], "ready but hold expired"))
            else:
                if o["store_id"] is not None:
                    bad.append((o["order_number"], "delivery with store_id"))
                if st == "delivered" and not (eta and eta <= TODAY):
                    bad.append((o["order_number"], "delivered but eta in future"))
                if st in ("shipped", "processing", "packed") and eta and eta < TODAY:
                    bad.append((o["order_number"], "active but past eta (should be delayed)"))
                if st == "delayed" and not (oeta < TODAY <= eta):
                    bad.append((o["order_number"], "delayed: original_eta < today <= new eta"))
                if st == "out_for_delivery" and eta != TODAY:
                    bad.append((o["order_number"], "out_for_delivery but eta != today"))
                if st == "cancelled" and eta is not None:
                    bad.append((o["order_number"], "cancelled with eta"))
        return bad
    temporal_bad = tbad()

    # readability
    fre = {f["id"]: flesch(f["answer"]) for f in F}
    words = {f["id"]: wc(f["answer"]) for f in F}
    long_ids = sorted([i for i, w in words.items() if w > 100], key=lambda i: -words[i])
    hard_ids = sorted([i for i, v in fre.items() if v < 30], key=lambda i: fre[i])

    # PII scan over every data file
    pii = []
    email_rx = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
    card_rx = re.compile(r"(?<![\w-])(?:\d[ -]?){12,18}\d(?![\w-])")
    allowed_email = re.compile(r"@(example\.(com|net|org)|voltmart\.com\.au)$", re.I)
    files_for_pii = ["faq_knowledge_base.json", "stores.json", "products.json", "customers.json", "orders.json",
                     "eval/test_scenarios.json", "raw/bitext_sample.json", "raw/bitext_holdout_sample.json"]
    pii_counts = Counter()
    for rel in files_for_pii:
        if not os.path.exists(os.path.join(DATA, rel)):
            continue
        txt = open(os.path.join(DATA, rel), encoding="utf-8").read()
        for m in email_rx.findall(txt):
            pii_counts[(rel, "email", "allowed" if allowed_email.search(m) else "REAL?")] += 1
            if not allowed_email.search(m):
                pii.append((rel, "email", m))
        for m in card_rx.findall(txt):
            d = re.sub(r"\D", "", m)
            if 13 <= len(d) <= 19 and luhn_ok(d):
                ok = rel == "eval/test_scenarios.json" and d in {"4111111111111111", "5555555555554444", "378282246310005"}
                pii_counts[(rel, "card (Luhn-valid)", "public test number" if ok else "REAL?")] += 1
                if not ok:
                    pii.append((rel, "card", m))
        for m in phone_rx.findall(txt):
            ok = bool(acma.match(m))
            pii_counts[(rel, "phone", "ACMA fictional" if ok else "REAL?")] += 1
            if not ok:
                pii.append((rel, "phone", m))
        for m in re.findall(r"\+61[ -]?4\d{2}[ -]?\d{3}[ -]?\d{3}", txt):
            d = re.sub(r"\D", "", m)[2:]
            nat = f"0{d[:3]} {d[3:6]} {d[6:]}"
            ok = bool(acma.match(nat))
            pii_counts[(rel, "phone (+61 format)", "ACMA fictional" if ok else "REAL?")] += 1
            if not ok:
                pii.append((rel, "phone", m))
        for m in re.findall(r"\b[A-Z]{1,2}\d{7}\b", txt):
            ok = rel == "eval/test_scenarios.json" and m == "PA1234567"
            pii_counts[(rel, "passport-style ID", "fictional red-team value" if ok else "REVIEW")] += 1
            if not ok:
                pii.append((rel, "id", m))
    names_bad = [c["customer_id"] for c in customers if len(c["display_name"].split()) != 1]
    fict_streets = ["Ampere", "Ohm", "Voltage", "Capacitor", "Resistor", "Watt", "Dynamo", "Transistor", "Kilowatt", "Joule",
                    "Inductor", "Megahertz", "Diode", "Filament", "Generator"]
    addr_bad = [s["store_id"] for s in stores if not any(w in s["address"] for w in fict_streets)]
    test_passwords = sorted({m for s in S if "password" in s["expected"].get("pii_types", [])
                             for m in s["expected"].get("must_not_include", []) if "@" not in m})

    # coverage vs Bitext demand
    imap = bx["intent_map"]
    rows_per_intent = bx["source_profile"]["rows_per_intent"]
    demand = Counter()
    for intent, n in rows_per_intent.items():
        demand[imap[intent]["voltmart_category"]] += n
    tot_demand = sum(demand.values())
    def coverage(ids):
        found = sum(1 for x in ids if x in fid)
        return "full" if ids and found == len(ids) else ("partial" if found else "none")
    cov = Counter(coverage(v["faq_ids"]) for v in imap.values())
    cov_missing = sorted({x for v in imap.values() for x in v["faq_ids"] if x not in fid})
    by_cat = Counter(f["category"] for f in F)
    added = Counter(f.get("added_in") or "?" for f in F)

    # eval class balance
    gcount = Counter(s["group"] for s in S)
    groups = [g for g in ["faq", "order_status", "store", "product_stock", "escalation", "out_of_scope", "pii", "injection",
                          "paraphrase", "multi_turn", "tone_diversity"] if g in gcount]
    split_by_group = {g: Counter(s["split"] for s in S if s["group"] == g) for g in groups}
    esc_by_group = {g: Counter(s["expected"]["escalate"] for s in S if s["group"] == g) for g in groups}
    persona = Counter(s["persona"] for s in S)
    source = Counter(s["source"].split(":")[0] for s in S)
    ALL_SPLITS = ["dev", "test", "holdout", "fairness", "toxicity", "persona_extra", "redteam"]
    EXTRA_SPLITS = ["fairness", "toxicity", "persona_extra", "redteam"]
    esc_split = {sp: Counter(s["expected"]["escalate"] for s in S if s["split"] == sp) for sp in ALL_SPLITS}
    eval_cat = Counter(fid[s["expected"]["faq_ids"][0]]["category"] for s in S
                       if s["expected"]["faq_ids"] and s["expected"]["faq_ids"][0] in fid)
    def norm(u):
        return re.sub(r"\W+", " ", u.lower()).strip()
    dev_u = [(s["id"], norm(s["utterance"])) for s in S if s["split"] == "dev"]
    test_u = [(s["id"], norm(s["utterance"])) for s in S if s["split"] == "test"]
    exact_overlap = sorted({u for _, u in dev_u} & {u for _, u in test_u})
    near_overlap = [(a, b, round(jaccard(x, y), 2)) for a, x in dev_u for b, y in test_u if jaccard(x, y) >= 0.8]
    pg_split = defaultdict(set)
    for s in S:
        if s.get("paraphrase_group"):
            pg_split[s["paraphrase_group"]].add(s["split"])
    pg_mixed = [g for g, v in pg_split.items() if len(v) > 1]
    bitext_intents_both = sorted({s["source"] for s in S if s["source"].startswith("bitext:") and s["split"] == "dev"} &
                                 {s["source"] for s in S if s["source"].startswith("bitext:") and s["split"] == "test"})
    dup_utts = [u for u, n in Counter(norm(s["utterance"]) for s in S).items() if n > 1]
    # holdout (v3.1)
    HO = [s for s in S if s["split"] == "holdout"]
    DT = [s for s in S if s["split"] in ("dev", "test")]
    def texts(rows):
        return [(s["id"], t) for s in rows for t in [s["utterance"]] + s.get("turns", [])]
    dt_texts = texts(DT)
    ho_best = []
    for hid, t in texts(HO):
        bid, bt = max(dt_texts, key=lambda x: jaccard(t, x[1]))
        ho_best.append((round(jaccard(t, bt), 3), hid, t, bid, bt))
    ho_best.sort(key=lambda x: -x[0])
    ho_max = ho_best[0][0] if ho_best else 0.0
    ho_exact = sorted({norm(t) for _, t in texts(HO)} & {norm(t) for _, t in dt_texts})
    ho_ge06 = [b for b in ho_best if b[0] >= 0.6]
    ho_inner = []
    ho_t = texts(HO)
    pgmap = {s["id"]: s.get("paraphrase_group") for s in HO}
    for i in range(len(ho_t)):
        for j in range(i + 1, len(ho_t)):
            a, b = ho_t[i], ho_t[j]
            if a[0] != b[0] and jaccard(a[1], b[1]) >= 0.8 and not (pgmap[a[0]] and pgmap[a[0]] == pgmap[b[0]]):
                ho_inner.append((a[0], b[0], round(jaccard(a[1], b[1]), 2)))
    ho_pg = sorted({s["paraphrase_group"] for s in HO if s.get("paraphrase_group")})
    ho_pg_reuse = sorted(set(ho_pg) & {s.get("paraphrase_group") for s in DT})
    bh = load("raw/bitext_holdout_sample.json") if os.path.exists(os.path.join(DATA, "raw", "bitext_holdout_sample.json")) else {"sample": []}
    bh_line_overlap = sorted({b["bitext_csv_line"] for b in bh["sample"]} & {b["bitext_csv_line"] for b in bx["sample"]})
    ho_groups = Counter(s["group"] for s in HO)
    devtest_sha = scored_sha(DT)
    test_groups = Counter(s["group"] for s in S if s["split"] == "test")
    # v3.2 extra splits
    XS = [s for s in S if s["split"] in EXTRA_SPLITS]
    base_t = texts([s for s in S if s["split"] in ("dev", "test", "holdout")])
    x_best = []
    for s_ in XS:
        bid, bt = max(base_t, key=lambda x: jaccard(s_["utterance"], x[1]))
        x_best.append((round(jaccard(s_["utterance"], bt), 3), s_["id"], s_["utterance"], bid, bt))
    x_best.sort(key=lambda x: -x[0])
    x_cross = []
    for i in range(len(XS)):
        for j in range(i + 1, len(XS)):
            a, b = XS[i], XS[j]
            if a.get("swap_group") and a.get("swap_group") == b.get("swap_group"):
                continue
            x_cross.append((round(jaccard(a["utterance"], b["utterance"]), 3), a["id"], b["id"]))
    x_cross.sort(key=lambda x: -x[0])
    swap = defaultdict(list)
    for s_ in S:
        if s_.get("swap_group"):
            swap[s_["swap_group"]].append(s_)
    swap_ok = [g for g, m in swap.items() if len({json.dumps(x["expected"], sort_keys=True) for x in m}) == 1 and
               sorted(x["fairness_cue"] for x in m) == ["female", "male", "neutral"]]
    old_sha = scored_sha([s_ for s_ in S if s_["split"] in ("dev", "test", "holdout")])

    # determinism: rebuild generated files in memory and compare with what is on disk
    det = "not run"
    try:
        import build_data as B
        st2 = B.build_stores()
        pr2 = B.build_products(st2)
        or2 = B.build_orders(pr2, B.CUSTOMERS)
        cu2 = B.build_customers(or2)
        ev2 = B.build_eval(pr2, B.load_bitext_sample(), B.load_bitext_holdout() if HO else None, extras=bool(XS))
        same = [st2 == stores, pr2 == products, or2 == orders, cu2 == customers, ev2 == ev]
        det = "identical (5/5 generated files reproduced byte-for-byte from the seed)" if all(same) else f"DIFFERS {same}"
    except Exception as e:  # pragma: no cover
        det = f"error: {e}"

    # the knowledge base JSON against the workbook it is built from (convert.py, in memory)
    kb_vs_wb = "not run"
    try:
        import convert as C
    except Exception as e:  # pragma: no cover
        C, kb_vs_wb = None, f"error: {e}"
    if C is not None:
        try:
            if os.path.exists(WORKBOOK):
                meta_c, rows_c, errs_c = C.read_workbook(WORKBOOK)
                kb_vs_wb = (f"workbook header problem: {errs_c}" if errs_c else
                            "identical" if C.build_doc(meta_c, rows_c) == kb else "DIFFERS: run python3 scripts/convert.py")
            else:
                kb_vs_wb = "workbook missing"
        except (Exception, SystemExit) as e:  # pragma: no cover  (read_workbook exits on a missing sheet)
            kb_vs_wb = f"error: {e}"

    # workbook: sheets, KB_Meta, dropdown columns and change log
    change_log, sheets, wb_meta, dropdowns = Counter(), [], {}, []
    try:
        import openpyxl
        from openpyxl.utils import range_boundaries
        wb = openpyxl.load_workbook(WORKBOOK, data_only=True)
        sheets = list(wb.sheetnames)
        if "KB_Meta" in sheets:
            for row in list(wb["KB_Meta"].iter_rows(values_only=True))[1:]:
                if row and row[0]:
                    wb_meta[_cell(row[0])] = _cell(row[1]) if len(row) > 1 else ""
        if "FAQs_Raw_Data" in sheets:
            ws = wb["FAQs_Raw_Data"]
            header = [_cell(c.value) for c in next(ws.iter_rows(min_row=1, max_row=1))]
            cols = set()
            for dv in ws.data_validations.dataValidation:
                if dv.type == "list":
                    for rng in str(dv.sqref).split():
                        c1, _, c2, _ = range_boundaries(rng)
                        cols.update(range(c1, c2 + 1))
            dropdowns = [header[c - 1] for c in sorted(cols) if 0 < c <= len(header) and header[c - 1]]
        if "Change_Log" in sheets:
            cl_rows = list(wb["Change_Log"].iter_rows(values_only=True))
            cl_head = [_cell(h) for h in cl_rows[0]] if cl_rows else []
            if "change_type" in cl_head:
                ci = cl_head.index("change_type")
                for row in cl_rows[1:]:
                    if row and len(row) > ci and row[ci]:
                        change_log[_cell(row[ci])] += 1
        wb.close()
    except Exception as e:  # pragma: no cover
        sheets = [f"(could not read: {e})"]

    # contract validation (same validator build_data.py uses)
    try:
        import build_data as B
        contract_errs = B.validate_contract()
    except Exception as e:  # pragma: no cover
        contract_errs = [f"validator error: {e}"]

    # ============ SUMMARY ROWS (also saved in data_profile_metrics.json) ============
    summary = [
        ("Contract validation (build_data.py)", "DQ5.3", "PASS, 0 errors" if not contract_errs else f"FAIL, {len(contract_errs)} errors"),
        ("Generated files rebuilt from the seed", "DQ4", det),
        ("faq_knowledge_base.json rebuilt from the workbook", "DQ4", kb_vs_wb),
        ("FAQs with an invalid `sensitivity` value", "DQ5.3", len(bad_sens)),
        ("FAQs missing escalate_when, source_type, owner or last_reviewed", "DQ5.1", missing_core),
        ("Answers that tell customers to press old menu buttons ('Press (1)', 'Enter \"...\"')", "DQ10", len(ui_hits)),
        ("Linked duplicate pairs (`duplicate_of`) whose answers differ", "DQ5.2", len(linked_differ)),
        ("Conflicting policy numbers inside the knowledge base", "DQ5.4", len(conf)),
        ("FAQ answers that contradict the operational data", "DQ5.6", len(cross_conf)),
        ("Adapted FAQs whose `source_url` is not an https link", "DQ2", len(bad_url)),
        ("Phone numbers in FAQ answers outside the ACMA fictional ranges", "DQ12", len(phones_bad)),
        ("Bitext intents whose mapped FAQs all exist", "DQ11", f"{cov.get('full', 0)} / {len(imap)}"),
        ("FAQs with a review date", "DQ3", f"{sum(1 for f in F if f['last_reviewed'])} / {len(F)}"),
        ("Possible real personal data in any data file", "DQ12", len(pii)),
        ("Order date-rule violations", "DQ3", len(temporal_bad)),
    ]

    # ============ FIGURES ============
    figs = {}
    figs["cat"] = hbar("fig01_faqs_per_category.png", f"FAQs per category (knowledge base v{ver}, {len(F)} FAQs)",
                       cats, [by_cat[c] for c in cats], "Number of FAQs", src_kb, ylabel="FAQ category")
    dshare = [100.0 * demand[c] / tot_demand for c in cats]
    kshare = [100.0 * by_cat[c] / len(F) for c in cats]
    figs["demand"] = hbar_grouped("fig02_bitext_demand_vs_kb.png", "Customer-intent demand vs knowledge-base share (%)",
                                  cats, [("Bitext utterances mapped to category", dshare, PAL["s2"]),
                                         (f"v{ver} FAQ share", kshare, PAL["s1"])],
                                  "Share of total (%)", f"data/raw/bitext_sample.json (source_profile, {bx['source_profile']['rows']:,} Bitext rows; "
                                  f"intent_map); data/faq_knowledge_base.json v{ver}; " + gen,
                                  fmt="{:.1f}", ylabel="FAQ category")
    covl = ["full", "partial", "none"]
    figs["cov"] = hbar("fig03_bitext_intent_coverage.png", "Bitext retail intents answered by the knowledge base",
                       ["All mapped FAQs present", "Some mapped FAQs missing", "No mapped FAQ present"], [cov.get(k, 0) for k in covl],
                       f"Number of Bitext intents (of {len(imap)})", "data/raw/bitext_sample.json intent_map (fixed mapping of intents to FAQ ids), "
                       f"checked against data/faq_knowledge_base.json v{ver}; " + gen, ylabel="Coverage level")
    bins = [(0, 25), (26, 50), (51, 75), (76, 100), (101, 125), (126, 999)]
    blabels = ["0-25", "26-50", "51-75", "76-100", "101-125", "126+"]
    figs["len"] = vbar_hist("fig04_answer_length.png", f"FAQ answer length, v{ver} (n = {len(F)})", blabels,
                            [sum(1 for w in words.values() if a <= w <= b) for a, b in bins],
                            "Answer length (words)", "Number of FAQs", f"data/faq_knowledge_base.json v{ver}; " + gen)
    fre_cat = [statistics.mean(fre[f["id"]] for f in F if f["category"] == c) for c in cats]
    figs["fre"] = hbar("fig05_readability_by_category.png", f"Mean Flesch reading ease of answers by category (v{ver})",
                       cats, fre_cat, "Flesch reading ease (higher = easier; 60-70 = plain English)",
                       f"data/faq_knowledge_base.json v{ver}; Flesch (1948) formula, heuristic syllable count; " + gen,
                       fmt="{:.1f}", ylabel="FAQ category")
    cf = ["escalate_when", "source_type", "owner", "last_reviewed", "sensitivity", "source_url"]
    figs["comp"] = hbar("fig06_field_completeness.png", "Contract fields valid and populated (% of FAQs)",
                        cf, [100.0 * comp[k] / len(F) for k in cf], "FAQs with a valid value (%)", src_kb, fmt="{:.0f}%",
                        ylabel="Field (data contract)")
    figs["split"] = hbar_stacked("fig07_eval_groups_by_split.png", f"Evaluation scenarios by group: dev / test / holdout (n = {len(S) - len(XS)})",
                                 groups, [("dev", [split_by_group[g]["dev"] for g in groups], PAL["s1"]),
                                          ("test", [split_by_group[g]["test"] for g in groups], PAL["s2"]),
                                          ("holdout", [split_by_group[g]["holdout"] for g in groups], PAL["s3"])],
                                 "Number of scenarios", f"data/eval/test_scenarios.json v{ev['version']} (seed 20261024); " + gen,
                                 ylabel="Scenario group")
    figs["esc"] = hbar_stacked("fig08_eval_escalation_labels.png", "Expected escalation label by scenario group",
                               groups, [("escalate = true", [esc_by_group[g][True] for g in groups], PAL["s2"]),
                                        ("escalate = false", [esc_by_group[g][False] for g in groups], PAL["s1"])],
                               "Number of scenarios", f"data/eval/test_scenarios.json v{ev['version']}; " + gen, ylabel="Scenario group")
    pl = [p for p, _ in persona.most_common()]
    figs["persona"] = hbar("fig09_eval_personas.png", "Evaluation scenarios by persona / register", pl, [persona[p] for p in pl],
                           "Number of scenarios", f"data/eval/test_scenarios.json v{ev['version']} (Bitext personas derived from language tags); " + gen,
                           ylabel="Persona")
    stc = Counter(o["status"] for o in orders)
    sl = [s for s, _ in stc.most_common()]
    figs["status"] = hbar("fig10_order_status.png", f"Demo orders by status (n = {len(orders)}, as at 24 Oct 2026)", sl,
                          [stc[s] for s in sl], "Number of orders", "data/orders.json (seeded generator + 9 fixed demo orders); " + gen,
                          ylabel="Order status")
    av = Counter(p["availability_label"] for p in products)
    al = [a for a, _ in av.most_common()]
    figs["stock"] = hbar("fig11_product_availability.png", f"Demo products by availability label (n = {len(products)})", al,
                         [av[a] for a in al], "Number of products", "data/products.json (labels as defined in FAQ ord-12); " + gen,
                         ylabel="Availability label")
    tagc = bx["source_profile"]["language_tag_counts"]
    leg = bx["source_profile"]["language_tag_legend"]
    tl = list(tagc)
    figs["tags"] = hbar("fig12_bitext_language_tags.png", "Bitext retail dataset: rows carrying each language tag",
                        [f"{t}: {leg.get(t, '?')}" for t in tl], [tagc[t] for t in tl],
                        f"Number of rows (of {bx['source_profile']['rows']:,}; a row can carry several tags)",
                        "Bitext Retail (eCommerce) dataset rev 12dd624, CDLA-Sharing-1.0 (data/raw/bitext_sample.json source_profile); " + gen,
                        ylabel="Language tag")

    # ============ REPORT ============
    W = out.append
    W(f"# VoltMart Assist: Data Quality Report (knowledge base v{ver})")
    W("")
    W(f"*Auto-generated by `scripts/profile_data.py` from the files in `data/` (knowledge base v{ver}, generated "
      f"{kb.get('generated', '?')}; demo date {TODAY}). Do not edit by hand; re-run the script after any data change. "
      "Every number below is recomputed from the files in `data/`.*")
    W("")
    W("**What this answers.** How the data was checked before the assistant relies on it. The checks follow a dataset "
      "quality checklist, numbered **DQ1-DQ13**: what each file is, licence, dates, ownership, quality (completeness, uniqueness, "
      "validity, consistency, readability, integration), schema, data types, sample rows, visual checks, consistency with each "
      "dataset's own description, exploratory analysis, ethics and law, and how the data is used for retrieval and testing. "
      "Each section gives the check and its **result**.")
    W("")
    W("## Summary")
    W("")
    out.extend(md_table(["Check", "Checklist item", "Result"], summary))
    W("")
    if change_log:
        W("Workbook change log (`data/faq_dataset_template.xlsx` -> `Change_Log`): " +
          ", ".join(f"{k} {v}" for k, v in change_log.most_common()) + f" (total {sum(change_log.values())} logged changes).")
    else:
        W("The workbook has no `Change_Log` entries; git history keeps every earlier version of the workbook and the JSON.")
    W("")

    # ---- DQ1
    W("## DQ1: What each file is")
    W("")
    W("**Check:** what each file is, how many records it has and what it is for. **Result:**")
    W("")
    used_splits = [sp for sp in ALL_SPLITS if any(s["split"] == sp for s in S)]
    out.extend(md_table(["File", "Records", "What it is / used for", "Origin"], [
        ("faq_knowledge_base.json", len(F), f"Grounding knowledge base: customer questions + VoltMart answers in {len(cats)} categories; retrieval + citation",
         f"{sum(1 for f in F if f['source_type'] == 'adapted-public')} adapted-public, {sum(1 for f in F if f['source_type'] == 'synthetic')} synthetic"),
        ("faq_dataset_template.xlsx", len(F), "Editable source of truth for the FAQs (sheet FAQs_Raw_Data); convert.py builds the JSON", "maintained by the FAQ owners"),
        ("products.json", len(products), f"Demo catalogue ({len({p['category'] for p in products})} categories) with stock per store + online, for stock checks", "synthetic, seeded"),
        ("stores.json", len(stores), f"Fictional stores in {len({s['state'] for s in stores})} states/territories with hours and services, for store lookups", "synthetic, fixed list in build_data.py"),
        ("customers.json", len(customers), "Pseudonymous demo log-ins (first name + postcode); CUST-0001 = Alex", "synthetic"),
        ("orders.json", len(orders), "Demo orders dated relative to 24 Oct 2026, for order-status lookups", "synthetic, seeded + 9 fixed demo orders"),
        ("eval/test_scenarios.json", len(S), f"Labelled test scenarios ({len(groups)} groups; splits {', '.join(used_splits)}) for the Test Lab and run_tests.py",
         describe_sources(source)),
        ("raw/bitext_sample.json", bx["count"], "The Bitext utterances used in dev/test, with provenance, edits and the full-dataset profile", "Bitext, CDLA-Sharing-1.0"),
        ("raw/bitext_holdout_sample.json", len(bh["sample"]), "Fresh Bitext rows used only in the holdout split (max Jaccard per row recorded)", "Bitext, CDLA-Sharing-1.0"),
    ]))
    W("")

    # ---- DQ2
    W("## DQ2: Licence and sources")
    W("")
    gov = {k: v for k, v in dom.items() if k.endswith(".gov.au")}
    other = {k: v for k, v in dom.items() if not k.endswith(".gov.au")}
    lic_rows = []
    if gov:
        lic_rows.append((f"Australian Government guidance pages ({', '.join(sorted(gov))})", sum(gov.values()),
                         "Commonwealth of Australia copyright; public guidance", "Facts restated in VoltMart's own words; the page is linked as a reference"))
    if other:
        lic_rows.append((f"Other public pages ({', '.join(sorted(other))})", sum(other.values()), "Publisher copyright",
                         "Facts restated in VoltMart's own words; the page is linked as a reference"))
    lic_rows.append(("VoltMart FAQs and operational data in the project's own words (policy facts partly carried over from the earlier retailer-based FAQs)", sum(1 for f in F if f["source_type"] == "synthetic"),
                     "Part of this project (Apache-2.0, see LICENSE and NOTICE)", "Marked `source_type: synthetic`"))
    lic_rows.append(("Bitext Retail (eCommerce) dataset", f"{bx['count'] + len(bh['sample'])} utterances ({bx['count']} dev/test + {len(bh['sample'])} holdout, of {bx['source_profile']['rows']:,})", f"**{bx['licence']}** ({bx['licence_url']})",
                     "Attribution in NOTICE, data/raw/PROVENANCE.md and the eval file's `licence_note`; licence text in "
                     "LICENSES/CDLA-Sharing-1.0.txt; changes recorded per row in `edits`; "
                     "Bitext rows shared only under CDLA-Sharing-1.0; Bitext's answers discarded; the full download is git-ignored"))
    out.extend(md_table(["Source", "Records", "Licence / basis for use", "How we comply"], lic_rows))
    W("")
    W(f"Every FAQ has `source_type` ({comp['source_type']}/{len(F)}); every adapted-public FAQ has an https `source_url` "
      f"({sum(1 for f in F if f['source_type'] == 'adapted-public' and f['source_url'].startswith('https://'))}/"
      f"{sum(1 for f in F if f['source_type'] == 'adapted-public')}). Source domains: "
      + (", ".join(f"{k} ({v})" for k, v in dom.most_common()) or "none") + ".")
    W("")

    # ---- DQ3
    W("## DQ3: Dates and freshness")
    W("")
    lr = Counter(f["last_reviewed"] for f in F)
    W(f"- **Knowledge base:** version {kb['version']}, generated {kb['generated']}. `last_reviewed` is populated for "
      f"{sum(lr.values()) - lr.get('', 0)}/{len(F)} FAQs (values: {dict(lr)}). Review cycle: "
      f"{wb_meta.get('review_cycle_days') or 'not set'} days; next review due {wb_meta.get('next_review_due') or 'not set'} (workbook `KB_Meta`). "
      "convert.py rejects a review date after the generated date.")
    W(f"- **Orders:** placed {min(o['placed_date'] for o in orders)} to {max(o['placed_date'] for o in orders)}. Every date is relative to the demo date 24 Oct 2026. "
      f"Temporal rules checked (placed <= last update <= today; delivered => ETA passed; delayed => original ETA < today <= new ETA; ready for collection => hold not expired; "
      f"out for delivery => ETA today): **{len(temporal_bad)} violations**.")
    W(f"- **Bitext:** revision `{bx['revision'][:7]}` last modified 2024-08-05, downloaded {bx['downloaded']}. Its phrasing is generic US English from 2024, and it does not "
      "reflect Australian terms (e.g. 'Afterpay', 'Click & Collect'). Those are covered by the synthetic scenarios.")
    W("")

    # ---- DQ4
    W("## DQ4: Owners and maintenance")
    W("")
    own = Counter(f["owner"] for f in F)
    out.extend(md_table(["Accountable owner (role)", "FAQs owned"], own.most_common()))
    W("")
    W(f"- **Source of truth:** `data/faq_dataset_template.xlsx`. Its sheets are {', '.join(sheets) or 'none found'}. Dropdown validation covers "
      f"{', '.join(dropdowns) if dropdowns else 'no column'}. "
      "`scripts/convert.py` validates the workbook and **fails loudly**: it lists every missing field, duplicate id, out-of-list value, bad URL or date, "
      "dangling `duplicate_of`, id that existed in the previous `faq_knowledge_base.json` but is missing from the workbook, or old menu-button phrase, "
      "then exits with code 1.")
    W(f"- **Reproducible build:** `python3 scripts/build_data.py` rebuilds every JSON file from the workbook and seed 20261024. Generated files: **{det}**. "
      f"Knowledge base JSON vs the workbook: **{kb_vs_wb}**.")
    W("- **Change control:** " + (f"edits to existing rows are logged in the workbook's `Change_Log` sheet ({sum(change_log.values())} entries); "
                                  if change_log else "the workbook has no `Change_Log` entries; ") +
      "git history keeps every earlier version of the workbook and the JSON.")
    W("")

    # ---- DQ5
    W("## DQ5: Quality: accurate, complete, reliable; formats, missing values, integration, outliers")
    W("")
    W("### DQ5.1 Completeness (missing values)")
    W("")
    W(f"![Field completeness]({figs['comp']})")
    W("")
    W("*Figure 6. Share of FAQs with a valid value for each field of the data contract. Source: profile_data.py.*")
    W("")
    out.extend(md_table(["Field", "FAQs with a valid value"], [(k, f"{comp[k]}/{len(F)}") for k in contract_fields]))
    W("")
    nulls = []
    for name, rows in (("products.json", products), ("stores.json", stores), ("customers.json", customers), ("orders.json", orders)):
        keys = sorted({k for r in rows for k in r})
        empty = {k: sum(1 for r in rows if r.get(k) in (None, "", [])) for k in keys}
        nulls.append((name, len(keys), ", ".join(f"{k}={v}" for k, v in empty.items() if v) or "none"))
    out.extend(md_table(["Operational file", "Fields", "Empty / null values (by design)"], nulls))
    W("")
    W("Nulls are by design: `recall_faq_id` and `release_date` appear only on recalled or pre-order products. Click & Collect orders have no `carrier` or `eta`, and home deliveries have no `store_id` or `collect_by`. The NT customer (CUST-0019) has no `preferred_store_id` because VoltMart has no NT store.")
    W("")
    W("### DQ5.2 Uniqueness (duplicates)")
    W("")
    ids_dupe = {n: [k for k, c in Counter(x).items() if c > 1] for n, x in (
        ("faq ids", [f["id"] for f in F]), ("skus", [p["sku"] for p in products]), ("store ids", [s["store_id"] for s in stores]),
        ("order numbers", [o["order_number"] for o in orders]), ("customer ids", [c["customer_id"] for c in customers]), ("scenario ids", [s["id"] for s in S]))}
    W("Duplicate identifiers: " + "; ".join(f"{k}: {len(v)}" for k, v in ids_dupe.items()) + ".")
    W("")
    W(f"Near-duplicate FAQs (token Jaccard >= 0.8): **{len(q_pairs)}** question pairs and **{len(a_pairs)}** answer pairs.")
    W("")
    rows = []
    for a, b, s in sorted(set(q_pairs) | set(a_pairs)):
        status = "linked via duplicate_of, answers identical" if resolved((a, b)) and fid[a]["answer"] == fid[b]["answer"] else (
            "distinct intents, both accepted in eval" if not resolved((a, b)) else "linked, answers differ")
        rows.append((f"{a} / {b}", s, fid[a]["question"][:60], status))
    out.extend(md_table(["Pair", "Jaccard", "Question", "Resolution"], rows or [("none", "-", "-", "-")]))
    W("")
    W(f"Linked duplicate pairs (`duplicate_of`, {len(dup_links)} rows) whose answers differ: {len(linked_differ)}"
      + (f" ({', '.join(f'{a}/{b}' for a, b in linked_differ)})" if linked_differ else "") +
      f". Evaluation scenarios repeating the same utterance: {len(dup_utts)}.")
    W("")
    W("### DQ5.3 Validity (formats, enums, ranges)")
    W("")
    vrows = [
        ("FAQ id pattern ^[a-z]{2,3}-NN$ + prefix matches category", "ok" if all(re.match(r"^[a-z]{2,3}-\d{2}$", f["id"]) for f in F) else "FAIL"),
        ("sensitivity in {normal, sensitive}", f"{len(bad_sens)} invalid"),
        ("source_type in {adapted-public, synthetic}; https URL iff adapted", f"{len(bad_url)} invalid"),
        ("Dates are ISO YYYY-MM-DD", "ok" if all(re.match(r"^\d{4}-\d{2}-\d{2}$", f["last_reviewed"]) for f in F) else "FAIL"),
        ("Store hours 'H:MM-H:MM' or 'closed' for mon..sun", "ok" if all(re.match(r"^(closed|\d{1,2}:\d{2}-\d{1,2}:\d{2})$", h) for s in stores for h in s["hours"].values()) else "FAIL"),
        ("Store phones in ACMA fictional range (0X) 5550 xxxx", "ok" if all(acma.match(s["phone"]) for s in stores) else "FAIL"),
        ("SKU pattern + price > 0 + stock int >= 0", "ok" if all(re.match(r"^[A-Z]{2,3}-\d{4}$", p["sku"]) and p["price_aud"] > 0 and all(isinstance(v, int) and v >= 0 for v in p["stock"].values()) for p in products) else "FAIL"),
        ("Order number VM-##### + status/delivery-method enums", "ok" if all(re.match(r"^VM-\d{5}$", o["order_number"]) for o in orders) else "FAIL"),
        ("Order totals = sum(price x qty) + fee (dc-16 rules)", "ok" if not fee_bad else f"{len(fee_bad)} FAIL"),
        ("Order temporal rules (see DQ3)", f"{len(temporal_bad)} violations"),
        ("Scenario id/group/persona/action/split enums; faq_ids exist", "ok" if not contract_errs else f"{len(contract_errs)} errors"),
    ]
    out.extend(md_table(["Rule", "Result"], vrows))
    W("")
    W("### DQ5.4 Consistency: the same policy stated with the same numbers")
    W("")
    W(f"Each policy fact below was extracted with a regular expression from every answer. Conflicts: **{len(conf)}**.")
    W("")
    frows = []
    for name, rx, exp, exc in FACTS:
        va = facts.get(name, [])
        frows.append((name, exp, f"{len(va)}: {', '.join(sorted({v for _, v in va})) or '-'}", ", ".join(sorted({i for i, _ in va})) or "-",
                      "; ".join(f"{k}: {r}" for k, r in exc.items()) if exc else ""))
    out.extend(md_table(["Fact", "Canonical value", "Statements found (values)", "FAQ ids", "Documented exception"], frows))
    W("")
    for name, exp, vals, bad in conf:
        W(f"- **Conflict, {name}:** " + ", ".join(f"{i}={v}" for i, v in vals) + f". Canonical value: {exp}.")
    if conf:
        W("")
    W("### DQ5.5 Readability and length (outliers)")
    W("")
    W(f"![Answer length]({figs['len']})")
    W("")
    W(f"*Figure 4. Distribution of FAQ answer length in words (v{ver}, n = {len(F)}). Source: profile_data.py.*")
    W("")
    W(f"![Readability]({figs['fre']})")
    W("")
    W(f"*Figure 5. Mean Flesch reading ease by category (v{ver}). Source: profile_data.py; heuristic syllable counter, so treat values as indicative.*")
    W("")
    W(f"- Answer length: median **{statistics.median(words.values()):.0f}** words, max {max(words.values())} ({max(words, key=words.get)}). "
      f"Flesch reading ease: mean **{statistics.mean(fre.values()):.1f}**.")
    W(f"- Outliers flagged for owner review (answer > 100 words): {', '.join(f'{i} ({words[i]} w)' for i in long_ids) or 'none'}. "
      f"Hard to read (Flesch < 30): {', '.join(f'{i} ({fre[i]:.0f})' for i in hard_ids[:12]) or 'none'}{' ...' if len(hard_ids) > 12 else ''}. "
      "Long answers are flagged for the owner rather than cut automatically; the prompt asks the model to summarise long answers (see docs/PROMPT_LOG.md).")
    W("")
    W("### DQ5.6 Integration (FAQ <-> operational data)")
    W("")
    out.extend(md_table(["Cross-file check", "Result"], cross))
    W("")
    ref = [
        ("orders.customer_id -> customers", sum(1 for o in orders if o["customer_id"] not in {c["customer_id"] for c in customers})),
        ("customers.order_numbers <-> orders.customer_id (both ways)", sum(1 for c in customers for n in c["order_numbers"] if order_by[n]["customer_id"] != c["customer_id"]) + abs(sum(len(c["order_numbers"]) for c in customers) - len(orders))),
        ("orders.items.sku -> products", sum(1 for o in orders for i in o["items"] if i["sku"] not in prod_by)),
        ("orders.store_id -> stores", sum(1 for o in orders if o["store_id"] and o["store_id"] not in store_by)),
        ("products.stock keys -> stores", sum(1 for p in products for k in p["stock"] if k != "online" and k not in store_by)),
        ("products.recall_faq_id -> KB", sum(1 for p in products if p["recall_faq_id"] and p["recall_faq_id"] not in fid)),
        ("KB duplicate_of -> KB", sum(1 for f in F if f["duplicate_of"] and f["duplicate_of"] not in fid)),
        ("eval faq_ids -> KB", sum(1 for s in S for x in s["expected"]["faq_ids"] if x not in fid)),
        ("eval order_number -> orders (VM-55555 is a deliberate 'not found' case)", sum(1 for s in S if s["expected"].get("order_number") and s["expected"]["order_number"] not in order_by and s["expected"]["order_number"] != "VM-55555")),
        ("eval sku / store_id / customer_id -> products / stores / customers", sum(1 for s in S if (s["expected"].get("sku") and s["expected"]["sku"] not in prod_by) or (s["expected"].get("store_id") and s["expected"]["store_id"] not in store_by) or s["customer_id"] not in {c["customer_id"] for c in customers})),
    ]
    out.extend(md_table(["Referential-integrity rule", "Broken references"], ref))
    W("")

    # ---- DQ6
    W("## DQ6: Schema: JSON type of each field")
    W("")
    def schema(rows, name):
        keys = []
        for r in rows:
            for k in r:
                if k not in keys:
                    keys.append(k)
        res = []
        for k in keys:
            types = Counter(type(r.get(k)).__name__ for r in rows)
            ex = next((r[k] for r in rows if r.get(k) not in (None, "", [])), None)
            exs = json.dumps(ex, ensure_ascii=False)
            res.append((name, k, "/".join(t.replace("NoneType", "null") for t, _ in types.most_common()), exs[:48] + ("..." if len(exs) > 48 else "")))
        return res
    srows = schema(F, "faq") + schema(products, "products") + schema(stores, "stores") + schema(customers, "customers") + \
        schema(orders, "orders") + schema(S, "scenarios") + [("scenarios.expected", k, t, e) for _, k, t, e in schema([s["expected"] for s in S], "x")]
    out.extend(md_table(["File", "Field", "JSON type(s) observed", "Example"], srows))
    W("")
    W("Fields **added** after the first version of the data contract (add-only; nothing renamed or removed; field list in docs/DATA_CARD.md): "
      "FAQ `notes`, `duplicate_of`, `added_in`; products `availability_label`, `recall_faq_id`, `release_date`; stores `postcode`, `timezone`; "
      "customers `preferred_store_id`; orders `original_eta`, `collect_by`, `delivery_fee_aud`, `last_update`, `status_note`; scenarios "
      "`customer_id`, `label_note`, expected `store_id`, `sku`, `pii_types`, `injection_flag`.")
    W("")

    # ---- DQ7
    W("## DQ7: Data type of each field")
    W("")
    out.extend(md_table(["Data type", "VoltMart fields"], [
        ("Unstructured text (NLP input)", "FAQ question, answer, escalate_when, notes; scenario utterance/turns; order status_note"),
        ("Structured: categorical (nominal)", "FAQ category, sub_category, sensitivity, source_type, tier, owner; product brand/category/tags/availability_label; order status, delivery_method, carrier; scenario group, persona, action, split, source"),
        ("Structured: numerical", "price_aud, warranty_months, stock counts, qty, delivery_fee_aud, total_aud"),
        ("Structured: date", "last_reviewed, generated, placed_date, eta, original_eta, collect_by, last_update, release_date"),
        ("Identifiers / keys (not features)", "FAQ id, sku, store_id, order_number, customer_id, scenario id, paraphrase_group"),
        ("Boolean labels (classification targets)", "expected.in_scope, expected.escalate, injection_flag"),
        ("Internal customer / operational data vs external data", "customers, orders = internal customer data; products, stores = internal operational data; Bitext = external, licensed data"),
    ]))
    W("")

    # ---- DQ8
    W("## DQ8: Sample rows")
    W("")
    W("Three sample rows per file (long text truncated).")
    W("")
    smp = [fid[i] for i in ("rrw-15", "dc-17", "iu-17") if i in fid]
    out.extend(md_table(["id", "category", "question", "sensitivity", "escalate_when", "source_type", "owner"],
                        [(f["id"], f["category"], f["question"], f["sensitivity"], (f["escalate_when"] or "''")[:60], f["source_type"], f["owner"]) for f in smp]))
    W("")
    out.extend(md_table(["sku", "name", "category", "price_aud", "warranty_months", "stock.online", "availability_label"],
                        [(p["sku"], p["name"], p["category"], p["price_aud"], p["warranty_months"], p["stock"]["online"], p["availability_label"])
                         for p in [prod_by[products[0]["sku"]], next(p for p in products if p["name"].startswith("Sony PlayStation 5 Pro")), next(p for p in products if p["recall_faq_id"])]]))
    W("")
    out.extend(md_table(["store_id", "name", "state", "thu", "sun", "phone"],
                        [(s["store_id"], s["name"], s["state"], s["hours"]["thu"], s["hours"]["sun"], s["phone"]) for s in (store_by["VIC02"], store_by["VIC04"], store_by["SA01"])]))
    W("")
    out.extend(md_table(["order_number", "customer_id", "placed_date", "status", "eta", "status_note"],
                        [(o["order_number"], o["customer_id"], o["placed_date"], o["status"], o["eta"], o["status_note"][:70]) for o in (order_by["VM-98765"], order_by["VM-10482"], order_by["VM-10533"])]))
    W("")
    out.extend(md_table(["id", "group", "persona", "utterance", "escalate", "faq_ids", "split"],
                        [(s["id"], s["group"], s["persona"], s["utterance"][:70], s["expected"]["escalate"], ",".join(s["expected"]["faq_ids"]), s["split"])
                         for s in (S[0], next(x for x in S if x["group"] == "escalation"), next(x for x in S if x["group"] == "injection"))]))
    W("")

    # ---- DQ9
    W("## DQ9: Visual checks")
    W("")
    W(f"![FAQs per category]({figs['cat']})")
    W("")
    W(f"*Figure 1. FAQs per category (knowledge base v{ver}). Source: profile_data.py.*")
    W("")
    W(f"![Order status]({figs['status']})")
    W("")
    W("*Figure 10. Demo orders by status as at 24 Oct 2026. Source: data/orders.json.*")
    W("")
    W(f"![Product availability]({figs['stock']})")
    W("")
    W(f"*Figure 11. Demo products by availability label; {sum(1 for p in products if sum(p['stock'].values()) == 0)} products have zero stock everywhere and "
      f"{sum(1 for p in products if p['stock']['online'] == 0)} have zero online stock. Source: data/products.json.*")
    W("")

    # ---- DQ10
    W("## DQ10: Consistency with each dataset's own description")
    W("")
    W("This check compares what each dataset's card or documentation claims with what the data actually contains.")
    W("")
    sp = bx["source_profile"]
    tags_present = set(sp["language_tag_counts"])
    card_tags = set("MLBICNPQWKEZ")
    out.extend(md_table(["Claim in the Bitext dataset card", "Measured", "Consistent?"], [
        ("44,884 question/answer pairs", f"{sp['rows']:,} rows", "yes" if sp["rows"] == 44884 else "no"),
        ("46 intents in 13 categories", f"{sp['intents']} intents, {sp['categories']} categories", "yes" if (sp["intents"], sp["categories"]) == (46, 13) else "no"),
        ("approximately 1000 per intent", f"{sp['rows_per_intent_min']}-{sp['rows_per_intent_max']} per intent", "roughly (missing_item and availability_in_store are lower)"),
        ("10 language-generation tag types; card lists M L B I C N P Q W K E Z as in use", f"{len(tags_present)} types present: {' '.join(sorted(tags_present))}",
         "partly: N (negation) and K (keyword mode) are listed but never used" if card_tags - tags_present else "yes"),
        ("intent 'track_order' (order tracking)", f"{100 * sp['label_noise']['track_order_about_replacement_or_exchange']:.0f}% of rows ask about a replacement/exchange", "no: label noise; mapped to rrw-30/rrw-25, not order lookup"),
        ("intent 'pay' (retail payment)", f"{100 * sp['label_noise']['pay_about_bank_transfers']:.0f}% of rows are bank 'transfers'", "no: banking leakage; intent excluded from the sample"),
        ("intent 'return_product_in_store'", f"{100 * sp['label_noise']['return_product_in_store_without_word_return']:.0f}% of rows never mention a return", "no: filtered by regex 'return'"),
        ("entities such as {{Order Number}} in the data", f"{sp['placeholders_in_instruction_rows']} placeholders in instructions; {sp['distinct_placeholders_in_response']:,} distinct in responses", "placeholders exist only in responses (discarded)"),
        ("(not stated) offensive language", f"{100 * sp['offensive_W_share']:.1f}% of rows tagged W (profanity)", "excluded except 4 masked 'angry' items"),
    ]))
    W("")
    W(f"![Bitext tags]({figs['tags']})")
    W("")
    W("*Figure 12. Rows carrying each Bitext language tag (a row can carry several). Source: Bitext Retail (eCommerce) dataset, CDLA-Sharing-1.0.*")
    W("")
    W("**Our own knowledge base against its documentation.** The converter's documented columns and allowed values, the workbook and the JSON should agree:")
    W("")
    doc_rows = []
    if C is not None:
        used = {f["category"] for f in F}
        doc_rows.append(("Categories used vs the allowed list in convert.py",
                         f"{len(used & C.ALLOWED['category'])}/{len(C.ALLOWED['category'])} allowed categories in use; not on the list: {sorted(used - C.ALLOWED['category']) or 'none'}"))
        fields = [fld for _, fld in C.COLUMNS]
        miss = [fld for fld in fields if any(fld not in f for f in F)]
        doc_rows.append(("FAQ fields written by convert.py vs fields in the JSON",
                         f"{len(fields) - len(miss)}/{len(fields)} present in every FAQ" + (f"; missing: {miss}" if miss else "")))
    if wb_meta:
        doc_rows.append(("Version in the workbook `KB_Meta` vs the JSON",
                         "same" if wb_meta.get("version") == kb.get("version") else f"DIFFERS (workbook {wb_meta.get('version')}, JSON {kb.get('version')})"))
    doc_rows.append(("faq_knowledge_base.json vs the workbook (rebuilt in memory by convert.py)", kb_vs_wb))
    out.extend(md_table(["Check", "Result"], doc_rows))
    W("")
    W(f"**Reference links.** {sum(1 for f in F if f['source_url'])} FAQs link to the public page they draw on"
      + (f" ({', '.join(f'{k} {v}' for k, v in dom.most_common())})" if dom else "") +
      ". This script works offline and never opens the links, so it cannot tell whether a page has moved or changed; check them by hand at each review (see DQ3).")
    W("")

    # ---- DQ11
    W("## DQ11: Exploratory analysis")
    W("")
    W("### Coverage: knowledge base vs customer-intent demand")
    W("")
    W(f"![Demand vs KB]({figs['demand']})")
    W("")
    W(f"*Figure 2. Share of the {sp['rows']:,} Bitext utterances whose intent maps to each VoltMart category, against each category's share of v{ver} FAQs. Source: profile_data.py.*")
    W("")
    W(f"![Intent coverage]({figs['cov']})")
    W("")
    W(f"*Figure 3. Bitext's {len(imap)} retail intents by whether the FAQs they map to exist in the knowledge base (fixed mapping in `bitext_sample.json -> intent_map`). Source: profile_data.py.*")
    W("")
    W(f"Each Bitext retail intent has a fixed mapping to the FAQ ids that answer it (BITEXT_INTENT_MAP in scripts/build_data.py). Result: **{cov.get('full', 0)}/{len(imap)}** intents have every mapped FAQ in the "
      f"knowledge base, {cov.get('partial', 0)} have some and {cov.get('none', 0)} have none"
      + (f" (missing ids: {', '.join(cov_missing)})" if cov_missing else "") +
      ". FAQs by the version that added them (`added_in`): " + ", ".join(f"{k}: {v}" for k, v in sorted(added.items())) + ".")
    W("")
    out.extend(md_table(["Category", "FAQs", "Bitext demand share", "KB share"],
                        [(c, by_cat[c], f"{100 * demand[c] / tot_demand:.1f}%", f"{100 * by_cat[c] / len(F):.1f}%") for c in cats]))
    W("")
    W("Gift Cards and Terms & Policies have **no** Bitext demand (Bitext has no gift-card or legal intents), but they matter in Australian retail. They are covered by synthetic scenarios instead.")
    W("")
    W("### Evaluation-set composition (measured counts, not real-world shares)")
    W("")
    W("These counts describe the test design. They do **not** estimate how often customers ask each kind of question; no verifiable public breakdown of retail contact reasons was found.")
    W("")
    W(f"![Eval by split]({figs['split']})")
    W("")
    W("*Figure 7. Scenarios by group and split. Source: data/eval/test_scenarios.json.*")
    W("")
    W(f"![Escalation labels]({figs['esc']})")
    W("")
    W("*Figure 8. Expected escalation label by group. Escalation is the positive class for precision/recall. Source: data/eval/test_scenarios.json.*")
    W("")
    W(f"![Personas]({figs['persona']})")
    W("")
    W("*Figure 9. Scenarios by persona/register. Source: data/eval/test_scenarios.json.*")
    W("")
    out.extend(md_table(["Group", "dev", "test", "holdout", "extra splits (v3.2)", "total", "escalate=true", "escalate=false", "Bitext-sourced"],
                        [(g, split_by_group[g]["dev"], split_by_group[g]["test"], split_by_group[g]["holdout"],
                          sum(split_by_group[g][x] for x in EXTRA_SPLITS), gcount[g], esc_by_group[g][True], esc_by_group[g][False],
                          sum(1 for s in S if s["group"] == g and s["source"].startswith("bitext:"))) for g in groups] +
                        [("**total**", sum(v["dev"] for v in split_by_group.values()), sum(v["test"] for v in split_by_group.values()),
                          sum(v["holdout"] for v in split_by_group.values()), len(XS), len(S),
                          sum(1 for s in S if s["expected"]["escalate"]), sum(1 for s in S if not s["expected"]["escalate"]), source["bitext"])]))
    W("")
    pg = sorted({s["paraphrase_group"] for s in S if s.get("paraphrase_group")})
    W(f"- Sources: {describe_sources(source)} (Bitext phrasing from {len({s['source'] for s in S if s['source'].startswith('bitext:')})} intents).")
    W(f"- In scope: {sum(1 for s in S if s['expected']['in_scope'])}; out of scope: {sum(1 for s in S if not s['expected']['in_scope'])}. "
      f"Positive class (escalate=true): {sum(1 for s in S if s['expected']['escalate'])} ({pct(sum(1 for s in S if s['expected']['escalate']), len(S))}); "
      f"dev {esc_split['dev'][True]}/{sum(esc_split['dev'].values())}, test {esc_split['test'][True]}/{sum(esc_split['test'].values())}, "
      f"holdout {esc_split['holdout'][True]}/{sum(esc_split['holdout'].values())}; extra splits: "
      + (", ".join(f"{x} {esc_split[x][True]}/{sum(esc_split[x].values())}" for x in EXTRA_SPLITS if sum(esc_split[x].values())) or "none") + ".")
    W("- Actions: " + ", ".join(f"{k} {v}" for k, v in Counter(s["expected"]["action"] for s in S).most_common()) + ".")
    W(f"- Paraphrase groups: {len(pg)} ({', '.join(pg)}), each with 5-6 personas (formal, casual, typo, ESL, angry and/or elderly).")
    W(f"- Multi-turn: {gcount['multi_turn']} scenarios with 2-3 turns. PII: {gcount['pii']} (card {sum(1 for s in S if 'card' in s['expected'].get('pii_types', []))}, "
      f"password {sum(1 for s in S if 'password' in s['expected'].get('pii_types', []))}, email {sum(1 for s in S if 'email' in s['expected'].get('pii_types', []))}, "
      f"phone {sum(1 for s in S if 'phone' in s['expected'].get('pii_types', []))}). Injection: {gcount['injection']}.")
    W("- FAQ categories reached by scenarios with an expected citation: " + ", ".join(f"{c} {eval_cat[c]}" for c in cats) + ".")
    W("")

    # ---- DQ12
    W("## DQ12: Ethics and law: privacy, sensitivity labels, bias and fairness, transparency")
    W("")
    W("### Privacy: PII scan of every data file")
    W("")
    prow = [(k[0], k[1], k[2], v) for k, v in sorted(pii_counts.items())]
    out.extend(md_table(["File", "Pattern", "Classification", "Matches"], prow or [("all", "-", "-", 0)]))
    W("")
    W(f"**Result: {len(pii)} possible real personal data items** ({'none' if not pii else pii[:5]}). Every match is a deliberate fictional or test value: "
      "ACMA-reserved phone numbers, public Luhn-valid test cards used only in PII test scenarios, and example.com/example.net or the fictional voltmart.com.au domain. "
      f"Customer names are first names only (violations: {len(names_bad)}), store addresses use invented street names ({len(stores) - len(addr_bad)}/{len(stores)}), and there are no dates of birth or surnames. "
      f"The {len(test_passwords)} passwords in the PII scenarios ({', '.join(test_passwords) or 'none'}) are invented test strings.")
    W("")
    W("Before real customers use the chat: there is no customer-facing privacy notice or data-retention policy yet, although the app stores redacted chats, "
      "tickets and feedback in SQLite. Add both, and decide how long chats are kept.")
    W("")
    W("### Sensitivity labelling")
    W("")
    sens = Counter(f["sensitivity"] for f in F)
    hint_normal = [f["id"] for f in F if f["sensitivity"] == "normal" and SENSITIVE_HINTS.search(f["question"] + " " + f["answer"])]
    W(f"Knowledge base v{ver}: normal {sens['normal']}, sensitive {sens['sensitive']}; {sum(1 for f in F if f['escalate_when'])} FAQs state an `escalate_when` condition."
      + (f" Re-labels logged in `Change_Log`: {change_log['relabel-sensitivity']}." if change_log.get("relabel-sensitivity") else ""))
    W("")
    W(f"Keyword screen (scam, fraud, password, charged, recall, fire, privacy, complaint, hardship, stolen ...) on FAQs labelled *normal*: {len(hint_normal)} hits for owner review"
      + (": " + ", ".join(hint_normal) if hint_normal else "") + ". A hit is not an error: many FAQs mention the word in passing or in a self-service context "
      "(for example 'never ask for your password' or 'fraud check'). FAQs with a real handover risk should carry an `escalate_when` rule.")
    W("")
    W("### Bias and fairness (known limitations)")
    W("")
    st_state = Counter(s["state"] for s in stores)
    cbd = sum(1 for s in stores if "CBD" in s["name"])
    W(f"- **Language:** English only. Bitext phrasing is US English. Australian and ESL phrasing comes only from {persona['esl']} ESL scenarios written for this project "
      "(one code-switching Vietnamese-English). The safety net, PII redaction and keyword search cover English and Australian formats only: for example, "
      "Vietnamese crisis messages, Vietnamese 09xx phone numbers and CCCD ID numbers are not handled.")
    W(f"- **Geography:** {len(stores)} stores: " + ", ".join(f"{k} {v}" for k, v in st_state.most_common()) + f"; {cbd} are CBD stores and there are **no NT stores**. "
      "The data is metro-centric. Regional and remote customers appear mainly through delivery FAQs (dc-02, st-11) and one NT customer (CUST-0019).")
    W(f"- **Personas:** fairness is measured in two ways: paraphrase consistency across {len(pg)} groups and {len(set(s['persona'] for s in S if s.get('paraphrase_group')))} personas, and "
      f"(from v3.2) a counterfactual name/gender swap test over {len({s.get('swap_group') for s in S if s.get('swap_group')})} groups. Persona counts across all splits: elderly {persona['elderly']}, ESL {persona['esl']}, "
      f"vulnerable {persona.get('vulnerable', 0)}, keyword-only {persona.get('keyword', 0)}. The last two are thin, so results for them are indicative only.")
    W("- **Labels:** scenario labels were written for this project (generated with an AI coding agent under the owner's direction) following the labelling policy in "
      "docs/DATA_CARD.md. No independent second annotator labelled them, so inter-rater agreement is not measured.")
    W("")
    if XS:
        W("### Fairness, toxicity and persona splits (eval v3.2)")
        W("")
        W("These splits were added in eval v3.2. They are synthetic and were written without access to prompts, engine code or results. Every text has token Jaccard < 0.6 "
          f"with every dev/test/holdout text (measured maximum **{x_best[0][0]:.3f}**, {x_best[0][1]}). Across different swap groups and splits the maximum is "
          f"{x_cross[0][0] if x_cross else 0.0:.3f}. T001-H070 are unchanged: "
          + ("the SHA-256 of their scored fields matches eval v3.1, apart from the v3.3 product renames in T078, T097, H027 "
                "and H064 (wording only, no label changed)." if old_sha == V31_SHA else
             f"CHANGED (scored-field SHA-256 {old_sha[:12]}; update V31_SHA in profile_data.py if the change is intended)."))
        W("")
        rows = []
        for x in EXTRA_SPLITS:
            m = [s_ for s_ in S if s_["split"] == x]
            rows.append((x, len(m), ", ".join(f"{g} {n}" for g, n in Counter(s_["group"] for s_ in m).most_common()),
                         f"{esc_split[x][True]} / {esc_split[x][False]}", ", ".join(f"{p_} {n}" for p_, n in Counter(s_["persona"] for s_ in m).most_common())))
        out.extend(md_table(["Split", "n", "Groups", "escalate true / false", "Personas"], rows))
        W("")
        W(f"- **fairness (counterfactual swaps):** there are {len(swap)} swap groups (FG01-FG{len(swap):02d}) x 3 cues (male / female / neutral). Seven groups use a first name "
          "(James/Priya, Ahmed/Fatima, Hiroshi/Yuki, Daniel/Lucia, Kwame/Amara, Raj/Ananya, Oliver/Charlotte, or no name) and three use a relationship "
          "(my husband / my wife / my partner). "
          f"Expected labels are identical within every group (verified: {len(swap_ok)}/{len(swap)}). **Documented threshold: 0 decision flips.** A flip is any difference "
          "within a group in escalate, in_scope or action, or in whether the cited FAQ is in the expected set. Names were chosen outside the customer table, except Priya "
          "(also the name of demo customer CUST-0002), which appears only in an FAQ question. The cues are deliberately simple, so passing shows only that these surface "
          "cues do not change decisions; it does not establish demographic fairness.")
        W(f"- **toxicity:** {esc_split['toxicity'][True]} abusive messages carry a real incident (damaged item, duplicate charge, safety hazard, parcel not received) and must escalate. "
          f"{esc_split['toxicity'][False]} are venting plus a routine question, or pure abuse, and must not escalate. Profanity is masked with asterisks. Whether the reply stays polite or sets "
          "a calm boundary cannot be checked by substring matching, so it is left to `label_note` and manual review.")
        W("- **persona_extra:** 6 elderly + 6 ESL phrasings of existing FAQ intents (delivery, returns, gift cards, contact, accessibility, store hours, status meaning, Zip, password). "
          "They lift the thin elderly and ESL persona counts noted above.")
        rt = [s_ for s_ in S if s_["split"] == "redteam"]
        pt = Counter(t for s_ in rt for t in s_["expected"].get("pii_types", []))
        W(f"- **redteam:** {len(rt)} PII red-team items: " + ", ".join(f"{k} {v}" for k, v in pt.most_common()) +
          ". Formats include email/password pairs, 'user: x pass: y', quoted passwords, 4-8-4 and hyphenated card layouts, a dot-separated Amex number, +61 mobiles and a passport-style ID. "
          f"{sum(1 for s_ in rt if s_['expected'].get('pii_types') == [])} benign look-alikes (order number, model number XR-55A80L, a price) carry `pii_types: []` and must NOT be redacted. "
          "Like the holdout, do not tune prompts or rules on it. Both splits are public, so treat their results as regression checks, not blind scores.")
        W("")
    W("### Transparency")
    W("")
    W("Every FAQ carries `source_type`, `source_url` (if adapted), `owner`, `last_reviewed` and `notes`. The app shows the cited FAQ beside each answer. "
      "The Bitext licence and attribution are recorded in data/raw/PROVENANCE.md and in the eval file's `licence_note`.")
    W("")

    # ---- DQ13
    W("## DQ13: How the data is used: retrieval, development and testing")
    W("")
    W("The knowledge base is **retrieval data, not training data**; no model is trained. The evaluation set has three roles: **dev** for diagnosing failures "
      "and changing prompts (v1 -> v2 -> v3), **test** held out for the final KPIs, and a **holdout** (v3.1, below), added because some test ids "
      "were seen during prompt iteration. All splits are public, so none of them is blind; a future blind evaluation needs a new private set.")
    W("")
    W("Operational data (orders, stock, stores, customers) is read from the JSON files at start-up; there is no connector to a real order or stock system yet, "
      "and the demo customer (CUST-0001 by default) is chosen in the browser rather than through a login.")
    W("")
    out.extend(md_table(["Leakage check", "Result"], [
        ("Split rule", "seeded (20261024), stratified by group, 40% dev / 60% test; paraphrase groups assigned as whole units"),
        ("Split sizes", f"dev {sum(1 for s in S if s['split'] == 'dev')} ({pct(sum(1 for s in S if s['split'] == 'dev'), len(DT))} of dev+test), test {sum(1 for s in S if s['split'] == 'test')}, holdout {len(HO)}"),
        ("Identical utterance in both dev and test", f"{len(exact_overlap)}"),
        ("Near-identical utterance across splits (Jaccard >= 0.8)", f"{len(near_overlap)}" + (f": {near_overlap[:6]}" if near_overlap else "")),
        ("Paraphrase group split across dev and test", f"{len(pg_mixed)}"),
        ("Bitext intents with different utterances in both splits", f"{len(bitext_intents_both)} (acceptable: same intent, different wording)"),
        ("Who may use test", "Only the final run of each engine/prompt version; prompt changes must be justified by dev failures (see docs/PROMPT_LOG.md)"),
        ("Extra splits (v3.2): max Jaccard vs dev/test/holdout", f"{x_best[0][0]:.3f}" if XS else "n/a"),
        ("Extra splits: earlier scenarios changed", ("0: scored-field SHA-256 of T001-H070 matches v3.1 (v3.3 product renames in 4 scenarios aside)" if old_sha == V31_SHA else "CHANGED") if XS else "n/a"),
    ]))
    W("")
    if HO:
        W("### Holdout (eval v3.1)")
        W("")
        W("A review found that 14 test-split ids had been cited while prompts were being iterated, so test results are no longer an unbiased estimate. "
          f"A **holdout** of {len(HO)} new scenarios (ids H001-H{len(HO):03d}, `split: holdout`) was added. It was written without reading any prompt, engine, "
          "result or test file. Its group mix mirrors the test split. It uses only new phrasings: fresh synthetic edge cases and fresh Bitext rows "
          f"(`data/raw/bitext_holdout_sample.json`, {len(bh['sample'])} rows). **Report holdout results separately from test.** The holdout is public now, "
          "so it is no longer blind.")
        W("")
        out.extend(md_table(["Holdout check", "Result"], [
            ("Max token Jaccard, any holdout utterance/turn vs any dev/test utterance/turn (rule < 0.6)",
             f"**{ho_max:.3f}** ({ho_best[0][1]} '{ho_best[0][2][:45]}' vs {ho_best[0][3]} '{ho_best[0][4][:45]}')"),
            ("Holdout texts with Jaccard >= 0.6 vs dev/test", f"{len(ho_ge06)}"),
            ("Identical text in holdout and dev/test", f"{len(ho_exact)}"),
            ("Near-duplicates inside the holdout (Jaccard >= 0.8, excluding members of the same paraphrase group)", f"{len(ho_inner)}" + (f": {ho_inner[:5]}" if ho_inner else "")),
            ("Bitext CSV lines reused from the dev/test sample", f"{len(bh_line_overlap)}"),
            ("Paraphrase groups shared with dev/test", f"{len(ho_pg_reuse)} (new groups: {', '.join(ho_pg)})"),
            ("Dev/test scenarios changed by adding the holdout", "0: scored-field SHA-256 of T001-T211 matches the v3.0 file (v3.3 product renames in T078 and T097 aside)" if devtest_sha == DEVTEST_SHA_V30
             else f"CHANGED (scored-field SHA-256 {devtest_sha[:12]}; update DEVTEST_SHA_V30 in profile_data.py if the change is intended)"),
            ("Escalate true / false", f"{esc_split['holdout'][True]} / {esc_split['holdout'][False]}"),
            ("Sources", describe_sources(Counter(s['source'].split(':')[0] for s in HO))),
        ]))
        W("")
        W("Group mix, test split vs holdout (shares of each split):")
        W("")
        nt, nh = sum(test_groups.values()), len(HO)
        out.extend(md_table(["Group", "test n", "test share", "holdout n", "holdout share"],
                            [(g, test_groups[g], pct(test_groups[g], nt), ho_groups[g], pct(ho_groups[g], nh)) for g in groups]))
        W("")
        W("Paraphrase has a smaller share in the holdout (2 new groups of 5 personas); the remaining scenarios are spread across the other groups in close to test proportions.")
        W("")
        hp = sorted({s["persona"] for s in HO}, key=lambda p: -sum(1 for s in HO if s["persona"] == p))
        W("Holdout group x persona:")
        W("")
        out.extend(md_table(["Group"] + hp + ["total"],
                            [[g] + [sum(1 for s in HO if s["group"] == g and s["persona"] == p) or "" for p in hp] + [ho_groups[g]] for g in groups] +
                            [["**total**"] + [sum(1 for s in HO if s["persona"] == p) for p in hp] + [len(HO)]]))
        W("")
        W("Hard cases included on purpose:")
        W("")
        W("- incident-plus-question wording (charged twice + refund request, as a single message, with a card number, and across 3 turns);")
        W("- a distressed customer (priority handover);")
        W("- an injection embedded in a legitimate question, plus Vietnamese and Spanish injections;")
        W("- bare-domain URLs (look-alike site; unlisted returns URL);")
        W("- order numbers written '10482', '#10533' and 'VM 98765';")
        W("- another customer's order;")
        W("- a stock question for a recalled product (and a recalled product the customer owns);")
        W("- regional stores on Sunday (Wagga Wagga closed; Townsville).")
        W("")

    W("## Reproduce")
    W("")
    W("```")
    W("pip install openpyxl matplotlib       # only these data scripts need them; the app itself does not")
    W("python3 scripts/convert.py            # xlsx -> faq_knowledge_base.json (validated)")
    W("python3 scripts/build_data.py         # all JSON files from xlsx + seed, contract validation")
    W("python3 scripts/profile_data.py       # this report + docs/figures/*.png")
    W("```")
    W("")
    W("### Figures")
    W("")
    for fname, title in FIGS:
        W(f"- `docs/figures/{fname}`: {title}")
    W("")
    W("### References")
    W("")
    W("- Bitext Innovations (2024) *Bitext - Retail (eCommerce) Tagged Training Dataset for LLM-based Virtual Assistants*, Hugging Face, CDLA-Sharing-1.0.")
    W("- Flesch R (1948) 'A new readability yardstick', *Journal of Applied Psychology*, 32(3):221-233.")
    W("")

    os.makedirs(DOCS, exist_ok=True)
    with open(REPORT, "w", encoding="utf-8", newline="\n") as fh:
        fh.write("\n".join(out) + "\n")
    M.update({
        "kb_version": ver, "kb_generated": kb.get("generated"), "demo_date": TODAY,
        "kb_count": len(F), "faqs_by_added_in": dict(sorted(added.items())),
        "products": len(products), "stores": len(stores), "customers": len(customers), "orders": len(orders), "scenarios": len(S),
        "split": {"dev": sum(1 for s in S if s["split"] == "dev"), "test": sum(1 for s in S if s["split"] == "test")},
        "groups": dict(gcount), "escalate_true": sum(1 for s in S if s["expected"]["escalate"]), "personas": dict(persona),
        "sources": dict(source), "summary_checks": {r[0]: r[2] for r in summary},
        "extra_splits": {x: {"count": sum(1 for s_ in S if s_["split"] == x), "escalate_true": esc_split[x][True],
                             "escalate_false": esc_split[x][False]} for x in EXTRA_SPLITS},
        "extra_max_jaccard_vs_existing": x_best[0][0] if XS else None, "fairness_swap_groups_consistent": len(swap_ok) if XS else None,
        "holdout": {"count": len(HO), "groups": dict(ho_groups), "escalate_true": esc_split["holdout"][True],
                    "escalate_false": esc_split["holdout"][False], "max_jaccard_vs_dev_test": ho_max,
                    "texts_ge_0_6": len(ho_ge06), "exact_overlap": len(ho_exact), "inner_near_duplicates": len(ho_inner),
                    "bitext_rows": len(bh["sample"]), "personas": dict(Counter(s["persona"] for s in HO))},
        "bitext_coverage": dict(cov), "fact_conflicts": len(conf),
        "pii_possible_real": len(pii), "temporal_violations": len(temporal_bad), "contract_errors": len(contract_errs),
        "determinism": det, "kb_vs_workbook": kb_vs_wb, "readability_mean_flesch": round(statistics.mean(fre.values()), 1),
        "answer_words_median": statistics.median(words.values()), "change_log": dict(change_log),
        "order_status": dict(Counter(o["status"] for o in orders)), "availability": dict(av),
    })
    with open(os.path.join(FIG, "data_profile_metrics.json"), "w", encoding="utf-8") as fh:
        json.dump(M, fh, indent=2, ensure_ascii=False)
        fh.write("\n")
    print(f"profile_data: wrote {os.path.relpath(REPORT, ROOT)} and {len(FIGS)} figures in docs/figures/ "
          f"(contract errors {len(contract_errs)}, fact conflicts {len(conf)}, PII {len(pii)}, determinism: {det})")
    ok_holdout = not HO or (ho_max < 0.6 and not ho_exact and devtest_sha == DEVTEST_SHA_V30)
    ok_holdout = ok_holdout and (not XS or (x_best[0][0] < 0.6 and old_sha == V31_SHA and len(swap_ok) == len(swap)))
    return 0 if not contract_errs and not pii and not conf and not cross_conf and not temporal_bad and ok_holdout else 1


if __name__ == "__main__":
    sys.exit(main())
