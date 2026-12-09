"""Validation: schema rules, ledger tamper detection, link consistency."""
import json
import os
import unittest

from util import JournalCase, run, DECIDED, ACCEPTED, REVIEWED


class SchemaValidationTests(JournalCase):
    def write_raw(self, name, text):
        with open(os.path.join(self.journal, "decisions", name), "w",
                  encoding="utf-8") as fh:
            fh.write(text)

    def test_malformed_json(self):
        self.write_raw("D-0001-bad.json", "{not json")
        r = run(self.journal, "validate")
        self.assertEqual(r.returncode, 2)
        self.assertIn("invalid JSON", r.stderr)

    def test_top_level_array(self):
        self.write_raw("D-0001-bad.json", "[1, 2, 3]")
        self.assertEqual(run(self.journal, "validate").returncode, 2)

    def test_unknown_top_level_field(self):
        rec = self.make_full_record(1)
        rec["surprise"] = "field"
        self.write_record(rec)
        r = run(self.journal, "validate")
        self.assertEqual(r.returncode, 2)
        self.assertIn("surprise", r.stderr)

    def test_wrong_schema_string(self):
        rec = self.make_full_record(1, schema="hindsight/2")
        self.write_record(rec)
        self.assertEqual(run(self.journal, "validate").returncode, 2)

    def test_nan_confidence_refused(self):
        # NaN/Infinity are not legal JSON; the parser rejects the constant.
        self.write_raw("D-0001-nan.json",
                       '{"schema": "hindsight/1", "id": "D-0001", "slug": "nan",'
                       ' "title": "t", "status": "proposed", "domain": "d",'
                       ' "decided_at": "2026-01-01", "confidence": NaN}')
        r = run(self.journal, "validate")
        self.assertEqual(r.returncode, 2)

    def test_boolean_confidence_refused(self):
        rec = self.make_full_record(1)
        rec["confidence"] = True
        self.write_record(rec)
        r = run(self.journal, "validate")
        self.assertEqual(r.returncode, 2)
        self.assertIn("confidence", r.stderr)

    def test_id_filename_mismatch(self):
        rec = self.make_full_record(1)
        with open(os.path.join(self.journal, "decisions", "D-0002-wrong.json"),
                  "w", encoding="utf-8") as fh:
            json.dump(rec, fh)
        r = run(self.journal, "validate")
        self.assertEqual(r.returncode, 2)
        self.assertIn("filename", r.stderr)

    def test_unexpected_file_in_decisions_dir(self):
        self.write_raw("notes.txt", "hello")
        r = run(self.journal, "validate")
        self.assertEqual(r.returncode, 2)
        self.assertIn("unexpected file", r.stderr)

    def test_duplicate_ids(self):
        rec1 = self.make_full_record(1, slug="one")
        rec2 = self.make_full_record(1, slug="two")
        self.write_record(rec1)
        self.write_record(rec2)
        r = run(self.journal, "validate")
        self.assertEqual(r.returncode, 2)
        self.assertIn("duplicate", r.stderr)

    def test_duplicate_slug_across_records(self):
        self.new()
        self.new(title="Other decision", domain="pricing", slug="adopt-postgresql",
                 rc=2)  # refused at write time
        # and detect it if it arrives by hand
        rec = self.make_full_record(2, slug="adopt-postgresql")
        self.write_record(rec)
        r = run(self.journal, "validate")
        self.assertEqual(r.returncode, 2)
        self.assertIn("duplicate slug", r.stdout + r.stderr)

    def test_oversized_record_file(self):
        rec = self.make_full_record(1)
        rec["context"] = "x" * 1_100_000
        self.write_record(rec)
        r = run(self.journal, "validate")
        self.assertEqual(r.returncode, 1)  # EngineError: over size limit

    def test_deeply_nested_json(self):
        payload = "[" * 4000 + "]" * 4000
        self.write_raw("D-0001-deep.json", payload)
        r = run(self.journal, "validate")
        self.assertEqual(r.returncode, 2)

    def test_review_unknown_field(self):
        rec = self.make_full_record(1)
        rec["reviews"] = [{"reviewed_at": REVIEWED, "verdict": "confirmed",
                           "evidence": "evidence text long enough", "bogus": 1}]
        self.write_record(rec)
        r = run(self.journal, "validate")
        self.assertEqual(r.returncode, 2)
        self.assertIn("bogus", r.stderr)

    def test_review_bad_verdict(self):
        rec = self.make_full_record(1)
        rec["reviews"] = [{"reviewed_at": REVIEWED, "verdict": "maybe",
                           "evidence": "evidence text long enough"}]
        self.write_record(rec)
        self.assertEqual(run(self.journal, "validate").returncode, 2)

    def test_multiline_title_refused(self):
        rec = self.make_full_record(1, title="line one\nline two")
        self.write_record(rec)
        self.assertEqual(run(self.journal, "validate").returncode, 2)

    def test_frozen_record_missing_fields(self):
        rec = self.make_full_record(1, status="accepted")
        rec["context"] = None
        self.write_record(rec)
        r = run(self.journal, "validate")
        self.assertEqual(r.returncode, 2)
        self.assertIn("context", r.stdout + r.stderr)


class TamperTests(JournalCase):
    """The ledger must catch silent edits of frozen records."""

    def setUp(self):
        super().setUp()
        self.new()
        self.accept("D-0001")
        self.resolve("D-0001")

    def test_edit_context_of_frozen_record(self):
        rec = self.load("D-0001")
        rec["context"] = "Rewritten history: we never liked transactions."
        self.write_record(rec)
        r = run(self.journal, "validate")
        self.assertEqual(r.returncode, 2)
        self.assertIn("fingerprint mismatch", r.stdout + r.stderr)

    def test_edit_review_evidence(self):
        rec = self.load("D-0001")
        rec["reviews"][0]["evidence"] = "Everything is fine, trust me."
        self.write_record(rec)
        r = run(self.journal, "validate")
        self.assertEqual(r.returncode, 2)

    def test_mutate_frozen_record_via_engine_refused(self):
        r = run(self.journal, "new", "--title", "x", "--domain", "database")
        # engine never offers an edit path; the only mutations are the
        # ledgered ones. Simulate an out-of-band flip instead:
        rec = self.load("D-0001")
        rec["status"] = "rejected"
        self.write_record(rec)
        r = run(self.journal, "validate")
        self.assertEqual(r.returncode, 2)

    def test_ledger_hash_flip(self):
        path = os.path.join(self.journal, "ledger.jsonl")
        lines = open(path, encoding="utf-8").read().splitlines()
        first = json.loads(lines[0])
        first["record_sha256"] = ("0" * 64)
        lines[0] = json.dumps(first, sort_keys=True, separators=(",", ":"))
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("\n".join(lines) + "\n")
        r = run(self.journal, "validate")
        self.assertEqual(r.returncode, 2)

    def test_ledger_line_deleted(self):
        path = os.path.join(self.journal, "ledger.jsonl")
        lines = open(path, encoding="utf-8").read().splitlines()
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("\n".join(lines[:-1]) + "\n")
        r = run(self.journal, "validate")
        self.assertEqual(r.returncode, 2)
        self.assertIn("missing", r.stdout + r.stderr)

    def test_ledger_lines_reordered(self):
        path = os.path.join(self.journal, "ledger.jsonl")
        lines = open(path, encoding="utf-8").read().splitlines()
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("\n".join(lines[::-1]) + "\n")
        r = run(self.journal, "validate")
        self.assertEqual(r.returncode, 2)

    def test_ledger_event_date_edited(self):
        path = os.path.join(self.journal, "ledger.jsonl")
        lines = open(path, encoding="utf-8").read().splitlines()
        ev = json.loads(lines[0])
        ev["date"] = "2030-01-01"
        lines[0] = json.dumps(ev, sort_keys=True, separators=(",", ":"))
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("\n".join(lines) + "\n")
        self.assertEqual(run(self.journal, "validate").returncode, 2)

    def test_extra_handcrafted_ledger_event(self):
        path = os.path.join(self.journal, "ledger.jsonl")
        lines = open(path, encoding="utf-8").read().splitlines()
        ev = json.loads(lines[-1])
        ev["event"] = "resolved"
        ev["verdict"] = "refuted"
        lines.append(json.dumps(ev, sort_keys=True, separators=(",", ":")))
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("\n".join(lines) + "\n")
        r = run(self.journal, "validate")
        self.assertEqual(r.returncode, 2)

    def test_mutation_refuses_when_ledger_broken(self):
        # corrupt the hash chain itself, then try a legal resolve: refused
        path = os.path.join(self.journal, "ledger.jsonl")
        lines = open(path, encoding="utf-8").read().splitlines()
        first = json.loads(lines[0])
        first["prev"] = "f" * 64       # chain no longer starts at null
        lines[0] = json.dumps(first, sort_keys=True, separators=(",", ":"))
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("\n".join(lines) + "\n")
        r = run(self.journal, "resolve", "D-0001", "--verdict", "refuted",
                "--evidence", "later evidence emerged in the logs",
                "--as-of", REVIEWED)
        self.assertEqual(r.returncode, 2)
        self.assertIn("refusing to append", r.stderr)


class LinkConsistencyTests(JournalCase):
    def test_supersedes_missing_target(self):
        rec = self.make_full_record(1, status="accepted", supersedes="D-9999",
                                    review_due="2026-04-10")
        self.write_record(rec)
        r = run(self.journal, "validate")
        self.assertEqual(r.returncode, 2)
        self.assertIn("supersedes missing", r.stdout + r.stderr)

    def test_broken_backlink(self):
        rec_a = self.make_full_record(1, status="accepted", review_due="2026-04-10")
        rec_b = self.make_full_record(2, status="accepted", supersedes="D-0001",
                                      review_due="2026-04-10")
        # A never got stamped:
        self.write_record(rec_a)
        self.write_record(rec_b)
        r = run(self.journal, "validate")
        self.assertEqual(r.returncode, 2)
        self.assertIn("not superseded by", r.stdout + r.stderr)

    def test_supersedes_cycle(self):
        rec_a = self.make_full_record(1, supersedes="D-0002")
        rec_b = self.make_full_record(2, supersedes="D-0001")
        self.write_record(rec_a)
        self.write_record(rec_b)
        r = run(self.journal, "validate")
        self.assertEqual(r.returncode, 2)
        self.assertIn("cycle", r.stdout + r.stderr)

    def test_proposed_with_superseded_by_flagged(self):
        rec = self.make_full_record(1, superseded_by="D-0002")
        self.write_record(rec)
        r = run(self.journal, "validate")
        self.assertEqual(r.returncode, 2)
        self.assertIn("superseded_by", r.stdout + r.stderr)

    def test_future_decided_at_on_frozen_record(self):
        rec = self.make_full_record(1, status="accepted",
                                    decided_at="2999-01-01",
                                    review_due="2999-04-10")
        self.write_record(rec)
        r = run(self.journal, "validate")
        self.assertEqual(r.returncode, 2)
        self.assertIn("future", r.stdout + r.stderr)

    def test_review_before_decided_flagged(self):
        rec = self.make_full_record(
            1, status="accepted", review_due="2026-04-10",
            reviews=[{"reviewed_at": "2026-01-09", "verdict": "confirmed",
                      "evidence": "evidence that predates the decision"}])
        self.write_record(rec)
        r = run(self.journal, "validate")
        self.assertEqual(r.returncode, 2)
        self.assertIn("precedes decided_at", r.stdout + r.stderr)


class ExitCodeTests(JournalCase):
    def test_exit_codes(self):
        self.assertEqual(run(self.journal, "validate").returncode, 0)
        self.new()
        self.assertEqual(run(self.journal, "validate").returncode, 0)
        r = run(self.journal, "accept", "D-9999")
        self.assertEqual(r.returncode, 2)     # validation error
        r = run(self.journal, "show", "D-9999")
        self.assertEqual(r.returncode, 2)
        r = run(os.path.join(self.dir, "nope"), "validate")
        self.assertEqual(r.returncode, 1)     # usage / IO error


if __name__ == "__main__":
    unittest.main()
