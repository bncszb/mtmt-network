# mtmt-scraper

Download publications from the [MTMT](https://m2.mtmt.hu) public API into SQLite
(SQLAlchemy) and build co-authorship networks from them, at the author or the department level.

```sh
uv sync
uv run mtmt-scraper --help
```

## Configuration

Settings are read with pydantic-settings from `MTMT_*` environment variables or a `.env`
file. You can also put them on the command line (`--db`, `--page-size`, `--max-authors`).

| variable | default | |
|---|---|---|
| `MTMT_DB` | `data/mtmt.sqlite` | SQLite file |
| `MTMT_API_BASE_URL` | `https://m2.mtmt.hu/api` | |
| `MTMT_TIMEOUT` | `60` | HTTP timeout (s) |
| `MTMT_MAX_RETRIES` | `5` | retries with exponential backoff (429/5xx/network) |
| `MTMT_REQUEST_DELAY` | `0.2` | pause after each request (s) |
| `MTMT_PAGE_SIZE` | `100` | publications per request (max 100) |
| `MTMT_CONCURRENCY` | `4` | parallel affiliation requests (1–8), or `-j N` |
| `MTMT_UNREGISTERED_AFFILIATIONS` | `false` | also fetch ORCID / free-text affiliation of authors without MTMT id (~3× more requests) |
| `MTMT_MAX_AUTHORS` | `50` | default for `graph --max-authors` |

## Commands

```sh
# 1. Top-level institutes (~540), then the full unit tree of the one you need
uv run mtmt-scraper institutes update
uv run mtmt-scraper institutes crawl 252           # ~600 SE units, restartable
uv run mtmt-scraper institutes tree 252 --depth 1 --active

# 2. Find ids (case/accent-insensitive; all words must match; departments too)
uv run mtmt-scraper institutes find semmelweis
uv run mtmt-scraper institutes find "semmelweis egyetem" --id   # -> 252
uv run mtmt-scraper institutes find idegsebeszet

# 3. Download / upsert publications for an institute between two years (inclusive)
uv run mtmt-scraper download -i 252 --from 2015 --to 2024
#    --all                include non-core publications (default: core only)
#    --refresh            re-fetch finished years from scratch (picks up upstream edits)
#    --skip-affiliations  faster; fetch them later with `affiliations`
#    --store-raw          also keep the full JSON record (~25 KB each)
#    --type JournalArticle  only this publication type (MTMT otype)
#    -i is repeatable: -i 10377 -i 10383 -i 16680

# 3b. All publications of the people affiliated with some units, in the same window.
#     People = registered authors with >= --min-papers stored papers under the
#     units (or their stored sub-units) in the window; run 3. for the units first.
uv run mtmt-scraper download-authors -u 10377 -u 10383 -u 16680 \
    --from 2011 --to 2020 --type JournalArticle --list     # preview the people
uv run mtmt-scraper download-authors -u 10377 -u 10383 -u 16680 \
    --from 2011 --to 2020 --type JournalArticle            # download, restartable
#    Papers already stored, unchanged upstream, with affiliations are only
#    linked, not re-stored, so overlapping co-authors cost one listing request.

# 4. Backfill per-author affiliations for stored papers that lack them
uv run mtmt-scraper affiliations [-i 252]

# 5. Progress and table sizes
uv run mtmt-scraper status

# 6. Networks (format from extension: .graphml / .gexf / .csv)
uv run mtmt-scraper graph -i 252 --from 2020 --to 2024 -o out/se.graphml
#    -a/--affiliated-with ID   only authors affiliated with ID or its sub-units on that paper
#    --level institute         departments as nodes instead of authors
#    --unit-depth N            with -a: roll units up N levels below it (1 = faculties)
#    --max-authors N           skip papers with more than N authors (0 = off)
#    --include-unregistered    also add authors without MTMT id (by name; noisy)
#    --include-editors         count editors / other contributors too

# 7. Animated network over a moving window (.mp4 needs ffmpeg, or .gif).
#    Main pool (red) = people with >= --pool-min-papers papers under the units,
#    as in download-authors; grey = their co-authors. Positions flow between
#    windows; people and links fade in/out.
uv run mtmt-scraper animate -u 10377 -u 10383 -u 16680 --from 2011 --to 2020 \
    --type JournalArticle -o out/anatomy.mp4
#    --window 3 --step 1        window length / step in years
#    --min-papers 2             papers in the window for a co-author to be shown
#    --label-min-papers 8       papers in the window for a name to be shown
#    --max-labels 25            at most this many names per frame
#    --spread 2.0               spring length: larger pulls tight clusters apart
#    -g NAME=ID[,ID]            colour the pool by home group (most listed), and
#                               track links between groups; e.g. -g ASZFI=10377 -g HFI=10383
#    --event 2016               dashed marker on the metric panels
#    --frames-per-step 24 --hold-frames 8 --fps 12 --seed 0
#    Side panels (computed on the pool-only network of each window): largest
#    connected share, Louvain modularity + communities, average clustering,
#    betweenness centralization + top broker, and with -g: share of links
#    between groups and modularity of the groups. Also written to
#    <out>_metrics.csv.

# 8. Flat CSV for analysis elsewhere: one row per author on each paper downloaded
#    for the groups' units, paper fields repeated (co-authorship = self-join on
#    publication_mtid). Columns: publication_mtid, year, title, subtype, journal,
#    quartile, citations, independent_citations, author_mtid (empty if
#    unregistered), name, group (the
#    group(s) the author listed on that paper). Editors are left out.
#    JournalArticle includes conference abstracts: filter on `subtype`.
uv run mtmt-network export --db data/etk.sqlite -g PTE=10215 -g SE=10287 -g SZTE=11640 \
    -g DE=17182,17195,12434,17275,12438,22961 \
    --from 2011 --to 2025 --type JournalArticle -o out/etk_authorships.csv
#    (scripts/etk_compare.sh downloads and exports these four faculties)
#    Load it back as a co-authorship graph without the database:
#      from mtmt_network.graph import read_authorships, coauthor_graph, LoadOptions
#      g = coauthor_graph(read_authorships("out/etk_authorships.csv"),
#                         LoadOptions(subtypes=("Article",), groups_only=True))
#    notebooks/etk_network.ipynb visualizes it (uv sync installs ipykernel).

# 9. Career h-index and citation totals of the people who listed the groups on a
#    stored paper in the window, from each person's MTMT summary table
#    (összefoglaló táblázat). One request per person, restartable (--refresh to
#    re-fetch). -o writes one row per person: author_mtid, name, faculty (home
#    group, the one listed most often), h_index, h_index_independent, articles,
#    article_citations[_independent], scientific_publications,
#    scientific_citations[_independent], publications, citations[_independent].
#    Citations = citing publications without dissertations, as in the table.
uv run mtmt-network author-summaries --db data/etk.sqlite -g PTE=10215 -g SE=10287 \
    -g SZTE=11640 -g DE=17182,17195,12434,17275,12438,22961 \
    --from 2011 --to 2025 --type JournalArticle -o out/etk_authors.csv

# Semmelweis-internal co-authorship network, nodes tagged with their main department:
uv run mtmt-scraper graph -i 252 -a 252 --from 2020 --to 2024 -o out/se_internal.graphml
# Faculty-level collaboration network:
uv run mtmt-scraper graph -i 252 -a 252 --level institute --unit-depth 1 -o out/faculties.csv
```

## Report: faculties of health sciences

`mtmt_network.etk` analyses the four faculties from the two CSVs (`out/etk_authorships.csv`,
`out/etk_authors.csv`) and builds a Hungarian slide deck:

```sh
uv run python -m mtmt_network.etk.report     # ~45 s -> reports/etk/
```

* `reports/etk/index.html`: the deck (arrow keys / click; print to PDF gives one slide per page)
* `reports/etk/figures/{s,m,l}/*.png`: every figure in three 16:9 sizes (1280×720, 1920×1080,
  2666×1500 px) with text scaled for each; `figures/README.md` lists them
* `reports/etk/numbers.json`: every number quoted on the slides
* `notebooks/etk_deck.ipynb`: follows the deck slide by slide with the same package
  functions (installs this repo with pip on Colab; the title slide links to it with a QR code).
  Each section ends with a "Fő gondolatok" box whose numbers come from `numbers.json`.
  Rebuild it after the deck with
  `uv run python scripts/make_deck_notebook.py notebooks/etk_deck.ipynb && uv run jupyter nbconvert --to notebook --execute --inplace notebooks/etk_deck.ipynb`

`analysis.py` holds the notebook's steps plus degree distribution fit, CPM communities, broker
removal, tie strength / neighbourhood overlap (Fronczak et al. 2021) against the h-index, and
quality per faculty. `plots.py` has one `draw_*(fig, scale, ...)` function per figure; `export()`
renders one at all sizes.

## How downloading works

* **API caps.** `/publication` returns at most 100 per page and stops any query at
  5000 results (Semmelweis had 5512 core papers in 2024 alone). Listings are therefore
  paged by keyset (`sort=mtid,asc` + `mtid > last_seen`). Paging stops when the API's own
  remaining count (`totalUncutElements`) is used up, not when a page comes back short.
* **Affiliations.** The publication listing has no structured affiliations; those come
  from `/authorship`. That endpoint returns at most **20** records per query, and each query
  takes the server ~2–3 s, so it accounts for most of the download time. Three things keep
  that time down:
  - The listing already contains every authorship id, so details are requested by id
    (`mtid;in;…`, 20 per request). The requests are independent, so `MTMT_CONCURRENCY`
    of them (default 4) run in parallel. That is a light, steady load on a public service.
  - Only registered authors ever have structured affiliations, so by default only their
    authorships are fetched: about ⅓ of all authorships.
  - Each request gives the MTMT unit(s) the author listed on that paper, plus their ORCID
    and free-text affiliation.
* **Restartable.**
  - `download`: the cursor (`sync_state.last_mtid`) is committed in the same transaction as
    each page's publications and affiliations. A killed run resumes from the last
    saved page. Re-running a finished year costs one request and picks up new papers.
  - `affiliations`: works per batch, using `publications.affiliations_fetched_at` as the marker.
  - `institutes crawl`: works per unit, using `institutes.children_fetched_at` as the marker.
* Everything is an upsert keyed by MTMT `mtid`. A publication's authorships (and so their
  affiliations) are replaced wholesale whenever the publication is fetched again.
* **Summary tables.** The h-index is not in the API. The public profile page
  (`m2.mtmt.hu/gui2/?type=authors&sel=ID&view=pubTable`) loads its table from
  `mtmt.hu/backend/200_backend.php?author=ID` (`MTMT_SUMMARY_URL`) without login: a JSON
  list with one entry per table row, `[count, ids, independent citations, ids, all
  citations, ids]`. Row 25 is the Hirsch index. The values match an h-index computed from
  the author's publications' `citationCount` / `independentCitationCount`. Impact factor
  is not public in MTMT (journals only have a `noIF` flag).
* API responses are validated with pydantic models (`schemas.py`).
* The schema is created with `create_all`. There are no migrations, so after a schema change
  start with a new DB file.

## Schema

| table | content |
|---|---|
| `institutes` | MTMT units: universities, faculties, departments (name, English name, abbreviation, kind, validity years) |
| `institute_links` | parent → child containment. A unit can have several parents over time |
| `publications` | title, year, type/subtype, journal + ISSN, DOI/PubMed/Scopus/WoS ids, keywords, abstract, best SJR quartile, citation counts, OA type |
| `authors` | registered MTMT authors (`mtid`, name, label with discipline, ORCID) |
| `authorships` | author slots per paper: position, first/last/corresponding, role, `author_id` (NULL if unregistered), ORCID, free-text affiliation |
| `authorship_affiliations` | authorship → MTMT unit(s) listed on that paper |
| `publication_institutes` | which institute download(s) a paper came from |
| `sync_state` | download cursor per (institute, year, core filter) |
| `author_summaries` | per author: h-index (all / independent citations), article, scientific and all publication counts with their citations, raw summary table |

## Graph

**Author level.** Nodes are `a:<author mtid>` with `label`, `mtid` and `papers`. They also carry
`unit` / `unit_label`: the author's most frequent affiliation in scope, rolled up by
`--unit-depth`. Use it for colouring, or for assortativity against communities.
**Institute level.** Nodes are `i:<unit mtid>` with `label`, `name_eng` and `papers`.

Edges are undirected and carry:

* `weight`: the number of papers shared
* `newman_weight`: Σ 1/(n−1) over shared papers, where n is the paper's *full* author count
  (Newman 2001). Filtering out external authors therefore doesn't inflate it.
* `first_year` / `last_year`: the span of the collaboration

## Development

```sh
uv run ruff format && uv run ruff check && uv run ty check && uv run pytest
```
