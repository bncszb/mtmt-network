# mtmt-scraper

Download publications from the [MTMT](https://m2.mtmt.hu) public API into SQLite
(SQLAlchemy) and build co-authorship networks from them.

```sh
uv sync
uv run mtmt-scraper --help
```

The database defaults to `data/mtmt.sqlite`. Override it with `--db PATH` or `MTMT_DB=PATH`.

## Commands

```sh
# 1. Refresh the institute list (top-level institutes, ~540)
uv run mtmt-scraper institutes update

# 2. Find an institute id (case/accent-insensitive; all words must match)
uv run mtmt-scraper institutes find semmelweis
uv run mtmt-scraper institutes find "semmelweis egyetem" --id   # -> 252

# 3. Download / upsert publications for an institute between two years (inclusive)
uv run mtmt-scraper download -i 252 --from 2015 --to 2024
#    --all        include non-core publications (default: core only)
#    --refresh    re-fetch finished years from scratch (picks up upstream edits)
#    --store-raw  also keep the full JSON record (~25 KB each)

# 4. Progress and table sizes
uv run mtmt-scraper status

# 5. Co-authorship graph (format from extension: .graphml / .gexf / .csv)
uv run mtmt-scraper graph -i 252 --from 2020 --to 2024 -o out/se.graphml
#    --max-authors N            skip papers with more than N authors (default 50, 0 = off)
#    --include-unregistered     also add authors without MTMT id (by name; noisy)
#    --include-editors          count editors / other contributors too
```

## How downloading works

* The API refuses page sizes above 100 and stops any query at **5000 results**.
  (Semmelweis had 5512 core publications in 2024 alone.)
  So the downloader goes one year at a time and pages by keyset
  (`sort=mtid,asc` + `mtid > last_seen`), never by page number. That gets around the cap.
* **Restartable**: the cursor (`sync_state.last_mtid`) is committed in the same
  transaction as each page's upsert. If a run is killed, the next run picks up from the last
  saved page. Re-running a finished year costs one request, which fetches any
  publications added since.
* Everything is an upsert keyed by MTMT `mtid`. A publication's authorships are
  replaced wholesale on each fetch.

## Schema

| table | content |
|---|---|
| `institutes` | top-level MTMT institutes |
| `publications` | title, year, type/subtype, journal + ISSN, DOI/PubMed/Scopus/WoS ids, keywords, abstract, best SJR quartile, citation counts, OA type |
| `authors` | registered MTMT authors (`mtid`, name, label with discipline) |
| `authorships` | author slots per paper: position, first/last/corresponding, role, `author_id` (NULL if unregistered), label with affiliations |
| `publication_institutes` | which institute download(s) a paper came from |
| `sync_state` | download cursor per (institute, year, core filter) |

## Graph

Nodes are `a:<author mtid>` with the attributes `label`, `mtid`, and `papers`. Edges are undirected and carry:

* `weight`: the number of papers the two authors share
* `newman_weight`: Σ 1/(n−1) over shared papers with n authors (Newman 2001)
* `first_year` / `last_year`: the span of the collaboration

## Development

```sh
uv run ruff format && uv run ruff check && uv run ty check && uv run pytest
```
