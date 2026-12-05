"""SQLAlchemy ORM schema."""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import JSON, ForeignKey, Index, String, Text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def utcnow() -> datetime:
    return datetime.now(UTC)


class Base(DeclarativeBase):
    pass


class Institute(Base):
    """Any MTMT organisational unit: universities, faculties, departments...

    Roots come from ``institutes update``, sub-units from ``institutes crawl``,
    and units seen in authorship affiliations are added on the fly.
    """

    __tablename__ = "institutes"

    mtid: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    name: Mapped[str] = mapped_column(String, index=True)
    name_eng: Mapped[str | None]
    label: Mapped[str]
    """Includes the path and validity, e.g. ``Idegsebészeti Tanszék SE / AOK / K / INK IT [2002-]``."""
    abbreviation: Mapped[str | None]
    kind: Mapped[str | None]
    """Unit type label, e.g. Kar, Klinika, Tanszék, Intézet."""
    is_root: Mapped[bool | None]
    children_count: Mapped[int | None]
    valid_from_year: Mapped[int | None]
    valid_to_year: Mapped[int | None]
    children_fetched_at: Mapped[datetime | None]
    """When ``institutes crawl`` stored this unit's children (restart marker)."""
    updated_at: Mapped[datetime] = mapped_column(default=utcnow, onupdate=utcnow)


class InstituteLink(Base):
    """Parent -> child containment edge of the institute hierarchy.

    The hierarchy is a DAG over time (units are moved/merged), so a unit can
    have more than one parent.
    """

    __tablename__ = "institute_links"

    parent_id: Mapped[int] = mapped_column(
        ForeignKey("institutes.mtid", ondelete="CASCADE"), primary_key=True
    )
    child_id: Mapped[int] = mapped_column(
        ForeignKey("institutes.mtid", ondelete="CASCADE"), primary_key=True, index=True
    )


class Author(Base):
    """A registered MTMT author (only authorships with an ``author`` link)."""

    __tablename__ = "authors"

    mtid: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    family_name: Mapped[str | None]
    given_name: Mapped[str | None]
    label: Mapped[str]
    orcid: Mapped[str | None]
    updated_at: Mapped[datetime] = mapped_column(default=utcnow, onupdate=utcnow)


class Publication(Base):
    __tablename__ = "publications"

    mtid: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    title: Mapped[str | None] = mapped_column(Text)
    published_year: Mapped[int | None] = mapped_column(index=True)
    otype: Mapped[str | None]
    """e.g. ``JournalArticle``, ``BookChapter``."""
    type_label: Mapped[str | None]
    subtype: Mapped[str | None]
    """English subtype name, e.g. ``Article``, ``Review``."""
    category: Mapped[str | None]
    core: Mapped[bool | None]
    status: Mapped[str | None]
    first_author: Mapped[str | None]
    author_count: Mapped[int | None]
    journal_id: Mapped[int | None]
    journal: Mapped[str | None]
    issn: Mapped[str | None]
    eissn: Mapped[str | None]
    volume: Mapped[str | None]
    doi: Mapped[str | None] = mapped_column(index=True)
    pubmed_id: Mapped[str | None]
    scopus_id: Mapped[str | None]
    wos_id: Mapped[str | None]
    languages: Mapped[list[str]] = mapped_column(JSON, default=list)
    keywords: Mapped[list[str]] = mapped_column(JSON, default=list)
    abstract: Mapped[str | None] = mapped_column(Text)
    best_quartile: Mapped[str | None]
    """``ratingsForSort``: best SJR quartile, e.g. ``Q1`` or ``D1``."""
    oa_type: Mapped[str | None]
    citation_count: Mapped[int | None]
    independent_citation_count: Mapped[int | None]
    citation_label: Mapped[str | None] = mapped_column(Text)
    """Human-readable citation string from the API."""
    created: Mapped[str | None]
    last_modified: Mapped[str | None]
    raw: Mapped[dict[str, object] | None] = mapped_column(JSON)
    """Full API record (without HTML templates); only with ``--store-raw``."""
    fetched_at: Mapped[datetime] = mapped_column(default=utcnow, onupdate=utcnow)
    affiliations_fetched_at: Mapped[datetime | None] = mapped_column(index=True)
    """``None`` until the authorships' affiliations have been fetched."""


class Authorship(Base):
    """One author slot on a publication (registered or not)."""

    __tablename__ = "authorships"
    __table_args__ = (Index("ix_authorships_pub_pos", "publication_id", "position"),)

    mtid: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    publication_id: Mapped[int] = mapped_column(
        ForeignKey("publications.mtid", ondelete="CASCADE")
    )
    author_id: Mapped[int | None] = mapped_column(
        ForeignKey("authors.mtid"), index=True
    )
    """Registered MTMT author id; ``None`` for unidentified names."""
    position: Mapped[int | None]
    family_name: Mapped[str | None]
    given_name: Mapped[str | None]
    label: Mapped[str | None] = mapped_column(Text)
    """Includes the affiliations as text, e.g. ``... Idegsebészeti Tanszék (SE / ...)``."""
    kind: Mapped[str]
    """``person`` or ``org`` (collaboration/organisation as author)."""
    role: Mapped[str | None]
    """Authorship type label: Szerző, Szerkesztő, Kollaborációs közreműködő..."""
    is_author: Mapped[bool]
    """``authorTyped`` (as opposed to editor/other contributor)."""
    is_first: Mapped[bool]
    is_last: Mapped[bool]
    is_corresponding: Mapped[bool]
    share: Mapped[float | None]
    orcid: Mapped[str | None]
    affiliation_text: Mapped[str | None] = mapped_column(Text)
    """Free-text affiliation (often from WoS), also for non-Hungarian authors."""


class AuthorshipAffiliation(Base):
    """Structured affiliation: the MTMT unit(s) an author listed on a paper."""

    __tablename__ = "authorship_affiliations"

    authorship_id: Mapped[int] = mapped_column(
        ForeignKey("authorships.mtid", ondelete="CASCADE"), primary_key=True
    )
    institute_id: Mapped[int] = mapped_column(
        ForeignKey("institutes.mtid"), primary_key=True, index=True
    )


class PublicationInstitute(Base):
    """Which institute query a publication was downloaded for."""

    __tablename__ = "publication_institutes"

    publication_id: Mapped[int] = mapped_column(
        ForeignKey("publications.mtid", ondelete="CASCADE"), primary_key=True
    )
    institute_id: Mapped[int] = mapped_column(primary_key=True, index=True)


class PublicationAuthorQuery(Base):
    """Which author query a publication was downloaded for."""

    __tablename__ = "publication_author_queries"

    publication_id: Mapped[int] = mapped_column(
        ForeignKey("publications.mtid", ondelete="CASCADE"), primary_key=True
    )
    author_id: Mapped[int] = mapped_column(primary_key=True, index=True)


class AuthorSummary(Base):
    """An author's MTMT summary table (*összefoglaló táblázat*): career totals
    over all their publications, as shown on their MTMT profile.

    "Citations" here are citing publications (*idézők*) without dissertations
    and other types, as in the table; ``independent`` excludes self-citations.
    """

    __tablename__ = "author_summaries"

    author_id: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    h_index: Mapped[int | None]
    """Hirsch index from all citations."""
    h_index_independent: Mapped[int | None]
    """Hirsch index from independent citations."""
    articles: Mapped[int | None]
    """I. Scientific journal articles."""
    article_citations: Mapped[int | None]
    article_citations_independent: Mapped[int | None]
    scientific_publications: Mapped[int | None]
    """All scientific publications (articles, books, chapters, conference
    papers, abstracts, further scientific works)."""
    scientific_citations: Mapped[int | None]
    scientific_citations_independent: Mapped[int | None]
    publications: Mapped[int | None]
    """All publications, including educational and popular ones."""
    citations: Mapped[int | None]
    citations_independent: Mapped[int | None]
    raw: Mapped[list[object] | None] = mapped_column(JSON)
    """The backend's full response (rows of the table)."""
    fetched_at: Mapped[datetime] = mapped_column(default=utcnow, onupdate=utcnow)


ANY_TYPE = ""
"""``otype`` key value of a download without a publication type filter."""


class SyncCursor:
    """Keyset cursor of a restartable download: the largest publication
    ``mtid`` stored so far, and how many of how many."""

    last_mtid: Mapped[int] = mapped_column(default=0)
    fetched: Mapped[int] = mapped_column(default=0)
    total: Mapped[int | None]
    done: Mapped[bool] = mapped_column(default=False)
    updated_at: Mapped[datetime] = mapped_column(default=utcnow, onupdate=utcnow)


class SyncState(SyncCursor, Base):
    """Institute download progress per (institute, year, filters)."""

    __tablename__ = "sync_state"

    institute_id: Mapped[int] = mapped_column(primary_key=True)
    year: Mapped[int] = mapped_column(primary_key=True)
    core_only: Mapped[bool] = mapped_column(primary_key=True)
    otype: Mapped[str] = mapped_column(primary_key=True, default=ANY_TYPE)
    """Publication type filter, e.g. ``JournalArticle``; ``ANY_TYPE`` if none."""


class AuthorSyncState(SyncCursor, Base):
    """Author download progress per (author, year range, filters)."""

    __tablename__ = "author_sync_state"

    author_id: Mapped[int] = mapped_column(primary_key=True)
    year_from: Mapped[int] = mapped_column(primary_key=True)
    year_to: Mapped[int] = mapped_column(primary_key=True)
    core_only: Mapped[bool] = mapped_column(primary_key=True)
    otype: Mapped[str] = mapped_column(primary_key=True, default=ANY_TYPE)
