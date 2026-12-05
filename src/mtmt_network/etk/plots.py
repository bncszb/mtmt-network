"""Plots of the faculty comparison, Hungarian labels.

Every ``draw_*`` function draws into a given figure and takes ``scale``
(1 = medium size), so the same plot can be exported at several sizes with
readable text and markers; see :func:`export`. The drawing code of the
network plots follows ``notebooks/etk_network.ipynb``.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import matplotlib as mpl
import matplotlib.pyplot as plt
import networkx as nx
import numpy as np
import pandas as pd
from matplotlib.figure import Figure
from matplotlib.ticker import FuncFormatter, MaxNLocator

from mtmt_network.etk.analysis import (
    FACULTIES,
    CpmResult,
    FunnelStep,
    JournalConcentration,
    PowerLawFit,
)

COLORS = {"PTE": "#2a78d6", "SE": "#eb6834", "SZTE": "#1baf7a", "DE": "#eda100"}
INK = "#1d1d1f"
MUTED = "#6e6e73"
GREY = "#b5b3ad"
LIGHT = "#e6e4df"
SHARED_COLOR = "#0b0b0b"
TARGETED = "#d63a3a"
RANDOM = "#7c7c80"
COMMUNITY_COLORS = [
    "#6250d6",
    "#e87ba4",
    "#008300",
    "#e34948",
    "#8c564b",
    "#17becf",
    "#bcbd22",
    "#3b3b3b",
]
"""Louvain communities: deliberately not the faculty colours."""

SIZES: dict[str, tuple[float, float]] = {
    "s": (6.4, 3.6),
    "m": (9.6, 5.4),
    "l": (13.33, 7.5),
}
"""Figure size in inches per export size (16:9). At 200 dpi: 1280x720,
1920x1080 and 2666x1500 pixels."""
SCALES = {"s": 1.1, "m": 1.05, "l": 1.3}
"""Text and marker scale per export size."""
DPI = 200
BASE_FONT = 10

type Draw = Callable[[Figure, float], None]


def _style(scale: float) -> dict[str, Any]:
    size = BASE_FONT * scale
    return {
        "font.size": size,
        "axes.titlesize": size * 1.15,
        "axes.titleweight": "bold",
        "axes.titlelocation": "left",
        "axes.labelsize": size,
        "axes.labelcolor": INK,
        "axes.edgecolor": GREY,
        "axes.spines.top": False,
        "axes.spines.right": False,
        "xtick.color": MUTED,
        "ytick.color": MUTED,
        "xtick.labelsize": size * 0.9,
        "ytick.labelsize": size * 0.9,
        "legend.fontsize": size * 0.9,
        "legend.frameon": False,
        "axes.grid": True,
        "grid.color": LIGHT,
        "grid.linewidth": 0.6 * scale,
        "lines.linewidth": 1.8 * scale,
        "lines.markersize": 4.5 * scale,
        "font.family": ["DejaVu Sans"],
        "figure.facecolor": "white",
        "savefig.facecolor": "white",
    }


def show(draw: Draw, size: str = "m") -> None:
    """Draw a figure inline (Jupyter) at one of the export sizes."""
    scale = SCALES[size]
    with mpl.rc_context(_style(scale)):  # ty: ignore[invalid-argument-type]
        fig = plt.figure(figsize=SIZES[size], layout="constrained")
        draw(fig, scale)
        plt.show()


def export(name: str, draw: Draw, out_dir: Path) -> list[Path]:
    """Draw ``name`` at every size into ``out_dir/<size>/<name>.png``."""
    written = []
    for size, figsize in SIZES.items():
        scale = SCALES[size]
        with mpl.rc_context(_style(scale)):  # ty: ignore[invalid-argument-type]
            fig = plt.figure(figsize=figsize, layout="constrained")
            draw(fig, scale)
            path = out_dir / size / f"{name}.png"
            path.parent.mkdir(parents=True, exist_ok=True)
            fig.savefig(path, dpi=DPI)
            plt.close(fig)
        written.append(path)
    return written


def _hu(x: float, _pos: object = None) -> str:
    """Tick label with a decimal comma, without trailing zeros."""
    return f"{x:g}".replace(".", ",")


def _plain_log(ax: plt.Axes, *axes: str) -> None:
    for name in axes or ("x", "y"):
        getattr(ax, f"{name}axis").set_major_formatter(FuncFormatter(_hu))


def _faculty_legend(ax: plt.Axes, scale: float, **kw: object) -> None:
    for f in FACULTIES:
        ax.scatter([], [], color=COLORS[f], label=f, s=40 * scale)
    ax.legend(**kw)


# --- Data -----------------------------------------------------------------------


def draw_funnel(fig: Figure, scale: float, funnel: list[FunnelStep]) -> None:
    ax = fig.subplots()
    labels = [s.label for s in funnel][::-1]
    papers = [s.papers for s in funnel][::-1]
    people = [s.people for s in funnel][::-1]
    y = np.arange(len(funnel))
    ax.barh(y + 0.2, papers, height=0.38, color=INK, label="cikk")
    ax.barh(y - 0.2, people, height=0.38, color=GREY, label="szerző")
    for yi, p, q in zip(y, papers, people, strict=True):
        ax.text(p, yi + 0.2, f" {p:,}".replace(",", " "), va="center")
        ax.text(q, yi - 0.2, f" {q:,}".replace(",", " "), va="center", color=MUTED)
    ax.set_yticks(y, labels)
    ax.grid(axis="y", visible=False)
    ax.set_xlim(0, max(papers + people) * 1.18)
    ax.set_xlabel("darab")
    ax.legend(loc="center right")
    ax.set_title("Adatszűrés, 2011–2025")


def draw_articles_per_year(fig: Figure, scale: float, per_year: pd.DataFrame) -> None:
    ax = fig.subplots()
    for f in FACULTIES:
        ax.plot(per_year.index, per_year[f], color=COLORS[f], marker="o", label=f)
    ax.plot(
        per_year.index,
        per_year["shared"],
        color=SHARED_COLOR,
        marker="o",
        linestyle="--",
        label="2+ kar közös",
    )
    ax.set_title("Tudományos cikkek évente, karonként")
    ax.set_ylabel("cikk")
    ax.set_ylim(bottom=0)
    ax.legend(ncols=5, loc="upper left")


# --- Networks -------------------------------------------------------------------


def layout_combined(h: nx.Graph) -> dict[int, np.ndarray]:
    """ForceAtlas2 positions of the combined network (10–20 s)."""
    radius = {n: 0.5 + 0.15 * h.nodes[n]["papers"] ** 0.5 for n in h}
    return nx.forceatlas2_layout(
        h,
        seed=1,
        max_iter=1000,
        node_size=radius,
        scaling_ratio=5.0,
        strong_gravity=True,
        gravity=0.5,
    )


def draw_network(
    fig: Figure,
    scale: float,
    h: nx.Graph,
    pos: dict[int, np.ndarray],
    *,
    labels: int = 12,
    title: str | None = None,
    highlight: set[int] | None = None,
) -> None:
    """Combined network: colour = faculty, size = articles, black = links
    between faculties. ``highlight`` nodes get a black ring (e.g. brokers)."""
    ax = fig.subplots()
    same = [
        (a, b) for a, b in h.edges if h.nodes[a]["faculty"] == h.nodes[b]["faculty"]
    ]
    cross = [
        (a, b) for a, b in h.edges if h.nodes[a]["faculty"] != h.nodes[b]["faculty"]
    ]
    nx.draw_networkx_edges(
        h, pos, edgelist=same, width=0.35 * scale, alpha=0.25, edge_color=GREY, ax=ax
    )
    nx.draw_networkx_edges(
        h, pos, edgelist=cross, width=0.9 * scale, edge_color=SHARED_COLOR, ax=ax
    )
    nx.draw_networkx_nodes(
        h,
        pos,
        node_color=[COLORS[h.nodes[n]["faculty"]] for n in h],
        node_size=[(6 + 1.6 * h.nodes[n]["papers"]) * scale**2 for n in h],
        edgecolors="white",
        linewidths=0.4 * scale,
        ax=ax,
    )
    if highlight:
        ring = [n for n in h if n in highlight]
        nx.draw_networkx_nodes(
            h,
            pos,
            nodelist=ring,
            node_color="none",
            node_size=[(60 + 1.6 * h.nodes[n]["papers"]) * scale**2 for n in ring],
            edgecolors=SHARED_COLOR,
            linewidths=1.6 * scale,
            ax=ax,
        )
        named = ring
    else:
        named = sorted(h, key=lambda n: h.nodes[n]["papers"], reverse=True)[:labels]
    if named:
        nx.draw_networkx_labels(
            h,
            pos,
            labels={n: h.nodes[n]["name"] for n in named},
            font_size=BASE_FONT * scale * 0.65,
            bbox={
                "boxstyle": "round,pad=0.15",
                "fc": "white",
                "ec": "none",
                "alpha": 0.7,
            },
            ax=ax,
        )
    _faculty_legend(ax, scale, loc="lower left")
    ax.plot([], [], color=SHARED_COLOR, label="karok közötti kapcsolat")
    ax.legend(loc="lower left")
    if title:
        ax.set_title(title)
    ax.set_axis_off()


def draw_faculty_communities(
    fig: Figure,
    scale: float,
    networks: dict[str, tuple[nx.Graph, list[set[int]], dict[int, np.ndarray]]],
) -> None:
    """Each faculty's largest component, coloured by Louvain community."""
    axes = fig.subplots(1, 4)
    for ax, f in zip(axes, FACULTIES, strict=True):
        g, communities, pos = networks[f]
        color = {}
        for i, c in enumerate(communities):
            for n in c:
                color[n] = COMMUNITY_COLORS[i] if i < len(COMMUNITY_COLORS) else GREY
        nx.draw_networkx_edges(
            g, pos, width=0.3 * scale, alpha=0.25, edge_color=GREY, ax=ax
        )
        nx.draw_networkx_nodes(
            g,
            pos,
            node_color=[color[n] for n in g],
            node_size=[(3 + 0.9 * g.nodes[n]["papers"]) * scale**2 for n in g],
            edgecolors="white",
            linewidths=0.3 * scale,
            ax=ax,
        )
        ax.set_title(
            f"{f}: {g.number_of_nodes()} fő\n{len(communities)} közösség",
            fontsize=BASE_FONT * scale * 1.05,
        )
        ax.set_axis_off()


def draw_over_time(fig: Figure, scale: float, table: pd.DataFrame) -> None:
    measures = {
        "people": "Szerzők a hálózatban",
        "largest_share": "Óriáskomponens aránya",
        "modularity": "Modularitás (Louvain)",
        "clustering": "Klaszterezettség",
    }
    axes = fig.subplots(2, 2, sharex=True)
    for ax, (col, title) in zip(axes.flat, measures.items(), strict=True):
        for f in FACULTIES:
            part = table[table["faculty"] == f]
            ax.plot(part["middle"], part[col], color=COLORS[f], marker="o", label=f)
        ax.set_title(title)
        ax.set_ylim(bottom=0)
        ax.xaxis.set_major_locator(MaxNLocator(integer=True))
    handles, labels = axes[0, 0].get_legend_handles_labels()
    fig.legend(handles, labels, ncols=4, loc="outside upper center")
    for ax in axes[1]:
        ax.set_xlabel("hároméves ablak középső éve")


def draw_shared_heatmap(fig: Figure, scale: float, matrix: pd.DataFrame) -> None:
    ax = fig.subplots()
    values = matrix.to_numpy(dtype=float)
    shown = np.where(np.eye(len(values), dtype=bool), np.nan, values)
    ax.imshow(shown, cmap="Greys", vmin=0, vmax=np.nanmax(shown) * 1.3)
    for i in range(len(values)):
        for j in range(len(values)):
            if i != j:
                ax.text(
                    j,
                    i,
                    f"{int(values[i, j])}",
                    ha="center",
                    va="center",
                    fontsize=BASE_FONT * scale * 1.4,
                    fontweight="bold",
                    color="white" if values[i, j] > np.nanmax(shown) * 0.6 else INK,
                )
    ax.set_xticks(range(len(FACULTIES)), FACULTIES)
    ax.set_yticks(range(len(FACULTIES)), FACULTIES)
    for tick, f in zip(ax.get_xticklabels(), FACULTIES, strict=True):
        tick.set_color(COLORS[f])
        tick.set_fontweight("bold")
    for tick, f in zip(ax.get_yticklabels(), FACULTIES, strict=True):
        tick.set_color(COLORS[f])
        tick.set_fontweight("bold")
    ax.grid(False)
    ax.set_title("Közös cikkek karpáronként, 2011–2025")


# --- Degree distribution --------------------------------------------------------


def _ccdf(values: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    x = np.sort(np.unique(values))
    y = np.array([(values >= v).mean() for v in x])
    return x, y


def draw_degree(
    fig: Figure,
    scale: float,
    degrees: np.ndarray,
    ba_degrees: np.ndarray,
    fit: PowerLawFit,
) -> None:
    ax = fig.subplots()
    x, y = _ccdf(degrees)
    ax.loglog(x, y, "o", color=INK, label="négy kar közös hálózata")
    bx, by = _ccdf(ba_degrees)
    ax.loglog(bx, by, "s", color=GREY, label="Barabási–Albert modell (azonos méret)")
    tail = (degrees >= fit.k_min).mean()
    xs = np.linspace(fit.k_min, degrees.max(), 50)
    ax.loglog(
        xs,
        tail * (xs / fit.k_min) ** (1 - fit.gamma),
        color=TARGETED,
        label=f"hatványfüggvény a farokra, γ = {fit.gamma:.1f} (k ≥ {fit.k_min})".replace(
            ".", ","
        ),
    )
    _plain_log(ax, "x")
    ax.set_xlabel("fokszám k (társszerzők száma a karokon belül)")
    ax.set_ylabel("P(K ≥ k)")
    ax.set_title("Fokszámeloszlás (kumulatív, log–log)")
    ax.legend(loc="lower left")


# --- Communities ----------------------------------------------------------------


def draw_cpm(
    fig: Figure, scale: float, result: CpmResult, faculty_of: dict[int, str]
) -> None:
    """Community sizes, stacked by faculty: which communities span faculties."""
    ax_sizes, ax_members = fig.subplots(1, 2, width_ratios=[2.2, 1])
    shown = result.communities[:12]
    bottoms = np.zeros(len(shown))
    for f in FACULTIES:
        counts = np.array([sum(1 for n in c if faculty_of[n] == f) for c in shown])
        ax_sizes.bar(
            range(len(shown)), counts, bottom=bottoms, color=COLORS[f], label=f
        )
        bottoms += counts
    ax_sizes.set_yscale("log")
    ax_sizes.set_xticks(range(len(shown)), [str(i + 1) for i in range(len(shown))])
    ax_sizes.set_xlabel("közösség (méret szerint)")
    ax_sizes.set_ylabel("tagok száma (log)")
    ax_sizes.set_title(f"CPM-közösségek (k = {result.k})")
    ax_sizes.legend(ncols=2, loc="upper right")
    ax_sizes.grid(axis="x", visible=False)

    m = pd.Series(result.memberships).value_counts().sort_index()
    ax_members.bar(m.index.astype(str), m.values, color=INK)
    for x, v in zip(m.index.astype(str), m.values, strict=True):
        ax_members.text(x, v, f"{v}", ha="center", va="bottom")
    ax_members.set_xlabel("tagságok száma (mᵢ)")
    ax_members.set_ylabel("szerzők")
    ax_members.set_title("Többes tagság")
    ax_members.grid(axis="x", visible=False)


# --- Brokers --------------------------------------------------------------------


def draw_brokers(fig: Figure, scale: float, table: pd.DataFrame) -> None:
    ax = fig.subplots()
    t = table.iloc[::-1]
    y = np.arange(len(t))
    ax.barh(y, t["betweenness"], color=[COLORS[f] for f in t["faculty"]])
    for yi, (_, r) in zip(y, t.iterrows(), strict=True):
        ax.text(
            r["betweenness"],
            float(yi),
            f"  {r['degree']} társszerző · {r['other_faculty_links']} más karról",
            va="center",
            color=MUTED,
            fontsize=BASE_FONT * scale * 0.8,
        )
    ax.set_yticks(
        y, [f"{n} ({f})" for n, f in zip(t["name"], t["faculty"], strict=True)]
    )
    ax.set_xlim(0, t["betweenness"].max() * 2.0)
    ax.set_xlabel("közöttiségi centralitás (betweenness)")
    ax.grid(axis="y", visible=False)
    ax.set_title("A legfontosabb összekötő szereplők")


def draw_removal(fig: Figure, scale: float, table: pd.DataFrame) -> None:
    ax_links, ax_lcc = fig.subplots(1, 2, sharex=True)
    for strategy, color, label in (
        ("targeted", TARGETED, "célzott (legnagyobb közöttiség)"),
        ("random", RANDOM, "véletlen (20 futás átlaga)"),
    ):
        part = table[table["strategy"] == strategy]
        ax_links.plot(
            part["removed"], 100 * part["cross_links"], color=color, label=label
        )
        ax_lcc.plot(part["removed"], 100 * part["largest"], color=color, label=label)
    ax_links.set_title("Karközi kapcsolatok")
    ax_links.set_ylabel("%, az eredeti arányában")
    ax_lcc.set_title("Óriáskomponens")
    ax_lcc.set_ylabel("a szerzők %-a")
    for ax in (ax_links, ax_lcc):
        ax.set_xlabel("eltávolított szerzők száma")
        ax.set_ylim(0, 105)
    ax_links.legend(loc="lower left")


# --- Granovetter ----------------------------------------------------------------


def draw_overlap(
    fig: Figure, scale: float, asym: pd.DataFrame, sym: pd.DataFrame
) -> None:
    """Binned overlap against tie strength: asymmetric (Fronczak) and
    symmetric (Onnela / Pan–Saramäki)."""
    ax_a, ax_s = fig.subplots(1, 2)
    ax_a.plot(asym["x"], asym["y"], marker="o", color=INK)
    ax_a.set_xlabel("aszimmetrikus kötéserő  vᵢⱼ = wᵢⱼ / pᵢ")
    ax_a.set_ylabel("átlagos átfedés  Qᵢⱼ")
    ax_a.set_title("Egyéni nézőpont\n(Fronczak és mtsai)")
    ax_s.plot(sym["x"], sym["y"], marker="o", color=GREY)
    ax_s.set_xticks(
        sym["x"],
        [str(int(x)) if x < sym["x"].max() else f"{int(x)}+" for x in sym["x"]],
    )
    ax_s.set_xlabel("közös cikkek száma  wᵢⱼ")
    ax_s.set_ylabel("átlagos átfedés  Oᵢⱼ")
    ax_s.set_title("Szimmetrikus mérés\n(Pan és Saramäki)")
    for ax in (ax_a, ax_s):
        ax.set_ylim(bottom=0)


def draw_ties_vs_h(
    fig: Figure, scale: float, authors: pd.DataFrame, bins: pd.DataFrame
) -> None:
    """Mean tie strength of each author against career h-index."""
    ax_scatter, ax_bins = fig.subplots(1, 2)
    for f in FACULTIES:
        part = authors[authors["faculty"] == f]
        ax_scatter.scatter(
            part["v"],
            part["h_index"],
            s=10 * scale**2,
            alpha=0.55,
            color=COLORS[f],
            label=f,
            edgecolors="none",
        )
    ax_scatter.set_xscale("log")
    _plain_log(ax_scatter, "x")
    cap = float(authors["h_index"].quantile(0.995))
    ax_scatter.set_ylim(-1, cap * 1.05)
    ax_scatter.set_xlabel("átlagos kötéserő ⟨vᵢⱼ⟩ (log)")
    ax_scatter.set_ylabel("h-index (MTMT)")
    ax_scatter.set_title("Szerzőnként")
    ax_scatter.legend(ncols=2, loc="upper right")
    ax_bins.plot(bins["x"], bins["y"], marker="o", color=INK)
    ax_bins.set_xscale("log")
    _plain_log(ax_bins, "x")
    ax_bins.set_xlabel("⟨vᵢⱼ⟩ tizedek (log)")
    ax_bins.set_ylabel("átlagos h-index")
    ax_bins.set_title("Tizedenként átlagolva")
    ax_bins.set_ylim(bottom=0)


# --- Quality --------------------------------------------------------------------

QUARTILE_COLORS = {
    "D1": "#0b3d91",
    "Q1": "#2a78d6",
    "Q2": "#7fb0ea",
    "Q3": "#c3d9f3",
    "Q4": "#e4edf8",
    "nincs": LIGHT,
}


def draw_quartiles(fig: Figure, scale: float, shares: pd.DataFrame) -> None:
    ax = fig.subplots()
    left = np.zeros(len(shares))
    y = np.arange(len(shares))[::-1]
    for q in shares.columns:
        vals = 100 * shares[q].to_numpy()
        ax.barh(
            y,
            vals,
            left=left,
            color=QUARTILE_COLORS[q],
            label=q if q != "nincs" else "nincs besorolás",
            edgecolor="white",
        )
        for yi, l, v in zip(y, left, vals, strict=True):
            if v >= 6:
                ax.text(
                    l + v / 2,
                    float(yi),
                    f"{v:.0f}%",
                    ha="center",
                    va="center",
                    color="white" if q in ("D1", "Q1") else INK,
                    fontsize=BASE_FONT * scale * 0.85,
                )
        left += vals
    ax.set_yticks(y, shares.index)
    for tick, f in zip(ax.get_yticklabels(), shares.index, strict=True):
        tick.set_color(COLORS[f])
        tick.set_fontweight("bold")
    ax.set_xlim(0, 100)
    ax.set_xlabel("a kar cikkeinek %-a")
    ax.grid(False)
    ax.legend(ncols=6, loc="upper center", bbox_to_anchor=(0.5, -0.14))
    ax.set_title("Cikkek folyóirat-kvartilis szerint (SJR legjobb besorolás)")


def draw_journals(
    fig: Figure, scale: float, concentration: list[JournalConcentration]
) -> None:
    ax_share, ax_cites = fig.subplots(1, 2)
    y = np.arange(len(concentration))[::-1]
    labels = [f"{c.faculty}: {c.journal}" for c in concentration]
    ax_share.barh(
        y,
        [100 * c.share for c in concentration],
        color=[COLORS[c.faculty] for c in concentration],
    )
    for yi, c in zip(y, concentration, strict=True):
        ax_share.text(
            100 * c.share, yi, f" {100 * c.share:.0f}% ({c.articles})", va="center"
        )
    ax_share.set_yticks(y, labels)
    ax_share.set_xlim(0, max(100 * c.share for c in concentration) * 1.45)
    ax_share.set_xlabel("a kar cikkeinek %-a")
    ax_share.set_title("Leggyakoribb lap\nrészesedése")
    ax_share.grid(axis="y", visible=False)

    width = 0.38
    ax_cites.barh(
        y + width / 2,
        [c.cites_out for c in concentration],
        height=width,
        color=GREY,
        label="többi folyóirat",
    )
    ax_cites.barh(
        y - width / 2,
        [c.cites_in for c in concentration],
        height=width,
        color=[COLORS[c.faculty] for c in concentration],
        label="leggyakoribb folyóirat",
    )
    ax_cites.set_yticks(y, [c.faculty for c in concentration])
    ax_cites.set_xlabel("hivatkozás / cikk")
    ax_cites.set_title("Hivatkozottság\n")
    ax_cites.legend(loc="upper center", bbox_to_anchor=(0.5, -0.16), ncols=1)
    ax_cites.grid(axis="y", visible=False)


def draw_network_vs_quality(fig: Figure, scale: float, quality: pd.DataFrame) -> None:
    pairs = [
        ("avg_degree", "h_mean", "átl. fokszám", "átl. h-index"),
        ("largest_share", "q1_share", "óriáskomp. aránya", "D1+Q1 arány"),
        ("cross_link_share", "citations_mean", "karközi arány", "hivatkozás / cikk"),
    ]
    axes = fig.subplots(1, 3)
    for ax, (x, y, xl, yl) in zip(axes, pairs, strict=True):
        for f in FACULTIES:
            ax.scatter(
                quality.loc[x, f],
                quality.loc[y, f],
                s=110 * scale**2,
                color=COLORS[f],
                zorder=3,
            )
            ax.annotate(
                f,
                (quality.loc[x, f], quality.loc[y, f]),
                xytext=(7 * scale, 4 * scale),
                textcoords="offset points",
                fontweight="bold",
                color=COLORS[f],
            )
        ax.set_xlabel(xl)
        ax.set_ylabel(yl)
        ax.margins(0.25)
    fig.suptitle(
        "Hálózat és teljesítmény karonként (n = 4)",
        x=0.01,
        ha="left",
        fontweight="bold",
    )
