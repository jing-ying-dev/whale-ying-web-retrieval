"""CLI：填卡 → API 机械检索 → 打印结构化结果。

用法：
    py -3 -m whale_retrieval --verbatim "retrieval augmented generation" --relation method
    py -3 -m whale_retrieval --card card.json --limit 5 --json
"""

from __future__ import annotations

import argparse
import json

from .card import Card
from .config import load
from .pipeline import retrieve


def _card_from_args(args: argparse.Namespace) -> Card:
    verbatim = args.verbatim or ""
    return Card(
        verbatim=verbatim,
        subject=args.subject or verbatim,
        relation=args.relation or "unknown",
        time=args.time,
        exclude=tuple(args.exclude or ()),
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="whale_retrieval",
        description="填卡 → 官方 API 机械检索（不调 LLM）。",
    )
    parser.add_argument("--verbatim", help="原文卡的原词（不 reify）")
    parser.add_argument("--subject")
    parser.add_argument("--relation")
    parser.add_argument("--time")
    parser.add_argument("--exclude", action="append", help="排除项，可重复")
    parser.add_argument("--card", help="卡 JSON 文件；给了就忽略上面五个参数")
    parser.add_argument("--config", help="检索配置 JSON（权重）；不给就用默认（暂定，无 A/B）")
    parser.add_argument("--limit", type=int, default=10)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    card = Card.from_json_file(args.card) if args.card else _card_from_args(args)
    errors = card.validate()
    if errors:
        print("卡不合格：" + "；".join(errors))
        return 2

    config = load(args.config)
    records, diagnostics = retrieve(card, limit=args.limit, config=config)
    config_block = {
        "fingerprint": config.fingerprint(),
        "weights_source": config.weights_source,
        "title_weight": config.title_weight,
        "abstract_weight": config.abstract_weight,
        "field_weights": config.field_weights,
    }
    if args.json:
        print(
            json.dumps(
                {
                    "card": card.to_dict(),
                    "config": config_block,
                    "results": [record.to_dict() for record in records],
                    "diagnostics": diagnostics,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
    else:
        ok_sources = ", ".join(d["source"] for d in diagnostics if d["ok"])
        print("卡：" + card.verbatim + " ｜ 有效源：" + ok_sources + " ｜ 配置：" + config.fingerprint())
        for record in records:
            print("- [%.3f] %s (%s) %s" % (record.score, record.title, record.year or "?", record.url))
        for d in diagnostics:
            if not d["ok"]:
                print("! 源 " + d["source"] + " 失败：" + d.get("error", ""))
    return 0 if records else 1


if __name__ == "__main__":
    raise SystemExit(main())
