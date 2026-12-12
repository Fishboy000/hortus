# -*- coding: utf-8 -*-
"""引用写操作的边界探针：沙箱里造数据，逐条跑边界用例，只打印结果不做断言。

用法：.venv/Scripts/python.exe tools/_rf_edge_probe.py
"""
from __future__ import annotations

import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.data.json_store import atomic_write            # noqa: E402
from app.data.repository import GardenStore             # noqa: E402
from app.errors import AppError                         # noqa: E402
from app.services.attachment_maintenance import AttachmentMaintenance   # noqa: E402
from app.services.attachment_ops import AttachmentOps   # noqa: E402
from app.services.attachment_refs import AttachmentRefs  # noqa: E402
from app.services.attachment_service import AttachmentService  # noqa: E402
from app.services.node_service import NodeService       # noqa: E402


def show(title, fn):
    try:
        print(f"  {title}: {fn()}")
    except AppError as exc:
        print(f"  {title}: AppError {exc.code} / {exc}")
    except Exception as exc:                            # noqa: BLE001
        print(f"  {title}: {type(exc).__name__} / {exc}")


def main() -> int:
    tmp = tempfile.TemporaryDirectory()
    root = Path(tmp.name)
    att = root / "attachments"
    att.mkdir()
    atomic_write(root / "garden.json", {"nodes": [], "attachments": []})
    atomic_write(root / "node_contents.json", {})
    store = GardenStore(root / "garden.json", root / "node_contents.json")
    store.load()
    svc = AttachmentService(store, att, root / "attachments.index.json", {".trash"})
    maint = AttachmentMaintenance(svc)
    ops = AttachmentOps(store, svc, maint, {"dup": "({n})", "open_gap": 0.0})
    refs = AttachmentRefs(store, svc)

    def add_node(nid, name, **kw):
        store.raw["nodes"].append({"id": nid, "name": name, "parent_id": None,
                                   "type": "note", "order": nid,
                                   "attachment_ids": kw.get("attachment_ids", [])})
        store.invalidate()

    def mkfile(rel, text="x"):
        p = att / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
        return p

    def add_entry(aid, rel, node_id=None, source_node_id=None):
        store.raw.setdefault("attachments", []).append(
            {"id": aid, "original_name": rel.split("/")[-1], "node_id": node_id,
             "source_node_id": source_node_id, "relative_path": rel, "backups": []})

    def names_of(nid):
        return [(i["name"], i["is_ref"]) for i in svc.node_attachments(nid)]

    add_node(1, "甲")
    add_node(2, "乙")
    add_node(3, "丙")
    mkfile("甲/a.txt")
    add_entry("att_a", "甲/a.txt", node_id=1)

    print("\n[1] 引用 / 主归属 的基本口径")
    show("初始 甲", lambda: names_of(1))
    show("add att_a -> 乙", lambda: refs.add("att_a", 2))
    show("甲 / 乙", lambda: (names_of(1), names_of(2)))
    show("count_map", lambda: svc.count_map())

    print("\n[2] 把自己主归属的附件「再引用」到自己")
    show("add att_a -> 甲", lambda: refs.add("att_a", 1))
    show("甲的 attachment_ids", lambda: store.raw["nodes"][0]["attachment_ids"])
    show("甲 视图", lambda: names_of(1))

    print("\n[3] 在「主归属节点」上移除引用（前端正常不会给这个入口）")
    show("remove att_a @甲", lambda: refs.remove("att_a", 1))
    show("甲 视图（记录 node_id 兜底）", lambda: names_of(1))
    show("甲 的 attachment_ids", lambda: store.raw["nodes"][0]["attachment_ids"])
    show("乙 视图仍在", lambda: names_of(2))

    print("\n[4] attachment_ids 里出现重复 id（脏数据）")
    store.raw["nodes"][1]["attachment_ids"] = ["att_a", "att_a"]
    store.invalidate()
    show("乙 视图", lambda: names_of(2))
    show("remove att_a @乙", lambda: refs.remove("att_a", 2))
    show("乙 视图（应只剩空）", lambda: names_of(2))
    show("乙 的 attachment_ids", lambda: store.raw["nodes"][1]["attachment_ids"])

    print("\n[5] 带空白的 id")
    show("add ' att_a ' -> 丙", lambda: refs.add(" att_a ", 3))
    show("丙 的 attachment_ids", lambda: store.raw["nodes"][2]["attachment_ids"])
    show("丙 视图（能不能看到）", lambda: names_of(3))
    show("remove ' att_a ' @丙", lambda: refs.remove(" att_a ", 3))
    store.raw["nodes"][2]["attachment_ids"] = []
    store.invalidate()

    print("\n[6] 空 / 非法参数")
    show("add '' -> 丙", lambda: refs.add("", 3))
    show("add att_a -> 999", lambda: refs.add("att_a", 999))
    show("add att_nope -> 丙", lambda: refs.add("att_nope", 3))
    show("remove att_nope @丙", lambda: refs.remove("att_nope", 3))
    show("丙 视图", lambda: names_of(3))

    print("\n[7] 移动「被别人引用的原件」：引用会不会被清掉")
    refs.add("att_a", 2)
    refs.add("att_a", 3)
    show("移动前：甲/乙/丙", lambda: (names_of(1), names_of(2), names_of(3)))
    show("ops.move(att_a -> 丙, relocate)", lambda: ops.move("att_a", 3, "relocate"))
    show("移动后：甲/乙/丙", lambda: (names_of(1), names_of(2), names_of(3)))
    show("文件在丙目录", lambda: sorted(p.name for p in (att / "丙").glob("*")) if (att / "丙").is_dir() else "无")

    print("\n[8] 重命名「被引用的原件」：各处名字是否同步")
    show("ops.rename(att_a -> a2.txt)", lambda: ops.rename("att_a", "a2.txt"))
    show("乙 视图", lambda: names_of(2))
    show("丙 视图", lambda: names_of(3))

    print("\n[9] 删除原件：引用方是否被清理")
    show("ops.delete(att_a)", lambda: ops.delete("att_a"))
    show("乙/丙 视图", lambda: (names_of(2), names_of(3)))
    show("记录数", lambda: len(svc.entries()))

    print("\n[10] 删除「持有附件的节点」：引用方会怎样")
    mkfile("甲/b.txt")
    add_entry("att_b", "甲/b.txt", node_id=1)
    store.raw["nodes"][0]["attachment_ids"] = ["att_b"]
    store.invalidate()
    show("add att_b -> 乙", lambda: refs.add("att_b", 2))
    show("删 甲 之前：乙 视图", lambda: names_of(2))
    from app.data.repository import ContentRepo, NodeRepo       # noqa: PLC0415
    from app.services.node_service import NodeService          # noqa: PLC0415
    svc_nodes = NodeService(NodeRepo(store), ContentRepo(store))
    show("delete_node(甲)", lambda: svc_nodes.delete_node(1))
    show("乙 视图（甲没了）", lambda: names_of(2))
    show("记录里 att_b 的 node_id", lambda: store.raw["attachments"][-1].get("node_id"))
    show("count_map", lambda: svc.count_map())
    show("全库视图", lambda: [(i["name"], i["node_name"], i["is_ref"]) for i in svc.list_all(None)])

    tmp.cleanup()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
