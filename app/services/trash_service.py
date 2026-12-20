"""回收站用例编排：列表 / 恢复 / 彻底删 / 清空。

**历史包袱（实测，不是推测）**：garden.json 的 trash 里混着两种结构——

1. 嵌套：v2 自己写的（见 `node_service._snapshot_subtree`）
   `{root_id, root_name, parent_id, deleted_at, count, items:[{node, content}]}`
2. 扁平：旧数据遗留（实测 5 条，每节点一条）
   `{id, name, ..., deleted_at, original_parent_id, child_ids, content}`

识别靠 `root_id` + `items` 两个键，恢复分两条路径；结构不对的条目跳过而不是崩。

**条目身份用列表下标，不用 id**：扁平结构里 id 会重复（实测旧数据 510 出现两次），
按 id 找必定命中错的那条。下标由 list 返回，restore / purge 原样带回。
"""

from __future__ import annotations

import logging

from app.config import CONFIG
from app.core import trashview as view
from app.core.tree import build_index
from app.core.trashplan import plan_restore
from app.data.repository import ContentRepo, NodeRepo
from app.errors import invalid_arg
from app.events import emit

logger = logging.getLogger(__name__)


class TrashService:
    def __init__(self, node_repo: NodeRepo, content_repo: ContentRepo, dir_sync=None):
        self.nodes = node_repo
        self.contents = content_repo
        # 可选钩子：恢复节点时把当初归档走的附件目录一起搬回来
        self.dir_sync = dir_sync

    # ---------------- 读 ----------------
    def list_entries(self, allowed: set[int] | None = None) -> dict:
        """列表：带类型 / 正文摘要 / 子项名 / 原位置。全文按需走 detail。

        `allowed` 只给外部 agent 用：只把「根或任一后代落在可读范围」的条目
        列出来。回收站条目的下标是恢复/彻底删的钥匙，过滤时保留原下标，否则
        外部看到的第 0 项和界面里的第 0 项不是同一条。
        """
        entries = _raw_entries(self.nodes.store.raw)
        ctx = self._ctx(entries)
        items = [view.brief(entry, pos, ctx) for pos, entry in enumerate(entries)]
        if allowed is not None:
            items = [item for item, entry in zip(items, entries)
                     if _entry_touches(entry, allowed)]
        return {"total": len(items), "items": items}

    def detail(self, index: int) -> dict:
        """单条详情：完整正文（超长截断并标明）+ 连带删除的子项清单。"""
        entries = _raw_entries(self.nodes.store.raw)
        entry = _peek(entries, index)
        return view.detail(entry, index, self._ctx(entries))

    def _ctx(self, entries: list) -> view.Ctx:
        """两份索引：现存节点（算原位置路径）、回收站条目（认领扁平结构的子项）。"""
        in_trash: dict[int, str] = {}
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            key = view.as_int(entry.get("root_id") if view.is_tree(entry)
                              else entry.get("id"))
            if key is not None and key not in in_trash:
                in_trash[key] = view.entry_name(entry)
        return view.Ctx(
            live=build_index(self.nodes.all()),
            in_trash=in_trash,
            snippet_len=CONFIG["trash_snippet_len"],
            path_max=CONFIG["trash_path_max"],
            detail_max=CONFIG["trash_detail_max"],
        )

    # ---------------- 写 ----------------
    def restore(self, index: int) -> dict:
        """按列表下标恢复。父节点已不在则落根；id 冲突则整批重编号。"""
        entries = _raw_entries(self.nodes.store.raw)
        entry = _peek(entries, index)
        taken = {n.id for n in self.nodes.all()}
        nodes, texts = plan_restore(entry, taken, self.nodes.next_id())

        self.nodes.add_many(nodes)
        if texts:
            # 加密笔记的快照里存的是密文，恢复时必须把 e 标记一起带回来
            self.contents.save_many(texts, {n.id for n in nodes if n.is_encrypted})
        entries.pop(index)
        self._persist(entries)
        restored = [n.id for n in nodes]
        dirs = self._restore_dirs(restored)

        emit("trash:changed", {"action": "restore", "name": _name(entry)})
        emit("tree:reloaded", {})
        logger.info("从回收站恢复「%s」，%d 个节点", _name(entry), len(nodes))
        return {"name": _name(entry), "restored": restored, "attachment_dirs": dirs}

    def _restore_dirs(self, node_ids: list[int]) -> int:
        """附件目录跟着节点回家；搬不动（跨盘 / 原位已有目录）只记日志。"""
        if self.dir_sync is None:
            return 0
        back = 0
        for node_id in node_ids:
            try:
                back += 1 if self.dir_sync.restore(node_id).get("changed") else 0
            except Exception:                        # noqa: BLE001 - 节点已恢复，别让目录挡住
                logger.warning("恢复附件目录失败：节点 %s", node_id, exc_info=True)
        return back

    def purge(self, index: int) -> dict:
        """彻底删一条：只从回收站移除，不复活。"""
        entries = _raw_entries(self.nodes.store.raw)
        entry = _peek(entries, index)
        entries.pop(index)
        self._persist(entries)
        emit("trash:changed", {"action": "purge", "name": _name(entry)})
        logger.info("彻底删除「%s」", _name(entry))
        return {"name": _name(entry)}

    def empty(self) -> dict:
        entries = _raw_entries(self.nodes.store.raw)
        count = len(entries)
        entries.clear()
        self._persist(entries)
        emit("trash:changed", {"action": "empty"})
        logger.info("清空回收站，%d 项", count)
        return {"count": count}

    # ---------------- 内部 ----------------
    def _persist(self, entries: list) -> None:
        self.nodes.store.raw["trash"] = entries
        self.nodes.store.persist_nodes()


def _raw_entries(raw: dict) -> list:
    """取 trash 列表；缺键或脏数据（不是 list）就换成空列表。"""
    entries = raw.get("trash")
    if not isinstance(entries, list):
        entries = []
        raw["trash"] = entries
    return entries


def _peek(entries: list, index: int) -> dict:
    if not (0 <= index < len(entries)):
        raise invalid_arg(f"回收站没有第 {index} 项（共 {len(entries)} 项）")
    entry = entries[index]
    if not isinstance(entry, dict):
        raise invalid_arg(f"回收站第 {index} 项结构异常，无法处理")
    return entry


def _is_tree(entry: dict) -> bool:
    return view.is_tree(entry)


def _name(entry: dict) -> str:
    return view.entry_name(entry)


def _entry_touches(entry: dict, allowed: set[int]) -> bool:
    """回收站条目是否落在可读范围：只认「根」或「原父节点」。

    不能因为「某个后代在范围里」就放出整条：范围根被范围外的父目录连带删除时，
    条目的根是范围外节点，放出去会泄露父目录名和同条目的其它兄弟。反过来，
    范围根自己删除时 `expand` 仍会保留这个根 id，`_root_allowed` 能命中。
    """
    if not isinstance(entry, dict):
        return False
    return _root_allowed(entry, allowed) or _parent_allowed(entry, allowed)


def _root_allowed(entry: dict, allowed: set[int]) -> bool:
    key = "root_id" if view.is_tree(entry) else "id"
    return _id_allowed(entry.get(key), allowed)


def _parent_allowed(entry: dict, allowed: set[int]) -> bool:
    # 嵌套条目带原父节点；被删的子树已经不在 live 树里，光靠「根或后代命中」
    # 会把它漏掉——只要原父节点在可读范围，这条删除就发生在范围内。
    return any(_id_allowed(entry.get(key), allowed)
               for key in ("parent_id", "original_parent_id"))


def _id_allowed(raw, allowed: set[int]) -> bool:
    node_id = view.as_int(raw)
    return node_id is not None and node_id in allowed
