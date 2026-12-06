"""官方 API 源：每个模块暴露 SOURCE（短名）与 search(card, limit) -> list[Record]。"""

from . import arxiv, crossref, semantic_scholar

DEFAULT_SOURCES = [arxiv, crossref, semantic_scholar]

__all__ = ["arxiv", "crossref", "semantic_scholar", "DEFAULT_SOURCES"]
