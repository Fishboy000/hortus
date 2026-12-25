"""互联同步的快照校验、修订号与数据防误删护栏（纯函数，无 IO）。

传输与落盘都会先过这里：坏快照（重复 id / 正文形状不对 / 缺字段）直接拒绝，
合并结果若会清空整库或一次删掉三成以上节点则中止，宁可不同步也不误删。
"""

from __future__ import annotations

import hashlib
import json

from app.errors import invalid_arg

MAX_NODES = 500000


def _int(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _validate_node(raw, seen: set) -> None:
    if not isinstance(raw, dict):
        raise invalid_arg("同步节点格式不对")
    nid = _int(raw.get("id"))
    if nid is None or nid <= 0:
        raise invalid_arg("同步节点 id 非法")
    if nid in seen:
        raise invalid_arg(f"同步节点 id 重复：{nid}")
    if not isinstance(raw.get("name"), str):
        raise invalid_arg("同步节点名称格式不对")
    pid = raw.get("parent_id")
    if pid is not None and (_int(pid) is None or _int(pid) <= 0):
        raise invalid_arg("同步节点 parent_id 非法")
    seen.add(nid)


def _validate_content(key, rec, seen: set) -> None:
    nid = _int(key)
    if nid is None or nid not in seen:
        raise invalid_arg("同步正文对应的节点不存在")
    if not isinstance(rec, dict) or not isinstance(rec.get("c"), str):
        raise invalid_arg("同步正文记录格式不对")
    if rec.get("e", 0) not in (0, 1, False, True):
        raise invalid_arg("同步加密标记格式不对")
    if "u" in rec and not isinstance(rec.get("u"), str):
        raise invalid_arg("同步正文时间戳格式不对")


def validate_snapshot(snapshot) -> None:
    """只校验形状与引用一致性；不修改入参。不通过抛 invalid_arg。"""
    if not isinstance(snapshot, dict):
        raise invalid_arg("同步数据格式不对")
    nodes = snapshot.get("nodes")
    contents = snapshot.get("contents")
    if not isinstance(nodes, list) or not isinstance(contents, dict):
        raise invalid_arg("同步数据缺少 nodes / contents")
    if len(nodes) > MAX_NODES:
        raise invalid_arg("同步节点数量异常")
    seen: set[int] = set()
    for raw in nodes:
        _validate_node(raw, seen)
    for key, rec in contents.items():
        _validate_content(key, rec, seen)


def snapshot_fingerprint(snapshot: dict) -> str:
    """同步核心数据（nodes + contents）的稳定指纹，用来发现对端数据在期间有变。"""
    core = {
        "nodes": snapshot.get("nodes") or [],
        "contents": snapshot.get("contents") or {},
    }
    raw = json.dumps(core, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def _ids(snapshot: dict) -> set[int]:
    out: set[int] = set()
    for node in (snapshot or {}).get("nodes") or []:
        if isinstance(node, dict) and _int(node.get("id")) is not None:
            out.add(_int(node.get("id")))
    return out


def _mass_loss(ids: set, merged_ids: set, label: str) -> str | None:
    total = len(ids)
    lost = len(ids - merged_ids)
    if total >= 25 and lost >= 25 and lost / total >= 0.3:
        return f"本次同步会从{label}删除 {lost}/{total} 个节点（超过安全阈值），已中止"
    return None


def safety_block(local: dict, remote: dict, merged: dict, base: dict | None = None) -> str | None:
    """合并结果是否危险到需要中止。返回中文原因；安全返回 None。"""
    li, ri, mi = _ids(local), _ids(remote), _ids(merged)
    ln, rn, mn = len(li), len(ri), len(mi)
    if mn == 0 and max(ln, rn) > 1:
        return "合并结果会把整个知识库清空，已中止同步以保护数据"
    if rn == 0 and ln > 0 and mn < ln:
        return "对方快照为空（可能是新装或数据被清空），已中止同步以保护本机数据"
    return _mass_loss(li, mi, "本机") or _mass_loss(ri, mi, "对方")


def push_block(base: dict, merged: dict) -> str | None:
    """云端推送前护栏：本机几乎为空或一次删太多 → 拒绝上传，避免污染云端。"""
    base_ids, merged_ids = _ids(base), _ids(merged)
    if not merged_ids and len(base_ids) > 1:
        return "本机知识库快照几乎是空的（可能被清空），已中止上传以保护云端数据"
    lost = len(base_ids - merged_ids)
    if len(base_ids) < 25 or lost < 25 or lost * 10 < len(base_ids) * 3:
        return None
    return f"本次同步会删除 {lost}/{len(base_ids)} 个节点（超过安全阈值），已中止上传"
