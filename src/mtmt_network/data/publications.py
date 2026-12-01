"""Storing publications, authors and authorships, and download progress."""

from __future__ import annotations

from collections.abc import Sequence

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from mtmt_network.data.models import (
    Author,
    Authorship,
    Publication,
    PublicationInstitute,
    SyncState,
)
from mtmt_network.data.upsert import Row, chunks, upsert


def replace_publications(
    session: Session,
    publications: Sequence[Row],
    authors: Sequence[Row],
    authorships: Sequence[Row],
    *,
    institute_id: int,
    keep_raw: bool = False,
) -> None:
    """Upsert publications and authors, and replace the publications' author
    lists wholesale (they can change upstream). Does not commit.

    ``keep_raw`` keeps any previously stored ``publications.raw``.
    """
    if not publications:
        return
    pub_ids = [p["mtid"] for p in publications]
    upsert(
        session,
        Publication,
        # Authorships are replaced below, which drops their affiliations.
        [{**p, "affiliations_fetched_at": None} for p in publications],
        ["mtid"],
        skip_update=("raw",) if keep_raw else (),
    )
    upsert(session, Author, list(authors), ["mtid"])
    for ids in chunks(pub_ids):
        session.execute(delete(Authorship).where(Authorship.publication_id.in_(ids)))
    upsert(session, Authorship, list(authorships), ["mtid"])
    upsert(
        session,
        PublicationInstitute,
        [{"publication_id": pid, "institute_id": institute_id} for pid in pub_ids],
        ["publication_id", "institute_id"],
    )


def authorship_ids(
    session: Session, publication_ids: Sequence[int], *, registered_only: bool = False
) -> list[int]:
    """Stored authorship ids of these publications, sorted. With
    ``registered_only``, only authorships linked to an MTMT author."""
    out: list[int] = []
    for ids in chunks(list(publication_ids)):
        stmt = select(Authorship.mtid).where(Authorship.publication_id.in_(ids))
        if registered_only:
            stmt = stmt.where(Authorship.author_id.is_not(None))
        out.extend(session.scalars(stmt))
    return sorted(out)


def sync_state(
    session: Session, institute_id: int, year: int, core_only: bool
) -> SyncState:
    """The download cursor for (institute, year, core filter), created if new."""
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
