"""检索结果：一条 = 一个外部语料库返回的文献/网页条目。

规格 §3 的硬约束：元数据必须可追源 —— 每条带 source_api（哪个接口）与
source_field（原始字段名），不许由 LLM 生成或补全。
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Record:
    title: str
    url: str
    source: str          # 短名：arxiv / crossref / semantic_scholar / fetch
    source_api: str      # 接口地址（可追源）
    source_field: str    # 原始字段名（可追源）
    year: int | None = None
    doi: str = ""
    abstract: str = ""
    score: float = 0.0
    also_in: tuple[str, ...] = field(default_factory=tuple)

    def to_dict(self) -> dict:
        return {
            "title": self.title,
            "year": self.year,
            "source": self.source,
            "url": self.url,
            "score": self.score,
            "source_api": self.source_api,
            "source_field": self.source_field,
            "doi": self.doi,
            "also_in": list(self.also_in),
        }
