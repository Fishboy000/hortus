"""领域模型：纯数据类，无 IO、无框架依赖、可 100% 单测。

关键设计：**保留未知字段**。旧数据里有 password / security_question / attachments
等本项目暂不处理的键，写回时若不保留就会静默丢数据。所以已知字段之外一律进
`extra`，序列化时原样带回。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

TYPE_FOLDER = "folder"
TYPE_NOTE = "note"

# Node 已知字段；不在此集合的键进 extra，避免写回时丢数据
_KEPT = {
    "id", "name", "parent_id", "type", "order", "tags", "is_starred",
    "is_encrypted", "created_at", "updated_at", "attachment_ids",
    "referenced_node_ids",
}


def normalize_tags(raw: Any) -> list[str]:
    """旧数据里 tags 可能是 list / str / None，统一成去空白的 list[str]。"""
    if raw is None:
        return []
    if isinstance(raw, str):
        raw = [raw]
    if not isinstance(raw, (list, tuple)):
        return []
    out: list[str] = []
    for t in raw:
        s = str(t).strip()
        if s and s not in out:
            out.append(s)
    return out


@dataclass
class Node:
    id: int
    name: str
    parent_id: int | None = None
    type: str = TYPE_FOLDER
    order: int = 0
    tags: list[str] = field(default_factory=list)
    is_starred: bool = False
    is_encrypted: bool = False
    created_at: str = ""
    updated_at: str = ""
    attachment_ids: list = field(default_factory=list)
    referenced_node_ids: list = field(default_factory=list)
    extra: dict[str, Any] = field(default_factory=dict)

    # ---------------- 序列化 ----------------
    @classmethod
    def from_dict(cls, d: dict) -> "Node":
        return cls(
            id=int(d["id"]),
            name=str(d.get("name", "")),
            parent_id=None if d.get("parent_id") is None else int(d["parent_id"]),
            type=str(d.get("type") or TYPE_FOLDER),
            order=int(d.get("order") or 0),
            tags=normalize_tags(d.get("tags")),
            is_starred=bool(d.get("is_starred")),
            is_encrypted=bool(d.get("is_encrypted")),
            created_at=str(d.get("created_at") or ""),
            updated_at=str(d.get("updated_at") or ""),
            attachment_ids=list(d.get("attachment_ids") or []),
            referenced_node_ids=list(d.get("referenced_node_ids") or []),
            extra={k: v for k, v in d.items() if k not in _KEPT},
        )

    def to_dict(self) -> dict:
        """输出旧格式字典：extra 先铺底，已知字段覆盖其上，保证不丢字段。"""
        out: dict[str, Any] = dict(self.extra)
        out.update({
            "id": self.id,
            "name": self.name,
            "parent_id": self.parent_id,
            "type": self.type,
            "order": self.order,
            "tags": list(self.tags),
            "is_starred": self.is_starred,
            "is_encrypted": self.is_encrypted,
        })
        if self.created_at:
            out["created_at"] = self.created_at
        if self.updated_at:
            out["updated_at"] = self.updated_at
        if self.attachment_ids:
            out["attachment_ids"] = list(self.attachment_ids)
        if self.referenced_node_ids:
            out["referenced_node_ids"] = list(self.referenced_node_ids)
        return out

    # ---------------- 便捷 ----------------
    @property
    def is_folder(self) -> bool:
        return self.type == TYPE_FOLDER


@dataclass
class Tag:
    path: str                      # 如 情绪/正面/愉悦
    count: int = 0

    @property
    def name(self) -> str:
        return self.path.rsplit("/", 1)[-1]

    @property
    def depth(self) -> int:
        return self.path.count("/")


@dataclass
class SearchHit:
    node_id: int
    name: str
    snippet: str = ""
    matched_in: str = "name"       # name | content
    score: int = 0
