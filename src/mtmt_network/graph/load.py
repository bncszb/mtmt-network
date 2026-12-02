"""Load the ``export`` CSV (one row per author on a paper) into a co-authorship
graph. Needs only the CSV, not the database.

Nodes are registered authors, keyed by ``author_mtid`` (with
``include_unregistered``, also unregistered names as ``n:<name>``). Node
attributes: ``label`` (name), ``papers``, ``group`` (the group listed most often, ""
for none) and ``group_papers`` (``{group: papers}``). Edges carry ``weight``
(shared papers), ``newman_weight`` (sum of 1/(n-1) over shared papers, n = the
paper's full author count) and ``first_year`` / ``last_year``.
"""

from __future__ import annotations

import csv
from collections import Counter, defaultdict
from collections.abc import Collection, Iterable, Sequence
from dataclasses import dataclass
from itertools import combinations
from pathlib import Path

import networkx as nx

SEP = ";"


@dataclass(frozen=True, slots=True)
class AuthorshipCsvRow:
    publication_mtid: int
    year: int | None
    title: str
    subtype: str
    journal: str
    quartile: str
    citations: int | None
    author_mtid: int | None
    name: str
    groups: tuple[str, ...]
    """Group(s) the author listed on this paper."""

    @property
    def node(self) -> str:
        return str(self.author_mtid) if self.author_mtid else f"n:{self.name}"


def _int(text: str) -> int | None:
    return int(text) if text else None


def read_authorships(path: Path | str) -> list[AuthorshipCsvRow]:
    with Path(path).open(newline="", encoding="utf-8") as f:
        return [
            AuthorshipCsvRow(
                publication_mtid=int(r["publication_mtid"]),
                year=_int(r["year"]),
                title=r["title"],
                subtype=r["subtype"],
                journal=r["journal"],
                quartile=r["quartile"],
                citations=_int(r["citations"]),
                author_mtid=_int(r["author_mtid"]),
                name=r["name"],
                groups=tuple(g for g in r["group"].split(SEP) if g),
            )
            for r in csv.DictReader(f)
        ]


@dataclass(frozen=True, slots=True, kw_only=True)
class LoadOptions:
    year_from: int | None = None
    year_to: int | None = None
    subtypes: Collection[str] | None = ("Article",)
    """Keep only these subtypes; ``None`` keeps all (abstracts included)."""
    max_authors: int | None = 50
    """Skip papers with more authors (consortium papers make cliques)."""
    include_unregistered: bool = False
    groups_only: bool = False
    """Keep only authors who listed a group at least once (drops externals)."""


def filter_rows(
    rows: Iterable[AuthorshipCsvRow], opts: LoadOptions = LoadOptions()
) -> list[AuthorshipCsvRow]:
    """Paper-level filters (year, subtype, author count)."""
    kept = [
        r
        for r in rows
        if (opts.year_from is None or (r.year or 0) >= opts.year_from)
        and (opts.year_to is None or (r.year or 0) <= opts.year_to)
        and (opts.subtypes is None or r.subtype in opts.subtypes)
    ]
    if opts.max_authors is None:
        return kept
    size = Counter(r.publication_mtid for r in kept)
    return [r for r in kept if size[r.publication_mtid] <= opts.max_authors]


def coauthor_graph(
    rows: Sequence[AuthorshipCsvRow], opts: LoadOptions = LoadOptions()
) -> nx.Graph:
    rows = filter_rows(rows, opts)
    size = Counter(r.publication_mtid for r in rows)
    by_paper: dict[int, list[AuthorshipCsvRow]] = defaultdict(list)
    group_papers: dict[str, Counter[str]] = defaultdict(Counter)
    names: dict[str, Counter[str]] = defaultdict(Counter)
    for r in rows:
        if r.author_mtid is None and not opts.include_unregistered:
            continue
        by_paper[r.publication_mtid].append(r)
        group_papers[r.node].update(r.groups)
        names[r.node][r.name] += 1

    def keep(node: str) -> bool:
        return not opts.groups_only or bool(group_papers[node])

    papers = Counter(
        node for authors in by_paper.values() for node in {a.node for a in authors}
    )
    g = nx.Graph()
    for pub, authors in by_paper.items():
        nodes = sorted({a.node for a in authors if keep(a.node)})
        year = authors[0].year
        for a in authors:
            if a.node in nodes and a.node not in g:
                counts = group_papers[a.node]
                g.add_node(
                    a.node,
                    label=names[a.node].most_common(1)[0][0],
                    papers=papers[a.node],
                    group=counts.most_common(1)[0][0] if counts else "",
                    group_papers=dict(counts),
                )
        share = 1 / (size[pub] - 1) if size[pub] > 1 else 0.0
        for u, v in combinations(nodes, 2):
            if g.has_edge(u, v):
                e = g.edges[u, v]
                e["weight"] += 1
                e["newman_weight"] += share
                if year is not None:
                    e["first_year"] = min(e["first_year"] or year, year)
                    e["last_year"] = max(e["last_year"] or year, year)
            else:
                g.add_edge(
                    u,
                    v,
                    weight=1,
                    newman_weight=share,
                    first_year=year,
                    last_year=year,
                )
    return g
