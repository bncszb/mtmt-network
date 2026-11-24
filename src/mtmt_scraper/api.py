"""Thin HTTP client for the public MTMT2 API (https://m2.mtmt.hu/api)."""

from __future__ import annotations

import logging
import time
from collections.abc import Sequence
from dataclasses import dataclass
from types import TracebackType
from typing import Any, Self, cast

import httpx

logger = logging.getLogger(__name__)

BASE_URL = "https://m2.mtmt.hu/api"
MAX_PAGE_SIZE = 100
"""The API silently refuses page sizes above 100."""

type JSON = dict[str, Any]
type Param = tuple[str, str | int | float | None]


@dataclass(frozen=True, slots=True)
class Page:
    content: list[JSON]
    total: int
    """Real number of matches (``totalUncutElements``), not capped at 5000."""


class MtmtClient:
    """Small synchronous client with retry/backoff and polite throttling."""

    def __init__(
        self,
        *,
        base_url: str = BASE_URL,
        timeout: float = 60.0,
        max_retries: int = 5,
        delay: float = 0.2,
    ) -> None:
        self._client = httpx.Client(
            base_url=base_url,
            timeout=timeout,
            headers={"Accept": "application/json", "User-Agent": "mtmt-scraper"},
        )
        self._max_retries = max_retries
        self._delay = delay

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
        query: list[Param] = [*params, ("format", "json")]
        for attempt in range(1, self._max_retries + 1):
            try:
                resp = self._client.get(path, params=query)
                if resp.status_code in {429, 500, 502, 503, 504}:
                    raise httpx.HTTPStatusError(
                        f"retryable status {resp.status_code}",
                        request=resp.request,
                        response=resp,
                    )
                resp.raise_for_status()
                time.sleep(self._delay)
                return cast(JSON, resp.json())
            except (httpx.TransportError, httpx.HTTPStatusError) as exc:
                retryable = not isinstance(exc, httpx.HTTPStatusError) or (
                    exc.response.status_code in {429, 500, 502, 503, 504}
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

    def root_institutes(self) -> list[JSON]:
        data = self.get(
            "/institute/roots",
            [
                ("gui2", "true"),
                ("sort", "name,asc"),
                ("size", 1000),
                ("depth", 0),
                (
                    "incFields",
                    "name,nameEng,childrenCount,validFromYear,validToYear",
                ),
                ("labelLang", "hun"),
            ],
        )
        return cast(list[JSON], data.get("content", []))

    def publications_page(
        self,
        *,
        institute_id: int,
        year: int,
        after_mtid: int,
        core_only: bool = True,
        size: int = MAX_PAGE_SIZE,
    ) -> Page:
        """One page of publications of ``institute_id`` in ``year``.

        Uses keyset pagination (``sort=mtid,asc`` + ``mtid > after_mtid``)
        instead of page numbers: the API caps any query at 5000 results,
        but each keyset query starts fresh, so the cap never bites.
        """
        params: list[Param] = [
            ("cond", "published;eq;true"),
            ("cond", f"institutes;inia;{institute_id}"),
            ("cond", f"publishedYear;eq;{year}"),
            ("cond", f"mtid;gt;{after_mtid}"),
            ("sort", "mtid,asc"),
            ("page", 1),
            ("size", min(size, MAX_PAGE_SIZE)),
            ("labelLang", "hun"),
        ]
        if core_only:
            params.append(("cond", "core;eq;true"))
        data = self.get("/publication", params)
        paging = cast(JSON, data.get("paging", {}))
        total = int(
            paging.get("totalUncutElements") or paging.get("totalElements") or 0
        )
        return Page(content=cast(list[JSON], data.get("content", [])), total=total)
