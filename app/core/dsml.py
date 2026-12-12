"""DeepSeek DSML 标记的救援层：从正文里解析结构化的工具调用。

DeepSeek 偶尔会把本该走 `tool_calls` 的结构当成正文吐出来（DSML 是它的
标记语言）。本模块只解析与清理，不执行工具；执行仍走 AIService 的同一条
链路，白名单 / plan_guard / library_guard 都在那边。
"""

from __future__ import annotations

import json
import re

MARK = "｜｜DSML｜｜"
BAR_ALIAS = "||DSML||"
UNPARSED = "工具调用格式未被识别，这次调用没有执行。"
EMPTY = "模型没有返回任何内容，这次没有执行工具。请重试，或把任务说具体一点。"

_INVOKE = re.compile(
    "<" + MARK + r'\s+invoke\s+name="([^"]*)"\s*>(.*?)</' + MARK + r"\s*invoke>",
    re.S)
_PARAM = re.compile(
    "<" + MARK + r'\s+parameter\s+name="([^"]*)"(?:\s+string="(true|false)")?\s*>'
    r"(.*?)</" + MARK + r"\s*parameter>", re.S)
_TAG = re.compile(r"</?[^<>\n]*DSML[^<>\n]*>")
_BLOCK = re.compile(
    "<" + MARK + r"\s+invoke\b.*?(?:</" + MARK + r"\s*invoke>|$)", re.S)


def has_markup(text: str) -> bool:
    text = text or ""
    return MARK in text or BAR_ALIAS in text


def clean(text: str) -> str:
    """整块去掉 DSML 调用（含内部 parameter 与值），保留其余正文。

    未闭合的块删到文末；解析失败时也不会把参数值漏成正文。
    """
    body = (text or "").replace(BAR_ALIAS, MARK)
    body = _BLOCK.sub("", body)
    body = _TAG.sub("", body)
    return re.sub(r"\n{3,}", "\n\n", body).strip()


def parse(text: str) -> tuple[list[dict], str]:
    """返回 (结构化调用, 去掉标记后的正文)；调用项带 id 与 JSON 字符串参数。"""
    body = (text or "").replace(BAR_ALIAS, MARK)
    calls: list[dict] = []
    for index, block in enumerate(_INVOKE.finditer(body), start=1):
        name = block.group(1).strip()
        args = {pm.group(1).strip(): _value(pm.group(3), pm.group(2))
                for pm in _PARAM.finditer(block.group(2))}
        calls.append({"id": f"dsml-{index}", "name": name,
                      "arguments": json.dumps(args, ensure_ascii=False)})
    return calls, clean(body)


def landing(reply: dict, final: str) -> tuple[list[dict], str, bool]:
    """把一轮模型回复落到统一口径，返回 (调用列表, 最终正文, 是否结束循环)。"""
    content = str(reply.get("content") or "")
    calls = reply.get("tool_calls") or []
    if not calls:
        return _from_content(reply, content, final)
    if has_markup(content):         # 结构化调用优先，正文里的标记只清理、不重解析
        reply["content"] = clean(content)
    return calls, (reply["content"] or final), False


def _from_content(reply: dict, content: str, final: str) -> tuple[list[dict], str, bool]:
    """没有结构化调用时，从正文里捞标记；捞不到就给明确错误。"""
    if not has_markup(content):
        if content.strip():
            return [], content.strip(), True
        return [], (final or EMPTY), True
    parsed, text = parse(content)
    reply["content"] = text
    if not parsed:
        note = f"{text}\n\n{UNPARSED}" if text else EMPTY
        return [], note, True
    reply["tool_calls"] = parsed
    reply["dsml_parsed"] = True
    return parsed, (text or final), False


def _value(raw: str, flag: str | None) -> object:
    text = raw.strip()
    if flag != "false":
        return text
    try:
        return json.loads(text)
    except ValueError:
        return text
