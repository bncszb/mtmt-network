"""Offline tests: parsing, upserting, resuming, affiliations and graphs."""

from __future__ import annotations

import threading
from collections.abc import Sequence
from pathlib import Path

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from mtmt_network.data.affiliations import count_missing
from mtmt_network.data.db import make_session_factory
from mtmt_network.data.institutes import find_institutes, institute_tree, unit_anchors
from mtmt_network.data.models import (
    Author,
    Authorship,
    AuthorshipAffiliation,
    Institute,
    Publication,
    SyncState,
)
from mtmt_network.data.upsert import JSON
from mtmt_network.graph import GraphOptions, build_coauthor_graph, build_graph
from mtmt_network.scraper.affiliations import backfill_affiliations
from mtmt_network.scraper.api import Page
from mtmt_network.scraper.download import download, store_publications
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
        self._lock = threading.Lock()
        self.fail_after = fail_after

    def publications_page(
        self,
        *,
        institute_id: int,
        year: int,
        after_mtid: int,
        core_only: bool = True,
        size: int = 100,
    ) -> Page[PublicationRecord]:
        self.pub_calls += 1
        if self.fail_after is not None and self.pub_calls > self.fail_after:
            raise ConnectionError("boom")
        rest = [
            r for r in self.records if r.published_year == year and r.mtid > after_mtid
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
    assert (row["doi"], row["pubmed_id"], row["issn"]) == ("10.1/x", "42", "1")
    assert (row["subtype"], row["languages"], row["keywords"]) == (
        "Article",
        ["English"],
        ["pH"],
    )
    assert row["best_quartile"] == "Q1"
    assert "template" not in row["raw"]
    first, org = parsed.authorships
    assert first["author_id"] == 5 and first["is_first"] and first["is_corresponding"]
    assert org["kind"] == "org" and org["author_id"] is None
    assert [a["mtid"] for a in parsed.authors] == [5]


def test_upsert_is_idempotent(session: Session) -> None:
    recs = [_pub(1, 2020, [10, 11]), _pub(2, 2020, [11, None])]
    store_publications(session, recs, institute_id=252)
    store_publications(session, recs, institute_id=252)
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
            session, flaky, institute_id=252, year_from=2021, year_to=2021, page_size=3
        )
    state = session.get(SyncState, (252, 2021, True))
    assert state is not None and state.fetched == 6 and not state.done

    ok = FakeClient(recs, units=units)
    n = download(
        session, ok, institute_id=252, year_from=2021, year_to=2021, page_size=3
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
        with_affiliations=False,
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
        refresh=True,
        with_affiliations=False,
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
    store_publications(session, recs, institute_id=252)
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
    download(session, client, institute_id=1, year_from=2020, year_to=2020, workers=4)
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
        include_unregistered=True,
    )
    texts = session.scalars(
        select(Authorship.affiliation_text).where(Authorship.author_id.is_(None))
    ).all()
    assert texts == ["Somewhere, Hungary"] * 3
