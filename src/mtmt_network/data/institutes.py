"""Queries over the stored institute hierarchy, and institute lookup."""

from __future__ import annotations

import unicodedata
from collections import defaultdict

from sqlalchemy import select
from sqlalchemy.orm import Session

from mtmt_network.data.models import Institute, InstituteLink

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
