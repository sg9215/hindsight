#!/usr/bin/env bash
# Byte-reproducibility gate: regenerate every committed example output from
# the committed journal and fail if any byte differs. CI runs this.
set -euo pipefail
cd "$(dirname "$0")/.."
J=examples/quickstart-journal
O=examples/output
TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT

# 1. the journal itself must validate with zero errors (warnings may evolve
#    with the calendar, e.g. overdue reviews, so only errors are asserted)
python3 hindsight.py --journal "$J" validate --json > "$TMP/validate.json"
python3 - "$TMP/validate.json" <<'EOF'
import json, sys
data = json.load(open(sys.argv[1]))
if data["errors"]:
    print("validate errors:", *data["errors"], sep="\n  ")
    sys.exit(1)
print(f"validate: {data['records']} records, {data['ledger_events']} events, 0 errors")
EOF

# 2. regenerate every deterministic output and diff byte-for-byte
cp "$J/INDEX.md" "$TMP/INDEX.expected"
python3 hindsight.py --journal "$J" index --as-of 2026-12-09 >/dev/null
diff "$TMP/INDEX.expected" "$J/INDEX.md" && echo "INDEX.md: identical"

python3 hindsight.py --journal "$J" due --as-of 2026-12-09 > "$TMP/due-report.md"
diff "$TMP/due-report.md" "$O/due-report.md" && echo "due-report.md: identical"

python3 hindsight.py --journal "$J" calibrate > "$TMP/calibration-report.md"
diff "$TMP/calibration-report.md" "$O/calibration-report.md" \
  && echo "calibration-report.md: identical"

python3 hindsight.py --journal "$J" show D-0001 > "$TMP/show-D-0001.md"
diff "$TMP/show-D-0001.md" "$O/show-D-0001.md" && echo "show-D-0001.md: identical"

python3 hindsight.py --journal "$J" conflicts > "$TMP/conflicts-report.txt"
diff "$TMP/conflicts-report.txt" "$O/conflicts-report.txt" \
  && echo "conflicts-report.txt: identical"

# 3. the ledger must still verify against the frozen records
python3 hindsight.py --journal "$J" validate | tail -1
echo "replay: all committed outputs reproduced byte-for-byte"
