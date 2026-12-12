"""园丁正文链接改写：修断链（fix_link）、插入链接（add_link）与移除链接（remove_link）。

语义（已定，改动必须写进报告）：
- 只改正文里的 `[[名字]]`，**不混改** `referenced_node_ids`（id 引用另有 add_node_ref）。
- `fix_link` 的 `from_target` 只匹配 `[[...]]` 内部文本（去空白后精确相等），
  裸文本不算；`to_target` 必须是全库唯一存在的节点名，否则拒绝——不能在修断链时又造断链。
- `add_link` 用唯一上下文 `anchor_text`（代码块外、全文唯一）定位，插在锚点之后；
  不给锚点则追加到正文末尾，并在计划文案里写明「追加」。
- `remove_link` 与 `fix_link` 同口径只认 `[[...]]` 内部文本；默认移除全部出现，
  `occurrence`（1 起算）只移除单处；只命中代码块时明确报错，不静默返回 0 处。
- 代码块 / 行内代码里的 `[[...]]` 一律不参与；撤销沿用「区间 + 结果哈希」。
"""

from __future__ import annotations

from app.core import gardener_plan_patch as pplan
from app.core import link_offsets as lo
from app.core import linktext
from app.core import plan_text as pt
from app.errors import (AI_LINK_ANCHOR_AMBIGUOUS, AI_LINK_ANCHOR_NOT_FOUND,
                        AI_LINK_EMPTY, AI_LINK_NOT_FOUND, AI_LINK_ONLY_CODE,
                        AI_LINK_TARGET_AMBIGUOUS,
                        AI_LINK_TARGET_NOT_FOUND, AppError)

KIND_FIX_LINK = "fix_link"
KIND_ADD_LINK = "add_link"
KIND_REMOVE_LINK = "remove_link"
KINDS = (KIND_FIX_LINK, KIND_ADD_LINK, KIND_REMOVE_LINK)
TARGET_MAX = 120
ANCHOR_MAX = 200


def shape(kind: str, item: dict) -> tuple[dict, dict | None]:
    node_id = pt.pos_int(item.get("node_id"))
    if node_id is None:
        return {}, {"reason": "链接改写必须指定 node_id"}
    if kind == KIND_FIX_LINK:
        return _shape_fix(node_id, item)
    if kind == KIND_REMOVE_LINK:
        return _shape_remove(node_id, item)
    return _shape_add(node_id, item)


def _shape_fix(node_id: int, item: dict) -> tuple[dict, dict | None]:
    old = item.get("from_target")
    new = item.get("to_target")
    if not _valid_name(old) or not _valid_name(new):
        return {}, {"reason": "fix_link 需要 from_target 与 to_target（非空节点名）"}
    return {"node_id": node_id, "from_target": old.strip(),
            "to_target": new.strip()}, None


def _shape_add(node_id: int, item: dict) -> tuple[dict, dict | None]:
    target = item.get("target")
    if not _valid_name(target):
        return {}, {"reason": "add_link 需要 target（非空节点名）"}
    anchor = item.get("anchor_text")
    if anchor is not None and not isinstance(anchor, str):
        return {}, {"reason": "anchor_text 必须是字符串"}
    anchor = (anchor or "").strip()
    if len(anchor) > ANCHOR_MAX:
        return {}, {"reason": f"anchor_text 超过 {ANCHOR_MAX} 字"}
    return {"node_id": node_id, "target": target.strip(), "anchor_text": anchor}, None


def _shape_remove(node_id: int, item: dict) -> tuple[dict, dict | None]:
    target = item.get("target")
    if not _valid_name(target):
        return {}, {"reason": "remove_link 需要 target（非空节点名）"}
    occurrence, problem = _occurrence(item.get("occurrence"))
    if problem:
        return {}, {"reason": problem}
    return {"node_id": node_id, "target": target.strip(),
            "occurrence": occurrence}, None


def _occurrence(value) -> tuple[int | None, str | None]:
    """None 表示移除全部；只接受 1 起算的正整数。"""
    if value is None or value == "":
        return None, None
    if isinstance(value, bool):
        return None, "occurrence 必须是 1 起算的正整数"
    if isinstance(value, str):
        raw = value.strip()
        if not raw.isdigit():
            return None, "occurrence 必须是 1 起算的正整数"
        value = int(raw)
    if not isinstance(value, int) or value < 1:
        return None, "occurrence 必须是 1 起算的正整数；不传表示移除全部"
    return value, None


def _valid_name(value) -> bool:
    return isinstance(value, str) and bool(value.strip()) and len(value.strip()) <= TARGET_MAX


def signature(op: dict) -> tuple:
    return (op.get("kind"), op.get("node_id"), op.get("from_target"),
            op.get("to_target"), op.get("target"), op.get("anchor_text"),
            op.get("occurrence"))


def _matching_links(text: str, target: str) -> list[tuple[int, int, str]]:
    """`[[target]]` 的 (start, end, 原文)；只看代码块外，按出现顺序。"""
    return [(start, end, text[start:end])
            for start, end, name in lo.link_spans(text) if name == target]


def _raw_link_count(text: str, target: str) -> int:
    """原文（含代码块）里 `[[target]]` 的处数：用来区分「只在代码块内」。"""
    return sum(1 for match in linktext.LINK_RE.finditer(text)
               if match.group(1).strip() == target)


def _locate(text: str, target: str) -> list[tuple[int, int, str]]:
    spans = _matching_links(text, target)
    if spans:
        return spans
    if _raw_link_count(text, target):
        raise AppError(AI_LINK_ONLY_CODE,
                       f"[[{target}]] 只出现在代码块 / 行内代码里，未改动")
    raise AppError(AI_LINK_NOT_FOUND, f"正文里没有 [[{target}]]")


def _select(spans: list[tuple[int, int, str]],
            occurrence: int | None) -> list[tuple[int, int, str]]:
    """默认全部移除；给了 occurrence 就只取那一处，越界按「未找到」处理。"""
    if occurrence is None:
        return spans
    if occurrence > len(spans):
        raise AppError(AI_LINK_NOT_FOUND,
                       f"occurrence={occurrence} 超出范围，正文只有 {len(spans)} 处")
    return [spans[occurrence - 1]]


def _ensure_target(name: str, names: list[str]) -> None:
    count = sum(1 for existing in names if existing == name)
    if count == 0:
        raise AppError(AI_LINK_TARGET_NOT_FOUND, f"目标节点「{name}」不存在，不能链到一个不存在的名字")
    if count > 1:
        raise AppError(AI_LINK_TARGET_AMBIGUOUS,
                       f"目标节点「{name}」有 {count} 个重名节点，链接会指向歧义")


def fix(text: str, op: dict) -> tuple[str, dict]:
    spans = _matching_links(text, op["from_target"])
    if not spans:
        raise AppError(AI_LINK_NOT_FOUND,
                       f"正文里没有 [[{op['from_target']}]]（只认双链内部文本，裸文本不算）")
    link = f"[[{op['to_target']}]]"
    result, intervals = _replace(text, spans, link)
    if result == text:
        raise AppError(AI_LINK_EMPTY, "修正前后没有变化")
    return result, _snapshot(result, intervals, link)


def add(text: str, op: dict) -> tuple[str, dict]:
    link = f"[[{op['target']}]]"
    anchor = op.get("anchor_text") or ""
    if anchor:
        starts = lo.literal_starts(text, anchor)
        if not starts:
            raise AppError(AI_LINK_ANCHOR_NOT_FOUND, f"正文里找不到锚点「{anchor}」")
        if len(starts) > 1:
            raise AppError(AI_LINK_ANCHOR_AMBIGUOUS,
                           f"锚点「{anchor}」出现 {len(starts)} 次，无法唯一定位")
        offset = starts[0] + len(anchor)
        result = text[:offset] + link + text[offset:]
    else:
        sep = "\n" if text and not text.endswith("\n") else ""
        offset = len(text) + len(sep)
        result = text + sep + link
    intervals = [{"start": offset, "length": len(link), "old": ""}]
    return result, _snapshot(result, intervals, link)


def remove(text: str, op: dict) -> tuple[str, dict]:
    """移除 `[[target]]` 本身（不删正文文字），返回处数。"""
    spans = _locate(text, op["target"])
    selected = _select(spans, op.get("occurrence"))
    result, intervals = _cut(text, selected)
    return result, _snapshot(result, intervals, "")


def _replace(text: str, spans: list[tuple[int, int, str]],
             link: str) -> tuple[str, list[dict]]:
    """把每个命中原样换成 link；区间记在结果串里，并保留每处原文供撤销。"""
    out: list[str] = []
    intervals: list[dict] = []
    cursor = 0
    delta = 0
    for start, end, raw in spans:
        out.append(text[cursor:start])
        out.append(link)
        intervals.append({"start": start + delta, "length": len(link), "old": raw})
        cursor = end
        delta += len(link) - (end - start)
    out.append(text[cursor:])
    return "".join(out), intervals


def _cut(text: str, spans: list[tuple[int, int, str]]) -> tuple[str, list[dict]]:
    """删除命中区间本身；结果串里长度 0 的区间，撤销时按原文回插。"""
    out: list[str] = []
    intervals: list[dict] = []
    cursor = 0
    delta = 0
    for start, end, raw in spans:
        out.append(text[cursor:start])
        intervals.append({"start": start + delta, "length": 0, "old": raw})
        cursor = end
        delta -= end - start
    out.append(text[cursor:])
    return "".join(out), intervals


def _snapshot(result: str, intervals: list[dict], link: str) -> dict:
    return {"result_hash": pplan.hash_text(result), "intervals": intervals,
            "old_text": "", "new_text": link}


def execute(text: str, op: dict) -> tuple[str, dict]:
    kind = op.get("kind")
    if kind == KIND_FIX_LINK:
        return fix(text, op)
    if kind == KIND_REMOVE_LINK:
        return remove(text, op)
    return add(text, op)


def enrich(text: str, op: dict, names: list[str], node_name: str) -> dict:
    """计划阶段校验目标存在性 / 锚点唯一性，并把结果摘要写进计划条目。"""
    if op.get("kind") == KIND_REMOVE_LINK:
        return _enrich_remove(text, op, node_name)
    if op.get("kind") == KIND_FIX_LINK:
        if op["from_target"] == op["to_target"]:
            raise AppError(AI_LINK_EMPTY, "from_target 与 to_target 相同，修正前后没有变化")
        _ensure_target(op["to_target"], names)
        spans = _matching_links(text, op["from_target"])
        if not spans:
            raise AppError(AI_LINK_NOT_FOUND, f"正文里没有 [[{op['from_target']}]]")
        result, _ = _replace(text, spans, f"[[{op['to_target']}]]")
        label = f"🔗 {node_name} · 修正链接 {op['from_target']} → {op['to_target']} · {len(spans)} 处"
        count = len(spans)
    else:
        _ensure_target(op["target"], names)
        anchor = op.get("anchor_text") or ""
        result, _ = add(text, op)
        verb = "插入" if anchor else "追加"
        label = f"🔗 {node_name} · {verb}链接 [[{op['target']}]]"
        count = 1
    return {"node_name": node_name, "label": label, "undo": {},
            "from_text": f"正文 {len(text)} 字 · 命中 {count} 处",
            "to_text": f"正文变为 {len(result)} 字"}


def _enrich_remove(text: str, op: dict, node_name: str) -> dict:
    """移除链接的计划预览：处数写进 label，代码块内被跳过的命中单独提示。"""
    target = op["target"]
    spans = _locate(text, target)
    selected = _select(spans, op.get("occurrence"))
    result, _ = _cut(text, selected)
    skipped = _raw_link_count(text, target) - len(spans)
    extra = f" · 另有 {skipped} 处在代码块内，不改动" if skipped else ""
    return {"node_name": node_name,
            "label": f"🔗 {node_name} · 移除链接 [[{target}]] · 共 {len(selected)} 处",
            "undo": {}, "remove_count": len(selected),
            "from_text": f"正文 {len(text)} 字 · 命中 {len(spans)} 处 · 本次 {len(selected)} 处{extra}",
            "to_text": f"移除 {len(selected)} 处 · 正文变为 {len(result)} 字"}


def undo_step(op: dict, nodes: dict, attachments: dict) -> tuple[dict | None, dict | None]:
    node = nodes.get(op.get("node_id"))
    if node is None:
        return _conflict(op, "这篇节点已不存在，撤不回去"), None
    undo = op.get("undo") or {}
    if not undo.get("result_hash") or not undo.get("intervals"):
        return _conflict(op, "没有本次链接改写的快照，撤不回去"), None
    if node.get("content_hash") != undo.get("result_hash"):
        return _conflict(op, "正文后来又被改过，不覆盖你的改动"), None
    return None, {"op_id": op.get("id"), "kind": op.get("kind"),
                  "node_id": op.get("node_id"),
                  "result_hash": undo["result_hash"], "intervals": list(undo["intervals"]),
                  "old_text": "", "new_text": undo.get("new_text", "")}


def _conflict(op: dict, message: str) -> dict:
    return {"op_id": op.get("id"), "kind": op.get("kind"), "message": message}
