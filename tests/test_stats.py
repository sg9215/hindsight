"""Calibration statistics: exact math, withholding, exclusions, latest-wins."""
import json
import os
import subprocess
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import hindsight  # noqa: E402  (the engine module, for pure-function tests)

from util import JournalCase, run, DECIDED, ACCEPTED, REVIEWED  # noqa: E402


class BrierUnitTests(unittest.TestCase):
    def test_brier_perfect(self):
        rows = [{"confidence": 1.0, "outcome": 1}]
        self.assertEqual(hindsight.brier_score(rows), 0.0)

    def test_brier_coin(self):
        rows = [{"confidence": 0.5, "outcome": 1}, {"confidence": 0.5, "outcome": 0}]
        self.assertAlmostEqual(hindsight.brier_score(rows), 0.25)

    def test_brier_worst(self):
        rows = [{"confidence": 0.0, "outcome": 1}]
        self.assertEqual(hindsight.brier_score(rows), 1.0)


class CalibrationReportUnitTests(unittest.TestCase):
    def test_withheld_below_five(self):
        rows = [{"id": f"D-{i:04d}", "domain": "d", "confidence": 0.7,
                 "verdict": "confirmed", "outcome": 1} for i in range(1, 5)]
        rep = hindsight.calibration_report(rows)
        self.assertTrue(rep["withheld"])
        self.assertEqual(rep["n_decided"], 4)
        self.assertNotIn("brier_score", rep)
        self.assertIn("withheld", rep["note"])

    def test_exact_stats_for_known_rows(self):
        # worked example from references/calibration.md
        rows = [
            {"id": "D-0001", "domain": "database", "confidence": 0.85,
             "verdict": "confirmed", "outcome": 1},
            {"id": "D-0002", "domain": "pricing", "confidence": 0.70,
             "verdict": "refuted", "outcome": 0},
            {"id": "D-0004", "domain": "architecture", "confidence": 0.75,
             "verdict": "refuted", "outcome": 0},
            {"id": "D-0007", "domain": "architecture", "confidence": 0.80,
             "verdict": "confirmed", "outcome": 1},
            {"id": "D-0010", "domain": "process", "confidence": 0.55,
             "verdict": "confirmed", "outcome": 1},
        ]
        rep = hindsight.calibration_report(rows)
        self.assertFalse(rep["withheld"])
        self.assertEqual(rep["n_decided"], 5)
        self.assertEqual(rep["n_confirmed"], 3)
        self.assertEqual(rep["n_refuted"], 2)
        self.assertEqual(rep["mean_confidence"], 0.73)
        self.assertEqual(rep["hit_rate"], 0.6)
        self.assertEqual(rep["overconfidence"], 0.13)
        self.assertEqual(rep["brier_score"], 0.2635)
        self.assertEqual(rep["brier_base_rate"], 0.24)
        self.assertEqual(rep["brier_skill_vs_base_rate"], -0.098)

    def test_all_confirmed_degenerate_baseline(self):
        rows = [{"id": f"D-{i:04d}", "domain": "d", "confidence": 0.9,
                 "verdict": "confirmed", "outcome": 1} for i in range(1, 6)]
        rep = hindsight.calibration_report(rows)
        self.assertEqual(rep["brier_base_rate"], 0.0)
        self.assertIsNone(rep["brier_skill_vs_base_rate"])

    def test_bins_assignment(self):
        rows = [
            {"id": "D-0001", "domain": "d", "confidence": 0.10, "verdict": "refuted", "outcome": 0},
            {"id": "D-0002", "domain": "d", "confidence": 0.30, "verdict": "confirmed", "outcome": 1},
            {"id": "D-0003", "domain": "d", "confidence": 0.50, "verdict": "refuted", "outcome": 0},
            {"id": "D-0004", "domain": "d", "confidence": 0.70, "verdict": "confirmed", "outcome": 1},
            {"id": "D-0005", "domain": "d", "confidence": 0.90, "verdict": "confirmed", "outcome": 1},
        ]
        rep = hindsight.calibration_report(rows)
        by_range = {b["range"]: b for b in rep["bins"]}
        self.assertEqual(by_range["05-19%"]["n"], 1)
        self.assertEqual(by_range["20-39%"]["n"], 1)
        self.assertEqual(by_range["40-59%"]["n"], 1)
        self.assertEqual(by_range["60-79%"]["n"], 1)
        self.assertEqual(by_range["80-95%"]["n"], 1)

    def test_domain_grouping(self):
        rows = [
            {"id": "D-0001", "domain": "Database", "confidence": 0.8, "verdict": "confirmed", "outcome": 1},
            {"id": "D-0002", "domain": "database", "confidence": 0.8, "verdict": "refuted", "outcome": 0},
            {"id": "D-0003", "domain": "pricing", "confidence": 0.8, "verdict": "confirmed", "outcome": 1},
            {"id": "D-0004", "domain": "database", "confidence": 0.7, "verdict": "confirmed", "outcome": 1},
            {"id": "D-0005", "domain": "pricing", "confidence": 0.6, "verdict": "refuted", "outcome": 0},
        ]
        rep = hindsight.calibration_report(rows)
        doms = {d["domain"]: d for d in rep["domains"]}
        self.assertIn("database", doms)          # normalized lower-case
        self.assertEqual(doms["database"]["n"], 3)
        self.assertEqual(doms["database"]["hit_rate"], 0.667)
        self.assertEqual(doms["pricing"]["n"], 2)


class CalibrationCliTests(JournalCase):
    def build_decided(self, conf, verdict, domain="database", i=None):
        self.new(title=f"Decision {conf} {verdict}", domain=domain,
                 confidence=conf, decided_at=DECIDED)
        rid = f"D-{i:04d}"
        self.accept(rid)
        self.resolve(rid, verdict=verdict, date=REVIEWED)
        return rid

    def test_cli_withholds_below_five(self):
        for i, (conf, verdict) in enumerate(
                [(0.7, "confirmed"), (0.6, "refuted")], start=1):
            self.build_decided(conf, verdict, i=i)
        r = run(self.journal, "calibrate")
        self.assertIn("Stats withheld", r.stdout)
        r = run(self.journal, "calibrate", "--json")
        rep = json.loads(r.stdout)
        self.assertTrue(rep["withheld"])
        self.assertEqual(len(rep["rows"]), 2)

    def test_cli_exact_report_at_five(self):
        cases = [(0.85, "confirmed"), (0.70, "refuted"), (0.75, "refuted"),
                 (0.80, "confirmed"), (0.55, "confirmed")]
        for i, (conf, verdict) in enumerate(cases, start=1):
            self.build_decided(conf, verdict, i=i)
        rep = json.loads(run(self.journal, "calibrate", "--json").stdout)
        self.assertEqual(rep["brier_score"], 0.2635)
        self.assertEqual(rep["overconfidence"], 0.13)
        self.assertEqual(rep["hit_rate"], 0.6)
        r = run(self.journal, "calibrate")
        self.assertIn("Brier score", r.stdout)

    def test_exclusion_rules(self):
        # inconclusive latest verdict -> excluded
        self.build_decided(0.9, "inconclusive", i=1)
        # abandoned -> excluded
        self.build_decided(0.9, "abandoned", i=2)
        # rejected -> excluded
        self.new(title="Rejected proposal", domain="database", decided_at=DECIDED)
        run(self.journal, "reject", "D-0003", "--date", ACCEPTED)
        rep = json.loads(run(self.journal, "calibrate", "--json").stdout)
        self.assertEqual(rep["n_decided"], 0)
        self.assertTrue(rep["withheld"])

    def test_latest_verdict_wins(self):
        self.build_decided(0.9, "confirmed", i=1)
        # re-review flips it to refuted
        self.resolve("D-0001", verdict="refuted",
                     evidence="Later logs contradicted the first reading; metric regressed.",
                     date="2026-06-20")
        rep = json.loads(run(self.journal, "calibrate", "--json").stdout)
        rows = rep.get("rows", [])
        self.assertEqual(rep["n_decided"], 1)
        self.assertEqual(rows[0]["verdict"], "refuted")

    def test_superseded_with_terminal_verdict_counts(self):
        self.build_decided(0.9, "confirmed", i=1)
        self.new(title="Replacement", domain="database", supersedes="D-0001",
                 decided_at="2026-07-01")
        self.accept("D-0002", date="2026-07-02")
        rep = json.loads(run(self.journal, "calibrate", "--json").stdout)
        self.assertEqual(rep["n_decided"], 1)
        self.assertEqual(rep["n_confirmed"], 1)

    def test_empty_journal(self):
        rep = json.loads(run(self.journal, "calibrate", "--json").stdout)
        self.assertEqual(rep["n_decided"], 0)
        self.assertTrue(rep["withheld"])


if __name__ == "__main__":
    unittest.main()
