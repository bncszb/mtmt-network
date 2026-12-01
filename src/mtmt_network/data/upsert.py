"""Bulk SQLite writes of typed rows."""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass, fields
from typing import Any, ClassVar

from sqlalchemy import update
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.orm import InstrumentedAttribute, Session

from mtmt_network.data.models import Base

type JSON = dict[str, Any]
"""An unvalidated JSON object, as returned by the API."""


@dataclass(frozen=True, slots=True, kw_only=True)
class TableRow:
    """A fixed set of columns of one table (``model``). An upsert writes
    exactly those columns, so narrower row classes never wipe richer data
    stored earlier."""

    model: ClassVar[type[Base]]

    def values(self) -> dict[str, Any]:
        """Column -> value, for SQLAlchemy bulk statements."""
        return {f.name: getattr(self, f.name) for f in fields(self)}


_CHUNK = 500  # rows per INSERT, keeps us under SQLite's bound-variable limit


def chunks[T](items: Sequence[T], size: int = _CHUNK) -> Iterator[Sequence[T]]:
    for i in range(0, len(items), size):
        yield items[i : i + size]


def upsert[R: TableRow](
    session: Session,
    rows: Sequence[R],
    *,
    skip_update: Iterable[InstrumentedAttribute[Any]] = (),
) -> None:
    """``INSERT ... ON CONFLICT (primary key) DO UPDATE`` of the row class's
    columns. Columns the class doesn't have are left as is on conflict.
    ``skip_update`` columns are only written on insert.
    """
    if not rows:
        return
    model = type(rows[0]).model
    keys = [c.name for c in model.__table__.primary_key]
    no_update = {*keys, *(c.key for c in skip_update)}
    for chunk in chunks(rows):
        values = [r.values() for r in chunk]
        stmt = insert(model).values(values)
        set_ = {c: stmt.excluded[c] for c in values[0] if c not in no_update}
        stmt = (
            stmt.on_conflict_do_update(index_elements=keys, set_=set_)
            if set_
            else stmt.on_conflict_do_nothing(index_elements=keys)
        )
        session.execute(stmt)


def update_rows[R: TableRow](session: Session, rows: Sequence[R]) -> None:
    """Update existing rows by primary key (all must exist)."""
    if rows:
        session.execute(update(type(rows[0]).model), [r.values() for r in rows])
