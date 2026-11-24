"""Co-authorship network construction and export."""

from __future__ import annotations

import csv
from collections import defaultdict
from dataclasses import dataclass
from itertools import combinations
from pathlib import Path
from typing import Literal

import networkx as nx
from sqlalchemy import select
from sqlalchemy.orm import Session

from mtmt_scraper.models import Author, Authorship, Publication, PublicationInstitute

type GraphFormat = Literal["graphml", "gexf", "csv"]


@dataclass(frozen=True, slots=True)
class GraphOptions:
    institute_id: int | None = None
    year_from: int | None = None
    year_to: int | None = None
    max_authors: int | None = 50
    """Skip papers with more (counted) authors than this: huge consortium
    papers would otherwise add thousands of cliques and dominate the network."""
    include_unregistered: bool = False
    """Also include authors without an MTMT author id, keyed by name."""
    include_editors: bool = False
    """Count editors/other contributors, not just ``authorTyped`` slots."""


@dataclass(slots=True)
class _NodeInfo:
    label: str
    registered: bool
    mtid: int | None = None
    papers: int = 0


def _name_key(family: str | None, given: str | None) -> str:
    return f"name:{(family or '').strip()}, {(given or '').strip()}".casefold()


def build_coauthor_graph(session: Session, opts: GraphOptions) -> nx.Graph:
    """Undirected weighted co-authorship graph.

    Nodes: ``a:<mtid>`` for registered authors (``name:<family, given>`` for
    unregistered ones when enabled). Edge attributes:

    * ``weight`` – number of co-authored papers,
    * ``newman_weight`` – sum of ``1/(n-1)`` over shared papers with ``n`` authors
      (Newman 2001), which down-weights large author teams,
    * ``first_year``/``last_year`` – span of the collaboration.
    """
    stmt = (
        select(
            Authorship.publication_id,
            Authorship.author_id,
            Authorship.family_name,
            Authorship.given_name,
            Publication.published_year,
            Author.label,
        )
        .join(Publication, Publication.mtid == Authorship.publication_id)
        .outerjoin(Author, Author.mtid == Authorship.author_id)
        .where(Authorship.kind == "person")
    )
    if not opts.include_editors:
        stmt = stmt.where(Authorship.is_author.is_(True))
    if not opts.include_unregistered:
        stmt = stmt.where(Authorship.author_id.is_not(None))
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

    papers: dict[int, set[str]] = defaultdict(set)
    years: dict[int, int | None] = {}
    nodes: dict[str, _NodeInfo] = {}
    for pub_id, author_id, family, given, year, label in session.execute(stmt):
        if author_id is not None:
            key = f"a:{author_id}"
            if key not in nodes:
                nodes[key] = _NodeInfo(
                    label=label or f"{family}, {given}", registered=True, mtid=author_id
                )
        else:
            key = _name_key(family, given)
            if key not in nodes:
                nodes[key] = _NodeInfo(label=f"{family}, {given}", registered=False)
        papers[pub_id].add(key)
        years[pub_id] = year

    g = nx.Graph()
    for pub_id, authors in papers.items():
        n = len(authors)
        if opts.max_authors is not None and n > opts.max_authors:
            continue
        year = years[pub_id]
        for key in authors:
            nodes[key].papers += 1
            g.add_node(key)
        if n < 2:
            continue
        for u, v in combinations(sorted(authors), 2):
            if g.has_edge(u, v):
                e = g.edges[u, v]
                e["weight"] += 1
                e["newman_weight"] += 1 / (n - 1)
                if year is not None:
                    e["first_year"] = min(e["first_year"] or year, year)
                    e["last_year"] = max(e["last_year"] or year, year)
            else:
                g.add_edge(
                    u,
                    v,
                    weight=1,
                    newman_weight=1 / (n - 1),
                    first_year=year,
                    last_year=year,
                )

    for key in g.nodes:
        info = nodes[key]
        attrs = g.nodes[key]
        attrs["label"] = info.label
        attrs["registered"] = info.registered
        attrs["papers"] = info.papers
        if info.mtid is not None:
            attrs["mtid"] = info.mtid
    return g


def _clean_for_export(g: nx.Graph) -> nx.Graph:
    """GraphML/GEXF can't store ``None`` attribute values."""
    h = g.copy()
    for _, _, data in h.edges(data=True):
        for k in [k for k, v in data.items() if v is None]:
            del data[k]
    return h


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
    with nodes_path.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["id", "mtid", "label", "registered", "papers"])
        for key, data in g.nodes(data=True):
            w.writerow(
                [
                    key,
                    data.get("mtid"),
                    data["label"],
                    data["registered"],
                    data["papers"],
                ]
            )
    with edges_path.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(
            ["source", "target", "weight", "newman_weight", "first_year", "last_year"]
        )
        for u, v, data in g.edges(data=True):
            w.writerow(
                [
                    u,
                    v,
                    data["weight"],
                    round(data["newman_weight"], 6),
                    data["first_year"],
                    data["last_year"],
                ]
            )
    return [nodes_path, edges_path]
