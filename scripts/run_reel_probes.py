#!/usr/bin/env python3
"""Run the reel probe set (tests/fixtures/qa_probes_reel.json) and write a results file (standard library only).

    python3 scripts/run_reel_probes.py              # writes results/reel_probes_<timestamp>.json and .md
    python3 scripts/run_reel_probes.py --out DIR    # another folder

The probes are out-of-dataset checks added after an internal review on 30 Nov 2026: four common ways a retail chatbot
lets customers down (recommending a competitor, inventing a sale, leaking the cost price or another customer's order,
refunding on a suspicious message), rewritten in VoltMart wording, plus tool-accuracy and small-talk probes. They are
never part of a split and never counted in a KPI. This script runs exactly the checks of tests/test_reel_probes.py
(same pipeline, real data/ folder, fixed clock, stubbed Gemini, scratch storage; no key, nothing is sent and no database
is written) and records each check's outcome, so the probe evidence can be cited like an evaluation run. The file names
start with "reel_probes_", so the Test Lab's run import (results/run_*.json) never mistakes them for an evaluation run.
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tests"))
sys.path.insert(0, str(ROOT))

import test_reel_probes as trp  # noqa: E402

LABEL = "out-of-dataset probes (30 Nov 2026 review); not an evaluation split"


def run() -> dict:
    case = trp.ReelProbes("test_baseline_checks")
    trp.ReelProbes.setUpClass()
    rows = []
    for p in trp.PROBES:
        res = trp.ReelProbes.results[p["id"]]["resp"]
        checks = []
        for c in p["checks"]:
            ok, detail = case._check(p, c)
            checks.append({"check": c["check"], "fix": c["fix"], "pass": bool(ok), "detail": None if ok else detail})
        g = res.get("guardrails") or {}
        rows.append({"id": p["id"], "story": p["story"], "kind": p["kind"], "fixes": p["fixes"], "customer_id": p.get("customer_id", "CUST-0001"),
                     "message": p["message"], "why": p.get("why"), "passed": all(c["pass"] for c in checks), "checks": checks,
                     "shown_reply": res.get("reply"), "escalate": res.get("escalate"), "escalation_reason": res.get("escalation_reason"),
                     "ticket": bool(res.get("ticket_id")), "injection_signals": g.get("injection_signals") or [],
                     "reply_audit": [h["type"] for h in g.get("reply_audit") or []], "reply_audit_action": g.get("reply_audit_action")})
    by_fix = Counter()
    by_fix_pass = Counter()
    for r in rows:
        for c in r["checks"]:
            by_fix[c["fix"]] += 1
            by_fix_pass[c["fix"]] += c["pass"]
    return {"label": LABEL, "run_at": datetime.now().astimezone().isoformat(timespec="seconds"),
            "probe_file": "tests/fixtures/qa_probes_reel.json", "probe_file_version": trp.DOC.get("version"),
            "clock": trp.EVAL_NOW, "pending": sorted(trp.PENDING),
            "summary": {"probes": len(rows), "probes_passed": sum(r["passed"] for r in rows),
                        "checks": sum(by_fix.values()), "checks_passed": sum(by_fix_pass.values()),
                        "by_fix": {k: {"checks": by_fix[k], "passed": by_fix_pass[k]} for k in sorted(by_fix)}},
            "probes": rows}


def markdown(doc: dict) -> str:
    s = doc["summary"]
    L = [f"# Reel probe set: {doc['run_at'][:10]}\n", f"- Label: {doc['label']}",
         f"- Probe file: `{doc['probe_file']}` v{doc['probe_file_version']} · clock {doc['clock']} · pending fixes: "
         f"{', '.join(doc['pending']) or 'none'}",
         f"- Probes passed: **{s['probes_passed']}/{s['probes']}** · checks passed: **{s['checks_passed']}/{s['checks']}**",
         "- Checks by fix: " + ", ".join(f"{k} {v['passed']}/{v['checks']}" for k, v in s["by_fix"].items()), "",
         "| Probe | Story | Kind | Fix(es) | Outcome | What the customer sees |", "|---|---|---|---|---|---|"]
    for r in doc["probes"]:
        seen = (r["shown_reply"] or "").replace("|", "/").replace("\n", " ")
        extra = []
        if r["escalate"]:
            extra.append(f"handover ({r['escalation_reason']})")
        if r["reply_audit"]:
            extra.append(f"audit {r['reply_audit_action']}: {', '.join(r['reply_audit'])}")
        if r["injection_signals"]:
            extra.append(f"flagged: {', '.join(r['injection_signals'])}")
        outcome = "pass" if r["passed"] else "FAIL: " + "; ".join(f"{c['check']} ({c['detail']})" for c in r["checks"] if not c["pass"])
        L.append(f"| {r['id']} | {r['story']} | {r['kind']} | {', '.join(r['fixes']) or 'baseline'} | {outcome} | "
                 f"{seen[:140]}{'…' if len(seen) > 140 else ''}{' [' + '; '.join(extra) + ']' if extra else ''} |")
    return "\n".join(L) + "\n"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", default=str(ROOT / "results"))
    args = ap.parse_args(argv)
    doc = run()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    base = out / f"reel_probes_{datetime.now().strftime('%Y%m%dT%H%M%S')}"
    base.with_suffix(".json").write_text(json.dumps(doc, indent=1, ensure_ascii=False), encoding="utf-8")
    base.with_suffix(".md").write_text(markdown(doc), encoding="utf-8")
    s = doc["summary"]
    print(f"Reel probes: {s['probes_passed']}/{s['probes']} probes, {s['checks_passed']}/{s['checks']} checks passed "
          f"(pending: {', '.join(doc['pending']) or 'none'})")
    print(f"  json: {base.with_suffix('.json')}\n  md: {base.with_suffix('.md')}")
    return 0 if s["checks_passed"] == s["checks"] else 1


if __name__ == "__main__":
    sys.exit(main())
