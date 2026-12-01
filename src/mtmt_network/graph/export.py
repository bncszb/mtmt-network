"""Co-authorship network export (GraphML, GEXF, CSV)."""

from __future__ import annotations

import csv
from collections.abc import Iterable
from pathlib import Path
from typing import Any, Literal

import networkx as nx

type GraphFormat = Literal["graphml", "gexf", "csv"]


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
