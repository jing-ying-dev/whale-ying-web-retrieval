"""Crossref REST API。元数据最稳（无 key、配额宽），是 v0 的主力源之一。"""

from __future__ import annotations

import urllib.parse

from ..card import Card
from ..http import get_json
from ..records import Record

SOURCE = "crossref"
API = "https://api.crossref.org/works"
FIELDS = "message.items[].title / issued.date-parts / DOI"


def build_url(query: str, limit: int = 10) -> str:
    params = {
        "query": query,
        "rows": str(limit),
        "select": "title,issued,DOI,URL",
    }
    return API + "?" + urllib.parse.urlencode(params)


def _year(item: dict) -> int | None:
    parts = ((item.get("issued") or {}).get("date-parts") or [[None]])[0]
    if parts and isinstance(parts[0], int):
        return parts[0]
    return None


def parse(payload: dict) -> list[Record]:
    items = (((payload or {}).get("message") or {}).get("items") or [])
    out: list[Record] = []
    for item in items:
        titles = item.get("title") or []
        title = " ".join((titles[0] if titles else "").split())
        doi = item.get("DOI") or ""
        url = "https://doi.org/" + doi if doi else (item.get("URL") or "")
        if title and url:
            out.append(
                Record(
                    title=title,
                    url=url,
                    year=_year(item),
                    doi=doi,
                    source=SOURCE,
                    source_api=API,
                    source_field=FIELDS,
                )
            )
    return out


def search(card: Card, limit: int = 10) -> list[Record]:
    payload = get_json(build_url(card.query(), limit))
    return parse(payload)  # type: ignore[arg-type]
