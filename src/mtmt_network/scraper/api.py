"""Thin HTTP client for the public MTMT2 API (https://m2.mtmt.hu/api)."""

from __future__ import annotations

import logging
import time
from collections.abc import Sequence
from dataclasses import dataclass, field
from types import TracebackType
from typing import Self, cast

import httpx

from mtmt_network.config import Settings
from mtmt_network.data.upsert import JSON
from mtmt_network.scraper.schemas import (
    AuthorshipList,
    AuthorshipRecord,
    InstituteList,
    InstituteRecord,
    InstituteResponse,
    PublicationList,
    PublicationRecord,
)

logger = logging.getLogger(__name__)

MAX_PAGE_SIZE = 100
"""The API silently refuses page sizes above 100."""
AUTHORSHIP_BATCH = 20
"""``/authorship`` returns at most 20 records per query, whatever the size."""

type Param = tuple[str, str | int | float | None]

_RETRYABLE = {429, 500, 502, 503, 504}


@dataclass(frozen=True, slots=True)
class Page[T]:
    items: list[T]
    total: int
    """Real number of matches after the cursor (not capped at 5000)."""
    raw: list[JSON] = field(default_factory=list)
    """The unparsed records, when the caller may want to store them."""

    @property
    def last(self) -> bool:
        """No more results after this page.

        Decided from ``total``, never from the page size: endpoints silently
        return fewer items than requested (``/authorship`` at most 20).
        """
        return not self.items or len(self.items) >= self.total


@dataclass(frozen=True, slots=True, kw_only=True)
class PublicationQuery:
    """Filter for ``/api/publication``: published records in a year range,
    optionally of one institute (including predecessor/sub-units, as MTMT
    resolves ``inia``) and/or one author."""

    year_from: int
    year_to: int
    institute_id: int | None = None
    author_id: int | None = None
    otype: str | None = None
    """Publication type, e.g. ``JournalArticle``."""
    core_only: bool = True

    def params(self) -> list[Param]:
        out: list[Param] = [("cond", "published;eq;true")]
        if self.institute_id is not None:
            out.append(("cond", f"institutes;inia;{self.institute_id}"))
        if self.author_id is not None:
            out.append(("cond", f"authors;eq;{self.author_id}"))
        if self.year_from == self.year_to:
            out.append(("cond", f"publishedYear;eq;{self.year_from}"))
        else:
            out.append(("cond", f"publishedYear;ge;{self.year_from}"))
            out.append(("cond", f"publishedYear;le;{self.year_to}"))
        if self.otype is not None:
            out.append(("cond", f"otype;eq;{self.otype}"))
        if self.core_only:
            out.append(("cond", "core;eq;true"))
        return out


def _keyset(after_mtid: int, size: int = MAX_PAGE_SIZE) -> list[Param]:
    """Keyset pagination (``sort=mtid,asc`` + ``mtid > after``) instead of page
    numbers: the API caps any query at 5000 results, but each keyset query
    starts fresh, so the cap never bites."""
    return [
        ("cond", f"mtid;gt;{after_mtid}"),
        ("sort", "mtid,asc"),
        ("page", 1),
        ("size", min(size, MAX_PAGE_SIZE)),
        ("labelLang", "hun"),
    ]


class MtmtClient:
    """Small synchronous client with retry/backoff and polite throttling.

    Thread-safe (one shared ``httpx.Client``), so independent requests can be
    issued from a thread pool.
    """

    def __init__(self, settings: Settings) -> None:
        self._client = httpx.Client(
            base_url=settings.api_base_url,
            timeout=settings.timeout,
            headers={"Accept": "application/json", "User-Agent": "mtmt-scraper"},
        )
        self._max_retries = settings.max_retries
        self._delay = settings.request_delay
        self._summary_url = settings.summary_url

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.close()

    def close(self) -> None:
        self._client.close()

    def get(self, path: str, params: Sequence[Param]) -> JSON:
        return cast(JSON, self._get_json(path, [*params, ("format", "json")]))

    def author_summary(self, author_id: int) -> list[object]:
        """Rows of the author's MTMT summary table (*összefoglaló táblázat*),
        from the backend of the public profile page (``www.mtmt.hu``), not the
        API. One request per author, no login needed."""
        data = self._get_json(self._summary_url, [("author", author_id)])
        if not isinstance(data, list):
            raise TypeError(f"author {author_id}: unexpected summary {data!r:.200}")
        return data

    def _get_json(self, url: str, params: Sequence[Param]) -> object:
        """GET with retries; ``url`` is a path under the API or an absolute URL."""
        for attempt in range(1, self._max_retries + 1):
            try:
                resp = self._client.get(url, params=list(params))
                resp.raise_for_status()
                time.sleep(self._delay)
                return resp.json()
            except (httpx.TransportError, httpx.HTTPStatusError) as exc:
                retryable = (
                    not isinstance(exc, httpx.HTTPStatusError)
                    or exc.response.status_code in _RETRYABLE
                )
                if not retryable or attempt == self._max_retries:
                    raise
                wait = min(2**attempt, 60)
                logger.warning(
                    "Request failed (%s), retry %d/%d in %ds",
                    exc,
                    attempt,
                    self._max_retries,
                    wait,
                )
                time.sleep(wait)
        raise AssertionError("unreachable")

    def root_institutes(self) -> list[InstituteRecord]:
        data = self.get(
            "/institute/roots",
            [
                ("gui2", "true"),
                ("sort", "name,asc"),
                ("size", 1000),
                ("depth", 0),
                ("incFields", "name,nameEng,childrenCount,validFromYear,validToYear"),
                ("labelLang", "hun"),
            ],
        )
        return InstituteList.model_validate(data).content

    def institute(self, mtid: int) -> InstituteRecord:
        data = self.get(f"/institute/{mtid}", [("labelLang", "hun")])
        return InstituteResponse.model_validate(data).content

    def institute_children_page(
        self, *, parent_id: int, after_mtid: int
    ) -> Page[InstituteRecord]:
        """Direct sub-units of an institute."""
        data = self.get(
            "/institute",
            [("cond", f"parent.parent;eq;{parent_id}"), *_keyset(after_mtid)],
        )
        resp = InstituteList.model_validate(data)
        return Page(resp.content, resp.paging.total)

    def publications_page(
        self,
        query: PublicationQuery,
        *,
        after_mtid: int,
        size: int = MAX_PAGE_SIZE,
    ) -> Page[PublicationRecord]:
        """One page of publications matching ``query`` after ``after_mtid``."""
        data = self.get("/publication", [*query.params(), *_keyset(after_mtid, size)])
        resp = PublicationList.model_validate(data)
        return Page(resp.content, resp.paging.total, raw=data.get("content", []))

    def authorships_by_id(self, mtids: Sequence[int]) -> list[AuthorshipRecord]:
        """Full authorship records: ``organizations`` (structured MTMT
        affiliations), ``affiliation`` text and ORCID, which the publication
        listing does not include. At most ``AUTHORSHIP_BATCH`` ids per call."""
        if len(mtids) > AUTHORSHIP_BATCH:
            raise ValueError(f"at most {AUTHORSHIP_BATCH} ids per request")
        ids = ",".join(str(i) for i in mtids)
        data = self.get(
            "/authorship",
            [
                ("cond", f"mtid;in;{ids}"),
                ("size", AUTHORSHIP_BATCH),
                ("labelLang", "hun"),
            ],
        )
        return AuthorshipList.model_validate(data).content
