"""园丁计划的执行与撤销（计划级事务）。

执行：只跑用户勾选的条目，逐条记状态，失败不影响后续条目（每条都会回报）。
撤销：先按现场快照预检全部反向动作，**任一条冲突就整批中止**，不强行覆盖用户
后来的手工改动。撤销顺序是执行顺序的逆序，避免中间态互相覆盖。
"""

from __future__ import annotations

import hashlib
import logging
import time

from app.core import gardener_backlinks as backlinks
from app.core import gardener_plan as gp
from app.core.gardener_content_ops import GardenerContentOps
from app.core.gardener_snapshot import GardenerSnapshot
from app.errors import AI_BAD_PLAN, AI_PLAN_STALE, AppError

logger = logging.getLogger(__name__)

APPLY = {
    gp.KIND_MOVE_NODE: "_do_move_node",
    gp.KIND_MOVE_ATT: "_do_move_att",
    gp.KIND_ADD_TAG: "_do_add_tag",
    gp.KIND_REMOVE_TAG: "_do_remove_tag",
    gp.KIND_RENAME_NODE: "_do_rename_node",
    gp.KIND_RENAME_ATT: "_do_rename_att",
    gp.KIND_APPEND: "_do_append_content",
    gp.KIND_ADD_NODE_REF: "_do_add_node_ref",
    gp.KIND_ADD_ATT_REF: "_do_add_att_ref",
    gp.KIND_ADD_ATT_REFS: "_do_add_att_refs",
    gp.KIND_CREATE: "_do_create_node",
    gp.KIND_DELETE: "_do_delete_node",
    gp.KIND_REPLACE: "_do_replace_content",
    gp.KIND_PATCH: "_do_inline_write",
    gp.KIND_FIX_LINK: "_do_inline_write",
    gp.KIND_ADD_LINK: "_do_inline_write",
    gp.KIND_REMOVE_LINK: "_do_inline_write",
}


def _stamp() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S")


class GardenerRunner:
    def __init__(self, deps, plan_store):
        self.nodes = deps.node_service
        self.attachments = deps.attachments
        self.att_ops = deps.att_ops
        self.reference = deps.reference
        self.att_refs = deps.att_refs
        self.content = GardenerContentOps(self.nodes, deps.trash, self.reference)
        self.snapshot = GardenerSnapshot(self.nodes, self.attachments)
        self.plans = plan_store

    # ---------------- 执行 ----------------
    def execute(self, plan_id: str, op_ids: list[str]) -> dict:
        plan = self._plan(plan_id)
        if plan.get("status") != "pending":
            raise AppError(AI_PLAN_STALE, "这个计划已经执行过或已撤销")
        ops = self._pick(plan, op_ids)
        base = dict(plan.get("content_base") or {})
        executed, errors = self._run_ops(plan_id, ops, base)
        plan["status"] = "executed" if executed else "pending"
        plan["executed_at"] = _stamp()
        plan["executed_op_ids"] = [op.get("id") for op in executed]
        plan["apply_errors"] = errors
        plan["undo_conflicts"] = []
        plan["undo_errors"] = []
        plan["content_base"] = base
        self.plans.update(plan)
        return {"plan": gp.plan_view(plan), "executed": len(executed), "errors": errors}

    def _pick(self, plan: dict, op_ids: list) -> list:
        wanted = {x for x in op_ids if x}
        ops = [op for op in plan.get("ops") or [] if not wanted or op.get("id") in wanted]
        if not ops:
            raise AppError(AI_BAD_PLAN, "没有勾选任何条目")
        return ops

    def _run_ops(self, plan_id: str, ops: list, base: dict) -> tuple[list, list]:
        executed: list[dict] = []
        errors: list[dict] = []
        for op in ops:
            try:
                self._apply(op, base)
                self.content.link_children(op, ops)
                _refresh_base(self.nodes, base, op)
                op["status"] = "executed"
                executed.append(op)
            except Exception as exc:           # noqa: BLE001 - 单条失败不能打断整批，且必须落盘
                self._mark_failed(op, exc)
                _report(f"计划 {plan_id} 的条目", op.get("id"), exc, errors)
        return executed, errors

    @staticmethod
    def _mark_failed(op: dict, exc: Exception) -> None:
        op["status"], op["error"] = "failed", _error_text(exc)

    def _apply(self, op: dict, base: dict) -> None:
        if op.get("kind") == gp.KIND_RENAME_NODE:
            self._do_rename_node(op, base)
            return
        self._dispatch(op, APPLY, "操作")

    def _dispatch(self, action: dict, table: dict, what: str) -> None:
        """按 kind 查表调具体动作；不认识就报错，绝不静默跳过。"""
        name = table.get(action.get("kind"))
        if name is None:
            raise AppError(AI_BAD_PLAN, f"不支持的{what}：{action.get('kind')}")
        getattr(self, name)(action)

    # ---------------- 具体写操作 ----------------
    def _do_move_node(self, op: dict) -> None:
        if op.get("to_parent_ref") and op.get("to_parent_id") is None:
            raise AppError(AI_BAD_PLAN,
                           "目标节点这次没有先建好，这条没有移动（不会退回根目录）")
        self.snapshot.move_marks(op)
        self.nodes.move_node(op["node_id"], op.get("to_parent_id"))

    def _do_move_att(self, op: dict) -> None:
        self.att_ops.move(op["attachment_id"], op["to_node_id"], "relocate")

    def _do_add_tag(self, op: dict) -> None:
        self._set_tag(op, add=True)

    def _do_remove_tag(self, op: dict) -> None:
        self._set_tag(op, add=False)

    def _set_tag(self, op: dict, *, add: bool) -> None:
        detail = self.nodes.get_detail(op["node_id"])
        tags = list(detail["node"].get("tags") or [])
        op.setdefault("undo", {})["present"] = op["tag"] in tags
        if add and op["tag"] not in tags:
            tags.append(op["tag"])
        elif not add and op["tag"] in tags:
            tags = [t for t in tags if t != op["tag"]]
        else:
            return
        self.nodes.update_node(op["node_id"], {"tags": tags})

    def _do_rename_node(self, op: dict, base: dict) -> None:
        backlinks.apply(self.nodes, op, base)
        self.nodes.update_node(op["node_id"], {"name": op["name"]})

    def _do_rename_att(self, op: dict) -> None:
        self.att_ops.rename(op["attachment_id"], op["name"])

    def _do_append_content(self, op: dict) -> None:
        current = self.content.read(op["node_id"])
        sep = "" if not current else ("\n" if current.endswith("\n") else "\n\n")
        new = current + sep + op["text"]
        self.nodes.save_content(op["node_id"], new)
        op["undo"] = {"before_hash": _hash(current), "result_hash": _hash(new),
                      "before_len": len(current)}

    def _do_add_node_ref(self, op: dict) -> None:
        self.reference.add_reference(op["source_id"], op["target_id"])

    def _do_add_att_ref(self, op: dict) -> None:
        self.att_refs.add(op["attachment_id"], op["target_id"])

    def _do_add_att_refs(self, op: dict) -> None:
        self.att_refs.add_many(op["attachment_ids"], op["target_id"])

    def _do_create_node(self, op: dict) -> None:
        self.content.create(op)

    def _do_delete_node(self, op: dict) -> None:
        self.content.delete(op)

    def _do_replace_content(self, op: dict) -> None:
        self.content.replace(op)

    def _do_inline_write(self, op: dict) -> None:
        self.content.inline_write(op)

    # ---------------- 撤销 ----------------
    def undo(self, plan_id: str) -> dict:
        plan = self._plan(plan_id)
        executed = self._executed(plan)
        base = dict(plan.get("content_base") or {})
        conflicts, actions = gp.decide_undo(executed, self.snapshot.build(executed), base)
        conflicts += self.content.delete_conflicts(executed)
        if conflicts:
            plan["undo_conflicts"] = conflicts
            self.plans.update(plan)
            return {"aborted": True, "undone": 0, "skipped": 0,
                    "conflicts": conflicts, "errors": []}
        undone, errors = self._revert_all(actions, base)
        skipped = [op.get("id") for op in executed if op.get("id") not in {a.get("op_id") for a in actions}]
        plan["content_base"] = base
        self._mark_undone(plan, undone, skipped, errors)
        return {"aborted": False, "undone": len(undone), "conflicts": [],
                "errors": errors, "skipped": len(skipped), "plan": gp.plan_view(plan)}

    def _executed(self, plan: dict) -> list:
        if plan.get("status") != "executed":
            raise AppError(AI_PLAN_STALE, "这个计划当前不可撤销", "只有刚执行完的计划能整批撤销")
        executed = [op for op in plan.get("ops") or [] if op.get("status") == "executed"]
        if not executed:
            raise AppError(AI_PLAN_STALE, "没有可撤销的条目")
        return executed

    def _revert_all(self, actions: list, base: dict) -> tuple[list, list]:
        undone: list[str] = []
        errors: list[dict] = []
        for action in actions:
            try:
                self._revert(action, base)
            except Exception as exc:           # noqa: BLE001 - 单条失败不打断整批，状态必须落盘
                _report("撤销动作", action.get("op_id"), exc, errors)
                continue
            undone.append(action.get("op_id"))
        return undone, errors

    def _mark_undone(self, plan: dict, undone: list, skipped: list, errors: list) -> None:
        done = set(undone)
        for op in plan.get("ops") or []:
            if op.get("id") in done or op.get("id") in skipped:
                op["status"] = "undone" if op.get("id") in done else "skipped"
        still = any(op.get("status") == "executed" for op in plan.get("ops") or [])
        plan["status"] = "partially_undone" if errors or still else "undone"
        plan.update({"undo_skipped": skipped, "undone_at": _stamp(),
                     "undo_conflicts": [], "undo_errors": errors})
        self.plans.update(plan)

    def _revert(self, action: dict, base: dict) -> None:
        if action.get("kind") == gp.KIND_RENAME_NODE:
            self._do_undo_rename_node(action, base)
            return
        self._dispatch(action, REVERT, "撤销动作")

    def _do_undo_move_node(self, action: dict) -> None:
        self.nodes.move_node(action["node_id"], action.get("to_parent_id"),
                             index=action.get("index"))

    def _do_undo_move_att(self, action: dict) -> None:
        self.att_ops.move(action["attachment_id"], action["to_node_id"], "relocate")

    def _do_undo_add_tag(self, action: dict) -> None:
        self._set_tag(action, add=True)

    def _do_undo_remove_tag(self, action: dict) -> None:
        self._set_tag(action, add=False)

    def _do_undo_rename_node(self, action: dict, base: dict) -> None:
        backlinks.undo(self.nodes, action, base)
        self.nodes.update_node(action["node_id"], {"name": action["name"]})

    def _do_undo_rename_att(self, action: dict) -> None:
        self.att_ops.rename(action["attachment_id"], action["name"])

    def _do_undo_append(self, action: dict) -> None:
        current = self.content.read(action["node_id"])
        if _hash(current) != action.get("result_hash"):
            raise AppError(AI_BAD_PLAN, "正文在你撤销前又被改过，整批中止")
        self.nodes.save_content(action["node_id"], current[: action.get("before_len", 0)])

    def _do_undo_add_node_ref(self, action: dict) -> None:
        self.reference.remove_reference(action["source_id"], action["target_id"])

    def _do_undo_add_att_ref(self, action: dict) -> None:
        self.att_refs.remove(action["attachment_id"], action["target_id"])

    def _do_undo_add_att_refs(self, action: dict) -> None:
        self.att_refs.remove_many(action["attachment_ids"], action["target_id"])

    def _do_undo_create_node(self, action: dict) -> None:
        self.content.undo_create(action)

    def _do_undo_delete_node(self, action: dict) -> None:
        self.content.undo_delete(action)

    def _do_undo_replace_content(self, action: dict) -> None:
        self.content.undo_replace(action)

    def _do_undo_inline_write(self, action: dict) -> None:
        self.content.inline_undo(action)

    def _plan(self, plan_id: str) -> dict:
        plan = self.plans.get(plan_id)
        if plan is None:
            raise AppError(AI_PLAN_STALE, "这个计划已经不在了", "可能已超过保留天数")
        return plan


REVERT = {
    gp.KIND_MOVE_NODE: "_do_undo_move_node",
    gp.KIND_MOVE_ATT: "_do_undo_move_att",
    gp.KIND_ADD_TAG: "_do_undo_add_tag",
    gp.KIND_REMOVE_TAG: "_do_undo_remove_tag",
    gp.KIND_RENAME_NODE: "_do_undo_rename_node",
    gp.KIND_RENAME_ATT: "_do_undo_rename_att",
    gp.KIND_APPEND: "_do_undo_append",
    gp.KIND_ADD_NODE_REF: "_do_undo_add_node_ref",
    gp.KIND_ADD_ATT_REF: "_do_undo_add_att_ref",
    gp.KIND_ADD_ATT_REFS: "_do_undo_add_att_refs",
    gp.KIND_CREATE: "_do_undo_create_node",
    gp.KIND_DELETE: "_do_undo_delete_node",
    gp.KIND_REPLACE: "_do_undo_replace_content",
    gp.KIND_PATCH: "_do_undo_inline_write",
    gp.KIND_FIX_LINK: "_do_undo_inline_write",
    gp.KIND_ADD_LINK: "_do_undo_inline_write",
    gp.KIND_REMOVE_LINK: "_do_undo_inline_write",
}


def _hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _refresh_base(nodes, base: dict, op: dict) -> None:
    """正文类条目写完就登记这篇的新哈希。

    本批后续条目（例如另一条改名要联动这篇）比的就是它，而不是计划时刻的快照；
    改名联动由 `backlinks` 逐篇自己登记（一篇里可能有多处区间）。
    """
    if op.get("kind") not in gp.CONTENT_KINDS:
        return
    node_id = op.get("node_id") or (op.get("undo") or {}).get("node_id")
    if node_id is None:
        return
    body = nodes.get_detail(node_id).get("content") or ""
    base[str(node_id)] = _hash(body)


def _error_text(exc: Exception) -> str:
    """AppError 的 message 可直接给用户；未预期异常只报内部错误，细节进日志。"""
    if isinstance(exc, AppError):
        return exc.message
    return "执行时出现内部错误（详见日志）"


def _report(label: str, op_id, exc: Exception, errors: list) -> None:
    errors.append({"op_id": op_id, "message": _error_text(exc)})
    if isinstance(exc, AppError):
        logger.warning("%s %s 失败：%s", label, op_id, exc.message)
    else:
        logger.exception("%s %s 异常", label, op_id)

