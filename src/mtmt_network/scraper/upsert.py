"""Generic SQLite upsert helper."""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Sequence
from typing import Any

from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.orm import Session

from mtmt_network.scraper.models import Base

type Row = dict[str, Any]
type JSON = dict[str, Any]

_CHUNK = 500  # rows per INSERT, keeps us under SQLite's bound-variable limit


def chunks[T](items: Sequence[T], size: int = _CHUNK) -> Iterator[Sequence[T]]:
    for i in range(0, len(items), size):
        yield items[i : i + size]


def upsert(
    session: Session,
    model: type[Base],
    rows: Sequence[Row],
    keys: Iterable[str],
    *,
    skip_update: Iterable[str] = (),
) -> None:
    """``INSERT ... ON CONFLICT DO UPDATE`` for the columns present in ``rows``.

    All rows must have the same keys. Columns not in the rows are left as is
    on conflict, so partial rows (e.g. institute snippets) never wipe richer
    data stored earlier.
    """
    if not rows:
        return
    keys = list(keys)
    no_update = {*keys, *skip_update}
    for chunk in chunks(rows):
        stmt = insert(model).values(list(chunk))
        update = {c: stmt.excluded[c] for c in chunk[0] if c not in no_update}
        stmt = (
            stmt.on_conflict_do_update(index_elements=keys, set_=update)
            if update
            else stmt.on_conflict_do_nothing(index_elements=keys)
        )
        session.execute(stmt)
