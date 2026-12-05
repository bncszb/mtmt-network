#!/usr/bin/env bash
# Faculties of health sciences of four universities: core journal articles of
# 2011-2025 (15 full years), into their own SQLite file. Only the faculties' own papers
# are downloaded, not the pool's other publications (no `download-authors`).
#
#   PTE   10215  Egészségtudományi Kar, PTE ETK                     [2006-]
#   SE    10287  Egészségtudományi Kar, SE ETK2007                  [2007-]
#   SZTE  11640  Egészségtudományi és Szociális Képzési Kar, ETSZK  [2006-]
#   DE    two faculties until 2022, then merged into the ETK:
#         17182  Egészségügyi Kar (OEC) [2007-2010]   17275  Népegészségügyi Kar (OEC) [2007-2013]
#         17195  Egészségügyi Kar (OEC) [2011-2013]   12438  Népegészségügyi Kar NK    [2014-2022]
#         12434  Egészségügyi Kar EK    [2014-2022]
#         22961  Egészségtudományi Kar ETK [2022-]  (took over the EK and NK units)
#
# The `institutes;inia` filter includes every sub-unit (departments, groups),
# so one query per unit and year is enough. The unit trees are crawled too, so
# the export can tell which faculty an author listed.
#
# Restartable: interrupt and re-run, it continues where it stopped. Units
# already downloaded (PTE, SE) cost one request per year.
# Override with env vars, e.g.  FROM=2010 TO=2024 DB=data/etk2.sqlite scripts/etk_compare.sh
set -euo pipefail

DB="${DB:-data/etk.sqlite}"
FROM="${FROM:-2011}"
TO="${TO:-2025}" # 2026 isn't complete yet (MTMT records keep arriving)
TYPE="${TYPE:-JournalArticle}"
PTE=10215
SE=10287
SZTE=11640
DE=(17182 17195 12434 17275 12438 22961)

cd "$(dirname "$0")/.."
run() { uv run mtmt-network "$@"; }

ALL=("$PTE" "$SE" "$SZTE" "${DE[@]}")
DE_IDS=$(IFS=,; echo "${DE[*]}")

echo "== Unit trees -> $DB"
for unit in "${ALL[@]}"; do
    run institutes crawl "$unit" --db "$DB"
done

echo "== Journal articles $FROM-$TO"
run download $(printf -- '-i %s ' "${ALL[@]}") --from "$FROM" --to "$TO" --type "$TYPE" --db "$DB"

run status --db "$DB"

echo "== CSV export -> out/etk_authorships.csv"
FACULTIES=(-g PTE="$PTE" -g SE="$SE" -g SZTE="$SZTE" -g DE="$DE_IDS")
run export "${FACULTIES[@]}" \
    --from "$FROM" --to "$TO" --type "$TYPE" --db "$DB" -o out/etk_authorships.csv

# Career h-index and citation totals of everyone who listed a faculty, from
# their MTMT summary table (one request per person, restartable).
echo "== Author summaries -> out/etk_authors.csv"
run author-summaries "${FACULTIES[@]}" \
    --from "$FROM" --to "$TO" --type "$TYPE" --db "$DB" -o out/etk_authors.csv
