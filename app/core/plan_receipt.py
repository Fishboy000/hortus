"""计划执行回执：把「上次那批到底落地没有」说成人话，给模型看。

计划由用户手动勾选执行，模型看不到那次点击；每轮对话从这里重新生成回执，
模型才知道上一批是已执行 / 已撤销 / 失败，不会把同一批改动再提一遍。
纯字符串，无 IO。
"""

from __future__ import annotations

import re

# 模型有时把方案写进正文、却没有调 propose_plan，还照抄历史里的旧计划码。
# 这几种句式是在宣称「本轮已提交」，用来在结果里给出 plan_missing 标记。
# 不要求冒号：像「计划已提交（3 项）计划码 gp-x」这种写法同样要认定。
_PLAN_CLAIM = re.compile(
    r"(?:计划已(?:重新)?提交|本轮提交|新计划码|计划码)[^。\n]{0,40}gp-")


def claims_submission(text: str) -> bool:
    return bool(_PLAN_CLAIM.search(text or ""))


def plan_missing(job: dict, text: str) -> bool:
    """正文宣称已提交，但这一轮 job 里没有真正生成的计划。"""
    return not job.get("plan") and claims_submission(text)


STATUS_TEXT = {
    "pending": "待确认（还没执行）",
    "executed": "已执行",
    "undone": "已撤销",
    "partially_undone": "部分撤销（有失败）",
}


def plan_brief(plan: dict) -> str:
    """一条计划的人话回执。"""
    status = plan.get("status") or "pending"
    bits = _status_bits(plan, status) + _undo_bits(plan)
    stamp = _last_stamp(plan)
    if stamp:
        bits.append(stamp)
    title = plan.get("title") or "未命名计划"
    return f"- {plan.get('id')}「{title}」：{' · '.join(bits)}"


def _status_bits(plan: dict, status: str) -> list[str]:
    done = len(plan.get("executed_op_ids") or [])
    failed = len(plan.get("apply_errors") or [])
    if status == "pending" and failed:
        return [f"执行失败（{failed} 条）"]      # 全部条目都失败时状态仍是 pending
    if status == "pending":
        return [STATUS_TEXT["pending"]]
    suffix = f"、失败 {failed} 条" if failed else ""
    return [STATUS_TEXT.get(status, status), f"执行 {done} 条{suffix}"]


def _undo_bits(plan: dict) -> list[str]:
    bits = []
    if plan.get("undo_conflicts"):
        bits.append(f"上次撤销被中止（{len(plan['undo_conflicts'])} 处冲突）")
    if plan.get("undo_errors"):
        bits.append(f"撤销失败 {len(plan['undo_errors'])} 条")
    return bits


def _last_stamp(plan: dict) -> str:
    stamps = [x for x in (plan.get("executed_at"), plan.get("undone_at")) if x]
    return stamps[-1].replace("T", " ") if stamps else ""


def recent_brief(plans: list[dict], limit: int = 3, agent_id: str = "",
                 session: str = "") -> str:
    """最近几份计划的回执，供系统提示注入；没有计划时返回空串。

    session 非空时只回当前会话的计划：旧会话的计划不再带进新对话。
    例外：没有 session 字段的历史计划里，状态仍未结束的（pending）保留一条，
    否则用户手上有个待确认计划，模型开局根本不知道它存在。
    """
    return _brief_rows(pick_recent(plans, limit, agent_id, session))


def pick_recent(plans: list[dict], limit: int = 3, agent_id: str = "",
                session: str = "") -> list[dict]:
    """挑出要注入回执的计划（新 → 旧），规则见 recent_brief。"""
    rows = [p for p in (plans or [])
            if not agent_id or p.get("agent_id") == agent_id]
    if not session:
        return rows[:limit]
    current = [p for p in rows if p.get("session") == session]
    legacy_pending = [p for p in rows if not p.get("session")
                      and (p.get("status") or "pending") == "pending"]
    return (legacy_pending[:1] + current)[:limit]


def _brief_rows(rows: list[dict]) -> str:
    lines = [plan_brief(p) for p in rows]
    if not lines:
        return ""
    return "【最近计划（执行回执以此为准）】\n" + "\n".join(lines)
