# -*- coding: utf-8 -*-
"""体检 3：正文里的附件引用，逐条过 AttachmentService.file_for。

链路完全照真实前端→后端：
  正文 ![alt](ref)  →  web/js/markdown.js（先剥 ``` 围栏）
                    →  web/js/markdown-media.js::normalizeRef
                    →  /attachment/...  →  app/services/attachment_service.py::file_for
normalizeRef 是 markdown-media.js 的原样移植（去反斜杠 / ./ / attachments 前缀）。
file_for 认 4 种写法：attachment://att_xxx / att_xxx / 相对路径 / 仅文件名，
返回 (路径, state)，state ∈ ok / relocated / ambiguous / missing。
只读：只 import 服务层，不写 data/，不搬不改任何文件。
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from app.config import CONFIG, data_path                 # noqa: E402
from app.data.repository import ContentRepo, GardenStore  # noqa: E402
from app.services.attachment_service import (             # noqa: E402
    AttachmentService, suffix_score, normalize_rel, MAX_CANDIDATES,
)
from app.core.linktext import FENCE_RE, INLINE_RE          # noqa: E402

IMG_RE = re.compile(r"!\[([^\]]*)\]\(([^)\s]+)\)")        # markdown.js::inline 的图片规则
ATT_URL_RE = re.compile(r"attachment://(att_[A-Za-z0-9]+)")
BARE_ID_RE = re.compile(r"\batt_[A-Za-z0-9]+\b")
BARE_ID_FULL = re.compile(r"^att_[A-Za-z0-9]+$")
REMOTE_RE = re.compile(r"^(https?:)?//", re.I)


def normalize_ref(ref: str) -> str:
    """web/js/markdown-media.js::normalizeRef 的原样移植。"""
    out = (ref or "").strip().replace("\\", "/")
    if out.startswith("./"):
        out = out[2:]
    if out.startswith("attachments/"):
        out = out[len("attachments/"):]
    return out


def form_of(ref: str) -> str:
    """按前端 imageSrc 的分派 + 后端 file_for 的分支判写法。"""
    if REMOTE_RE.match(ref):
        return "0-remote(外部直连)"
    if ref.startswith("attachment://"):
        return "1-attachment://att_xxx"
    if BARE_ID_FULL.match(ref):
        return "2-裸 id att_xxx"
    if "/" in ref:
        return "3-相对路径"
    return "4-仅文件名"


def is_absolute_like(ref: str) -> bool:
    return bool(re.match(r"^[A-Za-z]:", ref)) or ref.startswith("/")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="")
    args = ap.parse_args()

    store = GardenStore(data_path("garden_json"), data_path("contents_json"))
    store.load()
    texts = ContentRepo(store).all_texts()
    svc = AttachmentService(store, CONFIG["attachments_dir"])
    root = svc.root
    by_id = svc.index_by_id()
    name_of = {n.id: n.name for n in store.nodes}

    refs_seen: list[dict] = []
    fenced_refs: list[dict] = []
    mentions: list[dict] = []

    for nid, text in sorted(texts.items()):
        if not text:
            continue
        fences = [(m.start(), m.end()) for m in FENCE_RE.finditer(text)]
        inlines = [(m.start(), m.end()) for m in INLINE_RE.finditer(text)]
        found: dict[str, dict] = {}

        def add(raw: str, kind: str) -> None:
            pos = text.find(raw)
            in_fence = any(a <= pos < b for a, b in fences) if pos >= 0 else False
            in_inline = any(a <= pos < b for a, b in inlines) if pos >= 0 else False
            rec = found.setdefault(raw, {"raw": raw, "kind": kind, "count": 0,
                                         "in_fence": in_fence, "in_inline": in_inline})
            rec["count"] += 1

        for m in IMG_RE.finditer(text):
            add(m.group(2), "image")
        for m in ATT_URL_RE.finditer(text):
            add("attachment://" + m.group(1), "attachment-url")
        for m in BARE_ID_RE.finditer(text):
            if not any(m.group(0) in r for r in found):
                add(m.group(0), "bare-id")

        for raw, rec in found.items():
            # 只有 ![](ref) 才会真的走 imageSrc → /attachment/*，其余只是正文里"提到"
            scope = "image" if rec["kind"] == "image" else "text-mention"
            row = {"node_id": nid, "node_name": name_of.get(nid), "raw_ref": raw,
                   "kind": rec["kind"], "scope": scope, "count": rec["count"],
                   "in_fence": rec["in_fence"], "in_inline": rec["in_inline"]}
            if rec["in_fence"]:
                fenced_refs.append(row)          # 代码块里的示例，渲染器不解析（见 md-render.md）
                continue
            norm = normalize_ref(raw)
            if scope == "text-mention":
                mentions.append({**row, "normalized": norm, "form": form_of(norm)})
                continue
            path, state = svc.file_for(norm)
            base = norm.rsplit("/", 1)[-1]
            hits = svc.by_name().get(base) or []
            entry = None
            if norm.startswith("attachment://"):
                entry = by_id.get(norm[len("attachment://"):])
            elif BARE_ID_FULL.match(norm):
                entry = by_id.get(norm)
            row.update({
                "normalized": norm,
                "form": form_of(norm),
                "state": state,
                "resolved": str(path.relative_to(root.resolve()).as_posix()) if path else "",
                "recorded_rel": normalize_rel((entry or {}).get("relative_path", "")) if entry else norm,
                "entry_id": (entry or {}).get("id", ""),
                "candidates": [],
                "n_candidates": len(hits),
                "absolute_like": is_absolute_like(norm),
                "has_dotdot": ".." in norm,
            })
            if len(hits) > 1:
                ranked = sorted(hits, key=lambda p: (-suffix_score(norm, p), p))
                row["candidates"] = ranked[:MAX_CANDIDATES]
            refs_seen.append(row)

    by_form_state: dict[str, dict] = {}
    for r in refs_seen:
        slot = by_form_state.setdefault(r["form"], {"form": r["form"], "total": 0, "states": {}})
        slot["total"] += 1
        slot["states"][r["state"]] = slot["states"].get(r["state"], 0) + 1

    out = {
        "source": {"root": str(root), "root_exists": root.is_dir(),
                   "contents": str(data_path("contents_json"))},
        "disk_files": len(svc.by_name()) and sum(len(v) for v in svc.by_name().values()),
        "attachment_records": len(svc.entries()),
        "docs_scanned": len(texts),
        "refs_total": len(refs_seen),
        "refs_by_kind": {k: sum(1 for r in refs_seen if r["kind"] == k) for k in ("image", "attachment-url", "bare-id")},
        "by_form": sorted(by_form_state.values(), key=lambda x: x["form"]),
        "missing": [r for r in refs_seen if r["state"] == "missing"],
        "ambiguous": [r for r in refs_seen if r["state"] == "ambiguous"],
        "relocated": [r for r in refs_seen if r["state"] == "relocated"],
        "ok": [r for r in refs_seen if r["state"] == "ok"],
        "remote": [r for r in refs_seen if r["form"].startswith("0-")],
        "absolute_like": [r for r in refs_seen if r["absolute_like"] or r["has_dotdot"]],
        "fenced_refs": fenced_refs,
        "text_mentions": mentions,
        "all": refs_seen,
    }

    data = __import__("json").dumps(out, ensure_ascii=False, indent=2)
    if args.out:
        Path(args.out).write_text(data, encoding="utf-8")
        print("written: " + args.out, file=sys.stderr)
    else:
        print(data)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
