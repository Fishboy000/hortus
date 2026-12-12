"""白板 `.canvas` 附件的读 / 写回 / 新建。

从 `AttachmentOps` 拆出来：主文件已贴着 400 行红线，而白板只是附件的一个子场景。
三个函数都接收 `ops`（AttachmentOps 实例）复用它的记录解析、根内校验与导入链路，
不自己再走一遍 `attachments.index.json`。

安全边界与其它附件一致：只认 `.canvas`、落点必须在附件根内（`ops._file` 严格解析）、
上限 4MB、写回原样文本（不重排格式，Obsidian 那边还要能打开）。
"""
from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

from app.core.attachment import base_name, node_folder_map, normalize_rel
from app.core.tree import build_path
from app.data.json_store import atomic_text_write
from app.errors import ATTACHMENT_NOT_FOUND, AppError, invalid_arg
from app.events import emit

CANVAS_MAX = 4 * 1024 * 1024
BLANK = '{"nodes":[],"edges":[]}'


def _as_ids(value, kind) -> list:
    """记录里的两栏只认对得上的类型。手改坏成数字/字符串时 `list()` 会把字符串拆成
    字符、遇到数字直接抛 TypeError——一块白板不该因为一条脏记录打不开。
    节点 id 只留 int（排除 bool），附件 id 只留非空字符串；其余当没有。"""
    if not isinstance(value, list):
        return []
    if kind is int:
        return [v for v in value if isinstance(v, int) and not isinstance(v, bool)]
    return [v for v in value if isinstance(v, str) and v != ""]


def read(ops, att_id: str) -> dict:
    """读白板原文。返回原始文本，前端按 JSON Canvas 解析。"""
    entry = ops._entry(att_id)
    path = ops._file(entry)
    if path is None or path.suffix.lower() != ".canvas":
        raise invalid_arg("这个附件不是白板文件")
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise AppError(ATTACHMENT_NOT_FOUND, f"白板文件读不出来：{exc}") from exc
    # node_id 一并回传：白板标题认「附件归属节点」，不认「当前打开节点」
    # （从附件总览点开别人的板时，两者不是同一个）。
    return {"id": att_id, "name": path.name, "content": text,
            "node_id": entry.get("node_id"),
            "referenced_node_ids": _as_ids(entry.get("referenced_node_ids"), int),
            "attachment_ids": _as_ids(entry.get("attachment_ids"), str)}


def _note_index(ops) -> tuple[dict, dict]:
    """笔记路径 → id；节点自己的目录是附件夹，笔记文件放在父级目录下。

    两条路径都收：附件目录那套（sanitize + 同层去重）和节点原始名链。
    画布里的 file 卡路径是前端按原始名拼的（store.pathNames），名字带冒号/斜杠
    或同层重名时 sanitize 链对不上——那类卡会整条漏掉，所以原始名优先认、
    sanitize 链兜底（同一个 key 先登记的不被覆盖，与 _unique_name 的口径一致）。
    同名兜底的键带上 `.md`：早先存的是裸名、查的是 base_name(ref)，永远查不中。
    """
    folders = node_folder_map(ops.store.nodes)
    index = {n.id: n for n in ops.store.nodes}
    by_path, by_name = {}, {}
    for n in ops.store.nodes:
        key = "/".join((*folders.get(n.parent_id, ()), n.name or "")).casefold() + ".md"
        by_path.setdefault(key, n.id)
        by_name.setdefault(((n.name or "") + ".md").casefold(), []).append(n.id)
    for n in ops.store.nodes:
        raw = "/".join(p["name"] for p in build_path(index, n.id)).casefold() + ".md"
        by_path.setdefault(raw, n.id)
    return by_path, by_name


def _att_index(ops, att_id: str) -> tuple[dict, dict]:
    """附件相对路径 → id；排除白板自己，免得它引用自己。"""
    by_rel, by_name = {}, {}
    for e in ops.service.entries():
        if e.get("id") == att_id:
            continue
        by_rel[normalize_rel(e.get("relative_path")).casefold()] = e.get("id")
        by_name.setdefault(base_name(e.get("relative_path")).casefold(), []).append(e.get("id"))
    return by_rel, by_name


def _pick(by_path: dict, by_name: dict, ref: str):
    """先按完整路径认，认不出再看同名是否唯一；歧义时宁可漏，不乱挂。"""
    hit = by_path.get(ref.casefold())
    if hit is not None:
        return hit
    names = by_name.get(base_name(ref).casefold(), [])
    return names[0] if len(names) == 1 else None


def _ids_from_canvas(ops, data: dict, att_id: str) -> tuple[list[int], list[str]]:
    """画布里的 file 卡 → 节点 id / 附件 id，写进附件记录那一栏。"""
    note_path, note_name = _note_index(ops)
    att_path, att_name = _att_index(ops, att_id)
    node_ids: list[int] = []
    att_ids: list[str] = []
    for item in data.get("nodes", []):
        if item.get("type") != "file":
            continue
        ref = normalize_rel(item.get("file", ""))
        is_note = ref.lower().endswith(".md")
        hit = _pick(note_path if is_note else att_path,
                    note_name if is_note else att_name, ref)
        bucket = node_ids if is_note else att_ids
        if hit is not None and hit not in bucket:
            bucket.append(hit)
    return node_ids, att_ids


def _sync_refs(ops, entry: dict, data: dict, att_id: str) -> None:
    """把画布引用投影到 garden.json 的附件记录上，和普通节点那两栏同名字段。"""
    node_ids, att_ids = _ids_from_canvas(ops, data, att_id)
    if ("referenced_node_ids" in entry and "attachment_ids" in entry
            and list(entry.get("referenced_node_ids") or []) == node_ids
            and list(entry.get("attachment_ids") or []) == att_ids):
        return
    entry["referenced_node_ids"] = node_ids
    entry["attachment_ids"] = att_ids
    ops.store.persist_nodes()


def _parse_canvas(raw: str) -> dict:
    """4MB 上限 + 合法 JSON Canvas（nodes / edges 两个数组）。"""
    if len(raw.encode("utf-8")) > CANVAS_MAX:
        raise invalid_arg("白板内容超过 4MB，不能保存")
    try:
        data = json.loads(raw)
    except (json.JSONDecodeError, ValueError) as exc:
        raise invalid_arg(f"白板内容不是合法 JSON：{exc}") from exc
    if not isinstance(data, dict) or not isinstance(data.get("nodes"), list) \
            or not isinstance(data.get("edges", []), list):
        raise invalid_arg("白板内容不是 JSON Canvas 格式（需要 nodes / edges 数组）")
    return data


def write(ops, att_id: str, content: str) -> dict:
    """写回白板：只认 .canvas、限 4MB、必须是合法 JSON Canvas；原子写不堆快照。"""
    entry = ops._entry(att_id)
    path = ops._file(entry)
    if path is None or path.suffix.lower() != ".canvas":
        raise invalid_arg("这个附件不是白板文件")
    raw = content or ""
    data = _parse_canvas(raw)
    atomic_text_write(path, raw)
    _sync_refs(ops, entry, data, att_id)
    ops.service.refresh()
    ops.maintenance.rebuild()
    emit("attachments:changed", {"action": "canvas_write"})
    return {"id": att_id, "name": path.name, "changed": True,
            "referenced_node_ids": _as_ids(entry.get("referenced_node_ids"), int),
            "attachment_ids": _as_ids(entry.get("attachment_ids"), str)}


def create(ops, node_id: int, name: str = "") -> dict:
    """新建空白白板并挂到节点下：复用导入链路，落盘 + 登记 + 索引一次做完。"""
    base = (name or "未命名白板").strip()
    if base.lower().endswith(".canvas"):        # 名字自带后缀时别再叠一层
        base = base[:-len(".canvas")].rstrip()
    fd, temp = tempfile.mkstemp(prefix="canvas_", suffix=".canvas")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(BLANK)
            f.flush()
            os.fsync(f.fileno())
        return ops.import_file(node_id, temp, (base or "未命名白板") + ".canvas")
    finally:
        Path(temp).unlink(missing_ok=True)
