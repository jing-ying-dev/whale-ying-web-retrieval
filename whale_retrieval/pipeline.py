"""管道：多源召回 → verbatim 短语闸 → 机械打分 → 去重 → 排序。

去重键：有 DOI 用 DOI，否则 title + year —— 只按标题归一化会误合并
（「Introduction」这类）也会漏合并（带副标题 / 翻译名）。
"""

from __future__ import annotations

from .card import Card
from .config import RankConfig
from .rank import excluded, normalize, phrase_present, score
from .records import Record

SOURCE_PRIORITY = {"arxiv": 0, "crossref": 1, "semantic_scholar": 2, "fetch": 9}


def record_key(rec: Record) -> str:
    doi = (rec.doi or "").strip().lower()
    if doi:
        return "doi:" + doi
    return "title:" + normalize(rec.title) + "|year:" + str(rec.year or "")


def merge(records: list[Record], card: Card, limit: int = 10, config: RankConfig | None = None) -> list[Record]:
    """短语闸 → 打分 → 按 DOI / title+year 去重（保留分高的，记下同源的别名）。"""
    config = config or RankConfig()
    best: dict[str, Record] = {}
    for rec in records:
        if not rec.title.strip() or not rec.url.strip():
            continue
        text = rec.title + " " + rec.abstract
        if excluded(card, text):
            continue
        if not phrase_present(card, text):
            continue
        rec.score = score(card, rec.title, rec.abstract, config)
        key = record_key(rec)
        current = best.get(key)
        if current is None:
            best[key] = rec
            continue
        keep, drop = (rec, current) if rec.score > current.score else (current, rec)
        keep.also_in = tuple(sorted(set(keep.also_in) | {drop.source}))
        best[key] = keep
    ordered = sorted(
        best.values(),
        key=lambda r: (-r.score, SOURCE_PRIORITY.get(r.source, 9), r.title.lower()),
    )
    return ordered[:limit]


def retrieve(
    card: Card,
    sources: list | None = None,
    limit: int = 10,
    config: RankConfig | None = None,
) -> tuple[list[Record], list[dict]]:
    """返回 (结果, 诊断)。单个源失败不影响其他源 —— 失败原因要能看到，不吞掉。"""
    config = config or RankConfig()
    if sources is None:
        from .sources import DEFAULT_SOURCES

        sources = DEFAULT_SOURCES
    raw: list[Record] = []
    diagnostics: list[dict] = []
    for source in sources:
        name = getattr(source, "SOURCE", "?")
        try:
            got = source.search(card, limit=max(limit, 5))
            raw.extend(got)
            diagnostics.append({"source": name, "ok": True, "n": len(got)})
        except Exception as exc:  # noqa: BLE001 - 一个源挂了不该拖垮整条管道
            diagnostics.append(
                {"source": name, "ok": False, "error": type(exc).__name__ + ": " + str(exc)[:140]}
            )
    return merge(raw, card, limit=limit, config=config), diagnostics
