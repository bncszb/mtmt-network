"""Animated co-authorship network over a moving time window.

1. **Main pool**: the people selected the same way as ``download-authors``:
   registered authors with at least ``pool_min_papers`` papers affiliated
   under ``units`` in the whole period.
2. **Snapshots**: one co-authorship graph per window (``window_years`` long,
   moving ``step_years`` at a time) of the papers with a pool member on them.
   Pool members are always shown; secondary people (their co-authors) only
   with at least ``min_papers`` papers in the window.
3. **Layout**: each snapshot's force layout starts from the previous one
   (new people next to their co-authors) and is shifted to keep shared
   people in place, so positions flow instead of jumping.
4. **Frames**: between snapshots positions, sizes and the camera are
   interpolated; people and links leaving fade out, new ones fade in.
5. **Render**: ``.mp4`` (needs ffmpeg) or ``.gif``.
"""

from __future__ import annotations

import random
import re
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field
from pathlib import Path

import networkx as nx
from sqlalchemy.orm import Session

from mtmt_network.data.authors import affiliated_authors
from mtmt_network.graph.build import GraphOptions, build_graph

type Point = tuple[float, float]

POOL_COLOR = "#d1495b"
SECONDARY_COLOR = "#8d99ae"
EDGE_COLOR = "#8d99ae"


@dataclass(frozen=True, slots=True, kw_only=True)
class AnimationOptions:
    units: tuple[int, ...]
    """Units defining the main pool (and their stored sub-units)."""
    year_from: int
    year_to: int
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
    layout_iterations: int = 60
    seed: int = 0
    width: float = 12.0
    """Figure size in inches (``dpi`` pixels each)."""
    height: float = 9.0
    dpi: int = 120


@dataclass(frozen=True, slots=True)
class Window:
    year_from: int
    year_to: int

    @property
    def label(self) -> str:
        if self.year_from == self.year_to:
            return str(self.year_from)
        return f"{self.year_from}–{self.year_to}"


@dataclass(slots=True)
class Snapshot:
    window: Window
    graph: nx.Graph
    """Node attributes: ``label``, ``papers``, ``pool``; edge ``weight``."""
    pos: dict[str, Point] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class FrameNode:
    key: str
    x: float
    y: float
    papers: float
    alpha: float
    pool: bool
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
    nodes: list[FrameNode]
    edges: list[FrameEdge]
    bounds: tuple[float, float, float, float]
    """``(xmin, xmax, ymin, ymax)`` of the camera."""


@dataclass(slots=True)
class AnimationReport:
    pool_size: int
    snapshots: list[Snapshot]
    frames: int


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
            attrs["pool"] = attrs.get("mtid") in pool
            if attrs["pool"] or attrs["papers"] >= opts.min_papers:
                keep.append(key)
        out.append(Snapshot(w, g.subgraph(keep).copy()))
    return out


# --- layout ------------------------------------------------------------------


def layout(snapshots: Sequence[Snapshot], opts: AnimationOptions) -> None:
    """Fill ``Snapshot.pos``, each layout seeded with the previous one."""
    rng = random.Random(opts.seed)
    sizes = [s.graph.number_of_nodes() for s in snapshots if s.graph]
    # One spring length for all snapshots, so distances stay comparable.
    k = 1 / max(sum(sizes) / len(sizes), 1) ** 0.5 if sizes else None
    prev: dict[str, Point] = {}
    for snap in snapshots:
        g = snap.graph
        if not g:
            continue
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
            weight="weight",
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
            key, x, y, papers, alpha, bool(src["pool"]), _short_name(src["label"])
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
    return Frame(window.label, list(nodes.values()), edges, bounds)


def frames(snapshots: Sequence[Snapshot], opts: AnimationOptions) -> Iterator[Frame]:
    shown = [s for s in snapshots if s.pos]
    for i, snap in enumerate(shown):
        still = _blend(snap, snap, 0.0)
        for _ in range(opts.hold_frames):
            yield still
        if i + 1 < len(shown):
            for f in range(1, opts.frames_per_step + 1):
                yield _blend(snap, shown[i + 1], _ease(f / opts.frames_per_step))


# --- rendering ---------------------------------------------------------------


def render(frame_list: Sequence[Frame], path: Path, opts: AnimationOptions) -> None:
    """Write the frames as ``.mp4`` (ffmpeg) or ``.gif``."""
    import matplotlib

    matplotlib.use("Agg")
    from matplotlib import pyplot as plt
    from matplotlib.animation import FFMpegWriter, FuncAnimation, PillowWriter
    from matplotlib.collections import LineCollection
    from matplotlib.colors import to_rgba

    fig, ax = plt.subplots(figsize=(opts.width, opts.height), dpi=opts.dpi)
    fig.subplots_adjust(0, 0, 1, 1)
    max_papers = max((n.papers for f in frame_list for n in f.nodes), default=1.0)

    def size(papers: float) -> float:
        return 8 + 400 * (papers / max_papers) ** 0.75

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
                        to_rgba(POOL_COLOR if e.pool else EDGE_COLOR, 0.35 * e.alpha)
                        for e in f.edges
                    ],
                    linewidths=[0.3 + 0.6 * min(e.weight, 6) for e in f.edges],
                    zorder=1,
                )
            )
        # Secondary people below, the main pool on top.
        for pool, color, z in ((False, SECONDARY_COLOR, 2), (True, POOL_COLOR, 3)):
            group = [n for n in f.nodes if n.pool is pool]
            if group:
                ax.scatter(
                    [n.x for n in group],
                    [n.y for n in group],
                    s=[size(n.papers) for n in group],
                    c=[to_rgba(color, 0.9 * n.alpha) for n in group],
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
                color=to_rgba("#222222", n.alpha),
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
            color="#222222",
        )

    anim = FuncAnimation(fig, draw, frames=len(frame_list))
    path.parent.mkdir(parents=True, exist_ok=True)
    writer = (
        PillowWriter(fps=opts.fps)
        if path.suffix.lower() == ".gif"
        else FFMpegWriter(fps=opts.fps, bitrate=4000)
    )
    anim.save(str(path), writer=writer)
    plt.close(fig)


def animate(session: Session, opts: AnimationOptions, path: Path) -> AnimationReport:
    """Build, lay out and render the animation."""
    snapshots = build_snapshots(session, opts)
    layout(snapshots, opts)
    frame_list = list(frames(snapshots, opts))
    pool = {n for s in snapshots for n, d in s.graph.nodes(data=True) if d["pool"]}
    if frame_list:
        render(frame_list, path, opts)
    return AnimationReport(len(pool), snapshots, len(frame_list))
