"""Animated co-authorship network over a moving time window.

1. **Main pool**: the people selected the same way as ``download-authors``:
   registered authors with at least ``pool_min_papers`` papers affiliated
   under ``units`` in the whole period. With ``groups`` (e.g. the institutes
   before a merger) each pool member gets the group they list most often.
2. **Snapshots**: one co-authorship graph per window (``window_years`` long,
   moving ``step_years`` at a time) of the papers with a pool member on them.
   Pool members are always shown; secondary people (their co-authors) only
   with at least ``min_papers`` papers in the window. Structure metrics are
   computed on the pool-only network of each window.
3. **Layout**: each snapshot's force layout starts from the previous one
   (new people next to their co-authors) and is shifted to keep shared
   people in place, so positions flow instead of jumping. Links pull with the
   log of their weight, so prolific pairs don't collapse into dots.
4. **Frames**: between snapshots positions, sizes and the camera are
   interpolated; people and links leaving fade out, new ones fade in.
5. **Render**: the network with the metric time series beside it and a
   cursor at the current time; ``.mp4`` (needs ffmpeg) or ``.gif``.
"""

from __future__ import annotations

import csv
import math
import random
import re
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, field
from pathlib import Path

import networkx as nx
from sqlalchemy.orm import Session

from mtmt_network.data.authors import affiliated_authors, home_groups
from mtmt_network.graph.build import GraphOptions, build_graph
from mtmt_network.graph.metrics import NetworkMetrics, network_metrics

type Point = tuple[float, float]
type Groups = tuple[tuple[str, tuple[int, ...]], ...]

POOL_COLOR = "#d1495b"
SECONDARY_COLOR = "#8d99ae"
EDGE_COLOR = "#8d99ae"
GROUP_COLORS = ("#d1495b", "#2e86ab", "#e09f3e", "#3b8b5a", "#7b4fa0")
"""Pool colours per group, in ``groups`` order."""
UNGROUPED_COLOR = "#6d3b47"
"""Pool members with no group (e.g. only post-merger units)."""
TEXT_COLOR = "#222222"


@dataclass(frozen=True, slots=True, kw_only=True)
class AnimationOptions:
    units: tuple[int, ...]
    """Units defining the main pool (and their stored sub-units)."""
    year_from: int
    year_to: int
    groups: Groups = ()
    """``(name, units)`` pairs: colour pool members by the group they list
    most often, and measure links between groups."""
    events: tuple[float, ...] = ()
    """Times to mark on the metric panels, e.g. ``2016.0`` for 1 Jan 2016."""
    window_years: int = 3
    step_years: int = 1
    otype: str | None = None
    """Only this publication type, e.g. ``JournalArticle``."""
    pool_min_papers: int = 2
    """Papers under ``units`` in the whole period to be in the main pool."""
    min_papers: int = 2
    """Papers in the window for a secondary person to be shown."""
    label_min_papers: int = 8
    """Papers in the window for a person's name to be shown."""
    max_labels: int = 25
    """At most this many names per frame, the most published first."""
    spread: float = 2.0
    """Spring length multiplier: larger spreads tight clusters apart."""
    outlier_radius: float = 1.6
    """People (mostly unconnected ones) further from the centre than this
    many times the 90th percentile distance are kept on that ring, so they
    don't push the camera out."""
    max_authors: int | None = 50
    """Skip papers with more authors than this (consortium papers)."""
    frames_per_step: int = 24
    """Transition frames between two windows."""
    hold_frames: int = 8
    """Still frames on each window."""
    fps: int = 12
    layout_iterations: int = 80
    seed: int = 0
    width: float = 16.0
    """Figure size in inches (``dpi`` pixels each)."""
    height: float = 9.0
    dpi: int = 110


@dataclass(frozen=True, slots=True)
class Window:
    year_from: int
    year_to: int

    @property
    def label(self) -> str:
        if self.year_from == self.year_to:
            return str(self.year_from)
        return f"{self.year_from}–{self.year_to}"

    @property
    def mid(self) -> float:
        """Middle of the window in years (2011–2013 -> 2012.5)."""
        return (self.year_from + self.year_to + 1) / 2


@dataclass(slots=True)
class Snapshot:
    window: Window
    graph: nx.Graph
    """Node attributes: ``label``, ``papers``, ``pool``, ``group``; edge
    ``weight``."""
    metrics: NetworkMetrics
    """Of the pool-only network of the window."""
    pos: dict[str, Point] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class FrameNode:
    key: str
    x: float
    y: float
    papers: float
    alpha: float
    pool: bool
    group: str | None
    name: str


@dataclass(frozen=True, slots=True)
class FrameEdge:
    source: Point
    target: Point
    weight: float
    alpha: float
    pool: bool
    """Both ends are in the main pool."""


@dataclass(frozen=True, slots=True)
class Frame:
    title: str
    time: float
    """Interpolated window middle, for the metric panels' cursor."""
    nodes: list[FrameNode]
    edges: list[FrameEdge]
    bounds: tuple[float, float, float, float]
    """``(xmin, xmax, ymin, ymax)`` of the camera."""


@dataclass(slots=True)
class AnimationReport:
    snapshots: list[Snapshot]
    frames: int
    metrics_path: Path | None


# --- snapshots ---------------------------------------------------------------


def windows(opts: AnimationOptions) -> list[Window]:
    """Windows of ``window_years`` from ``year_from``, every ``step_years``,
    the last one ending at or before ``year_to``."""
    last_start = max(opts.year_to - opts.window_years + 1, opts.year_from)
    return [
        Window(y, min(y + opts.window_years - 1, opts.year_to))
        for y in range(opts.year_from, last_start + 1, opts.step_years)
    ]


def _short_name(label: str) -> str:
    """``"Szél Ágoston (Anatómia, ...)"`` -> ``"Szél Ágoston"``."""
    return re.sub(r"\s*\(.*\)\s*$", "", label)


def build_snapshots(session: Session, opts: AnimationOptions) -> list[Snapshot]:
    pool = {
        a.author_id
        for a in affiliated_authors(
            session,
            opts.units,
            opts.year_from,
            opts.year_to,
            min_papers=opts.pool_min_papers,
            otype=opts.otype,
        )
    }
    homes = (
        home_groups(
            session, dict(opts.groups), opts.year_from, opts.year_to, otype=opts.otype
        )
        if opts.groups
        else {}
    )
    out: list[Snapshot] = []
    for w in windows(opts):
        g = build_graph(
            session,
            GraphOptions(
                authors=frozenset(pool),
                otype=opts.otype,
                year_from=w.year_from,
                year_to=w.year_to,
                max_authors=opts.max_authors,
            ),
        ).graph
        keep: list[str] = []
        for key, attrs in g.nodes(data=True):
            mtid = attrs.get("mtid")
            attrs["pool"] = mtid in pool
            attrs["group"] = homes.get(mtid) if attrs["pool"] and mtid else None
            if attrs["pool"] or attrs["papers"] >= opts.min_papers:
                keep.append(key)
        shown = g.subgraph(keep).copy()
        pool_graph = shown.subgraph(n for n, d in shown.nodes(data=True) if d["pool"])
        node_groups = {
            n: d["group"] for n, d in pool_graph.nodes(data=True) if d["group"]
        }
        metrics = network_metrics(
            pool_graph, node_groups if opts.groups else None, seed=opts.seed
        )
        out.append(Snapshot(w, shown, metrics))
    return out


# --- layout ------------------------------------------------------------------


def layout(snapshots: Sequence[Snapshot], opts: AnimationOptions) -> None:
    """Fill ``Snapshot.pos``, each layout seeded with the previous one."""
    rng = random.Random(opts.seed)
    sizes = [s.graph.number_of_nodes() for s in snapshots if s.graph]
    # One spring length for all snapshots, so distances stay comparable.
    k = opts.spread / max(sum(sizes) / len(sizes), 1) ** 0.5 if sizes else None
    prev: dict[str, Point] = {}
    for snap in snapshots:
        g = snap.graph
        if not g:
            continue
        for _, _, d in g.edges(data=True):
            d["pull"] = 1 + math.log(d["weight"])
        init: dict[str, Point] = {}
        for n in g:
            if n in prev:
                init[n] = prev[n]
                continue
            near = [prev[m] for m in g[n] if m in prev]
            if near:
                cx = sum(p[0] for p in near) / len(near)
                cy = sum(p[1] for p in near) / len(near)
                init[n] = (cx + rng.gauss(0, 0.05), cy + rng.gauss(0, 0.05))
            else:
                init[n] = (rng.uniform(-1, 1), rng.uniform(-1, 1))
        raw = nx.spring_layout(
            g,
            pos=init,
            k=k,
            iterations=opts.layout_iterations,
            weight="pull",
            seed=opts.seed,
            scale=None,
        )
        pos = {n: (float(p[0]), float(p[1])) for n, p in raw.items()}
        # Undo the drift of people present in both snapshots.
        shared = [n for n in pos if n in prev]
        if shared:
            dx = sum(prev[n][0] - pos[n][0] for n in shared) / len(shared)
            dy = sum(prev[n][1] - pos[n][1] for n in shared) / len(shared)
            pos = {n: (x + dx, y + dy) for n, (x, y) in pos.items()}
        snap.pos = _clamp(pos, opts.outlier_radius)
        prev = {**prev, **snap.pos}  # remember people who left, in case they return


def _clamp(pos: dict[str, Point], radius: float) -> dict[str, Point]:
    """Pull positions beyond ``radius`` x the 90th percentile distance from the
    centroid onto that circle."""
    if len(pos) < 3:
        return pos
    cx = sum(p[0] for p in pos.values()) / len(pos)
    cy = sum(p[1] for p in pos.values()) / len(pos)
    dist = {n: ((x - cx) ** 2 + (y - cy) ** 2) ** 0.5 for n, (x, y) in pos.items()}
    ordered = sorted(dist.values())
    limit = radius * max(ordered[int(0.9 * (len(ordered) - 1))], 1e-9)
    out: dict[str, Point] = {}
    for n, (x, y) in pos.items():
        d = dist[n]
        f = limit / d if d > limit else 1.0
        out[n] = (cx + (x - cx) * f, cy + (y - cy) * f)
    return out


# --- frames ------------------------------------------------------------------


def _ease(t: float) -> float:
    return t * t * (3 - 2 * t)


def _lerp(a: float, b: float, t: float) -> float:
    return a + (b - a) * t


def _bounds(pos: dict[str, Point]) -> tuple[float, float, float, float]:
    if not pos:
        return (-1.0, 1.0, -1.0, 1.0)
    xs = [p[0] for p in pos.values()]
    ys = [p[1] for p in pos.values()]
    pad_x = (max(xs) - min(xs)) * 0.08 + 0.05
    pad_y = (max(ys) - min(ys)) * 0.08 + 0.05
    return (min(xs) - pad_x, max(xs) + pad_x, min(ys) - pad_y, max(ys) + pad_y)


def _blend(a: Snapshot, b: Snapshot, t: float) -> Frame:
    """The frame at ``t`` (0 = ``a``, 1 = ``b``) of the transition."""
    nodes: dict[str, FrameNode] = {}
    for key in a.pos.keys() | b.pos.keys():
        in_a, in_b = key in a.pos, key in b.pos
        src = a.graph.nodes[key] if in_a else b.graph.nodes[key]
        if in_a and in_b:
            (xa, ya), (xb, yb) = a.pos[key], b.pos[key]
            x, y = _lerp(xa, xb, t), _lerp(ya, yb, t)
            papers = _lerp(
                a.graph.nodes[key]["papers"], b.graph.nodes[key]["papers"], t
            )
            alpha = 1.0
        elif in_a:
            x, y = a.pos[key]
            papers, alpha = a.graph.nodes[key]["papers"], 1 - t
        else:
            x, y = b.pos[key]
            papers, alpha = b.graph.nodes[key]["papers"], t
        nodes[key] = FrameNode(
            key,
            x,
            y,
            papers,
            alpha,
            bool(src["pool"]),
            src["group"],
            _short_name(src["label"]),
        )

    edges: list[FrameEdge] = []
    a_edges = {tuple(sorted(e)): d["weight"] for *e, d in a.graph.edges(data=True)}
    b_edges = {tuple(sorted(e)): d["weight"] for *e, d in b.graph.edges(data=True)}
    for u, v in a_edges.keys() | b_edges.keys():
        wa, wb = a_edges.get((u, v)), b_edges.get((u, v))
        if wa is not None and wb is not None:
            weight, alpha = _lerp(wa, wb, t), 1.0
        elif wa is not None:
            weight, alpha = wa, 1 - t
        else:
            weight, alpha = float(wb or 0), t
        nu, nv = nodes[u], nodes[v]
        edges.append(
            FrameEdge(
                (nu.x, nu.y),
                (nv.x, nv.y),
                weight,
                alpha * min(nu.alpha, nv.alpha) ** 0.5,
                nu.pool and nv.pool,
            )
        )

    ba, bb = _bounds(a.pos), _bounds(b.pos)
    bounds = (
        _lerp(ba[0], bb[0], t),
        _lerp(ba[1], bb[1], t),
        _lerp(ba[2], bb[2], t),
        _lerp(ba[3], bb[3], t),
    )
    window = a.window if t < 0.5 else b.window
    time = _lerp(a.window.mid, b.window.mid, t)
    return Frame(window.label, time, list(nodes.values()), edges, bounds)


def frames(snapshots: Sequence[Snapshot], opts: AnimationOptions) -> Iterator[Frame]:
    shown = [s for s in snapshots if s.pos]
    for i, snap in enumerate(shown):
        still = _blend(snap, snap, 0.0)
        for _ in range(opts.hold_frames):
            yield still
        if i + 1 < len(shown):
            for f in range(1, opts.frames_per_step + 1):
                yield _blend(snap, shown[i + 1], _ease(f / opts.frames_per_step))


# --- metric panels -----------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Panel:
    title: str
    value: Callable[[NetworkMetrics], float | None]
    note: Callable[[NetworkMetrics], str] | None = None
    """Extra text for the current window, e.g. the top broker."""
    unit_range: bool = True
    """Values are in [0, 1]."""


def panels(opts: AnimationOptions) -> list[Panel]:
    out = [
        Panel("Largest connected share", lambda m: m.largest_share),
        Panel(
            "Modularity (Louvain)",
            lambda m: m.modularity,
            lambda m: f"{m.communities} communities",
        ),
        Panel("Average clustering", lambda m: m.clustering),
        Panel(
            "Betweenness centralization",
            lambda m: m.betweenness_centralization,
            lambda m: f"top broker: {_short_name(m.top_broker or '-')}",
        ),
    ]
    if opts.groups:
        out += [
            Panel("Links between groups", lambda m: m.cross_group_share),
            Panel("Modularity of the groups", lambda m: m.group_modularity),
        ]
    return out


def write_metrics(snapshots: Sequence[Snapshot], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        fields = list(NetworkMetrics.__dataclass_fields__)
        w.writerow(["window", "year_from", "year_to", *fields])
        for s in snapshots:
            w.writerow(
                [
                    s.window.label,
                    s.window.year_from,
                    s.window.year_to,
                    *(getattr(s.metrics, k) for k in fields),
                ]
            )


# --- rendering ---------------------------------------------------------------


def _group_colors(opts: AnimationOptions) -> dict[str, str]:
    return {
        name: GROUP_COLORS[i % len(GROUP_COLORS)]
        for i, (name, _) in enumerate(opts.groups)
    }


def render(
    frame_list: Sequence[Frame],
    snapshots: Sequence[Snapshot],
    path: Path,
    opts: AnimationOptions,
) -> None:
    """Write the frames as ``.mp4`` (ffmpeg) or ``.gif``."""
    import matplotlib

    matplotlib.use("Agg")
    from matplotlib import pyplot as plt
    from matplotlib.animation import FFMpegWriter, FuncAnimation, PillowWriter
    from matplotlib.collections import LineCollection
    from matplotlib.colors import to_rgba
    from matplotlib.lines import Line2D

    fig = plt.figure(figsize=(opts.width, opts.height), dpi=opts.dpi)
    ax = fig.add_axes((0.0, 0.0, 0.68, 1.0))
    group_colors = _group_colors(opts)
    max_papers = max((n.papers for f in frame_list for n in f.nodes), default=1.0)

    # Metric panels: static series, a moving cursor and value marker.
    shown = [s for s in snapshots if s.pos]
    times = [s.window.mid for s in shown]
    specs = panels(opts)
    gap, top, bottom = 0.035, 0.95, 0.06
    height = (top - bottom - gap * (len(specs) - 1)) / len(specs)
    cursors = []
    for i, spec in enumerate(specs):
        pax = fig.add_axes((0.73, top - (i + 1) * height - i * gap, 0.25, height))
        values = [spec.value(s.metrics) for s in shown]
        ys = [math.nan if v is None else v for v in values]
        pax.plot(times, ys, color="#444444", lw=1.5, marker="o", ms=3)
        for e in opts.events:
            pax.axvline(e, color="#999999", lw=1, ls="--")
        if spec.unit_range:
            pax.set_ylim(0, 1.05)
        pax.set_xlim(times[0] - 0.5, times[-1] + 0.5)
        pax.set_title(spec.title, fontsize=10, loc="left", color=TEXT_COLOR)
        pax.tick_params(labelsize=8)
        pax.spines[["top", "right"]].set_visible(False)
        if i < len(specs) - 1:
            pax.set_xticklabels([])
        line = pax.axvline(times[0], color=POOL_COLOR, lw=1.2)
        (dot,) = pax.plot([times[0]], [ys[0]], "o", color=POOL_COLOR, ms=6)
        note = pax.text(0.99, 0.04, "", transform=pax.transAxes, ha="right", fontsize=8)
        cursors.append((spec, ys, line, dot, note))

    def size(papers: float) -> float:
        return 8 + 350 * (papers / max_papers) ** 0.75

    def node_color(n: FrameNode) -> str:
        if not n.pool:
            return SECONDARY_COLOR
        if not group_colors:
            return POOL_COLOR
        return group_colors.get(n.group or "", UNGROUPED_COLOR)

    def draw(i: int) -> None:
        f = frame_list[i]
        ax.clear()
        ax.set_axis_off()
        ax.set_xlim(f.bounds[0], f.bounds[1])
        ax.set_ylim(f.bounds[2], f.bounds[3])
        if f.edges:
            ax.add_collection(
                LineCollection(
                    [(e.source, e.target) for e in f.edges],
                    colors=[
                        to_rgba("#555555" if e.pool else EDGE_COLOR, 0.3 * e.alpha)
                        for e in f.edges
                    ],
                    linewidths=[0.3 + 0.5 * min(e.weight, 6) for e in f.edges],
                    zorder=1,
                )
            )
        # Secondary people below, the main pool on top.
        for pool, z in ((False, 2), (True, 3)):
            group = [n for n in f.nodes if n.pool is pool]
            if group:
                ax.scatter(
                    [n.x for n in group],
                    [n.y for n in group],
                    s=[size(n.papers) for n in group],
                    c=[to_rgba(node_color(n), 0.9 * n.alpha) for n in group],
                    edgecolors=[to_rgba("white", n.alpha) for n in group],
                    linewidths=0.5,
                    zorder=z,
                )
        named = sorted(
            (
                n
                for n in f.nodes
                if n.papers >= opts.label_min_papers and n.alpha > 0.05
            ),
            key=lambda n: -n.papers * n.alpha,
        )[: opts.max_labels]
        for n in named:
            ax.annotate(
                n.name,
                (n.x, n.y),
                xytext=(4, 4),
                textcoords="offset points",
                fontsize=7 + 5 * (n.papers / max_papers) ** 0.5,
                color=to_rgba(TEXT_COLOR, n.alpha),
                zorder=4,
            )
        n_pool = sum(1 for n in f.nodes if n.pool and n.alpha > 0.5)
        n_all = sum(1 for n in f.nodes if n.alpha > 0.5)
        ax.text(
            0.02,
            0.97,
            f"{f.title}\n{n_pool} main pool · {n_all - n_pool} co-authors",
            transform=ax.transAxes,
            va="top",
            fontsize=16,
            color=TEXT_COLOR,
        )
        legend = [(name, c) for name, c in group_colors.items()] or [
            ("main pool", POOL_COLOR)
        ]
        if group_colors:
            legend.append(("pool, no group", UNGROUPED_COLOR))
        legend.append(("co-author", SECONDARY_COLOR))
        ax.legend(
            handles=[
                Line2D([], [], marker="o", ls="", color=c, label=name, ms=7)
                for name, c in legend
            ],
            loc="lower left",
            frameon=False,
            fontsize=9,
        )

        # Cursor: interpolate the metric between the two nearest windows.
        j = max(0, min(len(times) - 2, sum(1 for t in times if t <= f.time) - 1))
        span = (times[j + 1] - times[j]) if len(times) > 1 else 1.0
        u = 0.0 if len(times) == 1 else min(max((f.time - times[j]) / span, 0), 1)
        current = shown[min(j + round(u), len(shown) - 1)]
        for spec, ys, line, dot, note in cursors:
            a = ys[j]
            b = ys[j + 1] if len(ys) > 1 else a
            line.set_xdata([f.time, f.time])
            dot.set_data([f.time], [_lerp(a, b, u)])
            note.set_text(spec.note(current.metrics) if spec.note else "")

    anim = FuncAnimation(fig, draw, frames=len(frame_list))
    path.parent.mkdir(parents=True, exist_ok=True)
    writer = (
        PillowWriter(fps=opts.fps)
        if path.suffix.lower() == ".gif"
        else FFMpegWriter(fps=opts.fps, bitrate=5000)
    )
    anim.save(str(path), writer=writer)
    plt.close(fig)


def animate(
    session: Session, opts: AnimationOptions, path: Path, *, metrics: bool = True
) -> AnimationReport:
    """Build, lay out and render the animation; with ``metrics`` also write
    the per-window metrics to ``<name>_metrics.csv`` next to it."""
    snapshots = build_snapshots(session, opts)
    layout(snapshots, opts)
    frame_list = list(frames(snapshots, opts))
    metrics_path = None
    if frame_list:
        render(frame_list, snapshots, path, opts)
        if metrics:
            metrics_path = path.with_name(f"{path.stem}_metrics.csv")
            write_metrics(snapshots, metrics_path)
    return AnimationReport(snapshots, len(frame_list), metrics_path)
