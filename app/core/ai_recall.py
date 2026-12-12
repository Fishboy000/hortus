"""回查本会话原文：被梗概折叠、或超出注入预算的那部分对话，让模型自己翻。

为什么需要：注入只带最近 200 条 / 2 万字，更早的压成梗概；梗概是归纳，人名、日期
与结论都会走形。模型想核实「你上次原话怎么说的」时没有任何手段，只能凭梗概推，
推错了又不能说「我忘了」——于是出现「我记着但那段没记全」这类话。
纯字符串，无 IO：行由调用方从会话文件读好传进来。
"""

from __future__ import annotations

_MAX_LIMIT = 10
_MAX_WINDOW = 1200
_ROLE = {"user": "他", "assistant": "你"}


def recall(rows: list[dict], args: dict, limit: int = 6,
           window: int = 400) -> dict:
    """按关键词（可空）从新到旧翻本会话原文，带位置编号与分页。"""
    q = str(args.get("q") or "").strip()
    size = _bound(args.get("limit"), limit, _MAX_LIMIT)
    start = _bound(args.get("offset"), 0, None, floor=0)
    hits = _hits(rows, q)
    page = hits[start:start + size]
    out = {"matches": [_row(hit, window) for hit in page],
           "total": len(hits), "returned": len(page), "offset": start,
           "has_more": start + len(page) < len(hits),
           "next_offset": (start + len(page)) if start + len(page) < len(hits) else None,
           "note": _note(q, hits, page)}
    return out


def _hits(rows: list[dict], q: str) -> list[tuple[int, dict]]:
    """(序号, 行)：序号是在整段会话里的第几条（1 起算），给模型指代用。"""
    live = [(index + 1, row) for index, row in enumerate(rows or [])
            if row.get("role") in _ROLE and str(row.get("text") or "").strip()]
    if not q:
        return live[::-1]
    needle = q.lower()
    return [item for item in live if needle in str(item[1].get("text")).lower()][::-1]


def _row(item: tuple[int, dict], window: int) -> dict:
    index, row = item
    text = str(row.get("text") or "")
    cap = min(max(1, window), _MAX_WINDOW)
    out = {"n": index, "who": _ROLE.get(row.get("role"), "?"), "text": text[:cap]}
    if len(text) > cap:
        out["more"] = len(text) - cap
    stamp = str(row.get("ts") or "")
    if stamp:
        out["ts"] = stamp.replace("T", " ")
    return out


def _note(q: str, hits: list, page: list) -> str:
    if not hits:
        head = (f"本会话原文里没有出现「{q}」" if q else "本会话没有更早的原文")
        return head + "；这是翻会话记录，不是检索知识库，别把它当成库里没有"
    order = "从新到旧" if q else "最近几条，从新到旧"
    return f"{order}；n 是这段对话里的第几条"


def _bound(value, default: int, top: int | None, floor: int = 1) -> int:
    """模型给的数可能越界或不是数：一律夹到 [floor, top]，坏值回落默认。"""
    try:
        size = int(value)
    except (TypeError, ValueError):
        return default
    size = max(floor, size)
    return min(size, top) if top is not None else size
