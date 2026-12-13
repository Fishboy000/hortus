"""移动类操作的会话级撤销 / 重做。

只处理「改位置」的三类事：树节点换父级、附件换归属、附件引用改挂。
不碰正文版本历史（那是 NodeHistoryService）；栈在内存里，退出即清。

执行器只认描述，不信任前端传回的现场：
  · 节点按 `parent_id + index` 重新落位，目录由 NodeBatchService 重新同步；
  · 附件按 `node_id` 再搬一次文件，撞名 / 文件不在了就报错并把条目放回栈；
  · 引用只回写 `attachment_ids` 快照，不动记录主归属与磁盘。
"""

from __future__ import annotations

import logging

from app.core.undo import UndoStack
from app.errors import NODE_NOT_FOUND, AppError, invalid_arg

logger = logging.getLogger(__name__)


class MoveUndoService:
    def __init__(self, node_batch, attachments_ops, attachments_refs):
        self.nodes = node_batch
        self.ops = attachments_ops
        self.refs = attachments_refs
        self.stack = UndoStack()

    # ---------------- 记录：节点 ----------------
    def snapshot_node(self, node_id: int) -> dict | None:
        try:
            nid = int(node_id)
            node = self.nodes.nodes.get(nid)
        except (TypeError, ValueError):
            return None
        except AppError as exc:
            if exc.code == NODE_NOT_FOUND:
                return None
            raise
        if node is None:
            return None
        siblings = self.nodes.nodes.children_of(node.parent_id)
        index = next((pos for pos, kid in enumerate(siblings) if kid.id == node.id), 0)
        return {"id": node.id, "parent_id": node.parent_id, "index": index}

    def snapshot_nodes(self, ids) -> list[dict]:
        return [item for raw in ids or ()
                if (item := self.snapshot_node(int(raw))) is not None]

    def record_node(self, before: list[dict], ids, label: str,
                    move_files: bool = True) -> dict:
        after = self.snapshot_nodes(ids)
        if not before or not after:
            return self.state()
        # 多选可能带进子孙，真正落位的只有 after 这批最上层；描述里剔掉跟着走的，
        # 否则撤销会多写一遍后代顺序，勾选父子时还会误判「位置没变」。
        keep = {row["id"] for row in after}
        before = [row for row in before if row["id"] in keep]
        if not before or _same_placements(before, after):
            return self.state()
        self.stack.push({
            "label": label,
            "undo": {"type": "nodes", "placements": before, "move_files": move_files},
            "redo": {"type": "nodes", "placements": after, "move_files": move_files},
        })
        return self.state()

    # ---------------- 记录：附件 ----------------
    def snapshot_attachment(self, att_id: str, targets=()) -> dict | None:
        entry = self.ops.service.index_by_id().get((att_id or "").strip())
        if not entry:
            return None
        node_ids = {_int(entry.get("node_id")), _int(entry.get("source_node_id")),
                    *(_int(x) for x in targets or ())}
        return {
            "att_id": entry.get("id") or att_id,
            "name": entry.get("original_name") or entry.get("name") or att_id,
            "node_id": _int(entry.get("node_id")),
            "rel": entry.get("relative_path") or "",
            "refs": self.refs.snapshot_refs(x for x in node_ids if x is not None),
        }

    def record_attachment(self, before: dict, att_id: str, targets, label: str) -> dict:
        after = self.snapshot_attachment(att_id, targets)
        if not before or not after or _same_attachment(before, after):
            return self.state()
        self._push_attachments([before], [after], label)
        return self.state()

    def record_attachment_batch(self, before: list[dict], items, label: str) -> dict:
        after = [snap for item in items
                 if (snap := self.snapshot_attachment(item["att_id"], item.get("targets")))]
        if len(after) != len(before) or all(
                _same_attachment(old, new) for old, new in zip(before, after)):
            return self.state()
        self._push_attachments(before, after, label)
        return self.state()

    def _push_attachments(self, before: list[dict], after: list[dict], label: str) -> None:
        """同一批附件共用一张引用快照，撤销时最后回写，避免逐条回写互相覆盖。"""
        self.stack.push({
            "label": label,
            "undo": {"type": "attachments", "items": _att_items(before, after),
                     "refs": _merge_refs(before)},
            "redo": {"type": "attachments", "items": _att_items(after, before),
                     "refs": _merge_refs(after)},
        })

    # ---------------- 记录：引用改挂 ----------------
    def record_refs(self, before: dict, after: dict, label: str) -> dict:
        if not before or before == after:
            return self.state()
        self.stack.push({
            "label": label,
            "undo": {"type": "refs", "refs": before},
            "redo": {"type": "refs", "refs": after},
        })
        return self.state()

    # ---------------- 执行 ----------------
    def undo(self) -> dict:
        return self._run("undo")

    def redo(self) -> dict:
        return self._run("redo")

    def _run(self, direction: str) -> dict:
        entry = self.stack.pop_undo() if direction == "undo" else self.stack.pop_redo()
        if not entry:
            return self.state()
        try:
            self._apply(entry[direction])
        except Exception:
            if direction == "undo":
                self.stack.back_to_undo(entry)
            else:
                self.stack.back_to_redo(entry)
            raise
        toggled = entry
        if direction == "undo":
            self.stack.push_redo(toggled)
        else:
            # 重做成功只把条目放回 undo 栈，不能清空剩余的 redo；
            # 否则连续撤销两步后，重做第一步会把第二步的 redo 记录吞掉。
            self.stack.push_undo(toggled)
        logger.info("%s：%s", "撤销" if direction == "undo" else "重做", entry["label"])
        return {**self.state(), "done": entry["label"], "direction": direction}

    def _apply(self, action: dict) -> None:
        kind = (action or {}).get("type")
        if kind == "nodes":
            self.nodes.apply_placements(action.get("placements") or [],
                                        bool(action.get("move_files", True)))
        elif kind == "attachments":
            self._apply_attachments(action)
        elif kind == "refs":
            self.refs.restore_refs(action.get("refs") or {})
        else:
            raise invalid_arg(f"未知的撤销动作：{kind}")

    def _apply_attachments(self, action: dict) -> None:
        for item in action.get("items") or []:
            node_id = _int(item.get("node_id"))
            if node_id is None:
                raise invalid_arg(f"附件「{item.get('att_id')}」没有原归属，无法撤销")
            mode = item.get("mode") or ("relocate" if item.get("file_moved") else "repoint")
            self.ops.move(item["att_id"], node_id, mode)
        self.refs.restore_refs(action.get("refs") or {})

    def state(self) -> dict:
        return self.stack.state()


def _int(raw):
    try:
        return int(raw)
    except (TypeError, ValueError):
        return None


def _same_placements(before: list[dict], after: list[dict]) -> bool:
    def key(rows):
        return sorted((row["id"], row["parent_id"], row["index"]) for row in rows)
    return key(before) == key(after)


def _same_attachment(before: dict, after: dict) -> bool:
    return (before.get("node_id") == after.get("node_id")
            and before.get("rel") == after.get("rel")
            and before.get("refs") == after.get("refs"))


def _att_items(snaps: list[dict], target_state: list[dict]) -> list[dict]:
    """把「当前状态」翻成恢复动作；文件是否真的换过目录决定走 relocate 还是 repoint。"""
    by_id = {snap["att_id"]: snap for snap in target_state}
    return [{
        "att_id": snap["att_id"],
        "node_id": snap["node_id"],
        "file_moved": snap["rel"] != (by_id.get(snap["att_id"]) or {}).get("rel", snap["rel"]),
    } for snap in snaps]


def _merge_refs(snaps: list[dict]) -> dict:
    merged: dict[int, list[str]] = {}
    for snap in snaps:
        merged.update(snap.get("refs") or {})
    return merged
