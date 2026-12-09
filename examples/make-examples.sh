#!/usr/bin/env bash
# Build examples/quickstart-journal from scratch with the real engine.
# Every artifact in examples/ comes from running this script; nothing is
# hand-written. Re-running reproduces the journal byte-for-byte because
# every date is explicit.
set -euo pipefail
cd "$(dirname "$0")/.."
J=examples/quickstart-journal
H="python3 hindsight.py --journal $J"

rm -rf "$J"
$H init >/dev/null

# --- drafts, in id order ---------------------------------------------------
$H new --title "Adopt PostgreSQL as primary datastore" --domain database \
  --context "Signups doubled twice since March. SQLite write locks started blocking checkout during evening peaks (incident IN-114). Team of four, one ex-DBA." \
  --decision "PostgreSQL 16 on a dedicated node for all services; SQLite only for tests." \
  --option "PostgreSQL|ACID, mature tooling, pg_stat monitoring|one more server, backups become ours" \
  --option "SQLite+LiteFS|zero ops, tiny footprint|write contention already observed, unproven at 10x load" \
  --option "MongoDB|document model fits the cart JSON|weak transactions, team has scar tissue" \
  --chosen "PostgreSQL" --confidence 0.85 \
  --expected "Zero write-lock checkout incidents and p99 write latency under 50ms over the first 90 days of production traffic" \
  --horizon-days 90 --decided-by team --decided-at 2026-08-10 >/dev/null

$H new --title "Price the product flat per workspace" --domain pricing \
  --context "V1 pricing was per-seat; 31% of support tickets are seat-count disputes. Two competitors moved to flat per-workspace this year." \
  --decision "Flat 49 USD per workspace per month, unlimited seats." \
  --option "flat per workspace|simple story, kills seat disputes|power users exploit it, ARPU risk" \
  --option "per seat|aligns cost to value|ticket burden, admin friction" \
  --option "usage-based|scales with value|needs metering infrastructure we lack" \
  --chosen "flat per workspace" --confidence 0.70 \
  --expected "Seat-dispute tickets drop below 5% of volume within 120 days, without ARPU falling more than 10%" \
  --horizon-days 120 --decided-by team --decided-at 2026-08-24 >/dev/null

$H new --title "Ship v2 launch without SSO" --domain security \
  --context "The enterprise pilot requires SSO by contract; building it now means missing the November launch window." \
  --decision "Launch in November without SSO; ship SSO in Q1." \
  --option "launch without SSO|hits the window, pilot feedback early|contract risk, enterprise deals slip" \
  --option "delay to Q1|contract compliant|loses launch momentum and the press slot" \
  --chosen "launch without SSO" --confidence 0.60 \
  --expected "Fewer than 20% of pilot accounts require SSO before it ships in Q1" \
  --horizon-days 60 --decided-by human:raj --decided-at 2026-10-01 >/dev/null

$H new --title "Split the monolith into microservices" --domain architecture \
  --context "The deploy queue is the bottleneck: one team's failing test blocks everyone. Management pushed for a full split; two seniors argued for modules first." \
  --decision "Full split into nine services along team lines." \
  --option "full microservice split|independent deploys|9x infra, distributed debugging, platform hiring" \
  --option "modular monolith first|clear seams, single deploy|queue stays shared until discipline lands" \
  --chosen "full microservice split" --confidence 0.75 \
  --expected "Deploy lead time (merge to prod) drops below 30 minutes within 120 days of the split" \
  --horizon-days 120 --decided-by team --decided-at 2026-06-15 >/dev/null

$H new --title "Hire a senior DevOps engineer before scaling further" --domain hiring \
  --context "On-call load is 38 pages per week carried by two engineers part-time. Hiring cost versus burn; decision meeting is 2026-12-12." \
  --decision "Hire one senior DevOps engineer who owns the platform." \
  --option "hire senior devops|on-call relief, one owner of infra|one more senior salary, 6-10 week search" \
  --option "managed everything|no hire, fast setup|vendor costs, less control, lock-in" \
  --chosen "hire senior devops" --confidence 0.75 \
  --expected "Weekly pages drop below 15 within 90 days of the hire starting" \
  --horizon-days 90 --decided-by human:maya --decided-at 2026-12-07 >/dev/null

$H new --title "Rewrite the billing service in Rust" --domain platform \
  --context "Billing p99 latency is 180ms in Python; the CEO read a Rust blog post and wants a rewrite." \
  --decision "Rewrite billing in Rust for latency." \
  --option "rewrite in Rust|p99 under 40ms (claimed)|3-4 months, zero team Rust, revenue-critical path" \
  --option "optimize the Python hot path|days not months, team expertise|modest gains" \
  --chosen "rewrite in Rust" --confidence 0.90 \
  --expected "p99 under 40ms within 60 days of cutover" \
  --horizon-days 60 --decided-by human:ceo --decided-at 2026-09-02 >/dev/null

$H new --title "Modular monolith with enforced module boundaries" --domain architecture \
  --context "After ten weeks of the microservice split, deploys got slower, not faster. Consolidating to one deployable with enforced seams." \
  --decision "Consolidate to a modular monolith; module ownership plus CI gates per module." \
  --option "modular monolith|single deploy, fast CI, clear seams|boundaries decay without enforcement" \
  --option "keep microservices|already split|costs proven worse (IN-131, IN-137)" \
  --chosen "modular monolith" --confidence 0.80 \
  --expected "Deploy lead time back under 30 minutes within 90 days, with module-boundary CI gates green" \
  --horizon-days 90 --decided-by team --decided-at 2026-09-20 --supersedes D-0004 >/dev/null

$H new --title "Use a merge queue for CI" --domain ci \
  --context "Two flaky suites leave main red at least weekly; bisecting wastes half-days." \
  --decision "All merges go through a serialized merge queue (bors-style)." \
  --option "merge queue|main stays green, flakes surface at queue time|slower merges, queue jams on red flakes" \
  --option "status quo|fast merges|red main, bisect cost" \
  --chosen "merge queue" --confidence 0.90 \
  --expected "Zero broken-main rollback incidents in 120 days of queue operation" \
  --horizon-days 120 --decided-by team --decided-at 2026-08-11 >/dev/null

$H new --title "Stay single-region for year one" --domain infra \
  --context "EU customers ask about data residency; multi-region doubles infra and operations." \
  --decision "Single region (eu-central) for year one; revisit at 5k paying workspaces." \
  --option "single region|half the cost, simpler failover|residency objections, one blast radius" \
  --option "multi-region|residency solved, durability|2x cost, 2x ops, new failure modes" \
  --chosen "single region" --confidence 0.65 \
  --expected "Fewer than 5% of won deals blocked on data residency before the revisit date" \
  --horizon-days 365 --decided-by team --decided-at 2026-12-01 >/dev/null

$H new --title "No feature work inside bug-fix releases" --domain process \
  --context "Two hotfixes shipped with 'small' features and caused rollback IN-129." \
  --decision "Bug-fix releases carry fixes only; features wait for the train." \
  --option "fixes-only releases|rollback-safe, boring|product pressure on hot windows" \
  --option "mixed releases|fast satisfaction|proven rollback risk (IN-129)" \
  --chosen "fixes-only releases" --confidence 0.55 \
  --expected "Zero rollback-causing releases over 90 days" \
  --horizon-days 90 --decided-by team --decided-at 2026-08-30 >/dev/null

# --- chronological freeze / verdict history --------------------------------
$H accept D-0004 --date 2026-06-16 >/dev/null
$H accept D-0001 --date 2026-08-11 >/dev/null
$H accept D-0008 --date 2026-08-12 >/dev/null
$H accept D-0002 --date 2026-08-25 >/dev/null
$H accept D-0010 --date 2026-08-31 >/dev/null
$H reject D-0006 --date 2026-09-03 >/dev/null
$H accept D-0007 --date 2026-09-21 >/dev/null
$H accept D-0003 --date 2026-10-02 >/dev/null
$H accept D-0009 --date 2026-12-02 >/dev/null

$H resolve D-0001 --verdict confirmed --as-of 2026-11-08 \
  --evidence "Sentry and pg_stat_statements 2026-08-11 to 2026-11-08: zero IN-class write-lock incidents on checkout; p99 write latency weekly max 41ms (range 31-41ms). IN-114 never recurred." \
  --reviewed-by human:alice >/dev/null
$H resolve D-0010 --verdict confirmed --as-of 2026-11-28 \
  --evidence "Release log 2026-08-31 to 2026-11-28: 11 bug-fix releases, 0 rollbacks. The one flagged urgent-feature request was moved to the train (slipped 4 days, no incident)." \
  --reviewed-by human:raj >/dev/null
$H resolve D-0003 --verdict inconclusive --as-of 2026-12-01 \
  --evidence "Pilot check-in at day 30: 3 of 11 accounts asked for SSO status (27%), but two are the contracted enterprise ones. Q1 SSO build starts next week; verdict needs the full horizon." \
  --reviewed-by human:maya >/dev/null
$H resolve D-0004 --verdict refuted --as-of 2026-12-03 \
  --evidence "Deploy metrics 2026-06-16 to 2026-12-01: median lead time went from 47min to 3h10m. CI wall-clock tripled; cross-service debugging ate two incident postmortems (IN-131, IN-137). The queue moved; the wait got longer." \
  --reviewed-by team >/dev/null
$H resolve D-0002 --verdict refuted --as-of 2026-12-05 \
  --evidence "Support export 2026-08-25 to 2026-12-05: dispute tickets fell to 4.1% of volume (target met) but ARPU fell 22% - flat 49 replaced a 3-seat average of 147. Two of the top ten accounts added 40+ seats at no extra cost within six weeks." \
  --reviewed-by human:maya >/dev/null
$H resolve D-0007 --verdict confirmed --as-of 2026-12-06 \
  --evidence "Deploy metrics 2026-09-21 to 2026-12-06: median lead time 22min, p90 29min; boundary-gate violations blocked twice, both module-internal fixes. IN-131-class cross-service debugging never recurred." \
  --reviewed-by team >/dev/null

# --- reports ----------------------------------------------------------------
$H index --as-of 2026-12-09 >/dev/null
echo "journal built:"
ls "$J/decisions" | sed 's/^/  /'
$H validate
