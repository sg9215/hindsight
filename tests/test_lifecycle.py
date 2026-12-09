"""Lifecycle: init, draft, accept, reject, resolve, supersede, due, index."""
import json
import os
import unittest

from util import JournalCase, run, DECIDED, ACCEPTED, REVIEWED


class InitTests(JournalCase):
    def test_init_creates_structure(self):
        for sub in ("decisions", "templates"):
            self.assertTrue(os.path.isdir(os.path.join(self.journal, sub)))
        self.assertTrue(os.path.isfile(os.path.join(self.journal, "ledger.jsonl")))
        tmpl = os.path.join(self.journal, "templates", "decision-template.json")
        self.assertTrue(os.path.isfile(tmpl))
        with open(tmpl, encoding="utf-8") as fh:
            self.assertEqual(json.load(fh)["schema"], "hindsight/1")

    def test_init_refuses_nonempty_dir(self):
        r = run(self.journal, "init")
        self.assertEqual(r.returncode, 1)
        self.assertIn("not empty", r.stderr)

    def test_commands_refuse_uninitialized_dir(self):
        empty = os.path.join(self.dir, "nope")
        r = run(empty, "validate")
        self.assertEqual(r.returncode, 1)
        self.assertIn("init", r.stderr)


class DraftTests(JournalCase):
    def test_new_creates_proposed_record(self):
        self.new()
        rec = self.load("D-0001")
        self.assertEqual(rec["status"], "proposed")
        self.assertEqual(rec["id"], "D-0001")
        self.assertEqual(rec["slug"], "adopt-postgresql")
        self.assertIsNone(rec["review_due"])

    def test_new_assigns_sequential_ids(self):
        self.new()
        self.new(title="Second decision", domain="pricing")
        self.assertEqual(self.load("D-0002")["id"], "D-0002")

    def test_new_slug_can_be_overridden(self):
        self.new(slug="custom-slug")
        self.assertEqual(self.load("D-0001")["slug"], "custom-slug")

    def test_new_rejects_invalid_slug(self):
        r = run(self.journal, "new", "--title", "x", "--domain", "d",
                "--slug", "Bad_Slug")
        self.assertEqual(r.returncode, 2)

    def test_new_rejects_duplicate_slug(self):
        self.new()
        r = run(self.journal, "new", "--title", "Adopt PostgreSQL",
                "--domain", "database")
        self.assertEqual(r.returncode, 2)
        self.assertIn("slug", r.stderr)

    def test_new_rejects_future_decided_at(self):
        r = run(self.journal, "new", "--title", "x", "--domain", "d",
                "--decided-at", "2999-01-01")
        self.assertEqual(r.returncode, 2)
        self.assertIn("future", r.stderr)

    def test_new_rejects_bad_date(self):
        r = run(self.journal, "new", "--title", "x", "--domain", "d",
                "--decided-at", "2026-02-30")
        self.assertEqual(r.returncode, 2)

    def test_new_rejects_bad_actor(self):
        r = run(self.journal, "new", "--title", "x", "--domain", "d",
                "--decided-by", "wizard")
        self.assertEqual(r.returncode, 2)
        self.assertIn("must look like", r.stderr)

    def test_draft_is_editable_without_ledger_events(self):
        self.new()
        self.assertEqual(self.ledger_lines(), [])
        rec = self.load("D-0001")
        rec["context"] = "Rewritten while still a draft - that is allowed."
        self.write_record(rec)
        self.validate()


class AcceptTests(JournalCase):
    def test_accept_freezes_and_computes_review_due(self):
        self.new()
        self.accept("D-0001")
        rec = self.load("D-0001")
        self.assertEqual(rec["status"], "accepted")
        self.assertEqual(rec["review_due"], "2026-04-10")  # 2026-01-10 + 90d
        events = self.ledger_lines()
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["event"], "accepted")

    def test_accept_review_due_leap_year(self):
        self.new(decided_at="2024-02-28", horizon=2)
        self.accept("D-0001")
        self.assertEqual(self.load("D-0001")["review_due"], "2024-03-01")

    def test_accept_requires_context(self):
        self.new(context=None and "")
        r = run(self.journal, "accept", "D-0001")
        self.assertEqual(r.returncode, 2)
        self.assertIn("context", r.stderr)

    def test_accept_requires_decided_by(self):
        self.new(decided_by=None and "")
        r = run(self.journal, "accept", "D-0001")
        self.assertEqual(r.returncode, 2)
        self.assertIn("decided_by", r.stderr)

    def test_accept_requires_two_options(self):
        self.new(options=(("only option", "pros", "cons"),))
        r = run(self.journal, "accept", "D-0001")
        self.assertEqual(r.returncode, 2)
        self.assertIn("options", r.stderr)

    def test_accept_chosen_must_match_an_option(self):
        self.new(chosen="NotAnOption")
        r = run(self.journal, "accept", "D-0001")
        self.assertEqual(r.returncode, 2)
        self.assertIn("chosen", r.stderr)

    def test_accept_confidence_bounds(self):
        for bad in ("1.0", "0.99", "0.04", "0.0"):
            self.new(confidence=bad, rc=2)
        self.new(confidence=0.95)
        self.accept("D-0001")
        self.new(confidence=0.05, title="Lower bound", domain="pricing")
        self.accept("D-0002")

    def test_accept_horizon_bounds(self):
        self.new(horizon=0, rc=2)
        self.new(horizon=4000, rc=2)
        self.new(horizon=3650)
        self.accept("D-0001")

    def test_accept_twice_refused(self):
        self.new()
        self.accept("D-0001")
        r = run(self.journal, "accept", "D-0001")
        self.assertEqual(r.returncode, 2)
        self.assertIn("only proposed", r.stderr)

    def test_accept_date_before_decided_refused(self):
        self.new()
        r = run(self.journal, "accept", "D-0001", "--date", "2026-01-09")
        self.assertEqual(r.returncode, 2)

    def test_accept_missing_record(self):
        r = run(self.journal, "accept", "D-0009")
        self.assertEqual(r.returncode, 2)


class RejectTests(JournalCase):
    def test_reject_freezes_with_chosen_null(self):
        self.new()
        r = run(self.journal, "reject", "D-0001", "--date", ACCEPTED)
        self.assertEqual(r.returncode, 0)
        rec = self.load("D-0001")
        self.assertEqual(rec["status"], "rejected")
        self.assertIsNone(rec["chosen"])
        self.assertIsNone(rec["review_due"])
        self.assertEqual(self.ledger_lines()[0]["event"], "rejected")

    def test_reject_keeps_historical_confidence(self):
        self.new(confidence=0.55)
        run(self.journal, "reject", "D-0001", "--date", ACCEPTED)
        self.assertEqual(self.load("D-0001")["confidence"], 0.55)

    def test_rejected_record_cannot_be_resolved(self):
        self.new()
        run(self.journal, "reject", "D-0001", "--date", ACCEPTED)
        r = run(self.journal, "resolve", "D-0001", "--verdict", "confirmed",
                "--evidence", "some real evidence text", "--as-of", REVIEWED)
        self.assertEqual(r.returncode, 2)

    def test_rejecting_a_draft_drops_its_supersedes_link(self):
        # rejecting a supersede-carrying draft is allowed: the option was NOT
        # taken, so the link is dropped and the old record stays active.
        self.new()
        self.accept("D-0001")
        self.new(title="Replacement", domain="database", supersedes="D-0001")
        r = run(self.journal, "reject", "D-0002", "--date", ACCEPTED)
        self.assertEqual(r.returncode, 0)
        rec = self.load("D-0002")
        self.assertEqual(rec["status"], "rejected")
        self.assertIsNone(rec["supersedes"])
        self.assertIsNone(self.load("D-0001")["superseded_by"])
        self.assertEqual(self.load("D-0001")["status"], "accepted")
        self.validate()

    def test_reject_only_from_proposed(self):
        self.new()
        self.accept("D-0001")
        r = run(self.journal, "reject", "D-0001", "--date", ACCEPTED)
        self.assertEqual(r.returncode, 2)


class ResolveTests(JournalCase):
    def setUp(self):
        super().setUp()
        self.new()
        self.accept("D-0001")

    def test_resolve_appends_review(self):
        self.resolve("D-0001")
        rec = self.load("D-0001")
        self.assertEqual(len(rec["reviews"]), 1)
        self.assertEqual(rec["reviews"][0]["verdict"], "confirmed")
        self.assertEqual(self.ledger_lines()[-1]["event"], "resolved")

    def test_resolve_requires_real_evidence(self):
        r = run(self.journal, "resolve", "D-0001", "--verdict", "confirmed",
                "--evidence", "short")
        self.assertEqual(r.returncode, 2)

    def test_resolve_rejects_bad_verdict(self):
        r = run(self.journal, "resolve", "D-0001", "--verdict", "maybe",
                "--evidence", "some real evidence text")
        self.assertEqual(r.returncode, 2)

    def test_resolve_refuses_future_review(self):
        r = run(self.journal, "resolve", "D-0001", "--verdict", "confirmed",
                "--evidence", "some real evidence text", "--as-of", "2999-01-01")
        self.assertEqual(r.returncode, 2)
        self.assertIn("future", r.stderr)

    def test_resolve_refuses_review_before_decision(self):
        r = run(self.journal, "resolve", "D-0001", "--verdict", "confirmed",
                "--evidence", "some real evidence text", "--as-of", "2026-01-09")
        self.assertEqual(r.returncode, 2)

    def test_resolve_on_proposed_refused(self):
        self.new(title="Another draft", domain="pricing")
        r = run(self.journal, "resolve", "D-0002", "--verdict", "confirmed",
                "--evidence", "some real evidence text", "--as-of", REVIEWED)
        self.assertEqual(r.returncode, 2)

    def test_multiple_reviews_latest_wins_for_stats(self):
        self.resolve("D-0001", verdict="confirmed")
        self.resolve("D-0001", verdict="inconclusive",
                     evidence="New data contradicts the earlier reading; retry in 30 days.")
        rec = self.load("D-0001")
        self.assertEqual(len(rec["reviews"]), 2)
        self.assertEqual(rec["reviews"][-1]["verdict"], "inconclusive")


class SupersedeTests(JournalCase):
    def test_supersede_links_both_directions(self):
        self.new()
        self.accept("D-0001")
        self.new(title="Managed Postgres", domain="database",
                 supersedes="D-0001", confidence=0.8)
        self.accept("D-0002")
        old, new = self.load("D-0001"), self.load("D-0002")
        self.assertEqual(old["status"], "superseded")
        self.assertEqual(old["superseded_by"], "D-0002")
        self.assertEqual(new["supersedes"], "D-0001")
        events = [e["event"] for e in self.ledger_lines()]
        self.assertEqual(events, ["accepted", "accepted", "superseded"])
        self.validate()

    def test_supersede_requires_same_domain(self):
        self.new()
        self.accept("D-0001")
        self.new(title="Managed Postgres", domain="pricing", supersedes="D-0001")
        r = run(self.journal, "accept", "D-0002")
        self.assertEqual(r.returncode, 2)
        self.assertIn("domain", r.stderr)

    def test_supersede_requires_accepted_target(self):
        self.new()
        self.new(title="Second", domain="database", supersedes="D-0001")
        r = run(self.journal, "accept", "D-0002")
        self.assertEqual(r.returncode, 2)

    def test_supersede_cannot_chain_twice(self):
        self.new()
        self.accept("D-0001")
        self.new(title="Second", domain="database", supersedes="D-0001")
        self.accept("D-0002")
        self.new(title="Third", domain="database", supersedes="D-0001")
        r = run(self.journal, "accept", "D-0003")
        self.assertEqual(r.returncode, 2)
        self.assertIn("can only supersede", r.stderr)

    def test_three_level_chain(self):
        self.new()
        self.accept("D-0001")
        self.new(title="Second", domain="database", supersedes="D-0001")
        self.accept("D-0002")
        self.new(title="Third", domain="database", supersedes="D-0002")
        self.accept("D-0003")
        self.assertEqual(self.load("D-0001")["superseded_by"], "D-0002")
        self.assertEqual(self.load("D-0002")["superseded_by"], "D-0003")
        self.assertEqual(self.load("D-0003")["supersedes"], "D-0002")
        self.validate()

    def test_resolve_allowed_on_superseded_record(self):
        self.new()
        self.accept("D-0001")
        self.new(title="Second", domain="database", supersedes="D-0001")
        self.accept("D-0002")
        self.resolve("D-0001", verdict="refuted",
                     evidence="The old path underperformed before replacement: p99 grew to 210ms.")
        self.validate()


class DueAndReportsTests(JournalCase):
    def test_due_lists_live_records_past_horizon(self):
        self.new()
        self.accept("D-0001")
        r = run(self.journal, "due", "--as-of", "2026-12-01")
        self.assertEqual(r.returncode, 0)
        self.assertIn("D-0001", r.stdout)

    def test_due_excludes_records_not_yet_due(self):
        self.new()
        self.accept("D-0001")
        r = run(self.journal, "due", "--as-of", "2026-01-12")
        self.assertIn("no outcome reviews due", r.stdout)

    def test_due_excludes_terminal_verdicts(self):
        self.new()
        self.accept("D-0001")
        self.resolve("D-0001")
        r = run(self.journal, "due", "--as-of", "2026-12-01")
        self.assertIn("no outcome reviews due", r.stdout)

    def test_due_keeps_inconclusive_live(self):
        self.new()
        self.accept("D-0001")
        self.resolve("D-0001", verdict="inconclusive",
                     evidence="Only 20 of 90 days elapsed; metrics inconclusive so far.")
        r = run(self.journal, "due", "--as-of", "2026-12-01")
        self.assertIn("D-0001", r.stdout)

    def test_due_json_shape(self):
        self.new()
        self.accept("D-0001")
        r = run(self.journal, "due", "--as-of", "2026-12-01", "--json")
        data = json.loads(r.stdout)
        self.assertIsInstance(data, list)
        self.assertEqual(data[0]["id"], "D-0001")
        self.assertEqual(data[0]["days_overdue"], 235)  # 2026-04-10 -> 2026-12-01

    def test_due_rejects_future_as_of(self):
        r = run(self.journal, "due", "--as-of", "2999-01-01")
        self.assertEqual(r.returncode, 2)

    def test_conflict_detection_and_resolution(self):
        self.new()
        self.accept("D-0001")
        self.new(title="Stay on SQLite", domain="database", chosen="SQLite+LiteFS")
        self.accept("D-0002")
        r = run(self.journal, "conflicts")
        self.assertIn("D-0001", r.stdout)
        self.assertIn("D-0002", r.stdout)
        # resolve by superseding
        self.new(title="Postgres confirmed", domain="database", supersedes="D-0002")
        self.accept("D-0003")
        r = run(self.journal, "conflicts")
        self.assertIn("no conflicting active decisions", r.stdout)

    def test_conflicts_json(self):
        self.new()
        self.accept("D-0001")
        self.new(title="Stay on SQLite", domain="database", chosen="SQLite+LiteFS")
        self.accept("D-0002")
        data = json.loads(run(self.journal, "conflicts", "--json").stdout)
        self.assertEqual(len(data), 1)
        self.assertEqual(data[0]["domain"], "database")

    def test_index_writes_markdown(self):
        self.new()
        self.accept("D-0001")
        self.resolve("D-0001")
        r = run(self.journal, "index", "--as-of", "2026-12-01")
        self.assertEqual(r.returncode, 0)
        with open(os.path.join(self.journal, "INDEX.md"), encoding="utf-8") as fh:
            text = fh.read()
        self.assertIn("Adopt PostgreSQL", text)
        self.assertIn("D-0001", text)
        self.assertIn("confirmed", text)

    def test_show_prints_record_card(self):
        self.new()
        self.accept("D-0001")
        r = run(self.journal, "show", "D-0001")
        self.assertIn("Adopt PostgreSQL", r.stdout)
        self.assertIn("## Expected outcome", r.stdout)

    def test_validate_clean(self):
        self.new()
        self.accept("D-0001")
        self.resolve("D-0001")
        self.validate()


class DeterminismTests(JournalCase):
    def test_index_is_byte_reproducible(self):
        self.new()
        self.accept("D-0001")
        run(self.journal, "index", "--as-of", "2026-12-01")
        first = open(os.path.join(self.journal, "INDEX.md"),
                     encoding="utf-8").read()
        run(self.journal, "index", "--as-of", "2026-12-01")
        second = open(os.path.join(self.journal, "INDEX.md"),
                      encoding="utf-8").read()
        self.assertEqual(first, second)


if __name__ == "__main__":
    unittest.main()
