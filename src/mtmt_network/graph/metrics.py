"""Structure metrics of a co-authorship network, for tracking change."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

import networkx as nx


@dataclass(frozen=True, slots=True)
class NetworkMetrics:
    nodes: int
    edges: int
    components: int
    largest_share: float
    """Fraction of nodes in the largest connected component."""
    communities: int
    """Louvain communities (weighted, seeded)."""
    modularity: float
    """Modularity of the Louvain partition: how strongly the network splits
    into dense clusters (0 = no structure, towards 1 = separate clusters)."""
    clustering: float
    """Average (unweighted) clustering coefficient."""
    betweenness_centralization: float
    """Freeman centralization of normalized betweenness: 1 = one person
    bridges everything, 0 = brokerage is evenly spread."""
    top_broker: str | None
    """Label of the node with the highest betweenness."""
    cross_group_share: float | None = None
    """Fraction of link weight between nodes of different groups."""
    group_modularity: float | None = None
    """Modularity of the partition into groups: how much the network splits
    along the given groups."""


def network_metrics(
    g: nx.Graph, groups: Mapping[str, str] | None = None, *, seed: int = 0
) -> NetworkMetrics:
    """Metrics of ``g`` (edge attribute ``weight``, node attribute ``label``).
    ``groups`` maps nodes to a group name; nodes without one are ignored by
    the group metrics."""
    n = g.number_of_nodes()
    if n == 0:
        return NetworkMetrics(0, 0, 0, 0.0, 0, 0.0, 0.0, 0.0, None)
    comps = list(nx.connected_components(g))
    largest = max(len(c) for c in comps)
    if g.number_of_edges():
        parts = nx.community.louvain_communities(g, weight="weight", seed=seed)
        modularity = nx.community.modularity(g, parts, weight="weight")
    else:
        parts, modularity = [{v} for v in g], 0.0
    betweenness = nx.betweenness_centrality(g, normalized=True)
    top = max(betweenness, key=lambda v: betweenness[v])
    peak = betweenness[top]
    centralization = (
        sum(peak - b for b in betweenness.values()) / (n - 1) if n > 2 else 0.0
    )

    cross: float | None = None
    group_q: float | None = None
    if groups:
        grouped = [v for v in g if v in groups]
        h = g.subgraph(grouped)
        total = sum(d["weight"] for *_, d in h.edges(data=True))
        if total:
            between = sum(
                d["weight"] for u, v, d in h.edges(data=True) if groups[u] != groups[v]
            )
            cross = between / total
            by_group: dict[str, set[str]] = {}
            for v in grouped:
                by_group.setdefault(groups[v], set()).add(v)
            group_q = nx.community.modularity(h, by_group.values(), weight="weight")

    return NetworkMetrics(
        nodes=n,
        edges=g.number_of_edges(),
        components=len(comps),
        largest_share=largest / n,
        communities=len(parts),
        modularity=modularity,
        clustering=nx.average_clustering(g),
        betweenness_centralization=centralization,
        top_broker=g.nodes[top].get("label") if peak > 0 else None,
        cross_group_share=cross,
        group_modularity=group_q,
    )
