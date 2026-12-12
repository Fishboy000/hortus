# -*- coding: utf-8 -*-
"""体检 5 的交叉验证：用 Python 独立复算 rightpanel.js::extractToc 的规则，
再与 audit_toc.js（跑真实 JS）的结果逐条比对，两边一致才采信。

复算规则（照 rightpanel.js::extractToc 的原文）：
  逐行；行首 ``` 开头 → 翻转 inFence 并跳过；inFence 为真 → 跳过；
  否则匹配 ^(#{1,3})\s+(.*) → 记 (level, text)。
只读。
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from app.config import data_path                      # noqa: E402
from app.data.repository import ContentRepo, GardenStore  # noqa: E402

HEAD = re.compile(r"^(#{1,3})\s+(.*)")


def extract_toc(text: str):
    toc = []
    in_fence = False
    for line in str(text or "").split("\n"):
        trimmed = line.strip()
        if trimmed.startswith("```"):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        m = HEAD.match(trimmed)
        if m:
            toc.append({"level": len(m.group(1)), "text": m.group(2).strip()})
    return toc


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--js", nargs="+", required=True, help="audit_toc.js 产出的 JSON")
    ap.add_argument("--out", default="")
    args = ap.parse_args()

    store = GardenStore(data_path("garden_json"), data_path("contents_json"))
    store.load()
    texts = ContentRepo(store).all_texts()
    name_of = {n.id: n.name for n in store.nodes}

    rows = []
    for js_file in args.js:
        data = json.loads(Path(js_file).read_text(encoding="utf-8"))
        for r in data["results"]:
            py = extract_toc(texts.get(r["id"], ""))
            js_items = r["toc_items"]
            same = (len(py) == len(js_items)
                    and all(a["level"] == b["level"] and a["text"] == b["text"]
                            for a, b in zip(py, js_items)))
            rows.append({"id": r["id"], "name": name_of.get(r["id"], r["name"]),
                         "js_toc": r["toc_count"], "py_toc": len(py),
                         "identical": same,
                         "rendered_headings": r["rendered_heading_count"],
                         "raw_headings": r["raw_heading_count"],
                         "headings_in_fence": len(r["headings_inside_fence"]),
                         "toc_equals_rendered": r["toc_count"] == r["rendered_heading_count"],
                         "toc_plus_fenced_equals_raw":
                             r["toc_count"] + len(r["headings_inside_fence"]) == r["raw_heading_count"]})
    out = {"source": args.js, "rows": rows,
           "all_identical": all(r["identical"] for r in rows),
           "all_toc_equals_rendered": all(r["toc_equals_rendered"] for r in rows),
           "all_arithmetic_ok": all(r["toc_plus_fenced_equals_raw"] for r in rows)}
    data = json.dumps(out, ensure_ascii=False, indent=2)
    if args.out:
        Path(args.out).write_text(data, encoding="utf-8")
        print("written: " + args.out, file=sys.stderr)
    else:
        print(data)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
