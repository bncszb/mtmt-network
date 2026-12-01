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

from sqlalchemy.orm import Session

from mtmt_network.data.affiliations import (
    count_missing,
    missing_batch,
    replace_affiliations,
)
from mtmt_network.data.institutes import upsert_institutes
from mtmt_network.data.publications import authorship_ids
from mtmt_network.data.upsert import Row, chunks
from mtmt_network.scraper.api import AUTHORSHIP_BATCH
from mtmt_network.scraper.parse import institute_snippet_row
from mtmt_network.scraper.schemas import AuthorshipRecord


class AuthorshipSource(Protocol):
    def authorships_by_id(self, mtids: Sequence[int]) -> list[AuthorshipRecord]: ...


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
    targets = authorship_ids(
        session, publication_ids, registered_only=not include_unregistered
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
    known = set(authorship_ids(session, publication_ids))
    institutes: list[Row] = []
    links: list[Row] = []
    authorship_updates: list[Row] = []
    author_orcids: dict[int, str] = {}
    for a in records:
        if a.mtid not in known:
            continue  # changed upstream since the publication page was fetched
        institutes.extend(institute_snippet_row(o) for o in a.organizations)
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
    upsert_institutes(session, institutes)
    replace_affiliations(
        session, publication_ids, links, authorship_updates, author_orcids
    )
    return len(links)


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
        ids = missing_batch(session, institute_id, batch)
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
