"""园丁计划的两块上下文：依赖包与现场索引。

放在 core：它们只装对象引用与索引，不 import 任何 service；
service 与 bootstrap 都可以安全地构造。
"""

from __future__ import annotations

from app.core.tree import build_children_map, build_index, iter_descendant_ids
from app.errors import not_found


class GardenerDeps:
    """依赖包：服务对象打包成一个参数传，避免构造函数参数堆成一片。"""

    def __init__(self, parts: dict):
        self.node_service = parts["node"]
        self.attachments = parts["attachments"]
        self.att_ops = parts["attachments_ops"]
        self.reference = parts["reference"]
        self.att_refs = parts["attachments_refs"]
        self.trash = parts["trash"]

    @property
    def repo(self):
        return self.node_service.nodes


def scope_text(raw: dict, ids: list, allowed: set, nodes: list) -> str:
    """范围的一句话说明：给模型和用户看的都是这一份。"""
    index = build_index(nodes)
    names = [index[i].name for i in ids if i in index]
    label = "、".join(names[:3]) + (" 等" if len(names) > 3 else "")
    if str(raw.get("mode")) == "custom":
        return f"自定义 {len(ids)} 个根（{label}），共 {len(allowed)} 个节点"
    return f"当前文件夹（{label}），共 {len(allowed)} 个节点"


class PlanCtx:
    """一次计划校验要用的现场索引：建一次，全部条目共用。"""

    def __init__(self, allowed, nodes, att_index: dict):
        self.allowed = allowed
        self.att_index = att_index
        self.index = build_index(nodes)
        self.groups = build_children_map(nodes)

    def node(self, node_id):
        node = self.index.get(node_id)
        if node is None:
            raise not_found("节点", node_id)
        return node

    def descendants(self, node_id) -> set:
        return set(iter_descendant_ids(self.groups, node_id))
