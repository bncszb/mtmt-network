"""Storing per-authorship affiliations and tracking which are missing."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from mtmt_network.data.models import (
    Author,
    Authorship,
    AuthorshipAffiliation,
    Publication,
    PublicationInstitute,
    utcnow,
)
from mtmt_network.data.upsert import Row, chunks, upsert


def replace_affiliations(
    session: Session,
    publication_ids: Sequence[int],
    links: Sequence[Row],
    authorship_updates: Sequence[Row],
    author_orcids: Mapping[int, str],
) -> None:
    """Replace the affiliations of these publications' authorships, update
    authorship/author columns, and mark the publications as done. Does not
    commit.

    ``links`` are ``authorship_affiliations`` rows, ``authorship_updates``
    partial ``authorships`` rows (with ``mtid``), ``author_orcids`` maps
    author mtid to ORCID; unknown authors are ignored.
    """
    for ids in chunks(list(publication_ids)):
        session.execute(
            delete(AuthorshipAffiliation).where(
                AuthorshipAffiliation.authorship_id.in_(
                    select(Authorship.mtid).where(Authorship.publication_id.in_(ids))
                )
            )
        )
    upsert(session, AuthorshipAffiliation, links, ["authorship_id", "institute_id"])
    if authorship_updates:
        session.execute(update(Authorship), list(authorship_updates))
    if author_orcids:
        existing = set(
            session.scalars(
                select(Author.mtid).where(Author.mtid.in_(list(author_orcids)))
            )
        )
        rows = [
            {"mtid": k, "orcid": v} for k, v in author_orcids.items() if k in existing
        ]
        if rows:
            session.execute(update(Author), rows)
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
