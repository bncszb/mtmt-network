"""Restartable publication downloader.

Progress is kept per (institute, year, core filter) in ``sync_state`` as the
largest publication ``mtid`` seen so far. Each page is upserted in the same
transaction that advances the cursor, so a crash/Ctrl-C loses at most one
page, and re-running simply continues where it stopped. Re-running a finished
year costs one request and picks up publications added since.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Iterator, Sequence
from dataclasses import dataclass
from typing import Any, Protocol

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.orm import Session

from mtmt_scraper.api import JSON, MAX_PAGE_SIZE, Page
from mtmt_scraper.models import (
    Author,
    Authorship,
    Base,
    Publication,
    PublicationInstitute,
    SyncState,
    utcnow,
)
from mtmt_scraper.parse import Row, parse_publication

_CHUNK = 500  # rows per INSERT, keeps us under SQLite's bound-variable limit


class PublicationSource(Protocol):
    """What the downloader needs from a client (``MtmtClient`` satisfies it)."""

    def publications_page(
        self,
        *,
        institute_id: int,
        year: int,
        after_mtid: int,
        core_only: bool = ...,
        size: int = ...,
    ) -> Page: ...


@dataclass(frozen=True, slots=True)
class Progress:
    institute_id: int
    year: int
    fetched: int
    total: int | None
    done: bool


def _chunks(rows: Sequence[Row], size: int = _CHUNK) -> Iterator[Sequence[Row]]:
    for i in range(0, len(rows), size):
        yield rows[i : i + size]


def _upsert(
    session: Session,
    model: type[Base],
    rows: Sequence[Row],
    keys: Iterable[str],
    *,
    skip_update: Iterable[str] = (),
) -> None:
    if not rows:
        return
    keys = list(keys)
    no_update = {*keys, *skip_update}
    for chunk in _chunks(rows):
        stmt = insert(model).values(list(chunk))
        update = {c: stmt.excluded[c] for c in chunk[0] if c not in no_update}
        stmt = (
            stmt.on_conflict_do_update(index_elements=keys, set_=update)
            if update
            else stmt.on_conflict_do_nothing(index_elements=keys)
        )
        session.execute(stmt)


def store_publications(
    session: Session,
    records: Sequence[JSON],
    *,
    institute_id: int,
    store_raw: bool = False,
) -> None:
    """Upsert a batch of API publication records (does not commit)."""
    parsed = [parse_publication(r, store_raw=store_raw) for r in records]
    if not parsed:
        return
    pub_ids = [p.publication["mtid"] for p in parsed]

    # Deduplicate authors within the batch (same person on many papers).
    authors: dict[int, Row] = {}
    for p in parsed:
        for a in p.authors:
            authors[a["mtid"]] = a

    _upsert(
        session,
        Publication,
        [p.publication for p in parsed],
        ["mtid"],
        skip_update=() if store_raw else ("raw",),
    )
    _upsert(session, Author, list(authors.values()), ["mtid"])
    # Author lists can change upstream: replace them wholesale.
    session.execute(delete(Authorship).where(Authorship.publication_id.in_(pub_ids)))
    _upsert(session, Authorship, [a for p in parsed for a in p.authorships], ["mtid"])
    _upsert(
        session,
        PublicationInstitute,
        [{"publication_id": pid, "institute_id": institute_id} for pid in pub_ids],
        ["publication_id", "institute_id"],
    )


def _state(
    session: Session, institute_id: int, year: int, core_only: bool
) -> SyncState:
    state = session.get(SyncState, (institute_id, year, core_only))
    if state is None:
        state = SyncState(
            institute_id=institute_id,
            year=year,
            core_only=core_only,
            last_mtid=0,
            fetched=0,
            done=False,
        )
        session.add(state)
        session.flush()
    return state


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
    page_size: int = MAX_PAGE_SIZE,
    on_progress: Callable[[Progress], Any] | None = None,
) -> int:
    """Download all publications of an institute between two years (inclusive).

    Returns the number of records fetched in this run.
    """
    if year_from > year_to:
        year_from, year_to = year_to, year_from
    fetched_now = 0
    for year in range(year_from, year_to + 1):
        state = _state(session, institute_id, year, core_only)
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
                session, page.content, institute_id=institute_id, store_raw=store_raw
            )
            if page.content:
                state.last_mtid = max(int(r["mtid"]) for r in page.content)
                state.fetched += len(page.content)
                fetched_now += len(page.content)
            # ``page.total`` counts what is still *after* the cursor.
            state.total = state.fetched + max(page.total - len(page.content), 0)
            state.done = len(page.content) < min(page_size, MAX_PAGE_SIZE)
            state.updated_at = utcnow()
            session.commit()
            if on_progress:
                on_progress(
                    Progress(institute_id, year, state.fetched, state.total, state.done)
                )
            if state.done:
                break
    return fetched_now


def sync_summary(session: Session) -> list[SyncState]:
    return list(
        session.scalars(
            select(SyncState).order_by(SyncState.institute_id, SyncState.year)
        )
    )


def table_counts(session: Session) -> dict[str, int]:
    return {
        model.__tablename__: session.scalar(select(func.count()).select_from(model))
        or 0
        for model in (Publication, Author, Authorship, PublicationInstitute)
    }
