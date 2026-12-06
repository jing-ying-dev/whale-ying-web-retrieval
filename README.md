# WhaleYing Web Retrieval

> 填卡 → 官方 API 机械检索 → 结构化结果。**不调 LLM**。
> 边界规格：`whale-ying-benchmark-lab` 的 `docs/规格-插件边界-20261205.md`（v4）。本仓库只实现规格 §2；规格本身不在本仓库里，别在这里改架构决定。

## 它做什么

- **输入**：一张原文卡 `{verbatim, subject, relation, time?, exclude?}`，不 reify（保留原词）。
- **检索**：arXiv / Crossref / Semantic Scholar 的**官方 API**（不是单页抓取）。
- **短语闸**：卡里的 `verbatim` 必须**整体出现**（规范化后）在标题或摘要里，否则这条不参与排序 —— 只命中其中几个词不算。
- **打分**：三个字段（verbatim / subject / relation）**各自归一化**后加权，标题 : 摘要 = 3 : 1。权重全部来自 **config**（`whale_retrieval/config.py`），`rank.py` 里没有任何权重数字；**构造即校验**（改权重不写来源、`field_weights` 之和 ≠ 1 都会被拒），分数尺度 = 标题权重 + 摘要权重，由代码算出。
- **去重**：有 DOI 用 DOI，否则 title + year。
- **输出**：`[{title, year, source, url, score, source_api, source_field, doi, also_in}]` + `config`（含 `fingerprint` 与 `weights_source`）—— 每条元数据都能追到某个 API 的原始字段，每个分数都能追到哪组权重。

## 它不做什么

- ✗ 不把「单 URL 抓取 + BM25 关键词」当检索（Kiro 的错，规格 §2.4 C5）。
- ✗ 不让 LLM 生成或补全元数据（C6）；`rank.py` / `pipeline.py` 连 `requests` / `httpx` / `urllib.request` 都不许 import。
- ✗ 不做无 SSRF 防护的抓取（C7）。
- v0 **不抓正文**；`fetch.py` 只服务「已有一个确切 URL」，且 PDF / JS 页面明确拒绝。

## 用法

```bash
py -3 -m whale_retrieval --verbatim "retrieval augmented generation" --relation method
py -3 -m whale_retrieval --card card.json --limit 5 --json
py -3 -m whale_retrieval --card card.json --config weights.json   # 改权重必须带 weights_source
```

`card.json`：

```json
{"verbatim": "retrieval augmented generation", "subject": "RAG", "relation": "method", "exclude": ["patent"]}
```

`weights.json`（**改权重必须写来源**，否则构造时直接 `ValueError`；`field_weights` 之和必须是 1；`scale` 由 `title_weight + abstract_weight` 算出，不用写）：

```json
{"title_weight": 3.0, "abstract_weight": 1.0,
 "field_weights": {"verbatim": 0.6, "subject": 0.25, "relation": 0.15},
 "weights_source": "ab:2026-12-05"}
```

## 检查

```bash
py -3 check_spec.py        # 规格 §5 的 C5 / C6 / C7 / C8（离线，用 tests/fixtures 里的真实响应）
py -3 tests\test_core.py   # 单测：卡 / 分词 / 短语闸 / 打分 / 去重 / SSRF / 抓取路径 / robots 落盘 / 权重闸
```

CI 该跑 `check_spec.py`；文档只是解释，检查才是执法点。

## 已知边界（不藏）

- **Semantic Scholar 无 key ≈1 req/s，429 是常态**（2026-11-30 实测）。管道会把该源标失败、其他源继续 —— 429 不等于「没有结果」，会显式报出来。
- **arXiv 需要 certifi 的 CA**：这台机默认 CA 路径坏，默认 ssl context 验证失败；有 certifi 就用它，没有就退回系统 CA。
- **robots 按 RFC 9309 三态**：200 解析 / 4xx 放行 / **5xx、超时、DNS 失败 = 完全禁止**（24h 重试，30 天内不退让）。判定**落盘**（`~/.whale-ying-retrieval/robots.json`，或 `WHALE_RETRIEVAL_STATE`），**跨进程有效**；写入按 `fetched_at` 合并 —— **更旧的写入不许覆盖更新的**（防旧 allow 盖掉新 deny），没有文件锁，并发写仍有极窄窗口。
- **召回窄**：只查这三个库，中文综述 / 非学术源会漏。**单源配置也能过 C5**（C5 防的是「单 URL 抓取当检索」，不是「必须多库」）—— 单源时 README 必须标「召回窄（单源）」。
- **机械打分数不到语义**：同义改写召回不了。要接 bge 也得先有判据（≥30 张卡量 top-3 recall，因同义改写掉的 >20% 才当 rerank 层，不替换词面分）。
- **中文**：词面分对中英混排吃亏（bigram vs 英文词）。
- v0 没有正文抓取、没有缓存、没有并发调度。

## 目录

```
whale_retrieval/
  card.py     原文卡（verbatim / subject / relation / time / exclude）
  config.py   权重配置（默认暂定；改权重必须标 weights_source=ab:<日期>）
  ssrf.py     SSRF 防护（http/https only；内网/环回/链路本地/保留/未指定一律拒；pin_address 防 rebinding）
  rank.py     机械打分（短语闸 + 字段内归一化；权重从 config 来；纯函数）
  records.py  结果条目（带 source_api + source_field + doi）
  pipeline.py 短语闸 → 打分 → 按 DOI / title+year 去重 → 排序
  fetch.py    已知 URL 的正文补全（robots 三态落盘、逐跳 SSRF、pin IP、PDF/JS 明确拒）
  cli.py      命令行
  sources/    arxiv.py / crossref.py / semantic_scholar.py
check_spec.py 规格 §5 的 C5 / C6 / C7 / C8
tests/        离线单测 + 真实响应夹具（arxiv_search.xml / crossref_search.json）
```

## 出处

- 基准实验室：<https://github.com/jing-ying-dev/whale-ying-benchmark-lab>
- 规格：`docs/规格-插件边界-20261205.md`（v4）
- 机械检索的原始实测：`tmp/机械检索-数据.md`（流水 `1130-1`~`1130-4`）
- robots 三态依据：RFC 9309 §2.3.1.2 / §2.3.1.4 / §2.4 / §2.5

## 贡献者 / Contributors

见 [CONTRIBUTORS.md](CONTRIBUTORS.md)，其中包括 AI 协作者（DeepSeek）—— GitHub 侧栏只统计提交作者，所以单独列在那里。
