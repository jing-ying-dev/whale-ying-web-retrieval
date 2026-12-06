"""离线单测：不联网，只用夹具、纯函数与注入的假 transport。py -3 tests\\test_core.py"""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from whale_retrieval import config as config_mod  # noqa: E402
from whale_retrieval import fetch as fetch_mod  # noqa: E402
from whale_retrieval import ssrf  # noqa: E402
from whale_retrieval.card import Card  # noqa: E402
from whale_retrieval.pipeline import merge, record_key  # noqa: E402
from whale_retrieval.rank import excluded, phrase_present, score, tokens  # noqa: E402
from whale_retrieval.records import Record  # noqa: E402
from whale_retrieval.sources import arxiv, crossref  # noqa: E402

FIX = ROOT / "tests" / "fixtures"
CARD = Card(verbatim="retrieval augmented generation", subject="s", relation="r")


def rec(title: str, url: str, **kw) -> Record:
    return Record(title=title, url=url, source=kw.pop("source", "arxiv"), source_api="api", source_field="field", **kw)


def test_card_validate() -> None:
    assert Card(verbatim="x", subject="x", relation="r").validate() == []
    assert Card(verbatim="", subject="x", relation="r").validate()
    card = Card.from_dict({"verbatim": "v", "subject": "s", "relation": "r", "exclude": ["patent"]})
    assert card.exclude == ("patent",)


def test_tokens() -> None:
    got = tokens("Retrieval-Augmented Generation")
    assert "retrieval" in got and "augmented" in got and "generation" in got
    assert tokens("科技") == ["科技"]


def test_phrase_gate() -> None:
    assert phrase_present(CARD, "Retrieval‐Augmented Generation for NLP")  # U+2010 也要认
    assert not phrase_present(CARD, "A survey of databases")
    assert merge([rec("A survey of databases", "u1")], CARD) == []


def test_field_split_no_dilution() -> None:
    short = Card(verbatim="retrieval augmented generation", subject="z", relation="r")
    long = Card(verbatim="retrieval augmented generation", subject="z " * 300, relation="r")
    title = "Retrieval-Augmented Generation for Knowledge-Intensive NLP"
    assert abs(score(short, title) - score(long, title)) < 1e-9


def test_score_rank() -> None:
    high = score(CARD, "Retrieval-Augmented Generation for Knowledge-Intensive NLP")
    low = score(CARD, "Retrieval systems for search")
    assert high > low, (high, low)


def test_exclude() -> None:
    card = Card(verbatim="x", subject="x", relation="r", exclude=["patent"])
    assert excluded(card, "A patent about x")
    assert not excluded(card, "A paper about x")


def test_dedupe_title_year_and_doi() -> None:
    a = rec("Retrieval-Augmented Generation", "u1", year=2024, source="arxiv")
    b = rec("retrieval augmented generation.", "u2", year=2024, source="crossref")
    c = rec("retrieval augmented generation.", "u3", year=2025, source="crossref")
    assert len(merge([a, b], CARD)) == 1          # 同标题同年 ⇒ 合并
    assert len(merge([a, b, c], CARD)) == 2       # 年不同 ⇒ 两篇
    d = rec("Retrieval Augmented Generation A", "u4", doi="10.1/x")
    e = rec("Retrieval Augmented Generation B", "u5", doi="10.1/X")
    assert len(merge([d, e], CARD)) == 1          # 有 DOI 用 DOI（大小写不敏感）
    assert record_key(d) == "doi:10.1/x"


def test_fixture_parse() -> None:
    papers = arxiv.parse((FIX / "arxiv_search.xml").read_bytes())
    works = json.loads((FIX / "crossref_search.json").read_text(encoding="utf-8"))
    assert papers and all(p.source_api and p.source_field for p in papers)
    assert crossref.parse(works)


def test_ssrf_blocks() -> None:
    for url in (
        "http://127.0.0.1/",
        "http://169.254.169.254/",
        "http://[::1]/",
        "http://0.0.0.0/",
        "http://metadata.google.internal/",
        "file:///etc/passwd",
        "gopher://127.0.0.1:70/",
    ):
        try:
            ssrf.assert_safe_url(url)
        except ssrf.SSRFBlocked:
            continue
        raise AssertionError("没拦住：" + url)


def test_config_weights_gate() -> None:
    assert config_mod.RankConfig().weights_source == "default"
    # 构造路径也要过守卫（load 不是唯一入口）
    try:
        config_mod.RankConfig(title_weight=9.0)
    except ValueError:
        pass
    else:
        raise AssertionError("直接构造没标来源，居然通过了")
    # 字段权重之和必须是 1
    try:
        config_mod.RankConfig(field_weights={"verbatim": 0.5})
    except ValueError:
        pass
    else:
        raise AssertionError("字段权重和不是 1，居然通过了")
    # scale 是算出来的
    assert config_mod.RankConfig().scale == 4.0
    # 给了来源就能过
    assert config_mod.RankConfig(title_weight=9.0, weights_source="ab:2026-12-05").title_weight == 9.0
    # 从文件载入也走同一套校验
    workdir = ROOT / "tests" / "_tmp" / "weights"
    shutil.rmtree(workdir, ignore_errors=True)
    workdir.mkdir(parents=True, exist_ok=True)
    try:
        path = workdir / "c.json"
        path.write_text(json.dumps({"title_weight": 9.0}), encoding="utf-8")
        try:
            config_mod.load(path)
        except ValueError:
            pass
        else:
            raise AssertionError("文件里改了权重没标来源，居然通过了")
        path.write_text(json.dumps({"title_weight": 9.0, "weights_source": "ab:2026-12-05"}), encoding="utf-8")
        assert config_mod.load(path).title_weight == 9.0
    finally:
        shutil.rmtree(workdir, ignore_errors=True)


def test_fetch_path_guards() -> None:
    def boom(*args, **kwargs):
        raise AssertionError("不该发生连接")

    try:
        fetch_mod.fetch_text("http://127.0.0.1/x", fail_open=True, reason="test", transport=boom)
    except ssrf.SSRFBlocked:
        pass
    else:
        raise AssertionError("本地 URL 没被拦")

    hops = []

    def redirect_to_internal(scheme, host, port, ip, path, headers, timeout):
        hops.append(path)
        return 302, {"location": "http://127.0.0.1/"}, b""

    try:
        fetch_mod.open_url("http://1.1.1.1/a", transport=redirect_to_internal)
    except ssrf.SSRFBlocked:
        assert len(hops) == 1
    else:
        raise AssertionError("302 跳内网没被拦")


def test_robots_state_persists() -> None:
    workdir = ROOT / "tests" / "_tmp" / "robots"
    shutil.rmtree(workdir, ignore_errors=True)
    workdir.mkdir(parents=True, exist_ok=True)
    try:
        state = workdir / "robots.json"
        url = "http://1.1.1.1/x"

        def deny(scheme, host, port, ip, path, headers, timeout):
            return 503, {}, b""

        def should_not_run(*args, **kwargs):
            raise AssertionError("24h 内不该重试")

        assert fetch_mod.robots_allowed(url, transport=deny, state_path=state, now=1000.0) is False
        assert state.exists()
        # 新建的「进程」读同一份状态：仍然 deny，且不发请求
        assert fetch_mod.robots_allowed(url, transport=should_not_run, state_path=state, now=1000.0 + 3600) is False
        # 过了 24h 才重试
        assert fetch_mod.robots_allowed(url, transport=deny, state_path=state, now=1000.0 + 25 * 3600) is False
        # 30 天后按 unavailable 放行
        assert fetch_mod.robots_allowed(url, transport=deny, state_path=state, now=1000.0 + 31 * 24 * 3600) is True
        # 4xx 放行（RFC：MAY access any resources）
        assert fetch_mod.robots_allowed("http://2.2.2.2/y", transport=lambda *a: (404, {}, b""),
                                        state_path=state, now=2000.0) is True
    finally:
        shutil.rmtree(workdir, ignore_errors=True)


def test_robots_deny_not_overwritten_by_stale_allow() -> None:
    workdir = ROOT / "tests" / "_tmp" / "robots-stale"
    shutil.rmtree(workdir, ignore_errors=True)
    workdir.mkdir(parents=True, exist_ok=True)
    try:
        state = workdir / "robots.json"
        origin = "http://1.1.1.1"
        url = origin + "/x"
        fetch_mod.robots_allowed(url, transport=lambda *a: (503, {}, b""), state_path=state, now=1000.0)
        entry = json.loads(state.read_text(encoding="utf-8"))[origin]
        assert entry["allow"] is False

        # 另一次更旧的写入（旧 allow）不许盖掉新 deny
        fetch_mod._merge_state(
            state,
            origin,
            {"allow": True, "next_retry": 900.0 + 3600, "first_denied": None, "fetched_at": 900.0, "status": 200},
        )
        merged = json.loads(state.read_text(encoding="utf-8"))[origin]
        assert merged["allow"] is False, merged

        # 更新的 allow（robots 恢复）可以覆盖
        fetch_mod._merge_state(
            state,
            origin,
            {"allow": True, "next_retry": 2000.0, "first_denied": None, "fetched_at": 2000.0, "status": 200},
        )
        assert json.loads(state.read_text(encoding="utf-8"))[origin]["allow"] is True

        # 平局：同一时间戳，allow 不许覆盖 deny
        fetch_mod._merge_state(
            state,
            origin,
            {"allow": False, "next_retry": 3000.0 + 3600, "first_denied": 3000.0, "fetched_at": 3000.0, "status": 503},
        )
        fetch_mod._merge_state(
            state,
            origin,
            {"allow": True, "next_retry": 4000.0, "first_denied": None, "fetched_at": 3000.0, "status": 200},
        )
        tie = json.loads(state.read_text(encoding="utf-8"))[origin]
        assert tie["allow"] is False, tie
    finally:
        shutil.rmtree(workdir, ignore_errors=True)


def main() -> int:
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    failed = 0
    for fn in tests:
        try:
            fn()
            print("✓ " + fn.__name__)
        except Exception as exc:  # noqa: BLE001
            failed += 1
            print("✗ " + fn.__name__ + " — " + type(exc).__name__ + ": " + str(exc))
    print()
    print("全部通过" if not failed else "失败 " + str(failed) + " 项")
    return 0 if not failed else 1


if __name__ == "__main__":
    raise SystemExit(main())
