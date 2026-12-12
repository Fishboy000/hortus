"""NodeRepo 的批量写入部分。

单独成文件**不是**为了好看：`repository.py` 原本 290 行、已贴着 300 红线，
再塞批量移动和批量星标就超了。批量写的共同点是「整层只重编号一次、只落盘一次」，
与单条写的语义差别（尤其是「先把要搬的节点从目标层摘掉」）也自成一块，
拎出来反而比挤在 NodeRepo 里更好读。

NodeRepo 混入本类拿到 move_many / set_starred_many，调用方无需知道有这一层。
"""

from __future__ import annotations

from app.core.clock import now_str
from app.core.models import Node
from app.core.tree import build_index, insert_ordered, sort_key
from app.errors import NODE_NOT_FOUND, AppError


class NodeBatchMixin:
    """依赖宿主提供：store / get / children_of。"""

    def move_many(self, ids: list[int], new_parent: int | None,
                  index: int | None = None) -> list[Node]:
        """批量换父级：整层只重编号一次、只落盘一次。

        **和 move() 的差别不只是省几次写盘**：多成员时必须先把所有要搬的节点从目标层
        的现有序列里摘掉，否则「本来就在目标处的成员」会被 insert_ordered 二次插入，
        同一层出现两行同 id。单条 move 只过滤自己，所以那条路径没踩到这个坑。

        顺序口径与单条一致：index 给了就插到新父级显示序列的第 index 位（逐个插，
        整体保持它们原本的显示先后）；没给就追加到末尾——星标置顶仍由 sort_key 决定。
        """
        moving = [self.get(nid) for nid in ids]
        if new_parent is not None and new_parent not in build_index(self.store.nodes):
            raise AppError(NODE_NOT_FOUND, f"目标父节点不存在：{new_parent}")
        ordered = sorted(moving, key=sort_key)        # 保持原本的显示先后
        if index is None:
            self._place_appended(ordered, new_parent)
        else:
            self._place_at(ordered, new_parent, int(index))
        self.store.persist_nodes()
        return ordered

    def set_starred_many(self, ids: list[int], starred: bool) -> list[Node]:
        """批量改星标：一次落盘。已是目标状态的不重写 updated_at（幂等）。"""
        want = bool(starred)
        changed = [n for n in (self.get(nid) for nid in ids) if n.is_starred != want]
        for node in changed:
            node.is_starred = want
            node.updated_at = now_str()
        if changed:
            self.store.persist_nodes()
        return changed

    # ---------------- 内部：两种落位 ----------------

    def _place_appended(self, ordered: list[Node], parent: int | None) -> None:
        """追加到末尾：order 接着目标层现有最大值往后排。"""
        skip = {n.id for n in ordered}
        base = max((k.order or 0 for k in self.children_of(parent)
                    if k.id not in skip), default=0) + 1
        for offset, node in enumerate(ordered):
            self._reparent(node, parent, base + offset)

    def _place_at(self, ordered: list[Node], parent: int | None, index: int) -> None:
        """插到第 index 位：逐个 insert_ordered 让星标夹取逐次生效，最后整层重编号。"""
        skip = {n.id for n in ordered}
        rest = [n for n in self.children_of(parent) if n.id not in skip]
        pos = index
        for node in ordered:
            rest, pos = insert_ordered(rest, node, pos)
            self._reparent(node, parent)
            pos += 1
        for at, each in enumerate(rest):
            each.order = at                            # 只改 order，不碰兄弟的 updated_at

    def _reparent(self, node: Node, parent: int | None, order: int | None = None) -> None:
        node.parent_id = parent
        if order is not None:
            node.order = order
        node.updated_at = now_str()
