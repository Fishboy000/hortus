"""白板关系 · 真实库只读回放 + 真实装配写链路（临时库）。用完即删。

用法：.venv/Scripts/python.exe tools/_wb_refs_check.py
"""
from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.bootstrap import build                                   # noqa: E402
from app.data.json_store import atomic_write                     # noqa: E402
from app.data.repository import ContentRepo, GardenStore, NodeRepo  # noqa: E402
from app.services.attachment_dir_sync import AttachmentDirSync   # noqa: E402
from app.services.attachment_maintenance import AttachmentMaintenance  # noqa: E402
from app.services.attachment_ops import AttachmentOps            # noqa: E402
from app.services.attachment_refs import AttachmentRefs          # noqa: E402
from app.services.attachment_service import AttachmentService    # noqa: E402
from app.services.node_service import NodeService                # noqa: E402
from app.services.search_service import SearchService            # noqa: E402

fails: list[str] = []


def check(cond: bool, label: str, detail: str = "") -> None:
    print(("  [OK  ] " if cond else "  [FAIL] ") + label + (f" — {detail}" if detail else ""))
    if not cond:
        fails.append(label)


def check_real() -> None:
    print("[1] 真实库只读：搜索 / 引用提示")
    c = build()
    api = c.api
    texts = c.attachment_service.canvas_texts()
    boards = [(nid, text) for nid, text in texts.items() if text.strip()]
    check(bool(boards), "读到白板文字", f"{len(boards)} 块挂到了节点上")

    if boards:
        nid, text = max(boards, key=lambda kv: len(kv[1]))
        flat = " ".join(text.replace("\n", " ").split())
        q = flat[:6] if flat else ""
        hits = (api._search.query({"q": q}) or {}).get("data") or []
        board_hits = [h for h in hits if h.get("matched_in") == "whiteboard"]
        check(bool(board_hits), f"搜索白板里的字（{q}）命中", f"{len(board_hits)} 条")
        check(any(h.get("id") == nid for h in board_hits), "挂到归属节点", str(nid))
        check(all(h.get("snippet") for h in board_hits), "白板命中有片段",
              (board_hits or [{}])[0].get("snippet", "")[:20])

    plain = (api._search.query({"q": "的"}) or {}).get("data") or []
    check(len(plain) > 0, "普通正文搜索仍有结果", f"{len(plain)} 条")
    check(all(h.get("matched_in") != "whiteboard" or h.get("snippet") for h in plain),
          "混合结果里白板条目都说得清来源")

    boards = c.attachment_service.canvas_boards()
    named = [b for b in boards if b.get("name")]
    check(bool(named), "白板按块列出（带板名）", f"{len(boards)} 块")
    if named:
        bname = named[0]["name"]
        res2 = (api._search.query({"q": bname}) or {}).get("data") or []
        got = [h for h in res2 if h.get("matched_in") == "whiteboard"
               and h.get("board_name") == bname]
        check(bool(got), f"搜板名「{bname}」能搜到这块板", f"{len(got)} 条")
        check(all(h.get("score") == 2 for h in got), "板名命中按名称级排序",
              str((got or [{}])[0].get("score")))
        check(all(h.get("id") == named[0]["node_id"] for h in got), "仍定位到归属节点",
              str(named[0]["node_id"]))

    entries = c.attachment_service.entries()
    boards_with_atts = [
        e for e in entries
        if str(e.get("relative_path") or "").lower().endswith(".canvas")
        and (e.get("attachment_ids") or [])
    ]
    if boards_with_atts:
        board = boards_with_atts[0]
        aid = (board.get("attachment_ids") or [])[0]
        res = (api._att.references({"id": aid}) or {}).get("data") or {}
        items = res.get("items") or []
        via = [r for r in items if r.get("via") == "whiteboard"]
        check(bool(via), "删除附件的引用清单含白板", f"{len(items)} 处引用")
        check(any(r.get("att_id") == board.get("id") for r in via),
              "白板行带板 id 与名字", (via or [{}])[0].get("att_name", ""))
    else:
        print("  [SKIP] 真实库没有「白板引用了附件」的样本")


def make_kit(tmp: Path):
    root = tmp
    att = root / "attachments"
    att.mkdir()
    atomic_write(root / "garden.json", {"nodes": [
        {"id": 1, "name": "甲", "parent_id": None, "type": "note", "order": 1,
         "attachment_ids": [], "referenced_node_ids": []},
        {"id": 2, "name": "李四", "parent_id": 1, "type": "note", "order": 1,
         "attachment_ids": [], "referenced_node_ids": []},
    ], "attachments": []})
    atomic_write(root / "node_contents.json", {})
    store = GardenStore(root / "garden.json", root / "node_contents.json")
    store.load()
    svc = AttachmentService(store, att, root / "attachments.index.json", {".trash"})
    maint = AttachmentMaintenance(svc)
    ops = AttachmentOps(store, svc, maint, {"deny_suffixes": ["exe"], "dup": "({n})"})
    refs = AttachmentRefs(store, svc)
    sync = AttachmentDirSync(store, att, {"dup": "({n})"}, svc.refresh)
    nodes = NodeService(NodeRepo(store), ContentRepo(store), sync)
    search = SearchService(NodeRepo(store), ContentRepo(store), svc)
    (att / "甲/李四").mkdir(parents=True)
    (att / "甲/李四/图.png").write_bytes(b"png")
    canvas = {"nodes": [
        {"id": "t1", "type": "text", "text": "白板里写着雪线高度"},
        {"id": "f1", "type": "file", "file": "甲/李四.md", "x": 0, "y": 0,
         "width": 200, "height": 100},
        {"id": "f2", "type": "file", "file": "甲/李四/图.png", "x": 0, "y": 0,
         "width": 200, "height": 100},
    ], "edges": []}
    (att / "甲/白板.canvas").write_text(json.dumps(canvas, ensure_ascii=False, indent=2),
                                        encoding="utf-8")
    store.raw["attachments"] += [
        {"id": "att_img", "relative_path": "甲/李四/图.png", "original_name": "图.png",
         "node_id": 2, "backups": [], "attachment_ids": [], "referenced_node_ids": []},
        {"id": "att_board", "relative_path": "甲/白板.canvas", "original_name": "白板.canvas",
         "node_id": 1, "backups": [], "attachment_ids": ["att_img"],
         "referenced_node_ids": [2]},
    ]
    store.invalidate()
    maint.rebuild()
    return {"store": store, "att": att, "svc": svc, "refs": refs, "nodes": nodes,
            "search": search}


def check_flow() -> None:
    print("[2] 临时库写链路：搜索 / 改名补链 / 删除清理")
    with tempfile.TemporaryDirectory() as tmp:
        kit = make_kit(Path(tmp))
        att, nodes, search, refs = kit["att"], kit["nodes"], kit["search"], kit["refs"]

        hits = search.query("雪线高度")
        check(len(hits) == 1 and hits[0]["matched_in"] == "whiteboard",
              "白板文字命中归属节点", f"{len(hits)} 条")

        found = refs.locations_of("att_img")
        check([r.get("via") for r in found] == ["whiteboard"], "引用清单含白板",
              str(found[:1]))

        nodes.update_node(2, {"name": "王五"})
        text = (att / "甲/白板.canvas").read_text(encoding="utf-8")
        check("甲/王五.md" in text and "甲/王五/图.png" in text,
              "改名后画布两处路径都换了", text[:0])
        check((att / "甲/王五/图.png").is_file() and not (att / "甲/李四").exists(),
              "附件目录真搬走了")

        nodes.delete_node(2)
        boards = [e for e in kit["store"].raw["attachments"] if e.get("id") == "att_board"]
        check(boards and boards[0].get("referenced_node_ids") == [],
              "删节点后白板记录的引用清空", str((boards or [{}])[0].get("referenced_node_ids")))

        after = search.query("雪线高度")
        check(len(after) == 1, "白板搜索在节点删除后不崩", f"{len(after)} 条")


def main() -> int:
    check_real()
    check_flow()
    print()
    if fails:
        print(f"结论：FAIL —— {len(fails)} 项：{', '.join(fails)}")
        return 1
    print("结论：PASS —— 真实库只读 + 临时库写链路全过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
