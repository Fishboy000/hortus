"""回收站快照：把一棵子树每个节点的元数据与正文各存一份，保证可恢复。

放在 core 是因为**两个服务都要用**（单条删除走 node_service，批量删除走
node_batch_service），而 services 之间禁止互相 import——core 是它们唯一能合法共用的地方。
纯函数：不认仓库、不落盘、不取当前时间（时间由调用方传，core 不碰时钟）。
"""

from __future__ import annotations

from app.core.models import Node
from app.core.tree import build_children_map, build_index, iter_descendant_ids


def snapshot_subtree(nodes: list[Node], contents, root: Node, deleted_at: str) -> dict:
    """把 root 及其全部后代的元数据与正文各存一份。

    必须**逐个节点**存——只存父节点会丢掉子笔记的正文，恢复出来是一片空壳。
    正文缺失时保留 `None` 而不是空串：空串会被恢复逻辑当成「有正文且为空」。
    """
    index = build_index(nodes)
    subtree = iter_descendant_ids(build_children_map(nodes), root.id)
    items = []
    for nid in sorted(subtree):
        node = index.get(nid)
        if node is None:
            continue
        items.append({"node": node.to_dict(), "content": contents.get(nid)})
    return {
        "root_id": root.id,
        "root_name": root.name,
        "parent_id": root.parent_id,
        "deleted_at": deleted_at,
        "count": len(items),
        "items": items,
    }
