"""Command line interface: ``mtmt-scraper --help``."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Annotated

import typer

from mtmt_scraper.api import MAX_PAGE_SIZE, MtmtClient
from mtmt_scraper.db import make_session_factory
from mtmt_scraper.download import Progress, download, sync_summary, table_counts
from mtmt_scraper.graph import (
    GraphFormat,
    GraphOptions,
    build_coauthor_graph,
    write_graph,
)
from mtmt_scraper.institutes import find_institutes, update_institutes

app = typer.Typer(
    help="Download MTMT publications into SQLite and build co-authorship graphs.",
    no_args_is_help=True,
)
institutes_app = typer.Typer(help="Institute list commands.", no_args_is_help=True)
app.add_typer(institutes_app, name="institutes")

DbOption = Annotated[
    Path,
    typer.Option(
        "--db", envvar="MTMT_DB", help="SQLite database file.", dir_okay=False
    ),
]
DEFAULT_DB = Path("data/mtmt.sqlite")


@app.callback()
def _main(
    verbose: Annotated[bool, typer.Option("--verbose", "-v")] = False,
) -> None:
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.WARNING,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )


@institutes_app.command("update")
def institutes_update(db: DbOption = DEFAULT_DB) -> None:
    """Fetch the top-level institute list from MTMT and upsert it."""
    sessions = make_session_factory(db)
    with MtmtClient() as client, sessions() as session:
        n = update_institutes(session, client)
    typer.echo(f"Upserted {n} institutes into {db}")


@institutes_app.command("find")
def institutes_find(
    query: Annotated[str, typer.Argument(help="Name fragment(s) or an mtid.")],
    db: DbOption = DEFAULT_DB,
    ids_only: Annotated[
        bool, typer.Option("--id", help="Print only the id of the best match.")
    ] = False,
) -> None:
    """Look up institute ids by name (case/accent-insensitive, all words must match)."""
    sessions = make_session_factory(db)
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


@app.command("download")
def download_cmd(
    institute: Annotated[
        int, typer.Option("--institute", "-i", help="Institute mtid.")
    ],
    year_from: Annotated[int, typer.Option("--from", help="First year (inclusive).")],
    year_to: Annotated[
        int | None, typer.Option("--to", help="Last year (inclusive). Default: --from.")
    ] = None,
    db: DbOption = DEFAULT_DB,
    all_pubs: Annotated[
        bool,
        typer.Option(
            "--all",
            help="Include non-core publications too (default: core/scientific only).",
        ),
    ] = False,
    refresh: Annotated[
        bool,
        typer.Option(
            "--refresh",
            help="Re-download already fetched years from scratch (to pick up edits).",
        ),
    ] = False,
    store_raw: Annotated[
        bool,
        typer.Option(
            "--store-raw", help="Also keep the full JSON record (~25 KB/publication)."
        ),
    ] = False,
    page_size: Annotated[
        int, typer.Option(min=1, max=MAX_PAGE_SIZE, help="Records per request.")
    ] = MAX_PAGE_SIZE,
) -> None:
    """Upsert the publications of an institute between two years.

    Restartable: interrupting and re-running continues where it left off.
    """
    year_to = year_from if year_to is None else year_to

    def report(p: Progress) -> None:
        total = "?" if p.total is None else p.total
        mark = " done" if p.done else ""
        typer.echo(f"  {p.year}: {p.fetched}/{total}{mark}")

    sessions = make_session_factory(db)
    with MtmtClient() as client, sessions() as session:
        n = download(
            session,
            client,
            institute_id=institute,
            year_from=year_from,
            year_to=year_to,
            core_only=not all_pubs,
            refresh=refresh,
            store_raw=store_raw,
            page_size=page_size,
            on_progress=report,
        )
    typer.echo(f"Fetched {n} publication records this run.")


@app.command("status")
def status_cmd(db: DbOption = DEFAULT_DB) -> None:
    """Show download progress and table sizes."""
    sessions = make_session_factory(db)
    with sessions() as session:
        for name, count in table_counts(session).items():
            typer.echo(f"{name:>24}: {count}")
        states = sync_summary(session)
    if states:
        typer.echo("\ninstitute  year  core  fetched/total  state")
    for s in states:
        typer.echo(
            f"{s.institute_id:>9}  {s.year}  {'yes' if s.core_only else 'no ':>4}"
            f"  {s.fetched:>7}/{s.total if s.total is not None else '?':<6}"
            f"  {'done' if s.done else 'partial'}"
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
    db: DbOption = DEFAULT_DB,
    institute: Annotated[
        int | None,
        typer.Option(
            "--institute", "-i", help="Only papers downloaded for this institute."
        ),
    ] = None,
    year_from: Annotated[int | None, typer.Option("--from")] = None,
    year_to: Annotated[int | None, typer.Option("--to")] = None,
    max_authors: Annotated[
        int,
        typer.Option(
            help="Skip papers with more authors than this (0 = no limit).", min=0
        ),
    ] = 50,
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

    opts = GraphOptions(
        institute_id=institute,
        year_from=year_from,
        year_to=year_to,
        max_authors=max_authors or None,
        include_unregistered=include_unregistered,
        include_editors=include_editors,
    )
    sessions = make_session_factory(db)
    with sessions() as session:
        g = build_coauthor_graph(session, opts)
    files = write_graph(g, out, fmt)
    typer.echo(
        f"{g.number_of_nodes()} authors, {g.number_of_edges()} edges -> "
        + ", ".join(str(f) for f in files)
    )
