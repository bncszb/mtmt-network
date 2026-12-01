"""Restartable publication downloader.

Progress is kept per (institute, year, core filter) in ``sync_state`` as the
largest publication ``mtid`` seen so far. Each page is upserted in the same
transaction that advances the cursor, so a crash/Ctrl-C loses at most one
page, and re-running simply continues where it stopped. Re-running a finished
year costs one request and picks up publications added since.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any, Protocol

from sqlalchemy.orm import Session

from mtmt_network.data.models import utcnow
from mtmt_network.data.publications import replace_publications, sync_state
from mtmt_network.data.upsert import JSON
from mtmt_network.scraper.affiliations import (
    AuthorshipSource,
    fetch_and_store_affiliations,
)
from mtmt_network.scraper.api import MAX_PAGE_SIZE, Page
from mtmt_network.scraper.parse import parse_publication
from mtmt_network.scraper.schemas import PublicationRecord


class PublicationSource(AuthorshipSource, Protocol):
    """What the downloader needs from a client (``MtmtClient`` satisfies it)."""

    def publications_page(
        self,
        *,
        institute_id: int,
        year: int,
        after_mtid: int,
        core_only: bool = ...,
        size: int = ...,
    ) -> Page[PublicationRecord]: ...


@dataclass(frozen=True, slots=True)
class Progress:
    institute_id: int
    year: int
    fetched: int
    total: int | None
    done: bool


def store_publications(
    session: Session,
    records: Sequence[PublicationRecord],
    *,
    institute_id: int,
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
    # Deduplicate authors within the batch (same person on many papers).
    authors = {a["mtid"]: a for p in parsed for a in p.authors}
    replace_publications(
        session,
        [p.publication for p in parsed],
        list(authors.values()),
        [a for p in parsed for a in p.authorships],
        institute_id=institute_id,
        keep_raw=not store_raw,
    )


def download(
    session: Session,
    client: PublicationSource,
    *,
    institute_id: int,
    year_from: int,
    year_to: int,
    core_only: bool = True,
    refresh: bool = False,
    store_raw: bool = False,
    with_affiliations: bool = True,
    workers: int = 1,
    include_unregistered: bool = False,
    page_size: int = MAX_PAGE_SIZE,
    on_progress: Callable[[Progress], Any] | None = None,
) -> int:
    """Download all publications of an institute between two years (inclusive).

    With ``with_affiliations`` each page's authorship affiliations are
    fetched (``workers`` requests in parallel) and stored in the same
    transaction as the page.

    Returns the number of records fetched in this run.
    """
    if year_from > year_to:
        year_from, year_to = year_to, year_from
    fetched_now = 0
    for year in range(year_from, year_to + 1):
        state = sync_state(session, institute_id, year, core_only)
        if refresh:
            state.last_mtid, state.fetched, state.done = 0, 0, False
        session.commit()

        while True:
            page = client.publications_page(
                institute_id=institute_id,
                year=year,
                after_mtid=state.last_mtid,
                core_only=core_only,
                size=page_size,
            )
            store_publications(
                session,
                page.items,
                institute_id=institute_id,
                raw=page.raw if store_raw else (),
            )
            if with_affiliations and page.items:
                ids = [r.mtid for r in page.items]
                fetch_and_store_affiliations(
                    session,
                    client,
                    ids,
                    workers=workers,
                    include_unregistered=include_unregistered,
                )
            if page.items:
                state.last_mtid = max(r.mtid for r in page.items)
                state.fetched += len(page.items)
                fetched_now += len(page.items)
            # ``page.total`` counts what is still *after* the cursor.
            state.total = state.fetched + max(page.total - len(page.items), 0)
            state.done = page.last
            state.updated_at = utcnow()
            session.commit()
            if on_progress:
                on_progress(
                    Progress(institute_id, year, state.fetched, state.total, state.done)
                )
            if state.done:
                break
    return fetched_now
