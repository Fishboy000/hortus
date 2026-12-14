#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""端到端冒烟：静态服务 + API 调用链。

- 静态资源：真实起 HTTP 服务，逐个请求确认可加载（ES Module 依赖同源 http）
- 只读链路：对当前数据跑 get_tree / get / search / tags（不写，允许全新检出的空库）
- 写入链路：在临时目录建库跑 create → save → 读回 → delete → 校验快照

用法：python tools/smoke_test.py
退出码：0 全过，1 有失败
"""

from __future__ import annotations

import sys
import tempfile
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.bootstrap import build                      # noqa: E402
from app.config import WEB_DIR                       # noqa: E402
from app.data.json_store import atomic_write, load_json  # noqa: E402
from app.data.repository import ContentRepo, GardenStore, NodeRepo  # noqa: E402
from app.platform.http_server import WebServer       # noqa: E402
from app.services.node_service import NodeService    # noqa: E402

ASSETS = [
    "/index.html",
    "/css/tokens.css",
    "/css/base.css",
    "/css/layout.css",
    "/css/content.css",
    "/css/panels.css",
    "/js/app.js",
    "/js/api.js",
    "/js/store.js",
    "/js/bus.js",
    "/js/textstat.js",
    "/js/ui.js",
    "/js/markdown.js",
    "/js/components/sidebar.js",
    "/js/components/wander.js",
    "/js/components/attachinline.js",
    "/js/components/editor.js",
    "/js/components/headcount.js",
    "/js/components/tagpanel.js",
    "/js/views/edit.js",
    "/css/attachments.css",
    "/css/filedrop.css",
    "/js/components/attachdrop.js",
    "/js/components/attmulti.js",
    "/css/attachinline.css",
    "/css/lightbox.css",
    "/css/attachaudit.css",
    "/js/lightbox.js",
    "/js/views/attachments.js",
    "/js/views/attachaudit-scan.js",
    "/js/views/attachaudit-rows.js",
    "/js/views/attachaudit.js",
]

failures: list[str] = []


def check(condition: bool, label: str, detail: str = "") -> None:
    mark = "OK  " if condition else "FAIL"
    print(f"  [{mark}] {label}{(' — ' + detail) if detail else ''}")
    if not condition:
        failures.append(label)


def check_http() -> None:
    print("[1] 静态服务")
    server = WebServer(WEB_DIR)
    url = server.start()
    base = url.rsplit("/", 1)[0]
    try:
        for path in ASSETS:
            try:
                with urllib.request.urlopen(base + path, timeout=5) as resp:
                    body = resp.read()
                    ctype = resp.headers.get("Content-Type", "")
                ok = resp.status == 200 and len(body) > 0
                # ES Module 必须带 JS MIME，否则浏览器拒绝执行
                if path.endswith(".js"):
                    ok = ok and "javascript" in ctype
                check(ok, path, f"{len(body)}B {ctype.split(';')[0]}")
            except Exception as exc:                   # noqa: BLE001
                check(False, path, str(exc))
    finally:
        server.stop()


def check_readonly(container) -> None:
    print("[2] 只读链路（当前数据）")
    tree = container.api._nodes.get_tree()
    check(tree.get("ok") is True, "nodes.get_tree 信封", f"ok={tree.get('ok')}")
    nodes = tree.get("data") or []
    check(isinstance(nodes, list), "nodes.get_tree 返回列表", f"{len(nodes)} 个")
    if nodes:
        first_id = nodes[0]["id"]
        detail = container.api._nodes.get({"id": first_id})
        data = detail.get("data") or {}
        check(detail.get("ok") is True, "nodes.get", data.get("node", {}).get("name", ""))
        check(isinstance(data.get("path"), list) and len(data["path"]) >= 1,
              "nodes.get 返回面包屑", f"{len(data.get('path') or [])} 级")
        check("content" in data, "nodes.get 返回正文")

    hits = container.api._search.query({"q": "的", "limit": 5})
    check(hits.get("ok") is True and isinstance(hits.get("data"), list)
          and (not nodes or len(hits["data"]) > 0),
          "search.query", f"{len(hits.get('data') or [])} 条")

    tags = container.api._tags.tree()
    check(tags.get("ok") is True, "tags.tree", f"{len(tags.get('data') or [])} 组")

    tree_tags = tags.get("data") or []
    if tree_tags:
        path = tree_tags[0]["path"]
        filtered = container.api._tags.filter({"tags": [path]})
        check(filtered.get("ok") is True and filtered["data"]["count"] > 0,
              "tags.filter", f"{path} → {filtered['data']['count']} 个")

    att = container.api._att
    counts = (att.count_map({}) or {}).get("data") or {}
    owned = [int(k) for k, v in (counts.get("counts") or {}).items() if v]
    check(att.count_map({}).get("ok") is True and (not nodes or bool(owned)),
          "attachments.count_map", f"{len(owned)} 个节点有附件")
    if owned:
        top = max(owned, key=lambda i: counts["counts"][str(i)])
        items = (att.list_all({"id": top, "recursive": False}) or {}).get("data") or {}
        check(len(items.get("items") or []) > 0,
              "attachments.list_all（按节点）", f"{top} → {len(items.get('items') or [])} 个")
        one = (items["items"][0])
        got = (att.of_node({"id": top}) or {}).get("data") or {}
        check(len(got.get("items") or []) == len(items["items"]),
              "attachments.of_node 与 list_all 一致", f"{len(got.get('items') or [])} 个")
        ref = (att.resolve({"ref": one.get("rel") or one.get("name")}) or {}).get("data") or {}
        check(ref.get("exists") is True, "attachments.resolve", ref.get("state", ""))
        outside = att.resolve({"ref": "../outside.jpg"})
        check(outside.get("ok") is False or outside.get("data", {}).get("exists") is False,
              "attachments.resolve 越界不认", str(outside.get("error", {}).get("code")
                                                 or outside.get("data", {}).get("state")))
    audit = (att.audit({"only_problems": True}) or {}).get("data") or {}
    check("states" in audit, "attachments.audit", f"记录 {audit.get('total')} · 磁盘 {audit.get('disk_files')}")
    # 装配检查：回收站恢复要靠这个钩子把归档的附件目录搬回原位，漏接线单测发现不了
    check(container.trash_service.dir_sync is not None,
          "TrashService 已挂附件目录钩子")

    err = container.api._nodes.get({"id": 99999999})
    check(err.get("ok") is False and err["error"]["code"] == "NODE_NOT_FOUND",
          "错误信封（不存在的节点）", err.get("error", {}).get("code", ""))


def check_write() -> None:
    print("[3] 写入链路（临时库）")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        garden = root / "garden.json"
        contents = root / "node_contents.json"
        atomic_write(garden, {"nodes": [], "trash": []})
        atomic_write(contents, {})

        store = GardenStore(garden, contents)
        store.load()
        svc = NodeService(NodeRepo(store), ContentRepo(store))

        folder = svc.create_node("冒烟文件夹", None, "folder")
        note = svc.create_node("冒烟笔记", folder["id"], "note")
        check(note["parent_id"] == folder["id"], "create（含父子关系）")

        svc.save_content(note["id"], "# 标题\n正文内容 ABC")
        detail = svc.get_detail(note["id"])
        check("正文内容 ABC" in detail["content"], "save_content → get_detail 读回")
        check(len(detail["path"]) == 2, "面包屑层级", f"{len(detail['path'])} 级")

        svc.update_node(note["id"], {"name": "改名后", "tags": ["情绪/正面"]})
        check(NodeRepo(store).get(note["id"]).name == "改名后", "update（改名 + 标签）")

        svc.delete_node(folder["id"])
        raw = load_json(garden)
        snap = (raw.get("trash") or [{}])[0]
        contents_in_snap = [i.get("content") or "" for i in snap.get("items", [])]
        check(snap.get("count") == 2, "删除子树快照条数", str(snap.get("count")))
        # 注意：列表的 in 是"元素相等"，正文是整段文本，必须用子串判断
        check(any("正文内容 ABC" in text for text in contents_in_snap),
              "子笔记正文进快照（不丢数据）")


def main() -> int:
    check_http()
    container = build()
    stats = container.stats
    print(f"  （当前数据：节点 {stats['nodes']}，正文 {stats['contents']}，标签 {stats['tags']}）")
    check_readonly(container)
    check_write()

    print()
    if failures:
        print(f"结论：FAIL —— {len(failures)} 项失败：{', '.join(failures)}")
        return 1
    print("结论：PASS —— 静态服务、只读链路、写入链路全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
