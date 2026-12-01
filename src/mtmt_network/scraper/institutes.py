"""Fetching the institute list and crawling the institute hierarchy."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Protocol

from sqlalchemy.orm import Session

from mtmt_network.data.institutes import (
    pending_crawl,
    replace_children,
    reset_crawl,
    upsert_institutes,
)
from mtmt_network.data.models import Institute
from mtmt_network.scraper.api import Page
from mtmt_network.scraper.parse import institute_full_row, institute_snippet_row
from mtmt_network.scraper.schemas import InstituteRecord


class InstituteSource(Protocol):
    def root_institutes(self) -> list[InstituteRecord]: ...

    def institute(self, mtid: int) -> InstituteRecord: ...

    def institute_children_page(
        self, *, parent_id: int, after_mtid: int
    ) -> Page[InstituteRecord]: ...


def update_institutes(session: Session, client: InstituteSource) -> int:
    """Upsert the top-level institutes."""
    rows = [
        {**institute_snippet_row(i), "is_root": True} for i in client.root_institutes()
    ]
    upsert_institutes(session, rows)
    session.commit()
    return len(rows)


@dataclass(frozen=True, slots=True)
class CrawlProgress:
    institute_id: int
    label: str
    children: int
    done_units: int
    pending_units: int


def crawl_institute_tree(
    session: Session,
    client: InstituteSource,
    root_id: int,
    *,
    refresh: bool = False,
    on_progress: Callable[[CrawlProgress], Any] | None = None,
) -> int:
    """Store all descendants of ``root_id`` and the containment links.

    Restartable: a unit is marked ``children_fetched_at`` in the same
    transaction that stores its children, so re-running skips finished units.
    Returns the number of units whose children were fetched in this run.
    """
    if session.get(Institute, root_id) is None:
        upsert_institutes(session, [institute_full_row(client.institute(root_id))])
        session.commit()
    if refresh:
        reset_crawl(session, root_id)
        session.commit()

    fetched = 0
    while True:
        pending = pending_crawl(session, root_id)
        if not pending:
            return fetched
        for i, inst in enumerate(pending):
            items: list[InstituteRecord] = []
            after = 0
            while True:
                page = client.institute_children_page(
                    parent_id=inst.mtid, after_mtid=after
                )
                items.extend(page.items)
                if page.last:
                    break
                after = max(c.mtid for c in page.items)
            rows = {c.mtid: institute_full_row(c) for c in items}
            replace_children(session, inst, list(rows.values()))
            session.commit()
            fetched += 1
            if on_progress:
                on_progress(
                    CrawlProgress(
                        inst.mtid, inst.label, len(rows), fetched, len(pending) - i - 1
                    )
                )
