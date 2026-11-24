"""Offline tests: parsing, upserting, resuming and graph building."""

from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from mtmt_scraper.api import JSON, Page
from mtmt_scraper.db import make_session_factory
from mtmt_scraper.download import download, store_publications
from mtmt_scraper.graph import GraphOptions, build_coauthor_graph
from mtmt_scraper.institutes import _years_from_label
from mtmt_scraper.models import Authorship, Publication, SyncState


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


def _pub(mtid: int, year: int, author_ids: list[int | None]) -> JSON:
    return {
        "mtid": mtid,
        "title": f"Paper {mtid}",
        "publishedYear": year,
        "identifiers": [{"source": {"name": "DOI"}, "idValue": f"10.1/{mtid}"}],
        "authorships": [
            _authorship(mtid * 100 + i, i + 1, a) for i, a in enumerate(author_ids)
        ],
    }


@pytest.fixture
def session(tmp_path: Path) -> Session:
    return make_session_factory(tmp_path / "t.sqlite")()


class FakeClient:
    """Serves fixed records with keyset paging, optionally failing once."""

    def __init__(self, records: list[JSON], fail_after: int | None = None) -> None:
        self.records = sorted(records, key=lambda r: r["mtid"])
        self.calls = 0
        self.fail_after = fail_after

    def publications_page(
        self,
        *,
        institute_id: int,
        year: int,
        after_mtid: int,
        core_only: bool = True,
        size: int = 100,
    ) -> Page:
        self.calls += 1
        if self.fail_after is not None and self.calls > self.fail_after:
            raise ConnectionError("boom")
        rest = [
            r
            for r in self.records
            if r["publishedYear"] == year and r["mtid"] > after_mtid
        ]
        return Page(content=rest[:size], total=len(rest))


def test_years_from_label() -> None:
    assert _years_from_label("Semmelweis Egyetem SE [2000-]") == (2000, None)
    assert _years_from_label("BME [1949-2000]") == (1949, 2000)
    assert _years_from_label("No years") == (None, None)


def test_upsert_is_idempotent(session: Session) -> None:
    recs = [_pub(1, 2020, [10, 11]), _pub(2, 2020, [11, None])]
    store_publications(session, recs, institute_id=252)
    store_publications(session, recs, institute_id=252)
    session.commit()
    assert session.scalar(select(func.count()).select_from(Publication)) == 2
    assert session.scalar(select(func.count()).select_from(Authorship)) == 4
    pub = session.get(Publication, 1)
    assert pub is not None and pub.doi == "10.1/1"


def test_download_resumes_after_failure(session: Session) -> None:
    recs = [_pub(i, 2021, [1, 2]) for i in range(1, 8)]
    flaky = FakeClient(recs, fail_after=2)
    with pytest.raises(ConnectionError):
        download(
            session,
            flaky,
            institute_id=252,
            year_from=2021,
            year_to=2021,
            page_size=3,
        )
    state = session.get(SyncState, (252, 2021, True))
    assert state is not None and state.fetched == 6 and not state.done

    ok = FakeClient(recs)
    n = download(
        session,
        ok,
        institute_id=252,
        year_from=2021,
        year_to=2021,
        page_size=3,
    )
    assert n == 1
    assert ok.calls == 1
    assert session.scalar(select(func.count()).select_from(Publication)) == 7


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
