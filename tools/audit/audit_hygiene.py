# -*- coding: utf-8 -*-
"""体检 4：数据卫生。空节点 / 重名 / 孤儿 / 超长正文 / 同层 order 重复。

判据：
  - 节点与正文一律走 app.data.repository（GardenStore / ContentRepo），不直接读 JSON；
  - 子节点关系用 app.core.tree.build_children_map（与程序同一口径）；
  - 「空节点」= 正文去掉空白后为空 且 没有任何子节点。
只读。
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from app.config import data_path                       # noqa: E402
from app.data.repository import ContentRepo, GardenStore  # noqa: E402
from app.core.tree import build_children_map, build_index  # noqa: E402

LONG_TEXT = 20000


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="")
    args = ap.parse_args()

    store = GardenStore(data_path("garden_json"), data_path("contents_json"))
    store.load()
    nodes = store.nodes
    texts = ContentRepo(store).all_texts()
    index = build_index(nodes)
    kids = build_children_map(nodes)

    # 0) 正文键与节点 id 的对账（contents 里有没有非节点键 / 孤儿正文）
    content_keys = set(store.contents.keys())
    non_numeric = sorted(k for k in content_keys if not str(k).lstrip("-").isdigit())
    orphan_contents = sorted(int(k) for k in content_keys
                             if str(k).lstrip("-").isdigit() and int(k) not in index)

    # 1) 空节点：无正文且无子项
    empty = []
    for n in sorted(nodes, key=lambda x: x.id):
        body = (texts.get(n.id) or "").strip()
        if not body and not kids.get(n.id):
            empty.append({"id": n.id, "name": n.name, "type": n.type,
                          "parent_id": n.parent_id, "order": n.order})
    # 有子项但无正文的（多为目录，不算空节点，仅计数备查）
    no_text_with_kids = [{"id": n.id, "name": n.name, "kids": len(kids.get(n.id) or [])}
                         for n in sorted(nodes, key=lambda x: x.id)
                         if not (texts.get(n.id) or "").strip() and kids.get(n.id)]

    # 2) 重名节点
    by_name: dict[str, list] = defaultdict(list)
    for n in nodes:
        by_name[n.name].append(n)
    dup_names = {}
    for name, group in sorted(by_name.items()):
        if len(group) > 1:
            dup_names[name] = [{"id": g.id, "type": g.type, "parent_id": g.parent_id,
                                "order": g.order, "chars": len(texts.get(g.id) or "")}
                               for g in sorted(group, key=lambda x: x.id)]

    # 3) 孤儿：parent_id 指向不存在的节点
    orphans = []
    for n in sorted(nodes, key=lambda x: x.id):
        if n.parent_id is None:
            continue
        if n.parent_id not in index:
            orphans.append({"id": n.id, "name": n.name, "parent_id": n.parent_id,
                            "type": n.type, "chars": len(texts.get(n.id) or "")})
    roots = [n.id for n in nodes if n.parent_id is None]

    # 4) 正文超 2 万字
    long_texts = sorted(({"id": n.id, "name": n.name, "chars": len(texts.get(n.id) or "")}
                         for n in nodes if len(texts.get(n.id) or "") > LONG_TEXT),
                        key=lambda x: -x["chars"])
    max_len = max((len(v) for v in texts.values()), default=0)
    max_nodes = [{"id": k, "name": index[k].name if k in index else "", "chars": len(v)}
                 for k, v in texts.items() if len(v) == max_len]

    # 5) 同层 order 重复
    dup_order = []
    for parent, group in kids.items():
        cnt = Counter(g.order for g in group)
        for order, c in sorted(cnt.items()):
            if c > 1:
                dup_order.append({"parent_id": parent,
                                  "parent_name": index[parent].name if parent in index else None,
                                  "order": order, "count": c,
                                  "ids": sorted(g.id for g in group if g.order == order),
                                  "names": [g.name for g in sorted(group, key=lambda x: x.id)
                                            if g.order == order]})
    root_cnt = Counter(n.order for n in nodes if n.parent_id is None)
    root_dup = [{"parent_id": None, "parent_name": None, "order": o, "count": c,
                 "ids": sorted(n.id for n in nodes if n.parent_id is None and n.order == o),
                 "names": [n.name for n in sorted(nodes, key=lambda x: x.id)
                           if n.parent_id is None and n.order == o]}
                for o, c in sorted(root_cnt.items()) if c > 1]

    out = {
        "source": {"garden": str(data_path("garden_json")), "contents": str(data_path("contents_json"))},
        "nodes": len(nodes),
        "contents_records": len(store.contents),
        "contents_mapped_to_nodes": len(texts),
        "folders": sum(1 for n in nodes if n.type == "folder"),
        "notes": sum(1 for n in nodes if n.type == "note"),
        "empty_nodes": {"count": len(empty), "items": empty},
        "no_text_but_has_kids": {"count": len(no_text_with_kids), "items": no_text_with_kids},
        "duplicate_names": {"groups": len(dup_names),
                            "nodes_involved": sum(len(v) for v in dup_names.values()),
                            "detail": dup_names},
        "orphan_nodes": {"count": len(orphans), "items": orphans},
        "root_nodes": {"count": len(roots), "ids": sorted(roots)},
        "long_texts": {"threshold": LONG_TEXT, "count": len(long_texts), "items": long_texts,
                       "max_chars": max_len, "max_nodes": max_nodes},
        "duplicate_order": {"count": len(dup_order) + len(root_dup),
                            "under_parents": dup_order, "at_root": root_dup},
        "content_keys_non_numeric": non_numeric,
        "content_keys_without_node": orphan_contents,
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
