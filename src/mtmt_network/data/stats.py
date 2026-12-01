"""Summary counts of the stored data."""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from mtmt_network.data.models import (
    Author,
    Authorship,
    AuthorshipAffiliation,
    AuthorSyncState,
    Institute,
    InstituteLink,
    Publication,
    PublicationAuthorQuery,
    PublicationInstitute,
    SyncState,
)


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
        for model in (
            Institute,
            InstituteLink,
            Publication,
            Author,
            Authorship,
            AuthorshipAffiliation,
            PublicationInstitute,
            PublicationAuthorQuery,
        )
    }


@dataclass(frozen=True, slots=True)
class AuthorDownloads:
    year_from: int
    year_to: int
    otype: str
    authors: int
    done: int
    fetched: int


def author_sync_summary(session: Session) -> list[AuthorDownloads]:
    """Author download progress, grouped by window and type filter."""
    stmt = (
        select(
            AuthorSyncState.year_from,
            AuthorSyncState.year_to,
            AuthorSyncState.otype,
            func.count(),
            func.count().filter(AuthorSyncState.done),
            func.sum(AuthorSyncState.fetched),
        )
        .group_by(
            AuthorSyncState.year_from, AuthorSyncState.year_to, AuthorSyncState.otype
        )
        .order_by(AuthorSyncState.year_from, AuthorSyncState.year_to)
    )
    return [
        AuthorDownloads(f, t, o, n, d, x or 0)
        for f, t, o, n, d, x in session.execute(stmt)
    ]
