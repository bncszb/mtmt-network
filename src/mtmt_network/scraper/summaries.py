"""Authors' MTMT summary tables: career h-index, publication and citation totals.

The public profile page (``m2.mtmt.hu/gui2/?type=authors&sel=ID&view=pubTable``)
loads the table from ``mtmt.hu/backend/200_backend.php?author=ID``: a JSON list
with one entry per table row, each ``[count, ids, independent citations, ids,
all citations, ids]`` (the ids are the publications or citations behind the
number). Citations are citing publications without dissertations and other
types, as in the table.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any, ClassVar, Protocol

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from mtmt_network.data.models import AuthorSummary, Base
from mtmt_network.data.upsert import TableRow, upsert

ARTICLES = 1
"""I. Tudományos folyóiratcikk."""
SCIENTIFIC = 23
"""Összes tudományos közlemény."""
HIRSCH = 25
"""Hirsch index (only the citation columns are filled)."""
ALL = 45
"""Összes közlemény és összes idézőik."""

COUNT, INDEPENDENT, CITATIONS = 0, 2, 4
"""Columns of a row."""


class SummarySource(Protocol):
    def author_summary(self, author_id: int) -> list[object]: ...


@dataclass(frozen=True, slots=True, kw_only=True)
class AuthorSummaryRow(TableRow):
    model: ClassVar[type[Base]] = AuthorSummary

    author_id: int
    h_index: int | None
    h_index_independent: int | None
    articles: int | None
    article_citations: int | None
    article_citations_independent: int | None
    scientific_publications: int | None
    scientific_citations: int | None
    scientific_citations_independent: int | None
    publications: int | None
    citations: int | None
    citations_independent: int | None
    raw: list[object]


def _cell(rows: list[object], row: int, col: int) -> int | None:
    try:
        value = rows[row][col]  # ty: ignore[not-subscriptable]
    except (IndexError, KeyError, TypeError):
        return None
    if isinstance(value, bool) or not isinstance(value, int | str):
        return None
    try:
        return int(value)
    except ValueError:
        return None


def parse_summary(author_id: int, rows: list[object]) -> AuthorSummaryRow:
    if len(rows) <= ALL:
        raise ValueError(f"author {author_id}: summary has only {len(rows)} rows")
    return AuthorSummaryRow(
        author_id=author_id,
        h_index=_cell(rows, HIRSCH, CITATIONS),
        h_index_independent=_cell(rows, HIRSCH, INDEPENDENT),
        articles=_cell(rows, ARTICLES, COUNT),
        article_citations=_cell(rows, ARTICLES, CITATIONS),
        article_citations_independent=_cell(rows, ARTICLES, INDEPENDENT),
        scientific_publications=_cell(rows, SCIENTIFIC, COUNT),
        scientific_citations=_cell(rows, SCIENTIFIC, CITATIONS),
        scientific_citations_independent=_cell(rows, SCIENTIFIC, INDEPENDENT),
        publications=_cell(rows, ALL, COUNT),
        citations=_cell(rows, ALL, CITATIONS),
        citations_independent=_cell(rows, ALL, INDEPENDENT),
        raw=rows,
    )


@dataclass(frozen=True, slots=True)
class SummaryProgress:
    index: int
    of: int
    author_id: int
    h_index: int | None
    error: str | None = None


def fetch_summaries(
    session: Session,
    client: SummarySource,
    author_ids: Sequence[int],
    *,
    refresh: bool = False,
    on_progress: Callable[[SummaryProgress], Any] | None = None,
) -> int:
    """Store the summary table of each author. Restartable: authors already
    stored are skipped unless ``refresh``. An author whose table can't be read
    is reported and skipped, not fatal. Returns the number fetched."""
    todo = list(dict.fromkeys(author_ids))
    if not refresh:
        have = set(session.scalars(select(AuthorSummary.author_id)))
        todo = [a for a in todo if a not in have]
    fetched = 0
    for i, author_id in enumerate(todo, 1):
        try:
            row = parse_summary(author_id, client.author_summary(author_id))
        except (ValueError, TypeError, httpx.HTTPStatusError) as exc:
            if on_progress:
                on_progress(SummaryProgress(i, len(todo), author_id, None, str(exc)))
            continue
        upsert(session, [row])
        session.commit()
        fetched += 1
        if on_progress:
            on_progress(SummaryProgress(i, len(todo), author_id, row.h_index))
    return fetched
