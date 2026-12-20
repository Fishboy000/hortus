"""外部写入 / 结构读取用的小值对象。

单独放一个文件是为了让 `ingest_service.py` 与 `ingest_read.py` 都能引用，
避免两边互相 import 形成环。
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class NoteSpec:
    """一次外部写入的入参。类型收敛在 handler（R4），这里只管业务规则。"""

    name: str
    content: str = ""
    parent_id: int | None = None
    node_type: str = "note"
    tags: tuple = field(default_factory=tuple)
    reuse: bool = False


@dataclass(frozen=True)
class TreeQuery:
    """一次结构读取的入参：`under` 与 `path` 二选一，都给就报错。"""

    under: int | None = None
    path: str = ""
    depth: int = 2
    folders_only: bool = True


@dataclass(frozen=True)
class IngestGuards:
    """范围 / 回收站 / 流水三个可选取依赖；打包是为了不把构造参数堆到 7 个。"""

    scope: object = None
    trash: object = None
    audit: object = None