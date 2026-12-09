# Record format (schema `hindsight/1`)

Every decision is one JSON file: `decisions/D-NNNN-slug.json`, where `NNNN`
is a zero-padded sequence assigned by the engine and `slug` is derived from
the title (lowercase `a-z0-9`, single dashes, max 64 chars). The id inside
the file must match the filename. Unknown top-level fields are rejected.

```json
{
  "schema": "hindsight/1",
  "id": "D-0007",
  "slug": "adopt-postgresql",
  "title": "Adopt PostgreSQL as primary datastore",
  "status": "accepted",
  "domain": "database",
  "decision": "PostgreSQL 16 becomes the primary datastore for new services.",
  "context": "Traffic growing 3x/quarter. SQLite write locks under load...",
  "options": [
    {"name": "PostgreSQL", "pros": "ACID, mature tooling", "cons": "ops burden"},
    {"name": "SQLite+LiteFS", "pros": "zero ops", "cons": "write contention"}
  ],
  "chosen": "PostgreSQL",
  "confidence": 0.85,
  "expected": "Zero write-lock incidents and p99 writes under 50ms in 90 days",
  "horizon_days": 90,
  "decided_by": "team",
  "decided_at": "2026-12-01",
  "supersedes": null,
  "superseded_by": null,
  "consequences": [],
  "tags": [],
  "review_due": "2027-03-01",
  "reviews": [
    {
      "reviewed_at": "2027-03-05",
      "verdict": "confirmed",
      "evidence": "Grafana 2026-12..2027-03: zero lock events, p99 31-41ms.",
      "notes": "Re-review after the Q2 traffic push.",
      "reviewed_by": "human:alice"
    }
  ]
}
```

## Fields

| field | type | required | rules |
|---|---|---|---|
| `schema` | string | always | exactly `hindsight/1` |
| `id` | string | always | `D-` + 4 digits, engine-assigned, unique |
| `slug` | string | always | `^[a-z0-9]+(-[a-z0-9]+)*$`, max 64, unique |
| `title` | string | always | 1..200 chars |
| `status` | string | always | `proposed` / `accepted` / `rejected` / `superseded` |
| `domain` | string | always | 1..60 chars, one line; groups records for conflict detection |
| `decision` | string | at freeze | 1..500 chars, what was chosen |
| `context` | string | at freeze | 1..4000 chars, why it was needed (the only multiline narrative field besides evidence/notes/pros/cons) |
| `options` | list | at freeze | 2..8 entries `{name, pros, cons}`, unique names; a decision without alternatives is refused |
| `chosen` | string | accepted | must equal an option name; `null` for rejected |
| `confidence` | number | accepted | 0.05..0.95, finite; probability the decision proves right |
| `expected` | string | accepted | 1..1000 chars, falsifiable outcome statement |
| `horizon_days` | int | accepted | 1..3650 days until the outcome review is due |
| `decided_by` | string | accepted | `human:name`, `agent:name` or `team` |
| `decided_at` | date | always | real calendar date, not in the future |
| `supersedes` | id/null | drafts | the record this one replaces (same domain) |
| `superseded_by` | id/null | engine | back-link stamped by the engine, never user-set |
| `consequences` | list | optional | max 10 items, 500 chars each |
| `tags` | list | optional | max 8 items, 40 chars each |
| `review_due` | date | engine | `decided_at + horizon_days`, computed at accept, verified ever after |
| `reviews` | list | appended | max 100; see below |

## Review entries

| field | rules |
|---|---|
| `reviewed_at` | real date, `>= decided_at`, not in the future |
| `verdict` | `confirmed` / `refuted` / `inconclusive` / `abandoned` |
| `evidence` | 10..4000 chars; the observation that justifies the verdict |
| `notes` | optional, 1000 chars |
| `reviewed_by` | optional, same actor grammar as `decided_by` |

`inconclusive` keeps the record live for a later re-review. `abandoned`
means the decision's context dissolved (project cancelled, question moot);
it is excluded from calibration. Reviews are append-only; the latest verdict
is authoritative for statistics.

## Rejected records

`reject` freezes a proposal as *not taken*: `chosen`, `review_due` and
`supersedes` become null. Confidence, horizon and expected stay as the
historical proposal facts. Rejected records never get reviews and are
excluded from calibration.

## Text hygiene (enforced on every field)

- no control, format, private-use, surrogate or unassigned Unicode
  (categories Cc Cf Co Cn Cs Zl Zp), no carriage returns
- newlines only in `context`, `evidence`, `notes`, `option.pros`,
  `option.cons`
- every field is length-capped; the file itself is capped at 1 MB
- credential-shaped content (GitHub/AWS/Slack tokens, JWTs, private keys,
  40/64-char base64 blobs) is refused at write time

## Why JSON (not Markdown)

ADR practice recommends lightweight markup kept in git. Hindsight keeps the
*spirit* - one file per decision, monotonic numbering, diff-friendly - and
gains machine-verified immutability: fingerprints of canonical JSON are
what make the tamper-evident ledger and outcome reviews rigorous. The
`index` and `show` commands render human Markdown from the data, so the
reading experience stays prose-friendly while the storage stays provable.
