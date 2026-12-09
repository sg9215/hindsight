#!/usr/bin/env python3
"""hindsight - a decision journal for AI agents that comes back for the verdict.

Records decisions as immutable, schema-validated JSON files (ADR-style),
freezes them into a hash-chained tamper-evident ledger, tracks when each
decision's outcome review is due, records verdicts with evidence, and
scores the journal's calibration (Brier score, confidence bins,
overconfidence) so overconfident judgment becomes visible.

Design rules:
  - stdlib only, zero dependencies, no network, no dynamic execution
  - bounded inputs everywhere, atomic writes, symlink refusal
  - accepted records are immutable except status->superseded and
    appended reviews; every mutation is ledgered and re-verifiable
  - all record text is DATA: it is never executed, never followed as
    instructions, and is escaped when rendered

Usage:
  hindsight.py [--journal DIR] init
  hindsight.py [--journal DIR] new --title T --domain D [options...]
  hindsight.py [--journal DIR] accept ID [--date YYYY-MM-DD]
  hindsight.py [--journal DIR] reject ID [--date YYYY-MM-DD]
  hindsight.py [--journal DIR] resolve ID --verdict V --evidence TEXT [...]
  hindsight.py [--journal DIR] due [--as-of DATE] [--json]
  hindsight.py [--journal DIR] conflicts [--json]
  hindsight.py [--journal DIR] calibrate [--json] [--markdown]
  hindsight.py [--journal DIR] index [--as-of DATE]
  hindsight.py [--journal DIR] show ID
  hindsight.py [--journal DIR] validate [--strict] [--json]
  hindsight.py [--journal DIR] repair [--apply] [--date YYYY-MM-DD]
  hindsight.py --version

Exit codes: 0 ok | 1 usage/IO error | 2 validation failed | 3 secret refused
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import sys
import unicodedata
from datetime import date, timedelta

VERSION = "1.0.0"
SCHEMA = "hindsight/1"

# ---------------------------------------------------------------------------
# Bounds (everything the engine touches is bounded)
# ---------------------------------------------------------------------------
MAX_RECORDS = 9999                     # ids are D-0001 .. D-9999
MAX_REVIEWS_PER_RECORD = 100
MAX_OPTIONS = 8
MAX_TAGS = 8
MAX_CONSEQUENCES = 10
MAX_FILE_BYTES = 1_000_000             # per record file
MAX_LEDGER_LINES = 60_000
MAX_LEDGER_BYTES = 12_000_000

LEN_TITLE = 200
LEN_DECISION = 500
LEN_CONTEXT = 4000
LEN_EXPECTED = 1000
LEN_EVIDENCE = 4000
LEN_NOTES = 1000
LEN_PROS = 500
LEN_CONS = 500
LEN_OPTION_NAME = 100
LEN_DOMAIN = 60
LEN_SLUG = 64
LEN_ACTOR = 60
LEN_TAG = 40

CONF_MIN = 0.05
CONF_MAX = 0.95
HORIZON_MIN_DAYS = 1
HORIZON_MAX_DAYS = 3650

MIN_EVIDENCE_CHARS = 10

VERDICTS = ("confirmed", "refuted", "inconclusive", "abandoned")
TERMINAL_VERDICTS = ("confirmed", "refuted")
STATUSES = ("proposed", "accepted", "rejected", "superseded")

ID_RE = re.compile(r"^D-(\d{4})$")
FILENAME_RE = re.compile(r"^D-\d{4}-[a-z0-9-]{1,64}\.json$")
SLUG_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
ACTOR_RE = re.compile(r"^(human|agent|team)(:[A-Za-z0-9._-]{1,40})?$")
DOMAIN_RE = re.compile(r"^[^\n\r]{1,60}$")

MULTILINE_FIELDS = frozenset({"context", "evidence", "notes", "pros", "cons"})

# Known credential shapes. Refused at write time, reported at validate time.
SECRET_PATTERNS = (
    re.compile(r"github_pat_[A-Za-z0-9_]{20,}"),
    re.compile(r"gh[pousr]_[A-Za-z0-9]{20,}"),
    re.compile(r"AKIA[0-9A-Z]{16}"),
    re.compile(r"sk-[A-Za-z0-9-]{20,}"),
    re.compile(r"xox[baprs]-[A-Za-z0-9-]{10,}"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    re.compile(r"eyJhbGciOi[A-Za-z0-9_-]{20,}"),          # JWT prefix
    # 40/64-char base64 blobs that are NOT pure hex: hex of that length is
    # normal evidence (git SHAs, checksums); non-hex base64 of that length
    # is credential material (AWS-style secrets, raw key bytes).
    re.compile(r"(?<![A-Za-z0-9+/])(?![0-9a-f]{40}(?![A-Za-z0-9+/]))"
               r"[A-Za-z0-9+/]{40}(?![A-Za-z0-9+/])"),
    re.compile(r"(?<![A-Za-z0-9+/])(?![0-9a-f]{64}(?![A-Za-z0-9+/]))"
               r"[A-Za-z0-9+/]{64}(?![A-Za-z0-9+/])"),
)

# Unicode categories refused inside any text field (invisible/forged chars).
FORBIDDEN_CATEGORIES = frozenset({"Cf", "Co", "Cn", "Cs", "Cc", "Zl", "Zp"})


class EngineError(Exception):
    """Fatal usage or IO problem (exit 1)."""


class ValidationError(Exception):
    """Validation failed (exit 2)."""


class SecretRefused(Exception):
    """Credential-shaped content refused (exit 3)."""


# ---------------------------------------------------------------------------
# Small utilities
# ---------------------------------------------------------------------------
def die(msg: str, code: int = 1) -> "None":
    print(f"hindsight: error: {msg}", file=sys.stderr)
    sys.exit(code)


def today() -> date:
    return date.today()


def parse_iso_date(value: str, field: str) -> date:
    if not isinstance(value, str):
        raise ValidationError(f"{field}: must be an ISO date string YYYY-MM-DD")
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise ValidationError(f"{field}: '{value}' is not a real calendar date (YYYY-MM-DD)")


def canonical_json(obj) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def sha256_hex(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def record_fingerprint(record: dict) -> str:
    return sha256_hex(canonical_json(record))


def check_text(value, field: str, maxlen: int, multiline: bool = False) -> str:
    """Validate a free-text field: type, length, control/invisible chars."""
    if not isinstance(value, str):
        raise ValidationError(f"{field}: must be a string")
    if len(value) == 0:
        raise ValidationError(f"{field}: must not be empty")
    if len(value) > maxlen:
        raise ValidationError(f"{field}: {len(value)} chars exceeds limit {maxlen}")
    for pos, ch in enumerate(value):
        if ch == "\n":
            if not multiline:
                raise ValidationError(f"{field}: newlines not allowed (single-line field)")
            continue
        if ch == "\r":
            raise ValidationError(f"{field}: carriage returns not allowed")
        cat = unicodedata.category(ch)
        if cat in FORBIDDEN_CATEGORIES:
            raise ValidationError(
                f"{field}: forbidden Unicode char U+{ord(ch):04X} "
                f"(category {cat}) at position {pos}")
    return value


def scan_secrets(text: str, field: str) -> None:
    for pattern in SECRET_PATTERNS:
        if pattern.search(text):
            raise SecretRefused(
                f"{field} matches a known credential pattern; refusing to store it")


def slugify(title: str) -> str:
    s = title.lower()
    s = re.sub(r"[^a-z0-9]+", "-", s)
    s = s.strip("-")
    if len(s) > LEN_SLUG:
        s = s[:LEN_SLUG].rstrip("-")
    return s


def safe_slug(value: str) -> str:
    if not isinstance(value, str) or not SLUG_RE.match(value) or len(value) > LEN_SLUG:
        raise ValidationError(
            f"slug '{value}': use 1-{LEN_SLUG} chars of a-z 0-9 and single dashes")
    return value


def safe_actor(value, field: str) -> str:
    check_text(value, field, LEN_ACTOR)
    if not ACTOR_RE.match(value):
        raise ValidationError(
            f"{field}: '{value}' must look like 'human:alice', 'agent:claude' or 'team'")
    return value


def escape_md(text: str) -> str:
    """Neutralize untrusted text for Markdown output: no HTML, no pipes,
    no line breaks, no link syntax. Content is data, never markup."""
    out = (text.replace("&", "&amp;")
               .replace("<", "&lt;")
               .replace(">", "&gt;")
               .replace("[", "\\[")
               .replace("]", "\\]")
               .replace("(", "\\(")
               .replace(")", "\\)")
               .replace("|", "\\|")
               .replace("\n", " ")
               .replace("\r", " "))
    return out


def fence_for(text: str) -> str:
    """A code fence longer than any backtick run inside the text."""
    longest = 0
    run = 0
    for ch in text:
        if ch == "`":
            run += 1
            longest = max(longest, run)
        else:
            run = 0
    return "`" * max(3, longest + 1)


# ---------------------------------------------------------------------------
# Atomic, symlink-refusing filesystem helpers
# ---------------------------------------------------------------------------
def atomic_write_text(path: str, text: str, max_bytes: int) -> None:
    """Write text to path atomically. Refuses to follow symlinks, refuses
    oversized writes, keeps the temporary file next to the target."""
    data = text.encode("utf-8")
    if len(data) > max_bytes:
        raise EngineError(f"{path}: write of {len(data)} bytes exceeds limit {max_bytes}")
    directory = os.path.dirname(os.path.abspath(path)) or "."
    tmp = os.path.join(directory, f".tmp-{os.path.basename(path)}.{os.getpid()}")
    try:
        if os.path.islink(tmp):
            raise EngineError(f"refusing to write: {tmp} is a symlink")
        with open(tmp, "w", encoding="utf-8") as fh:
            fh.write(text)
        if os.path.islink(path):
            raise EngineError(f"refusing to write: {path} is a symlink")
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp) and not os.path.islink(tmp):
            try:
                os.remove(tmp)
            except OSError:
                pass


def read_text_bounded(path: str, max_bytes: int) -> str:
    if os.path.islink(path):
        raise EngineError(f"refusing to read: {path} is a symlink")
    try:
        size = os.path.getsize(path)
    except OSError as exc:
        raise EngineError(f"cannot stat {path}: {exc}")
    if size > max_bytes:
        raise EngineError(f"{path}: file is {size} bytes, exceeds limit {max_bytes}")
    try:
        with open(path, "r", encoding="utf-8", errors="strict") as fh:
            return fh.read()
    except (OSError, UnicodeDecodeError) as exc:
        raise EngineError(f"cannot read {path}: {exc}")


def load_json_bounded(path: str, max_bytes: int = MAX_FILE_BYTES) -> dict:
    text = read_text_bounded(path, max_bytes)
    try:
        obj = json.loads(text, parse_constant=_reject_constant)
    except (ValueError, RecursionError) as exc:
        raise ValidationError(f"{path}: invalid JSON ({exc})")
    if not isinstance(obj, dict):
        raise ValidationError(f"{path}: top-level value must be a JSON object")
    return obj


def _reject_constant(name):
    raise ValueError(f"non-finite JSON constant {name} not allowed")


# ---------------------------------------------------------------------------
# Record schema
# ---------------------------------------------------------------------------
TOP_LEVEL_KEYS = frozenset({
    "schema", "id", "slug", "title", "status", "domain", "decision",
    "context", "options", "chosen", "confidence", "expected",
    "horizon_days", "decided_by", "decided_at", "supersedes",
    "superseded_by", "consequences", "tags", "review_due", "reviews",
})
REVIEW_KEYS = frozenset({"reviewed_at", "verdict", "evidence", "notes", "reviewed_by"})
OPTION_KEYS = frozenset({"name", "pros", "cons"})


def check_confidence(value, field: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValidationError(f"{field}: must be a number between {CONF_MIN} and {CONF_MAX}")
    conf = float(value)
    if not math.isfinite(conf):
        raise ValidationError(f"{field}: must be finite")
    if not (CONF_MIN <= conf <= CONF_MAX):
        raise ValidationError(
            f"{field}: {conf} outside honest range {CONF_MIN}..{CONF_MAX} "
            f"(false certainty is refused by design)")
    return conf


def check_horizon(value, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValidationError(f"{field}: must be a whole number of days "
                              f"({HORIZON_MIN_DAYS}..{HORIZON_MAX_DAYS})")
    if not (HORIZON_MIN_DAYS <= value <= HORIZON_MAX_DAYS):
        raise ValidationError(f"{field}: {value} outside {HORIZON_MIN_DAYS}..{HORIZON_MAX_DAYS} days")
    return value


def check_record_draft(record: dict, where: str) -> None:
    """Schema check that applies to every record, drafts included."""
    unknown = set(record.keys()) - TOP_LEVEL_KEYS
    if unknown:
        raise ValidationError(f"{where}: unknown field(s): {sorted(unknown)}")
    if record.get("schema") != SCHEMA:
        raise ValidationError(f"{where}: schema must be '{SCHEMA}'")

    rid = record.get("id")
    if not isinstance(rid, str) or not ID_RE.match(rid):
        raise ValidationError(f"{where}: id must look like 'D-0007'")

    safe_slug(record.get("slug", ""))
    check_text(record.get("title", ""), f"{where}: title", LEN_TITLE)
    check_text(record.get("domain", ""), f"{where}: domain", LEN_DOMAIN)
    if not DOMAIN_RE.match(record["domain"]):
        raise ValidationError(f"{where}: domain must be one line, max {LEN_DOMAIN} chars")

    status = record.get("status")
    if status not in STATUSES:
        raise ValidationError(f"{where}: status must be one of {', '.join(STATUSES)}")

    if record.get("decision") is not None:
        check_text(record["decision"], f"{where}: decision", LEN_DECISION)

    options = record.get("options")
    if options is not None:
        if not isinstance(options, list) or not (0 <= len(options) <= MAX_OPTIONS):
            raise ValidationError(f"{where}: options must be a list of 0..{MAX_OPTIONS} while drafted")
        names = []
        for i, opt in enumerate(options):
            if not isinstance(opt, dict):
                raise ValidationError(f"{where}: options[{i}] must be an object")
            unknown_opt = set(opt.keys()) - OPTION_KEYS
            if unknown_opt:
                raise ValidationError(f"{where}: options[{i}] unknown field(s): {sorted(unknown_opt)}")
            check_text(opt.get("name", ""), f"{where}: options[{i}].name", LEN_OPTION_NAME)
            if "pros" in opt and opt["pros"] is not None:
                check_text(opt["pros"], f"{where}: options[{i}].pros", LEN_PROS, multiline=True)
            if "cons" in opt and opt["cons"] is not None:
                check_text(opt["cons"], f"{where}: options[{i}].cons", LEN_CONS, multiline=True)
            names.append(opt["name"])
        if len(set(names)) != len(names):
            raise ValidationError(f"{where}: option names must be unique")

    if record.get("confidence") is not None:
        check_confidence(record["confidence"], f"{where}: confidence")
    if record.get("horizon_days") is not None:
        check_horizon(record["horizon_days"], f"{where}: horizon_days")
    if record.get("expected") is not None:
        check_text(record["expected"], f"{where}: expected", LEN_EXPECTED)

    if record.get("decided_by") is not None:
        safe_actor(record["decided_by"], f"{where}: decided_by")

    parse_iso_date(record.get("decided_at", ""), f"{where}: decided_at")

    for ref_field in ("supersedes", "superseded_by"):
        v = record.get(ref_field)
        if v is not None:
            if not isinstance(v, str) or not ID_RE.match(v):
                raise ValidationError(f"{where}: {ref_field} must be an id like 'D-0003' or null")
            if v == rid:
                raise ValidationError(f"{where}: {ref_field} cannot point at itself")

    tags = record.get("tags")
    if tags is not None:
        if not isinstance(tags, list) or len(tags) > MAX_TAGS:
            raise ValidationError(f"{where}: tags must be a list of max {MAX_TAGS}")
        for t in tags:
            check_text(t, f"{where}: tag", LEN_TAG)

    consequences = record.get("consequences")
    if consequences is not None:
        if not isinstance(consequences, list) or len(consequences) > MAX_CONSEQUENCES:
            raise ValidationError(f"{where}: consequences must be a list of max {MAX_CONSEQUENCES}")
        for c in consequences:
            check_text(c, f"{where}: consequence", LEN_PROS)

    if record.get("review_due") is not None:
        parse_iso_date(record["review_due"], f"{where}: review_due")

    reviews = record.get("reviews")
    if reviews is not None:
        if not isinstance(reviews, list) or len(reviews) > MAX_REVIEWS_PER_RECORD:
            raise ValidationError(f"{where}: reviews must be a list of max {MAX_REVIEWS_PER_RECORD}")
        for i, rev in enumerate(reviews):
            if not isinstance(rev, dict):
                raise ValidationError(f"{where}: reviews[{i}] must be an object")
            unknown_rev = set(rev.keys()) - REVIEW_KEYS
            if unknown_rev:
                raise ValidationError(f"{where}: reviews[{i}] unknown field(s): {sorted(unknown_rev)}")
            check_text(rev.get("evidence", ""), f"{where}: reviews[{i}].evidence",
                       LEN_EVIDENCE, multiline=True)
            if len(rev.get("evidence", "")) < MIN_EVIDENCE_CHARS:
                raise ValidationError(
                    f"{where}: reviews[{i}].evidence must be at least "
                    f"{MIN_EVIDENCE_CHARS} chars (verdicts without evidence are refused)")
            if rev.get("verdict") not in VERDICTS:
                raise ValidationError(f"{where}: reviews[{i}].verdict must be one of {', '.join(VERDICTS)}")
            parse_iso_date(rev.get("reviewed_at", ""), f"{where}: reviews[{i}].reviewed_at")
            if "notes" in rev and rev["notes"] is not None:
                check_text(rev["notes"], f"{where}: reviews[{i}].notes", LEN_NOTES, multiline=True)
            if "reviewed_by" in rev and rev["reviewed_by"] is not None:
                safe_actor(rev["reviewed_by"], f"{where}: reviews[{i}].reviewed_by")


def check_record_frozen(record: dict, where: str) -> None:
    """Strict checks enforced the moment a draft is frozen (accept/reject)
    and re-checked on every non-proposed record during validate (defense
    in depth). The record's status must already be the target status."""
    target = record.get("status")
    if target not in ("accepted", "rejected", "superseded"):
        raise ValidationError(f"{where}: freeze check needs a frozen status, got '{target}'")
    check_text(record.get("decision"), f"{where}: decision", LEN_DECISION)
    check_text(record.get("context"), f"{where}: context", LEN_CONTEXT, multiline=True)

    options = record.get("options")
    if not isinstance(options, list) or not (2 <= len(options) <= MAX_OPTIONS):
        raise ValidationError(f"{where}: frozen records need 2..{MAX_OPTIONS} options "
                              f"(a decision without alternatives is not a decision)")
    names = [o["name"] for o in options]

    decided = parse_iso_date(record["decided_at"], f"{where}: decided_at")
    if decided > today():
        raise ValidationError(f"{where}: decided_at {decided} is in the future")

    if target == "rejected":
        if record.get("chosen") is not None:
            raise ValidationError(f"{where}: rejected records must have chosen=null "
                                  f"(the option was NOT taken)")
        if record.get("review_due") is not None:
            raise ValidationError(f"{where}: rejected records have no review_due")
        if record.get("supersedes") is not None:
            raise ValidationError(f"{where}: rejected records cannot supersede anything")
        if record.get("superseded_by") is not None:
            raise ValidationError(f"{where}: rejected records cannot be superseded")
        # confidence/horizon/expected are historical proposal facts: optional
        # for rejected records, but validated when present.
        if record.get("confidence") is not None:
            check_confidence(record["confidence"], f"{where}: confidence")
        if record.get("horizon_days") is not None:
            check_horizon(record["horizon_days"], f"{where}: horizon_days")
        if record.get("expected") is not None:
            check_text(record["expected"], f"{where}: expected", LEN_EXPECTED)
    else:
        if record.get("chosen") is None or record["chosen"] not in names:
            raise ValidationError(
                f"{where}: chosen must name one of the options {names}")
        check_text(record.get("expected"), f"{where}: expected", LEN_EXPECTED)
        check_confidence(record.get("confidence"), f"{where}: confidence")
        check_horizon(record["horizon_days"], f"{where}: horizon_days")
        if record.get("decided_by") is None:
            raise ValidationError(f"{where}: decided_by is required before freezing "
                                  f"(decisions need an owner: 'human:alice', 'agent:claude', 'team')")
        if record.get("review_due") is None:
            raise ValidationError(f"{where}: review_due missing")
        stated = parse_iso_date(record["review_due"], f"{where}: review_due")
        expected_due = decided + timedelta(days=record["horizon_days"])
        if stated != expected_due:
            raise ValidationError(f"{where}: review_due {stated} != decided_at+horizon {expected_due}")
        if target == "accepted":
            if record.get("superseded_by") is not None:
                raise ValidationError(f"{where}: superseded_by is engine-assigned, never user-set")
        else:  # superseded
            if not isinstance(record.get("superseded_by"), str) or not ID_RE.match(record["superseded_by"]):
                raise ValidationError(f"{where}: superseded records must carry superseded_by")

    # reviews must respect time order and cannot be dated in the future
    for i, rev in enumerate(record.get("reviews") or []):
        reviewed = parse_iso_date(rev.get("reviewed_at", ""), f"{where}: reviews[{i}].reviewed_at")
        if reviewed < decided:
            raise ValidationError(f"{where}: reviews[{i}].reviewed_at {reviewed} "
                                  f"precedes decided_at {decided}")
        if reviewed > today():
            raise ValidationError(f"{where}: reviews[{i}].reviewed_at {reviewed} is in the future")


def require_no_secrets(record: dict, where: str) -> None:
    """Scan every text field of the record for credential-shaped content."""
    blobs = [
        record.get("title"), record.get("domain"), record.get("decision"),
        record.get("context"), record.get("expected"),
        record.get("chosen"), record.get("decided_by"),
    ]
    for opt in record.get("options") or []:
        if isinstance(opt, dict):
            blobs += [opt.get("name"), opt.get("pros"), opt.get("cons")]
    blobs += record.get("tags") or []
    blobs += record.get("consequences") or []
    for rev in record.get("reviews") or []:
        if isinstance(rev, dict):
            blobs += [rev.get("evidence"), rev.get("notes"), rev.get("reviewed_by")]
    for blob in blobs:
        if isinstance(blob, str):
            scan_secrets(blob, where)


# ---------------------------------------------------------------------------
# The journal store
# ---------------------------------------------------------------------------
class Journal:
    """A directory holding decisions/ + ledger.jsonl. All loads are bounded
    and validated; all writes are atomic and ledgered."""

    def __init__(self, root: str):
        self.root = os.path.abspath(root)
        self.decisions_dir = os.path.join(self.root, "decisions")
        self.ledger_path = os.path.join(self.root, "ledger.jsonl")
        self.records: dict[str, dict] = {}
        self.ledger_events: list[dict] = []

    # -- lifecycle ---------------------------------------------------------
    def ensure_initialized(self) -> None:
        if os.path.islink(self.root):
            raise EngineError(f"refusing: journal root {self.root} is a symlink")
        if not os.path.isdir(self.decisions_dir):
            raise EngineError(
                f"no journal at {self.root} (missing decisions/); run: "
                f"hindsight.py --journal <dir> init")
        if os.path.islink(self.decisions_dir):
            raise EngineError(f"refusing: {self.decisions_dir} is a symlink")
        if not os.path.isfile(self.ledger_path) or os.path.islink(self.ledger_path):
            raise EngineError(f"journal incomplete: missing ledger.jsonl at {self.ledger_path}")

    def record_path(self, rid: str, slug: str) -> str:
        if not ID_RE.match(rid):
            raise ValidationError(f"bad id '{rid}'")
        safe_slug(slug)
        return os.path.join(self.decisions_dir, f"{rid}-{slug}.json")

    # -- loading -----------------------------------------------------------
    def load_all(self) -> None:
        self.ensure_initialized()
        self.records = {}
        self.ledger_events = []
        errors: list[str] = []

        entries = sorted(os.listdir(self.decisions_dir))
        if len(entries) > MAX_RECORDS:
            raise EngineError(f"{self.decisions_dir}: {len(entries)} files exceeds {MAX_RECORDS}")
        for name in entries:
            path = os.path.join(self.decisions_dir, name)
            if name.startswith("."):
                continue
            if not FILENAME_RE.match(name):
                errors.append(f"{self.decisions_dir}: unexpected file '{name}' "
                              f"(expected D-NNNN-slug.json)")
                continue
            rid = name[:6]
            slug = name[7:-5]
            if rid in self.records:
                errors.append(f"duplicate record id {rid}")
                continue
            try:
                record = load_json_bounded(path)
            except ValidationError as exc:
                errors.append(str(exc))
                continue
            if record.get("id") != rid or record.get("slug") != slug:
                errors.append(f"{path}: id/slug must match filename")
                continue
            try:
                check_record_draft(record, path)
                require_no_secrets(record, path)
            except (ValidationError, SecretRefused) as exc:
                errors.append(str(exc))
                continue
            self.records[rid] = record

        ledger_text = read_text_bounded(self.ledger_path, MAX_LEDGER_BYTES)
        if ledger_text.strip():
            lines = [ln for ln in ledger_text.splitlines() if ln.strip()]
            if len(lines) > MAX_LEDGER_LINES:
                raise EngineError(f"{self.ledger_path}: exceeds {MAX_LEDGER_LINES} lines")
            for i, line in enumerate(lines):
                try:
                    ev = json.loads(line, parse_constant=_reject_constant)
                except ValueError as exc:
                    errors.append(f"{self.ledger_path} line {i + 1}: invalid JSON ({exc})")
                    continue
                if not isinstance(ev, dict):
                    errors.append(f"{self.ledger_path} line {i + 1}: must be an object")
                    continue
                self.ledger_events.append(ev)

        if errors:
            raise ValidationError("journal validation failed:\n  - " + "\n  - ".join(errors))

    # -- ledger ------------------------------------------------------------
    def verify_chain(self) -> list[str]:
        """Recompute the ledger hash chain (order, seq, links). Read-only."""
        findings: list[str] = []
        prev_hash = None
        seq_expected = 1
        for i, ev in enumerate(self.ledger_events):
            line_no = i + 1
            for key in ("seq", "event", "id", "record_sha256", "prev", "date"):
                if key not in ev:
                    findings.append(f"ledger line {line_no}: missing '{key}'")
            if "seq" in ev and (ev["seq"] != seq_expected):
                findings.append(f"ledger line {line_no}: seq {ev.get('seq')} != expected {seq_expected}")
            seq_expected += 1
            recomputed = sha256_hex(canonical_json(ev))
            if prev_hash is None:
                if ev.get("prev") is not None:
                    findings.append(f"ledger line {line_no}: first event must have prev=null")
            elif ev.get("prev") != prev_hash:
                findings.append(f"ledger line {line_no}: chain broken (prev mismatch)")
            prev_hash = recomputed
            if ev.get("event") not in ("accepted", "rejected", "superseded", "resolved"):
                findings.append(f"ledger line {line_no}: unknown event '{ev.get('event')}'")
        return findings

    def verify_ledger(self) -> list[str]:
        """Full verification: hash chain + record lifecycle consistency.
        Returns a list of tamper/inconsistency findings."""
        findings = self.verify_chain()
        findings += lifecycle_findings(self)
        return findings

    def append_events(self, events: list[dict]) -> None:
        """Append ledger events (complete except seq/prev) with a
        full-chain rewrite for atomicity. Only the chain is pre-checked:
        the records being mutated are the reason we are appending."""
        chain_findings = self.verify_chain()
        if chain_findings:
            raise ValidationError(
                "ledger chain broken (refusing to append; run validate):\n  - "
                + "\n  - ".join(chain_findings))
        lines = [canonical_json(ev) for ev in self.ledger_events]
        prev_hash = sha256_hex(lines[-1]) if lines else None
        seq = len(lines) + 1
        for ev in events:
            ev["seq"] = seq
            ev["prev"] = prev_hash
            line = canonical_json(ev)
            lines.append(line)
            prev_hash = sha256_hex(line)
            seq += 1
        text = "".join(ln + "\n" for ln in lines)
        if len(text.encode("utf-8")) > MAX_LEDGER_BYTES:
            raise EngineError("ledger would exceed size limit; refusing to append")
        atomic_write_text(self.ledger_path, text, MAX_LEDGER_BYTES)
        self.ledger_events = [json.loads(ln) for ln in lines]

    # -- record write helpers ----------------------------------------------
    def save_record(self, record: dict) -> None:
        rid, slug = record["id"], record["slug"]
        path = self.record_path(rid, slug)
        text = json.dumps(record, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
        atomic_write_text(path, text, MAX_FILE_BYTES)
        self.records[rid] = record

    def next_id(self) -> str:
        used = {int(r[2:]) for r in self.records}
        nxt = max(used) + 1 if used else 1
        if nxt > MAX_RECORDS:
            raise ValidationError(f"journal is full ({MAX_RECORDS} records)")
        return f"D-{nxt:04d}"

    def find(self, rid: str) -> dict:
        if not isinstance(rid, str) or not ID_RE.match(rid):
            raise ValidationError(f"id '{rid}' must look like 'D-0007'")
        record = self.records.get(rid)
        if record is None:
            known = ", ".join(sorted(self.records)) or "none"
            raise ValidationError(f"no record {rid} (known: {known})")
        return record

    def unique_slug(self, slug: str, ignore_id: str | None = None) -> str:
        for rid, rec in self.records.items():
            if rid != ignore_id and rec.get("slug") == slug:
                raise ValidationError(f"slug '{slug}' already used by {rid}")
        return slug

    # -- mutations (all ledgered) -------------------------------------------
    def accept(self, rid: str, on: date) -> dict:
        record = self.find(rid)
        if record["status"] != "proposed":
            raise ValidationError(f"{rid}: only proposed records can be accepted "
                                  f"(status is '{record['status']}')")
        if on < parse_iso_date(record["decided_at"], f"{rid}: decided_at"):
            raise ValidationError(f"{rid}: accept date {on} precedes decided_at")
        if on > today():
            raise ValidationError(f"{rid}: accept date {on} is in the future")
        record = dict(record)
        if record.get("supersedes") is not None and not ID_RE.match(record["supersedes"]):
            raise ValidationError(f"{rid}: supersedes must look like 'D-0003'")

        old_id = record.get("supersedes")
        if old_id is not None:
            old = self.find(old_id)
            if old["status"] != "accepted":
                raise ValidationError(
                    f"{rid}: supersedes {old_id}, which is '{old['status']}' "
                    f"(can only supersede an accepted record)")
            if old.get("superseded_by") is not None:
                raise ValidationError(
                    f"{rid}: supersedes {old_id}, which is already superseded by {old['superseded_by']}")
            if old.get("domain") != record.get("domain"):
                raise ValidationError(
                    f"{rid}: supersedes {old_id} but domains differ "
                    f"('{record.get('domain')}' vs '{old.get('domain')}')")

        record["status"] = "accepted"
        record["review_due"] = (parse_iso_date(record["decided_at"], "decided_at")
                                + timedelta(days=record["horizon_days"])).isoformat()
        self.unique_slug(record["slug"], ignore_id=rid)
        check_record_frozen(record, rid)
        require_no_secrets(record, rid)

        self.save_record(record)
        events = [{"event": "accepted", "id": rid,
                   "record_sha256": record_fingerprint(record), "date": on.isoformat()}]

        if old_id is not None:
            old = dict(self.find(old_id))
            old["status"] = "superseded"
            old["superseded_by"] = rid
            self.save_record(old)
            events.append({"event": "superseded", "id": old_id, "by": rid,
                           "record_sha256": record_fingerprint(old), "date": on.isoformat()})

        self.append_events(events)
        return record

    def reject(self, rid: str, on: date) -> dict:
        record = self.find(rid)
        if record["status"] != "proposed":
            raise ValidationError(f"{rid}: only proposed records can be rejected "
                                  f"(status is '{record['status']}')")
        if on < parse_iso_date(record["decided_at"], f"{rid}: decided_at"):
            raise ValidationError(f"{rid}: reject date {on} precedes decided_at")
        if on > today():
            raise ValidationError(f"{rid}: reject date {on} is in the future")
        record = dict(record)
        record["status"] = "rejected"
        record["chosen"] = None
        record["review_due"] = None
        record["supersedes"] = None
        check_record_frozen(record, rid)
        require_no_secrets(record, rid)
        self.save_record(record)
        self.append_events([{"event": "rejected", "id": rid,
                             "record_sha256": record_fingerprint(record),
                             "date": on.isoformat()}])
        return record

    def resolve(self, rid: str, verdict: str, evidence: str, on: date,
                notes: str | None, reviewed_by: str | None) -> dict:
        record = self.find(rid)
        if record["status"] not in ("accepted", "superseded"):
            raise ValidationError(
                f"{rid}: only accepted or superseded records can be reviewed "
                f"(status is '{record['status']}')")
        if verdict not in VERDICTS:
            raise ValidationError(f"verdict must be one of {', '.join(VERDICTS)}")
        evidence = check_text(evidence, f"{rid}: evidence", LEN_EVIDENCE, multiline=True)
        if len(evidence) < MIN_EVIDENCE_CHARS:
            raise ValidationError(
                f"{rid}: evidence must be at least {MIN_EVIDENCE_CHARS} chars")
        scan_secrets(evidence, f"{rid}: evidence")
        decided = parse_iso_date(record["decided_at"], f"{rid}: decided_at")
        if on < decided:
            raise ValidationError(f"{rid}: review date {on} precedes decided_at {decided}")
        if on > today():
            raise ValidationError(f"{rid}: review date {on} is in the future (no future reviews)")
        if len(record.get("reviews") or []) >= MAX_REVIEWS_PER_RECORD:
            raise ValidationError(f"{rid}: review limit reached ({MAX_REVIEWS_PER_RECORD})")
        if notes is not None:
            notes = check_text(notes, f"{rid}: notes", LEN_NOTES, multiline=True)
            scan_secrets(notes, f"{rid}: notes")
        if reviewed_by is not None:
            reviewed_by = safe_actor(reviewed_by, f"{rid}: reviewed_by")

        record = dict(record)
        record["reviews"] = list(record.get("reviews") or []) + [{
            "reviewed_at": on.isoformat(),
            "verdict": verdict,
            "evidence": evidence,
            "notes": notes,
            "reviewed_by": reviewed_by,
        }]
        self.save_record(record)
        self.append_events([{"event": "resolved", "id": rid, "verdict": verdict,
                             "record_sha256": record_fingerprint(record),
                             "date": on.isoformat()}])
        return record

    # -- read-only reports ---------------------------------------------------
    def latest_verdict(self, record: dict) -> str | None:
        reviews = record.get("reviews") or []
        return reviews[-1]["verdict"] if reviews else None

    def is_live(self, record: dict) -> bool:
        """Active decisions whose outcome is still worth checking on."""
        if record["status"] != "accepted":
            return False
        verdict = self.latest_verdict(record)
        return verdict not in TERMINAL_VERDICTS

    def due_records(self, as_of: date) -> list[dict]:
        out = []
        for rid in sorted(self.records):
            rec = self.records[rid]
            if not self.is_live(rec) or not isinstance(rec.get("review_due"), str):
                continue                      # malformed records: validate's job
            try:
                due = parse_iso_date(rec["review_due"], f"{rid}: review_due")
            except ValidationError:
                continue
            if as_of >= due:
                out.append(rec)
        return out

    def conflicts(self) -> list[tuple[dict, dict]]:
        """Two ACTIVE decisions in the same domain choosing different options."""
        actives = [r for r in self.records.values() if r["status"] == "accepted"]
        by_domain: dict[str, list[dict]] = {}
        for rec in actives:
            key = rec["domain"].strip().lower()
            by_domain.setdefault(key, []).append(rec)
        pairs = []
        for key in sorted(by_domain):
            group = sorted(by_domain[key], key=lambda r: r["id"])
            for i in range(len(group)):
                for j in range(i + 1, len(group)):
                    a, b = group[i], group[j]
                    if a.get("chosen") != b.get("chosen"):
                        pairs.append((a, b))
        return pairs

    def calibration_rows(self) -> list[dict]:
        """One row per record with a numeric confidence and terminal verdict."""
        rows = []
        for rid in sorted(self.records):
            rec = self.records[rid]
            verdict = self.latest_verdict(rec)
            if rec.get("confidence") is None or verdict not in TERMINAL_VERDICTS:
                continue
            rows.append({
                "id": rid,
                "domain": rec["domain"],
                "confidence": float(rec["confidence"]),
                "verdict": verdict,
                "outcome": 1 if verdict == "confirmed" else 0,
            })
        return rows


# ---------------------------------------------------------------------------
# Ledger <-> record lifecycle reconciliation (validate + repair)
# ---------------------------------------------------------------------------
def _frozen_state(record: dict, status: str, superseded_by, nreviews: int) -> dict:
    """Deterministically reconstruct an intermediate state of a record along
    its legal lifecycle, so ledger fingerprints can be recomputed."""
    st = dict(record)
    st["status"] = status
    st["superseded_by"] = superseded_by
    st["reviews"] = list(record.get("reviews") or [])[:nreviews]
    if status == "rejected":
        st["chosen"] = None
        st["review_due"] = None
    elif status == "accepted":
        st["review_due"] = (parse_iso_date(st["decided_at"], "decided_at")
                            + timedelta(days=st["horizon_days"])).isoformat()
    return st


def _walk_lifecycle(record: dict, actual_events: list):
    """Match a record's actual ledger events against the legal path from its
    accept/reject base state to its current file state.

    Returns (findings, missing). `missing` holds event templates the ledger
    lacks to reach the file state (re-derivable after a crash); findings are
    divergences that cannot be repaired automatically.
    """
    findings: list[str] = []
    missing: list[dict] = []
    reviews = record.get("reviews") or []

    if record["status"] == "rejected":
        base = _frozen_state(record, "rejected", None, 0)
        base_fp = record_fingerprint(base)
        if not actual_events:
            missing.append({"event": "rejected", "id": record["id"],
                            "record_sha256": base_fp, "date": None})
            return findings, missing
        first = actual_events[0]
        if first.get("event") != "rejected" or len(actual_events) != 1:
            findings.append("event sequence does not fit a rejected record")
            return findings, missing
        if first.get("record_sha256") != base_fp:
            findings.append("rejected event fingerprint does not match the file")
        return findings, missing

    cur_status = "accepted"
    cur_by = None
    k = 0                    # reviews consumed
    consumed_base = False
    superseded_done = False

    def advance(event, status, by, nk, verdict=None):
        st = _frozen_state(record, status, by, nk)
        ev = {"event": event, "id": record["id"],
              "record_sha256": record_fingerprint(st)}
        if verdict is not None:
            ev["verdict"] = verdict
        if event == "superseded":
            ev["by"] = by
        return ev

    for ev in actual_events:
        et = ev.get("event")
        if et == "accepted" and not consumed_base and k == 0 and cur_status == "accepted":
            st = _frozen_state(record, "accepted", None, 0)
            if ev.get("record_sha256") != record_fingerprint(st):
                findings.append("accepted event fingerprint mismatch")
            consumed_base = True
            continue
        if et == "resolved":
            if k >= len(reviews):
                findings.append("more resolved events than reviews in the file")
                continue
            verdict = reviews[k]["verdict"]
            st_fp = record_fingerprint(_frozen_state(record, cur_status, cur_by, k + 1))
            if ev.get("record_sha256") != st_fp:
                findings.append(f"resolved event for review #{k + 1} fingerprint mismatch")
            if ev.get("verdict") != verdict:
                findings.append(f"resolved event for review #{k + 1} verdict mismatch")
            k += 1
            continue
        if et == "superseded":
            if record["status"] != "superseded" or superseded_done:
                findings.append("unexpected superseded event")
                continue
            cur_status = "superseded"
            cur_by = record.get("superseded_by")
            st_fp = record_fingerprint(_frozen_state(record, "superseded", cur_by, k))
            if ev.get("record_sha256") != st_fp:
                findings.append("superseded event fingerprint mismatch")
            if ev.get("by") != cur_by:
                findings.append("superseded event 'by' mismatch")
            superseded_done = True
            continue
        findings.append(f"unexpected event '{et}'")

    final_status = record["status"]
    final_by = record.get("superseded_by")
    reached = (consumed_base and k == len(reviews)
               and ((final_status == "accepted" and cur_status == "accepted" and cur_by is None)
                    or (final_status == "superseded" and cur_status == "superseded"
                        and cur_by == final_by)))
    if reached:
        return findings, missing

    # Derive the deterministic completion (mirrors engine mutation order:
    # stamp the supersede first, then the remaining reviews).
    if not consumed_base:
        missing.append(advance("accepted", "accepted", None, 0))
    if final_status == "superseded" and not superseded_done:
        missing.append(advance("superseded", "superseded", final_by, k))
        cur_status, cur_by = "superseded", final_by
    while k < len(reviews):
        m = advance("resolved", cur_status, cur_by, k + 1, verdict=reviews[k]["verdict"])
        m["date"] = reviews[k]["reviewed_at"]
        missing.append(m)
        k += 1
    return findings, missing


def _events_by_record(journal: "Journal") -> dict[str, list[dict]]:
    by_rec: dict[str, list[dict]] = {}
    for ev in journal.ledger_events:
        rid = ev.get("id")
        if isinstance(rid, str):
            by_rec.setdefault(rid, []).append(ev)
    return by_rec


def lifecycle_findings(journal: "Journal") -> list[str]:
    """Full ledger-vs-record consistency findings (used by validate)."""
    findings: list[str] = []
    by_rec = _events_by_record(journal)
    for rid, record in sorted(journal.records.items()):
        if record["status"] == "proposed":
            if by_rec.get(rid):
                findings.append(f"{rid}: proposed record has ledger events (tamper?)")
            continue
        walk, missing = _walk_lifecycle(record, by_rec.get(rid, []))
        for w in walk:
            findings.append(f"{rid}: {w}")
        if missing:
            findings.append(f"{rid}: {len(missing)} ledger event(s) missing "
                            f"(file is ahead of the ledger; repairable)")
    for rid in sorted(set(by_rec) - set(journal.records)):
        findings.append(f"{rid}: ledger references a record with no file")
    return findings


def link_findings(journal: "Journal") -> list[str]:
    """Cross-record supersedes/superseded_by consistency, including cycles."""
    findings: list[str] = []
    for rid, rec in sorted(journal.records.items()):
        s = rec.get("supersedes")
        if s is not None:
            if s not in journal.records:
                findings.append(f"{rid}: supersedes missing record {s}")
            else:
                t = journal.records[s]
                if t.get("superseded_by") != rid or t["status"] != "superseded":
                    findings.append(f"{rid}: supersedes {s}, but {s} is not superseded by {rid}")
                if t.get("domain") != rec.get("domain"):
                    findings.append(f"{rid}: domain differs from superseded {s}")
        b = rec.get("superseded_by")
        if b is not None:
            if b not in journal.records:
                findings.append(f"{rid}: superseded_by missing record {b}")
            elif journal.records[b].get("supersedes") != rid:
                findings.append(f"{rid}: superseded_by {b} does not point back")
        if rec["status"] == "superseded" and b is None:
            findings.append(f"{rid}: superseded without superseded_by")
        if rec["status"] == "rejected" and s is not None:
            findings.append(f"{rid}: rejected record carries supersedes")
        if rec["status"] == "proposed" and b is not None:
            findings.append(f"{rid}: proposed record carries superseded_by")
    for rid in journal.records:
        seen = {rid}
        cur = journal.records[rid].get("supersedes")
        while cur is not None:
            if cur in seen:
                findings.append(f"{rid}: supersedes cycle at {cur}")
                break
            seen.add(cur)
            nxt = journal.records.get(cur)
            cur = nxt.get("supersedes") if nxt else None
    return findings


# ---------------------------------------------------------------------------
# Calibration statistics
# ---------------------------------------------------------------------------
CALIBRATION_MIN_N = 5
CONF_BINS = [(0.20, "05-19%"), (0.40, "20-39%"), (0.60, "40-59%"),
             (0.80, "60-79%"), (1.01, "80-95%")]


def brier_score(rows: list[dict]) -> float:
    return sum((r["confidence"] - r["outcome"]) ** 2 for r in rows) / len(rows)


def calibration_report(rows: list[dict]) -> dict:
    n = len(rows)
    hits = sum(r["outcome"] for r in rows)
    report: dict = {
        "n_decided": n,
        "n_confirmed": hits,
        "n_refuted": n - hits,
        "withheld": n < CALIBRATION_MIN_N,
    }
    if n < CALIBRATION_MIN_N:
        report["note"] = (f"stats withheld: fewer than {CALIBRATION_MIN_N} decided "
                          f"records (honesty over arithmetic)")
        report["rows"] = [
            {"id": r["id"], "confidence": r["confidence"], "verdict": r["verdict"]}
            for r in rows]
        return report

    mean_conf = sum(r["confidence"] for r in rows) / n
    hit_rate = hits / n
    brier = brier_score(rows)
    brier_base = hit_rate * (1 - hit_rate) ** 2 + (1 - hit_rate) * hit_rate ** 2
    skill = None if brier_base == 0 else 1.0 - brier / brier_base

    bins = []
    lo = CONF_MIN
    for hi, label in CONF_BINS:
        group = [r for r in rows if lo <= r["confidence"] < hi]
        if group:
            bins.append({
                "range": label,
                "n": len(group),
                "mean_confidence": round(sum(r["confidence"] for r in group) / len(group), 3),
                "hit_rate": round(sum(r["outcome"] for r in group) / len(group), 3),
            })
        else:
            bins.append({"range": label, "n": 0})
        lo = hi

    domains: dict[str, dict] = {}
    for r in rows:
        key = r["domain"].strip().lower()
        dom = domains.setdefault(key, {"n": 0, "hits": 0, "confidence_sum": 0.0})
        dom["n"] += 1
        dom["hits"] += r["outcome"]
        dom["confidence_sum"] += r["confidence"]
    domain_stats = [
        {"domain": k, "n": v["n"], "hit_rate": round(v["hits"] / v["n"], 3),
         "mean_confidence": round(v["confidence_sum"] / v["n"], 3)}
        for k, v in sorted(domains.items())
    ]

    report.update({
        "mean_confidence": round(mean_conf, 3),
        "hit_rate": round(hit_rate, 3),
        "overconfidence": round(mean_conf - hit_rate, 3),
        "brier_score": round(brier, 4),
        "brier_base_rate": round(brier_base, 4),
        "brier_skill_vs_base_rate": None if skill is None else round(skill, 3),
        "bins": bins,
        "domains": domain_stats,
        "note": ("Brier score: lower is better (0 = perfectly calibrated, "
                 "0.25 = a coin flip stated as 50%)."),
    })
    return report


def render_calibration_markdown(rep: dict) -> str:
    out = ["# Calibration report", ""]
    if rep["withheld"]:
        out += [f"**Stats withheld** - only {rep['n_decided']} decided record(s) found.",
                f"The engine refuses to compute calibration from fewer than "
                f"{CALIBRATION_MIN_N} decided records.", "",
                "| id | confidence | verdict |",
                "|---|---|---|"]
        for r in rep["rows"]:
            out.append(f"| {r['id']} | {r['confidence']:.2f} | {r['verdict']} |")
        return "\n".join(out) + "\n"

    out += [
        f"- decided records: **{rep['n_decided']}** "
        f"({rep['n_confirmed']} confirmed / {rep['n_refuted']} refuted)",
        f"- mean confidence: **{rep['mean_confidence']:.2f}**",
        f"- actual hit rate: **{rep['hit_rate']:.2f}**",
        f"- overconfidence: **{rep['overconfidence']:+.2f}** "
        f"(positive = decisions are overconfident)",
        f"- Brier score: **{rep['brier_score']:.4f}** "
        f"(base-rate baseline {rep['brier_base_rate']:.4f})",
        f"- skill vs base rate: **{rep['brier_skill_vs_base_rate']:+.3f}** "
        f"(positive = better than always guessing the base rate)",
        "",
        "| confidence band | n | mean confidence | observed hit rate |",
        "|---|---|---|---|",
    ]
    for b in rep["bins"]:
        if b["n"]:
            out.append(f"| {b['range']} | {b['n']} | {b['mean_confidence']:.2f} | "
                       f"{b['hit_rate']:.2f} |")
        else:
            out.append(f"| {b['range']} | 0 | - | - |")
    out += ["", "| domain | n | mean confidence | hit rate |", "|---|---|---|---|"]
    for d in rep["domains"]:
        out.append(f"| {escape_md(d['domain'])} | {d['n']} | {d['mean_confidence']:.2f} | "
                   f"{d['hit_rate']:.2f} |")
    out += ["", f"_{rep['note']}_", ""]    # engine's own constant text, trusted
    return "\n".join(out)


# ---------------------------------------------------------------------------
# Journal index rendering
# ---------------------------------------------------------------------------
def render_index(journal: "Journal", as_of: date) -> str:
    recs = journal.records
    counts = {s: sum(1 for r in recs.values() if r["status"] == s) for s in STATUSES}
    due = journal.due_records(as_of)
    conflicts = journal.conflicts()

    out = ["# Decision index", "",
           f"_Generated by hindsight {VERSION} as of {as_of.isoformat()}_", "",
           f"- records: **{len(recs)}** "
           f"(accepted {counts['accepted']}, proposed {counts['proposed']}, "
           f"superseded {counts['superseded']}, rejected {counts['rejected']})",
           f"- outcome reviews due: **{len(due)}**",
           f"- unresolved same-domain conflicts: **{len(conflicts)}**",
           ""]

    out += ["## Active decisions", "",
            "| id | title | domain | chosen | conf | decided | review due | verdict |",
            "|---|---|---|---|---|---|---|---|"]
    actives = [recs[rid] for rid in sorted(recs) if recs[rid]["status"] == "accepted"]
    for r in actives:
        due_date = parse_iso_date(r["review_due"], "review_due")
        days = (due_date - as_of).days
        if days >= 0:
            due_cell = f"{r['review_due']} (in {days}d)"
        elif journal.is_live(r):
            due_cell = f"{r['review_due']} (**{-days}d overdue**)"
        else:
            due_cell = f"{r['review_due']} (closed)"
        verdict = journal.latest_verdict(r) or "-"
        conf = f"{r['confidence']:.2f}" if r.get("confidence") is not None else "-"
        out.append(
            f"| {r['id']} | {escape_md(r['title'])} | {escape_md(r['domain'])} | "
            f"{escape_md(r['chosen'] or '')} | {conf} | "
            f"{r['decided_at']} | {due_cell} | {verdict} |")

    out += ["", "## Superseded / rejected", "",
            "| id | title | domain | status | replaced by | final verdict |",
            "|---|---|---|---|---|---|"]
    archived = [recs[rid] for rid in sorted(recs)
                if recs[rid]["status"] in ("superseded", "rejected")]
    for r in archived:
        verdict = journal.latest_verdict(r) or "-"
        out.append(
            f"| {r['id']} | {escape_md(r['title'])} | {escape_md(r['domain'])} | "
            f"{r['status']} | {r['superseded_by'] or '-'} | {verdict} |")

    out += ["", "## Proposals (drafts)", ""]
    proposals = [recs[rid] for rid in sorted(recs) if recs[rid]["status"] == "proposed"]
    if proposals:
        out += ["| id | title | domain | supersedes |", "|---|---|---|---|"]
        for r in proposals:
            out.append(f"| {r['id']} | {escape_md(r['title'])} | {escape_md(r['domain'])} | "
                       f"{r.get('supersedes') or '-'} |")
    else:
        out.append("_None - the next decision is waiting to be drafted._")

    out += ["", "## Review log (latest first)", ""]
    log = []
    for r in recs.values():
        for i, rev in enumerate(r.get("reviews") or []):
            log.append((rev["reviewed_at"], r["id"], i, rev["verdict"]))
    log.sort(key=lambda t: (t[0], t[1], t[2]), reverse=True)
    if log:
        out += ["| date | id | verdict |", "|---|---|---|"]
        for reviewed_at, rid, _, verdict in log[:40]:
            out.append(f"| {reviewed_at} | {rid} | {verdict} |")
        if len(log) > 40:
            out.append(f"_({len(log) - 40} older reviews omitted)_")
    else:
        out.append("_No outcome reviews yet._")

    out += ["", "## Due now", ""]
    if due:
        out += ["| id | title | review due | days overdue | last verdict |",
                "|---|---|---|---|---|"]
        for r in due:
            due_date = parse_iso_date(r["review_due"], "review_due")
            out.append(f"| {r['id']} | {escape_md(r['title'])} | {r['review_due']} | "
                       f"{(as_of - due_date).days}d | "
                       f"{journal.latest_verdict(r) or '-'} |")
    else:
        out.append("_Nothing is due. The journal will call when it is._")

    if conflicts:
        out += ["", "## Conflicting active decisions", ""]
        for a, b in conflicts:
            out.append(f"- **{a['id']}** chose '{escape_md(a.get('chosen') or '')}' but "
                       f"**{b['id']}** chose '{escape_md(b.get('chosen') or '')}' "
                       f"in domain '{escape_md(a['domain'])}'. "
                       f"Supersede one of them to resolve this.")

    out += ["", "---", "",
            "_Records are immutable once accepted. Supersede, never edit. "
            "All narrative text above is escaped data, never markup._", ""]
    return "\n".join(out)


def render_record_card(record: dict) -> str:
    raw = json.dumps(record, indent=2, sort_keys=True, ensure_ascii=False)
    fence = fence_for(raw)
    out = [f"# {record['id']} - {escape_md(record['title'])}", "",
           f"- status: **{record['status']}**",
           f"- domain: {escape_md(record['domain'])}",
           f"- chosen: {escape_md(record['chosen'] or 'none (rejected)')}",
           f"- confidence: {record['confidence'] if record['confidence'] is not None else 'n/a'}",
           f"- decided: {record['decided_at']} by {escape_md(record.get('decided_by') or 'unknown')}",
           f"- review due: {record['review_due'] or 'n/a'}",
           f"- supersedes: {record.get('supersedes') or '-'} / "
           f"superseded by: {record.get('superseded_by') or '-'}",
           "", "## Context", ""]
    ctx = record.get("context") or ""
    if ctx:
        rendered = "  \n".join(escape_md(line) for line in ctx.split("\n"))
    else:
        rendered = "_n/a_"
    out += [rendered, "", "## Options", ""]
    for opt in record.get("options") or []:
        mark = " **(chosen)**" if opt.get("name") == record.get("chosen") else ""
        out.append(f"- **{escape_md(opt['name'])}**{mark}")
        if opt.get("pros"):
            out.append(f"  - pros: {escape_md(opt['pros'])}")
        if opt.get("cons"):
            out.append(f"  - cons: {escape_md(opt['cons'])}")
    out += ["", "## Expected outcome (falsifiable)", "",
            escape_md(record.get("expected") or "n/a"), "", "## Outcome reviews", ""]
    reviews = record.get("reviews") or []
    if reviews:
        for i, rev in enumerate(reviews, 1):
            by = "" if not rev.get("reviewed_by") else " by " + escape_md(rev["reviewed_by"])
            out += [f"**{i}. {rev['verdict']}** - {rev['reviewed_at']}{by}", ""]
            fence_ev = fence_for(rev["evidence"])
            out += [fence_ev, escape_md(rev["evidence"]), fence_ev, ""]
            if rev.get("notes"):
                out += [f"notes: {escape_md(rev['notes'])}", ""]
    else:
        out.append("_None yet._")
    out += ["", "## Raw record", "", fence, raw, fence, ""]
    return "\n".join(out)


# ---------------------------------------------------------------------------
# init / new / commands
# ---------------------------------------------------------------------------
TEMPLATE = {
    "schema": SCHEMA,
    "id": "D-0000",
    "slug": "change-me",
    "title": "One line: what was decided",
    "status": "proposed",
    "domain": "e.g. database",
    "decision": "The choice taken, one sentence",
    "context": "Why this decision was needed. Facts, constraints, trade-offs.\nKeep it short but complete enough to judge later.",
    "options": [
        {"name": "option A", "pros": "...", "cons": "..."},
        {"name": "option B", "pros": "...", "cons": "..."},
    ],
    "chosen": "option A",
    "confidence": 0.7,
    "expected": "A falsifiable statement: what will be observably true or false by the horizon",
    "horizon_days": 90,
    "decided_by": "human:yourname",
    "decided_at": "2026-01-01",
    "supersedes": None,
    "superseded_by": None,
    "consequences": [],
    "tags": [],
    "review_due": None,
    "reviews": [],
}


def cmd_init(args) -> int:
    root = os.path.abspath(args.journal)
    if os.path.islink(root):
        raise EngineError(f"refusing: {root} is a symlink")
    if os.path.exists(root) and os.listdir(root):
        raise EngineError(f"{root} exists and is not empty")
    os.makedirs(os.path.join(root, "decisions"))
    os.makedirs(os.path.join(root, "templates"))
    atomic_write_text(os.path.join(root, "ledger.jsonl"), "", MAX_LEDGER_BYTES)
    atomic_write_text(
        os.path.join(root, "templates", "decision-template.json"),
        json.dumps(TEMPLATE, indent=2, ensure_ascii=False) + "\n", MAX_FILE_BYTES)
    print(f"initialized empty journal at {root}")
    print(f"next: hindsight.py --journal {root} new --title '...' --domain '...'")
    return 0


def cmd_new(args) -> int:
    journal = Journal(args.journal)
    journal.load_all()
    if len(journal.records) >= MAX_RECORDS:
        raise ValidationError("journal is full")

    title = check_text(args.title, "--title", LEN_TITLE)
    domain = check_text(args.domain, "--domain", LEN_DOMAIN)
    if not DOMAIN_RE.match(domain):
        raise ValidationError("--domain must be one line")
    slug = safe_slug(args.slug if args.slug else slugify(title))
    if not slug:
        raise ValidationError("--slug required (title has no usable characters)")
    journal.unique_slug(slug)

    record = {
        "schema": SCHEMA,
        "id": journal.next_id(),
        "slug": slug,
        "title": title,
        "status": "proposed",
        "domain": domain,
        "decision": None,
        "context": None,
        "options": [],
        "chosen": None,
        "confidence": None,
        "expected": None,
        "horizon_days": None,
        "decided_by": None,
        "decided_at": args.decided_at or today().isoformat(),
        "supersedes": None,
        "superseded_by": None,
        "consequences": [],
        "tags": [],
        "review_due": None,
        "reviews": [],
    }

    if args.context:
        record["context"] = check_text(args.context, "--context", LEN_CONTEXT, multiline=True)
    if args.decision:
        record["decision"] = check_text(args.decision, "--decision", LEN_DECISION)
    for spec in args.option or []:
        parts = spec.split("|", 2)
        if not parts[0].strip():
            raise ValidationError(f"--option '{spec}': use 'name|pros|cons'")
        name = check_text(parts[0].strip(), "--option name", LEN_OPTION_NAME)
        pros = parts[1].strip() if len(parts) > 1 and parts[1].strip() else None
        cons = parts[2].strip() if len(parts) > 2 and parts[2].strip() else None
        if pros:
            check_text(pros, "--option pros", LEN_PROS, multiline=True)
        if cons:
            check_text(cons, "--option cons", LEN_CONS, multiline=True)
        if len(record["options"]) >= MAX_OPTIONS:
            raise ValidationError(f"--option: at most {MAX_OPTIONS} options")
        record["options"].append({"name": name, "pros": pros, "cons": cons})
    if args.chosen:
        record["chosen"] = check_text(args.chosen, "--chosen", LEN_OPTION_NAME)
    if args.confidence is not None:
        record["confidence"] = check_confidence(args.confidence, "--confidence")
    if args.expected:
        record["expected"] = check_text(args.expected, "--expected", LEN_EXPECTED)
    if args.horizon_days is not None:
        record["horizon_days"] = check_horizon(args.horizon_days, "--horizon-days")
    if args.decided_by:
        record["decided_by"] = safe_actor(args.decided_by, "--decided-by")
    if args.decided_at:
        decided = parse_iso_date(args.decided_at, "--decided-at")
        if decided > today():
            raise ValidationError("--decided-at is in the future")
    if args.supersedes:
        if not ID_RE.match(args.supersedes):
            raise ValidationError("--supersedes must look like 'D-0003'")
        journal.find(args.supersedes)
        record["supersedes"] = args.supersedes
    for tag in args.tag or []:
        if len(record["tags"]) >= MAX_TAGS:
            raise ValidationError(f"--tag: at most {MAX_TAGS}")
        record["tags"].append(check_text(tag, "--tag", LEN_TAG))
    for cons in args.consequence or []:
        if len(record["consequences"]) >= MAX_CONSEQUENCES:
            raise ValidationError(f"--consequence: at most {MAX_CONSEQUENCES}")
        record["consequences"].append(check_text(cons, "--consequence", LEN_PROS))

    require_no_secrets(record, record["id"])
    check_record_draft(record, record["id"])
    journal.save_record(record)
    print(f"drafted {record['id']} -> {journal.record_path(record['id'], slug)}")
    print(f"fill in context/options, then: hindsight.py --journal "
          f"{os.path.abspath(args.journal)} accept {record['id']}")
    return 0


def cmd_accept(args) -> int:
    journal = Journal(args.journal)
    journal.load_all()
    on = parse_iso_date(args.date, "--date") if args.date else today()
    record = journal.accept(args.id, on)
    print(f"accepted {record['id']} '{record['title']}' "
          f"(review due {record['review_due']})")
    if record.get("supersedes"):
        print(f"superseded {record['supersedes']} -> {record['id']}")
    return 0


def cmd_reject(args) -> int:
    journal = Journal(args.journal)
    journal.load_all()
    on = parse_iso_date(args.date, "--date") if args.date else today()
    record = journal.reject(args.id, on)
    print(f"rejected {record['id']} '{record['title']}' (chosen=null, frozen)")
    return 0


def cmd_resolve(args) -> int:
    journal = Journal(args.journal)
    journal.load_all()
    on = parse_iso_date(args.as_of, "--as-of") if args.as_of else today()
    journal.resolve(args.id, args.verdict, args.evidence, on, args.notes, args.reviewed_by)
    print(f"recorded review: {args.id} -> {args.verdict} on {on.isoformat()}")
    return 0


def cmd_due(args) -> int:
    journal = Journal(args.journal)
    journal.load_all()
    as_of = parse_iso_date(args.as_of, "--as-of") if args.as_of else today()
    if as_of > today():
        raise ValidationError("--as-of must not be in the future")
    due = journal.due_records(as_of)
    if args.json:
        print(json.dumps([{
            "id": r["id"], "title": r["title"], "domain": r["domain"],
            "review_due": r["review_due"],
            "days_overdue": (as_of - parse_iso_date(r["review_due"], "due")).days,
            "last_verdict": journal.latest_verdict(r),
        } for r in due], indent=2))
        return 0
    if not due:
        print(f"no outcome reviews due as of {as_of.isoformat()}")
        return 0
    print(f"outcome reviews due as of {as_of.isoformat()}:")
    for r in due:
        due_date = parse_iso_date(r["review_due"], "due")
        print(f"  {r['id']}  {r['title']}")
        print(f"        due {r['review_due']} ({(as_of - due_date).days}d overdue)  "
              f"last verdict: {journal.latest_verdict(r) or 'none'}")
        print(f"        expected: {r['expected']}")
    return 0


def cmd_conflicts(args) -> int:
    journal = Journal(args.journal)
    journal.load_all()
    pairs = journal.conflicts()
    if args.json:
        print(json.dumps([{
            "domain": a["domain"],
            "a": {"id": a["id"], "chosen": a.get("chosen")},
            "b": {"id": b["id"], "chosen": b.get("chosen")},
        } for a, b in pairs], indent=2))
        return 0
    if not pairs:
        print("no conflicting active decisions")
        return 0
    print("conflicting active decisions (supersede one to resolve):")
    for a, b in pairs:
        print(f"  domain '{a['domain']}': {a['id']} chose '{a.get('chosen')}' "
              f"but {b['id']} chose '{b.get('chosen')}'")
    return 0


def cmd_calibrate(args) -> int:
    journal = Journal(args.journal)
    journal.load_all()
    rep = calibration_report(journal.calibration_rows())
    if args.json:
        print(json.dumps(rep, indent=2))
    else:
        print(render_calibration_markdown(rep), end="")
    return 0


def cmd_index(args) -> int:
    journal = Journal(args.journal)
    journal.load_all()
    as_of = parse_iso_date(args.as_of, "--as-of") if args.as_of else today()
    if as_of > today():
        raise ValidationError("--as-of must not be in the future")
    text = render_index(journal, as_of)
    atomic_write_text(os.path.join(journal.root, "INDEX.md"), text, MAX_FILE_BYTES)
    print(f"wrote {os.path.join(journal.root, 'INDEX.md')} "
          f"({len(journal.records)} records, as of {as_of.isoformat()})")
    return 0


def cmd_show(args) -> int:
    journal = Journal(args.journal)
    journal.load_all()
    record = journal.find(args.id)
    print(render_record_card(record), end="")
    return 0


def cmd_validate(args) -> int:
    journal = Journal(args.journal)
    try:
        journal.load_all()
    except ValidationError as exc:
        if args.json:
            print(json.dumps({"records": 0, "ledger_events": 0,
                              "errors": [str(exc)], "warnings": []}, indent=2))
        else:
            print(f"hindsight: validation failed: {exc}", file=sys.stderr)
        return 2

    findings = journal.verify_ledger()
    for rid, rec in sorted(journal.records.items()):
        if rec["status"] != "proposed":
            try:
                check_record_frozen(rec, rid)
            except ValidationError as exc:
                findings.append(str(exc))          # message already carries the id
    findings += link_findings(journal)

    slugs: dict[str, str] = {}
    for rid, rec in sorted(journal.records.items()):
        s = rec.get("slug")
        if s in slugs:
            findings.append(f"duplicate slug '{s}' in {slugs[s]} and {rid}")
        slugs[s] = rid

    warnings = [f"conflict: {a['id']} vs {b['id']} in domain '{a['domain']}'"
                for a, b in journal.conflicts()]
    for rec in journal.records.values():
        if journal.is_live(rec) and isinstance(rec.get("review_due"), str) \
                and isinstance(rec.get("horizon_days"), int):
            try:
                due = parse_iso_date(rec["review_due"], "review_due")
            except ValidationError:
                continue                      # already reported as an error
            if (today() - due).days > 2 * rec["horizon_days"]:
                warnings.append(f"{rec['id']}: outcome review overdue by more than "
                                f"2x the horizon ({rec['review_due']})")

    if args.json:
        print(json.dumps({
            "records": len(journal.records),
            "ledger_events": len(journal.ledger_events),
            "errors": findings,
            "warnings": warnings,
        }, indent=2))
    else:
        print(f"validated {len(journal.records)} records, "
              f"{len(journal.ledger_events)} ledger events")
        for w in warnings:
            print(f"  warning: {w}")
        for f in findings:
            print(f"  error: {f}")
        if not findings and not warnings:
            print("clean: no errors, no warnings")
        elif not findings:
            print(f"ok: {len(warnings)} warning(s), 0 errors")

    if findings:
        return 2
    if warnings and args.strict:
        return 2
    return 0


def cmd_repair(args) -> int:
    journal = Journal(args.journal)
    journal.load_all()
    on = parse_iso_date(args.date, "--date") if args.date else today()

    # Phase 1: stamp missing supersedes links (in memory first).
    stamp_plans = []
    problems: list[str] = []
    for rid in sorted(journal.records):
        record = journal.records[rid]
        if record["status"] == "accepted" and record.get("supersedes"):
            old_id = record["supersedes"]
            if old_id not in journal.records:
                problems.append(f"{rid}: supersedes missing record {old_id}")
                continue
            old = journal.records[old_id]
            if old["status"] == "accepted" and old.get("superseded_by") is None:
                if old.get("domain") != record.get("domain"):
                    problems.append(f"{rid}: domain differs from {old_id}; refusing to stamp")
                    continue
                stamp_plans.append((old_id, rid))
            elif old.get("superseded_by") == rid and old["status"] == "superseded":
                continue
            else:
                problems.append(f"{rid}: supersedes {old_id}, which is {old['status']} "
                                f"superseded_by {old.get('superseded_by')} (inconsistent)")
    if problems:
        raise ValidationError("unrepairable inconsistencies (fix by hand, then validate):\n  - "
                              + "\n  - ".join(problems))

    for old_id, new_id in stamp_plans:
        old = dict(journal.records[old_id])
        old["status"] = "superseded"
        old["superseded_by"] = new_id
        journal.records[old_id] = old
        print(f"plan: stamp {old_id} as superseded by {new_id}")

    # Phase 2: reconcile missing ledger events for every non-proposed record.
    by_rec = _events_by_record(journal)
    missing_events: list[dict] = []
    for rid in sorted(journal.records):
        record = journal.records[rid]
        if record["status"] == "proposed":
            continue
        walk, missing = _walk_lifecycle(record, by_rec.get(rid, []))
        if walk:
            raise ValidationError(
                "ledger diverges from the files; automatic repair is unsafe:\n  - "
                + "\n  - ".join(f"{rid}: {w}" for w in walk))
        for m in missing:
            m["id"] = rid
            if m.get("date") is None:
                m["date"] = on.isoformat()
            missing_events.append(m)
            print(f"plan: append {m['event']} event for {rid}")

    if not stamp_plans and not missing_events:
        print("nothing to repair: links and ledger are consistent")
        return 0
    if not args.apply:
        print("dry run only - pass --apply to write")
        return 0

    for old_id, new_id in stamp_plans:
        journal.save_record(journal.records[old_id])
    if missing_events:
        journal.append_events(missing_events)
    print(f"repaired: {len(stamp_plans)} link stamp(s), {len(missing_events)} ledger event(s)")

    # Post-apply self-verification: the repaired journal must validate clean.
    fresh = Journal(journal.root)
    try:
        fresh.load_all()
        leftover = fresh.verify_ledger() + link_findings(fresh)
    except ValidationError as exc:
        raise ValidationError(f"repair left the journal inconsistent: {exc}")
    if leftover:
        raise ValidationError("repair left the journal inconsistent:\n  - "
                              + "\n  - ".join(leftover))
    print("post-repair verification: clean")
    return 0


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="hindsight.py",
        description="A decision journal for AI agents that comes back for the verdict.",
        epilog="Records are immutable once accepted. Supersede, never edit.")
    parser.add_argument("--journal", default="journal", metavar="DIR",
                        help="journal directory (default: ./journal)")
    parser.add_argument("--version", action="version", version=f"hindsight {VERSION}")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("init", help="create an empty journal")
    p.set_defaults(func=cmd_init)

    p = sub.add_parser("new", help="draft a new decision record (status=proposed)")
    p.add_argument("--title", required=True)
    p.add_argument("--domain", required=True)
    p.add_argument("--slug")
    p.add_argument("--context")
    p.add_argument("--decision")
    p.add_argument("--option", action="append", metavar="NAME|PROS|CONS")
    p.add_argument("--chosen")
    p.add_argument("--confidence", type=float)
    p.add_argument("--expected", metavar="TEXT")
    p.add_argument("--horizon-days", type=int, metavar="N")
    p.add_argument("--decided-by", metavar="ACTOR")
    p.add_argument("--decided-at", metavar="YYYY-MM-DD")
    p.add_argument("--supersedes", metavar="ID")
    p.add_argument("--tag", action="append")
    p.add_argument("--consequence", action="append")
    p.set_defaults(func=cmd_new)

    p = sub.add_parser("accept", help="freeze a draft as the decision of record")
    p.add_argument("id", metavar="ID")
    p.add_argument("--date", metavar="YYYY-MM-DD")
    p.set_defaults(func=cmd_accept)

    p = sub.add_parser("reject", help="freeze a draft as a decision NOT taken")
    p.add_argument("id", metavar="ID")
    p.add_argument("--date", metavar="YYYY-MM-DD")
    p.set_defaults(func=cmd_reject)

    p = sub.add_parser("resolve", help="append an outcome review with a verdict")
    p.add_argument("id", metavar="ID")
    p.add_argument("--verdict", required=True, choices=VERDICTS)
    p.add_argument("--evidence", required=True, metavar="TEXT")
    p.add_argument("--notes", metavar="TEXT")
    p.add_argument("--reviewed-by", metavar="ACTOR")
    p.add_argument("--as-of", "--date", dest="as_of", metavar="YYYY-MM-DD")
    p.set_defaults(func=cmd_resolve)

    p = sub.add_parser("due", help="list outcome reviews that are due")
    p.add_argument("--as-of", metavar="YYYY-MM-DD")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_due)

    p = sub.add_parser("conflicts", help="find contradictory active decisions")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_conflicts)

    p = sub.add_parser("calibrate", help="score the journal's calibration")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_calibrate)

    p = sub.add_parser("index", help="write INDEX.md for humans")
    p.add_argument("--as-of", metavar="YYYY-MM-DD")
    p.set_defaults(func=cmd_index)

    p = sub.add_parser("show", help="print one record as a readable card")
    p.add_argument("id", metavar="ID")
    p.set_defaults(func=cmd_show)

    p = sub.add_parser("validate", help="validate records + verify the ledger")
    p.add_argument("--strict", action="store_true", help="warnings also fail")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_validate)

    p = sub.add_parser("repair", help="reconcile missing supersedes stamps and ledger events")
    p.add_argument("--apply", action="store_true", help="write (default: dry run)")
    p.add_argument("--date", metavar="YYYY-MM-DD")
    p.set_defaults(func=cmd_repair)
    return parser


def main(argv: list[str]) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except SecretRefused as exc:
        print(f"hindsight: secret refused: {exc}", file=sys.stderr)
        return 3
    except ValidationError as exc:
        print(f"hindsight: validation failed: {exc}", file=sys.stderr)
        return 2
    except EngineError as exc:
        print(f"hindsight: error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
