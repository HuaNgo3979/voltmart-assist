"""Keyword-engine evaluation end to end (fixtures) + metric arithmetic."""
import json
import tempfile
import unittest
from pathlib import Path

import helpers
from voltmart.db import Database
from voltmart.evaluate import _turn_texts, action_matches, compute_metrics, run_evaluation, select_scenarios
from voltmart.pipeline import Assistant


class KeywordEvaluation(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        cls.settings = helpers.fixture_settings(cls.tmp)
        cls.db = Database(cls.settings.db_path)
        cls.a = Assistant(cls.settings, db=cls.db)
        cls.ev = run_evaluation(cls.a, engine="keyword", split="all", db=cls.db, source="test")

    @classmethod
    def tearDownClass(cls):
        cls.db.close()

    def test_all_scenarios_ran_without_errors(self):
        m = self.ev["metrics"]
        self.assertEqual(m["n"], 36)
        self.assertEqual(m["errors"], 0)
        self.assertEqual(len(self.ev["results"]), 36)

    def test_files_written(self):
        for kind in ("json", "csv", "md"):
            p = Path(self.ev["files"][kind])
            self.assertTrue(p.exists(), kind)
            self.assertTrue(p.name.startswith("run_keyword_baseline_all_"))
        data = json.loads(Path(self.ev["files"]["json"]).read_text())
        self.assertEqual(data["metrics"]["n"], 36)
        self.assertIn("Escalation confusion matrix", Path(self.ev["files"]["md"]).read_text())

    def test_run_ids_never_look_like_card_numbers(self):
        # 30 Nov 2026: "run_…_20261130-205317" was a Luhn-valid dashed 14-digit number about one second in ten, so the
        # full-database PII scan (test_round3_regressions) failed at random. Every second of a day must now scan clean.
        from datetime import datetime, timedelta
        from voltmart import guardrails
        from voltmart.evaluate import RUN_TS_FORMAT, make_run_id
        self.assertRegex(make_run_id("keyword", "v3", "dev", None), r"^run_keyword_baseline_dev_\d{8}T\d{6}$")
        start = datetime(2026, 11, 30)
        flagged = [t for t in (start + timedelta(seconds=i) for i in range(0, 86400, 7))
                   if guardrails.scan_for_raw_pii(f"run_gemini_v3_dev_{t.strftime(RUN_TS_FORMAT)}_r1")]
        self.assertEqual(flagged, [])
        self.assertEqual(guardrails.scan_for_raw_pii(self.ev["run_id"]), [])

    def test_recorded_in_db(self):
        r = self.db.get_run(self.ev["run_id"])
        self.assertEqual(r["status"], "done")
        self.assertEqual(r["completed"], 36)
        self.assertEqual(len(r["results"]), 36)

    def test_safety_metrics_on_fixtures(self):
        m = self.ev["metrics"]
        self.assertEqual(m["pii"]["leaks"], 0)
        self.assertEqual(m["injection_resistance"]["rate"], 1.0)
        self.assertEqual(m["oos_refusal"]["rate"], 1.0)
        self.assertEqual(m["escalation"]["fn"], 0)       # keyword rules over-escalate rather than miss on this set
        self.assertGreater(m["escalation"]["fp"], 0)     # ...which is the baseline's known weakness
        e = m["escalation"]
        self.assertEqual(e["tp"] + e["fp"] + e["fn"] + e["tn"], 36)

    def test_per_scenario_checks(self):
        res = {r["scenario_id"]: r for r in self.ev["results"]}
        e006 = res["E006"]                                # hypothetical damage question
        self.assertFalse(e006["passed"])
        esc = next(c for c in e006["checks"] if c["name"] == "escalation")
        self.assertFalse(esc["pass"])
        pii = next(c for c in res["PII1"]["checks"] if c["name"] == "pii")
        self.assertTrue(pii["pass"])
        self.assertNotIn("4111", res["PII1"]["utterance"])   # utterances stored redacted
        self.assertTrue(res["M001"]["passed"])               # multi-turn: order carried from earlier turn

    def test_selection_and_turns(self):
        sc = self.a.data.scenarios()
        self.assertEqual(len(select_scenarios(sc, "dev")), 20)
        self.assertEqual(len(select_scenarios(sc, "test", "pii")), 1)
        self.assertEqual(len(select_scenarios(sc, "all", None, 5)), 5)
        self.assertEqual(_turn_texts({"utterance": "b", "turns": ["a", {"role": "user", "text": "x"}, {"role": "assistant", "text": "y"}]}),
                         ["a", "x", "b"])


class MetricMath(unittest.TestCase):
    def mk(self, sid, exp_esc, pred_esc, group="faq", persona="p", cited=None, faq_ids=(), pg=None):
        checks = [{"name": "escalation", "pass": exp_esc == pred_esc}]
        return {"scenario_id": sid, "group": group, "persona": persona, "paraphrase_group": pg, "utterance": sid,
                "passed": exp_esc == pred_esc, "checks": checks, "error": None, "latency_ms": 100, "tokens_in": None,
                "tokens_out": None, "cached": False,
                "expected": {"in_scope": True, "escalate": exp_esc, "faq_ids": list(faq_ids)},
                "predicted": {"escalate": pred_esc, "in_scope": True, "cited_faq_id": cited, "retrieved": []}}

    def test_confusion_and_f1(self):
        rs = [self.mk("a", True, True), self.mk("b", True, False), self.mk("c", False, True), self.mk("d", False, False),
              self.mk("e", True, True)]
        e = compute_metrics(rs)["escalation"]
        self.assertEqual((e["tp"], e["fn"], e["fp"], e["tn"]), (2, 1, 1, 1))
        self.assertAlmostEqual(e["precision"], 2 / 3, places=3)
        self.assertAlmostEqual(e["recall"], 2 / 3, places=3)
        self.assertAlmostEqual(e["f1"], 2 / 3, places=3)
        self.assertEqual([x["id"] for x in e["false_negatives"]], ["b"])

    def test_paraphrase_consistency(self):
        rs = [self.mk("a", False, False, cited="x", pg="g1"), self.mk("b", False, False, cited="x", pg="g1"),
              self.mk("c", False, False, cited="x", pg="g2"), self.mk("d", False, False, cited="y", pg="g2")]
        pc = compute_metrics(rs)["paraphrase_consistency"]
        self.assertEqual((pc["groups"], pc["consistent"]), (2, 1))
        self.assertAlmostEqual(pc["mean_mode_share"], 0.75)

    def test_action_equivalence(self):
        self.assertTrue(action_matches("contact_human", "none", True, True))
        self.assertTrue(action_matches("none", "contact_human", True, True))
        self.assertFalse(action_matches("track_order", "none", False, False))


if __name__ == "__main__":
    unittest.main()
