#!/usr/bin/env bash
# PTE ETK vs SE (SOTE) ETK: core journal articles of both faculties over the
# last 15 years, into their own SQLite file. Only the faculties' own papers are
# downloaded, not the pool's other publications (no `download-authors`).
#
#   10215  Egészségtudományi Kar, PTE ETK      [2006-]
#   10287  Egészségtudományi Kar, SE ETK2007   [2007-]
#
# The `institutes;inia` filter includes every sub-unit (departments, groups),
# so one query per faculty and year is enough. The unit trees are crawled too,
# so graph/animate can resolve the departments.
#
# Restartable: interrupt and re-run, it continues where it stopped.
# Override with env vars, e.g.  FROM=2010 TO=2024 DB=data/etk2.sqlite scripts/etk_compare.sh
set -euo pipefail

DB="${DB:-data/etk.sqlite}"
FROM="${FROM:-2011}"
TO="${TO:-2026}" # 2026 isn't complete yet
TYPE="${TYPE:-JournalArticle}"
PTE_ETK=10215
SE_ETK=10287

cd "$(dirname "$0")/.."
run() { uv run mtmt-network "$@"; }

echo "== Unit trees -> $DB"
run institutes crawl "$PTE_ETK" --db "$DB"
run institutes crawl "$SE_ETK" --db "$DB"

echo "== Journal articles $FROM-$TO"
run download -i "$PTE_ETK" -i "$SE_ETK" --from "$FROM" --to "$TO" --type "$TYPE" --db "$DB"

run status --db "$DB"

echo "== CSV export -> out/etk_authorships.csv"
run export -g PTE="$PTE_ETK" -g SE="$SE_ETK" --from "$FROM" --to "$TO" --type "$TYPE" --db "$DB" -o out/etk_authorships.csv
