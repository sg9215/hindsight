# Examples

Everything in `quickstart-journal/` and `output/` is real engine output.

## quickstart-journal/

A team's decision journal as of 2026-12-09, built entirely by
`make-examples.sh` (each command in that script ran for real):

- 10 records: 7 accepted, 1 proposed draft, 1 superseded (D-0004, replaced
  by D-0007), 1 rejected (D-0006, the Rust rewrite that never happened)
- 16 ledger events: accepts, the reject, the supersede stamp, and six
  outcome reviews with evidence
- two reviews are due as of 2026-12-09 (D-0003 overdue + inconclusive,
  D-0008 due that day) - see `output/due-report.md`
- the calibration story is deliberately honest: mean confidence 0.73,
  hit rate 0.60, overconfidence +0.13, Brier 0.2635 - *worse than the
  base-rate baseline*. The 60-79% confidence band went 0 for 2. That is
  what an overconfident journal looks like, and the report says so.

## output/

| file | command |
|---|---|
| `due-report.md` | `hindsight.py due --as-of 2026-12-09` |
| `calibration-report.md` | `hindsight.py calibrate` |
| `show-D-0001.md` | `hindsight.py show D-0001` |
| `conflicts-report.txt` | `hindsight.py conflicts` |

## Reproduce it

```bash
bash examples/make-examples.sh   # rebuilds the journal from scratch
bash examples/replay.sh          # regenerates outputs, diffs byte-for-byte
```

`replay.sh` is the reproducibility gate: every committed output must be
regenerable byte-for-byte from the committed journal, or CI fails. Dates
are pinned (no 'now'), so outputs are deterministic.
