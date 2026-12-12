"""正文仓储：内存字典 + storage v2 的单篇落盘。

从 `repository.py` 拆出，主文件贴 400 行红线。对外仍从
`app.data.repository` 导入 `ContentRepo`，调用方无感。
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from app.data import content_files
from app.data.json_store import rewrite_snapshots

if TYPE_CHECKING:                                   # 只用于类型，运行时避免循环 import
    from app.data.repository import GardenStore


class ContentRepo:
    """正文读写。contents 结构：{ "73": {"c": "...", "e": 0} }。

    e=1 表示 c 是 Fernet 密文；是否可信由加密服务判断，仓储层只管存取。
    所有面向全库聚合的读取（all_texts）自动跳过密文——全文搜索、图谱、反链、
    漫游、统计因此天然看不到加密内容，不需要各自再写一遍判断。
    """

    def __init__(self, store: "GardenStore"):
        self.store = store

    def get_record(self, node_id: int) -> tuple[str, bool]:
        """(文本, 是否密文)。密文原样返回，解密由调用方按会话密钥决定。"""
        rec = self.store.contents.get(str(int(node_id)))
        if isinstance(rec, dict):
            return str(rec.get("c") or ""), bool(rec.get("e"))
        if isinstance(rec, str):                       # 兼容极老格式
            return rec, False
        return "", False

    def get(self, node_id: int) -> str:
        return self.get_record(node_id)[0]

    def is_encrypted(self, node_id: int) -> bool:
        return self.get_record(node_id)[1]

    def save(self, node_id: int, text: str, encrypted: bool = False,
             stamp: str | None = None) -> None:
        key = str(int(node_id))
        if self.store.file_mode:
            root = content_files.root_of(self.store.garden_path.parent)
            meta = content_files.write_one(root, self.store.content_index, node_id,
                                           text, encrypted)
            if stamp:
                meta["u"] = stamp
            content_files.write_index(root, self.store.content_index)
            self.store.contents[key] = _content_record(
                self.store.contents.get(key), text, encrypted)
        else:
            self.store.contents[key] = _content_record(
                self.store.contents.get(key), text, encrypted)
            self.store.persist_contents()

    def save_many(self, texts: dict[int, str],
                  encrypted_ids: set[int] | None = None) -> None:
        """批量写正文（回收站恢复用）：分片模式逐篇落盘、只写一次索引。

        encrypted_ids 里的记录写 e=1；快照里存的本就是密文，恢复时必须把标记带回来，
        否则下次读取会把密文当明文展示。
        """
        encrypted_ids = set(encrypted_ids or ())
        if self.store.file_mode:
            root = content_files.root_of(self.store.garden_path.parent)
            for node_id, text in texts.items():
                content_files.write_one(root, self.store.content_index, node_id,
                                        text, int(node_id) in encrypted_ids)
            content_files.write_index(root, self.store.content_index)
        for node_id, text in texts.items():
            key = str(int(node_id))
            self.store.contents[key] = _content_record(
                self.store.contents.get(key), text, int(node_id) in encrypted_ids)
        if not self.store.file_mode:
            self.store.persist_contents()

    def remove(self, node_ids: list[int]) -> None:
        if self.store.file_mode:
            root = content_files.root_of(self.store.garden_path.parent)
            for nid in node_ids:
                content_files.remove_one(root, self.store.content_index, nid)
            content_files.write_index(root, self.store.content_index)
        for nid in node_ids:
            self.store.contents.pop(str(int(nid)), None)
        if not self.store.file_mode:
            self.store.persist_contents()

    def scrub_encrypted_snapshots(self, node_id: int, record: dict) -> int:
        """节点加密后，滚动 .bak 里它的明文记录换成密文（不产生新快照）。

        与登录口令的 scrub 同理：加密只改当前文件的话，写盘前留下的快照
        仍躺着加密前的明文，等于没锁。
        """
        key = str(int(node_id))

        def scrub(data: dict) -> bool:
            old = data.get(key)
            if isinstance(old, dict) and old.get("e"):
                return False
            if old is None:
                return False
            data[key] = dict(record)
            return True

        return rewrite_snapshots(self.store.contents_path, scrub)

    def all_texts(self) -> dict[int, str]:
        """全库明文正文；密文记录一律不出现（聚合与索引的公共入口）。"""
        out: dict[int, str] = {}
        for key, rec in self.store.contents.items():
            try:
                nid = int(key)
            except (TypeError, ValueError):
                continue
            if isinstance(rec, dict):
                if rec.get("e"):
                    continue
                out[nid] = str(rec.get("c") or "")
            else:
                out[nid] = str(rec)
        return out


def _content_record(old: Any, text: str, encrypted: bool = False) -> dict[str, Any]:
    """正文记录统一形状 {"c": 文本, "e": 加密标记}；原记录里的其余键保留。

    LazyText 必须换成普通 dict：否则保存后记录仍带着「未加载」标记，
    下次 get("c") 会把刚写的新正文用旧文件覆盖回内存。
    """
    if isinstance(old, content_files.LazyText):
        old = dict(old)
    rec = old if isinstance(old, dict) else {}
    rec["c"] = text
    rec["e"] = 1 if encrypted else 0
    return rec
