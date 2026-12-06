"""原文卡：verbatim + subject + relation + 可选 time / exclude。

规格 §0.3 / §3：卡是两个插件共用的接口；形状必须与规格一致（改一处要改两处）。
「不 reify」的意思是 verbatim 保留原词，不做实体重写 —— 检索靠的就是这个词面。
"""

from __future__ import annotations

import json
from dataclasses import dataclass


@dataclass(frozen=True)
class Card:
    verbatim: str
    subject: str
    relation: str
    time: str | None = None
    exclude: tuple[str, ...] = ()

    def validate(self) -> list[str]:
        errs: list[str] = []
        if not self.verbatim.strip():
            errs.append("verbatim 不能为空（不 reify：检索要用原词）")
        if not self.subject.strip():
            errs.append("subject 不能为空")
        if not self.relation.strip():
            errs.append("relation 不能为空")
        if any(not x.strip() for x in self.exclude):
            errs.append("exclude 里不能有空串")
        return errs

    def query(self) -> str:
        """给 API 的一句话查询。verbatim 是主词；subject/relation 只在它为空时兜底。"""
        text = self.verbatim.strip()
        if not text:
            text = (self.subject + " " + self.relation).strip()
        return text

    def to_dict(self) -> dict:
        return {
            "verbatim": self.verbatim,
            "subject": self.subject,
            "relation": self.relation,
            "time": self.time,
            "exclude": list(self.exclude),
        }

    @classmethod
    def from_dict(cls, data: dict) -> "Card":
        return cls(
            verbatim=str(data.get("verbatim", "")),
            subject=str(data.get("subject", "")),
            relation=str(data.get("relation", "")),
            time=data.get("time"),
            exclude=tuple(data.get("exclude") or ()),
        )

    @classmethod
    def from_json_file(cls, path: str) -> "Card":
        with open(path, encoding="utf-8-sig") as fh:
            return cls.from_dict(json.load(fh))
