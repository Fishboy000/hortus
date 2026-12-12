"""ai_status 的计划摘要：完整计划与撤销快照只留在服务端，回包只带展示字段。

前端计划卡只读状态、文案与 diff 片段，撤销的区间 / 前后正文不参与渲染。
这里把喂给 diff 的长文本截到 SNIPPET 字并标 `truncated`，把 op 的 undo 明细
换成计划级 `undo_summary`；完整视图仍由 `gardener_plan.plan_view` 提供，
撤销走服务端完整数据，因此摘要不影响可撤销性。
"""

from __future__ import annotations

from app.core import gardener_plan as gp

SNIPPET = 160
LONG_TEXT_FIELDS = ("old_text", "new_text", "text", "anchor_text",
                    "from_target", "to_target", "target")


def plan_brief(plan: dict) -> dict:
    """ai_status 用的轻量计划视图：字段与 plan_view 同名，仅长文本与 undo 收口。"""
    view = gp.plan_view(plan)
    ops = [_op_brief(op) for op in view.get("ops") or []]
    view["ops"] = ops
    done = sum(1 for op in ops if op.get("status") == "executed")
    view["undo_summary"] = {"count": done,
                            "available": view.get("status") == "executed" and done > 0}
    return view


def _op_brief(op: dict) -> dict:
    """去掉 undo 明细；长文本字段截断，并打一个 truncated 标记。"""
    out = {key: value for key, value in op.items() if key != "undo"}
    clipped = False
    for field in LONG_TEXT_FIELDS:
        value = out.get(field)
        if isinstance(value, str) and len(value) > SNIPPET:
            out[field] = value[:SNIPPET]
            clipped = True
    if clipped:
        out["truncated"] = True
    return out
