"""附件引用写操作：add / remove（attachment_ids 的显式引用，不动盘）。

从 attachment_ops 拆出——那个文件已顶在 300 红线，引用操作独立成模块。
对应 v1 的「添加到其他列表（引用）」与「仅移除引用」：一份附件可被多个节点同时引用
（真实数据里跨节点引用占 41%），add 只在目标节点的 attachment_ids 补一个 id，
物理文件、记录主归属 node_id、其它节点的引用一律不动；remove 只摘引用，文件与记录都保留。

只认 att_id / node_id，不碰磁盘；与 AttachmentOps 里「动盘」的 delete / rename / move 分开。
"""

from __future__ import annotations

from app.core import canvas_ref
from app.core.tree import build_index
from app.errors import ATTACHMENT_NOT_FOUND, NODE_NOT_FOUND, AppError
from app.events import emit


class AttachmentRefs:
    def __init__(self, store, service):
        self.store = store
        self.service = service

    def add(self, att_id: str, node_id: int) -> dict:
        """把附件作为「引用」追加到目标节点名下：不动盘、不改 node_id 主归属。"""
        entry = self._entry(att_id)
        att_id = _clean(att_id)
        changed, reason = self._toggle(att_id, node_id, add=True, entry=entry)
        return {"id": att_id, "node_id": node_id,
                "name": entry.get("original_name"), "changed": changed, "reason": reason}

    def remove(self, att_id: str, node_id: int) -> dict:
        """只从目标节点摘掉这条引用：不动盘、不删记录、不碰主归属。

        记录已经不在了（索引重建 / 别处删了）也要能摘——脏数据里的悬挂引用正是要靠它清，
        所以这里查不到 entry 不当错误，只按「没有主归属」处理。
        """
        att_id = _clean(att_id)
        entry = self.service.index_by_id().get(att_id)
        changed, reason = self._toggle(att_id, node_id, add=False, entry=entry)
        return {"id": att_id, "node_id": node_id, "changed": changed, "reason": reason}

    def rehang(self, att_id: str, from_node_id: int, to_node_id: int) -> dict:
        """把一条「引用」从 A 挂到 B：一次落盘，避免 add 成功、remove 失败留双份。

        只动两边的 `attachment_ids`：记录主归属与磁盘文件都不碰。主归属本来就在
        目标节点时 add 是 no-op；源节点没有这条引用时 remove 也是 no-op。
        """
        aid = _clean(att_id)
        source, target = int(from_node_id), int(to_node_id)
        if source == target:
            return {"id": aid, "from_node_id": source, "to_node_id": target,
                    "changed": False}
        entry = self.service.index_by_id().get(aid)
        src, dst = self._node(source), self._node(target)
        changed = False
        if not _owns(entry, target):
            refs = list(dst.attachment_ids or [])
            if aid not in refs:
                dst.attachment_ids = [*refs, aid]
                changed = True
        refs = [a for a in (src.attachment_ids or []) if a != aid]
        if len(refs) != len(src.attachment_ids or []):
            src.attachment_ids = refs
            changed = True
        if changed:
            self.store.persist_nodes()
            emit("attachments:changed", {"action": "rehang_ref"})
        return {"id": aid, "from_node_id": source, "to_node_id": target,
                "changed": changed}

    def snapshot_refs(self, node_ids) -> dict[int, list[str]]:
        """按节点记下引用清单，供撤销原样回写（只读）。"""
        index = build_index(self.store.nodes)
        out: dict[int, list[str]] = {}
        for raw in node_ids or ():
            try:
                nid = int(raw)
            except (TypeError, ValueError):
                continue
            node = index.get(nid)
            if node is not None:
                out[nid] = list(node.attachment_ids or [])
        return out

    def restore_refs(self, snapshot: dict) -> dict:
        """把引用清单整段回写（撤销用）：只认仍存在的节点，一次落盘。"""
        index = build_index(self.store.nodes)
        changed = 0
        for raw_id, refs in (snapshot or {}).items():
            try:
                nid = int(raw_id)
            except (TypeError, ValueError):
                continue
            node = index.get(nid)
            if node is None:
                continue
            clean = [str(a) for a in (refs or []) if str(a)]
            if list(node.attachment_ids or []) != clean:
                node.attachment_ids = clean
                changed += 1
        if changed:
            self.store.persist_nodes()
            emit("attachments:changed", {"action": "restore_refs"})
        return {"changed": bool(changed)}

    def add_many(self, att_ids: list[str], node_id: int) -> dict:
        """批量追加引用：一次改内存、一次写盘，避免 N 条引用写出 N 次全库快照。"""
        node = self._node(node_id)
        index = self.service.index_by_id()
        refs = list(node.attachment_ids or [])
        added: list[str] = []
        for raw in att_ids or []:
            aid = _clean(raw)
            if not aid or aid in refs or _owns(index.get(aid), node_id):
                continue
            refs.append(aid)
            added.append(aid)
        if not added:
            return {"id": node_id, "added": [], "changed": False}
        node.attachment_ids = refs
        self.store.persist_nodes()
        emit("attachments:changed", {"action": "add_ref"})
        return {"id": node_id, "added": added, "changed": True}

    def remove_many(self, att_ids: list[str], node_id: int) -> dict:
        """批量摘引用：只摘清单里还在的那些，记录与文件都不动。"""
        node = self._node(node_id)
        refs = list(node.attachment_ids or [])
        drop = {_clean(x) for x in (att_ids or []) if _clean(x)}
        kept = [a for a in refs if a not in drop]
        if len(kept) == len(refs):
            return {"id": node_id, "removed": [], "changed": False}
        removed = [a for a in refs if a in drop]
        node.attachment_ids = kept
        self.store.persist_nodes()
        emit("attachments:changed", {"action": "remove_ref"})
        return {"id": node_id, "removed": removed, "changed": True}

    def locations_of(self, att_id: str) -> list[dict]:
        """某附件被谁引用：普通节点 + 白板，供删除前确认提示。

        普通节点侧沿用既有口径（遍历 `attachment_ids`，排除记录里的主归属）；
        **白板侧**是这次补的：画布里画了这张附件，引用只落在 `.canvas` 的附件记录上，
        不查就会「删图时以为没人用、删完白板里留一张打不开的卡」。
        口径统一在 `app/core/canvas_ref.py::ref_sources`，与 `AttachmentOps` 删除时
        收集的 refs 同源，两处不会各说各话。只读。
        """
        aid = _clean(att_id)
        if not aid:
            return []
        return canvas_ref.ref_sources(self.store.nodes, self.service.entries(), {aid})

    def _toggle(self, att_id: str, node_id: int, add: bool, entry: dict | None) -> tuple[bool, str]:
        """add=True 追加引用、False 摘掉；返回（有没有真改，原因）。

        reason 供前端把话说准：owner=这本来就是原件、exists=引用已在、absent=本来就没有。
        主归属节点上 add/remove 一律不动手——记录里的 node_id 兜底照样把它列在这个节点下，
        改了也看不出变化；remove 更糟，老数据（node_id 为空、只靠 attachment_ids 记归属）
        会因此整条失联。
        """
        node = self._node(node_id)
        if _owns(entry, node_id):
            return False, "owner"
        refs = list(node.attachment_ids or [])
        changed, reason = _mutate(refs, att_id, add)
        if not changed:
            return False, reason
        node.attachment_ids = refs
        self.store.persist_nodes()
        emit("attachments:changed", {"action": "add_ref" if add else "remove_ref"})
        return True, ""

    def _entry(self, att_id: str) -> dict:
        entry = self.service.index_by_id().get(_clean(att_id))
        if not entry:
            raise AppError(ATTACHMENT_NOT_FOUND, f"附件不存在：{att_id}")
        return entry

    def _node(self, node_id: int):
        node = build_index(self.store.nodes).get(int(node_id))
        if node is None:
            raise AppError(NODE_NOT_FOUND, f"节点不存在：{node_id}")
        return node


def _clean(att_id: str) -> str:
    """id 两侧的空白一律剪掉。索引按剪过的查，写进 attachment_ids 也必须剪——
    否则存进去的是「 att_x 」，读侧按 id 精确比对永远配不上，这条引用等于白加。"""
    return (att_id or "").strip()


def _owns(entry: dict | None, node_id: int) -> bool:
    """主归属就是它自己：记录里的 node_id / source_node_id 兜底，别自己引用自己。"""
    owner = (entry or {}).get("node_id") or (entry or {}).get("source_node_id")
    return owner is not None and int(owner) == int(node_id)


def _mutate(refs: list, att_id: str, add: bool) -> tuple[bool, str]:
    """原地改引用清单，返回（有没有真改，原因）。重复 id 一次摘干净。"""
    if add:
        if att_id in refs:
            return False, "exists"
        refs.append(att_id)
        return True, ""
    kept = [a for a in refs if a != att_id]
    if len(kept) == len(refs):
        return False, "absent"
    refs[:] = kept
    return True, ""
