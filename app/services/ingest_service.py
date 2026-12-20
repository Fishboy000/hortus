"""外部 agent 的写入用例：一次调用把「建节点 + 写正文」做成一篇。

和 `QuickNoteService` 同构——创建与写正文都走 `NodeService`，本模块不绕过既有
用例：命名判重（`confirm_new_node`）、`next_id` 分配、分片落盘、正文历史、
事件广播全部沿用，所以写进来的节点与界面里新建的没有任何区别。

为什么不用园丁的计划层：园丁的口径是「模型提议 → 用户勾选 → 执行」；外部调用
由用户主动发起、内容由用户指定，语义上等于用户自己在界面上点，不需要二次确认。
需要撤销时删节点即可（软删进回收站，可还原）。

依赖由 bootstrap 注入，**不 import 任何其它 service**（R3）。
"""

from __future__ import annotations

import logging

from app.config import CONFIG
from app.core import gardener_plan as gp
from app.core.agent_tree import chain_text
from app.core.models import TYPE_FOLDER, TYPE_NOTE
from app.errors import ATTACHMENT_NOT_FOUND, AppError, invalid_arg
from app.events import emit
from app.core.ingest_models import IngestGuards, NoteSpec, TreeQuery
from app.core.ingest_read import IngestReadMixin

logger = logging.getLogger(__name__)

# 允许外部传入的节点类型：写正文与挂附件的场景只需要这两类。
VALID_TYPES = frozenset({TYPE_NOTE, TYPE_FOLDER})


class IngestService(IngestReadMixin):
    def __init__(self, node_service, attachments_ops=None, attachments=None, guards=None):
        self.node_service = node_service
        self.attachments = attachments_ops      # 写侧：import_file
        self.attachment_view = attachments      # 读侧：total() / node_attachments()
        guards = guards or IngestGuards()
        self.scope = guards.scope
        self.trash = guards.trash
        self.audit = guards.audit

    # ---------------- 读：连通性自检 ----------------
    def ping(self) -> dict:
        """不写盘：只证明服务在、库在读。统计口径与欢迎页一致（NodeService.get_stats）。

        带范围摘要：外部 agent 第一句就该知道「有没有被授权、能不能覆盖/删除」，
        否则它会先看到一堆统计，再在第一次写入时才发现没有范围。
        """
        out = {**self.node_service.get_stats(), "agent": True,
               "attachments": self._attachment_total()}
        if self.scope is not None:
            out["scope"] = {**self.scope.summary(),
                            "allow_overwrite": self.scope.policy()["allow_overwrite"],
                            "allow_delete": self.scope.policy()["allow_delete"]}
        return out

    # ---------------- 写：一篇笔记 ----------------
    def upsert(self, spec: NoteSpec) -> dict:
        """建一篇笔记并写正文；`reuse=True` 时同名同父同类型直接改写正文。

        reuse 的默认值是 False：agent 重试撞名时应该收到 `NODE_NAME_EXISTS`，
        由调用方决定「换名」还是「就往那篇里写」——静默覆盖是最坏的默认。
        """
        title, text, kind, tag_list = _parse(spec)
        if self.scope is not None:
            self.scope.require_parent(spec.parent_id)
        existing = self._find(title, spec.parent_id, kind) if spec.reuse else None
        if existing is not None:
            if self.scope is not None:
                self.scope.require_overwrite(existing.id)
            out = self._reuse(existing, text, tag_list)
        else:
            node = self.node_service.create_node(name=title, parent_id=spec.parent_id,
                                                 node_type=kind)
            self._write(node, kind, text, tag_list)
            out = {**self._view(node["id"]), "reused": False}
        _notify_changed([out["id"]], out.get("parent_id"))
        self._audit("upsert", id=out["id"], name=out.get("name"),
                    parent_id=out.get("parent_id"), reused=bool(out.get("reused")),
                    content_len=out.get("content_len"))
        return out

    def _write(self, node, kind: str, text: str, tag_list: list) -> None:
        try:
            if text:
                self.node_service.save_content(node["id"], text)
            if tag_list:
                self.node_service.update_node(node["id"], {"tags": tag_list})
        except Exception:
            # 建了节点却写不进正文：补偿删掉，别在树里留一个空壳。
            # 软删进回收站，用户仍能还原；不静默吞掉原异常。
            logger.warning("写入失败，回滚新建节点 %s", node["id"], exc_info=True)
            _try_rollback(self.node_service, node["id"])
            raise

    def _reuse(self, node, text: str, tags: list) -> dict:
        if text:
            self.node_service.save_content(node.id, text)
        if tags:
            self.node_service.update_node(node.id, {"tags": tags})
        return {**self._view(node.id), "reused": True}

    def _find(self, name: str, parent_id: int | None, node_type: str):
        """同父 + 同类型 + 同名（精确比较，与 node_naming.find_conflict 同口径）。"""
        for node in self.node_service.nodes.all():
            if (node.parent_id == parent_id and node.type == node_type
                    and node.name == name):
                return node
        return None

    def _view(self, node_id: int) -> dict:
        detail = self.node_service.get_detail(node_id)
        node = detail["node"]
        chain = self._display_chain(node_id) or detail.get("path") or []
        return {
            "id": node["id"], "name": node["name"], "type": node.get("type"),
            "parent_id": chain[-2]["id"] if len(chain) > 1 else node.get("parent_id"),
            "path": chain_text(chain),
            "content_len": len((detail.get("content") or "").strip()),
        }

    # ---------------- 写：一个附件 ----------------
    def import_attachment(self, node_id: int, source: str, name: str = "") -> dict:
        """把本机文件复制进该节点的附件目录，并建一条记录。

        归属由 `import_file` 的 node_id 决定——节点的附件目录就是它在树上的投影，
        所以导完立刻能在文件管理器里看到，和界面上拖进去的效果一致。
        """
        if self.attachments is None:
            raise invalid_arg("附件服务不可用")
        if self.scope is not None:
            self.scope.require_write(node_id)
        result = self.attachments.import_file(node_id, source, name)
        out = {**result, "node_id": node_id}
        self._audit("attach", node_id=node_id, id=out.get("id"),
                    name=out.get("name") or out.get("original_name"))
        return out

    # ---------------- 删：节点 / 附件 ----------------
    def delete_node(self, node_id: int, dry_run: bool = False) -> dict:
        """删一棵子树：走 `NodeService.delete_node` 软删进回收站，可还原。

        `dry_run=True` 只报「会删什么」——外部调用删错一个父节点就是整棵子树，
        让调用方先看一眼再确认。计数在删前算，删后拿 `removed` 复核。
        """
        detail = self.node_service.get_detail(node_id)      # 不存在即 NODE_NOT_FOUND
        if self.scope is not None:
            self.scope.require_delete(node_id)
        parent_id = detail["node"].get("parent_id")
        ids = _subtree_ids(self.node_service.nodes.all(), node_id)
        chain = self._display_chain(node_id) or detail.get("path") or []
        out = {"id": node_id, "name": detail["node"]["name"],
               "path": chain_text(chain),
               "removed_count": len(ids), "dry_run": dry_run}
        if dry_run:
            return out
        removed = self.node_service.delete_node(node_id)["removed"]
        _notify_changed(removed, parent_id, deleted=True)
        out = {**out, "removed_count": len(removed), "trash": True}
        self._audit("delete_node", id=node_id, name=out.get("name"),
                    parent_id=parent_id, removed_count=len(removed))
        return out

    def delete_attachment(self, att_id: str, dry_run: bool = False) -> dict:
        """删一个附件：文件进系统回收站，记录与各节点引用一并清理。

        和界面删除同一个 `AttachmentOps.delete`；`dry_run` 只回名字与落点，
        让调用方确认「删的是这一个」，不碰盘。
        """
        if self.attachments is None:
            raise invalid_arg("附件服务不可用")
        brief = _attachment_brief(self.attachment_view, att_id)
        if self.scope is not None:
            self.scope.require_attachment_delete(brief.get("node_id"))
        if dry_run:
            return {**brief, "dry_run": True}
        out = {**brief, **self.attachments.delete(att_id), "dry_run": False}
        self._audit("delete_attachment", id=att_id, node_id=brief.get("node_id"),
                    name=brief.get("name"))
        return out

    def _audit(self, action: str, **fields) -> None:
        if self.audit is not None:
            self.audit.record(action, **fields)


def _notify_changed(ids: list[int], parent_id=None, deleted: bool = False) -> None:
    """外部写入 / 删除后单独广播：前端只对这一条清缓存并重载当前正文。

    不复用 `node:updated`：界面自己的自动保存也发那条，前端全局订阅会形成刷新回路；
    `agent:changed` 只有外部入口会发，语义干净。
    """
    emit("agent:changed", {"ids": [int(i) for i in ids],
                           "parent_id": parent_id, "deleted": bool(deleted)})


def _subtree_ids(nodes, root_id: int) -> list[int]:
    """根 + 全部后代 id（按 parent_id 走）。带 seen 防脏数据成环。"""
    children: dict = {}
    for node in nodes:
        children.setdefault(node.parent_id, []).append(node.id)
    out, queue, seen = [], [root_id], {root_id}
    while queue:
        current = queue.pop()
        out.append(current)
        for child in children.get(current, ()):
            if child not in seen:
                seen.add(child)
                queue.append(child)
    return out


def _attachment_brief(view, att_id: str) -> dict:
    """删除前的身份信息：名字 / 落点 / 归属节点。找不到直接报，不冒充删过。"""
    for entry in (view.entries() if view is not None else []):
        if entry.get("id") == att_id:
            rel = str(entry.get("relative_path") or "")
            name = entry.get("original_name") or rel.rsplit("/", 1)[-1]
            return {"id": att_id, "name": name, "rel": rel,
                    "node_id": entry.get("node_id")}
    raise AppError(ATTACHMENT_NOT_FOUND, f"附件不存在：{att_id}")


def _parse(spec: NoteSpec) -> tuple[str, str, str, list]:
    """标题 / 正文 / 类型 / 标签的规范化与校验，四样一起给出。"""
    title = _clean_title(spec.name)
    text = _clean_body(spec.content)
    kind = str(spec.node_type or TYPE_NOTE)
    if kind not in VALID_TYPES:
        raise invalid_arg(f"未知节点类型：{spec.node_type}")
    return title, text, kind, _clean_tags(spec.tags)


def _clean_title(name) -> str:
    title = (name or "").strip()
    if not title:
        raise invalid_arg("标题不能为空")
    if len(title) > CONFIG["agent_note_max_title"]:
        raise invalid_arg(f"标题最长 {CONFIG['agent_note_max_title']} 字，"
                          f"现在 {len(title)} 字")
    return title


def _clean_body(content) -> str:
    if content is None:
        return ""
    if not isinstance(content, str):
        raise invalid_arg(f"正文必须是字符串，收到 {type(content).__name__}")
    text = content.replace("\r\n", "\n").replace("\r", "\n")
    if len(text) > CONFIG["agent_note_max_body"]:
        raise invalid_arg(f"正文最长 {CONFIG['agent_note_max_body']} 字，"
                          f"现在 {len(text)} 字；长文请拆成多篇")
    return text


def _clean_tags(tags) -> list[str]:
    if not tags:
        return []
    items = [tags] if isinstance(tags, str) else list(tags)
    out: list[str] = []
    for raw in items[:CONFIG["agent_tag_max_count"]]:
        tag = gp.clean_tag(raw)
        if tag and tag not in out:
            out.append(tag)
    return out


def _try_rollback(node_service, node_id: int) -> None:
    try:
        node_service.delete_node(node_id)
    except Exception:                        # noqa: BLE001 - 回滚失败只记日志，别盖住原异常
        logger.error("回滚节点 %s 失败，可能留下空节点", node_id, exc_info=True)