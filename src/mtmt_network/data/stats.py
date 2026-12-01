"""Summary counts of the stored data."""

from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from mtmt_network.data.models import (
    Author,
    Authorship,
    AuthorshipAffiliation,
    Institute,
    InstituteLink,
    Publication,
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
        )
    }
