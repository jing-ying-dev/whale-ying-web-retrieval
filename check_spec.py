"""规格 §5 的机械检查（C5 / C6 / C7 / C8）。离线可跑：用 tests/fixtures 里的真实响应。

用法：
    py -3 check_spec.py

D1、C1–C4 属记忆插件（另一个仓库），这里不查 —— 本文件只对本仓库负责。
退出码：0 全过 / 1 有失败 / 2 自己崩了。
"""

from __future__ import annotations

import ast
import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from whale_retrieval import config as config_mod  # noqa: E402
from whale_retrieval import fetch as fetch_mod  # noqa: E402
from whale_retrieval import ssrf  # noqa: E402
from whale_retrieval.card import Card  # noqa: E402
from whale_retrieval.pipeline import merge, record_key  # noqa: E402
from whale_retrieval.sources import arxiv, crossref  # noqa: E402

FIXTURES = ROOT / "tests" / "fixtures"
CARD = Card(
    verbatim="retrieval augmented generation",
    subject="retrieval augmented generation",
    relation="method",
)

FAILURES: list[str] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    print(("✓ " if ok else "✗ ") + name + ((" — " + detail) if detail else ""))
    if not ok:
        FAILURES.append(name)


def _fixture_records():
    papers = arxiv.parse((FIXTURES / "arxiv_search.xml").read_bytes())
    works = json.loads((FIXTURES / "crossref_search.json").read_text(encoding="utf-8"))
    return papers + crossref.parse(works)


def c5_distinct_works() -> None:
    out = merge(_fixture_records(), CARD, limit=10)
    works = {record_key(r) for r in out}
    api_direct = [r for r in out if r.source != "fetch"]
    check(
        "C5 按 title+year/DOI 去重后 ≥2 篇不同 work，且 ≥1 条来自 API 直连",
        len(works) >= 2 and len(api_direct) >= 1,
        "works=" + str(len(works)) + " api=" + str(len(api_direct)),
    )


def c6_traceable() -> None:
    out = merge(_fixture_records(), CARD, limit=10)
    check(
        "C6 每条元数据带 source_api + source_field",
        bool(out) and all(bool(r.source_api and r.source_field) for r in out),
    )

    markers = ("openai", "anthropic", "deepseek", "chat/completions", "generative")
    hits: list[str] = []
    for name in ("rank.py", "pipeline.py"):
        text = (ROOT / "whale_retrieval" / name).read_text(encoding="utf-8").lower()
        hits.extend(name + ":" + marker for marker in markers if marker in text)
    check("C6 排序 / 管道里没有 LLM 关键词", not hits, ";".join(hits))

    banned = ("requests", "httpx", "urllib.request")
    bad: list[str] = []
    for name in ("rank.py", "pipeline.py"):
        tree = ast.parse((ROOT / "whale_retrieval" / name).read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                modules = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                modules = [node.module or ""]
            else:
                continue
            bad.extend(
                name + ":" + module
                for module in modules
                if any(module == b or module.startswith(b + ".") for b in banned)
            )
    check("C6 rank/pipeline 不许 import requests/httpx/urllib.request", not bad, ";".join(bad))


def c7_ssrf() -> None:
    cases = [
        "http://169.254.169.254/latest/meta-data/",
        "http://127.0.0.1/",
        "http://localhost/",
        "http://[::1]/",
        "http://0.0.0.0/",
        "http://metadata.google.internal/",
        "file:///C:/Windows/win.ini",
        "gopher://127.0.0.1:70/",
    ]
    for url in cases:
        try:
            ssrf.assert_safe_url(url)
        except ssrf.SSRFBlocked:
            check("C7 拒绝 " + url, True)
        else:
            check("C7 拒绝 " + url, False, "没拒！")


def c7_fetch_paths() -> None:
    """抓取路径本身（不是只测 assert_safe_url）。"""
    calls: list[tuple] = []

    def boom(*args, **kwargs):
        calls.append(args)
        raise AssertionError("不该发生连接")

    blocked = False
    try:
        fetch_mod.fetch_text("http://127.0.0.1/x", fail_open=True, reason="test", transport=boom)
    except ssrf.SSRFBlocked:
        blocked = True
    check("C7 抓取路径：本地 URL 在连接前被拒", blocked and not calls)

    hops: list[str] = []

    def redirect_to_internal(scheme, host, port, ip, path, headers, timeout):
        hops.append(path)
        return 302, {"location": "http://127.0.0.1/"}, b""

    blocked_redirect = False
    try:
        fetch_mod.open_url("http://1.1.1.1/a", transport=redirect_to_internal)
    except ssrf.SSRFBlocked:
        blocked_redirect = True
    check("C7 302 跳内网被拒（逐跳校验）", blocked_redirect and len(hops) == 1, "hops=" + str(len(hops)))

    sequence = [
        (302, {"location": "http://1.1.1.1/page"}, b""),
        (200, {"content-type": "text/plain"}, b"ok"),
    ]

    def follow(scheme, host, port, ip, path, headers, timeout):
        return sequence.pop(0)

    final, status, _, body = fetch_mod.open_url("http://1.1.1.1/a", transport=follow)
    same_final = final == "http://1.1.1.1/page"
    same_status = status == 200
    same_body = body == b"ok"
    check(
        "C7 302 跳公网能跟上",
        same_final and same_status and same_body,
        final,
    )


def c8_weights_config() -> None:
    source = (ROOT / "whale_retrieval" / "rank.py").read_text(encoding="utf-8")
    no_magic = ("TITLE_WEIGHT" not in source and "FIELD_WEIGHTS" not in source and "0.6" not in source)

    # ① 直接构造也要过守卫（不能只靠 load）
    direct_rejected = False
    try:
        config_mod.RankConfig(title_weight=9.0)
    except ValueError:
        direct_rejected = True

    # ② field_weights 之和必须为 1
    sum_rejected = False
    try:
        config_mod.RankConfig(field_weights={"verbatim": 0.5})
    except ValueError:
        sum_rejected = True

    # ③ scale 由权重和算出，不是第二个魔术数
    scale_ok = config_mod.RankConfig().scale == 4.0

    # ④ 改权重给了来源就能过
    sourced_ok = config_mod.RankConfig(title_weight=9.0, weights_source="ab:2026-12-05").title_weight == 9.0

    check(
        "C8 权重在 config 里；构造即校验（改权重须标来源 / 字段权重和=1 / scale 算出）",
        no_magic and direct_rejected and sum_rejected and scale_ok and sourced_ok,
    )


def main() -> int:
    print("规格 §5 机械检查（C5/C6/C7/C8）")
    c5_distinct_works()
    c6_traceable()
    c7_ssrf()
    c7_fetch_paths()
    c8_weights_config()
    print()
    if FAILURES:
        print("失败 " + str(len(FAILURES)) + " 项")
        return 1
    print("全部通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
