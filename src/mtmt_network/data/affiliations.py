"""Storing per-authorship affiliations and tracking which are missing."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, ClassVar

from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from mtmt_network.data.models import (
    Author,
    Authorship,
    AuthorshipAffiliation,
    Base,
    Publication,
    PublicationInstitute,
    utcnow,
)
from mtmt_network.data.upsert import TableRow, chunks, update_rows, upsert

# --- rows ------------------------------------------------------------------


@dataclass(frozen=True, slots=True, kw_only=True)
class AuthorshipDetailsRow(TableRow):
    """Columns only present in ``/api/authorship`` records."""

    model: ClassVar[type[Base]] = Authorship
    mtid: int
    orcid: str | None
    affiliation_text: str | None


@dataclass(frozen=True, slots=True, kw_only=True)
class AuthorOrcidRow(TableRow):
    model: ClassVar[type[Base]] = Author
    mtid: int
    orcid: str


@dataclass(frozen=True, slots=True, kw_only=True)
class AuthorshipAffiliationRow(TableRow):
    model: ClassVar[type[Base]] = AuthorshipAffiliation
    authorship_id: int
    institute_id: int


def replace_affiliations(
    session: Session,
    publication_ids: Sequence[int],
    links: Sequence[AuthorshipAffiliationRow],
    details: Sequence[AuthorshipDetailsRow],
    orcids: Sequence[AuthorOrcidRow],
) -> None:
    """Replace the affiliations of these publications' authorships, update
    authorship details and author ORCIDs (unknown authors are ignored), and
    mark the publications as done. Does not commit."""
    for ids in chunks(list(publication_ids)):
        session.execute(
            delete(AuthorshipAffiliation).where(
                AuthorshipAffiliation.authorship_id.in_(
                    select(Authorship.mtid).where(Authorship.publication_id.in_(ids))
                )
            )
        )
    upsert(session, links)
    update_rows(session, details)
    if orcids:
        existing = set(
            session.scalars(
                select(Author.mtid).where(Author.mtid.in_([o.mtid for o in orcids]))
            )
        )
        update_rows(session, [o for o in orcids if o.mtid in existing])
    for ids in chunks(list(publication_ids)):
        session.execute(
            update(Publication)
            .where(Publication.mtid.in_(ids))
            .values(affiliations_fetched_at=utcnow())
        )


def _missing_query(institute_id: int | None) -> Any:
    stmt = select(Publication.mtid).where(Publication.affiliations_fetched_at.is_(None))
    if institute_id is not None:
        stmt = stmt.where(
            Publication.mtid.in_(
                select(PublicationInstitute.publication_id).where(
                    PublicationInstitute.institute_id == institute_id
                )
            )
        )
    return stmt


def count_missing(session: Session, institute_id: int | None = None) -> int:
    """Publications whose affiliations were never fetched."""
    sub = _missing_query(institute_id).subquery()
    return session.scalar(select(func.count()).select_from(sub)) or 0


def missing_batch(
    session: Session, institute_id: int | None = None, limit: int = 500
) -> list[int]:
    """The next ``limit`` publication ids (lowest first) lacking affiliations."""
    stmt = _missing_query(institute_id).order_by(Publication.mtid).limit(limit)
    return list(session.scalars(stmt))
