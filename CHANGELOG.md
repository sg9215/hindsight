# Changelog

All notable changes to this project are documented here.
The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [1.0.0] - 2026-12-09

### Added

- Decision records with a strict `hindsight/1` schema: bounded fields,
  2+ options per frozen decision, honest confidence (0.05-0.95),
  falsifiable expected outcomes, review horizons (1-3650 days).
- Lifecycle: `proposed` -> `accepted` / `rejected`; `superseded` via a
  linked replacement decision; append-only outcome reviews with
  `confirmed` / `refuted` / `inconclusive` / `abandoned` verdicts.
- Hash-chained, tamper-evident ledger (`ledger.jsonl`) with per-event
  record fingerprints; full recomputation in `validate`.
- Crash recovery: `repair` re-derives missing stamps and ledger events
  from the current file state (dry-run by default, self-verifying).
- `due` (outcome reviews whose horizon arrived), `conflicts`
  (contradictory active decisions in one domain), `index` (human Markdown
  rendering), `show` (record card), `calibrate` (Brier score, confidence
  bands, overconfidence, per-domain stats; withheld below 5 decided
  records).
- Security: zero dependencies, offline, atomic writes, symlink refusal,
  path-confinement, credential-pattern refusal at write time, invisible
  Unicode rejection, markdown/HTML/link injection neutralization for all
  rendered record text.
- 135 unit and adversarial tests; byte-reproducible example journal with
  a CI replay gate; Python 3.10-3.13 CI matrix.
