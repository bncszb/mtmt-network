"""Flat CSV export of stored papers for analysis outside this package.

One table, one row per author on a paper, with the paper's fields repeated, so
co-authorship is a self-join on ``publication_mtid`` and any weighting can be
built from it. ``group`` is the group the author listed *on that paper* (MTMT
affiliations are per paper; there is no person-level link).
"""

from __future__ import annotations

import csv
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import astuple, dataclass, fields
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from mtmt_network.data.authors import home_groups
from mtmt_network.data.institutes import subtree_depths
from mtmt_network.data.models import (
    Author,
    Authorship,
    AuthorshipAffiliation,
    AuthorSummary,
    Publication,
    PublicationInstitute,
)
from mtmt_network.data.upsert import chunks

type Groups = Sequence[tuple[str, Sequence[int]]]

SEP = ";"
"""Separator when an author listed several groups on one paper."""


@dataclass(frozen=True, slots=True)
class AuthorshipExport:
    publication_mtid: int
    year: int | None
    title: str | None
    subtype: str | None
    """Article, Abstract, ... (``otype`` JournalArticle includes abstracts)."""
    journal: str | None
    quartile: str | None
    """Best SJR quartile of the journal."""
    citations: int | None
    independent_citations: int | None
    """Citations excluding self-citations."""
    author_mtid: int | None
    """Empty for authors without an MTMT profile."""
    name: str
    group: str
    """Group(s) the author listed on this paper; empty if none."""


@dataclass(frozen=True, slots=True)
class ExportReport:
    publications: int
    rows: int
    path: Path


def _unit_groups(session: Session, groups: Groups) -> dict[int, set[str]]:
    out: dict[int, set[str]] = defaultdict(set)
    for name, units in groups:
        for root in units:
            for unit in subtree_depths(session, root):
                out[unit].add(name)
    return out


def export_authorships(
    session: Session,
    groups: Groups,
    year_from: int,
    year_to: int,
    path: Path,
    *,
    otype: str | None = None,
) -> ExportReport:
    """Write the authors (not editors) of the papers downloaded for the groups'
    units (``download -i``) in ``[year_from, year_to]`` to ``path``."""
    order = [name for name, _ in groups]
    unit_groups = _unit_groups(session, groups)
    source_units = [u for _, units in groups for u in units]

    stmt = select(Publication).where(
        Publication.mtid.in_(
            select(PublicationInstitute.publication_id).where(
                PublicationInstitute.institute_id.in_(source_units)
            )
        ),
        Publication.published_year.between(year_from, year_to),
    )
    if otype is not None:
        stmt = stmt.where(Publication.otype == otype)
    pubs = {p.mtid: p for p in session.scalars(stmt.order_by(Publication.mtid))}

    path.parent.mkdir(parents=True, exist_ok=True)
    rows = 0
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow([fl.name for fl in fields(AuthorshipExport)])
        for ids in chunks(list(pubs)):
            slots = list(
                session.scalars(
                    select(Authorship)
                    .where(Authorship.publication_id.in_(ids), Authorship.is_author)
                    .order_by(Authorship.publication_id, Authorship.position)
                )
            )
            listed: dict[int, set[str]] = defaultdict(set)
            for sids in chunks([s.mtid for s in slots]):
                for slot_id, unit in session.execute(
                    select(
                        AuthorshipAffiliation.authorship_id,
                        AuthorshipAffiliation.institute_id,
                    ).where(AuthorshipAffiliation.authorship_id.in_(sids))
                ):
                    listed[slot_id] |= unit_groups.get(unit, set())
            for s in slots:
                p = pubs[s.publication_id]
                name = " ".join(n for n in (s.family_name, s.given_name) if n)
                row = AuthorshipExport(
                    publication_mtid=p.mtid,
                    year=p.published_year,
                    title=p.title,
                    subtype=p.subtype,
                    journal=p.journal,
                    quartile=p.best_quartile,
                    citations=p.citation_count,
                    independent_citations=p.independent_citation_count,
                    author_mtid=s.author_id,
                    name=name or (s.label or ""),
                    group=SEP.join(g for g in order if g in listed[s.mtid]),
                )
                w.writerow(astuple(row))
                rows += 1
    return ExportReport(len(pubs), rows, path)


SUMMARY_FIELDS = [
    "h_index",
    "h_index_independent",
    "articles",
    "article_citations",
    "article_citations_independent",
    "scientific_publications",
    "scientific_citations",
    "scientific_citations_independent",
    "publications",
    "citations",
    "citations_independent",
]
"""Columns of :class:`AuthorSummary` in the author export."""


@dataclass(frozen=True, slots=True)
class AuthorExportReport:
    authors: int
    with_summary: int
    path: Path


def export_author_summaries(
    session: Session,
    groups: Groups,
    year_from: int,
    year_to: int,
    path: Path,
    *,
    otype: str | None = None,
) -> AuthorExportReport:
    """One row per registered author who listed one of the groups on a paper
    in ``[year_from, year_to]``: their home group (the one listed most often)
    and their career totals from the MTMT summary table (empty if not
    fetched)."""
    home = home_groups(session, dict(groups), year_from, year_to, otype=otype)
    ids = sorted(home)
    labels: dict[int, str] = {}
    summaries: dict[int, AuthorSummary] = {}
    for chunk in chunks(ids):
        for mtid, label in session.execute(
            select(Author.mtid, Author.label).where(Author.mtid.in_(chunk))
        ):
            labels[mtid] = label
        summaries.update(
            (s.author_id, s)
            for s in session.scalars(
                select(AuthorSummary).where(AuthorSummary.author_id.in_(chunk))
            )
        )
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["author_mtid", "name", "faculty", *SUMMARY_FIELDS])
        for a in ids:
            summary = summaries.get(a)
            values = [getattr(summary, c) if summary else None for c in SUMMARY_FIELDS]
            w.writerow([a, labels.get(a, ""), home[a], *values])
    return AuthorExportReport(len(ids), len(summaries), path)
