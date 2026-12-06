"""检索配置：权重不写死在代码里（规格 §5 C8）。

默认值 = 2026-11-30 那次实验用的（**暂定，无 A/B**）。改权重必须写
`weights_source = "ab:<日期>"`，否则**任何构造路径**都会抛 —— 校验放在
`__post_init__`，不是只放在 `load()` 里（否则 `RankConfig(title_weight=9)` 能绕过去）。
"""

from __future__ import annotations

import hashlib
import json
import os
from dataclasses import asdict, dataclass, field
from pathlib import Path

DEFAULTS = {
    "title_weight": 3.0,
    "abstract_weight": 1.0,
    "field_weights": {"verbatim": 0.6, "subject": 0.25, "relation": 0.15},
    "weights_source": "default",
}
WEIGHT_SUM = 1.0
SUM_TOLERANCE = 1e-9


@dataclass(frozen=True)
class RankConfig:
    title_weight: float = DEFAULTS["title_weight"]
    abstract_weight: float = DEFAULTS["abstract_weight"]
    field_weights: dict = field(default_factory=lambda: dict(DEFAULTS["field_weights"]))
    weights_source: str = DEFAULTS["weights_source"]

    def __post_init__(self) -> None:
        total = sum(self.field_weights.values())
        if abs(total - WEIGHT_SUM) > SUM_TOLERANCE:
            raise ValueError("field_weights 之和必须为 1（现在是 %r）—— 否则分数范围会漂" % total)
        if self.title_weight <= 0 or self.abstract_weight <= 0:
            raise ValueError("title_weight / abstract_weight 必须为正数")
        if not self.is_default() and self.weights_source == "default":
            raise ValueError("改了权重就必须写 weights_source=ab:<日期>（不许悄悄改）")

    @property
    def scale(self) -> float:
        """分数尺度 = 标题权重 + 摘要权重（不再单独存一个魔术数）。"""
        return self.title_weight + self.abstract_weight

    def fingerprint(self) -> str:
        payload = json.dumps(asdict(self), sort_keys=True, ensure_ascii=False)
        return hashlib.sha256(payload.encode()).hexdigest()[:12]

    def is_default(self) -> bool:
        return (
            self.title_weight == DEFAULTS["title_weight"]
            and self.abstract_weight == DEFAULTS["abstract_weight"]
            and self.field_weights == DEFAULTS["field_weights"]
        )


def load(path: str | os.PathLike | None = None) -> RankConfig:
    """从 JSON 载入；没给路径就看环境变量 `WHALE_RETRIEVAL_CONFIG`。校验在构造里。"""
    raw = path or os.environ.get("WHALE_RETRIEVAL_CONFIG")
    if not raw:
        return RankConfig()
    data = json.loads(Path(raw).read_text(encoding="utf-8-sig"))
    known = {key: data[key] for key in DEFAULTS if key in data}
    return RankConfig(**known)
