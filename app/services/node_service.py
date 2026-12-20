"""节点用例编排。

本文件示范「薄编排」：每个用例读起来像目录——取 → 算 → 存 → 通知，
步骤细节全部下沉到 core 纯函数与 repo。
"""

from __future__ import annotations

import logging
import time

from app.core import canvas_ref
from app.config import CONFIG
from app.core.models import TYPE_FOLDER, TYPE_NOTE, Node
from app.core.node_naming import confirm_new_node
from app.core.trash import snapshot_subtree
from app.core.agent_tree import build_view, resolve_path
from app.core.tree import (build_children_map, build_index, build_path, build_tree,
                           iter_descendant_ids)
from app.data.repository import ContentRepo, NodeRepo, now_str
from app.errors import ENCRYPTION_LOCKED, AppError, invalid_arg, not_found
from app.events import emit

logger = logging.getLogger(__name__)
VALID_TYPES = {TYPE_FOLDER, TYPE_NOTE}

# 标签预算：一次写 200 个标签以前会被安静收下，标签树、筛选与统计都跟着变慢
# （2026-11-28 体检 P2-27）。上限按「正常用得上」给足，撞上明确报错。
MAX_TAGS = 64
MAX_TAG_CHARS = 64


def _check_tag_budget(tags) -> None:
    if not isinstance(tags, (list, tuple)):
        return                     # 形状不对交给 normalize_tags 收拾（老数据也要能载入）
    if len(tags) > MAX_TAGS:
        raise invalid_arg(f"标签最多 {MAX_TAGS} 个，收到 {len(tags)} 个")
    for tag in tags:
        text = str(tag).strip()
        if len(text) > MAX_TAG_CHARS:
            raise invalid_arg(f"单个标签最长 {MAX_TAG_CHARS} 字：{text[:20]}…")


class NodeService:
    def __init__(self, node_repo: NodeRepo, content_repo: ContentRepo, dir_sync=None,
                 encryption=None):
        self.nodes = node_repo
        self.contents = content_repo
        # 附件目录同步（可选）：节点改名/移动/删除时让磁盘目录跟着走。
        # 用依赖注入而不是 import 附件模块——services 之间禁止互相 import。
        self.dir_sync = dir_sync
        # 加密服务（可选）：加密节点的读要解密、写要重新加密。
        # 同样是注入，不在本模块 import EncryptionService。
        self.encryption = encryption
        # 节点内容历史（可选）：由 bootstrap 挂载，避免构造参数越过红线。
        # 没挂上时 save_content 行为与改动前完全一致。
        self.history = None
        # 上次把 recent_nodes 落盘的时刻；-inf 保证第一次调用必定写盘
        self._recent_written_at = float("-inf")

    # ---------------- 读 ----------------
    def get_tree(self) -> list[dict]:
        return build_tree(self.nodes.all())

    def get_view(self, parent_id: int | None = None, depth: int = 2,
                 folders_only: bool = True, chains=None) -> dict:
        """结构视图：按层取，引用节点与真实子节点并列，只带 id / 名称 / 路径 / 子计数。

        `get_tree` 是给左树渲染的，一次给全库且每个节点带标签星标；这里能只列
        目录、只取几层，并交代「共多少 / 显示多少 / 有没有被截」。`chains` 是范围
        模式下的可见位置链（`app/core/agent_tree.py::display_paths`），传了按它写 path。
        """
        return build_view(self.nodes.all(), parent_id, depth, folders_only, chains)

    def find_by_path(self, text: str):
        """「草稿箱 / 项目」→ 节点；重名给候选，找不到报 NODE_NOT_FOUND。

        重名不替调用方挑一个：挂错父节点等于把内容塞进别人目录，
        让它拿候选 id 自己决定，比猜一次便宜。
        """
        found = resolve_path(self.nodes.all(), text)
        if found["ok"]:
            return found["node"]
        if found["candidates"]:
            names = "、".join(f"#{n.id} {n.name}" for n in found["candidates"])
            raise invalid_arg(f"路径「{text}」有歧义，换个 id 再来：{names}")
        raise not_found("路径", text)

    def get_stats(self) -> dict:
        """欢迎页统计：节点数 / 有正文的节点数 / 正文记录数 / 总字符数。只读聚合，不改数据。"""
        nodes = self.nodes.all()
        texts = self.contents.all_texts()
        return {"nodes": len(nodes),
                "content_nodes": sum(1 for text in texts.values() if text.strip()),
                "content_records": len(texts),
                "chars": sum(len(text) for text in texts.values())}

    def get_recent(self, limit: int = 10) -> list[dict]:
        """最近访问：取 recent_nodes，**按访问时间倒序**（时间存在同级的 recent_at 里）。

        只用 id 列表排不出先后（legacy 顺序被多端写过，看起来是乱的）；
        recent_at 是 v2 记的 {id: ISO 时间}，新打开的一次会刷新。
        没有时间戳的老条目排在后面，保持它们在列表里的原顺序。只读，不改数据。
        """
        raw_ids = self._recent_ordered_ids()
        index = build_index(self.nodes.all())
        out: list[dict] = []
        seen: set[int] = set()
        for raw_id in raw_ids:
            try:
                node_id = int(raw_id)
            except (TypeError, ValueError):
                continue
            node = index.get(node_id)
            if node is None or node_id in seen:
                continue
            seen.add(node_id)
            out.append({
                "id": node.id,
                "name": node.name,
                "type": node.type,
                "path": [item["name"] for item in build_path(index, node.id)],
            })
            if len(out) >= max(0, limit):
                break
        return out

    def _recent_ordered_ids(self) -> list[int]:
        """recent_nodes 按 recent_at 倒序；没时间戳的按原顺序垫后。"""
        seen: set[int] = set()
        ids: list[int] = []
        for raw in self.nodes.raw.get("recent_nodes") or []:
            try:
                node_id = int(raw)
            except (TypeError, ValueError):
                continue
            if node_id in seen:
                continue
            seen.add(node_id)
            ids.append(node_id)
        times = self.nodes.raw.get("recent_at") or {}
        stamped = [i for i in ids if str(i) in times]
        stamped.sort(key=lambda i: str(times.get(str(i)) or ""), reverse=True)
        plain = [i for i in ids if str(i) not in times]
        return stamped + plain

    def touch_recent(self, node_id: int) -> dict:
        """把节点置顶到 recent_nodes，「最近访问」就能跟着知识库走、不只留本机。

        写盘节流见 CONFIG["recent_write_gap"]：内存里的 recent_nodes 始终是最新的，
        别的操作落盘时会顺带写下去，所以节流不会丢状态，只是推迟落盘。
        """
        node = self.nodes.get(node_id)
        current = self._recent_ids()
        fresh = [node_id] + [item for item in current if item != node_id]
        fresh = fresh[:CONFIG["recent_limit"]]
        self.nodes.store.raw["recent_nodes"] = fresh
        # 顺手记下访问时间：没有它，「历史浏览」只能按 id 列表的顺序排，看起来是乱的
        times = dict(self.nodes.store.raw.get("recent_at") or {})
        times[str(node_id)] = time.strftime("%Y-%m-%d %H:%M:%S")
        keep = {str(i) for i in fresh}
        self.nodes.store.raw["recent_at"] = {k: v for k, v in times.items() if k in keep}
        if fresh == current:
            return {"name": node.name, "changed": False, "written": False}
        now = time.monotonic()
        if now - self._recent_written_at < CONFIG["recent_write_gap"]:
            return {"name": node.name, "changed": True, "written": False}
        self._recent_written_at = now
        self.nodes.store.persist_nodes()
        logger.info("最近访问置顶「%s」，共 %d 条", node.name, len(fresh))
        return {"name": node.name, "changed": True, "written": True}

    def _recent_ids(self) -> list[int]:
        """库里 recent_nodes 的整数版；脏条目跳过不崩。"""
        out: list[int] = []
        for raw in self.nodes.raw.get("recent_nodes") or []:
            try:
                out.append(int(raw))
            except (TypeError, ValueError):
                continue
        return out

    def get_detail(self, node_id: int) -> dict:
        """一次拿全：节点 + 面包屑 + 正文。减少前端往返。

        加密笔记在未解锁时只返回 locked=true + 空正文；前端据此显示解锁占位，
        而不是把 Fernet token 当正文灌进编辑器。
        """
        node = self.nodes.get(node_id)
        path = build_path(build_index(self.nodes.all()), node.id)
        text, is_cipher = self.contents.get_record(node.id)
        locked = False
        if is_cipher:
            if self.encryption is not None and self.encryption.unlocked:
                text = self.encryption.decrypt(text)
            else:
                text, locked = "", True
        return {
            "node": _node_brief(node),
            "path": path,
            "content": text,
            "locked": locked,
        }

    # ---------------- 写 ----------------
    def create_node(self, name: str, parent_id: int | None = None,
                    node_type: str = TYPE_NOTE,
                    allow_duplicate_names: bool = False) -> dict:
        clean = confirm_new_node(name, parent_id, node_type, self.nodes.all(),
                                 allow_duplicate=allow_duplicate_names)

        node = Node(
            id=self.nodes.next_id(),
            name=clean,
            parent_id=parent_id,
            type=node_type,
            order=self.nodes.next_order(parent_id),
            created_at=now_str(),
            updated_at=now_str(),
        )
        self.nodes.add(node)
        emit("node:created", {"id": node.id, "parent_id": parent_id})
        emit("tree:reloaded", {})
        logger.info("新建节点 %s「%s」", node.id, node.name)
        return _node_brief(node)

    def update_node(self, node_id: int, patch: dict) -> dict:
        if not patch:
            raise invalid_arg("没有需要更新的字段")
        if "type" in patch and patch["type"] not in VALID_TYPES:
            raise invalid_arg(f"未知节点类型：{patch['type']}")
        _check_tag_budget(patch.get("tags"))
        old_parts = self._dir_parts(node_id)
        # 改名会让子树里每篇笔记的画布路径一起变；只有 name 真的在 patch 里才需要快照
        before = self._canvas_paths(node_id) if "name" in patch else None
        node = self.nodes.update(node_id, patch)
        self._sync_dir(old_parts, node_id, before)
        emit("node:updated", {"id": node.id})
        emit("tree:reloaded", {})
        return _node_brief(node)

    def save_content(self, node_id: int, text: str) -> dict:
        node = self.nodes.get(node_id)                 # 校验存在
        saved_at = now_str()
        # 历史服务要的是「盘上的记录」，不是入参明文：加密节点存的是密文，
        # 绝不能把 text 直接交给历史层。before 用来补「编辑前」那一版。
        before = self.contents.get_record(node_id)
        if node.is_encrypted:
            if self.encryption is None or not self.encryption.unlocked:
                raise AppError(ENCRYPTION_LOCKED, "该笔记已加密，解锁后才能修改")
            self.contents.save(node_id, self.encryption.encrypt(text),
                               encrypted=True, stamp=saved_at)
        else:
            self.contents.save(node_id, text, stamp=saved_at)
        after = self.contents.get_record(node_id)
        if self.history is not None:
            self.history.observe(node_id, before, after)
        self.nodes.touch(node_id, saved_at)      # 分片模式不整写 garden.json
        emit("node:updated", {"id": node_id})
        return {"id": node_id, "saved_at": saved_at}

    def move_node(self, node_id: int, new_parent: int | None,
                  index: int | None = None, move_files: bool = True) -> dict:
        """move_files=False 是逃生门：只改记录归属，附件目录留在原地。

        index 是拖拽插位（新父级显示序列的第几位，不含自身）；不传就追加到末尾。
        """
        old_parts = self._dir_parts(node_id)
        before = self._canvas_paths(node_id) if move_files else None
        node = self.nodes.move(node_id, new_parent, None, index)
        if move_files:
            self._sync_dir(old_parts, node_id, before)
        emit("tree:reloaded", {})
        return _node_brief(node)

    def delete_node(self, node_id: int) -> dict:
        """软删：整棵子树的节点 + 正文一并存进 garden.json 的 trash（回收站 P2 再实现 UI）。

        注意必须逐个节点存快照——只存父节点会丢掉子笔记的正文。
        附件目录移进 `_trash/`，不做物理删除。
        删除后同时清理其它节点对这些节点的引用（referenced_node_ids），避免留下悬空引用。
        """
        node = self.nodes.get(node_id)
        old_parts = self._dir_parts(node_id)
        snapshot = snapshot_subtree(self.nodes.all(), self.contents, node, now_str())
        removed = self.nodes.remove(node_id)
        # 先记回收站、再落盘：节点与快照落在同一次 persist_nodes 里。旧顺序是先
        # drop_from_disk 再 append(snapshot) 再写一次盘，中间崩溃 / 进程被杀 /
        # 写盘失败就是「节点没了、回收站里也没有」——只剩 .bak 滚动快照能救，
        # 而它只留 10 份，高频删除会被轮转掉。与 batch_service.delete_nodes 同口径。
        trash = self.nodes.store.raw.get("trash")
        if not isinstance(trash, list):          # trash 被写坏时重建，别把快照丢掉
            trash = self.nodes.store.raw["trash"] = []
        trash.append(snapshot)
        self.nodes.drop_from_disk()
        self.contents.remove(removed)
        if self.dir_sync is not None and old_parts:
            self.dir_sync.archive(old_parts, node_id)

        # 清理其它节点对已删节点的引用（引用存的是 id，节点没了就成了悬空引用）
        self._prune_references(removed)

        emit("node:deleted", {"id": node_id, "removed": removed})
        emit("tree:reloaded", {})
        logger.info("删除节点 %s，连带 %d 个后代，已存快照 %d 条",
                    node_id, len(removed) - 1, snapshot["count"])
        return {"id": node_id, "removed": removed}

    def _prune_references(self, removed_ids: set[int]) -> None:
        """从所有节点的 referenced_node_ids 里摘掉已删除的节点 id。

        引用存 id 而非名字，所以节点移动（只改 parent_id）不会断链；但删除会让
        引用变悬空——这里统一清理，让引用锚点始终有效。

        **白板那一半也在这里补**：画布里的「引用笔记」卡反解出的 id 存在附件记录的
        `referenced_node_ids` 上（不在节点上），只扫 nodes 会把它漏掉，白板层级里
        就会多出一行指向已删节点的悬空引用。只改记录、不碰 `.canvas` 文件
        （文件是用户内容，节点删除不该改写它）。
        """
        removed = set(removed_ids)
        changed = False
        for other in self.nodes.all():
            refs = other.referenced_node_ids or []
            kept = [r for r in refs if r not in removed]
            if len(kept) != len(refs):
                other.referenced_node_ids = kept
                changed = True
        attachments = self.nodes.store.raw.get("attachments")
        if isinstance(attachments, list) and canvas_ref.prune(attachments, removed):
            changed = True
        if changed:
            self.nodes.store.persist_nodes()

    # ---------------- 附件目录钩子 ----------------
    def _dir_parts(self, node_id: int) -> tuple[str, ...]:
        """节点当前目录段；没有注入 dir_sync 或算失败时返回空（=不同步）。"""
        if self.dir_sync is None:
            return ()
        try:
            return self.dir_sync.parts_of(node_id)
        except Exception:                            # noqa: BLE001 - 不能挡住节点操作
            logger.warning("计算附件目录失败：节点 %s", node_id, exc_info=True)
            return ()

    def _sync_dir(self, old_parts, node_id: int, before: dict | None = None) -> None:
        """目录跟着节点走；`before` 是改动前的笔记路径表，用来补白板里的引用卡。

        `old_parts` 为空（根层节点）时也要走：根节点没有附件目录可搬，
        但它一改名，**整棵树**的笔记路径都变，画布里的引用卡一样要补。
        """
        if self.dir_sync is None:
            return
        try:
            note_map = None
            if before is not None:
                note_map = _note_map(before, self._canvas_paths(node_id))
            self.dir_sync.sync(old_parts, self.dir_sync.parts_of(node_id), note_map)
        except Exception as exc:                     # noqa: BLE001 - 目录同步失败不阻塞写
            logger.warning("附件目录同步失败（节点 %s）：%s", node_id, exc)

    def _canvas_paths(self, node_id: int) -> dict[int, str]:
        """本子树每篇笔记在画布里会写成什么路径（原始名链，与前端 `store.pathNames` 同口径）。

        画布 `file` 卡存的是路径而不是 id，节点改名 / 移动后这些路径会过期。
        这里在操作前后各算一次，两者的差就是白板要补的链。
        """
        nodes = self.nodes.all()
        index = build_index(nodes)
        groups = build_children_map(nodes)
        out: dict[int, str] = {}
        for nid in iter_descendant_ids(groups, node_id):
            chain = build_path(index, nid)
            if chain:
                out[nid] = "/".join(p["name"] for p in chain) + ".md"
        return out


def _note_map(before: dict[int, str], after: dict[int, str]) -> dict[str, str]:
    """改名 / 移动前后的笔记路径差：旧路径（小写）→ 新路径。

    只收「新旧都在、而且真的变了」的；没变的别塞进表里，免得白板处理一圈空转。
    """
    return {old.casefold(): after[nid] for nid, old in before.items()
            if (new := after.get(nid)) and new != old}


def _node_brief(node: Node) -> dict:
    return {
        "id": node.id,
        "name": node.name,
        "parent_id": node.parent_id,
        "type": node.type,
        "tags": list(node.tags),
        "is_starred": node.is_starred,
        "is_encrypted": node.is_encrypted,
        "created_at": node.created_at,
        "updated_at": node.updated_at,
    }
