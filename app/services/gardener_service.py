"""园丁的「出计划」侧：范围解析、计划校验与落盘。

读工具在 gardener_tools.py；执行与撤销在 gardener_runner.py。
三者共享同一个 AiPlanStore（计划与撤销快照必须只有一份）。

分工的边界：模型说的不算。
- 范围：模型只能在用户选定的子树里活动，越界条目一律拒；
- 形状：``sanitize_ops`` 先把类型 / 必填 / 上限挡掉；
- 现场：这里查节点是否存在、目标是不是文件夹、会不会成环、标签是否已存在，
  并给每条补上「给用户看的文案」与「撤销需要的原状」。
"""

from __future__ import annotations

import logging
import time
import uuid

from app.config import CONFIG
from app.core import gardener_backlinks as backlinks
from app.core import gardener_plan as gp
from app.core import gardener_preview as gpv
from app.core import plan_rejects as prj
from app.core.gardener_content_plan import GardenerContentPlan
from app.core.gardener_context import GardenerDeps, PlanCtx, scope_text
from app.core.gardener_ref_ops import GardenerRefOps
from app.core.tree import build_children_map, iter_descendant_ids, path_text
from app.errors import (AI_BAD_PLAN, AI_NAME_EXISTS, AI_PLAN_NOT_FOUND,
                        AI_PLAN_STALE, AppError, not_found)

logger = logging.getLogger(__name__)


def _stamp() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S")


def _new_id() -> str:
    return f"gp-{uuid.uuid4().hex[:12]}"


def _att_name(entry: dict) -> str:
    return entry.get("original_name") or entry.get("name") or entry.get("id") or "附件"


def _guard_suffix(old: str, new: str) -> None:
    """附件改名保留原扩展名，避免一张图被改成无后缀文件，打开时类型丢失。"""
    if "." not in old:
        return
    suffix = old.rsplit(".", 1)[-1].lower()
    if not new.lower().endswith("." + suffix):
        raise AppError(AI_BAD_PLAN, f"附件改名要保留扩展名 .{suffix}")


ENRICH = {
    gp.KIND_MOVE_NODE: "_enrich_move_node",
    gp.KIND_MOVE_ATT: "_enrich_move_att",
    gp.KIND_RENAME_NODE: "_enrich_rename_node",
    gp.KIND_RENAME_ATT: "_enrich_rename_att",
    gp.KIND_APPEND: "_enrich_append",
    gp.KIND_ADD_NODE_REF: "_enrich_add_node_ref",
    gp.KIND_ADD_ATT_REF: "_enrich_add_att_ref",
    gp.KIND_ADD_ATT_REFS: "_enrich_add_att_refs",
    gp.KIND_CREATE: "_enrich_create",
    gp.KIND_DELETE: "_enrich_delete",
    gp.KIND_REPLACE: "_enrich_replace",
    gp.KIND_PATCH: "_enrich_inline",
    gp.KIND_FIX_LINK: "_enrich_inline",
    gp.KIND_ADD_LINK: "_enrich_inline",
    gp.KIND_REMOVE_LINK: "_enrich_remove_link",
    gp.KIND_ADD_TAG: "_enrich_tag",
    gp.KIND_REMOVE_TAG: "_enrich_tag",
}


def _positive(values) -> list[int]:
    """正整数字段清洗：非法、0、负数一律丢掉。"""
    return [i for i in (gp.pos_int(x) for x in values or []) if i]


def _scope_ids(ids: list[int], groups: dict, mode: str):
    """工作范围 → 允许集；None 表示全库（后面还要过黑名单）。"""
    if mode == "all" or not ids:
        return None
    return set().union(*[set(iter_descendant_ids(groups, i)) for i in ids])


def _minus_blocked(allowed, blocked: list[int], groups: dict, nodes: list):
    """黑名单永远优先：每个屏蔽根连同整棵子树从允许集里挖掉。

    全库时先把 None 物化成显式集合，否则「None = 全库」会让屏蔽形同虚设。
    """
    if not blocked:
        return allowed
    existing = {n.id for n in nodes}
    hidden = set().union(*[set(iter_descendant_ids(groups, i)) for i in blocked
                           if i in existing])
    return (existing - hidden) if allowed is None else (allowed - hidden)


def _scope_note(raw: dict, ids: list[int], allowed, nodes: list) -> str:
    """给模型 / 用户看的范围说明，与允许集的三种形态一一对应。"""
    if allowed is None:
        return f"全库（{len(nodes)} 个节点）"
    if str(raw.get("mode")) == "all" or not ids:
        return f"全库可查（{len(allowed)} / {len(nodes)} 个节点）"
    return scope_text(raw, ids, allowed, nodes)


class GardenerService:
    def __init__(self, deps: GardenerDeps, plan_store, tools, blocked_reader=None):
        self.deps = deps
        self.node_service = deps.node_service
        self.repo = deps.repo
        self.attachments = deps.attachments
        self.ref_ops = GardenerRefOps(self.attachments)
        self.content_plan = GardenerContentPlan(self.node_service, self.attachments)
        self.plans = plan_store
        self.tools = tools
        self._blocked_reader = blocked_reader

    @property
    def blocked_reader(self):
        # 屏蔽名单每次现读（配置存 ai_config.json，改完不必重启）。测试里常用
        # __new__ 绕过 __init__，这里兜底成空名单，免得它们跟着改构造方式。
        return getattr(self, "_blocked_reader", None) or (lambda: [])

    # ---------------- 范围 ----------------
    def resolve_scope(self, scope) -> tuple[set | None, str]:
        """返回 (允许的 id 集合, 给模型/用户看的范围说明)。None 表示全库。

        黑名单永远优先：先按工作范围算出允许集，再把每个屏蔽根连同整棵子树
        从中剔除。工作范围为「全库」时也要物化成显式集合（否则 None 表示全库，
        屏蔽就形同虚设）。
        """
        raw = scope if isinstance(scope, dict) else {}
        nodes = self.repo.all()
        ids = _positive(raw.get("ids"))
        groups = build_children_map(nodes)
        allowed = _scope_ids(ids, groups, str(raw.get("mode")))
        allowed = _minus_blocked(allowed, _positive(self.blocked_reader()), groups, nodes)
        return allowed, _scope_note(raw, ids, allowed, nodes)

    def _guard_scope(self, node_id, allowed, what: str) -> None:
        if allowed is not None and node_id not in allowed:
            raise AppError(AI_BAD_PLAN, f"{what}在工作范围之外")

    # ---------------- 读工具入口 ----------------
    def run_read_tool(self, name: str, args: dict, allowed) -> dict:
        return self.tools.run(name, args, allowed)

    # ---------------- 出计划 ----------------
    def build_plan(self, agent_id, raw_ops, scope, meta: dict | None = None) -> dict:
        """meta["dry_run"] 为真时只回预览：不生成 plan_id、不写计划列表。"""
        allowed, scope_text = self.resolve_scope(scope)
        nodes = self.repo.all()
        names = {node.id: node.name for node in nodes}
        parents = {node.id: node.parent_id for node in nodes}
        usable, rejects = gp.sanitize_ops(
            gp.expand_batches(raw_ops, names, parents), gp.op_limits(CONFIG))
        ctx = PlanCtx(allowed, nodes, self.attachments.index_by_id())
        kept = self._keep(ctx, usable, rejects)
        kept, rejects = gpv.fit_budget(kept, rejects, CONFIG["ai_plan_max_bytes"])
        info = meta if isinstance(meta, dict) else {}
        plan = {
            "id": _new_id(), "agent_id": agent_id, "created_at": _stamp(),
            "title": str(info.get("title") or "")[:60] or "园丁的变更计划",
            "summary": str(info.get("summary") or "")[:200],
            "scope_text": scope_text, "status": "pending",
            "session": str(info.get("session") or ""),
            "ops": kept, "rejects": rejects,
        }
        if info.get("dry_run"):
            return gpv.render(plan)
        self.plans.add(plan)
        return gp.plan_view(plan)

    def _keep(self, ctx: PlanCtx, usable: list, rejects: list) -> list:
        """逐条做现场校验：通过的补文案与 undo，不通过的挪进 rejects（带原因）。"""
        kept = []
        for index, op in enumerate(usable, start=1):
            try:
                self._enrich(ctx, op)
            except AppError as exc:
                rejects.append(dict(prj.locate(op, index), kind=op.get("kind"),
                                    reason=exc.message))
            else:
                kept.append(op)
        for index, op in enumerate(kept, start=1):
            op["id"] = f"op{index}"
        return kept

    def _enrich(self, ctx: PlanCtx, op: dict) -> None:
        name = ENRICH.get(op["kind"])
        if name is None:
            raise AppError(AI_BAD_PLAN, f"不支持的操作类型：{op['kind']}")
        getattr(self, name)(ctx, op)

    def _enrich_move_node(self, ctx: PlanCtx, op: dict) -> None:
        node = ctx.node(op["node_id"])
        self._guard_scope(node.id, ctx.allowed, "这个节点")
        new_name = op.get("to_parent_ref_name")
        target = op["to_parent_id"]
        parent = ctx.node(target) if target is not None else None
        if parent is not None:
            self._guard_scope(parent.id, ctx.allowed, "目标节点")
        self._guard_move_target(ctx, node, target, new_name)
        where = (f"新建的「{new_name}」（同批）" if new_name
                 else parent.name if parent else "根目录")
        op.update({
            "node_name": node.name,
            "label": f"🚚 {node.name} → {where}",
            "from_text": path_text(ctx.index, node.id),
            "to_text": where if new_name else (
                path_text(ctx.index, parent.id) if parent else "根目录"),
            "undo": {"parent_id": node.parent_id, "order": node.order},
        })

    @staticmethod
    def _guard_move_target(ctx: PlanCtx, node, target, new_name) -> None:
        if not new_name and node.parent_id == target:
            raise AppError(AI_BAD_PLAN, f"「{node.name}」已经在该位置")
        if target is not None and target in ctx.descendants(node.id):
            raise AppError(AI_BAD_PLAN, "不能把节点移进它自己的子树")

    def _enrich_move_att(self, ctx: PlanCtx, op: dict) -> None:
        entry = ctx.att_index.get(op["attachment_id"])
        if entry is None:
            raise not_found("附件", op["attachment_id"])
        target = ctx.node(op["to_node_id"])
        self._guard_scope(target.id, ctx.allowed, "目标节点")
        owner = ctx.index.get(entry.get("node_id") or entry.get("source_node_id"))
        name = entry.get("original_name") or entry.get("name") or op["attachment_id"]
        op.update({
            "node_name": name,
            "label": f"📎 {name} → {target.name}",
            "from_text": f"归属：{owner.name if owner else '未归类'}",
            "to_text": f"归属：{target.name}",
            "undo": {"node_id": entry.get("node_id") or entry.get("source_node_id")},
        })

    def _enrich_rename_node(self, ctx: PlanCtx, op: dict) -> None:
        node = ctx.node(op["node_id"])
        self._guard_scope(node.id, ctx.allowed, "这个节点")
        name = op["name"]
        if name == node.name:
            raise AppError(AI_BAD_PLAN, "新名字和原名一样")
        nodes = self.repo.all()
        if any(other.name == name and other.id != node.id for other in nodes):
            raise AppError(AI_NAME_EXISTS, f"已有同名节点「{name}」，不能重名")
        info = backlinks.prepare(node.name, name, {
            "allowed": ctx.allowed, "nodes": nodes, "update": op.get("update_backlinks"),
            "texts": self.node_service.contents.all_texts()})
        parent = ctx.index.get(node.parent_id)
        to_text = f"{path_text(ctx.index, parent.id)} / {name}" if parent else name
        op.update({
            "node_name": node.name, "label": f"✏️ {node.name} → {name}" + info["hint"],
            "from_text": path_text(ctx.index, node.id), "to_text": to_text,
            "backlink_total": info["total"], "backlink_outside": info["outside"],
            "backlink_locked": info["locked"], "undo": {"name": node.name},
        })
        if info["edits"]:
            op["backlinks"] = info["edits"]

    def _enrich_rename_att(self, ctx: PlanCtx, op: dict) -> None:
        entry = ctx.att_index.get(op["attachment_id"])
        if entry is None:
            raise not_found("附件", op["attachment_id"])
        old = _att_name(entry)
        name = op["name"]
        if name == old:
            raise AppError(AI_BAD_PLAN, "新文件名和原名一样")
        _guard_suffix(old, name)
        owner = ctx.index.get(entry.get("node_id") or entry.get("source_node_id"))
        if owner is not None:
            self._guard_scope(owner.id, ctx.allowed, "这个附件")
        elif ctx.allowed is not None:
            raise AppError(AI_BAD_PLAN, "游离附件不在当前工作范围内")
        op.update({
            "node_name": old, "label": f"✏️ {old} → {name}",
            "from_text": f"归属：{owner.name if owner else '未归类'}",
            "to_text": f"新文件名：{name}",
            "undo": {"name": old},
        })

    def _enrich_append(self, ctx: PlanCtx, op: dict) -> None:
        node = ctx.node(op["node_id"])
        self._guard_scope(node.id, ctx.allowed, "这个节点")
        if node.is_encrypted:
            raise AppError(AI_BAD_PLAN, "加密节点暂不支持自动追加")
        detail = self.node_service.get_detail(node.id)
        length = len(detail.get("content") or "")
        body = op["text"]
        op.update({
            "node_name": node.name, "label": f"✍️ {node.name} · 追加 {len(body)} 字",
            "from_text": f"当前正文 {length} 字",
            "to_text": f"末尾追加 {len(body)} 字", "undo": {},
        })

    def _enrich_add_node_ref(self, ctx: PlanCtx, op: dict) -> None:
        self.ref_ops.enrich_node_ref(ctx, op)

    def _enrich_add_att_ref(self, ctx: PlanCtx, op: dict) -> None:
        self.ref_ops.enrich_att_ref(ctx, op)

    def _enrich_add_att_refs(self, ctx: PlanCtx, op: dict) -> None:
        self.ref_ops.enrich_att_refs(ctx, op)

    def _enrich_create(self, ctx: PlanCtx, op: dict) -> None:
        self.content_plan.create(ctx, op)

    def _enrich_delete(self, ctx: PlanCtx, op: dict) -> None:
        self.content_plan.delete(ctx, op)

    def _enrich_replace(self, ctx: PlanCtx, op: dict) -> None:
        self.content_plan.replace(ctx, op)

    def _enrich_inline(self, ctx: PlanCtx, op: dict) -> None:
        self.content_plan.inline(ctx, op)
    def _enrich_remove_link(self, ctx: PlanCtx, op: dict) -> None:
        self.content_plan.inline(ctx, op)  # 预览含「共 N 处」，代码块内跳过的命中单独提示

    def _enrich_tag(self, ctx: PlanCtx, op: dict) -> None:
        node = ctx.node(op["node_id"])
        self._guard_scope(node.id, ctx.allowed, "这个节点")
        has = op["tag"] in (node.tags or [])
        self._check_tag_state(node, op, has)
        action = "加标签" if op["kind"] == gp.KIND_ADD_TAG else "摘标签"
        op.update({
            "node_name": node.name,
            "label": f"🏷 {node.name} · {action} {op['tag']}",
            "from_text": "未打此标签" if op["kind"] == gp.KIND_ADD_TAG else f"已有 {op['tag']}",
            "to_text": op["tag"] if op["kind"] == gp.KIND_ADD_TAG else "已摘除",
            "undo": {"present": has},
        })

    def _check_tag_state(self, node, op: dict, has: bool) -> None:
        if op["kind"] == gp.KIND_ADD_TAG and has:
            raise AppError(AI_BAD_PLAN, f"「{node.name}」已经有「{op['tag']}」")
        if op["kind"] == gp.KIND_REMOVE_TAG and not has:
            raise AppError(AI_BAD_PLAN, f"「{node.name}」本来就没有「{op['tag']}」")

    # ---------------- 查询 ----------------
    def plan_of(self, plan_id: str) -> dict | None:
        plan = self.plans.get(plan_id)
        return gp.plan_view(plan) if plan else None

    def recent_plans(self, with_session: bool = False) -> list[dict]:
        """默认回对外视图；回执按会话过滤时才补上内部字段 session。"""
        rows = self.plans.recent()
        views = [gp.plan_view(p) for p in rows]
        if with_session:
            for view, plan in zip(views, rows):
                view["session"] = str(plan.get("session") or "")
        return views

    def scope_summary(self, scope) -> str:
        return self.resolve_scope(scope)[1]

    def drop_plan(self, plan_id: str) -> None:
        """丢弃一条没有任何可用操作的空气计划（由 ai_service 在出计划后调用）。"""
        self.plans.drop(plan_id)

    def discard_plan(self, plan_id: str, agent_id: str = "") -> dict:
        """丢弃一份还没执行的计划：用户在卡片上点，或园丁自己收废案。

        只准 **pending 且一条都没执行过**：执行过的计划里存着撤销快照，
        删掉计划等于把回滚依据也删了，那条路只能走「撤销」。
        """
        plan = self.plans.get(plan_id)
        if plan is None:
            raise AppError(AI_PLAN_NOT_FOUND, "计划不存在或已被清理")
        if agent_id and str(plan.get("agent_id") or "") != agent_id:
            raise AppError(AI_PLAN_NOT_FOUND, "这份计划不属于当前助手")
        status = str(plan.get("status") or "pending")
        if status != "pending" or plan.get("executed_op_ids"):
            raise AppError(AI_PLAN_STALE, "这份计划已经执行过，不能丢弃；要回退请用撤销")
        self.plans.drop(plan_id)
        return {"id": str(plan_id), "title": str(plan.get("title") or ""),
                "dropped": True, "ops": len(plan.get("ops") or [])}

    def drop_from_chat(self, agent_id: str, args: dict) -> dict:
        """园丁的工具入口：把参数洗一遍再走 discard_plan，错误折成回执。"""
        plan_id = str((args or {}).get("plan_id") or "").strip()
        if not plan_id:
            return {"error": "缺少 plan_id：要抄计划回执里的完整编号（gp-…）"}
        try:
            return self.discard_plan(plan_id, agent_id)
        except AppError as exc:
            return {"error": exc.message}
