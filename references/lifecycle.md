# Lifecycle: statuses, supersede chains, the ledger, crash recovery

## Statuses

```
proposed ──accept──> accepted ──supersede-by-new-record──> superseded
    │                                                        │
    └──reject──> rejected (never reviewed, never superseded)  └── can still receive
                                                               outcome reviews
```

- `proposed`: a draft. Cheap, partial, mutable, NOT in the ledger. The only
  status you may edit freely.
- `accepted`: the decision of record. Immutable. Has `review_due`.
- `superseded`: replaced by a newer accepted decision in the same domain.
  The old record stays verbatim with a `superseded_by` back-link. Reviews
  are still allowed: the outcome of a retired decision is still history
  worth knowing (and it still counts in calibration).
- `rejected`: the proposal was considered and NOT taken. `chosen` is null.
  Terminal.

Once a record leaves `proposed`, its narrative fields never change. The
engine enforces this structurally: every mutation is a ledgered event, and
`validate` recomputes fingerprints over the canonical JSON of the whole
record. A silently edited file fails with
`file was modified after its last ledgered event`.

## Supersede chains

To change course, draft the replacement with `--supersedes D-0002` (same
`domain` required) and accept it. At accept time the engine:

1. refuses if the target is not `accepted`, or already superseded;
2. saves the new record as `accepted`;
3. stamps the old record `superseded` + `superseded_by: D-new`;
4. appends both events (`accepted` for the new, `superseded` for the old).

Chains are linear: A <- B <- C. `validate` walks every `supersedes` pointer
and fails on missing targets, broken back-links, domain mismatches and
cycles. Two accepted records in the same domain choosing different options
without a supersede link are flagged by `conflicts` (a warning, not an
error: teams do live with contradictions, but they should see them).

## The ledger (`ledger.jsonl`)

One JSON object per line, each line the canonical JSON of the event:

```json
{"date":"2026-12-02","event":"accepted","id":"D-0001","prev":null,
 "record_sha256":"a3f2...","seq":1}
{"date":"2026-12-08","event":"resolved","id":"D-0001","prev":"b7c1...",
 "record_sha256":"9d04...","seq":2,"verdict":"confirmed"}
```

- `prev` is the SHA-256 of the previous line, making the ledger a hash
  chain: deleted, reordered or edited lines break it.
- `record_sha256` is the SHA-256 of the record's canonical JSON at the
  moment of the event, letting `validate` prove the current file matches
  the last event for that record.
- Events: `accepted`, `rejected`, `superseded` (with `by`), `resolved`
  (with `verdict`).
- Appends rewrite the whole ledger file atomically (temp file + rename) so
  a half-written line can never exist.

**Tamper-evident, not tamper-proof.** An attacker who rewrites both the
records and the entire ledger can rebuild a consistent-looking chain. Keep
the journal in version control - git history is the second witness. This
is an honest limitation, not a hidden one.

## Ledger <-> record lifecycle checking

`validate` reconstructs, for every non-proposed record, the *legal path* of
states from its accept/reject base state to its current file state:

```
(accepted, by=null, reviews=0) --resolved--> (accepted, null, 1) ... 
   --superseded--> (superseded, by=B, k) --resolved--> (superseded, B, k+1)
```

Each actual ledger event must match the fingerprint of the next state on
that path. Any of these is a finding: fingerprint mismatch (file or ledger
edited), event out of order, extra events, events for a proposed record,
events for a record with no file. Intermediate states are reconstructed
deterministically from the current file (truncating reviews, flipping
status/superseded_by, recomputing review_due), so no extra state is ever
stored.

## Crash recovery (`repair`)

All mutations write the record file(s) first, then append the ledger
event(s). A crash in between leaves the file ahead of the ledger - visible
as "N ledger event(s) missing". `repair`:

1. **Dry run by default.** Prints the plan; `--apply` writes.
2. Phase 1 - re-stamps missing `superseded_by` links (only when the linked
   record is accepted, unlinked, same domain; ambiguous cases are refused).
3. Phase 2 - walks the lifecycle path for every non-proposed record and
   re-derives the missing ledger events from the file state, using each
   review's own `reviewed_at` as the event date where possible.
4. Phase 3 - after writing, it re-loads the journal and re-validates
   everything; a repair that does not end clean is reported as a failure.

`repair` never invents content: it only re-derives events that are fully
implied by the current files. Divergences it cannot explain are reported
and left for a human.
