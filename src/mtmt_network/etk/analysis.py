"""Data preparation and analyses of the four faculties of health sciences.

The same steps as ``notebooks/etk_network.ipynb`` (filtering, home faculty,
co-authorship network, faculty metrics), plus the analyses of the research
plan: degree distribution fit, overlapping communities (CPM), tie strength and
neighbourhood overlap (Granovetter), broker removal, and research quality.

Everything works on the two CSVs written by ``scripts/etk_compare.sh``:
``out/etk_authorships.csv`` (one row per author per paper) and
``out/etk_authors.csv`` (career totals from the MTMT summary tables).
"""

from __future__ import annotations

import math
import random
from collections import Counter
from dataclasses import dataclass, field
from itertools import combinations
from pathlib import Path

import networkx as nx
import numpy as np
import pandas as pd
from scipy import stats

FACULTIES = ["PTE", "SE", "SZTE", "DE"]
MAX_AUTHORS = 50
"""Papers with more authors are left out: they would link everyone."""
YEAR_FROM, YEAR_TO = 2011, 2025
WINDOW = 3
"""Length of the moving window in years."""
CPM_K = 4
"""Clique size of the clique percolation communities."""


# --- Data ---------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class FunnelStep:
    label: str
    papers: int
    people: int


@dataclass
class Data:
    rows: pd.DataFrame
    """All rows of the period: one per author per paper."""
    articles: pd.DataFrame
    """Rows of the kept articles, with a bool column per faculty."""
    per_paper: pd.DataFrame
    """One row per kept article: year, journal, quartile, citations, a bool
    column per faculty (any author listed it), ``faculties``, ``shared``."""
    people: pd.DataFrame
    """Registered authors of the kept articles: name, papers, articles per
    faculty listed, ``faculty`` (home faculty, ``""`` for external), ``listed``
    (number of faculties listed), career totals from the summary tables."""
    funnel: list[FunnelStep] = field(default_factory=list)


def _lists(group: str, faculty: str) -> bool:
    return faculty in group.split(";")


def load(authorships: Path | str, authors: Path | str) -> Data:
    """Read the two CSVs (paths or URLs) and prepare the data."""
    df = pd.read_csv(authorships, dtype={"author_mtid": "Int64"})
    df["group"] = df["group"].fillna("")
    df = df[df["year"].between(YEAR_FROM, YEAR_TO)]

    def people_of(rows: pd.DataFrame) -> int:
        return rows["author_mtid"].nunique()

    def members_of(rows: pd.DataFrame) -> int:
        return rows.loc[rows["group"] != "", "author_mtid"].nunique()

    funnel = [
        FunnelStep(
            "Folyóiratcikk az MTMT-ben", df["publication_mtid"].nunique(), people_of(df)
        )
    ]
    articles = df[df["subtype"] == "Article"]
    funnel.append(
        FunnelStep(
            "Csak tudományos cikk (absztrakt nélkül)",
            articles["publication_mtid"].nunique(),
            people_of(articles),
        )
    )
    counts = articles.groupby("publication_mtid")["name"].count()
    articles = articles[
        articles["publication_mtid"].isin(counts[counts <= MAX_AUTHORS].index)
    ].copy()
    funnel.append(
        FunnelStep(
            f"Legfeljebb {MAX_AUTHORS} szerző"
            + (" (nem szűr ki semmit)" if counts.max() <= MAX_AUTHORS else ""),
            articles["publication_mtid"].nunique(),
            people_of(articles),
        )
    )
    funnel.append(
        FunnelStep(
            "Kari oktató-kutatók (MTMT-azonosítóval)",
            articles.loc[articles["group"] != "", "publication_mtid"].nunique(),
            members_of(articles),
        )
    )

    for f in FACULTIES:
        articles[f] = [_lists(g, f) for g in articles["group"]]
    n_authors = articles.groupby("publication_mtid")["name"].count()

    per_paper = articles.groupby("publication_mtid").agg(
        year=("year", "first"),
        journal=("journal", "first"),
        quartile=("quartile", "first"),
        citations=("citations", "first"),
        independent_citations=("independent_citations", "first"),
        **{f: (f, "any") for f in FACULTIES},
    )
    per_paper["authors"] = n_authors
    per_paper["faculties"] = per_paper[FACULTIES].sum(axis=1)
    per_paper["shared"] = per_paper["faculties"] >= 2

    known = articles.dropna(subset=["author_mtid"])
    people = known.groupby("author_mtid").agg(
        name=("name", lambda names: names.mode()[0]),
        papers=("publication_mtid", "nunique"),
        **{f: (f, "sum") for f in FACULTIES},
    )
    people["faculty"] = [
        max(FACULTIES, key=lambda f, r=r: (r[f], -FACULTIES.index(f)))
        if r[FACULTIES].sum() > 0
        else ""
        for _, r in people.iterrows()
    ]
    people["listed"] = (people[FACULTIES] > 0).sum(axis=1)
    summaries = pd.read_csv(authors).set_index("author_mtid")
    summaries = summaries.drop(columns=["name", "faculty"])
    people = people.join(summaries)
    return Data(df, articles, per_paper, people, funnel)


def members(data: Data) -> pd.DataFrame:
    return data.people[data.people["faculty"] != ""]


# --- Networks -----------------------------------------------------------------


def build_network(rows: pd.DataFrame, people: pd.DataFrame) -> nx.Graph:
    """Co-authorship network of the faculty members in ``rows``.

    Edge attributes: ``weight`` (shared articles) and ``newman`` (Newman's
    shared-resource weight, sum of 1 / (authors - 1) over the shared articles,
    counting every author of the article). Node attributes: name, faculty,
    papers (articles in ``rows``).
    """
    team = people[people["faculty"] != ""]
    sizes = rows.groupby("publication_mtid")["name"].count()
    rows = rows[rows["author_mtid"].isin(team.index)]

    g = nx.Graph()
    for pid in rows["author_mtid"].unique():
        person = team.loc[pid]
        g.add_node(int(pid), name=person["name"], faculty=person["faculty"])
    for paper_id, paper_rows in rows.groupby("publication_mtid"):
        authors = sorted(int(a) for a in paper_rows["author_mtid"].unique())
        share = 1 / max(sizes[paper_id] - 1, 1)
        for a, b in combinations(authors, 2):
            if g.has_edge(a, b):
                g[a][b]["weight"] += 1
                g[a][b]["newman"] += share
            else:
                g.add_edge(a, b, weight=1, newman=share)
    for pid, n in rows.groupby("author_mtid")["publication_mtid"].nunique().items():
        g.nodes[int(pid)]["papers"] = n
    return g


def faculty_network(g: nx.Graph, faculty: str) -> nx.Graph:
    return g.subgraph(n for n in g if g.nodes[n]["faculty"] == faculty)


def largest(g: nx.Graph) -> nx.Graph:
    return g.subgraph(max(nx.connected_components(g), key=len))


def louvain(g: nx.Graph) -> list[set[int]]:
    found = nx.community.louvain_communities(g, weight="weight", seed=0)
    return sorted(found, key=len, reverse=True)


def describe(g: nx.Graph) -> dict[str, float]:
    if g.number_of_nodes() == 0:
        raise ValueError("empty network")
    communities = louvain(g)
    return {
        "people": g.number_of_nodes(),
        "links": g.number_of_edges(),
        "density": nx.density(g),
        "avg_degree": 2 * g.number_of_edges() / g.number_of_nodes(),
        "largest_share": len(largest(g)) / g.number_of_nodes(),
        "clustering": nx.average_clustering(g),
        "communities": len(communities),
        "modularity": nx.community.modularity(g, communities, weight="weight"),
    }


def faculty_table(g: nx.Graph) -> pd.DataFrame:
    return pd.DataFrame({f: describe(faculty_network(g, f)) for f in FACULTIES})


def over_time(data: Data) -> pd.DataFrame:
    out = []
    for start in range(YEAR_FROM, YEAR_TO - WINDOW + 2):
        end = start + WINDOW - 1
        w = build_network(
            data.articles[data.articles["year"].between(start, end)], data.people
        )
        for f in FACULTIES:
            row: dict[str, object] = dict(describe(faculty_network(w, f)))
            row |= {"faculty": f, "window": f"{start}–{end}", "middle": start + 1}
            out.append(row)
    return pd.DataFrame(out)


def per_year(data: Data) -> pd.DataFrame:
    return data.per_paper.groupby("year")[[*FACULTIES, "shared"]].sum()


def shared_matrix(data: Data) -> pd.DataFrame:
    m = pd.DataFrame(0, index=FACULTIES, columns=FACULTIES)
    for a in FACULTIES:
        for b in FACULTIES:
            if a != b:
                m.loc[a, b] = int((data.per_paper[a] & data.per_paper[b]).sum())
    return m


def cross_pairs(g: nx.Graph) -> pd.DataFrame:
    rows = [
        {
            "a": g.nodes[a]["name"],
            "fa": g.nodes[a]["faculty"],
            "b": g.nodes[b]["name"],
            "fb": g.nodes[b]["faculty"],
            "weight": g[a][b]["weight"],
        }
        for a, b in g.edges
        if g.nodes[a]["faculty"] != g.nodes[b]["faculty"]
    ]
    return pd.DataFrame(rows).sort_values("weight", ascending=False)


# --- Affiliations ---------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class AffiliationCheck:
    members: int
    multi: int
    """Members who listed two or more faculties (on any articles)."""
    multi_share: float
    home_share_of_multi: float
    """Median share of a multi-faculty member's faculty articles that list
    the home faculty."""
    rows_multi: int
    """Author rows that list two or more faculties on the same article."""
    examples: pd.DataFrame


def affiliation_check(data: Data) -> AffiliationCheck:
    m = members(data)
    multi = m[m["listed"] >= 2]
    home_share = [r[r["faculty"]] / r[FACULTIES].sum() for _, r in multi.iterrows()]
    rows_multi = int(data.articles["group"].str.contains(";").sum())
    examples = multi.sort_values("papers", ascending=False).head(6)
    return AffiliationCheck(
        members=len(m),
        multi=len(multi),
        multi_share=len(multi) / len(m),
        home_share_of_multi=float(np.median(home_share)) if home_share else math.nan,
        rows_multi=rows_multi,
        examples=examples[["name", "faculty", *FACULTIES]],
    )


# --- Degree distribution ------------------------------------------------------


@dataclass(frozen=True, slots=True)
class PowerLawFit:
    gamma: float
    k_min: int
    tail: int
    """Nodes with degree >= k_min."""
    ks: float
    """Kolmogorov–Smirnov distance of the fitted tail."""
    ba_gamma: float
    """The same fit on a Barabási–Albert network of the same size."""
    lognormal_better: bool
    """Log-likelihood ratio test (Clauset et al. 2009): a log-normal fits the
    tail significantly better than the power law."""
    ratio_p: float


def _fit_tail(degrees: np.ndarray, k_min: int) -> tuple[float, float]:
    """Discrete power-law exponent (MLE approximation) and KS distance."""
    tail = degrees[degrees >= k_min]
    gamma = 1 + len(tail) / np.sum(np.log(tail / (k_min - 0.5)))
    ks_values = np.sort(tail)
    empirical = np.arange(1, len(ks_values) + 1) / len(ks_values)
    model = 1 - (ks_values / k_min) ** (1 - gamma)
    return float(gamma), float(np.max(np.abs(empirical - model)))


def fit_power_law(degrees: np.ndarray) -> tuple[float, int, float]:
    """Exponent, k_min and KS distance, k_min chosen by the smallest KS
    distance (Clauset, Shalizi & Newman 2009), at least 30 nodes in the tail."""
    best = (math.nan, 1, math.inf)
    for k_min in sorted(set(degrees)):
        if k_min < 1 or (degrees >= k_min).sum() < 30:
            continue
        gamma, ks = _fit_tail(degrees, int(k_min))
        if ks < best[2]:
            best = (gamma, int(k_min), ks)
    return best


def _lognormal_vs_power(
    tail: np.ndarray, gamma: float, k_min: int
) -> tuple[float, float]:
    """Normalised log-likelihood ratio R (power law minus log-normal, both
    continuous approximations on the tail) and its p-value."""
    x = tail.astype(float)
    xmin = k_min - 0.5
    lp = np.log(gamma - 1) - np.log(xmin) - gamma * np.log(x / xmin)
    mu, sigma = np.mean(np.log(x)), np.std(np.log(x))
    sigma = max(sigma, 1e-9)
    norm_tail = stats.norm.sf((np.log(xmin) - mu) / sigma)
    ll = (
        -np.log(x)
        - np.log(sigma * np.sqrt(2 * np.pi))
        - (np.log(x) - mu) ** 2 / (2 * sigma**2)
        - np.log(norm_tail)
    )
    diff = lp - ll
    r = diff.sum()
    sd = diff.std() * np.sqrt(len(diff))
    p = float(2 * stats.norm.sf(abs(r) / sd)) if sd > 0 else 1.0
    return float(r), p


def degree_fit(g: nx.Graph) -> tuple[PowerLawFit, np.ndarray, np.ndarray]:
    """Fit of the degree distribution of ``g``, plus the degrees of ``g`` and
    of a Barabási–Albert network with the same nodes and about the same
    edges."""
    degrees = np.array([d for _, d in g.degree() if d > 0])
    gamma, k_min, ks = fit_power_law(degrees)
    m = max(1, round(g.number_of_edges() / g.number_of_nodes()))
    ba = nx.barabasi_albert_graph(g.number_of_nodes(), m, seed=0)
    ba_degrees = np.array([d for _, d in ba.degree()])
    ba_gamma, _, _ = fit_power_law(ba_degrees)
    r, p = _lognormal_vs_power(degrees[degrees >= k_min], gamma, k_min)
    fit = PowerLawFit(
        gamma=gamma,
        k_min=k_min,
        tail=int((degrees >= k_min).sum()),
        ks=ks,
        ba_gamma=ba_gamma,
        lognormal_better=r < 0 and p < 0.05,
        ratio_p=p,
    )
    return fit, degrees, ba_degrees


# --- Overlapping communities --------------------------------------------------


@dataclass(frozen=True, slots=True)
class CpmResult:
    k: int
    communities: list[frozenset[int]]
    covered: int
    """People in at least one community."""
    overlapping: int
    """People in two or more communities."""
    mixed: int
    """Communities with members of two or more faculties."""
    sizes: list[int]
    memberships: Counter[int]
    """Person -> number of communities (m_i)."""


def cpm(g: nx.Graph, k: int = CPM_K) -> CpmResult:
    found = sorted(
        (frozenset(c) for c in nx.community.k_clique_communities(g, k)),
        key=len,
        reverse=True,
    )
    memberships: Counter[int] = Counter(n for c in found for n in c)
    mixed = sum(1 for c in found if len({g.nodes[n]["faculty"] for n in c}) > 1)
    return CpmResult(
        k=k,
        communities=found,
        covered=len(memberships),
        overlapping=sum(1 for v in memberships.values() if v >= 2),
        mixed=mixed,
        sizes=[len(c) for c in found],
        memberships=memberships,
    )


# --- Brokers ------------------------------------------------------------------


def brokers(g: nx.Graph, top: int = 10) -> pd.DataFrame:
    betweenness = nx.betweenness_centrality(g)
    rows = []
    for n, b in sorted(betweenness.items(), key=lambda x: -x[1])[:top]:
        neighbours = Counter(g.nodes[m]["faculty"] for m in g[n])
        rows.append(
            {
                "name": g.nodes[n]["name"],
                "faculty": g.nodes[n]["faculty"],
                "betweenness": b,
                "degree": g.degree(n),
                "other_faculty_links": sum(
                    v for f, v in neighbours.items() if f != g.nodes[n]["faculty"]
                ),
            }
        )
    return pd.DataFrame(rows)


def _cross_state(g: nx.Graph) -> tuple[int, int, float]:
    """Links between faculties, connected faculty pairs, largest share."""
    links = sum(1 for a, b in g.edges if g.nodes[a]["faculty"] != g.nodes[b]["faculty"])
    pairs = {
        tuple(sorted((g.nodes[a]["faculty"], g.nodes[b]["faculty"])))
        for a, b in g.edges
        if g.nodes[a]["faculty"] != g.nodes[b]["faculty"]
    }
    big = len(max(nx.connected_components(g), key=len)) if len(g) else 0
    return links, len(pairs), big


def removal(g: nx.Graph, steps: int = 30, random_runs: int = 20) -> pd.DataFrame:
    """Remove people one by one, by betweenness (recomputed after each
    removal) or at random, and track the links between faculties and the
    largest connected share (of the original size)."""
    n0 = g.number_of_nodes()
    links0, _, _ = _cross_state(g)
    out = []

    h = g.copy()
    for step in range(steps + 1):
        links, pairs, big = _cross_state(h)
        out.append(
            {
                "removed": step,
                "strategy": "targeted",
                "cross_links": links / links0,
                "pairs": pairs,
                "largest": big / n0,
            }
        )
        if step < steps:
            b = nx.betweenness_centrality(h)
            h.remove_node(max(b, key=b.get))

    rng = random.Random(0)
    acc: dict[int, list[tuple[float, float, int]]] = {}
    for _ in range(random_runs):
        h = g.copy()
        order = list(h)
        rng.shuffle(order)
        for step in range(steps + 1):
            links, pairs, big = _cross_state(h)
            acc.setdefault(step, []).append((links / links0, big / n0, pairs))
            if step < steps:
                h.remove_node(order[step])
    for step, values in acc.items():
        out.append(
            {
                "removed": step,
                "strategy": "random",
                "cross_links": float(np.mean([v[0] for v in values])),
                "pairs": float(np.mean([v[2] for v in values])),
                "largest": float(np.mean([v[1] for v in values])),
            }
        )
    return pd.DataFrame(out)


# --- Granovetter --------------------------------------------------------------


def tie_table(g: nx.Graph) -> pd.DataFrame:
    """One row per directed tie i -> j.

    * ``w``: shared articles; ``newman``: Newman's weight
    * ``v = w / p_i``: asymmetric tie strength (Fronczak et al. 2021), p_i =
      articles of i in the network
    * ``Q = n_ij / (k_i - 1)``: asymmetric neighbourhood overlap, n_ij =
      common neighbours (only for k_i > 1)
    * ``O = n_ij / ((k_i - 1) + (k_j - 1) - n_ij)``: symmetric overlap
      (Onnela et al. 2007; Pan & Saramäki 2012)
    """
    rows = []
    for i, j, d in g.edges(data=True):
        common = len(set(g[i]) & set(g[j]))
        ki, kj = g.degree(i), g.degree(j)
        denominator = (ki - 1) + (kj - 1) - common
        overlap = common / denominator if denominator > 0 else math.nan
        cross = g.nodes[i]["faculty"] != g.nodes[j]["faculty"]
        for a, b, ka in ((i, j, ki), (j, i, kj)):
            rows.append(
                {
                    "i": a,
                    "j": b,
                    "w": d["weight"],
                    "newman": d["newman"],
                    "v": d["weight"] / g.nodes[a]["papers"],
                    "Q": common / (ka - 1) if ka > 1 else math.nan,
                    "O": overlap,
                    "cross": cross,
                }
            )
    return pd.DataFrame(rows)


def by_value(x: pd.Series, y: pd.Series, cap: int = 10) -> pd.DataFrame:
    """Mean of y per integer value of x, values above ``cap`` pooled."""
    frame = pd.DataFrame({"x": x.clip(upper=cap), "y": y}).dropna()
    return frame.groupby("x").agg(y=("y", "mean"), n=("y", "size")).reset_index()


def binned(x: pd.Series, y: pd.Series, bins: int = 10) -> pd.DataFrame:
    """Mean of y in quantile bins of x (ties kept together)."""
    frame = pd.DataFrame({"x": x, "y": y}).dropna()
    frame["bin"] = pd.qcut(frame["x"].rank(method="first"), bins, labels=False)
    return frame.groupby("bin").agg(x=("x", "mean"), y=("y", "mean"), n=("y", "size"))


@dataclass(frozen=True, slots=True)
class Correlation:
    rho: float
    p: float
    n: int


def spearman(x: pd.Series, y: pd.Series) -> Correlation:
    frame = pd.DataFrame({"x": x, "y": y}).dropna()
    rho, p = stats.spearmanr(frame["x"], frame["y"])
    return Correlation(float(rho), float(p), len(frame))


def partial_spearman(x: pd.Series, y: pd.Series, z: pd.Series) -> Correlation:
    """Spearman correlation of x and y controlling for z (on ranks)."""
    frame = pd.DataFrame({"x": x, "y": y, "z": z}).dropna().rank()
    rx = frame["x"] - np.polyval(np.polyfit(frame["z"], frame["x"], 1), frame["z"])
    ry = frame["y"] - np.polyval(np.polyfit(frame["z"], frame["y"], 1), frame["z"])
    r, p = stats.pearsonr(rx, ry)
    return Correlation(float(r), float(p), len(frame))


def author_ties(g: nx.Graph, ties: pd.DataFrame, data: Data) -> pd.DataFrame:
    """Per author: mean tie strength v, mean overlap Q, share of weak ties
    (v at or below the median of all ties), share of links to other
    faculties, degree, and career totals."""
    weak_cut = ties["v"].median()
    t = ties.assign(weak=ties["v"] <= weak_cut)
    per = t.groupby("i").agg(
        v=("v", "mean"),
        Q=("Q", "mean"),
        weak_share=("weak", "mean"),
        cross_share=("cross", "mean"),
    )
    per["degree"] = [g.degree(i) for i in per.index]
    per["papers"] = [g.nodes[i]["papers"] for i in per.index]
    per["faculty"] = [g.nodes[i]["faculty"] for i in per.index]
    career = data.people[["h_index", "h_index_independent", "citations_independent"]]
    return per.join(career)


# --- Research quality ---------------------------------------------------------

QUARTILES = ["D1", "Q1", "Q2", "Q3", "Q4"]


def quality_table(data: Data, g: nx.Graph) -> pd.DataFrame:
    """Per faculty: articles, quartile shares, citations, independent share,
    h-index of members in the network, and network measures."""
    pp = data.per_paper
    m = members(data)
    out = {}
    for f in FACULTIES:
        papers = pp[pp[f]]
        q = papers["quartile"].fillna("nincs")
        team = m[m["faculty"] == f]
        fg = faculty_network(g, f)
        cross_links = sum(
            1
            for a, b in g.edges
            if (g.nodes[a]["faculty"] == f) != (g.nodes[b]["faculty"] == f)
        )
        own_links = fg.number_of_edges()
        out[f] = {
            "articles": len(papers),
            "q1_share": q.isin(["D1", "Q1"]).mean(),
            "no_quartile_share": (q == "nincs").mean(),
            "citations_median": papers["citations"].median(),
            "citations_mean": papers["citations"].mean(),
            "independent_share": papers["independent_citations"].sum()
            / max(papers["citations"].sum(), 1),
            "h_median": team["h_index"].median(),
            "h_mean": team["h_index"].mean(),
            "h_indep_mean": team["h_index_independent"].mean(),
            "largest_share": len(largest(fg)) / fg.number_of_nodes(),
            "avg_degree": 2 * own_links / fg.number_of_nodes(),
            "cross_link_share": cross_links / max(cross_links + own_links, 1),
        }
    return pd.DataFrame(out)


def quartile_shares(data: Data) -> pd.DataFrame:
    pp = data.per_paper
    rows = {}
    for f in FACULTIES:
        q = pp.loc[pp[f], "quartile"].fillna("nincs")
        rows[f] = q.value_counts(normalize=True)
    return pd.DataFrame(rows).T.reindex(columns=[*QUARTILES, "nincs"]).fillna(0)


def _journal_name(journal: str) -> str:
    """Journal title without the ISSNs at the end."""
    words = str(journal).split()
    while words and any(ch.isdigit() for ch in words[-1]) and "-" in words[-1]:
        words.pop()
    return " ".join(words).title()


@dataclass(frozen=True, slots=True)
class JournalConcentration:
    faculty: str
    journal: str
    share: float
    """Share of the faculty's articles in its most used journal."""
    articles: int
    quartile: str
    cites_in: float
    """Mean citations of the faculty's articles in that journal."""
    cites_out: float
    """... and in all other journals."""
    top3_share: float


def journal_concentration(data: Data) -> list[JournalConcentration]:
    pp = data.per_paper
    out = []
    for f in FACULTIES:
        papers = pp[pp[f]]
        counts = papers["journal"].value_counts()
        top = counts.index[0]
        inside = papers[papers["journal"] == top]
        q = inside["quartile"].mode()
        out.append(
            JournalConcentration(
                faculty=f,
                journal=_journal_name(top),
                share=counts.iloc[0] / len(papers),
                articles=int(counts.iloc[0]),
                quartile=str(q.iloc[0]) if len(q) else "nincs",
                cites_in=float(inside["citations"].mean()),
                cites_out=float(
                    papers.loc[papers["journal"] != top, "citations"].mean()
                ),
                top3_share=float(counts.iloc[:3].sum() / len(papers)),
            )
        )
    return out
