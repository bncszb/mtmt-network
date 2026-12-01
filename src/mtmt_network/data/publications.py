"""Storing publications, authors and authorships, and download progress."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import ClassVar

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from mtmt_network.data.models import (
    Author,
    Authorship,
    Base,
    Publication,
    PublicationInstitute,
    SyncState,
    utcnow,
)
from mtmt_network.data.upsert import JSON, TableRow, chunks, upsert

# --- rows ------------------------------------------------------------------


@dataclass(frozen=True, slots=True, kw_only=True)
class PublicationRow(TableRow):
    model: ClassVar[type[Base]] = Publication
    mtid: int
    title: str | None
    published_year: int | None
    otype: str | None
    type_label: str | None
    subtype: str | None
    category: str | None
    core: bool | None
    status: str | None
    first_author: str | None
    author_count: int | None
    journal_id: int | None
    journal: str | None
    issn: str | None
    eissn: str | None
    volume: str | None
    doi: str | None
    pubmed_id: str | None
    scopus_id: str | None
    wos_id: str | None
    languages: list[str]
    keywords: list[str]
    abstract: str | None
    best_quartile: str | None
    oa_type: str | None
    citation_count: int | None
    independent_citation_count: int | None
    citation_label: str | None
    created: str | None
    last_modified: str | None
    raw: JSON | None
    fetched_at: datetime = field(default_factory=utcnow)
    affiliations_fetched_at: datetime | None = None
    """Storing a publication replaces its authorships, dropping their
    affiliations, so they have to be fetched again."""


@dataclass(frozen=True, slots=True, kw_only=True)
class PublicationInstituteRow(TableRow):
    model: ClassVar[type[Base]] = PublicationInstitute
    publication_id: int
    institute_id: int


@dataclass(frozen=True, slots=True, kw_only=True)
class AuthorRow(TableRow):
    model: ClassVar[type[Base]] = Author
    mtid: int
    family_name: str | None
    given_name: str | None
    label: str
    updated_at: datetime = field(default_factory=utcnow)


@dataclass(frozen=True, slots=True, kw_only=True)
class AuthorshipRow(TableRow):
    model: ClassVar[type[Base]] = Authorship
    mtid: int
    publication_id: int
    author_id: int | None
    position: int | None
    family_name: str | None
    given_name: str | None
    label: str | None
    kind: str
    role: str | None
    is_author: bool
    is_first: bool
    is_last: bool
    is_corresponding: bool
    share: float | None


def replace_publications(
    session: Session,
    publications: Sequence[PublicationRow],
    authors: Sequence[AuthorRow],
    authorships: Sequence[AuthorshipRow],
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
    pub_ids = [p.mtid for p in publications]
    upsert(session, publications, skip_update=[Publication.raw] if keep_raw else [])
    upsert(session, list({a.mtid: a for a in authors}.values()))
    for ids in chunks(pub_ids):
        session.execute(delete(Authorship).where(Authorship.publication_id.in_(ids)))
    upsert(session, authorships)
    upsert(
        session,
        [
            PublicationInstituteRow(publication_id=pid, institute_id=institute_id)
            for pid in pub_ids
        ],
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
