"""Offline tests: parsing, upserting, resuming, affiliations and graphs."""

from __future__ import annotations

import threading
from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path

import networkx as nx
import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from mtmt_network.data.affiliations import count_missing
from mtmt_network.data.authors import affiliated_authors, home_groups
from mtmt_network.data.db import make_session_factory
from mtmt_network.data.institutes import find_institutes, institute_tree, unit_anchors
from mtmt_network.data.models import (
    Author,
    Authorship,
    AuthorshipAffiliation,
    AuthorSyncState,
    Institute,
    Publication,
    PublicationAuthorQuery,
    PublicationInstitute,
    SyncState,
)
from mtmt_network.data.upsert import JSON
from mtmt_network.graph import GraphOptions, build_coauthor_graph, build_graph
from mtmt_network.graph.animate import (
    AnimationOptions,
    animate,
    build_snapshots,
    frames,
    layout,
    windows,
)
from mtmt_network.graph.metrics import network_metrics
from mtmt_network.scraper.affiliations import backfill_affiliations
from mtmt_network.scraper.api import Page, PublicationQuery
from mtmt_network.scraper.download import (
    DownloadOptions,
    download,
    download_authors,
    store_publications,
)
from mtmt_network.scraper.institutes import crawl_institute_tree
from mtmt_network.scraper.parse import parse_publication
from mtmt_network.scraper.schemas import (
    AuthorshipRecord,
    InstituteRecord,
    PublicationList,
    PublicationRecord,
)

# University 1 -> faculties 2, 3; faculty 2 -> departments 4, 5.
TREE: dict[int, list[int]] = {1: [2, 3], 2: [4, 5]}
EXTERNAL = 99  # a unit of another university


def _inst(mtid: int) -> InstituteRecord:
    return InstituteRecord.model_validate(
        {
            "mtid": mtid,
            "name": f"Unit {mtid}",
            "label": f"Unit {mtid} [2000-]",
            "childrenCount": len(TREE.get(mtid, [])),
            "type": {"label": "Kar"},
        }
    )


def _authorship(mtid: int, pos: int, author_id: int | None) -> JSON:
    a: JSON = {
        "otype": "PersonAuthorship",
        "mtid": mtid,
        "listPosition": pos,
        "familyName": f"Fam{author_id}",
        "givenName": "X",
        "authorTyped": True,
        "type": {"label": "Szerző"},
    }
    if author_id is not None:
        a["author"] = {"mtid": author_id, "label": f"Author {author_id}"}
    return a


def _pub(mtid: int, year: int, author_ids: list[int | None]) -> PublicationRecord:
    return PublicationRecord.model_validate(
        {
            "mtid": mtid,
            "title": f"Paper {mtid}",
            "publishedYear": year,
            "identifiers": [{"source": {"name": "DOI"}, "idValue": f"10.1/{mtid}"}],
            "authorships": [
                _authorship(mtid * 100 + i, i + 1, a) for i, a in enumerate(author_ids)
            ],
        }
    )


@pytest.fixture
def session(tmp_path: Path) -> Session:
    return make_session_factory(tmp_path / "t.sqlite")()


class FakeClient:
    """In-memory stand-in for ``MtmtClient`` with keyset paging."""

    def __init__(
        self,
        records: list[PublicationRecord],
        *,
        units: dict[int, list[int]] | None = None,
        fail_after: int | None = None,
    ) -> None:
        self.records = sorted(records, key=lambda r: r.mtid)
        self.units = units or {}
        """author mtid -> affiliation unit ids"""
        self.pub_calls = 0
        self.child_calls = 0
        self.authorship_requests: list[list[int]] = []
        self.queries: list[PublicationQuery] = []
        self._lock = threading.Lock()
        self.fail_after = fail_after

    def publications_page(
        self, query: PublicationQuery, *, after_mtid: int, size: int = 100
    ) -> Page[PublicationRecord]:
        self.pub_calls += 1
        self.queries.append(query)
        if self.fail_after is not None and self.pub_calls > self.fail_after:
            raise ConnectionError("boom")
        rest = [
            r
            for r in self.records
            if r.published_year is not None
            and query.year_from <= r.published_year <= query.year_to
            and r.mtid > after_mtid
            and (
                query.author_id is None
                or any(
                    a.author is not None and a.author.mtid == query.author_id
                    for a in r.authorships
                )
            )
            and (query.otype is None or r.otype == query.otype)
        ]
        return Page(rest[:size], len(rest))

    def authorships_by_id(self, mtids: Sequence[int]) -> list[AuthorshipRecord]:
        assert len(mtids) <= 20, "the real endpoint caps at 20"
        with self._lock:
            self.authorship_requests.append(list(mtids))
        wanted = set(mtids)
        return [
            a.model_copy(
                update={
                    "orcid": f"0000-{a.author.mtid}" if a.author else None,
                    "affiliation": "Somewhere, Hungary",
                    "organizations": [
                        _inst(u)
                        for u in self.units.get(a.author.mtid if a.author else -1, [])
                    ],
                }
            )
            for r in self.records
            for a in r.authorships
            if a.mtid in wanted
        ]

    def root_institutes(self) -> list[InstituteRecord]:
        return [_inst(1)]

    def institute(self, mtid: int) -> InstituteRecord:
        return _inst(mtid)

    def institute_children_page(
        self, *, parent_id: int, after_mtid: int
    ) -> Page[InstituteRecord]:
        self.child_calls += 1
        kids = [_inst(c) for c in TREE.get(parent_id, []) if c > after_mtid]
        return Page(kids, len(kids))


def _count(session: Session, model: type) -> int:
    return session.scalar(select(func.count()).select_from(model)) or 0


def test_valid_years_from_label() -> None:
    def years(label: str) -> tuple[int | None, int | None]:
        return InstituteRecord(mtid=1, label=label).valid_years()

    assert years("Semmelweis Egyetem SE [2000-]") == (2000, None)
    assert years("BME [1949-2000]") == (1949, 2000)
    assert years("No years") == (None, None)


def test_parse_api_json() -> None:
    """camelCase API JSON -> models -> rows; unknown fields are ignored."""
    data: JSON = {
        "paging": {"totalElements": 5000, "totalUncutElements": 5512},
        "content": [
            {
                "mtid": 7,
                "otype": "JournalArticle",
                "publishedYear": 2024,
                "subType": {"name": "Szakcikk", "nameEng": "Article"},
                "journal": {"mtid": 3, "label": "J", "pIssn": "1", "eIssn": "2"},
                "identifiers": [
                    {"source": {"name": "PubMed"}, "idValue": "42"},
                    {"source": {"name": "DOI"}, "idValue": "10.1/x"},
                ],
                "languages": [{"label": "Angol", "nameEng": "English"}],
                "keywords": [{"label": "pH"}],
                "ratingsForSort": "Q1",
                "template": "<div>ignored</div>",
                "authorships": [
                    {
                        **_authorship(70, 1, 5),
                        "first": True,
                        "corresponding": True,
                        "share": 0.5,
                    },
                    {
                        "otype": "OrgAuthorship",
                        "mtid": 71,
                        "authorTyped": False,
                        "corresponding": None,  # the API does send nulls
                        "organizations": None,
                    },
                ],
            }
        ],
    }
    resp = PublicationList.model_validate(data)
    assert resp.paging.total == 5512
    parsed = parse_publication(resp.content[0], data["content"][0])
    row = parsed.publication
    assert (row.doi, row.pubmed_id, row.issn) == ("10.1/x", "42", "1")
    assert (row.subtype, row.languages, row.keywords) == (
        "Article",
        ["English"],
        ["pH"],
    )
    assert row.best_quartile == "Q1"
    assert row.raw is not None and "template" not in row.raw
    first, org = parsed.authorships
    assert first.author_id == 5 and first.is_first and first.is_corresponding
    assert org.kind == "org" and org.author_id is None
    assert [a.mtid for a in parsed.authors] == [5]


def test_upsert_is_idempotent(session: Session) -> None:
    recs = [_pub(1, 2020, [10, 11]), _pub(2, 2020, [11, None])]
    store_publications(session, recs)
    store_publications(session, recs)
    session.commit()
    assert _count(session, Publication) == 2
    assert _count(session, Authorship) == 4
    pub = session.get(Publication, 1)
    assert pub is not None and pub.doi == "10.1/1"


def test_download_resumes_after_failure(session: Session) -> None:
    recs = [_pub(i, 2021, [1, 2]) for i in range(1, 8)]
    units = {1: [4], 2: [EXTERNAL]}
    flaky = FakeClient(recs, units=units, fail_after=2)
    with pytest.raises(ConnectionError):
        download(
            session,
            flaky,
            institute_id=252,
            year_from=2021,
            year_to=2021,
            opts=DownloadOptions(page_size=3),
        )
    state = session.get(SyncState, (252, 2021, True, ""))
    assert state is not None and state.fetched == 6 and not state.done

    ok = FakeClient(recs, units=units)
    n = download(
        session,
        ok,
        institute_id=252,
        year_from=2021,
        year_to=2021,
        opts=DownloadOptions(page_size=3),
    )
    assert n == 1
    assert ok.pub_calls == 1
    assert _count(session, Publication) == 7
    # Affiliations were stored for every page, including the interrupted run.
    assert count_missing(session) == 0
    assert _count(session, AuthorshipAffiliation) == 14
    author = session.get(Author, 1)
    assert author is not None and author.orcid == "0000-1"


def test_backfill_affiliations(session: Session) -> None:
    recs = [_pub(i, 2021, [1, 2]) for i in range(1, 5)]
    client = FakeClient(recs, units={1: [4]})
    download(
        session,
        client,
        institute_id=1,
        year_from=2021,
        year_to=2021,
        opts=DownloadOptions(with_affiliations=False),
    )
    assert count_missing(session) == 4
    assert backfill_affiliations(session, client, batch=3) == 4
    assert count_missing(session) == 0
    assert _count(session, AuthorshipAffiliation) == 4
    # Re-downloading replaces authorships, so affiliations must be refetched.
    download(
        session,
        client,
        institute_id=1,
        year_from=2021,
        year_to=2021,
        opts=DownloadOptions(refresh=True, with_affiliations=False),
    )
    assert count_missing(session) == 4


def test_crawl_is_restartable_and_tree(session: Session) -> None:
    client = FakeClient([])
    assert crawl_institute_tree(session, client, 1) == 2  # units 1 and 2
    assert client.child_calls == 2
    assert crawl_institute_tree(session, client, 1) == 0  # nothing left
    assert client.child_calls == 2
    assert [(d, i.mtid) for d, i in institute_tree(session, 1)] == [
        (0, 1),
        (1, 2),
        (2, 4),
        (2, 5),
        (1, 3),
    ]
    assert unit_anchors(session, 1, None) == {1: 1, 2: 2, 3: 3, 4: 4, 5: 5}
    assert unit_anchors(session, 1, 1) == {1: 1, 2: 2, 3: 3, 4: 2, 5: 2}
    child = session.get(Institute, 4)
    assert child is not None and child.kind == "Kar"
    assert [i.mtid for i in find_institutes(session, "unit 5")] == [5]


def test_coauthor_graph(session: Session) -> None:
    recs = [
        _pub(1, 2020, [10, 11, 12]),
        _pub(2, 2021, [10, 11]),
        _pub(3, 2022, [10, None]),
        _pub(4, 2022, [20, 21, 22, 23]),
    ]
    store_publications(session, recs)
    session.commit()

    g = build_coauthor_graph(session, GraphOptions(max_authors=3))
    assert set(g.nodes) == {"a:10", "a:11", "a:12"}  # paper 4 too large
    e = g.edges["a:10", "a:11"]
    assert e["weight"] == 2
    assert e["newman_weight"] == pytest.approx(0.5 + 1.0)
    assert (e["first_year"], e["last_year"]) == (2020, 2021)
    assert g.nodes["a:10"]["papers"] == 3

    g2 = build_coauthor_graph(
        session, GraphOptions(year_from=2022, include_unregistered=True)
    )
    assert g2.has_edge("a:10", "name:famnone, x")
    assert g2.number_of_nodes() == 6


def test_affiliation_scoped_graphs(session: Session) -> None:
    # Authors 1, 2 in dept 4; 3 in dept 5; 4 in faculty 3; 9 is external.
    units = {1: [4], 2: [4], 3: [5], 4: [3], 9: [EXTERNAL]}
    recs = [
        _pub(1, 2020, [1, 2, 9]),
        _pub(2, 2020, [1, 3]),
        _pub(3, 2020, [3, 4, 9]),
    ]
    client = FakeClient(recs, units=units)
    crawl_institute_tree(session, client, 1)
    download(session, client, institute_id=1, year_from=2020, year_to=2020)

    # Only university-affiliated authors: the external co-author 9 disappears,
    # but the Newman weight still uses the full team size (3).
    g = build_coauthor_graph(session, GraphOptions(affiliated_with=1))
    assert set(g.nodes) == {"a:1", "a:2", "a:3", "a:4"}
    assert g.edges["a:1", "a:2"]["newman_weight"] == pytest.approx(0.5)
    assert g.nodes["a:1"]["unit"] == 4
    assert g.nodes["a:1"]["unit_label"] == "Unit 4 [2000-]"

    # Department network.
    rep = build_graph(session, GraphOptions(affiliated_with=1, level="institute"))
    assert set(rep.graph.nodes) == {"i:4", "i:5", "i:3"}
    assert rep.graph.edges["i:4", "i:5"]["weight"] == 1
    assert rep.graph.nodes["i:4"]["papers"] == 2

    # Rolled up to faculties: departments 4 and 5 merge into faculty 2.
    rep = build_graph(
        session, GraphOptions(affiliated_with=1, level="institute", unit_depth=1)
    )
    assert set(rep.graph.nodes) == {"i:2", "i:3"}
    assert rep.graph.edges["i:2", "i:3"]["weight"] == 1
    assert rep.graph.nodes["i:2"]["papers"] == 3


def test_parallel_affiliation_fetch(session: Session) -> None:
    """45 registered authorships in one page: fetched by id, at most 20 per
    request, in parallel, and the same result as sequential fetching."""
    recs = [_pub(i, 2020, [1, 2, 3, None]) for i in range(1, 16)]
    units = {1: [4], 2: [4], 3: [5]}
    client = FakeClient(recs, units=units)
    download(
        session,
        client,
        institute_id=1,
        year_from=2020,
        year_to=2020,
        opts=DownloadOptions(workers=4),
    )
    assert _count(session, AuthorshipAffiliation) == 45
    assert len(client.authorship_requests) == 3  # 20 + 20 + 5
    # Unregistered authorships (author None) are skipped by default.
    requested = {m for req in client.authorship_requests for m in req}
    assert len(requested) == 45
    unregistered = session.scalars(
        select(Authorship.mtid).where(Authorship.author_id.is_(None))
    ).all()
    assert requested.isdisjoint(unregistered)


def test_unregistered_affiliations_opt_in(session: Session) -> None:
    recs = [_pub(i, 2020, [1, None]) for i in range(1, 4)]
    client = FakeClient(recs)
    download(
        session,
        client,
        institute_id=1,
        year_from=2020,
        year_to=2020,
        opts=DownloadOptions(include_unregistered=True),
    )
    texts = session.scalars(
        select(Authorship.affiliation_text).where(Authorship.author_id.is_(None))
    ).all()
    assert texts == ["Somewhere, Hungary"] * 3


def test_publication_query_params() -> None:
    q = PublicationQuery(
        year_from=2011, year_to=2020, author_id=7, otype="JournalArticle"
    )
    conds = [v for k, v in q.params() if k == "cond"]
    assert conds == [
        "published;eq;true",
        "authors;eq;7",
        "publishedYear;ge;2011",
        "publishedYear;le;2020",
        "otype;eq;JournalArticle",
        "core;eq;true",
    ]
    single = PublicationQuery(year_from=2015, year_to=2015, institute_id=3)
    assert "publishedYear;eq;2015" in [v for _, v in single.params()]


def _modified(rec: PublicationRecord, stamp: str) -> PublicationRecord:
    return rec.model_copy(update={"last_modified": stamp})


def test_unchanged_publications_are_not_stored_again(session: Session) -> None:
    recs = [_modified(_pub(i, 2020, [1, 2]), "t1") for i in range(1, 4)]
    client = FakeClient(recs, units={1: [4]})
    download(session, client, institute_id=1, year_from=2020, year_to=2020)
    first = len(client.authorship_requests)
    # Same papers via another institute: linked, but affiliations not refetched.
    download(session, client, institute_id=2, year_from=2020, year_to=2020)
    assert len(client.authorship_requests) == first
    assert _count(session, PublicationInstitute) == 6
    # Changed upstream: stored and affiliations fetched again.
    client.records[0] = _modified(client.records[0], "t2")
    download(session, client, institute_id=3, year_from=2020, year_to=2020)
    assert len(client.authorship_requests) == first + 1
    assert count_missing(session) == 0


def test_affiliated_authors(session: Session) -> None:
    client = FakeClient([])
    crawl_institute_tree(session, client, 1)  # 1 -> 2, 3; 2 -> 4, 5
    recs = [
        _pub(1, 2012, [10, 11, 12]),
        _pub(2, 2013, [10, 11]),
        _pub(3, 2019, [10, 12]),  # outside the window
    ]
    # 10 and 11 are in unit 4 (under 2), 12 is external.
    client = FakeClient(recs, units={10: [4], 11: [5], 12: [EXTERNAL]})
    download(session, client, institute_id=1, year_from=2012, year_to=2019)
    picked = affiliated_authors(session, [2], 2011, 2015, min_papers=2)
    assert [(a.author_id, a.papers) for a in picked] == [(10, 2), (11, 2)]
    assert affiliated_authors(session, [3], 2011, 2015) == []
    assert [a.author_id for a in affiliated_authors(session, [4], 2011, 2020)] == [10]


def test_download_authors_resumes(session: Session) -> None:
    recs = [
        _pub(1, 2012, [10, 20]),
        _pub(2, 2013, [10]),
        _pub(3, 2014, [20]),
        _pub(4, 2014, [20, 30]),
        _pub(5, 2030, [10]),  # outside the window
    ]
    flaky = FakeClient(recs, units={10: [4]}, fail_after=2)
    opts = DownloadOptions(page_size=1)
    with pytest.raises(ConnectionError):
        download_authors(
            session, flaky, [10, 20], year_from=2011, year_to=2020, opts=opts
        )
    # Author 10 finished (2 pages); the request for author 20 failed.
    done = session.get(AuthorSyncState, (10, 2011, 2020, True, ""))
    assert done is not None and done.fetched == 2 and done.done
    partial = session.get(AuthorSyncState, (20, 2011, 2020, True, ""))
    assert partial is not None and partial.fetched == 0 and not partial.done

    ok = FakeClient(recs, units={10: [4]})
    n = download_authors(session, ok, [10, 20], year_from=2011, year_to=2020, opts=opts)
    assert n == 3  # author 10: one check, nothing new; author 20: 1, 3, 4
    assert ok.pub_calls == 1 + 3
    assert all(q.author_id in (10, 20) for q in ok.queries)
    assert {
        (p, a)
        for p, a in session.execute(
            select(
                PublicationAuthorQuery.publication_id, PublicationAuthorQuery.author_id
            )
        )
    } == {(1, 10), (2, 10), (1, 20), (3, 20), (4, 20)}
    assert session.get(Publication, 5) is None
    assert count_missing(session) == 0


def _animation_db(session: Session) -> AnimationOptions:
    crawl_institute_tree(session, FakeClient([]), 1)  # 1 -> 2, 3; 2 -> 4, 5
    recs = [
        _pub(1, 2011, [10, 11, 90]),
        _pub(2, 2012, [10, 11, 90]),
        _pub(3, 2012, [10, 91]),  # 91: only one paper in any window
        _pub(4, 2013, [11, 12]),
        _pub(5, 2014, [12, 11, 92]),
        _pub(6, 2014, [12, 92]),
    ]
    # 10, 11, 12 are in unit 4; 90-92 are external co-authors.
    units = {10: [4], 11: [4], 12: [4], 90: [EXTERNAL], 91: [EXTERNAL]}
    download(
        session,
        FakeClient(recs, units=units),
        institute_id=1,
        year_from=2011,
        year_to=2014,
    )
    return AnimationOptions(
        units=(2,),
        year_from=2011,
        year_to=2014,
        window_years=2,
        frames_per_step=4,
        hold_frames=2,
        label_min_papers=2,
        width=3,
        height=3,
        dpi=40,
    )


def test_animation_windows() -> None:
    opts = AnimationOptions(units=(1,), year_from=2011, year_to=2020, window_years=3)
    ws = windows(opts)
    assert (ws[0].label, ws[-1].label, len(ws)) == ("2011–2013", "2018–2020", 8)
    two = windows(replace(opts, step_years=2))
    assert [w.year_from for w in two] == [2011, 2013, 2015, 2017]
    one = windows(replace(opts, window_years=1, year_to=2011))
    assert [w.label for w in one] == ["2011"]


def test_animation_snapshots_and_frames(session: Session) -> None:
    opts = _animation_db(session)
    snaps = build_snapshots(session, opts)
    assert [s.window.label for s in snaps] == ["2011–2012", "2012–2013", "2013–2014"]
    first = snaps[0].graph
    # 10 and 11 are the pool (>= 2 papers under unit 2); 90 is a co-author
    # with 2 papers; 91 has only 1 paper in the window, so is hidden.
    assert {n: d["pool"] for n, d in first.nodes(data=True)} == {
        "a:10": True,
        "a:11": True,
        "a:90": False,
    }
    layout(snaps, opts)
    assert all(set(s.pos) == set(s.graph) for s in snaps)
    # People in two consecutive windows stay where they were on average.
    shared = set(snaps[0].pos) & set(snaps[1].pos)
    for axis in (0, 1):
        before = sum(snaps[0].pos[n][axis] for n in shared) / len(shared)
        after = sum(snaps[1].pos[n][axis] for n in shared) / len(shared)
        assert after == pytest.approx(before)

    fs = list(frames(snaps, opts))
    assert len(fs) == 3 * opts.hold_frames + 2 * opts.frames_per_step
    # 90 leaves after the first window: fully visible, then fades out.
    mid = fs[opts.hold_frames + opts.frames_per_step // 2 - 1]
    alpha = {n.key: n.alpha for n in mid.nodes}
    assert 0 < alpha["a:90"] < 1 and alpha["a:10"] == 1
    assert all(n.name.startswith("Author") for n in mid.nodes)


def test_animation_renders_gif(session: Session, tmp_path: Path) -> None:
    opts = _animation_db(session)
    out = tmp_path / "net.gif"
    report = animate(session, replace(opts, groups=(("A", (4,)), ("B", (5,)))), out)
    assert report.frames > 0 and out.stat().st_size > 0
    assert report.metrics_path is not None
    rows = report.metrics_path.read_text().splitlines()
    assert rows[0].startswith("window,year_from,year_to,nodes,")
    assert len(rows) == 1 + len(report.snapshots)


def test_network_metrics() -> None:
    g = nx.Graph()
    # Two triangles joined by one bridge c - d.
    for u, v in [("a", "b"), ("b", "c"), ("a", "c"), ("d", "e"), ("e", "f")]:
        g.add_edge(u, v, weight=1)
    g.add_edge("d", "f", weight=1)
    g.add_edge("c", "d", weight=1)
    g.add_node("z")  # isolated
    for n in g:
        g.nodes[n]["label"] = n.upper()
    groups = {"a": "X", "b": "X", "c": "X", "d": "Y", "e": "Y", "f": "Y"}
    m = network_metrics(g, groups)
    assert (m.nodes, m.components) == (7, 2)
    assert m.largest_share == pytest.approx(6 / 7)
    assert m.communities == 3  # two triangles + the isolated node
    assert m.modularity > 0.3
    assert m.top_broker in ("C", "D")
    assert m.cross_group_share == pytest.approx(1 / 7)
    assert m.group_modularity == pytest.approx(m.modularity, abs=0.01)
    assert network_metrics(nx.Graph()).nodes == 0


def test_home_groups(session: Session) -> None:
    _animation_db(session)
    # Authors 10, 11, 12 are all affiliated with unit 4 in the fake data.
    homes = home_groups(session, {"A": [4], "B": [5]}, 2011, 2014)
    assert homes == {10: "A", 11: "A", 12: "A"}
    assert home_groups(session, {"B": [5]}, 2011, 2014) == {}


def test_csv_loader(tmp_path: Path) -> None:
    from mtmt_network.graph.load import LoadOptions, coauthor_graph, read_authorships

    csv_path = tmp_path / "a.csv"
    csv_path.write_text(
        "publication_mtid,year,title,subtype,journal,quartile,citations,"
        "author_mtid,name,group\n"
        "1,2020,P1,Article,J,Q1,3,10,A B,PTE\n"
        "1,2020,P1,Article,J,Q1,3,11,C D,SE\n"
        "1,2020,P1,Article,J,Q1,3,,Ext X,\n"
        "2,2021,P2,Article,J,,,10,A Béla,PTE;SE\n"
        "2,2021,P2,Article,J,,,11,C D,SE\n"
        "2,2021,P2,Article,J,,,12,E F,\n"
        "3,2021,P3,Abstract,J,,,10,A B,PTE\n"
        "3,2021,P3,Abstract,J,,,12,E F,\n",
        encoding="utf-8",
    )
    rows = read_authorships(csv_path)
    assert rows[3].groups == ("PTE", "SE")
    g = coauthor_graph(rows)  # articles only, registered only
    assert set(g) == {"10", "11", "12"}
    e = g.edges["10", "11"]
    assert (e["weight"], e["first_year"], e["last_year"]) == (2, 2020, 2021)
    # paper 1 has 3 authors (the unregistered one counts): 1/2 + 1/2
    assert e["newman_weight"] == pytest.approx(1.0)
    assert g.nodes["10"]["papers"] == 2 and g.nodes["10"]["group"] == "PTE"
    assert g.nodes["10"]["label"] == "A B"
    assert set(coauthor_graph(rows, LoadOptions(groups_only=True))) == {"10", "11"}
    assert g.has_edge("10", "12") and g.edges["10", "12"]["weight"] == 1
    assert (
        coauthor_graph(rows, LoadOptions(subtypes=None)).edges["10", "12"]["weight"]
        == 2
    )


def _summary_rows(h_all: int, h_indep: int) -> list[object]:
    rows: list[object] = [[0, "", 0, "", 0, ""] for _ in range(46)]
    rows[0] = None
    rows[1] = [90, "1,2", 1118, "3", 1403, "4"]
    rows[23] = [145, "", 1160, "", 1507, ""]
    rows[25] = [0, "", h_indep, "", h_all, ""]
    rows[45] = [163, "", 1258, "", 1613, ""]
    return rows


class FakeSummaries:
    def __init__(self) -> None:
        self.calls: list[int] = []

    def author_summary(self, author_id: int) -> list[object]:
        self.calls.append(author_id)
        if author_id == 3:
            return []  # too short: skipped, not fatal
        return _summary_rows(22, 18)


def test_author_summaries(tmp_path: Path) -> None:
    from mtmt_network.data.models import AuthorSummary
    from mtmt_network.scraper.summaries import fetch_summaries, parse_summary

    row = parse_summary(7, _summary_rows(22, 18))
    assert (row.h_index, row.h_index_independent) == (22, 18)
    assert (row.articles, row.article_citations_independent) == (90, 1118)
    assert (row.publications, row.citations, row.citations_independent) == (
        163,
        1613,
        1258,
    )
    assert row.scientific_publications == 145

    sessions = make_session_factory(tmp_path / "s.sqlite")
    client = FakeSummaries()
    with sessions() as session:
        assert fetch_summaries(session, client, [1, 2, 3, 1]) == 2
        assert fetch_summaries(session, client, [1, 2, 3]) == 0  # 3 retried only
        assert client.calls == [1, 2, 3, 3]
        stored = session.get(AuthorSummary, 1)
        assert stored is not None and stored.h_index_independent == 18


def test_export_author_summaries(session: Session, tmp_path: Path) -> None:
    import csv

    from mtmt_network.data.export import export_author_summaries
    from mtmt_network.scraper.summaries import fetch_summaries

    _animation_db(session)  # authors 10, 11, 12 listed unit 4
    fetch_summaries(session, FakeSummaries(), [10, 11])
    out = tmp_path / "authors.csv"
    report = export_author_summaries(session, [("A", [4])], 2011, 2014, out)
    assert (report.authors, report.with_summary) == (3, 2)
    rows = {r["author_mtid"]: r for r in csv.DictReader(out.open(encoding="utf-8"))}
    assert rows["10"]["faculty"] == "A" and rows["10"]["h_index"] == "22"
    assert rows["10"]["name"]
    assert rows["12"]["h_index"] == ""  # not fetched
