"""改名联动：扫描正文 `[[旧名]]`、按区间改写、按区间还原（纯函数 + 执行辅助）。

- 只改代码块外的 `[[名字]]`，`referenced_node_ids` 不受改名影响，这里一律不碰；
- 计划阶段只扫已解锁正文；范围内存在加密节点时，开启同步会直接拒绝；
- 计划阶段记的是「计划那一刻」的正文哈希与区间；
- 执行时**不信计划里的区间**：同一批里前一条改名会把标题长度改掉（`（2026.6.20）`
  变 `(2026.6.20) `，多一个字符），旧区间再写回去会啃掉正文边界。一律按当前正文
  重新扫 `[[要替换的名字]]` 定位；
- 比对基准按**计划内累进**：某篇正文第一次被本计划碰到时比计划时刻的哈希（这才
  是「用户有没有手改」的判据）；同一批后面几条比的是「前面那条写完之后」的结果，
  否则同批互踩会被误判成用户手改（2026-12-01 修复，真实库 34 条误报全是这一种）；
- 任何一篇真被手改过就整批中止，绝不覆盖。
"""

from __future__ import annotations

from app.core import gardener_plan_patch as pplan
from app.core import link_offsets
from app.errors import AI_BAD_PLAN, AI_LIMIT_EXCEEDED, AI_PLAN_STALE, AppError

MAX_LINKS = 1000          # 单次改名最多联动多少处
LINKED_MAX_EDITS = 200    # 单次改名最多联动多少篇
ABORT = "正文在改名前被改过，整批中止，不覆盖你的改动"


def prepare(old: str, new: str, view: dict) -> dict:
    """扫全库正文，返回计数、可执行区间与一句给用户看的提示。"""
    allowed = view.get("allowed")
    update = bool(view.get("update"))
    inside, outside, edits, encrypted = 0, 0, [], []
    for node in view.get("nodes") or []:
        if node.is_encrypted:
            encrypted.append(node.id)
            continue
        body = (view.get("texts") or {}).get(node.id, "") or ""
        hit, miss, edit = _one(node, body, old, new, allowed)
        inside += hit
        outside += miss
        if edit:
            edits.append(edit)
    _guard_limits(inside, len(edits), encrypted, allowed, update)
    return {"total": inside, "outside": outside, "locked": len(encrypted),
            "edits": edits if update else [], "hint": _hint(inside, outside, len(encrypted), update)}


def _one(node, body: str, old: str, new: str, allowed) -> tuple[int, int, dict | None]:
    spans = [item for item in link_offsets.link_spans(body) if item[2] == old]
    if not spans:
        return 0, 0, None
    if allowed is not None and node.id not in allowed:
        return 0, len(spans), None
    intervals = [{"start": start, "end": end} for start, end, _ in spans]
    result = rewrite(body, intervals, f"[[{new}]]")
    edit = {"node_id": node.id, "intervals": intervals,
            "before_hash": pplan.hash_text(body), "after_hash": pplan.hash_text(result)}
    return len(spans), 0, edit


def _guard_limits(inside: int, edit_count: int, encrypted: list, allowed, update: bool) -> None:
    if not update:
        return
    if inside > MAX_LINKS or edit_count > LINKED_MAX_EDITS:
        raise AppError(AI_LIMIT_EXCEEDED,
                       f"联动引用太多（{inside} 处 / {edit_count} 篇），请分批改名")
    if encrypted and (allowed is None or any(x in allowed for x in encrypted)):
        raise AppError(AI_BAD_PLAN, "工作范围内有加密笔记，无法确认它的引用；请先解锁或关闭同步")


def _hint(inside: int, outside: int, locked: int, update: bool) -> str:
    if not update:
        total = inside + outside
        return f" · 将产生 {total} 处断链（不改正文）" if total else " · 无正文引用"
    tail = f" · 已同步 {inside} 处" if inside else ""
    if outside:
        tail += f"；范围外 {outside} 处未改"
    if locked:
        tail += f"；{locked} 篇加密未扫描"
    return tail


def rewrite(body: str, intervals: list[dict], replacement: str) -> str:
    """按区间从右往左替换，避免前面的长度变化破坏后面的下标。"""
    result = body
    for item in reversed(intervals):
        result = result[:item["start"]] + replacement + result[item["end"]:]
    return result


def apply(node_service, op: dict, base: dict | None = None) -> None:
    """把计划里的联动正文改成新名；`base` 是本计划已写下的正文哈希（可回填）。"""
    old = op.get("node_name") or (op.get("undo") or {}).get("name")
    if not old:
        raise AppError(AI_BAD_PLAN, "缺少原名字，没法定位要联动的正文")
    _write(node_service, op.get("backlinks") or [], (old, op["name"]), base, undo=False)


def undo(node_service, action: dict, base: dict | None = None) -> None:
    """撤销改名时把正文里的 `[[新名]]` 还原成 `[[旧名]]`。"""
    new = action.get("new_name")
    if not new:                    # 本次改动之前执行的旧计划：只能按计划里的区间还原
        _write_fixed(node_service, action.get("backlinks") or [], action["name"])
        return
    _write(node_service, action.get("backlinks") or [], (new, action["name"]), base, undo=True)


def _write(node_service, edits: list, names: tuple[str, str],
           base: dict | None, undo: bool) -> None:
    """先全量校验哈希，再逐篇按当前正文重新定位后统一写。

    `names` 是（当前正文里的目标名，替换成什么）：执行时是（旧名，新名），撤销时反之。
    """
    source, target = names
    bodies = [node_service.get_detail(item["node_id"]).get("content") or "" for item in edits]
    for body, edit in zip(bodies, edits):
        if pplan.hash_text(body) != _expected(edit, base, undo):
            raise AppError(AI_PLAN_STALE, ABORT)
    for body, edit in zip(bodies, edits):
        spans = _spans(body, source)
        if not spans:              # 哈希对得上却没有命中：只登记基线，不写正文
            _rebase(edit, base, pplan.hash_text(body), spans, undo)
            continue
        result = rewrite(body, spans, f"[[{target}]]")
        node_service.save_content(edit["node_id"], result)
        _rebase(edit, base, pplan.hash_text(result), spans, undo)


def _write_fixed(node_service, edits: list, name: str) -> None:
    """旧计划兼容：按计划里存下的区间还原，只认结果哈希。"""
    bodies = [node_service.get_detail(item["node_id"]).get("content") or "" for item in edits]
    for body, edit in zip(bodies, edits):
        if pplan.hash_text(body) != edit.get("after_hash"):
            raise AppError(AI_PLAN_STALE, ABORT)
    for body, edit in zip(bodies, edits):
        node_service.save_content(edit["node_id"],
                                  rewrite(body, edit["intervals"], f"[[{name}]]"))


def _spans(body: str, source: str) -> list[dict]:
    """当前正文里 `[[source]]` 的全部区间（代码块内不算）。"""
    return [{"start": start, "end": end}
            for start, end, target in link_offsets.link_spans(body)
            if target == source]


def _expected(edit: dict, base: dict | None, undo: bool) -> str:
    """本计划写过这篇就比「上一次写下的结果」，否则比计划时刻的快照。"""
    key = str(edit["node_id"])
    if base is not None and key in base:
        return base[key]
    return edit.get("after_hash" if undo else "before_hash") or ""


def _rebase(edit: dict, base: dict | None, result_hash: str, spans: list[dict],
            undo: bool = False) -> None:
    """把本次实际用到的区间与结果哈希写回，供预览 / 撤销 / 下一次比对复用。"""
    edit["intervals"] = spans
    if not undo:
        edit["after_hash"] = result_hash
    if base is not None:
        base[str(edit["node_id"])] = result_hash
