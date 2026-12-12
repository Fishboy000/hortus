# -*- coding: utf-8 -*-
"""体检 2：全库 [[...]] 逐条核查。

判据全部来自真实代码，不自行发明规则：
  - 链接识别用 app.core.linktext.LINK_RE / strip_code / extract_links / looks_like_code；
  - 目标名解析用 web/js/markdown.js 的口径：[[目标|别名]] 取竖线前的部分；
  - 节点名索引用 app.data.repository.GardenStore 读出的真实节点。
只读：只 import 服务层读数据，不写任何文件（结果走 stdout 或 --out）。
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from app.config import data_path                      # noqa: E402
from app.data.repository import ContentRepo, GardenStore   # noqa: E402
from app.core.linktext import (                       # noqa: E402
    LINK_RE, FENCE_RE, INLINE_RE, strip_code, extract_links, looks_like_code,
)


def fence_spans(text: str):
    return [(m.start(), m.end()) for m in FENCE_RE.finditer(text)]


def inline_spans(text: str, fences):
    out = []
    for m in INLINE_RE.finditer(text):
        if any(a <= m.start() < b for a, b in fences):
            continue                                   # 围栏里的行内代码不算（已被剥掉）
        out.append((m.start(), m.end()))
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="")
    args = ap.parse_args()

    store = GardenStore(data_path("garden_json"), data_path("contents_json"))
    store.load()
    texts = ContentRepo(store).all_texts()

    index: dict[str, list] = defaultdict(list)
    for n in store.nodes:
        index[n.name].append(n)
    name_of = {n.id: n.name for n in store.nodes}

    rows = []
    total_occ = 0
    docs_with_links = 0
    true_link_pairs = 0                                 # extract_links（剥代码后）的条目数，用于交叉对账

    for nid, text in sorted(texts.items()):
        if "[[" not in text:
            continue
        fences = fence_spans(text)
        inlines = inline_spans(text, fences)
        doc_hit = False
        for m in LINK_RE.finditer(text):
            doc_hit = True
            total_occ += 1
            raw = m.group(1)
            target = raw.split("|", 1)[0].strip()       # markdown.js::inline 的 [[目标|别名]] 口径
            in_fence = any(a <= m.start() < b for a, b in fences)
            in_inline = any(a <= m.start() < b for a, b in inlines)
            hits = index.get(target, [])
            own = name_of.get(nid)
            rows.append({
                "node_id": nid,
                "node_name": own,
                "raw": raw,
                "target": target,
                "has_alias": "|" in raw,
                "pos": m.start(),
                "in_fence": in_fence,
                "in_inline": in_inline,
                "is_code_like": looks_like_code(target),
                "exists": bool(hits),
                "hit_count": len(hits),
                "hit_ids": [h.id for h in hits],
                "self_link": target == own,
            })
        if doc_hit:
            docs_with_links += 1
            true_link_pairs += len(extract_links(text))

    # 唯一目标维度的汇总
    by_target: dict[str, dict] = {}
    for r in rows:
        t = r["target"]
        rec = by_target.setdefault(t, {"target": t, "occurrences": 0, "sources": [],
                                       "exists": r["exists"], "hit_count": r["hit_count"],
                                       "hit_ids": r["hit_ids"]})
        rec["occurrences"] += 1
        rec["sources"].append({"id": r["node_id"], "name": r["node_name"],
                               "in_fence": r["in_fence"], "in_inline": r["in_inline"]})

    code_occ = [r for r in rows if r["in_fence"] or r["in_inline"]]
    real = [r for r in rows if not (r["in_fence"] or r["in_inline"])]
    missing = [r for r in real if not r["exists"]]
    multi = [r for r in real if r["hit_count"] > 1]
    self_links = [r for r in real if r["self_link"]]

    out = {
        "source": {"garden": str(data_path("garden_json")), "contents": str(data_path("contents_json"))},
        "nodes": len(store.nodes),
        "docs_scanned": len(texts),
        "docs_with_wikilink": docs_with_links,
        "total_occurrences": total_occ,
        "extract_links_total": true_link_pairs,
        "unique_targets": len(by_target),
        "counts": {
            "in_code_block": len(code_occ),
            "real_links": len(real),
            "missing_target": len(missing),
            "multi_target": len(multi),
            "self_link": len(self_links),
            "code_like_target": sum(1 for r in real if r["is_code_like"]),
            "with_alias": sum(1 for r in rows if r["has_alias"]),
        },
        "missing_list": [{"node_id": r["node_id"], "node_name": r["node_name"], "target": r["target"],
                          "code_like": r["is_code_like"]} for r in missing],
        "multi_list": [{"node_id": r["node_id"], "node_name": r["node_name"], "target": r["target"],
                        "hit_ids": r["hit_ids"], "hit_names": [name_of.get(i) for i in r["hit_ids"]]}
                       for r in multi],
        "self_list": [{"node_id": r["node_id"], "node_name": r["node_name"], "target": r["target"],
                       "hit_ids": r["hit_ids"]} for r in self_links],
        "code_block_list": [{"node_id": r["node_id"], "node_name": r["node_name"], "target": r["target"],
                             "in_fence": r["in_fence"], "in_inline": r["in_inline"], "pos": r["pos"]}
                            for r in code_occ],
        "unique_targets_detail": sorted(by_target.values(), key=lambda x: -x["occurrences"]),
        "missing_unique": sorted({r["target"] for r in missing}),
        "code_like_real": [{"node_id": r["node_id"], "node_name": r["node_name"], "target": r["target"],
                            "exists": r["exists"]} for r in real if r["is_code_like"]],
        "code_like_unique": sorted({r["target"] for r in real if r["is_code_like"]}),
        "multi_unique": sorted({r["target"] for r in multi}),
        "name_duplicates": {k: [h.id for h in v] for k, v in index.items() if len(v) > 1},
    }

    data = json.dumps(out, ensure_ascii=False, indent=2)
    if args.out:
        Path(args.out).write_text(data, encoding="utf-8")
        print("written: " + args.out, file=sys.stderr)
    else:
        print(data)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
