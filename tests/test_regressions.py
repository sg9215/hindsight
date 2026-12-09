"""Regressions: crash recovery, repair safety, reproducibility.

Every test here pins a behavior that was broken at some point during
development (or simulates a crash class the design must survive).
"""
import json
import os
import unittest

from util import JournalCase, run, DECIDED, ACCEPTED, REVIEWED


class CrashRecoveryTests(JournalCase):
    def build_chain(self):
        """A -> superseded by B; A also carries one review before that."""
        self.new()
        self.accept("D-0001")
        self.resolve("D-0001", date=REVIEWED)
        self.new(title="Managed Postgres", domain="database",
                 supersedes="D-0001", decided_at="2026-06-01")
        self.accept("D-0002", date="2026-06-02")

    def truncate_ledger(self, n):
        path = os.path.join(self.journal, "ledger.jsonl")
        lines = open(path, encoding="utf-8").read().splitlines(True)
        with open(path, "w", encoding="utf-8") as fh:
            fh.writelines(lines[:-n])

    def test_missing_tail_event_repaired(self):
        # REGRESSION: repair once appended the superseded event twice,
        # leaving the journal unvalidatable (double-emit bug, 2026-12-09).
        self.build_chain()
        self.truncate_ledger(1)          # drop superseded(D-0001)
        self.assertEqual(run(self.journal, "validate").returncode, 2)
        r = run(self.journal, "repair", "--apply", "--date", "2026-12-09")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("post-repair verification: clean", r.stdout)
        events = [e for e in self.ledger_lines()
                  if e["id"] == "D-0001" and e["event"] == "superseded"]
        self.assertEqual(len(events), 1)  # exactly one, not two
        self.validate("--strict")

    def test_missing_accepted_event_repaired(self):
        self.build_chain()
        self.truncate_ledger(2)          # drop accepted(D-0002)+superseded(D-0001)
        self.assertEqual(run(self.journal, "validate").returncode, 2)
        r = run(self.journal, "repair", "--apply", "--date", "2026-12-09")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.validate("--strict")

    def test_empty_ledger_rebuilds_everything(self):
        self.build_chain()
        with open(os.path.join(self.journal, "ledger.jsonl"), "w",
                  encoding="utf-8") as fh:
            fh.write("")
        r = run(self.journal, "repair", "--apply", "--date", "2026-12-09")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.validate("--strict")
        kinds = sorted(e["event"] for e in self.ledger_lines())
        self.assertEqual(kinds, ["accepted", "accepted", "resolved", "superseded"])

    def test_missing_supersedes_stamp_repaired(self):
        # crash between saving the new record and stamping the old one:
        # ledger lacks BOTH events, old record is still unstamped.
        self.build_chain()
        old = self.load("D-0001")
        old["status"] = "accepted"
        old["superseded_by"] = None
        self.write_record(old)
        path = os.path.join(self.journal, "ledger.jsonl")
        lines = open(path, encoding="utf-8").read().splitlines(True)
        # keep only accepted(D-0001) + resolved(D-0001); drop accepted(D-0002)
        # and superseded(D-0001)
        keep = [ln for ln in lines
                if json.loads(ln)["id"] == "D-0001"
                and json.loads(ln)["event"] in ("accepted", "resolved")]
        with open(path, "w", encoding="utf-8") as fh:
            fh.writelines(keep)
        self.assertEqual(run(self.journal, "validate").returncode, 2)
        r = run(self.journal, "repair", "--apply", "--date", "2026-12-09")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.load("D-0001")["superseded_by"], "D-0002")
        self.assertEqual(self.load("D-0001")["status"], "superseded")
        self.validate("--strict")

    def test_repair_dry_run_writes_nothing(self):
        self.build_chain()
        self.truncate_ledger(1)
        before = open(os.path.join(self.journal, "ledger.jsonl"),
                      encoding="utf-8").read()
        r = run(self.journal, "repair", "--date", "2026-12-09")
        self.assertEqual(r.returncode, 0)
        self.assertIn("dry run", r.stdout)
        after = open(os.path.join(self.journal, "ledger.jsonl"),
                     encoding="utf-8").read()
        self.assertEqual(before, after)

    def test_repair_refuses_divergence(self):
        # a duplicated superseded event (as produced by the old bug) cannot
        # be auto-repaired; the engine must say so instead of guessing.
        self.build_chain()
        path = os.path.join(self.journal, "ledger.jsonl")
        lines = open(path, encoding="utf-8").read().splitlines()
        dup = json.loads(lines[-1])
        lines.append(json.dumps(dup, sort_keys=True, separators=(",", ":")))
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("\n".join(lines) + "\n")
        r = run(self.journal, "repair", "--date", "2026-12-09")
        self.assertEqual(r.returncode, 2)
        self.assertIn("diverges", r.stderr)

    def test_repair_rejects_domain_mismatch_stamps(self):
        self.new()
        self.accept("D-0001")
        # hand-craft: B claims to supersede A but in a different domain
        rec_b = self.make_full_record(2, domain="pricing", supersedes="D-0001",
                                     status="accepted")
        self.write_record(rec_b)
        r = run(self.journal, "repair", "--date", "2026-12-09")
        self.assertEqual(r.returncode, 2)
        self.assertIn("domain", r.stderr)

    def test_repair_nothing_to_do(self):
        self.new()
        self.accept("D-0001")
        r = run(self.journal, "repair", "--date", "2026-12-09")
        self.assertIn("nothing to repair", r.stdout)


class ReproducibilityTests(JournalCase):
    def test_repeated_reports_identical(self):
        self.new()
        self.accept("D-0001")
        self.resolve("D-0001")
        outputs = []
        for _ in range(2):
            outputs.append(run(self.journal, "due", "--as-of",
                               "2026-12-01", "--json").stdout)
            outputs.append(run(self.journal, "calibrate", "--json").stdout)
        self.assertEqual(outputs[0], outputs[2])
        self.assertEqual(outputs[1], outputs[3])

    def test_repair_is_idempotent(self):
        self.new()
        self.accept("D-0001")
        with open(os.path.join(self.journal, "ledger.jsonl"), "w",
                  encoding="utf-8") as fh:
            fh.write("")
        run(self.journal, "repair", "--apply", "--date", "2026-12-09")
        first = open(os.path.join(self.journal, "ledger.jsonl"),
                     encoding="utf-8").read()
        r = run(self.journal, "repair", "--apply", "--date", "2026-12-09")
        self.assertIn("nothing to repair", r.stdout)
        second = open(os.path.join(self.journal, "ledger.jsonl"),
                      encoding="utf-8").read()
        self.assertEqual(first, second)


class StrictnessTests(JournalCase):
    def test_strict_escalates_warnings_to_failures(self):
        self.new()
        self.accept("D-0001")
        self.new(title="Contradiction", domain="database",
                 chosen="SQLite+LiteFS", decided_at="2026-05-01")
        self.accept("D-0002", date="2026-05-02")
        r = self.validate()
        self.assertEqual(r.returncode, 0)            # warning only
        self.assertIn("warning", r.stdout)
        r = self.validate("--strict", rc=2)          # strict: warning fails

    def test_validate_json_reports_findings(self):
        self.new()
        rec = self.load("D-0001")
        rec["status"] = "accepted"          # hand-flipped, no ledger event
        rec["review_due"] = "2026-04-10"    # consistent, so the finding that
        # surfaces is the missing ledger event, not a broken frozen rule
        self.write_record(rec)
        r = run(self.journal, "validate", "--json")
        data = json.loads(r.stdout)
        self.assertEqual(r.returncode, 2)
        self.assertTrue(any("missing" in f for f in data["errors"]))


if __name__ == "__main__":
    unittest.main()
