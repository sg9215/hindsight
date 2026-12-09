"""Shared helpers for the hindsight test suite (black-box CLI testing)."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ENGINE = os.path.join(REPO, "hindsight.py")
PY = sys.executable

# Fixed past dates: every test run happens after 2026-12, so these are
# always safely in the past for the not-in-the-future rules.
DECIDED = "2026-01-10"
ACCEPTED = "2026-01-11"
REVIEWED = "2026-04-15"


def run(journal, *args, timeout=60):
    cmd = [PY, ENGINE, "--journal", str(journal)] + [str(a) for a in args]
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)


class JournalCase(unittest.TestCase):
    """A temp journal, initialized, with helpers for the standard flows."""

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="hindsight-test-")
        self.addCleanup(shutil.rmtree, self.dir, ignore_errors=True)
        self.journal = os.path.join(self.dir, "j")
        r = run(self.journal, "init")
        self.assertEqual(r.returncode, 0, r.stderr)

    # -- convenience wrappers -------------------------------------------
    def new(self, *extra, title="Adopt PostgreSQL", domain="database",
            context="Traffic growing 3x per quarter; SQLite write locks.",
            decision="PostgreSQL 16 for new services.",
            options=(("PostgreSQL", "ACID, mature tooling", "ops burden"),
                     ("SQLite+LiteFS", "zero ops", "write contention")),
            chosen="PostgreSQL", confidence=0.7,
            expected="p99 write latency under 50ms in 90 days",
            horizon=90, decided_by="team", decided_at=DECIDED,
            supersedes=None, slug=None, rc=0):
        args = ["new", "--title", title, "--domain", domain]
        for key, value in (("--context", context), ("--decision", decision),
                           ("--chosen", chosen), ("--decided-by", decided_by),
                           ("--slug", slug), ("--supersedes", supersedes)):
            if value:
                args += [key, value]
        for name, pros, cons in options:
            args += ["--option", f"{name}|{pros}|{cons}"]
        if confidence is not None:
            args += ["--confidence", str(confidence)]
        if expected is not None:
            args += ["--expected", expected]
        if horizon is not None:
            args += ["--horizon-days", str(horizon)]
        if decided_at is not None:
            args += ["--decided-at", decided_at]
        args += list(extra)
        r = run(self.journal, *args)
        self.assertEqual(r.returncode, rc,
                         f"new rc={r.returncode}: {r.stderr or r.stdout}")
        return r

    def accept(self, rid, date=ACCEPTED, rc=0):
        r = run(self.journal, "accept", rid, "--date", date)
        self.assertEqual(r.returncode, rc,
                         f"accept {rid} rc={r.returncode}: {r.stderr or r.stdout}")
        return r

    def resolve(self, rid, verdict="confirmed",
                evidence="Grafana 90-day window: zero lock events, p99 31-41ms.",
                date=REVIEWED, rc=0, reviewed_by="human:alice"):
        args = ["resolve", rid, "--verdict", verdict, "--evidence", evidence,
                "--as-of", date]
        if reviewed_by:
            args += ["--reviewed-by", reviewed_by]
        r = run(self.journal, *args)
        self.assertEqual(r.returncode, rc,
                         f"resolve {rid} rc={r.returncode}: {r.stderr or r.stdout}")
        return r

    def validate(self, *extra, rc=0):
        r = run(self.journal, "validate", *extra)
        self.assertEqual(r.returncode, rc,
                         f"validate rc={r.returncode}: {r.stderr or r.stdout}")
        return r

    def load(self, rid):
        for name in os.listdir(os.path.join(self.journal, "decisions")):
            if name.startswith(rid + "-"):
                with open(os.path.join(self.journal, "decisions", name),
                          encoding="utf-8") as fh:
                    return json.load(fh)
        raise AssertionError(f"record {rid} not found")

    def path_of(self, rid):
        for name in os.listdir(os.path.join(self.journal, "decisions")):
            if name.startswith(rid + "-"):
                return os.path.join(self.journal, "decisions", name)
        raise AssertionError(f"record {rid} not found")

    def write_record(self, record):
        """Write a record dict to its canonical path (creates or overwrites)."""
        path = os.path.join(self.journal, "decisions",
                            f"{record['id']}-{record['slug']}.json")
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(record, fh, indent=2, sort_keys=True, ensure_ascii=False)

    def ledger_lines(self):
        with open(os.path.join(self.journal, "ledger.jsonl"), encoding="utf-8") as fh:
            text = fh.read()
        return [json.loads(ln) for ln in text.splitlines() if ln.strip()]

    def make_full_record(self, rid_no, **overrides):
        """Build a complete record dict for hand-written scenarios."""
        rec = {
            "schema": "hindsight/1", "id": f"D-{rid_no:04d}",
            "slug": overrides.pop("slug", f"record-{rid_no:04d}"),
            "title": overrides.pop("title", f"Decision {rid_no}"),
            "status": "proposed", "domain": "database",
            "decision": "Choose option A.",
            "context": "Standard context for testing purposes.",
            "options": [{"name": "option A", "pros": "good", "cons": "cost"},
                        {"name": "option B", "pros": "cheap", "cons": "risk"}],
            "chosen": "option A", "confidence": 0.7,
            "expected": "observable outcome within horizon",
            "horizon_days": 90, "decided_by": "team",
            "decided_at": DECIDED, "supersedes": None, "superseded_by": None,
            "consequences": [], "tags": [], "review_due": None, "reviews": [],
        }
        rec.update(overrides)
        return rec
