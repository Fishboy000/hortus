"""每轮「当前状态」块：紧贴用户消息之前的一条 system 消息。

为什么不在 system_prompt 里：那里的文案是被 hash 基线钉死的静态规则，而这里的量
每轮都变（他在哪一页、计划执行到哪一步、历史折叠了多少条）。更要紧的是位置——
模型对最后几条消息的注意力远高于开头那一段硬规则。2026-11-19 实测：用户点完
「执行」，下一轮它仍说计划没提交，因为回执混在开头那一坨里被当成背景略过了。

这里只陈述事实，不写新的做事要求（唯一例外是深聊那一行：那是「本轮生效」的
提示，不写它模型会按 system_prompt 末尾那句闸门判成没进深聊）。
纯字符串，无 IO。
"""

from __future__ import annotations

from app.core import plan_receipt

_MAX_PLANS = 2

# 深聊那一行：说清「这一轮」而不是「这场对话」，否则它会反复确认模式。
# 末尾半句是给写操作留的实情：深聊放宽的只有读范围，真要动数据仍按他选的范围校验。
_DEEP_LINE = ("- 深聊：开着。这一轮按知心朋友说话；他提到具体的人、事、时间、作品，"
              "先查一次再开口，查不到就顺着话聊，别预告、也别解释你在查什么"
              "（上面的范围是「能读多远」；真要动数据，仍按他选的那一档校验）")

_CHANGE_HINT = {
    "executed": "改动已经生效，不用再提交一次",
    "undone": "改动已回滚，要重做就重新提一份计划",
    "partially_undone": "有条目撤销失败，说清哪几条没退回去",
}


def context_messages(window: dict) -> list[dict]:
    """把窗口拼成消息：梗概是一条 system，必须排在历史之前。

    放在历史后面会被当成「最新进展」，模型会拿一段旧归纳当刚刚发生的事。
    """
    summary = str(window.get("summary") or "").strip()
    head = ([{"role": "system", "content": f"【本会话前情梗概】\n{summary}"}]
            if summary else [])
    return head + list(window.get("messages") or [])


def state_block(ctx: dict) -> str:
    """把这一轮的动态状态拼成一段。空项整行不出现，避免一堆「无」。"""
    lines = [f"- 范围：{ctx.get('scope') or '全库'}"]
    focus = str(ctx.get("focus") or "").strip()
    if focus:
        lines.append(f"- 他正开着这一页：{focus}")
    if ctx.get("companion"):
        lines.append(_DEEP_LINE)
    lines += _plan_lines(ctx)
    lines += _fold_lines(ctx)
    out = "【当前状态】\n" + "\n".join(lines)
    board = str(ctx.get("board") or "").strip()
    if board:
        # 白板只给一行摘要（几十字）；卡片正文与连线明细留给 board_read 按需取
        out += "\n\n【当前白板】\n" + board
    return out


def plan_change(latest: dict | None, last_row: dict | None) -> str:
    """上一轮告诉它的计划状态与现在不同时，给一句明说「变了」。

    用户点执行发生在两轮对话之间，模型看不到那次点击。回执只写当前状态时，
    它读到「已执行」也不会意识到「这是刚变的」，于是按上一轮的印象答话。
    """
    if not latest or not last_row:
        return ""
    if last_row.get("plan_id") != latest.get("id"):
        return ""
    was = str(last_row.get("plan_status") or "")
    now = str(latest.get("status") or "pending")
    if not was or was == now:
        return ""
    text = (f"{latest.get('id')} 从「{plan_receipt.STATUS_TEXT.get(was, was)}」"
            f"变成「{plan_receipt.STATUS_TEXT.get(now, now)}」")
    hint = _CHANGE_HINT.get(now)
    return f"{text}，{hint}" if hint else text


def _plan_lines(ctx: dict) -> list[str]:
    rows = [plan_receipt.plan_brief(plan).lstrip("- ")
            for plan in list(ctx.get("plans") or [])[:_MAX_PLANS]]
    lines = [f"- 计划：{row}" for row in rows]
    change = str(ctx.get("change") or "").strip()
    if change:
        lines.append(f"- 变化：{change}")
    return lines


def _fold_lines(ctx: dict) -> list[str]:
    folded = int(ctx.get("folded") or 0)
    if folded <= 0:
        return []
    return [f"- 更早的 {folded} 条已折叠：要原话就用 recall_history 查，不要凭梗概猜"]
