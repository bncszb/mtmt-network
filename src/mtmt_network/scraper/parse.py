"""Turn validated API records into table rows."""

from __future__ import annotations

from dataclasses import dataclass, field

from mtmt_network.data.affiliations import (
    AuthorOrcidRow,
    AuthorshipAffiliationRow,
    AuthorshipDetailsRow,
)
from mtmt_network.data.institutes import (
    InstituteRow,
    InstituteSnippetRow,
    RootInstituteRow,
)
from mtmt_network.data.publications import AuthorRow, AuthorshipRow, PublicationRow
from mtmt_network.data.upsert import JSON
from mtmt_network.scraper.schemas import (
    AuthorshipRecord,
    InstituteRecord,
    PublicationRecord,
)

_RAW_DROP = {"template", "template2"}


# --- institutes ------------------------------------------------------------


def institute_snippet_row(inst: InstituteRecord) -> InstituteSnippetRow:
    valid_from, valid_to = inst.valid_years()
    return InstituteSnippetRow(
        mtid=inst.mtid,
        name=inst.name or inst.label,
        name_eng=inst.name_eng,
        label=inst.label,
        children_count=inst.children_count,
        valid_from_year=valid_from,
        valid_to_year=valid_to,
    )


def root_institute_row(inst: InstituteRecord) -> RootInstituteRow:
    valid_from, valid_to = inst.valid_years()
    return RootInstituteRow(
        mtid=inst.mtid,
        name=inst.name or inst.label,
        name_eng=inst.name_eng,
        label=inst.label,
        children_count=inst.children_count,
        valid_from_year=valid_from,
        valid_to_year=valid_to,
        is_root=True,
    )


def institute_full_row(inst: InstituteRecord) -> InstituteRow:
    valid_from, valid_to = inst.valid_years()
    return InstituteRow(
        mtid=inst.mtid,
        name=inst.name or inst.label,
        name_eng=inst.name_eng,
        label=inst.label,
        children_count=inst.children_count,
        valid_from_year=valid_from,
        valid_to_year=valid_to,
        is_root=inst.root,
        abbreviation=inst.abbreviation,
        kind=inst.type.label if inst.type else None,
    )


# --- publications ----------------------------------------------------------


@dataclass(slots=True)
class ParsedPublication:
    publication: PublicationRow
    authors: list[AuthorRow] = field(default_factory=list)
    authorships: list[AuthorshipRow] = field(default_factory=list)


def authorship_row(a: AuthorshipRecord, publication_id: int) -> AuthorshipRow:
    return AuthorshipRow(
        mtid=a.mtid,
        publication_id=publication_id,
        author_id=a.author.mtid if a.author else None,
        position=a.list_position,
        family_name=a.family_name,
        given_name=a.given_name,
        label=a.label,
        kind="org" if a.otype == "OrgAuthorship" else "person",
        role=a.type.label if a.type else None,
        is_author=a.author_typed,
        is_first=a.first,
        is_last=a.last,
        is_corresponding=a.corresponding,
        share=a.share,
    )


def parse_publication(
    pub: PublicationRecord, raw: JSON | None = None
) -> ParsedPublication:
    """Rows for a publication; ``raw`` (minus HTML templates) is stored if given."""
    journal, subtype = pub.journal, pub.sub_type
    publication = PublicationRow(
        mtid=pub.mtid,
        title=pub.title,
        published_year=pub.published_year,
        otype=pub.otype,
        type_label=pub.type.label if pub.type else None,
        subtype=(subtype.name_eng or subtype.name) if subtype else None,
        category=pub.category.label if pub.category else None,
        core=pub.core,
        status=pub.status,
        first_author=pub.first_author,
        author_count=pub.author_count,
        journal_id=journal.mtid if journal else None,
        journal=journal.label if journal else None,
        issn=journal.p_issn if journal else None,
        eissn=journal.e_issn if journal else None,
        volume=pub.volume,
        doi=pub.identifier("DOI"),
        pubmed_id=pub.identifier("PubMed"),
        scopus_id=pub.identifier("Scopus"),
        wos_id=pub.identifier("WoS"),
        languages=[
            name for lang in pub.languages if (name := lang.name_eng or lang.label)
        ],
        keywords=[k.label for k in pub.keywords if k.label],
        abstract=pub.abstract_text,
        best_quartile=pub.ratings_for_sort,
        oa_type=pub.oa_type,
        citation_count=pub.citation_count,
        independent_citation_count=pub.independent_citation_count,
        citation_label=pub.label,
        created=pub.created,
        last_modified=pub.last_modified,
        raw={k: v for k, v in raw.items() if k not in _RAW_DROP} if raw else None,
    )
    parsed = ParsedPublication(publication=publication)
    for a in pub.authorships:
        if a.author:
            parsed.authors.append(
                AuthorRow(
                    mtid=a.author.mtid,
                    family_name=a.author.family_name,
                    given_name=a.author.given_name,
                    label=a.author.label,
                )
            )
        parsed.authorships.append(authorship_row(a, pub.mtid))
    return parsed


# --- authorship details ----------------------------------------------------


@dataclass(slots=True)
class ParsedAffiliations:
    """Rows from ``/api/authorship`` records."""

    institutes: list[InstituteSnippetRow] = field(default_factory=list)
    links: list[AuthorshipAffiliationRow] = field(default_factory=list)
    details: list[AuthorshipDetailsRow] = field(default_factory=list)
    orcids: list[AuthorOrcidRow] = field(default_factory=list)


def parse_affiliations(records: list[AuthorshipRecord]) -> ParsedAffiliations:
    out = ParsedAffiliations()
    for a in records:
        out.institutes.extend(institute_snippet_row(o) for o in a.organizations)
        out.links.extend(
            AuthorshipAffiliationRow(authorship_id=a.mtid, institute_id=o.mtid)
            for o in a.organizations
        )
        out.details.append(
            AuthorshipDetailsRow(
                mtid=a.mtid,
                orcid=a.orcid or None,
                affiliation_text=a.affiliation or None,
            )
        )
        if a.orcid and a.author:
            out.orcids.append(AuthorOrcidRow(mtid=a.author.mtid, orcid=a.orcid))
    return out
