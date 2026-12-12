"""园丁正文定点编辑（patch_content）：形状校验、定位、替换与撤销（纯函数）。

语义（已定，改动必须写进报告）：
- `old_text` 按**原文精确匹配**，不 strip、不统一换行；空串拒绝。
- `new_text` 允许空串，等于删除该片段（计划文案要写「删除片段」）。
- `occurrence` 从 1 起算；不传时要求全文唯一，多处直接报歧义（不默认改第一处）；
  全部替换必须显式传 `"all"`，不接受 0。
- 匹配只看代码块外；代码块 / 行内代码里的示例不参与定位。
- 撤销只存「替换区间 + 结果哈希」：撤销前校验哈希，再按区间逆序还原；
  哈希不一致整批中止，安全性等价于整段快照，但省空间。
"""

from __future__ import annotations

import hashlib

from app.core import link_offsets as lo
from app.core import plan_text as pt
from app.errors import (AI_BAD_PLAN, AI_PATCH_AMBIGUOUS, AI_PATCH_EMPTY, AI_PATCH_NOT_FOUND,
                        AI_PATCH_ONLY_CODE, AI_PATCH_RANGE, AppError)

KIND_PATCH = "patch_content"
KINDS = (KIND_PATCH,)
OCCURRENCE_ALL = "all"


def shape(kind: str, item: dict) -> tuple[dict, dict | None]:
    return _shape_patch(item)


def _shape_patch(item: dict) -> tuple[dict, dict | None]:
    node_id = pt.pos_int(item.get("node_id"))
    if node_id is None:
        return {}, {"reason": "定点改写必须指定 node_id"}
    old = item.get("old_text")
    if not isinstance(old, str) or not old:
        return {}, {"reason": "old_text 必须是非空字符串（按原文精确匹配）"}
    if len(old) > pt.REPLACE_MAX_LEN:
        return {}, {"reason": f"old_text 超过 {pt.REPLACE_MAX_LEN} 字"}
    if "new_text" not in item:
        return {}, {"reason": "定点改写必须给 new_text；删除片段时传空串"}
    new = item.get("new_text")
    if new is None:
        new = ""
    if not isinstance(new, str):
        return {}, {"reason": "new_text 必须是字符串"}
    if len(new) > pt.REPLACE_MAX_LEN:
        return {}, {"reason": f"new_text 超过 {pt.REPLACE_MAX_LEN} 字"}
    occurrence, problem = _occurrence(item.get("occurrence"))
    if problem:
        return {}, {"reason": problem}
    return {"node_id": node_id, "old_text": old, "new_text": new,
            "occurrence": occurrence}, None


def _occurrence(value) -> tuple[str | int | None, str | None]:
    """None（要求唯一）/ 正整数 / "all"；0、负数、小数一律拒。"""
    if value is None or value == "":
        return None, None
    if isinstance(value, bool):
        return None, "occurrence 必须是 1 起算的正整数或 all"
    if isinstance(value, str):
        raw = value.strip().lower()
        if raw == OCCURRENCE_ALL:
            return OCCURRENCE_ALL, None
        if not raw.isdigit():
            return None, "occurrence 必须是 1 起算的正整数或 all"
        value = int(raw)
    if not isinstance(value, int):
        return None, "occurrence 必须是 1 起算的正整数或 all"
    if value == 0:
        return None, "occurrence 从 1 起算，不能用 0；全部替换请用 all"
    if value < 0:
        return None, "occurrence 不能为负数"
    return value, None


def signature(op: dict) -> tuple:
    return (op.get("kind"), op.get("node_id"), op.get("old_text"),
            op.get("new_text"), op.get("occurrence"))


def locate(text: str, old: str) -> list[int]:
    """代码块外的全部命中起点；找不到时区分「只在代码块里」与「完全不存在」。"""
    starts = lo.literal_starts(text, old)
    if starts:
        return starts
    if old in text:
        raise AppError(AI_PATCH_ONLY_CODE,
                       "old_text 只出现在代码块 / 行内代码里，代码示例不参与定点改写")
    raise AppError(AI_PATCH_NOT_FOUND,
                   f"正文里找不到 old_text（正文共 {len(text)} 字）")


def select(starts: list[int], occurrence) -> list[int]:
    """按 occurrence 口径挑出本次要改的命中；越界与歧义用不同错误码。"""
    if occurrence == OCCURRENCE_ALL:
        return list(starts)
    if occurrence is None:
        if len(starts) == 1:
            return starts
        raise AppError(AI_PATCH_AMBIGUOUS,
                       f"old_text 在正文出现 {len(starts)} 次；"
                       "请用 occurrence 指定第几处，或传 all 全部替换")
    if occurrence > len(starts):
        raise AppError(AI_PATCH_RANGE,
                       f"occurrence={occurrence} 超出范围，正文只有 {len(starts)} 处命中")
    return [starts[occurrence - 1]]


def apply(text: str, starts: list[int], old: str, new: str) -> tuple[str, list[dict]]:
    """按选中起点替换，返回 (结果正文, 结果串里的替换区间)。

    区间记的是 `new` 在**结果串**里的起点与长度；撤销按区间逆序还原，
    逆序保证右侧改动不会挪动左侧区间的坐标。
    """
    out: list[str] = []
    intervals: list[dict] = []
    cursor = 0
    delta = 0
    for pos in starts:
        out.append(text[cursor:pos])
        out.append(new)
        intervals.append({"start": pos + delta, "length": len(new)})
        cursor = pos + len(old)
        delta += len(new) - len(old)
    out.append(text[cursor:])
    result = "".join(out)
    if result == text:
        raise AppError(AI_PATCH_EMPTY,
                       "这次定点改写没有任何变化（new_text 与命中的原文相同）")
    return result, intervals


def undo_step(op: dict, nodes: dict, attachments: dict) -> tuple[dict | None, dict | None]:
    """撤销：现场正文哈希必须仍是本次执行结果；区间与原文一并回传给执行器。"""
    node = nodes.get(op.get("node_id"))
    if node is None:
        return _conflict(op, "这篇节点已不存在，撤不回去"), None
    undo = op.get("undo") or {}
    if not undo.get("result_hash") or not undo.get("intervals"):
        return _conflict(op, "没有本次定点改写的快照，撤不回去"), None
    if node.get("content_hash") != undo.get("result_hash"):
        return _conflict(op, "正文后来又被改过，不覆盖你的改动"), None
    return None, {"op_id": op.get("id"), "kind": KIND_PATCH,
                  "node_id": op.get("node_id"),
                  "result_hash": undo.get("result_hash"),
                  "intervals": list(undo.get("intervals") or []),
                  "old_text": undo.get("old_text", ""),
                  "new_text": undo.get("new_text", "")}


def _conflict(op: dict, message: str) -> dict:
    return {"op_id": op.get("id"), "kind": op.get("kind"), "message": message}


def enrich(node_name: str, current: str, op: dict) -> dict:
    """计划阶段渲染：定位、唯一性、空操作都在这里判掉。"""
    starts = locate(current, op["old_text"])
    selected = select(starts, op.get("occurrence"))
    result, _ = apply(current, selected, op["old_text"], op["new_text"])
    deleting = op["new_text"] == ""
    label = (f"✂️ {node_name} · 删除片段 {len(op['old_text'])} 字" if deleting else
             f"✍️ {node_name} · 定点改写 {len(selected)} 处")
    return {
        "node_name": node_name, "label": label,
        "from_text": f"正文 {len(current)} 字 · 命中 {len(starts)} 处 · 本次 {len(selected)} 处",
        "to_text": (f"删除 {len(op['old_text'])} 字" if deleting else
                    f"每处 {len(op['old_text'])} → {len(op['new_text'])} 字，"
                    f"正文变为 {len(result)} 字"),
        "undo": {},
    }


def execute(text: str, op: dict) -> tuple[str, dict]:
    """执行时重新定位（计划可能隔很久才确认），并生成区间 + 结果哈希快照。"""
    starts = locate(text, op["old_text"])
    selected = select(starts, op.get("occurrence"))
    result, intervals = apply(text, selected, op["old_text"], op["new_text"])
    return result, {"result_hash": _hash(result), "intervals": intervals,
                    "old_text": op["old_text"], "new_text": op["new_text"]}


def revert(text: str, action: dict) -> str:
    """校验结果哈希后按区间逆序还原；区间内容对不上也中止。

    区间自带 `old` 时优先用它（链接替换的每处原文可能带空白，不能统一成一份）。
    """
    if _hash(text) != action.get("result_hash"):
        raise AppError(AI_BAD_PLAN, "正文在你撤销前又被改过，整批中止")
    for interval in reversed(action.get("intervals") or []):
        start = int(interval.get("start", 0))
        length = int(interval.get("length", 0))
        if text[start:start + length] != action.get("new_text", ""):
            raise AppError(AI_BAD_PLAN, "替换区间与现场对不上，整批中止")
        old = interval.get("old", action.get("old_text", ""))
        text = text[:start] + old + text[start + length:]
    return text


def hash_text(text: str) -> str:
    return _hash(text)


def _hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()
