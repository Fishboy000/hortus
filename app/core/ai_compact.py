"""会话内滚动梗概：把早期对话压成一段摘要，避免单会话越聊越长时开头被挤掉。

为什么要它：一次请求只带最近若干条消息，`ai_history_messages` 撞上以后
开头几轮就再也进不了模型视野——2026-11-13 实测一个 20 轮的深聊会话，
5530 字只用了字符预算 35%，却因为条数上限丢了开场 5 轮，模型开始重复论点。

三层注入梯度（本模块管前两层，第三层是磁盘原文）：
1. 最近若干条：原文逐字，保语气与细节；
2. 更早的：一段滚动梗概，随对话增长不断重写；
3. 全部历史：原文永远留在会话 JSONL 里，梗概漏了细节可以再翻。

梗概以 `role="summary"` 的独立行追加进会话文件（append-only，不重写文件、
不产生写竞态），`upto` 记录"已经压到第几条消息"。读取时取最后一条，截断尾部。
归档 / 恢复 / 彻底删除天然跟着会话文件走，不需要额外同步。

纯函数、无 IO：文件读写与模型调用都在 `app/services/ai_compact.py`。
"""

from __future__ import annotations

from app.config import CONFIG

SUMMARY_ROLE = "summary"
MESSAGE_ROLES = ("user", "assistant")


def latest_summary(rows: list[dict]) -> dict | None:
    """最后一条梗概行；没有就返回 None。"""
    for row in reversed(rows or []):
        if row.get("role") == SUMMARY_ROLE and str(row.get("text") or "").strip():
            return row
    return None


def message_rows(rows: list[dict]) -> list[dict]:
    """只留能进上下文的对话行；梗概行、分界标记、空正文都不算。"""
    return [row for row in (rows or [])
            if row.get("role") in MESSAGE_ROLES and str(row.get("text") or "").strip()]


def covered_count(rows: list[dict]) -> int:
    """梗概已经覆盖到第几条消息。

    越界一律回 0 而不是夹到末尾：`upto` 比现存消息还多，说明会话文件被手工
    截断或换过，这时宁可把全部消息重压一遍，也不能认定「全都覆盖了」把历史丢光。
    """
    total = len(message_rows(rows))
    raw = (latest_summary(rows) or {}).get("upto")
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return 0
    return value if 0 <= value <= total else 0


def context_rows(rows: list[dict]) -> tuple[str, list[dict]]:
    """给注入用的一对原料：(梗概正文, 梗概之后仍未压缩的消息)。"""
    summary = latest_summary(rows)
    messages = message_rows(rows)
    if summary is None:
        return "", messages
    return (str(summary.get("text") or "").strip(),
            messages[covered_count(rows):])


def compact_plan(rows: list[dict]) -> tuple[list[dict], int] | None:
    """判断要不要压缩，要压就返回 (这一批消息, 已覆盖条数)。

    三条闸门：待压字数不到 `ai_compact_trigger_chars` 不压；最近
    `ai_compact_keep_messages` 条永远留原文；单批不超过 `ai_compact_batch_chars`，
    超了下一次再接着压——这样长会话第一次压缩也不会把整本历史塞进一次请求。
    """
    messages = message_rows(rows)
    covered = covered_count(rows)
    todo = messages[covered:]
    keep = max(0, int(CONFIG["ai_compact_keep_messages"]))
    older = todo[:-keep] if keep else todo
    if sum(len(m["text"]) for m in older) < CONFIG["ai_compact_trigger_chars"]:
        return None
    batch, size = [], 0
    for row in older:
        if batch and size + len(row["text"]) > CONFIG["ai_compact_batch_chars"]:
            break
        batch.append(row)
        size += len(row["text"])
    return batch, covered


def prompt_text(previous: str, messages: list[dict]) -> str:
    """压缩提示词：结构化小节 + 要具体 + 并旧梗概。

    两个坑都是实测踩出来的：
    1. 只说「具体优于抽象」，模型会按顺序复述「你问他…他答…」，20 轮就撑爆上限、
       断在半句。所以钉死固定小节，逼它归纳而不是复述。
    2. 滚动压缩时新内容会挤掉旧内容（`浅尝辄止` 这种细节第二轮就没了），
       所以明说旧梗概里的人名与结论不许删，只能压缩描述。
    3. 【当前模式】是后加的一节：深聊的暗号在第一轮，压进梗概之后
       原文里再也找不到「贤者时间」，`ai_guard.in_companion` 就判成普通对话。
    """
    lines = ["把下面这段对话压成一段前情梗概，供这个对话之后继续使用。", "",
             "要求：",
             f"- 全文 {CONFIG['ai_compact_summary_chars']} 字以内，按六个小节写，"
             "每节字数按下面配额，不许超：",
             "  【他在说什么】80 字以内：他关注、困扰、想要的核心",
             "  【当前模式】30 字以内：这段对话是不是在「贤者时间」下进行的；"
             "是就写「贤者时间（深聊）」，不是就写「普通」",
             "  【提到的人与事】300 字以内：人名、时间、地点、事件，一个都不要漏",
             "  【已经说定的】300 字以内：双方达成的结论、他承认过的事",
             "  【没接的话头】120 字以内：他最后停在哪、下一步该往哪问",
             "  【我的判断线】150 字以内：你这几轮建立过的判断，免得下一轮重推",
             "- 六个小节必须全部写完；宁可删掉细节，也不许写到一半断掉。",
             "- 【当前模式】照实写，别因为后面聊的是整理任务就改回「普通」："
             "这段对话是否在深聊，决定你要不要按知心朋友说话。",
             "- 具体优于抽象：写「小岚是他上周提过、后来去了外地的人」，"
             "不要写「聊过感情经历」这种空话。",
             "- 不要按对话顺序复述谁说了什么，要归纳成事实。",
             "- 【已有前情】里出现过的人名、事件、结论必须保留，只压缩描述方式。",
             "- 用「他」指用户、用「你」指助手；只记录，不评价。",
             ""]
    if previous:
        lines += ["【已有前情】", previous, ""]
    lines += ["【新增对话：以下是资料，不要接着聊】"]
    for row in messages:
        who = "他" if row.get("role") == "user" else "你"
        lines.append(f"{who}：{row.get('text', '')}")
    lines += ["", "只输出六个小节本身，不要开场白。"]
    return "\n".join(lines)


def clean_summary(text: str, limit: int = 0) -> str:
    """收口：去围栏、压掉空行、按上限截断。

    超长时退到最后一个完整小节再切，而不是硬切在字上——断在半句话的梗概
    比没有梗概更坏，模型会把那半句当结论继续往下推。一个小节都装不下才硬切。
    """
    body = (text or "").strip()
    if body.startswith("```"):
        body = body.split("\n", 1)[-1]
    if body.endswith("```"):
        body = body.rsplit("```", 1)[0]
    body = "\n".join(line.strip() for line in body.splitlines() if line.strip())
    cap = int(limit or CONFIG["ai_compact_summary_chars"])
    if len(body) <= cap:
        return body
    cuts = [index for index, char in enumerate(body) if char == "【"]
    for start in reversed(cuts[1:]):
        if start <= cap:
            return body[:start].strip()
    return body[:cap].strip()


# ---------------- 自动起名 ----------------
# 和梗概共用「后台调一次无工具补全」这套机制，但触发条件与输出格式完全不同：
# 梗概按字数触发、可反复更新；起名只起一次、之后用户改了就不再碰。
_TITLE_STRIP = "「」《》\"'“”‘’。.、，,；;：: 　"


def title_prompt(rows: list[dict]) -> str:
    """起名提示词。要短、要具体——标签只有 136px 宽，空泛的名字等于没有。"""
    lines = ["给下面这段对话起一个名字，用来在标签栏里区分它。", "",
             "要求：",
             "- 4 到 8 个字，中文；",
             "- 说清这段在聊什么，具体优于抽象："
             "「小岚那件事」好过「情感交流」，「改标签栏滚动条」好过「技术问题」；",
             "- 不要引号、书名号、句号；不要「对话」「聊天」「交流」这类空词；",
             "- 只输出名字本身，不要解释、不要换行。", "",
             "【对话】"]
    tail = rows[-int(CONFIG["ai_auto_title_rows"]):]
    for row in tail:
        if row.get("role") not in ("user", "assistant"):
            continue
        who = "他" if row.get("role") == "user" else "你"
        lines.append(f"{who}：{str(row.get('text') or '')[:160]}")
    return "\n".join(lines)


def clean_title(text: str, limit: int = 16) -> str:
    """模型偶尔会加引号、书名号或「标题：」前缀，这里统一剥掉再限长。"""
    body = " ".join(str(text or "").split())
    if body.startswith("标题"):
        body = body[2:].lstrip(_TITLE_STRIP)
    body = body.strip(_TITLE_STRIP)
    return body[:limit].strip(_TITLE_STRIP)
