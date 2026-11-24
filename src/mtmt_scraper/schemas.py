"""Pydantic models of the MTMT API responses (only the fields we use).

The API returns camelCase JSON; fields here are snake_case with camelCase
aliases. Unknown fields are ignored and almost everything is optional,
because records come in "snippet" and "full" variants.
"""

from __future__ import annotations

import re

from pydantic import BaseModel, ConfigDict, field_validator
from pydantic.alias_generators import to_camel
from pydantic_core import PydanticUseDefault

_YEARS_RE = re.compile(r"\[(\d{4})?-(\d{4})?\]\s*$")


class ApiModel(BaseModel):
    model_config = ConfigDict(
        alias_generator=to_camel, populate_by_name=True, extra="ignore", frozen=True
    )

    @field_validator("*", mode="before")
    @classmethod
    def _null_means_default(cls, value: object) -> object:
        """The API sends explicit ``null`` for unset flags/lists."""
        if value is None:
            raise PydanticUseDefault
        return value


class Labelled(ApiModel):
    label: str | None = None


# --- paging ----------------------------------------------------------------


class Paging(ApiModel):
    total_elements: int = 0
    total_uncut_elements: int | None = None
    """Real number of matches; ``total_elements`` is capped at 5000."""

    @property
    def total(self) -> int:
        return self.total_uncut_elements or self.total_elements


class ListResponse(ApiModel):
    paging: Paging = Paging()


# --- institutes ------------------------------------------------------------


class InstituteRecord(ApiModel):
    mtid: int
    label: str = ""
    name: str | None = None
    name_eng: str | None = None
    abbreviation: str | None = None
    type: Labelled | None = None
    root: bool | None = None
    children_count: int | None = None
    valid_from_year: int | None = None
    valid_to_year: int | None = None

    def valid_years(self) -> tuple[int | None, int | None]:
        """Explicit years, else parsed from the label
        (``"Semmelweis Egyetem SE [2000-]"`` -> ``(2000, None)``)."""
        start, end = self.valid_from_year, self.valid_to_year
        m = _YEARS_RE.search(self.label)
        if m:
            start = start or (int(m[1]) if m[1] else None)
            end = end or (int(m[2]) if m[2] else None)
        return start, end


# --- authorships -----------------------------------------------------------


class AuthorRef(ApiModel):
    mtid: int
    label: str = ""
    family_name: str | None = None
    given_name: str | None = None


class AuthorshipRecord(ApiModel):
    otype: str | None = None
    mtid: int
    list_position: int | None = None
    family_name: str | None = None
    given_name: str | None = None
    label: str | None = None
    author: AuthorRef | None = None
    """Set only for registered MTMT authors."""
    type: Labelled | None = None
    author_typed: bool = False
    first: bool = False
    last: bool = False
    corresponding: bool = False
    share: float | None = None
    # Only in /api/authorship records, not in publication snippets:
    orcid: str | None = None
    affiliation: str | None = None
    organizations: list[InstituteRecord] = []


# --- publications ----------------------------------------------------------


class SubType(ApiModel):
    name: str | None = None
    name_eng: str | None = None


class Journal(ApiModel):
    mtid: int | None = None
    label: str | None = None
    p_issn: str | None = None
    e_issn: str | None = None


class Language(ApiModel):
    label: str | None = None
    name_eng: str | None = None


class IdentifierSource(ApiModel):
    name: str | None = None


class Identifier(ApiModel):
    source: IdentifierSource | None = None
    id_value: str | None = None


class PublicationRecord(ApiModel):
    mtid: int
    title: str | None = None
    published_year: int | None = None
    otype: str | None = None
    type: Labelled | None = None
    sub_type: SubType | None = None
    category: Labelled | None = None
    core: bool | None = None
    status: str | None = None
    first_author: str | None = None
    author_count: int | None = None
    journal: Journal | None = None
    volume: str | None = None
    identifiers: list[Identifier] = []
    languages: list[Language] = []
    keywords: list[Labelled] = []
    abstract_text: str | None = None
    ratings_for_sort: str | None = None
    oa_type: str | None = None
    citation_count: int | None = None
    independent_citation_count: int | None = None
    label: str | None = None
    created: str | None = None
    last_modified: str | None = None
    authorships: list[AuthorshipRecord] = []

    def identifier(self, source: str) -> str | None:
        for ident in self.identifiers:
            if ident.source and ident.source.name == source and ident.id_value:
                return ident.id_value
        return None


class InstituteList(ListResponse):
    content: list[InstituteRecord] = []


class AuthorshipList(ListResponse):
    content: list[AuthorshipRecord] = []


class PublicationList(ListResponse):
    content: list[PublicationRecord] = []


class InstituteResponse(ApiModel):
    content: InstituteRecord
