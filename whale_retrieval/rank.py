"""机械打分：短语闸 + 字段内归一化。**权重全部从 config 来**（规格 C8）。

不调 LLM、不联网。改权重走 `config.RankConfig`，这里不许出现权重数字。
"""

from __future__ import annotations

import re

from .card import Card
from .config import RankConfig

_WORD = re.compile(r"[a-z0-9]+")
_CJK = re.compile(r"[\u4e00-\u9fff]+")
_NON_ALNUM = re.compile(r"[^a-z0-9\u4e00-\u9fff]+")


def normalize(text: str) -> str:
    """小写 + 去掉一切非字母数字（含连字符 U+2010），用于短语整体匹配。"""
    return _NON_ALNUM.sub("", (text or "").lower())


def tokens(text: str) -> list[str]:
    """英文按词、中文按 bigram。纯函数，无网络、无模型。"""
    text = (text or "").lower()
    out = [w for w in _WORD.findall(text) if len(w) >= 2]
    for run in _CJK.findall(text):
        if len(run) == 1:
            out.append(run)
        else:
            out.extend(run[i : i + 2] for i in range(len(run) - 1))
    return out


def phrase_present(card: Card, text: str) -> bool:
    """卡里的 verbatim 必须**整体出现**（规范化后），否则这条不参与排序。"""
    needle = normalize(card.verbatim)
    return bool(needle) and needle in normalize(text)


def _coverage(terms: list[str], title_terms: set[str], abstract_terms: set[str], config: RankConfig) -> float:
    if not terms:
        return 0.0
    hit_title = sum(1 for term in terms if term in title_terms)
    hit_abstract = sum(1 for term in terms if term in abstract_terms)
    denominator = len(terms) * (config.title_weight + config.abstract_weight)
    return (config.title_weight * hit_title + config.abstract_weight * hit_abstract) / denominator


def score(card: Card, title: str, abstract: str = "", config: RankConfig | None = None) -> float:
    """确定性分数：三个字段分别归一化再按字段权重求和（避免长 subject 稀释）。"""
    config = config or RankConfig()
    title_terms = set(tokens(title))
    abstract_terms = set(tokens(abstract))
    total = 0.0
    for name, weight in config.field_weights.items():
        total += weight * _coverage(tokens(getattr(card, name)), title_terms, abstract_terms, config)
    return round(config.scale * total, 6)


def excluded(card: Card, text: str) -> bool:
    haystack = (text or "").lower()
    return any(term.strip().lower() in haystack for term in card.exclude if term.strip())
