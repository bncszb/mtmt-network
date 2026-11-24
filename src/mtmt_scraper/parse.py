"""Turn MTMT API publication records into table rows."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, cast

from mtmt_scraper.api import JSON
from mtmt_scraper.models import utcnow

type Row = dict[str, Any]

_RAW_DROP = {"template", "template2"}

_IDENTIFIER_COLUMNS = {
    "DOI": "doi",
    "PubMed": "pubmed_id",
    "Scopus": "scopus_id",
    "WoS": "wos_id",
}


@dataclass(slots=True)
class ParsedPublication:
    publication: Row
    authors: list[Row] = field(default_factory=list)
    authorships: list[Row] = field(default_factory=list)


def _obj(value: object) -> JSON:
    return cast(JSON, value) if isinstance(value, dict) else {}


def _objs(value: object) -> list[JSON]:
    if not isinstance(value, list):
        return []
    return [cast(JSON, v) for v in cast(list[object], value) if isinstance(v, dict)]


def _identifiers(pub: JSON) -> dict[str, str | None]:
    out: dict[str, str | None] = dict.fromkeys(_IDENTIFIER_COLUMNS.values())
    for ident in _objs(pub.get("identifiers")):
        source = _obj(ident.get("source")).get("name")
        column = _IDENTIFIER_COLUMNS.get(str(source))
        if column and out[column] is None and ident.get("idValue"):
            out[column] = str(ident["idValue"])
    return out


def parse_publication(pub: JSON, *, store_raw: bool = False) -> ParsedPublication:
    mtid = int(pub["mtid"])
    journal = _obj(pub.get("journal"))
    subtype = _obj(pub.get("subType"))
    publication: Row = {
        "mtid": mtid,
        "title": pub.get("title"),
        "published_year": pub.get("publishedYear"),
        "otype": pub.get("otype"),
        "type_label": _obj(pub.get("type")).get("label"),
        "subtype": subtype.get("nameEng") or subtype.get("name"),
        "category": _obj(pub.get("category")).get("label"),
        "core": pub.get("core"),
        "status": pub.get("status"),
        "first_author": pub.get("firstAuthor"),
        "author_count": pub.get("authorCount"),
        "journal_id": journal.get("mtid"),
        "journal": journal.get("label"),
        "issn": journal.get("pIssn"),
        "eissn": journal.get("eIssn"),
        "volume": pub.get("volume"),
        **_identifiers(pub),
        "languages": [
            str(lang.get("nameEng") or lang.get("label"))
            for lang in _objs(pub.get("languages"))
        ],
        "keywords": [str(k.get("label")) for k in _objs(pub.get("keywords"))],
        "abstract": pub.get("abstractText"),
        "best_quartile": pub.get("ratingsForSort"),
        "oa_type": pub.get("oaType"),
        "citation_count": pub.get("citationCount"),
        "independent_citation_count": pub.get("independentCitationCount"),
        "citation_label": pub.get("label"),
        "created": pub.get("created"),
        "last_modified": pub.get("lastModified"),
        "raw": {k: v for k, v in pub.items() if k not in _RAW_DROP}
        if store_raw
        else None,
        "fetched_at": utcnow(),
    }
    parsed = ParsedPublication(publication=publication)

    for a in _objs(pub.get("authorships")):
        author = _obj(a.get("author"))
        author_id = int(author["mtid"]) if author.get("mtid") is not None else None
        if author_id is not None:
            parsed.authors.append(
                {
                    "mtid": author_id,
                    "family_name": author.get("familyName"),
                    "given_name": author.get("givenName"),
                    "label": str(author.get("label") or ""),
                    "updated_at": utcnow(),
                }
            )
        parsed.authorships.append(
            {
                "mtid": int(a["mtid"]),
                "publication_id": mtid,
                "author_id": author_id,
                "position": a.get("listPosition"),
                "family_name": a.get("familyName"),
                "given_name": a.get("givenName"),
                "label": a.get("label"),
                "kind": "org" if a.get("otype") == "OrgAuthorship" else "person",
                "role": _obj(a.get("type")).get("label"),
                "is_author": bool(a.get("authorTyped")),
                "is_first": bool(a.get("first")),
                "is_last": bool(a.get("last")),
                "is_corresponding": bool(a.get("corresponding")),
                "share": a.get("share"),
            }
        )
    return parsed
