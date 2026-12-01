"""Co-authorship network construction and export."""

from __future__ import annotations

import csv
from collections import Counter, defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from itertools import combinations
from pathlib import Path
from typing import Any, Literal

import networkx as nx
from sqlalchemy import Select, func, select
from sqlalchemy.orm import Session

from mtmt_network.scraper.institutes import unit_anchors
from mtmt_network.scraper.models import (
    Author,
    Authorship,
    AuthorshipAffiliation,
    Institute,
    Publication,
    PublicationInstitute,
)
from mtmt_network.scraper.upsert import chunks

type GraphFormat = Literal["graphml", "gexf", "csv"]
type GraphLevel = Literal["author", "institute"]


@dataclass(frozen=True, slots=True)
class GraphOptions:
    institute_id: int | None = None
    """Only papers downloaded for this institute (``download -i``)."""
    year_from: int | None = None
    year_to: int | None = None
    max_authors: int | None = 50
    """Skip papers with more authors than this: huge consortium papers would
    otherwise add thousands of cliques and dominate the network."""
    include_unregistered: bool = False
    """Also include authors without an MTMT author id, keyed by name."""
    include_editors: bool = False
    """Count editors/other contributors, not just ``authorTyped`` slots."""
    affiliated_with: int | None = None
    """Keep only authorships affiliated (on that paper) with this unit or any of
    its stored sub-units: e.g. only Semmelweis authors, ignoring external ones."""
    level: GraphLevel = "author"
    """``author``: co-authorship network. ``institute``: units are nodes,
    linked when they appear on the same paper."""
    unit_depth: int | None = None
    """Roll affiliation units up to N levels below ``affiliated_with``
    (1 = faculties of a university). Requires ``affiliated_with``."""


@dataclass(slots=True)
class GraphReport:
    graph: nx.Graph
    papers_used: int = 0
    papers_skipped_large: int = 0
    papers_without_affiliations: int = 0
    """Papers in scope whose affiliations were never fetched."""
    warnings: list[str] = field(default_factory=list)


@dataclass(slots=True)
class _Slot:
    key: str | None
    """Author node key; ``None`` for unregistered authors when excluded."""
    label: str
    mtid: int | None
    units: set[int]


def _name_key(family: str | None, given: str | None) -> str:
    return f"name:{(family or '').strip()}, {(given or '').strip()}".casefold()


def _pub_scope(opts: GraphOptions) -> Select[int]:
    stmt = select(Publication.mtid)
    if opts.year_from is not None:
        stmt = stmt.where(Publication.published_year >= opts.year_from)
    if opts.year_to is not None:
        stmt = stmt.where(Publication.published_year <= opts.year_to)
    if opts.institute_id is not None:
        stmt = stmt.where(
            Publication.mtid.in_(
                select(PublicationInstitute.publication_id).where(
                    PublicationInstitute.institute_id == opts.institute_id
                )
            )
        )
    return stmt


def _add_edges(
    g: nx.Graph, members: Iterable[str], year: int | None, team_size: int
) -> None:
    """Clique over ``members``. ``team_size`` is the paper's full author count,
    used for the Newman weight so that filtering doesn't inflate weights."""
    for u, v in combinations(sorted(members), 2):
        share = 1 / max(team_size - 1, 1)
        if g.has_edge(u, v):
            e = g.edges[u, v]
            e["weight"] += 1
            e["newman_weight"] += share
            if year is not None:
                e["first_year"] = min(e["first_year"] or year, year)
                e["last_year"] = max(e["last_year"] or year, year)
        else:
            g.add_edge(
                u, v, weight=1, newman_weight=share, first_year=year, last_year=year
            )


def build_graph(session: Session, opts: GraphOptions) -> GraphReport:
    """Build an author- or institute-level co-authorship network.

    Edge attributes: ``weight`` (number of shared papers), ``newman_weight``
    (sum of ``1/(n-1)`` over shared papers with ``n`` authors, Newman 2001)
    and ``first_year``/``last_year``.
    """
    if opts.unit_depth is not None and opts.affiliated_with is None:
        raise ValueError("unit_depth requires affiliated_with (the root unit)")

    report = GraphReport(graph=nx.Graph())
    scope = _pub_scope(opts)

    anchors: dict[int, int] | None = None
    if opts.affiliated_with is not None:
        anchors = unit_anchors(session, opts.affiliated_with, opts.unit_depth)
        if len(anchors) == 1:
            report.warnings.append(
                f"No sub-units stored for {opts.affiliated_with}; only direct "
                f"affiliations match. Run `mtmt-scraper institutes crawl "
                f"{opts.affiliated_with}` to include its departments."
            )

    report.papers_without_affiliations = (
        session.scalar(
            select(func.count()).where(
                Publication.mtid.in_(scope),
                Publication.affiliations_fetched_at.is_(None),
            )
        )
        or 0
    )

    # Affiliations of every authorship in scope.
    units_of: dict[int, set[int]] = defaultdict(set)
    aff_stmt = (
        select(AuthorshipAffiliation.authorship_id, AuthorshipAffiliation.institute_id)
        .join(Authorship, Authorship.mtid == AuthorshipAffiliation.authorship_id)
        .where(Authorship.publication_id.in_(scope))
    )
    for authorship_id, unit in session.execute(aff_stmt):
        if anchors is None:
            units_of[authorship_id].add(unit)
        elif unit in anchors:
            units_of[authorship_id].add(anchors[unit])

    stmt = (
        select(
            Authorship.mtid,
            Authorship.publication_id,
            Authorship.author_id,
            Authorship.family_name,
            Authorship.given_name,
            Publication.published_year,
            Author.label,
        )
        .join(Publication, Publication.mtid == Authorship.publication_id)
        .outerjoin(Author, Author.mtid == Authorship.author_id)
        .where(Authorship.kind == "person", Authorship.publication_id.in_(scope))
    )
    if not opts.include_editors:
        stmt = stmt.where(Authorship.is_author.is_(True))

    slots: dict[int, list[_Slot]] = defaultdict(list)
    years: dict[int, int | None] = {}
    for mtid, pub_id, author_id, family, given, year, label in session.execute(stmt):
        if author_id is not None:
            key: str | None = f"a:{author_id}"
        elif opts.include_unregistered:
            key = _name_key(family, given)
        else:
            key = None
        slots[pub_id].append(
            _Slot(
                key, label or f"{family}, {given}", author_id, units_of.get(mtid, set())
            )
        )
        years[pub_id] = year

    g = report.graph
    node_units: dict[str, Counter[int]] = defaultdict(Counter)
    node_info: dict[str, _Slot] = {}
    for pub_id, pub_slots in slots.items():
        team_size = len(pub_slots)  # full team, before any filtering
        if opts.max_authors is not None and team_size > opts.max_authors:
            report.papers_skipped_large += 1
            continue
        in_scope = [s for s in pub_slots if anchors is None or s.units]
        if opts.level == "author":
            members = {s.key for s in in_scope if s.key is not None}
            for s in in_scope:
                if s.key is not None:
                    node_info.setdefault(s.key, s)
                    node_units[s.key].update(s.units)
        else:
            members = {f"i:{u}" for s in in_scope for u in s.units}
        if not members:
            continue
        report.papers_used += 1
        for m in members:
            if m not in g:
                g.add_node(m, papers=0)
            g.nodes[m]["papers"] += 1
        _add_edges(g, members, years[pub_id], team_size)

    # Node attributes.
    unit_ids = {u for c in node_units.values() for u in c} | {
        int(n[2:]) for n in g.nodes if n.startswith("i:")
    }
    units = {
        i.mtid: i
        for ids in chunks(list(unit_ids))
        for i in session.scalars(select(Institute).where(Institute.mtid.in_(ids)))
    }
    for key, attrs in g.nodes(data=True):
        if opts.level == "institute":
            inst = units.get(int(key[2:]))
            attrs["mtid"] = int(key[2:])
            attrs["label"] = inst.label if inst else key
            attrs["name_eng"] = (inst.name_eng or "") if inst else ""
            continue
        info = node_info[key]
        attrs["label"] = info.label
        attrs["registered"] = info.mtid is not None
        if info.mtid is not None:
            attrs["mtid"] = info.mtid
        if node_units[key]:
            # Most frequent affiliation: handy for colouring / assortativity.
            unit, _ = node_units[key].most_common(1)[0]
            attrs["unit"] = unit
            attrs["unit_label"] = units[unit].label if unit in units else str(unit)
    return report


def build_coauthor_graph(session: Session, opts: GraphOptions) -> nx.Graph:
    """Shortcut returning only the graph."""
    return build_graph(session, opts).graph


# --- export ----------------------------------------------------------------


def _clean_for_export(g: nx.Graph) -> nx.Graph:
    """GraphML/GEXF can't store ``None`` attribute values."""
    h = g.copy()
    items: list[dict[str, Any]] = [d for _, d in h.nodes(data=True)]
    items += [d for _, _, d in h.edges(data=True)]
    for data in items:
        for k in [k for k, v in data.items() if v is None]:
            del data[k]
    return h


def _columns(rows: Iterable[dict[str, Any]], first: list[str]) -> list[str]:
    seen = {k for r in rows for k in r}
    return [c for c in first if c in seen] + sorted(seen - set(first))


def write_graph(g: nx.Graph, path: Path, fmt: GraphFormat) -> list[Path]:
    """Write the graph; returns the created file(s)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if fmt == "graphml":
        nx.write_graphml(_clean_for_export(g), path)
        return [path]
    if fmt == "gexf":
        nx.write_gexf(_clean_for_export(g), path)
        return [path]

    nodes_path = path.with_name(f"{path.stem}_nodes.csv")
    edges_path = path.with_name(f"{path.stem}_edges.csv")
    node_rows = [{"id": n, **d} for n, d in g.nodes(data=True)]
    edge_rows = [
        {
            "source": u,
            "target": v,
            **d,
            "newman_weight": round(float(d.get("newman_weight", 0.0)), 6),
        }
        for u, v, d in g.edges(data=True)
    ]
    for p, rows, first in (
        (nodes_path, node_rows, ["id", "mtid", "label", "papers"]),
        (edges_path, edge_rows, ["source", "target", "weight", "newman_weight"]),
    ):
        with p.open("w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=_columns(rows, first))
            w.writeheader()
            w.writerows(rows)
    return [nodes_path, edges_path]
