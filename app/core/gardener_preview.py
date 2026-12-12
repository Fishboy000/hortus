"""计划预览（dry_run）与单计划体积预算：纯函数，不碰存储。

dry_run 的约定：
- 完全无状态：不生成 plan_id、不写 ai_plans.json、不占「一次对话一个计划」的名额；
- 每处替换只回 before/after **片段**（截到 120 字），不整段回正文；
- 受 ai_tool_result_chars 约束，必须「计数 + 前 N 条明细 + omitted/truncated」。
"""

from __future__ import annotations

import json

from app.core import plan_rejects as prj

MAX_DETAIL = 12
SNIPPET = 120


def op_size(op: dict) -> int:
    """单条计划项占用的估算字节：JSON 字节 + 撤销快照估算（正文长度的 2 倍）。

    `base_len` 是计划阶段读到的原正文长度；只有整段改写会把原文存进撤销快照，
    其余类型存区间 / 哈希，乘 2 是给「原文 + 结果」留的余量。
    """
    raw = json.dumps(op, ensure_ascii=False, default=str)
    return len(raw.encode("utf-8")) + int(op.get("base_len") or 0) * 2


def fit_budget(ops: list[dict], rejects: list[dict], max_bytes: int) -> tuple[list[dict], list[dict]]:
    """按单计划字节预算截停：超出的条目挪进 rejects，不静默丢也不留半截快照。"""
    kept: list[dict] = []
    total = 0
    for index, op in enumerate(ops, start=1):
        loc = prj.locate(op, index)
        op.pop("_idx", None)
        op.pop("_sub", None)
        size = op_size(op)
        if total + size > max_bytes:
            rejects.append(dict(loc, kind=op.get("kind"),
                                reason=f"超出单计划体积预算（上限 {max_bytes} 字节）；"
                                       "请拆成多个计划再提交"))
            continue
        total += size
        kept.append(op)
    for index, op in enumerate(kept, start=1):
        op["id"] = f"op{index}"
    return kept, rejects


def render(plan: dict, limit: int = MAX_DETAIL) -> dict:
    """把计划渲染成 dry_run 回包；绝不带 plan_id / status，避免被误当成已落盘计划。"""
    ops = list(plan.get("ops") or [])
    rejects = list(plan.get("rejects") or [])
    return {
        "dry_run": True,
        "scope": plan.get("scope_text", ""),
        "accepted": len(ops),
        "rejected": len(rejects),
        "ops": [_row(op) for op in ops[:limit]],
        "rejects": [dict(item) for item in rejects[:limit]],
        "omitted_ops": max(0, len(ops) - limit),
        "omitted_rejects": max(0, len(rejects) - limit),
        "truncated": len(ops) > limit or len(rejects) > limit,
        "note": ("这是预览：没有生成计划、没有落盘。确认后去掉 dry_run 用同样的 ops 提交；"
                 "明细只给前 12 条，其余看计数。"),
    }


def _row(op: dict) -> dict:
    return {"id": op.get("id"), "kind": op.get("kind"),
            "label": _clip(op.get("label", "")),
            "before": _clip(_before(op)), "after": _clip(_after(op)),
            "reason": _clip(op.get("reason", ""))}


def _before(op: dict) -> str:
    kind = op.get("kind")
    if kind == "patch_content":
        return op.get("old_text", "")
    if kind == "fix_link":
        return f"[[{op.get('from_target', '')}]]"
    if kind == "add_link":
        return op.get("anchor_text") or "正文末尾"
    return op.get("from_text", "")


def _after(op: dict) -> str:
    kind = op.get("kind")
    if kind == "patch_content":
        return op.get("new_text") or "（删除该片段）"
    if kind == "fix_link":
        return f"[[{op.get('to_target', '')}]]"
    if kind == "add_link":
        return f"[[{op.get('target', '')}]]"
    return op.get("to_text", "")


def _clip(text) -> str:
    value = str(text or "")
    return value if len(value) <= SNIPPET else value[:SNIPPET] + "…"
