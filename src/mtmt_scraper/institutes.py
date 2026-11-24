"""Institute list refresh and lookup."""

from __future__ import annotations

import re
import unicodedata
from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.orm import Session

from mtmt_scraper.api import JSON, MtmtClient
from mtmt_scraper.models import Institute, utcnow

_YEARS_RE = re.compile(r"\[(\d{4})?-(\d{4})?\]\s*$")


def _years_from_label(label: str) -> tuple[int | None, int | None]:
    """``"Semmelweis Egyetem SE [2000-]"`` -> ``(2000, None)``."""
    m = _YEARS_RE.search(label)
    if not m:
        return None, None
    start, end = m.groups()
    return (int(start) if start else None, int(end) if end else None)


def parse_institute(item: JSON) -> dict[str, Any]:
    label = str(item.get("label") or item.get("name") or "")
    from_label, to_label = _years_from_label(label)
    return {
        "mtid": int(item["mtid"]),
        "name": str(item.get("name") or label),
        "name_eng": item.get("nameEng"),
        "label": label,
        "children_count": item.get("childrenCount"),
        "valid_from_year": item.get("validFromYear") or from_label,
        "valid_to_year": item.get("validToYear") or to_label,
        "updated_at": utcnow(),
    }


def update_institutes(session: Session, client: MtmtClient) -> int:
    rows = [parse_institute(i) for i in client.root_institutes()]
    if not rows:
        return 0
    stmt = insert(Institute).values(rows)
    stmt = stmt.on_conflict_do_update(
        index_elements=[Institute.mtid],
        set_={c: stmt.excluded[c] for c in rows[0] if c != "mtid"},
    )
    session.execute(stmt)
    session.commit()
    return len(rows)


def _norm(text: str) -> str:
    """Case- and accent-insensitive form ("Egyetem" matches "egyetem")."""
    decomposed = unicodedata.normalize("NFKD", text.casefold())
    return "".join(c for c in decomposed if not unicodedata.combining(c))


def find_institutes(session: Session, query: str) -> list[Institute]:
    """All institutes whose name/English name/label contains every word of ``query``.

    A purely numeric query is treated as an mtid.
    """
    if query.strip().isdigit():
        inst = session.get(Institute, int(query))
        return [inst] if inst else []
    words = _norm(query).split()
    hits: list[Institute] = []
    for inst in session.scalars(select(Institute).order_by(Institute.name)):
        haystack = _norm(f"{inst.name} {inst.name_eng or ''} {inst.label}")
        if all(w in haystack for w in words):
            hits.append(inst)
    # Currently active institutes first.
    hits.sort(key=lambda i: (i.valid_to_year is not None, i.name))
    return hits
