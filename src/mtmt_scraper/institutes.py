"""Institute list, hierarchy crawl and lookup."""

from __future__ import annotations

import unicodedata
from collections import defaultdict
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Any, Protocol

from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from mtmt_scraper.api import MAX_PAGE_SIZE, Page
from mtmt_scraper.models import Institute, InstituteLink, utcnow
from mtmt_scraper.parse import institute_full_row, institute_snippet_row
from mtmt_scraper.schemas import InstituteRecord
from mtmt_scraper.upsert import upsert


class InstituteSource(Protocol):
    def root_institutes(self) -> list[InstituteRecord]: ...

    def institute(self, mtid: int) -> InstituteRecord: ...

    def institute_children_page(
        self, *, parent_id: int, after_mtid: int
    ) -> Page[InstituteRecord]: ...


def upsert_institute_snippets(
    session: Session, items: Iterable[InstituteRecord]
) -> None:
    rows = {i.mtid: institute_snippet_row(i) for i in items}
    upsert(session, Institute, list(rows.values()), ["mtid"])


def update_institutes(session: Session, client: InstituteSource) -> int:
    """Upsert the top-level institutes."""
    rows = [
        {**institute_snippet_row(i), "is_root": True} for i in client.root_institutes()
    ]
    upsert(session, Institute, rows, ["mtid"])
    session.commit()
    return len(rows)


# --- hierarchy -------------------------------------------------------------


def children_map(session: Session) -> dict[int, list[int]]:
    out: dict[int, list[int]] = defaultdict(list)
    for parent, child in session.execute(
        select(InstituteLink.parent_id, InstituteLink.child_id)
    ):
        out[parent].append(child)
    return out


def subtree_depths(session: Session, root_id: int) -> dict[int, int]:
    """``{unit: depth}`` for ``root_id`` and all stored descendants (BFS, so a
    unit reachable along several paths gets its shortest depth)."""
    children = children_map(session)
    depth = {root_id: 0}
    frontier = [root_id]
    while frontier:
        nxt: list[int] = []
        for node in frontier:
            for child in children.get(node, ()):
                if child not in depth:
                    depth[child] = depth[node] + 1
                    nxt.append(child)
        frontier = nxt
    return depth


def unit_anchors(
    session: Session, root_id: int, unit_depth: int | None
) -> dict[int, int]:
    """Map every unit in the subtree of ``root_id`` to the unit representing it.

    With ``unit_depth=None`` every unit maps to itself. With ``unit_depth=N``
    units deeper than N are rolled up to their ancestor N levels below the
    root (e.g. N=1: faculties of a university). Shallower units keep
    themselves.
    """
    children = children_map(session)
    anchor = {root_id: root_id}
    frontier = [(root_id, 0)]
    while frontier:
        nxt: list[tuple[int, int]] = []
        for node, d in frontier:
            for child in children.get(node, ()):
                if child in anchor:
                    continue
                deep = unit_depth is not None and d + 1 > unit_depth
                anchor[child] = anchor[node] if deep else child
                nxt.append((child, d + 1))
        frontier = nxt
    return anchor


@dataclass(frozen=True, slots=True)
class CrawlProgress:
    institute_id: int
    label: str
    children: int
    done_units: int
    pending_units: int


def crawl_institute_tree(
    session: Session,
    client: InstituteSource,
    root_id: int,
    *,
    refresh: bool = False,
    on_progress: Callable[[CrawlProgress], Any] | None = None,
) -> int:
    """Store all descendants of ``root_id`` and the containment links.

    Restartable: a unit is marked ``children_fetched_at`` in the same
    transaction that stores its children, so re-running skips finished units.
    Returns the number of units whose children were fetched in this run.
    """
    if session.get(Institute, root_id) is None:
        upsert(
            session,
            Institute,
            [institute_full_row(client.institute(root_id))],
            ["mtid"],
        )
        session.commit()
    if refresh:
        session.execute(
            update(Institute)
            .where(Institute.mtid.in_(list(subtree_depths(session, root_id))))
            .values(children_fetched_at=None)
        )
        session.commit()

    fetched = 0
    while True:
        subtree = subtree_depths(session, root_id)
        pending = [
            inst
            for inst in session.scalars(
                select(Institute).where(Institute.children_fetched_at.is_(None))
            )
            if inst.mtid in subtree and (inst.children_count or 0) > 0
        ]
        if not pending:
            return fetched
        for i, inst in enumerate(pending):
            items: list[InstituteRecord] = []
            after = 0
            while True:
                page = client.institute_children_page(
                    parent_id=inst.mtid, after_mtid=after
                )
                items.extend(page.items)
                if len(page.items) < MAX_PAGE_SIZE:
                    break
                after = max(c.mtid for c in page.items)
            rows = {c.mtid: institute_full_row(c) for c in items}
            upsert(session, Institute, list(rows.values()), ["mtid"])
            session.execute(
                delete(InstituteLink).where(InstituteLink.parent_id == inst.mtid)
            )
            upsert(
                session,
                InstituteLink,
                [
                    {"parent_id": inst.mtid, "child_id": c}
                    for c in rows
                    if c != inst.mtid
                ],
                ["parent_id", "child_id"],
            )
            inst.children_fetched_at = utcnow()
            session.commit()
            fetched += 1
            if on_progress:
                on_progress(
                    CrawlProgress(
                        inst.mtid, inst.label, len(rows), fetched, len(pending) - i - 1
                    )
                )


def institute_tree(
    session: Session, root_id: int, max_depth: int | None = None
) -> list[tuple[int, Institute]]:
    """Depth-first ``(depth, institute)`` listing of the stored subtree."""
    children = children_map(session)
    units = {
        i.mtid: i
        for i in session.scalars(
            select(Institute).where(
                Institute.mtid.in_(list(subtree_depths(session, root_id)))
            )
        )
    }
    out: list[tuple[int, Institute]] = []

    def visit(node: int, depth: int, path: frozenset[int]) -> None:
        if node not in units:
            return
        out.append((depth, units[node]))
        if max_depth is not None and depth >= max_depth:
            return
        kids = sorted(
            (c for c in children.get(node, ()) if c not in path and c in units),
            key=lambda c: units[c].name,
        )
        for c in kids:
            visit(c, depth + 1, path | {c})

    visit(root_id, 0, frozenset({root_id}))
    return out


# --- lookup ----------------------------------------------------------------


def _norm(text: str) -> str:
    """Case- and accent-insensitive form ("Egyetem" matches "egyetem")."""
    decomposed = unicodedata.normalize("NFKD", text.casefold())
    return "".join(c for c in decomposed if not unicodedata.combining(c))


def find_institutes(session: Session, query: str) -> list[Institute]:
    """Institutes whose name/English name/label/abbreviation contains every
    word of ``query``. A purely numeric query is treated as an mtid.

    Ordered: currently active first, then top-level ones, then by name.
    """
    if query.strip().isdigit():
        inst = session.get(Institute, int(query))
        return [inst] if inst else []
    words = _norm(query).split()
    hits: list[Institute] = []
    for inst in session.scalars(select(Institute)):
        haystack = _norm(
            f"{inst.name} {inst.name_eng or ''} {inst.label} {inst.abbreviation or ''}"
        )
        if all(w in haystack for w in words):
            hits.append(inst)
    hits.sort(key=lambda i: (i.valid_to_year is not None, not i.is_root, i.name))
    return hits
