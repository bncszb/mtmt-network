"""Command line interface: ``mtmt-scraper --help``."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Annotated

import typer

from mtmt_network.config import Settings, get_settings
from mtmt_network.data.affiliations import count_missing
from mtmt_network.data.authors import affiliated_authors, home_groups
from mtmt_network.data.db import make_session_factory
from mtmt_network.data.export import export_author_summaries, export_authorships
from mtmt_network.data.institutes import find_institutes, institute_tree
from mtmt_network.data.stats import author_sync_summary, sync_summary, table_counts
from mtmt_network.graph import (
    GraphFormat,
    GraphLevel,
    GraphOptions,
    build_graph,
    write_graph,
)
from mtmt_network.graph.animate import AnimationOptions, animate
from mtmt_network.scraper.affiliations import (
    BackfillProgress,
    backfill_affiliations,
)
from mtmt_network.scraper.api import MAX_PAGE_SIZE, MtmtClient
from mtmt_network.scraper.download import (
    AuthorProgress,
    DownloadOptions,
    Progress,
    download,
    download_authors,
)
from mtmt_network.scraper.institutes import (
    CrawlProgress,
    crawl_institute_tree,
    update_institutes,
)
from mtmt_network.scraper.summaries import SummaryProgress, fetch_summaries

app = typer.Typer(
    help="Download MTMT publications into SQLite and build co-authorship graphs.",
    no_args_is_help=True,
)
institutes_app = typer.Typer(help="Institute list commands.", no_args_is_help=True)
app.add_typer(institutes_app, name="institutes")

DbOption = Annotated[
    Path | None,
    typer.Option(
        "--db",
        help="SQLite database file. Default: MTMT_DB / .env / data/mtmt.sqlite.",
        dir_okay=False,
    ),
]


ConcurrencyOption = Annotated[
    int | None,
    typer.Option(
        "--concurrency",
        "-j",
        min=1,
        max=8,
        help="Parallel affiliation requests (MTMT_CONCURRENCY, default 4).",
    ),
]


def _settings(db: Path | None) -> Settings:
    settings = get_settings()
    return settings.model_copy(update={"db": db}) if db else settings


@app.callback()
def _main(
    verbose: Annotated[bool, typer.Option("--verbose", "-v")] = False,
) -> None:
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.WARNING,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )


@institutes_app.command("update")
def institutes_update(db: DbOption = None) -> None:
    """Fetch the top-level institute list from MTMT and upsert it.

    Use `institutes crawl ID` afterwards for faculties/departments.
    """
    cfg = _settings(db)
    sessions = make_session_factory(cfg.db)
    with MtmtClient(cfg) as client, sessions() as session:
        n = update_institutes(session, client)
    typer.echo(f"Upserted {n} institutes into {cfg.db}")


@institutes_app.command("find")
def institutes_find(
    query: Annotated[str, typer.Argument(help="Name fragment(s) or an mtid.")],
    db: DbOption = None,
    ids_only: Annotated[
        bool, typer.Option("--id", help="Print only the id of the best match.")
    ] = False,
) -> None:
    """Look up institute ids by name (case/accent-insensitive, all words must match)."""
    cfg = _settings(db)
    sessions = make_session_factory(cfg.db)
    with sessions() as session:
        hits = find_institutes(session, query)
    if not hits:
        typer.echo("No match. Did you run `mtmt-scraper institutes update`?", err=True)
        raise typer.Exit(1)
    if ids_only:
        typer.echo(hits[0].mtid)
        return
    for inst in hits:
        eng = (
            f"  ({inst.name_eng})"
            if inst.name_eng and inst.name_eng != inst.name
            else ""
        )
        typer.echo(f"{inst.mtid:>8}  {inst.label}{eng}")


@institutes_app.command("crawl")
def institutes_crawl(
    institute: Annotated[int, typer.Argument(help="Root unit mtid, e.g. 252.")],
    db: DbOption = None,
    refresh: Annotated[
        bool, typer.Option("--refresh", help="Re-fetch already crawled units.")
    ] = False,
) -> None:
    """Fetch all sub-units (faculties, departments, ...) of an institute.

    Restartable: re-running skips units whose children are already stored.
    """

    def report(p: CrawlProgress) -> None:
        typer.echo(
            f"  [{p.done_units} done, {p.pending_units} queued] "
            f"{p.label}: {p.children} sub-units"
        )

    cfg = _settings(db)
    sessions = make_session_factory(cfg.db)
    with MtmtClient(cfg) as client, sessions() as session:
        n = crawl_institute_tree(
            session, client, institute, refresh=refresh, on_progress=report
        )
        size = len(institute_tree(session, institute))
    typer.echo(f"Crawled {n} units this run; the subtree has {size} units.")


@institutes_app.command("tree")
def institutes_tree_cmd(
    institute: Annotated[int, typer.Argument(help="Root unit mtid.")],
    db: DbOption = None,
    depth: Annotated[
        int | None, typer.Option("--depth", "-d", help="Maximum depth to show.")
    ] = None,
    active: Annotated[
        bool, typer.Option("--active", help="Hide units that no longer exist.")
    ] = False,
) -> None:
    """Print the stored sub-unit hierarchy (run `institutes crawl` first)."""
    cfg = _settings(db)
    sessions = make_session_factory(cfg.db)
    with sessions() as session:
        rows = institute_tree(session, institute, depth)
    if not rows:
        typer.echo(f"Unknown institute {institute}.", err=True)
        raise typer.Exit(1)
    for d, inst in rows:
        if active and inst.valid_to_year is not None:
            continue
        kind = f" <{inst.kind}>" if inst.kind else ""
        typer.echo(f"{'  ' * d}{inst.mtid:>6}  {inst.label}{kind}")


AllPubsOption = Annotated[
    bool,
    typer.Option(
        "--all",
        help="Include non-core publications too (default: core/scientific only).",
    ),
]
TypeOption = Annotated[
    str | None,
    typer.Option(
        "--type",
        help="Only this publication type (MTMT otype), e.g. JournalArticle.",
    ),
]
RefreshOption = Annotated[
    bool,
    typer.Option(
        "--refresh",
        help="Re-download finished queries from scratch (to pick up edits).",
    ),
]
StoreRawOption = Annotated[
    bool,
    typer.Option(
        "--store-raw", help="Also keep the full JSON record (~25 KB/publication)."
    ),
]
SkipAffiliationsOption = Annotated[
    bool,
    typer.Option(
        "--skip-affiliations",
        help="Don't fetch per-author department affiliations (faster; "
        "backfill later with `affiliations`).",
    ),
]
PageSizeOption = Annotated[
    int | None,
    typer.Option(
        min=1, max=MAX_PAGE_SIZE, help="Records per request (MTMT_PAGE_SIZE)."
    ),
]


@app.command("download")
def download_cmd(
    institutes: Annotated[
        list[int],
        typer.Option("--institute", "-i", help="Institute mtid (repeatable)."),
    ],
    year_from: Annotated[int, typer.Option("--from", help="First year (inclusive).")],
    year_to: Annotated[
        int | None, typer.Option("--to", help="Last year (inclusive). Default: --from.")
    ] = None,
    db: DbOption = None,
    otype: TypeOption = None,
    all_pubs: AllPubsOption = False,
    refresh: RefreshOption = False,
    store_raw: StoreRawOption = False,
    skip_affiliations: SkipAffiliationsOption = False,
    concurrency: ConcurrencyOption = None,
    page_size: PageSizeOption = None,
) -> None:
    """Upsert the publications of institutes between two years.

    Restartable: interrupting and re-running continues where it left off.
    """
    year_to = year_from if year_to is None else year_to

    def report(p: Progress) -> None:
        total = "?" if p.total is None else p.total
        mark = " done" if p.done else ""
        typer.echo(f"  {p.institute_id} {p.year}: {p.fetched}/{total}{mark}")

    cfg = _settings(db)
    opts = DownloadOptions(
        core_only=not all_pubs,
        otype=otype,
        refresh=refresh,
        store_raw=store_raw,
        with_affiliations=not skip_affiliations,
        workers=concurrency or cfg.concurrency,
        include_unregistered=cfg.unregistered_affiliations,
        page_size=page_size or cfg.page_size,
    )
    sessions = make_session_factory(cfg.db)
    n = 0
    with MtmtClient(cfg) as client, sessions() as session:
        for institute in institutes:
            n += download(
                session,
                client,
                institute_id=institute,
                year_from=year_from,
                year_to=year_to,
                opts=opts,
                on_progress=report,
            )
    typer.echo(f"Fetched {n} publication records this run.")


@app.command("download-authors")
def download_authors_cmd(
    units: Annotated[
        list[int],
        typer.Option(
            "--unit",
            "-u",
            help="Select people affiliated with this unit or its stored "
            "sub-units (repeatable).",
        ),
    ],
    year_from: Annotated[int, typer.Option("--from", help="First year (inclusive).")],
    year_to: Annotated[int, typer.Option("--to", help="Last year (inclusive).")],
    min_papers: Annotated[
        int,
        typer.Option(
            "--min-papers",
            min=1,
            help="Only people with at least this many stored papers under the "
            "units in the window.",
        ),
    ] = 2,
    list_only: Annotated[
        bool, typer.Option("--list", help="Only list the selected people.")
    ] = False,
    db: DbOption = None,
    otype: TypeOption = None,
    all_pubs: AllPubsOption = False,
    refresh: RefreshOption = False,
    store_raw: StoreRawOption = False,
    skip_affiliations: SkipAffiliationsOption = False,
    concurrency: ConcurrencyOption = None,
    page_size: PageSizeOption = None,
) -> None:
    """Download all publications, in the same window, of the people affiliated
    with the given units.

    People are selected from already stored papers (run `download -i` for the
    units first; `--type` also applies to the selection). Restartable.
    """
    cfg = _settings(db)
    sessions = make_session_factory(cfg.db)
    with sessions() as session:
        people = affiliated_authors(
            session, units, year_from, year_to, min_papers=min_papers, otype=otype
        )
    typer.echo(f"{len(people)} people with >= {min_papers} papers under {units}.")
    if list_only or not people:
        for a in people:
            typer.echo(f"  {a.author_id:>9}  {a.papers:>4}  {a.label}")
        return

    def report(p: AuthorProgress) -> None:
        total = "?" if p.total is None else p.total
        mark = " done" if p.done else ""
        typer.echo(f"  [{p.index}/{p.of}] {p.author_id}: {p.fetched}/{total}{mark}")

    opts = DownloadOptions(
        core_only=not all_pubs,
        otype=otype,
        refresh=refresh,
        store_raw=store_raw,
        with_affiliations=not skip_affiliations,
        workers=concurrency or cfg.concurrency,
        include_unregistered=cfg.unregistered_affiliations,
        page_size=page_size or cfg.page_size,
    )
    with MtmtClient(cfg) as client, sessions() as session:
        n = download_authors(
            session,
            client,
            [a.author_id for a in people],
            year_from=year_from,
            year_to=year_to,
            opts=opts,
            on_progress=report,
        )
    typer.echo(f"Fetched {n} publication records this run.")


@app.command("affiliations")
def affiliations_cmd(
    db: DbOption = None,
    institute: Annotated[
        int | None,
        typer.Option(
            "--institute", "-i", help="Only papers downloaded for this institute."
        ),
    ] = None,
    concurrency: ConcurrencyOption = None,
) -> None:
    """Fetch per-author affiliations for stored papers that lack them.

    Restartable; only needed after `download --skip-affiliations`.
    """

    def report(p: BackfillProgress) -> None:
        typer.echo(f"  {p.done}/{p.total} publications")

    cfg = _settings(db)
    sessions = make_session_factory(cfg.db)
    with MtmtClient(cfg) as client, sessions() as session:
        n = backfill_affiliations(
            session,
            client,
            institute_id=institute,
            workers=concurrency or cfg.concurrency,
            include_unregistered=cfg.unregistered_affiliations,
            on_progress=report,
        )
    typer.echo(f"Fetched affiliations for {n} publications.")


@app.command("status")
def status_cmd(db: DbOption = None) -> None:
    """Show download progress and table sizes."""
    cfg = _settings(db)
    sessions = make_session_factory(cfg.db)
    with sessions() as session:
        for name, count in table_counts(session).items():
            typer.echo(f"{name:>24}: {count}")
        typer.echo(f"{'missing affiliations':>24}: {count_missing(session)}")
        states = sync_summary(session)
        authors = author_sync_summary(session)
    if states:
        typer.echo("\ninstitute  year  core  type            fetched/total  state")
    for s in states:
        typer.echo(
            f"{s.institute_id:>9}  {s.year}  {'yes' if s.core_only else 'no ':>4}"
            f"  {s.otype or 'any':<14}"
            f"  {s.fetched:>7}/{s.total if s.total is not None else '?':<6}"
            f"  {'done' if s.done else 'partial'}"
        )
    if authors:
        typer.echo("\nauthor window  type            authors done  fetched")
    for a in authors:
        typer.echo(
            f"{a.year_from}-{a.year_to}      {a.otype or 'any':<14}"
            f"  {a.done:>4}/{a.authors:<4}  {a.fetched:>7}"
        )


@app.command("graph")
def graph_cmd(
    out: Annotated[
        Path,
        typer.Option(
            "--out",
            "-o",
            help="Output file. Format from extension: .graphml, .gexf or .csv "
            "(csv writes <name>_nodes.csv and <name>_edges.csv).",
        ),
    ],
    db: DbOption = None,
    institute: Annotated[
        int | None,
        typer.Option(
            "--institute", "-i", help="Only papers downloaded for this institute."
        ),
    ] = None,
    affiliated_with: Annotated[
        int | None,
        typer.Option(
            "--affiliated-with",
            "-a",
            help="Only authors affiliated (on that paper) with this unit or its "
            "sub-units, e.g. 252 for Semmelweis staff only.",
        ),
    ] = None,
    level: Annotated[
        str,
        typer.Option(help="author: co-authorship network; institute: units as nodes."),
    ] = "author",
    unit_depth: Annotated[
        int | None,
        typer.Option(
            help="With --affiliated-with: roll units up to N levels below it "
            "(1 = faculties).",
            min=0,
        ),
    ] = None,
    year_from: Annotated[int | None, typer.Option("--from")] = None,
    year_to: Annotated[int | None, typer.Option("--to")] = None,
    max_authors: Annotated[
        int | None,
        typer.Option(
            help="Skip papers with more authors than this (0 = no limit). "
            "Default: MTMT_MAX_AUTHORS (50).",
            min=0,
        ),
    ] = None,
    include_unregistered: Annotated[
        bool,
        typer.Option(
            help="Also add authors without an MTMT id (matched by name; noisy)."
        ),
    ] = False,
    include_editors: Annotated[
        bool, typer.Option(help="Count editors/other contributors as well.")
    ] = False,
) -> None:
    """Build a weighted co-authorship graph from the database."""
    suffix = out.suffix.lower().lstrip(".")
    if suffix not in ("graphml", "gexf", "csv"):
        raise typer.BadParameter(
            "use a .graphml, .gexf or .csv file", param_hint="--out"
        )
    fmt: GraphFormat = suffix
    if level not in ("author", "institute"):
        raise typer.BadParameter("author or institute", param_hint="--level")
    graph_level: GraphLevel = level
    if unit_depth is not None and affiliated_with is None:
        raise typer.BadParameter(
            "needs --affiliated-with (the root unit)", param_hint="--unit-depth"
        )

    cfg = _settings(db)
    limit = cfg.max_authors if max_authors is None else max_authors
    opts = GraphOptions(
        institute_id=institute,
        year_from=year_from,
        year_to=year_to,
        max_authors=limit or None,
        include_unregistered=include_unregistered,
        include_editors=include_editors,
        affiliated_with=affiliated_with,
        level=graph_level,
        unit_depth=unit_depth,
    )
    sessions = make_session_factory(cfg.db)
    with sessions() as session:
        report = build_graph(session, opts)
    for w in report.warnings:
        typer.echo(f"warning: {w}", err=True)
    if report.papers_without_affiliations and (
        affiliated_with is not None or graph_level == "institute"
    ):
        typer.echo(
            f"warning: {report.papers_without_affiliations} papers in scope have no "
            "affiliation data yet; run `mtmt-scraper affiliations`.",
            err=True,
        )
    g = report.graph
    files = write_graph(g, out, fmt)
    typer.echo(
        f"{report.papers_used} papers ({report.papers_skipped_large} skipped as too "
        f"large) -> {g.number_of_nodes()} {graph_level} nodes, "
        f"{g.number_of_edges()} edges -> " + ", ".join(str(f) for f in files)
    )


def _parse_group(spec: str) -> tuple[str, tuple[int, ...]]:
    name, sep, ids = spec.partition("=")
    try:
        units = tuple(int(i) for i in ids.split(",") if i.strip())
    except ValueError:
        units = ()
    if not sep or not name.strip() or not units:
        raise typer.BadParameter(f"expected NAME=ID[,ID...], got {spec!r}")
    return name.strip(), units


@app.command("export")
def export_cmd(
    groups: Annotated[
        list[str],
        typer.Option(
            "--group",
            "-g",
            help="NAME=ID[,ID]: units downloaded with `download -i` (repeatable).",
        ),
    ],
    year_from: Annotated[int, typer.Option("--from", help="First year (inclusive).")],
    year_to: Annotated[int, typer.Option("--to", help="Last year (inclusive).")],
    output: Annotated[
        Path, typer.Option("--output", "-o", dir_okay=False, help="CSV file.")
    ],
    db: DbOption = None,
    otype: TypeOption = None,
) -> None:
    """Write one CSV row per author on each paper downloaded for the groups'
    units, with the paper's fields and the group the author listed on it."""
    cfg = _settings(db)
    sessions = make_session_factory(cfg.db)
    with sessions() as session:
        report = export_authorships(
            session,
            [_parse_group(g) for g in groups],
            year_from,
            year_to,
            output,
            otype=otype,
        )
    typer.echo(f"{report.publications} papers, {report.rows} rows -> {report.path}")


@app.command("author-summaries")
def author_summaries_cmd(
    groups: Annotated[
        list[str],
        typer.Option(
            "--group",
            "-g",
            help="NAME=ID[,ID]: select the people who listed these units "
            "(or sub-units) on a stored paper in the window (repeatable).",
        ),
    ],
    year_from: Annotated[int, typer.Option("--from", help="First year (inclusive).")],
    year_to: Annotated[int, typer.Option("--to", help="Last year (inclusive).")],
    output: Annotated[
        Path | None,
        typer.Option(
            "--output",
            "-o",
            dir_okay=False,
            help="Also write one CSV row per person: home group and totals.",
        ),
    ] = None,
    db: DbOption = None,
    otype: TypeOption = None,
    refresh: Annotated[
        bool, typer.Option("--refresh", help="Re-fetch people already stored.")
    ] = False,
    list_only: Annotated[
        bool, typer.Option("--list", help="Only count the selected people.")
    ] = False,
) -> None:
    """Fetch each person's MTMT summary table: career h-index (all and
    independent citations), publication and citation totals.

    One request per person to the backend of the public profile page.
    Restartable: people already stored are skipped.
    """
    cfg = _settings(db)
    sessions = make_session_factory(cfg.db)
    parsed = [_parse_group(g) for g in groups]
    with sessions() as session:
        people = sorted(
            home_groups(session, dict(parsed), year_from, year_to, otype=otype)
        )
    typer.echo(f"{len(people)} people listed {', '.join(n for n, _ in parsed)}.")
    if list_only or not people:
        return

    def report(p: SummaryProgress) -> None:
        if p.error:
            typer.echo(f"  [{p.index}/{p.of}] {p.author_id}: skipped ({p.error})")
        else:
            typer.echo(f"  [{p.index}/{p.of}] {p.author_id}: h-index {p.h_index}")

    with MtmtClient(cfg) as client, sessions() as session:
        n = fetch_summaries(
            session, client, people, refresh=refresh, on_progress=report
        )
    typer.echo(f"Fetched {n} summary tables this run.")
    if output is not None:
        with sessions() as session:
            r = export_author_summaries(
                session, parsed, year_from, year_to, output, otype=otype
            )
        typer.echo(f"{r.authors} people ({r.with_summary} with summary) -> {r.path}")


@app.command("animate")
def animate_cmd(
    units: Annotated[
        list[int],
        typer.Option(
            "--unit",
            "-u",
            help="Units defining the main pool, with their stored sub-units "
            "(repeatable).",
        ),
    ],
    year_from: Annotated[int, typer.Option("--from", help="First year (inclusive).")],
    year_to: Annotated[int, typer.Option("--to", help="Last year (inclusive).")],
    out: Annotated[
        Path, typer.Option("--out", "-o", help="Output file: .mp4 (ffmpeg) or .gif.")
    ],
    db: DbOption = None,
    otype: TypeOption = None,
    groups: Annotated[
        list[str] | None,
        typer.Option(
            "--group",
            "-g",
            help="NAME=ID[,ID...]: colour pool members by the group they list "
            "most often and track links between groups (repeatable), e.g. "
            "-g ASZFI=10377 -g HFI=10383.",
        ),
    ] = None,
    events: Annotated[
        list[float] | None,
        typer.Option("--event", help="Mark this time on the metric panels, e.g. 2016."),
    ] = None,
    window: Annotated[
        int, typer.Option("--window", min=1, help="Window length in years.")
    ] = 3,
    step: Annotated[
        int, typer.Option("--step", min=1, help="Years the window moves per step.")
    ] = 1,
    pool_min_papers: Annotated[
        int,
        typer.Option(
            "--pool-min-papers",
            min=1,
            help="Papers under the units in the whole period to be in the main "
            "pool (as in download-authors --min-papers).",
        ),
    ] = 2,
    min_papers: Annotated[
        int,
        typer.Option(
            "--min-papers",
            min=1,
            help="Papers in the window for a co-author outside the pool to be shown.",
        ),
    ] = 2,
    label_min_papers: Annotated[
        int,
        typer.Option(
            "--label-min-papers",
            min=1,
            help="Papers in the window for a name to be shown.",
        ),
    ] = 8,
    max_labels: Annotated[
        int,
        typer.Option("--max-labels", min=0, help="At most this many names per frame."),
    ] = 25,
    spread: Annotated[
        float,
        typer.Option(
            "--spread", min=0.1, help="Spring length multiplier: larger = looser."
        ),
    ] = 2.0,
    max_authors: Annotated[
        int,
        typer.Option(
            "--max-authors", min=0, help="Skip papers with more authors (0 = off)."
        ),
    ] = 50,
    frames_per_step: Annotated[
        int, typer.Option("--frames-per-step", min=1, help="Transition frames.")
    ] = 24,
    hold_frames: Annotated[
        int, typer.Option("--hold-frames", min=0, help="Still frames per window.")
    ] = 8,
    fps: Annotated[int, typer.Option("--fps", min=1)] = 12,
    seed: Annotated[int, typer.Option("--seed", help="Layout random seed.")] = 0,
) -> None:
    """Animate the co-authorship network of the main pool over a moving window,
    with structure metrics of the pool network beside it.

    Main pool: people with >= --pool-min-papers papers under the units in the
    period (coloured by --group if given). Grey: their co-authors. The metrics
    are also written to <out>_metrics.csv.
    """
    opts = AnimationOptions(
        units=tuple(units),
        year_from=year_from,
        year_to=year_to,
        groups=tuple(_parse_group(g) for g in groups or []),
        events=tuple(events or []),
        window_years=window,
        step_years=step,
        otype=otype,
        pool_min_papers=pool_min_papers,
        min_papers=min_papers,
        label_min_papers=label_min_papers,
        max_labels=max_labels,
        spread=spread,
        max_authors=max_authors or None,
        frames_per_step=frames_per_step,
        hold_frames=hold_frames,
        fps=fps,
        seed=seed,
    )
    cfg = _settings(db)
    sessions = make_session_factory(cfg.db)
    with sessions() as session:
        report = animate(session, opts, out)

    def pct(v: float | None) -> str:
        return "   -" if v is None else f"{v:4.2f}"

    typer.echo(
        "window      pool  co-auth  largest  comm  modul  clust  centr"
        + ("  between  grp-mod" if opts.groups else "")
    )
    for s in report.snapshots:
        m = s.metrics
        line = (
            f"{s.window.label:<10} {m.nodes:>5}  {s.graph.number_of_nodes() - m.nodes:>7}"
            f"  {pct(m.largest_share):>7}  {m.communities:>4}  {pct(m.modularity):>5}"
            f"  {pct(m.clustering):>5}  {pct(m.betweenness_centralization):>5}"
        )
        if opts.groups:
            line += f"  {pct(m.cross_group_share):>7}  {pct(m.group_modularity):>7}"
        typer.echo(line)
    if not report.frames:
        typer.echo("Nothing to draw: no papers in scope.", err=True)
        raise typer.Exit(1)
    typer.echo(f"{report.frames} frames -> {out}")
    if report.metrics_path:
        typer.echo(f"metrics -> {report.metrics_path}")
