"""白板 `.canvas` 的关系口径（纯函数，无 IO）。

白板是「挂在节点下的一个附件」，引用存在附件记录的 `referenced_node_ids` /
`attachment_ids` 上（字段名与节点同名）。但全库的关系类功能（搜索 / 反链 / 图谱 /
删除附件前的引用提示 / 删除节点的悬空清理）都以 `store.nodes` 为数据源，
看不见附件记录里的这两栏 —— 本模块把「怎么读白板里的关系」收成一份纯口径，
让各处共用，避免每个调用方各写一套。

⛔ 这里不做磁盘读写：谁读文件谁负责（`app/data/attachment_canvas.py`）。
"""
from __future__ import annotations

import json
from pathlib import PurePosixPath

CANVAS_SUFFIX = ".canvas"
TEXT_KINDS = ("text", "file", "link", "group")


def is_canvas(entry: dict | None) -> bool:
    """记录是不是一块白板：只认 relative_path 后缀（不认 id / 名字）。"""
    rel = ((entry or {}).get("relative_path") or "").replace("\\", "/")
    return rel.lower().endswith(CANVAS_SUFFIX)


def parse(raw: str) -> dict | None:
    """解析画布原文；坏的 / 不是 JSON Canvas 形状的返回 None（调用方按「没有」处理）。"""
    try:
        data = json.loads(raw or "")
    except (TypeError, ValueError):
        return None
    if not isinstance(data, dict) or not isinstance(data.get("nodes"), list):
        return None
    return data


def text_of(data: dict | None) -> str:
    """画布里可被搜索的文字：文本卡的正文、各种卡的标题、文件 / 网页地址。

    只收字符串字段，坏类型一律跳过——手改过的画布不该让搜索整条崩掉。
    """
    if not data:
        return ""
    parts: list[str] = []
    for node in data.get("nodes") or []:
        parts.extend(_texts_of_node(node))
    return "\n".join(parts)


def _texts_of_node(node) -> list[str]:
    """一块卡贡献的几段文字（`text` / `label` / `file` / `url` 里非空的那几个）。"""
    if not isinstance(node, dict):
        return []
    out = []
    for key in ("text", "label", "file", "url"):
        value = node.get(key)
        if isinstance(value, str) and value.strip():
            out.append(value.strip())
    return out


def file_ref(node: dict) -> str:
    """画布里 `type=file` 卡的相对路径（没写就是空串）。"""
    value = node.get("file")
    return value if isinstance(value, str) else ""


def note_name(ref: str) -> str:
    """file 卡路径的末段（去掉 .md），给「这是哪篇笔记」的人话展示用。"""
    name = PurePosixPath((ref or "").replace("\\", "/")).name
    return name[:-3] if name.lower().endswith(".md") else name


def plain_name(name: str) -> str:
    """附件名去掉已知后缀：白板「未命名白板.canvas」在提示里就叫「未命名白板」。

    只认 `.canvas` / `.md` 两个——其它后缀是用户文件名的组成部分，不该吞掉。
    """
    value = name or ""
    lower = value.lower()
    for suffix in (CANVAS_SUFFIX, ".md"):
        if lower.endswith(suffix):
            return value[:-len(suffix)]
    return value


def ref_sources(nodes: list, entries: list, att_ids: set) -> list[dict]:
    """谁引用了这些附件：节点侧（`attachment_ids`）+ 白板侧（画布里的 `file` 卡）。

    返回 [{node_id, node_name, count, via, att_id, att_name}]：
    - `via='node'` 是普通节点的显式引用（既有口径，主归属节点不算）；
    - `via='whiteboard'` 是某块白板里画了这条附件，`att_id` / `att_name` 是那块板，
      `node_id` 是白板的归属节点（归属已删时为 None）。

    白板把自己也列进来时要排除自己（删这块板时不该说「这块板引用了它」）。
    """
    wanted = {a for a in (att_ids or set()) if a}
    if not wanted:
        return []
    ctx = {"wanted": wanted, "names": {n.id: (n.name or "") for n in nodes},
           "owners": _owners(entries, wanted)}
    rows = _rows(nodes, entries, ctx)
    rows.sort(key=lambda r: ((r.get("node_name") or "").lower(),
                             (r.get("att_name") or "").lower()))
    return rows


def _owners(entries: list, wanted: set) -> set:
    """这些附件的「主归属节点」：算原件在那儿，不列成引用方。"""
    out = set()
    for entry in entries:
        if entry.get("id") in wanted:
            out.add(entry.get("node_id") or entry.get("source_node_id"))
    return out


def _rows(nodes: list, entries: list, ctx: dict) -> list:
    """节点侧 + 白板侧的引用行（空行已滤掉）。`ctx` 带 `wanted` / `names` / `owners`。"""
    out = []
    for node in nodes:
        row = _node_row(node, ctx)
        if row:
            out.append(row)
    for entry in entries:
        row = _whiteboard_row(entry, ctx)
        if row:
            out.append(row)
    return out


def _node_row(node, ctx: dict) -> dict | None:
    """普通节点的一条引用记录；主归属节点算「原件在这儿」而不是「引用方」。"""
    hit = [a for a in (node.attachment_ids or []) if a in ctx["wanted"]]
    if not hit or node.id in ctx["owners"]:
        return None
    return {"node_id": node.id, "node_name": ctx["names"].get(node.id, ""),
            "count": len(hit), "via": "node", "att_id": "", "att_name": ""}


def _whiteboard_row(entry, ctx: dict) -> dict | None:
    """某块白板引用了这些附件的一条记录；板自己不会被当成「引用方」。"""
    if not is_canvas(entry) or entry.get("id") in ctx["wanted"]:
        return None
    hit = [a for a in (entry.get("attachment_ids") or []) if a in ctx["wanted"]]
    if not hit:
        return None
    owner_id = _owner_id(entry)
    return {"node_id": owner_id, "node_name": ctx["names"].get(owner_id, ""),
            "count": len(hit), "via": "whiteboard",
            "att_id": entry.get("id") or "",
            "att_name": plain_name(entry.get("original_name") or "")}


def _owner_id(entry: dict) -> int | None:
    """白板记录挂在哪篇笔记下（老记录只有 `source_node_id`）。"""
    owner = entry.get("node_id") or entry.get("source_node_id")
    return int(owner) if owner is not None else None


def prune(entries: list, removed_ids: set) -> bool:
    """从所有白板记录的 `referenced_node_ids` 里摘掉已删除的节点 id。

    只改记录、不碰 `.canvas` 文件：文件是用户内容，节点删除不该改写它；
    画布里那张卡会变成打不开的悬空卡，重开白板时前端按「认不出」过滤掉，
    下次存盘 `_sync_refs` 反解时也认不回来（节点已不在索引里）。
    """
    gone = {int(i) for i in (removed_ids or set())}
    changed = False
    for entry in entries:
        if _prune_entry(entry, gone):
            changed = True
    return changed


def _prune_entry(entry, gone: set) -> bool:
    """单独一条白板记录：摘掉已删 id，返回有没有动过。非白板 / 坏形状放过。"""
    if not is_canvas(entry):
        return False
    refs = entry.get("referenced_node_ids")
    if not isinstance(refs, list):
        return False
    kept = [r for r in refs if not (isinstance(r, int) and r in gone)]
    if len(kept) == len(refs):
        return False
    entry["referenced_node_ids"] = kept
    return True
