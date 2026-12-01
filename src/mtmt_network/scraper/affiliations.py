"""Per-authorship affiliations (department level), ORCID and affiliation text.

The publication listing only has authorship snippets, without affiliations.
The details come from ``/api/authorship``, which returns at most 20 records
per query. We already know every authorship id from the listing, so we ask
for them by id, 20 per request. The requests don't depend on each other, so
a small thread pool runs them concurrently. Database work stays on the
calling thread.

Only registered authors (with an MTMT author id) ever carry structured
affiliations. By default only their authorships are fetched, about a third of
all authorships. Unregistered ones would add only ORCID / free-text
affiliation.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Any, Protocol

from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from mtmt_network.scraper.api import AUTHORSHIP_BATCH
from mtmt_network.scraper.institutes import upsert_institute_snippets
from mtmt_network.scraper.models import (
    Author,
    Authorship,
    AuthorshipAffiliation,
    Publication,
    PublicationInstitute,
    utcnow,
)
from mtmt_network.scraper.schemas import AuthorshipRecord, InstituteRecord
from mtmt_network.scraper.upsert import Row, chunks, upsert


class AuthorshipSource(Protocol):
    def authorships_by_id(self, mtids: Sequence[int]) -> list[AuthorshipRecord]: ...


def authorships_to_fetch(
    session: Session, publication_ids: Sequence[int], *, include_unregistered: bool
) -> list[int]:
    """Stored authorship ids of these publications that are worth fetching."""
    out: list[int] = []
    for ids in chunks(list(publication_ids)):
        stmt = select(Authorship.mtid).where(Authorship.publication_id.in_(ids))
        if not include_unregistered:
            stmt = stmt.where(Authorship.author_id.is_not(None))
        out.extend(session.scalars(stmt))
    return sorted(out)


def fetch_authorships(
    client: AuthorshipSource, authorship_ids: Sequence[int], *, workers: int = 1
) -> list[AuthorshipRecord]:
    """Fetch authorship details, ``AUTHORSHIP_BATCH`` ids per request, with up
    to ``workers`` requests in flight."""
    groups = list(chunks(list(authorship_ids), AUTHORSHIP_BATCH))
    if workers <= 1 or len(groups) <= 1:
        return [a for g in groups for a in client.authorships_by_id(g)]
    with ThreadPoolExecutor(max_workers=workers) as pool:
        return [a for page in pool.map(client.authorships_by_id, groups) for a in page]


def fetch_and_store_affiliations(
    session: Session,
    client: AuthorshipSource,
    publication_ids: Sequence[int],
    *,
    workers: int = 1,
    include_unregistered: bool = False,
) -> int:
    """Fetch + store affiliations of stored publications (does not commit)."""
    targets = authorships_to_fetch(
        session, publication_ids, include_unregistered=include_unregistered
    )
    records = fetch_authorships(client, targets, workers=workers)
    return store_affiliations(session, publication_ids, records)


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
    batch: int = 500,
    workers: int = 1,
    include_unregistered: bool = False,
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
        fetch_and_store_affiliations(
            session,
            client,
            ids,
            workers=workers,
            include_unregistered=include_unregistered,
        )
        session.commit()
        done += len(ids)
        if on_progress:
            on_progress(BackfillProgress(done, total))
