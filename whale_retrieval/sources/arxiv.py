"""arXiv API（Atom）。parse() 与 search() 分开：夹具测试只跑 parse，不联网。"""

from __future__ import annotations

import urllib.parse
import xml.etree.ElementTree as ET

from ..card import Card
from ..http import get_bytes
from ..records import Record

SOURCE = "arxiv"
API = "https://export.arxiv.org/api/query"
FIELDS = "entry.title / entry.published / entry.id / entry.summary / arxiv:doi"
_NS = {"a": "http://www.w3.org/2005/Atom", "arxiv": "http://arxiv.org/schemas/atom"}


def build_url(query: str, limit: int = 10) -> str:
    params = {
        "search_query": 'all:"' + query + '"',
        "max_results": str(limit),
        "sortBy": "relevance",
    }
    return API + "?" + urllib.parse.urlencode(params)


def parse(payload: bytes) -> list[Record]:
    root = ET.fromstring(payload)
    out: list[Record] = []
    for entry in root.findall("a:entry", _NS):
        title = " ".join((entry.findtext("a:title", default="", namespaces=_NS)).split())
        published = entry.findtext("a:published", default="", namespaces=_NS)
        year = int(published[:4]) if published[:4].isdigit() else None
        url = (entry.findtext("a:id", default="", namespaces=_NS)).strip()
        summary = " ".join((entry.findtext("a:summary", default="", namespaces=_NS)).split())
        doi = (entry.findtext("arxiv:doi", default="", namespaces=_NS) or "").strip()
        if title and url:
            out.append(
                Record(
                    title=title,
                    url=url,
                    year=year,
                    doi=doi,
                    abstract=summary,
                    source=SOURCE,
                    source_api=API,
                    source_field=FIELDS,
                )
            )
    return out


def search(card: Card, limit: int = 10) -> list[Record]:
    body, _ = get_bytes(build_url(card.query(), limit))
    return parse(body)
