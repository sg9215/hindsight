# hindsight

**The decision journal that comes back for the verdict.**

[![CI](https://github.com/sg9215/hindsight/actions/workflows/ci.yml/badge.svg)](https://github.com/sg9215/hindsight/actions/workflows/ci.yml)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue)](https://www.python.org/)
[![Zero dependencies](https://img.shields.io/badge/dependencies-0-success)](https://github.com/sg9215/hindsight)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)
[![Tests](https://img.shields.io/badge/tests-135%20passing-brightgreen)](tests/)

Every team makes decisions and forgets them. The fix everyone recommends is
Architecture Decision Records - write the decision down, and when it changes,
supersede it, never edit it ([Fowler, 2026](https://martinfowler.com/bliki/ArchitectureDecisionRecord.html)).
But the practice quietly dies at the same place every time:

> "The problem isn't that ADRs 'fail', it's that most teams don't
> systematically check what happened after the decision."
> — [r/softwarearchitecture](https://www.reddit.com/r/softwarearchitecture/comments/1pqr94l/why_software_teams_forget_decisions_faster_than)

Hindsight closes that loop. Decisions are drafted, frozen into a
tamper-evident ledger, and **the journal itself calls back on the review
date** asking the only question that matters: *was it right?* Verdicts are
recorded with evidence, and the journal keeps score of how calibrated your
confidence actually was - the decision-journal discipline
([capturing reasoning, assumptions and confidence, then reviewing outcomes](https://umbrex.com/resources/frameworks/decision-making-frameworks/decision-journal))
made machine-checkable.

## Why an agent needs this

AI agents now draft, choose and recommend constantly - and nothing in the
toolchain remembers *what was chosen, how sure it claimed to be, and whether
that panned out*. Hindsight gives an agent (or a team, or a team-with-its-
agent) one place to:

1. **Record** a decision with real options, an honest confidence
   (0.05-0.95 - false certainty is refused), and a falsifiable expected
   outcome.
2. **Revisit** - `due` lists decisions whose horizon arrived, each printed
   with the expected outcome it must be judged against.
3. **Verdict** - `confirmed` / `refuted` / `inconclusive` / `abandoned`,
   always with evidence; verdicts without evidence are refused.
4. **Score** - `calibrate` computes hit rate vs. stated confidence, Brier
   score, and per-band calibration. Fewer than 5 decided records and the
   stats are withheld - honesty over arithmetic.
5. **Change course properly** - supersede, never edit. The old record stays
   verbatim with a back-link; history stays auditable.
6. **Prove it wasn't rewritten** - every freeze, verdict and supersede is a
   hash-chained ledger event; `validate` recomputes everything.

## Usage

```bash
git clone https://github.com/sg9215/hindsight.git
cd hindsight
python3 hindsight.py --journal my-journal init

python3 hindsight.py --journal my-journal new \
  --title "Adopt PostgreSQL as primary datastore" \
  --domain database \
  --context "Signups doubled twice; SQLite write locks block checkout at peak." \
  --option "PostgreSQL|ACID, mature tooling|ops burden" \
  --option "SQLite+LiteFS|zero ops|write contention" \
  --chosen "PostgreSQL" \
  --confidence 0.85 \
  --expected "p99 write latency under 50ms for 90 days, zero lock incidents" \
  --horizon-days 90 \
  --decided-by team

python3 hindsight.py --journal my-journal accept D-0001

# ...90 days later...
python3 hindsight.py --journal my-journal due
python3 hindsight.py --journal my-journal resolve D-0001 \
  --verdict confirmed \
  --evidence "Grafana 90-day window: p99 31-41ms, zero lock events."

python3 hindsight.py --journal my-journal calibrate
python3 hindsight.py --journal my-journal validate
```

A complete, real journal (10 records, verdicts, an overdue review, a
supersede chain and an overconfident calibration report) lives in
[examples/](examples/) - every artifact there is engine output, and CI
re-generates it byte-for-byte on every push.

## How it works

```
new ──> proposed ──accept──> accepted ──resolve──> reviews append
           (editable)          │  ^                    (latest verdict wins)
                               │  └── new decision with --supersedes
                               └────────> superseded (immutable, back-linked)
```

- One JSON file per decision (`decisions/D-NNNN-slug.json`), strict schema,
  every field bounded and validated
- `ledger.jsonl`: hash-chained events (accepted / rejected / resolved /
  superseded), each carrying the SHA-256 fingerprint of the record at that
  moment; appends rewrite the file atomically
- `validate` re-walks each record's legal lifecycle and recomputes every
  fingerprint - silent edits, ledger tampering, broken supersedes links and
  cycles are all caught
- `repair` recovers crash-in-the-middle mutations (dry-run by default,
  self-verifying after writing)
- Reports render all untrusted record text as **data**: HTML-escaped, pipe
  and link syntax neutralized - a decision title can never become markup or
  an instruction

Docs: [record format](references/record-format.md) -
[lifecycle & ledger](references/lifecycle.md) -
[calibration](references/calibration.md) - [SKILL.md](SKILL.md) (agent
entry point).

## What makes it different

| | ADR tools | decision journals | hindsight |
|---|---|---|---|
| records the why | yes | yes | yes |
| immutable + supersede chains | mostly | rarely | enforced + machine-verified |
| **outcome reviews on a schedule** | no | sometimes | **the core loop** (`due`) |
| evidence-gated verdicts | no | no | refused without evidence |
| **confidence calibration (Brier)** | no | rare, manual | **computed, honest N<5 withholding** |
| tamper-evident history | "git is enough" | no | hash-chained ledger |
| agent-native (SKILL.md, CLI, JSON) | no | no | yes |

## Security model

Honest and narrow by design:

- **Zero dependencies, no network, no dynamic execution.** Stdlib only;
  no `eval`/`exec`, no shell, no downloads. The engine is offline.
- **Bounded everything**: file sizes (1 MB/record), record count, ledger
  lines, review count, field lengths, confidence range, horizon range.
- **Atomic writes** (temp + rename) and **symlink refusal** on every read
  and write path.
- **Path confinement**: record ids and slugs pass strict regexes; filenames
  are validated against a pattern, so traversal names are rejected before
  any path is built.
- **Credential refusal**: token/key/JWT-shaped content is refused at write
  time (exit 3) and flagged at validate time. 40/64-char *hex* is allowed -
  that is git-SHA-and-checksum evidence, not a secret.
- **Untrusted data policy**: record text is data, never markup, never
  instructions. Rendered output is escaped; prompt-injection payloads in
  titles stay inert strings.
- **Tamper-evident, not tamper-proof**: an attacker rewriting records *and*
  the whole ledger can rebuild a consistent chain. Keep the journal in git
  - version history is the second witness. This is stated, not hidden.

See [SECURITY.md](SECURITY.md) for the threat model and reporting.

## Testing

```bash
cd tests && python3 -m unittest discover -v
```

135 tests: lifecycle and status legality, supersede chains, due-listing
math (leap years included), calibration math pinned to hand-computed
values, schema validation of every bound, NaN/Infinity/deep-nesting
refusal, ledger tamper detection (flip, delete, reorder, handcrafted
events), crash-recovery repair scenarios, symlink and traversal refusal,
secret-pattern refusal, invisible-Unicode refusal, prompt-injection and
markdown/HTML injection neutralization, determinism and byte-replay.
CI runs the matrix on Python 3.10-3.13 plus `examples/replay.sh`.

## Known limitations

- The ledger detects record tampering and naive ledger edits, but cannot
  survive a full, consistent rewrite of both (use git).
- Confidence calibration is a statement about *judgments*, not people;
  small samples are noisy (and the engine says so below N=5).
- One journal per directory; no multi-team scoping built in.
- `--decided-at` can be backfilled to any past date; the engine cannot
  verify when a decision *really* happened, only that it claims a real
  calendar date that is not in the future.
- Reviews may be re-issued at any time; the latest verdict wins for
  statistics (documented, append-only, visible in the review log).

## License

[MIT](LICENSE)
