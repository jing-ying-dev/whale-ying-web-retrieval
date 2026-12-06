"""Semantic Scholar Graph API。

无 key 约 1 req/s，429 是常态（2026-11-30 实测）。这里把它转成
SourceUnavailable 明确上报 —— 429 不等于「没有结果」，别静默吞掉。
"""

from __future__ import annotations

import urllib.parse

from ..card import Card
from ..http import RateLimited, get_json
from ..records import Record

SOURCE = "semantic_scholar"
API = "https://api.semanticscholar.org/graph/v1/paper/search"
FIELDS = "data[].title / year / url"


class SourceUnavailable(RuntimeError):
    """源暂时不可用（限流 / 需要 key）。"""


def build_url(query: str, limit: int = 10) -> str:
    params = {"query": query, "limit": str(min(limit, 20)), "fields": "title,year,url"}
    return API + "?" + urllib.parse.urlencode(params)


def parse(payload: dict) -> list[Record]:
    out: list[Record] = []
    for item in (payload or {}).get("data") or []:
        title = " ".join((item.get("title") or "").split())
        url = item.get("url") or ""
        if title and url:
            out.append(
                Record(
                    title=title,
                    url=url,
                    year=item.get("year"),
                    source=SOURCE,
                    source_api=API,
                    source_field=FIELDS,
                )
            )
    return out


def search(card: Card, limit: int = 10) -> list[Record]:
    try:
        payload = get_json(build_url(card.query(), limit))
    except RateLimited as exc:
        raise SourceUnavailable(
            "Semantic Scholar 429（无 key 限流，retry_after=" + str(exc.retry_after) + "）"
        ) from exc
    return parse(payload)  # type: ignore[arg-type]
