#!/usr/bin/env python3
"""Draw docs/figures/architecture.png: the VoltMart Assist v2 component diagram.

Documentation helper only (needs matplotlib; the app itself is standard-library only).
    python3 scripts/make_architecture_diagram.py
"""
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "docs" / "figures" / "architecture.png"

NAVY, YELLOW, INK, GREY = "#0B205D", "#FFCC00", "#18213A", "#5F6984"
FILL = {"ui": "#E8ECF6", "guard": "#FFF3DD", "core": "#FFFFFF", "ai": "#FFF6CC", "data": "#E3F4EC", "ext": "#F4F6FA"}
EDGE = {"ui": NAVY, "guard": "#B26B00", "core": NAVY, "ai": "#B38F00", "data": "#0F6B45", "ext": GREY}

fig, ax = plt.subplots(figsize=(18, 10.4), dpi=150)
ax.set_xlim(0, 180)
ax.set_ylim(0, 104)
ax.axis("off")


def box(x, y, w, h, title, lines=(), kind="core", step=None):
    ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0.3,rounding_size=1.5",
                                linewidth=1.6, edgecolor=EDGE[kind], facecolor=FILL[kind]))
    ax.text(x + w / 2, y + h - 2.2, title, ha="center", va="top", fontsize=10.5, fontweight="bold", color=INK)
    for i, ln in enumerate(lines):
        ax.text(x + w / 2, y + h - 6.0 - i * 2.9, ln, ha="center", va="top", fontsize=8, color=INK)
    if step is not None:
        ax.add_patch(plt.Circle((x + 0.8, y + h - 0.4), 1.9, color=NAVY, zorder=5))
        ax.text(x + 0.8, y + h - 0.4, str(step), ha="center", va="center", fontsize=9, color="white", fontweight="bold", zorder=6)


def arrow(x1, y1, x2, y2, label="", color=NAVY, style="-|>", ls="-", lx=0, ly=0):
    ax.add_patch(FancyArrowPatch((x1, y1), (x2, y2), arrowstyle=style, mutation_scale=13, linewidth=1.4,
                                 color=color, linestyle=ls, shrinkA=1, shrinkB=1))
    if label:
        ax.text((x1 + x2) / 2 + lx, (y1 + y2) / 2 + ly, label, ha="center", va="center", fontsize=7.8, color=GREY,
                bbox=dict(boxstyle="round,pad=0.15", fc="white", ec="none"))


ax.text(90, 102, "VoltMart Assist v2: proof-of-concept architecture", ha="center", va="top", fontsize=17, fontweight="bold", color=NAVY)
ax.text(90, 97.5, "Python 3 standard library only (http.server, sqlite3, urllib). Numbered boxes show the order of one chat turn.",
        ha="center", va="top", fontsize=10, color=GREY)

TOP, MID, BOT = 70, 45, 19
# column 1: browser pages
box(2, TOP, 36, 17, "Customer chat  ( / )", ["AI disclosure, citation side panel", "order / store / stock cards", "handover card, CSAT", "Presentation Mode"], "ui")
box(2, MID, 36, 17, "Staff Console  ( /staff )", ["handover queue with SLA timers", "redacted transcript + cited FAQ", "assign, note, resolve", "KPI strip"], "ui")
box(2, BOT, 36, 17, "Test Lab  ( /lab )", ["run scenarios, pass/fail per check", "confusion matrix, P / R / F1", "run history + side-by-side compare", "CSV export, knowledge gaps"], "ui")
ax.text(20, BOT - 3, "Browser: plain HTML/CSS/JS, no CDN", ha="center", fontsize=8, color=GREY, style="italic")
# column 2
box(44, TOP, 30, 17, "server.py", ["ThreadingHTTPServer", "JSON API + static pages", "CSP / security headers", "API key stays server-side"], "core")
box(44, MID, 30, 17, "Persist + route", ["redacted messages only", "ticket: priority + SLA", "knowledge gaps", "audit log"], "core", step=5)
box(44, BOT, 30, 17, "Evaluation", ["evaluate.py + run_tests.py", "replays labelled scenarios", "through the same pipeline", "results/*.json / .csv / .md"], "core")
# column 3
box(80, TOP, 30, 17, "Input guardrails", ["PII redaction before anything:", "Luhn-valid cards, e-mail,", "AU phone, passwords", "prompt-injection flags"], "guard", step=1)
box(80, MID, 30, 17, "Output guardrails", ["schema validation", "citation must be a candidate", "links: allow-list only", "leak block, safety-net handover"], "guard", step=4)
box(80, BOT, 30, 17, "SQLite: voltmart.db", ["sessions, messages, tickets", "feedback, knowledge_gaps", "test_runs, test_results", "audit_log"], "data")
# column 4
box(116, TOP, 30, 17, "Retrieval + tools", ["BM25 top-k FAQ candidates", "order lookup (own orders only)", "store hours + open now", "product stock"], "core", step=2)
box(116, MID, 30, 17, "Engines", ["Gemini + prompt v1 / v2 / v3", "JSON output (responseJsonSchema)", "Keyword baseline (BM25 top-1)", "auto-fallback if Gemini is down"], "ai", step=3)
box(116, BOT, 30, 17, "data/ (read-only)", ["FAQ knowledge base", "products, stores", "orders, customers", "eval/test_scenarios.json"], "data")
# column 5
box(152, TOP, 26, 17, "Gemini API", ["generateContent", "ListModels at start-up", "x-goog-api-key header", "throttle, retry, cache"], "ext")
box(152, MID, 26, 17, "prompts/", ["v1_original.md (first prototype)", "v2.md, v3.md", "CHANGELOG.md"], "data")
box(152, BOT, 26, 17, "results/", ["run_<engine>_<prompt>_", "<split>_<time>.json/.csv/.md", "_cache/ (eval answers)"], "data")

# one chat turn
arrow(38, TOP + 9, 44, TOP + 9, "POST /api/chat", ly=2.2)
arrow(74, TOP + 8.5, 80, TOP + 8.5)
arrow(110, TOP + 8.5, 116, TOP + 8.5)
arrow(131, TOP, 131, MID + 17)
arrow(146, MID + 11, 152, TOP + 6, "HTTPS", lx=-1.5, ly=1.5)
arrow(116, MID + 8.5, 110, MID + 8.5)
arrow(80, MID + 8.5, 74, MID + 8.5)
arrow(59, MID + 17, 59, TOP, "reply JSON", lx=6)
arrow(152, MID + 8.5, 146, MID + 8.5, "", color="#0F6B45")
arrow(131, BOT + 17, 131, MID, "", color="#0F6B45")
arrow(65, MID, 85, BOT + 17, "", color="#0F6B45")
# staff + lab
arrow(38, MID + 8.5, 44, MID + 8.5, "/api/tickets", ly=2.2)
arrow(38, BOT + 8.5, 44, BOT + 8.5, "/api/tests/*", ly=2.2)
arrow(59, BOT + 17, 59, MID, "same pipeline", lx=7.5)
arrow(74, BOT + 6, 80, BOT + 6, "", color="#0F6B45")
# evaluation writes run files to results/ (routed below the storage boxes)
ax.plot([66, 66, 165], [BOT - 0.3, BOT - 2.4, BOT - 2.4], color="#0F6B45", linestyle="--", linewidth=1.3)
arrow(165, BOT - 2.4, 165, BOT - 0.2, "", color="#0F6B45")
ax.text(118, BOT - 2.4, "run files", ha="center", va="center", fontsize=7.8, color=GREY,
        bbox=dict(boxstyle="round,pad=0.15", fc="white", ec="none"))

ax.text(90, 12.5, "Colours: blue = pages, white = app components, amber = guardrails, yellow = AI engine, green = storage and data, grey = external service.",
        ha="center", fontsize=9, color=GREY)
ax.text(90, 9.3, "Privacy: card numbers, e-mails, AU phone numbers, passwords, and passport, licence, Medicare and TFN numbers written after their type are redacted before retrieval, the model and the database.",
        ha="center", fontsize=9, color=INK)
ax.text(90, 6.2, "Gemini still receives the signed-in customer's first name, customer ID, postcode and order details. The key is read from .env and sent only in a request header.",
        ha="center", fontsize=9, color=INK)
ax.text(90, 3.1, "Source: VoltMart Assist v2 code (server.py, voltmart/*.py); drawn with scripts/make_architecture_diagram.py, 7 Dec 2026.",
        ha="center", fontsize=8.5, color=GREY)

OUT.parent.mkdir(parents=True, exist_ok=True)
fig.savefig(OUT, bbox_inches="tight", facecolor="white")
print(f"wrote {OUT}")
