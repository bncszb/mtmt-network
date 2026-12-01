"""Turn validated API records into table rows."""

from __future__ import annotations

from dataclasses import dataclass, field

from mtmt_network.scraper.models import utcnow
from mtmt_network.scraper.schemas import (
    AuthorshipRecord,
    InstituteRecord,
    PublicationRecord,
)
from mtmt_network.scraper.upsert import JSON, Row

_RAW_DROP = {"template", "template2"}


# --- institutes ------------------------------------------------------------


def institute_snippet_row(inst: InstituteRecord) -> Row:
    """Columns available on every institute snippet (e.g. in affiliations)."""
    valid_from, valid_to = inst.valid_years()
    return {
        "mtid": inst.mtid,
        "name": inst.name or inst.label,
        "name_eng": inst.name_eng,
        "label": inst.label,
        "children_count": inst.children_count,
        "valid_from_year": valid_from,
        "valid_to_year": valid_to,
        "updated_at": utcnow(),
    }


def institute_full_row(inst: InstituteRecord) -> Row:
    """Snippet columns plus those only present on full institute records."""
    return {
        **institute_snippet_row(inst),
        "abbreviation": inst.abbreviation,
        "kind": inst.type.label if inst.type else None,
        "is_root": inst.root,
    }


# --- publications ----------------------------------------------------------


@dataclass(slots=True)
class ParsedPublication:
    publication: Row
    authors: list[Row] = field(default_factory=list)
    authorships: list[Row] = field(default_factory=list)


def authorship_row(a: AuthorshipRecord, publication_id: int) -> Row:
    return {
        "mtid": a.mtid,
        "publication_id": publication_id,
        "author_id": a.author.mtid if a.author else None,
        "position": a.list_position,
        "family_name": a.family_name,
        "given_name": a.given_name,
        "label": a.label,
        "kind": "org" if a.otype == "OrgAuthorship" else "person",
        "role": a.type.label if a.type else None,
        "is_author": a.author_typed,
        "is_first": a.first,
        "is_last": a.last,
        "is_corresponding": a.corresponding,
        "share": a.share,
    }


def parse_publication(
    pub: PublicationRecord, raw: JSON | None = None
) -> ParsedPublication:
    """Rows for a publication; ``raw`` (minus HTML templates) is stored if given."""
    journal, subtype = pub.journal, pub.sub_type
    publication: Row = {
        "mtid": pub.mtid,
        "title": pub.title,
        "published_year": pub.published_year,
        "otype": pub.otype,
        "type_label": pub.type.label if pub.type else None,
        "subtype": (subtype.name_eng or subtype.name) if subtype else None,
        "category": pub.category.label if pub.category else None,
        "core": pub.core,
        "status": pub.status,
        "first_author": pub.first_author,
        "author_count": pub.author_count,
        "journal_id": journal.mtid if journal else None,
        "journal": journal.label if journal else None,
        "issn": journal.p_issn if journal else None,
        "eissn": journal.e_issn if journal else None,
        "volume": pub.volume,
        "doi": pub.identifier("DOI"),
        "pubmed_id": pub.identifier("PubMed"),
        "scopus_id": pub.identifier("Scopus"),
        "wos_id": pub.identifier("WoS"),
        "languages": [
            name for lang in pub.languages if (name := lang.name_eng or lang.label)
        ],
        "keywords": [k.label for k in pub.keywords if k.label],
        "abstract": pub.abstract_text,
        "best_quartile": pub.ratings_for_sort,
        "oa_type": pub.oa_type,
        "citation_count": pub.citation_count,
        "independent_citation_count": pub.independent_citation_count,
        "citation_label": pub.label,
        "created": pub.created,
        "last_modified": pub.last_modified,
        "raw": {k: v for k, v in raw.items() if k not in _RAW_DROP} if raw else None,
        "fetched_at": utcnow(),
    }
    parsed = ParsedPublication(publication=publication)
    for a in pub.authorships:
        if a.author:
            parsed.authors.append(
                {
                    "mtid": a.author.mtid,
                    "family_name": a.author.family_name,
                    "given_name": a.author.given_name,
                    "label": a.author.label,
                    "updated_at": utcnow(),
                }
            )
        parsed.authorships.append(authorship_row(a, pub.mtid))
    return parsed
