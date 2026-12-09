# D-0001 - Adopt PostgreSQL as primary datastore

- status: **accepted**
- domain: database
- chosen: PostgreSQL
- confidence: 0.85
- decided: 2026-08-10 by team
- review due: 2026-11-08
- supersedes: - / superseded by: -

## Context

Signups doubled twice since March. SQLite write locks started blocking checkout during evening peaks \(incident IN-114\). Team of four, one ex-DBA.

## Options

- **PostgreSQL** **(chosen)**
  - pros: ACID, mature tooling, pg_stat monitoring
  - cons: one more server, backups become ours
- **SQLite+LiteFS**
  - pros: zero ops, tiny footprint
  - cons: write contention already observed, unproven at 10x load
- **MongoDB**
  - pros: document model fits the cart JSON
  - cons: weak transactions, team has scar tissue

## Expected outcome (falsifiable)

Zero write-lock checkout incidents and p99 write latency under 50ms over the first 90 days of production traffic

## Outcome reviews

**1. confirmed** - 2026-11-08 by human:alice

```
Sentry and pg_stat_statements 2026-08-11 to 2026-11-08: zero IN-class write-lock incidents on checkout; p99 write latency weekly max 41ms \(range 31-41ms\). IN-114 never recurred.
```


## Raw record

```
{
  "chosen": "PostgreSQL",
  "confidence": 0.85,
  "consequences": [],
  "context": "Signups doubled twice since March. SQLite write locks started blocking checkout during evening peaks (incident IN-114). Team of four, one ex-DBA.",
  "decided_at": "2026-08-10",
  "decided_by": "team",
  "decision": "PostgreSQL 16 on a dedicated node for all services; SQLite only for tests.",
  "domain": "database",
  "expected": "Zero write-lock checkout incidents and p99 write latency under 50ms over the first 90 days of production traffic",
  "horizon_days": 90,
  "id": "D-0001",
  "options": [
    {
      "cons": "one more server, backups become ours",
      "name": "PostgreSQL",
      "pros": "ACID, mature tooling, pg_stat monitoring"
    },
    {
      "cons": "write contention already observed, unproven at 10x load",
      "name": "SQLite+LiteFS",
      "pros": "zero ops, tiny footprint"
    },
    {
      "cons": "weak transactions, team has scar tissue",
      "name": "MongoDB",
      "pros": "document model fits the cart JSON"
    }
  ],
  "review_due": "2026-11-08",
  "reviews": [
    {
      "evidence": "Sentry and pg_stat_statements 2026-08-11 to 2026-11-08: zero IN-class write-lock incidents on checkout; p99 write latency weekly max 41ms (range 31-41ms). IN-114 never recurred.",
      "notes": null,
      "reviewed_at": "2026-11-08",
      "reviewed_by": "human:alice",
      "verdict": "confirmed"
    }
  ],
  "schema": "hindsight/1",
  "slug": "adopt-postgresql-as-primary-datastore",
  "status": "accepted",
  "superseded_by": null,
  "supersedes": null,
  "tags": [],
  "title": "Adopt PostgreSQL as primary datastore"
}
```
