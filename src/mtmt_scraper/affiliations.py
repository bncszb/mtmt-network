"""Per-authorship affiliations (department level), ORCID and affiliation text.

The publication listing only has authorship snippets, without affiliations.
They come from ``/api/authorship`` queried in bulk for up to 100
publications at a time.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any, Protocol

from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from mtmt_scraper.api import MAX_PAGE_SIZE, Page
from mtmt_scraper.institutes import upsert_institute_snippets
from mtmt_scraper.models import (
    Author,
    Authorship,
    AuthorshipAffiliation,
    Publication,
    PublicationInstitute,
    utcnow,
)
from mtmt_scraper.schemas import AuthorshipRecord, InstituteRecord
from mtmt_scraper.upsert import Row, chunks, upsert


class AuthorshipSource(Protocol):
    def authorships_page(
        self, *, publication_ids: Sequence[int], after_mtid: int
    ) -> Page[AuthorshipRecord]: ...


def fetch_authorships(
    client: AuthorshipSource, publication_ids: Sequence[int]
) -> list[AuthorshipRecord]:
    out: list[AuthorshipRecord] = []
    after = 0
    while True:
        page = client.authorships_page(
            publication_ids=publication_ids, after_mtid=after
        )
        out.extend(page.items)
        if len(page.items) < MAX_PAGE_SIZE:
            return out
        after = max(a.mtid for a in page.items)


def store_affiliations(
    session: Session,
    publication_ids: Sequence[int],
    records: Sequence[AuthorshipRecord],
) -> int:
    """Store affiliations for already-stored authorships of these publications
    and mark the publications as done (does not commit). Returns the number
    of affiliation rows written."""
    if not publication_ids:
        return 0
    known: set[int] = set()
    for ids in chunks(list(publication_ids)):
        known.update(
            session.scalars(
                select(Authorship.mtid).where(Authorship.publication_id.in_(ids))
            )
        )

    institutes: list[InstituteRecord] = []
    links: list[Row] = []
    authorship_updates: list[Row] = []
    author_orcids: dict[int, str] = {}
    for a in records:
        if a.mtid not in known:
            continue  # changed upstream since the publication page was fetched
        institutes.extend(a.organizations)
        links.extend(
            {"authorship_id": a.mtid, "institute_id": o.mtid} for o in a.organizations
        )
        authorship_updates.append(
            {
                "mtid": a.mtid,
                "orcid": a.orcid or None,
                "affiliation_text": a.affiliation or None,
            }
        )
        if a.orcid and a.author:
            author_orcids[a.author.mtid] = a.orcid

    upsert_institute_snippets(session, institutes)
    known_list = list(known)
    for ids in chunks(known_list):
        session.execute(
            delete(AuthorshipAffiliation).where(
                AuthorshipAffiliation.authorship_id.in_(ids)
            )
        )
    upsert(session, AuthorshipAffiliation, links, ["authorship_id", "institute_id"])
    if authorship_updates:
        session.execute(update(Authorship), authorship_updates)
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
    return len(links)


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
    sub = _missing_query(institute_id).subquery()
    return session.scalar(select(func.count()).select_from(sub)) or 0


@dataclass(frozen=True, slots=True)
class BackfillProgress:
    done: int
    total: int


def backfill_affiliations(
    session: Session,
    client: AuthorshipSource,
    *,
    institute_id: int | None = None,
    batch: int = MAX_PAGE_SIZE,
    on_progress: Callable[[BackfillProgress], Any] | None = None,
) -> int:
    """Fetch affiliations for every stored publication that lacks them.

    Restartable: each batch is committed with its ``affiliations_fetched_at``
    marker, so re-running only processes what is left.
    """
    total = count_missing(session, institute_id)
    done = 0
    while True:
        ids = list(
            session.scalars(
                _missing_query(institute_id).order_by(Publication.mtid).limit(batch)
            )
        )
        if not ids:
            return done
        store_affiliations(session, ids, fetch_authorships(client, ids))
        session.commit()
        done += len(ids)
        if on_progress:
            on_progress(BackfillProgress(done, total))
