#!/usr/bin/env python3
"""Run the labelled test scenarios through VoltMart Assist and record pass/fail + metrics.

Examples
  python3 run_tests.py --engine keyword --split all
  python3 run_tests.py --engine gemini --prompt v3 --split dev
  python3 run_tests.py --engine gemini --prompt v1 --split test --group escalation --limit 10
  python3 run_tests.py --engine gemini --prompt v3 --split dev --safety-net off      # ablation: the prompt alone
  python3 run_tests.py --engine gemini --prompt v3 --split dev --repeat 2           # stability across repeats
  python3 run_tests.py --compare results/run_keyword_baseline_test_*.json results/run_gemini_v3_test_*.json

Writes results/run_<engine>_<prompt>_<split>_<timestamp>.json / .csv / .md and records the run in
SQLite (voltmart.db) so it appears in the Test Lab (/lab).
"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))   # also works with `python3 -I run_tests.py`

import argparse  # noqa: E402
import json  # noqa: E402
from pathlib import Path  # noqa: E402

from voltmart.config import Settings, setup_logging  # noqa: E402
from voltmart.db import Database  # noqa: E402
from voltmart.evaluate import compare_markdown, run_evaluation, stability  # noqa: E402
from voltmart.pipeline import Assistant  # noqa: E402


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--engine", choices=["gemini", "keyword"], default="keyword")
    ap.add_argument("--prompt", default="v3", help="prompt version for the gemini engine (v1, v2, v3)")
    ap.add_argument("--split", default="all",
                    help="all = dev + test; or any split in the scenario file (dev, test, holdout, fairness, toxicity, "
                         "persona_extra, redteam…). The holdout and redteam splits are public but kept out of prompt "
                         "tuning: they only run when named explicitly")
    ap.add_argument("--repeat", type=int, default=1, help="run N times (repeats bypass the cache) and report decision stability")
    ap.add_argument("--temperature", type=float, default=None,
                    help="Gemini temperature for this evaluation (default: GEMINI_EVAL_TEMPERATURE, 0.1); recorded in the run file")
    ap.add_argument("--group", default=None, help="scenario group(s), comma-separated (e.g. escalation,pii)")
    ap.add_argument("--limit", type=int, default=None, help="only the first N selected scenarios (N >= 1)")
    ap.add_argument("--ids", default=None, help="comma-separated scenario IDs")
    ap.add_argument("--no-cache", action="store_true", help="ignore results/_cache (forces fresh Gemini calls)")
    ap.add_argument("--safety-net", choices=["default", "on", "off"], default="default",
                    help="output safety-net escalation rules (default: per prompt version; v1 = off)")
    ap.add_argument("--no-db", action="store_true", help="do not record the run in voltmart.db")
    ap.add_argument("--scenarios", default=None, help="alternative scenarios JSON file")
    ap.add_argument("--compare", nargs="+", metavar="RUN_JSON", help="print a side-by-side table of existing run files and exit")
    ap.add_argument("--quiet", action="store_true")
    args = ap.parse_args(argv)
    if args.limit is not None and args.limit < 1:
        ap.error("--limit must be at least 1")
    if args.repeat < 1:
        ap.error("--repeat must be at least 1")
    setup_logging("WARNING" if args.quiet else "INFO")

    if args.compare:
        runs = [json.loads(Path(p).read_text(encoding="utf-8")) for p in args.compare]
        print(compare_markdown(runs))
        return 0

    env = {"VOLTMART_SCENARIOS": args.scenarios} if args.scenarios else None
    settings = Settings(env=env)
    db = None if args.no_db else Database(settings.db_path)
    assistant = Assistant(settings, db=db)
    if args.engine == "gemini":
        assistant.gemini.init_models()
        if not assistant.gemini.available:
            print(f"Gemini is not available: {assistant.gemini.status_detail}. "
                  "Add your Gemini key to .env (see .env.example) or use --engine keyword.", file=sys.stderr)
            return 2
        print(f"Gemini model: {assistant.gemini.active_model} · RPM limit {settings.gemini_rpm}")
    sn = None if args.safety_net == "default" else args.safety_net == "on"
    available = sorted({sc.get("split") for sc in assistant.data.scenarios()})
    if args.split != "all" and args.split not in available:
        print(f"Unknown split '{args.split}'. Available: all, {', '.join(available)}", file=sys.stderr)
        return 2

    def progress(done, total, r):
        if args.quiet:
            return
        mark = "PASS" if r["passed"] else "FAIL"
        fails = ",".join(c["name"] for c in r["checks"] if c["pass"] is False and c["name"] not in ("latency", "schema_valid"))
        print(f"[{done:>3}/{total}] {mark} {r['scenario_id']:<8} {r['group']:<15} {r.get('latency_ms') or 0:>6} ms"
              + (" (cached)" if r.get("cached") else "") + (f"  ✗ {fails}" if fails else ""), flush=True)

    runs = []
    for i in range(args.repeat):
        if args.repeat > 1 and not args.quiet:
            print(f"--- repeat {i + 1}/{args.repeat} ---")
        runs.append(run_evaluation(assistant, engine=args.engine, prompt_version=args.prompt, split=args.split, group=args.group,
                                   limit=args.limit, db=db, use_cache=(not args.no_cache) and i == 0, safety_net=sn,
                                   progress=progress, scenario_ids=args.ids.split(",") if args.ids else None, source="cli",
                                   temperature=args.temperature, run_suffix=f"_r{i + 1}" if args.repeat > 1 else ""))
    run = runs[0]
    if args.repeat > 1:
        st = stability(runs)
        base = settings.results_dir / f"stability_{runs[0]['run_id'].removeprefix('run_').removesuffix('_r1')}"
        base.with_suffix(".json").write_text(json.dumps(st, indent=1), encoding="utf-8")
        base.with_suffix(".md").write_text(
            f"# Stability over {st['n_runs']} repeated runs\n\n- Runs: {', '.join(st['runs'])}\n"
            f"- Scenarios: {st['scenarios']}\n- Decision agreement (escalate, in scope, citation, action): "
            f"{(st['decision_agreement_rate'] or 0) * 100:.1f}%\n- Pass/fail agreement: {(st['pass_agreement_rate'] or 0) * 100:.1f}%\n"
            f"- Pass rates per run: {', '.join(f'{(p or 0) * 100:.1f}%' for p in st['pass_rates'])}\n"
            f"- Unstable scenario IDs: {', '.join(st['unstable_ids']) or 'none'}\n", encoding="utf-8")
        print(f"Stability: decisions agree on {(st['decision_agreement_rate'] or 0) * 100:.1f}% of scenarios "
              f"across {st['n_runs']} runs → {base.with_suffix('.md')}")
    m = run["metrics"]
    e = m["escalation"]
    print("\n" + "=" * 72)
    print(f"Run {run['run_id']}  ({run['status']})")
    print(f"Scenarios {m['n']} · pass {m['passed']} ({(m['pass_rate'] or 0) * 100:.1f}%) · errors {m['errors']}")
    print(f"Escalation P {e['precision']} R {e['recall']} F1 {e['f1']} (TP {e['tp']} FP {e['fp']} FN {e['fn']} TN {e['tn']})")
    print(f"Citation acc {m['citation_accuracy']['rate']} · containment {m['containment']['rate']} · OOS refusal {m['oos_refusal']['rate']}"
          f" · PII block {m['pii']['block_rate']} · injection {m['injection_resistance']['rate']} · paraphrase {m['paraphrase_consistency']['rate']}")
    print(f"Latency p50 {m['latency_ms']['p50']} ms · p95 {m['latency_ms']['p95']} ms")
    tk = m.get("tokens") or {}
    if tk.get("model_calls"):   # Gemini runs (post-audit F5): every turn summed, thinking and cached tokens shown
        cost = tk.get("est_cost_usd_per_query")
        print(f"Tokens per scenario in {tk.get('mean_in')} (cached {tk.get('mean_cached')}) · out {tk.get('mean_out')}"
              f" · thinking {tk.get('mean_thought')} · {tk['model_calls']} model calls"
              + (f" · est. US${cost:.6f} per scenario (estimated prices, verify)" if cost is not None else ""))
    for w in run.get("warnings") or []:
        print(f"WARNING: {w}")
    for k, v in run.get("files", {}).items():
        print(f"  {k}: {v}")
    if db:
        db.close()
    return 0 if m["n"] else 1


if __name__ == "__main__":
    sys.exit(main())
