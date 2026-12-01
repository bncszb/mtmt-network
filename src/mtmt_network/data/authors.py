"""Selecting the people affiliated with given units."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from mtmt_network.data.institutes import subtree_depths
from mtmt_network.data.models import (
    Author,
    Authorship,
    AuthorshipAffiliation,
    Publication,
)
from mtmt_network.data.upsert import chunks


@dataclass(frozen=True, slots=True)
class AffiliatedAuthor:
    author_id: int
    label: str
    papers: int
    """Stored papers in the window with an affiliation under the units."""


def affiliated_authors(
    session: Session,
    units: Iterable[int],
    year_from: int,
    year_to: int,
    *,
    min_papers: int = 1,
    otype: str | None = None,
) -> list[AffiliatedAuthor]:
    """Registered authors with at least ``min_papers`` stored publications in
    ``[year_from, year_to]`` on which they list one of ``units`` or a stored
    sub-unit of them (run ``institutes crawl`` first to include sub-units).
    Most papers first."""
    unit_ids = sorted({u for root in units for u in subtree_depths(session, root)})
    counts: dict[int, set[int]] = {}
    labels: dict[int, str] = {}
    for ids in chunks(unit_ids):
        stmt = (
            select(Author.mtid, Author.label, Publication.mtid)
            .select_from(Authorship)
            .join(
                AuthorshipAffiliation,
                AuthorshipAffiliation.authorship_id == Authorship.mtid,
            )
            .join(Publication, Publication.mtid == Authorship.publication_id)
            .join(Author, Author.mtid == Authorship.author_id)
            .where(
                AuthorshipAffiliation.institute_id.in_(ids),
                Publication.published_year.between(year_from, year_to),
            )
        )
        if otype is not None:
            stmt = stmt.where(Publication.otype == otype)
        for author_id, label, pub_id in session.execute(stmt):
            counts.setdefault(author_id, set()).add(pub_id)
            labels[author_id] = label
    out = [
        AffiliatedAuthor(a, labels[a], len(pubs))
        for a, pubs in counts.items()
        if len(pubs) >= min_papers
    ]
    return sorted(out, key=lambda a: (-a.papers, a.label))


def home_groups(
    session: Session,
    groups: dict[str, Iterable[int]],
    year_from: int,
    year_to: int,
    *,
    otype: str | None = None,
) -> dict[int, str]:
    """Each registered author's group: the one (of ``groups``, name -> units,
    sub-units included) they list most often on papers in the period. Ties
    go to the group listed first. Authors with no such paper are omitted."""
    counts: dict[int, dict[str, int]] = {}
    for name, units in groups.items():
        for a in affiliated_authors(session, units, year_from, year_to, otype=otype):
            counts.setdefault(a.author_id, {})[name] = a.papers
    order = list(groups)
    return {
        author: max(order, key=lambda g: (by_group.get(g, 0), -order.index(g)))
        for author, by_group in counts.items()
    }
