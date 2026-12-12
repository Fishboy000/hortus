"""统一数据访问接口。

对外只暴露 NodeRepo / ContentRepo，**任何地方都不许绕过这里直接读写 JSON**
（禁区 11：绕过 Repository 未来换 SQLite 会全面失守）。

garden.json 顶层除了 nodes 还有 password / settings / trash 等键，写回时必须原样保留，
所以内存里保留整份 raw 文档，只替换自己负责的键。
"""

from __future__ import annotations

import logging
import threading

from app.core import passwords
from app.core.clock import TIME_FMT, now_str          # noqa: F401  兼容既有 import 来源
from app.core.models import Node, normalize_tags
from app.core.tree import (
    build_children_map, build_index, insert_ordered, iter_descendant_ids,
)
from app.data import content_files
from app.data.content_repo import ContentRepo          # noqa: F401  兼容旧 import 来源
from app.data.json_store import atomic_write, load_json, rewrite_snapshots
from app.data.repository_batch import NodeBatchMixin
from app.errors import NODE_NOT_FOUND, CYCLE_DETECTED, AppError, invalid_arg

logger = logging.getLogger(__name__)


class GardenStore:
    """持有 garden.json 与 node_contents.json 的内存副本。"""

    def __init__(self, garden_path, contents_path, backup_keep: int = 10):
        self.garden_path = garden_path
        self.contents_path = contents_path
        self.backup_keep = backup_keep
        self.raw: dict = {}
        self.contents: dict = {}
        self._nodes: list[Node] | None = None
        # storage v2：有 contents/index.json 就按篇读写；没有就还走旧的整份 JSON。
        # 两种模式共用 self.contents 这个内存字典，上层聚合读取不用改。
        self.file_mode = False
        self.content_index: dict = {}
        # 重读钩子：备份恢复 / 导回会把磁盘上的库整个换掉，此时任何基于旧库的
        # 会话状态（例如加密数据密钥）都必须作废。回调由装配层挂上，仓储层不认业务。
        self.on_reload = None
        # 整库互斥：HTTP/WS 每个请求一个线程，备份恢复/导回还有自己的后台线程。
        # 之前「next_id = max+1」与「读-改-写」都没有串行化，两个请求同时建节点
        # 会拿到同一个 id；恢复库的同时有请求在写，内存里的旧库还会被存回磁盘。
        # 传输层（Api.invoke）与 load 共用这把锁，粗粒度但每次写只有毫秒级。
        self.lock = threading.RLock()

    def load(self) -> None:
        with self.lock:
            self.raw = load_json(self.garden_path, {}) or {}
            legacy = load_json(self.contents_path, {}) or {}
            self.file_mode = content_files.is_ready(self.garden_path.parent)
            if self.file_mode:
                self.contents, self.content_index = content_files.load_all(
                    self.garden_path.parent, legacy, lazy=True)
            else:
                self.contents, self.content_index = legacy, {}
            self.raw.setdefault("nodes", [])
            if self.file_mode:
                # 正文保存不再整写 garden.json，updated_at 以索引为准；不补这一步，
                # 重启后「最近修改」会退回上一次结构变动的时间。
                self._hydrate_content_times()
            self._nodes = None
            if self.on_reload is not None:
                try:
                    self.on_reload()
                except Exception:                # noqa: BLE001 - 钩子不能挡住数据加载
                    logger.warning("数据重读钩子执行失败", exc_info=True)
            logger.info("数据已加载：节点 %d，正文 %d",
                        len(self.raw["nodes"]), len(self.contents))

    def _hydrate_content_times(self) -> None:
        for node in self.raw["nodes"]:
            meta = self.content_index.get(str(node.get("id")))
            if isinstance(meta, dict) and meta.get("u"):
                node["updated_at"] = meta["u"]

    @property
    def nodes(self) -> list[Node]:
        if self._nodes is None:
            self._nodes = [Node.from_dict(d) for d in self.raw.get("nodes", [])]
        return self._nodes

    def invalidate(self) -> None:
        self._nodes = None

    def persist_nodes(self) -> None:
        with self.lock:
            self.raw["nodes"] = [n.to_dict() for n in self.nodes]
            self.raw["last_modified"] = now_str()
            atomic_write(self.garden_path, self.raw, self.backup_keep)

    def persist_contents(self) -> None:
        """整份写回：仅 legacy 模式，或迁移/导出等显式全量场景使用。"""
        with self.lock:
            if self.file_mode:
                self._write_all_contents()
            else:
                atomic_write(self.contents_path, self.contents, self.backup_keep)

    def _write_all_contents(self) -> None:
        root = content_files.root_of(self.garden_path.parent)
        items = {}
        for key, rec in self.contents.items():
            if not str(key).isdigit():
                continue
            text, encrypted, stamp = _record_parts(rec)
            meta = content_files.write_one(root, items, int(key), text, encrypted)
            if stamp:
                meta["u"] = stamp
        content_files.write_index(root, items)
        self.content_index = items


class NodeRepo(NodeBatchMixin):
    """节点元数据读写。不含业务判断（能否删、能否移由 service 定）。"""

    def __init__(self, store: GardenStore):
        self.store = store

    # ---------------- 读 ----------------
    def all(self) -> list[Node]:
        return self.store.nodes

    @property
    def raw(self) -> dict:
        """garden.json 顶层原始字典（只读视图；写入一律走 persist_nodes）。"""
        return self.store.raw

    def get(self, node_id: int) -> Node:
        node = build_index(self.store.nodes).get(int(node_id))
        if node is None:
            raise AppError(NODE_NOT_FOUND, f"节点不存在：{node_id}")
        return node

    def children_of(self, parent_id: int | None) -> list[Node]:
        return build_children_map(self.store.nodes).get(parent_id, [])

    # ---------------- 写 ----------------
    def next_id(self) -> int:
        return max((n.id for n in self.store.nodes), default=0) + 1

    def next_order(self, parent_id: int | None) -> int:
        kids = self.children_of(parent_id)
        return max((k.order or 0 for k in kids), default=0) + 1

    def add(self, node: Node) -> Node:
        self.store.nodes.append(node)
        self.store.persist_nodes()
        return node

    def add_many(self, nodes: list[Node]) -> None:
        """批量加回（回收站恢复用）：只写一次盘，避免 N 次全量写。"""
        self.store.nodes.extend(nodes)
        self.store.persist_nodes()

    def set_login_password_hash(self, record: str) -> None:
        """登录口令升级为哈希：写新键、删明文，一次落盘；失败回滚内存副本。"""
        raw = self.store.raw
        snapshot = dict(raw)
        raw["password_hash"] = record
        raw.pop("password", None)
        try:
            self.store.persist_nodes()
        except Exception:
            raw.clear()
            raw.update(snapshot)
            raise

    def set_login_background(self, path: str) -> None:
        """登录背景图路径写入顶层 login_background；空串 = 恢复默认渐变。

        与 set_login_password_hash 同一套「先改内存、落盘失败回滚」口径。
        """
        raw = self.store.raw
        snapshot = dict(raw)
        raw["login_background"] = path
        try:
            self.store.persist_nodes()
        except Exception:
            raw.clear()
            raw.update(snapshot)
            raise

    def set_login_disabled(self, disabled: bool) -> None:
        """登录门禁开关：写顶层 login_disabled；启用时删键，不留 False 噪音。

        与 set_login_password_hash 同一套「先改内存、落盘失败回滚」口径；
        口令本体不动，关掉再打开仍用原来那把锁。
        """
        raw = self.store.raw
        snapshot = dict(raw)
        if disabled:
            raw["login_disabled"] = True
        else:
            raw.pop("login_disabled", None)
        try:
            self.store.persist_nodes()
        except Exception:
            raw.clear()
            raw.update(snapshot)
            raise

    def scrub_login_password_snapshots(self, plaintext: str, record: str) -> int:
        """滚动快照里残留的明文口令同样升级成哈希（不产生新快照）。"""
        def scrub(data: dict) -> bool:
            saved = data.get("password")
            if not isinstance(saved, str) or saved == "":
                return False
            data.pop("password", None)
            data["password_hash"] = record if saved == plaintext else passwords.hash_password(saved)
            return True

        return rewrite_snapshots(self.store.garden_path, scrub)

    def update(self, node_id: int, patch: dict) -> Node:
        node = self.get(node_id)
        for key in ("name", "type", "is_starred", "order"):
            if key in patch and patch[key] is not None:
                setattr(node, key, patch[key])
        if "tags" in patch:
            node.tags = normalize_tags(patch["tags"])
        node.updated_at = now_str()
        self.store.persist_nodes()
        return node

    def touch(self, node_id: int, stamp: str | None = None) -> Node:
        """只刷 updated_at：分片模式下不整写 garden.json（正文保存的常见路径）。"""
        node = self.get(node_id)
        node.updated_at = stamp or now_str()
        if not self.store.file_mode:
            self.store.persist_nodes()
        return node

    def rewrite_tags(self, mapping: dict[str, str], drop: set[str]) -> int:
        """按精确映射重写全部节点标签、移除 drop 中的标签，只写一次盘。

        前缀语义（如整棵子树搬家）由 service 展开成具体路径后传进来，
        仓储层不做业务判断。返回内容有变化的节点数。
        """
        changed = 0
        for node in self.store.nodes:
            old = node.tags
            new = normalize_tags([
                mapping.get(t, t) for t in old if t not in drop
            ])
            if new != old:
                node.tags = new
                node.updated_at = now_str()
                changed += 1
        if changed:
            self.store.persist_nodes()
        return changed

    def move(self, node_id: int, new_parent: int | None, order: int | None = None,
             index: int | None = None) -> Node:
        """换父级。index 给了就插到「新父级显示序列的第几位」并整层重编号；
        没给就照旧（order 指定，或追加到末尾）。两种口径都先做完校验再动数据。"""
        node = self.get(node_id)
        by_id = build_index(self.store.nodes)
        if new_parent is not None and new_parent not in by_id:
            raise AppError(NODE_NOT_FOUND, f"目标父节点不存在：{new_parent}")
        if new_parent is not None:
            subtree = set(iter_descendant_ids(build_children_map(self.store.nodes), node_id))
            if new_parent in subtree:
                raise AppError(CYCLE_DETECTED, "不能把节点移动到它自己或它的子节点下")
        node.parent_id = new_parent
        node.updated_at = now_str()
        if index is None:
            node.order = self.next_order(new_parent) if order is None else order
        else:
            self._reindex_children(new_parent, node, index)
        self.store.persist_nodes()
        return node

    def _reindex_children(self, parent_id: int | None, node: Node, index: int) -> None:
        """把 node 插进新父级并整层重写 order=0..n。

        **只改 order，不碰兄弟的 updated_at**：调整顺序不是编辑内容，
        让一排节点集体「最后修改」变成本次移动的时间是假的。
        """
        ordered, _pos = insert_ordered(self.children_of(parent_id), node, index)
        for pos, each in enumerate(ordered):
            each.order = pos

    def remove(self, node_id: int) -> list[int]:
        """物理移除该节点及其后代，返回被移除的 id（调用方负责先记回收站）。"""
        node = self.get(node_id)
        subtree = set(iter_descendant_ids(build_children_map(self.store.nodes), node_id))
        self.store._nodes = [n for n in self.store.nodes if n.id not in subtree]
        logger.info("移除节点 %s（含后代共 %d 个）", node.id, len(subtree))
        return sorted(subtree)

    def drop_from_disk(self) -> None:
        self.store.persist_nodes()


def _record_parts(rec) -> tuple[str, bool, str]:
    """正文记录 → (文本, 是否密文, updated_at)；兼容极老的纯字符串。"""
    if isinstance(rec, dict):
        return (str(rec.get("c") or ""), bool(rec.get("e")),
                str(rec.get("u") or ""))
    return str(rec or ""), False, ""
