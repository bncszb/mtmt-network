"""Restartable publication downloaders: by institute and by author.

Progress is kept as the largest publication ``mtid`` seen so far: per
(institute, year, filters) in ``sync_state`` and per (author, year range,
filters) in ``author_sync_state``. Each page is upserted in the same
transaction that advances the cursor, so a crash/Ctrl-C loses at most one
page, and re-running simply continues where it stopped. Re-running a finished
query costs one request and picks up publications added since.

Publications already stored, unchanged upstream and with affiliations are not
stored again (only linked to the new query), so overlapping queries, e.g.
co-authors, don't refetch the same affiliations. ``refresh`` re-stores all.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any, Protocol

from sqlalchemy.orm import Session

from mtmt_network.data.models import SyncCursor, utcnow
from mtmt_network.data.publications import (
    author_sync_state,
    link_to_author,
    link_to_institute,
    replace_publications,
    sync_state,
    up_to_date,
)
from mtmt_network.data.upsert import JSON
from mtmt_network.scraper.affiliations import (
    AuthorshipSource,
    fetch_and_store_affiliations,
)
from mtmt_network.scraper.api import MAX_PAGE_SIZE, Page, PublicationQuery
from mtmt_network.scraper.parse import parse_publication
from mtmt_network.scraper.schemas import PublicationRecord


class PublicationSource(AuthorshipSource, Protocol):
    """What the downloader needs from a client (``MtmtClient`` satisfies it)."""

    def publications_page(
        self, query: PublicationQuery, *, after_mtid: int, size: int = ...
    ) -> Page[PublicationRecord]: ...


@dataclass(frozen=True, slots=True, kw_only=True)
class DownloadOptions:
    core_only: bool = True
    otype: str | None = None
    """Publication type filter, e.g. ``JournalArticle``."""
    refresh: bool = False
    """Restart finished queries and re-store unchanged publications."""
    store_raw: bool = False
    with_affiliations: bool = True
    workers: int = 1
    """Parallel affiliation requests."""
    include_unregistered: bool = False
    page_size: int = MAX_PAGE_SIZE


@dataclass(frozen=True, slots=True)
class Progress:
    institute_id: int
    year: int
    fetched: int
    total: int | None
    done: bool


@dataclass(frozen=True, slots=True)
class AuthorProgress:
    author_id: int
    index: int
    """1-based position of the author in this run."""
    of: int
    fetched: int
    total: int | None
    done: bool


def store_publications(
    session: Session,
    records: Sequence[PublicationRecord],
    *,
    raw: Sequence[JSON] = (),
) -> None:
    """Upsert a batch of API publication records (does not commit).

    ``raw`` (parallel to ``records``) is stored in ``publications.raw`` when
    given; otherwise any previously stored raw record is kept.
    """
    store_raw = bool(raw)
    parsed = [
        parse_publication(r, raw[i] if store_raw else None)
        for i, r in enumerate(records)
    ]
    replace_publications(
        session,
        [p.publication for p in parsed],
        [a for p in parsed for a in p.authors],
        [a for p in parsed for a in p.authorships],
        keep_raw=not store_raw,
    )


def _run_query(
    session: Session,
    client: PublicationSource,
    query: PublicationQuery,
    cursor: SyncCursor,
    link: Callable[[Sequence[int]], None],
    opts: DownloadOptions,
    on_page: Callable[[], Any],
) -> int:
    """Page through ``query`` from ``cursor``, committing after each page.
    Returns the number of records fetched."""
    if opts.refresh:
        cursor.last_mtid, cursor.fetched, cursor.done = 0, 0, False
    session.commit()
    fetched = 0
    while True:  # at least once: a finished query picks up newer records
        page = client.publications_page(
            query, after_mtid=cursor.last_mtid, size=opts.page_size
        )
        fresh = (
            set()
            if opts.refresh
            else up_to_date(session, {r.mtid: r.last_modified for r in page.items})
        )
        keep = [i for i, r in enumerate(page.items) if r.mtid not in fresh]
        records = [page.items[i] for i in keep]
        raw = [page.raw[i] for i in keep] if opts.store_raw else []
        store_publications(session, records, raw=raw)
        link([r.mtid for r in page.items])
        if opts.with_affiliations and records:
            fetch_and_store_affiliations(
                session,
                client,
                [r.mtid for r in records],
                workers=opts.workers,
                include_unregistered=opts.include_unregistered,
            )
        if page.items:
            cursor.last_mtid = max(r.mtid for r in page.items)
            cursor.fetched += len(page.items)
            fetched += len(page.items)
        # ``page.total`` counts what is still *after* the cursor.
        cursor.total = cursor.fetched + max(page.total - len(page.items), 0)
        cursor.done = page.last
        cursor.updated_at = utcnow()
        session.commit()
        on_page()
        if cursor.done:
            return fetched


def download(
    session: Session,
    client: PublicationSource,
    *,
    institute_id: int,
    year_from: int,
    year_to: int,
    opts: DownloadOptions = DownloadOptions(),
    on_progress: Callable[[Progress], Any] | None = None,
) -> int:
    """Download all publications of an institute between two years (inclusive),
    one year at a time. Returns the number of records fetched in this run."""
    if year_from > year_to:
        year_from, year_to = year_to, year_from
    fetched = 0
    for year in range(year_from, year_to + 1):
        state = sync_state(
            session, institute_id, year, core_only=opts.core_only, otype=opts.otype
        )
        query = PublicationQuery(
            year_from=year,
            year_to=year,
            institute_id=institute_id,
            otype=opts.otype,
            core_only=opts.core_only,
        )

        def report(s: SyncCursor = state, y: int = year) -> None:
            if on_progress:
                on_progress(Progress(institute_id, y, s.fetched, s.total, s.done))

        fetched += _run_query(
            session,
            client,
            query,
            state,
            lambda ids: link_to_institute(session, ids, institute_id),
            opts,
            report,
        )
    return fetched


def download_authors(
    session: Session,
    client: PublicationSource,
    author_ids: Sequence[int],
    *,
    year_from: int,
    year_to: int,
    opts: DownloadOptions = DownloadOptions(),
    on_progress: Callable[[AuthorProgress], Any] | None = None,
) -> int:
    """Download the publications of each author between two years (inclusive),
    one query per author. Returns the number of records fetched in this run."""
    if year_from > year_to:
        year_from, year_to = year_to, year_from
    fetched = 0
    for i, author_id in enumerate(author_ids, 1):
        state = author_sync_state(
            session,
            author_id,
            year_from,
            year_to,
            core_only=opts.core_only,
            otype=opts.otype,
        )
        query = PublicationQuery(
            year_from=year_from,
            year_to=year_to,
            author_id=author_id,
            otype=opts.otype,
            core_only=opts.core_only,
        )

        def report(s: SyncCursor = state, a: int = author_id, n: int = i) -> None:
            if on_progress:
                on_progress(
                    AuthorProgress(a, n, len(author_ids), s.fetched, s.total, s.done)
                )

        fetched += _run_query(
            session,
            client,
            query,
            state,
            lambda ids, a=author_id: link_to_author(session, ids, a),
            opts,
            report,
        )
    return fetched
