"""白板只读工具：给园丁看「当前这块板」的结构、连线、引用与断链。

数据来源是前端发来的只读快照（`web/js/views/wb-observe.js::payload`），不是磁盘上的
`.canvas`——用户没存盘时磁盘那份是旧的，AI 说错就在这一层。本模块不读文件、不访问
store，纯整形 + 校验，因此可以 100% 单测。

三条对外口径（与 tool_guides 一致）：
1. 连线方向报 forward / both / none（由 fromEnd·toEnd 折算），不是 from/to；
2. 连线没有语义类型，只有 label，不许据此推断关系；
3. 分组是矩形包含的派生关系，`derived=True`，不是 edge。
"""

from __future__ import annotations

MAX_CARDS = 300
MAX_EDGES = 900
MAX_TEXT = 300
MAX_LABEL = 40
MAX_BRIEF = 1200
MAX_BRIEF_TOP = 3
MAX_LINK_ROWS = 10
DIRS = ("forward", "both", "none")


def _clip(value, limit: int) -> str:
    text = str(value or "")
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _id(value):
    return value if isinstance(value, str) and value else None


def _num(value, default: int = 0) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) else default


def _maybe_num(value):
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _txt(value, limit: int, default: str = "") -> str:
    return _clip(value, limit) if isinstance(value, str) else default


def _card(raw: dict):
    cid = _id(raw.get("id"))
    if cid is None:
        return None
    x, y = _num(raw.get("x")), _num(raw.get("y"))
    w, h = _num(raw.get("w")), _num(raw.get("h"))
    return {"id": cid, "type": _txt(raw.get("type"), 20, "text"),
            "label": _txt(raw.get("label"), MAX_LABEL, "卡片"),
            "text": _txt(raw.get("text"), MAX_TEXT),
            "ref": _txt(raw.get("ref"), 260),
            "nodeId": _num(raw.get("nodeId")),
            "attId": _txt(raw.get("attId"), 80),
            "resolved": _txt(raw.get("resolved"), 20, "unresolved"),
            "reason": _txt(raw.get("reason"), 80),
            "x": x, "y": y, "w": w, "h": h,
            "cx": x + w // 2, "cy": y + h // 2}


def _edge(raw: dict):
    f, t = _id(raw.get("f")), _id(raw.get("t"))
    if f is None or t is None:
        return None
    direction = raw.get("dir")
    return {"id": _txt(raw.get("id"), 40), "f": f, "t": t,
            "dir": direction if direction in DIRS else "forward",
            "label": _clip(raw.get("label") or "", 40)}


def _pick_cards(raw_list) -> list:
    picked = (_card(raw) for raw in raw_list if isinstance(raw, dict))
    return [c for c in picked if c][:MAX_CARDS]


def _pick_edges(raw_list, ids: set) -> list:
    picked = [e for e in (_edge(raw) for raw in raw_list if isinstance(raw, dict)) if e]
    return [e for e in picked if e["f"] in ids and e["t"] in ids][:MAX_EDGES]


def _degrees(ids: set, edges: list) -> dict:
    deg = {cid: 0 for cid in ids}
    for e in edges:
        deg[e["f"]] += 1
        deg[e["t"]] += 1
    return deg


def _groups(raw_list) -> list:
    out = []
    for raw in raw_list[:50]:
        if isinstance(raw, dict) and isinstance(raw.get("id"), str):
            out.append({"id": raw["id"],
                        "label": _clip(raw.get("label") or "分组", MAX_LABEL),
                        "ids": [str(x) for x in list(raw.get("ids") or [])[:120]]})
    return out


def sanitize(board) -> dict | None:
    """前端快照 → 后端可用的一份。坏字段丢弃而不是整份拒绝，缺卡不算错误。"""
    if not isinstance(board, dict):
        return None
    cards = _pick_cards(list(board.get("cards") or []))
    ids = {c["id"] for c in cards}
    edges = _pick_edges(list(board.get("edges") or []), ids)
    counts = board.get("counts")
    if not isinstance(counts, dict):
        counts = {}
    groups = _groups(list(board.get("groups") or []))
    broken = 0
    unresolved = 0
    for c in cards:
        if c["resolved"] in ("missing", "ambiguous"):
            broken += 1
        elif c["resolved"] == "unresolved":
            unresolved += 1
    return {"v": _num(board.get("v"), 1),
            "rev": _txt(board.get("rev"), 20),
            "attId": _txt(board.get("attId"), 80),
            "name": _txt(board.get("name"), 80, "未命名白板"),
            "nodeId": _maybe_num(board.get("nodeId")),
            "dirty": board.get("dirty") is True,
            "readonly": board.get("readonly") is True,
            "cards": cards, "edges": edges, "groups": groups,
            "deg": _degrees(ids, edges),
            "viewport": _viewport(board.get("viewport")),
            "dropped": max(0, _num(counts.get("dropped"))),
            "dropped_nodes": max(0, _num(counts.get("dropped_nodes"))),
            "broken": broken, "unresolved": unresolved}


def _viewport(raw):
    """前端视口中心的世界坐标（只用于给模型当参考，缺了或坏了一律当没有）。"""
    if not isinstance(raw, dict):
        return None
    x, y = raw.get("x"), raw.get("y")
    if not all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in (x, y)):
        return None
    return {"x": round(float(x)), "y": round(float(y))}


def _types(cards: list) -> str:
    names = (("file", "引用"), ("text", "文本"), ("web", "网页"), ("group", "分组"))
    parts = []
    for key, name in names:
        n = sum(1 for c in cards if c["type"] == key)
        if n:
            parts.append(f"{name} {n}")
    return " / ".join(parts) or "空"


def _dirs(edges: list) -> str:
    names = (("forward", "单向"), ("both", "双向"), ("none", "无向"))
    return " · ".join(f"{name} {sum(1 for e in edges if e['dir'] == key)}"
                      for key, name in names)


def _facts(board: dict) -> list:
    cards, edges = board["cards"], board["edges"]
    lines = [f"白板「{board['name']}」：{len(cards)} 张卡（{_types(cards)}）"
             f" / {len(edges)} 条连线（{_dirs(edges)}）"]
    if board["broken"]:
        lines.append(f"引用断了 {board['broken']} 张")
    isolated = sum(1 for c in cards if c["type"] != "group" and not board["deg"].get(c["id"]))
    if isolated:
        lines.append(f"孤立 {isolated} 张")
    if board["dropped"]:
        lines.append(f"读入时丢掉 {board['dropped']} 条坏连线")
    if board["unresolved"]:
        lines.append(f"{board['unresolved']} 张引用还没核对")
    return lines


def _flags(board: dict) -> list:
    return (["有未存盘改动（磁盘上还是旧版）"] if board["dirty"] else []) + \
           (["只读模式开着"] if board["readonly"] else [])


def _hub_line(board: dict) -> list:
    hubs = sorted([c for c in board["cards"] if board["deg"].get(c["id"])],
                  key=lambda c: board["deg"].get(c["id"], 0), reverse=True)[:MAX_BRIEF_TOP]
    if not hubs:
        return []
    return ["连得最多：" + "、".join(
        f"{c['label']}（{board['deg'].get(c['id'])} 条）" for c in hubs)]


def _broken_lines(board: dict) -> list:
    rows = [c for c in board["cards"] if c["resolved"] in ("missing", "ambiguous")][:3]
    return [f"断掉的引用：{c['label']}（{c['reason'] or '目标不在了'}）" for c in rows]


def brief(board: dict | None) -> str:
    """常驻状态块那一小段：只陈述事实，细节留给 board_read 翻。"""
    if not board or not board.get("cards"):
        return ""
    lines = _facts(board) + _hub_line(board) + _broken_lines(board) + _flags(board)
    lines.append("要看谁连谁用 board_read（outline / links / cards / refs）")
    return _clip("；".join(lines), MAX_BRIEF)


def _labels(board: dict) -> dict:
    return {c["id"]: c["label"] for c in board["cards"]}


def _bounds(cards: list):
    """已有卡的整体包围盒（没有卡时 None）；模型据此找空白区放新内容。"""
    if not cards:
        return None
    return {"minX": min(c["x"] for c in cards), "minY": min(c["y"] for c in cards),
            "maxX": max(c["x"] + c["w"] for c in cards),
            "maxY": max(c["y"] + c["h"] for c in cards)}


def _outline(board: dict, args: dict) -> dict:
    labels = _labels(board)
    offset = max(0, _num(args.get("offset")))
    limit = min(50, max(1, _num(args.get("limit"), 20)))
    page = board["cards"][offset:offset + limit]
    more = offset + len(page) < len(board["cards"])
    return {"board": board["name"], "rev": board["rev"],
            "counts": {"cards": len(board["cards"]), "edges": len(board["edges"]),
                       "groups": len(board["groups"]), "broken": board["broken"],
                       "unresolved": board["unresolved"],
                       "dropped_edges": board["dropped"], "dirty": board["dirty"]},
            "cards": [{"id": c["id"], "type": c["type"], "label": c["label"],
                       "deg": board["deg"].get(c["id"], 0),
                       "resolved": c["resolved"],
                       "cx": c["cx"], "cy": c["cy"], "w": c["w"], "h": c["h"]}
                      for c in page],
            "total": len(board["cards"]), "offset": offset,
            "next_offset": offset + len(page) if more else None,
            "bounds": _bounds(board["cards"]), "viewport": board.get("viewport"),
            "pairs": [{"id": e["id"], "from": e["f"], "from_label": labels.get(e["f"], ""),
                       "to": e["t"], "to_label": labels.get(e["t"], ""),
                       "dir": e["dir"], "label": e["label"]}
                      for e in board["edges"][:40]],
            "pairs_total": len(board["edges"]),
            "groups": [{"id": g["id"], "label": g["label"], "cards": len(g["ids"]),
                        "derived": True} for g in board["groups"]],
            "note": "连线只有 label，没有语义类型；分组是矩形包含的派生关系。"
                    "坐标是画布世界坐标（左上原点、y 向下、px），cx/cy 是卡片几何中心。"}


def _cards(board: dict, args: dict) -> dict:
    by_id = {c["id"]: c for c in board["cards"]}
    ids = [str(x) for x in list(args.get("ids") or [])][:5]
    rows = [({**by_id[cid], "deg": board["deg"].get(cid, 0)} if cid in by_id else
             {"id": cid, "error": "不在当前白板里（只能用 outline 里的 id）"}) for cid in ids]
    return {"cards": rows, "note": "正文最多 300 字；引用卡的文字属于笔记，不在白板里"}


def _link_row(edge: dict, other: str, label: str) -> dict:
    return {"target": other, "label": label, "dir": edge["dir"],
            "edge_label": edge["label"]}


def _links(board: dict, args: dict) -> dict:
    cid = _id(args.get("id"))
    if cid is None or cid not in board["deg"]:
        return {"error": "id 不在当前白板里；先 outline 拿卡片 id"}
    labels = _labels(board)
    out = [e for e in board["edges"] if e["f"] == cid]
    inn = [e for e in board["edges"] if e["t"] == cid]
    return {"id": cid, "label": labels.get(cid, ""),
            "out": [_link_row(e, e["t"], labels.get(e["t"], ""))
                    for e in out[:MAX_LINK_ROWS]], "out_total": len(out),
            "in": [_link_row(e, e["f"], labels.get(e["f"], ""))
                   for e in inn[:MAX_LINK_ROWS]], "in_total": len(inn),
            "dir_note": "dir=forward 表示 from 指向 to；both 双向；none 无向",
            "more": len(out) > MAX_LINK_ROWS or len(inn) > MAX_LINK_ROWS}


def _refs(board: dict, args: dict) -> dict:
    broken_only = args.get("broken_only") is not False
    # 只有带 ref 的卡才是「引用」；文本卡 / 分组没有可断的对象，不该混进体检
    rows = [c for c in board["cards"] if c["ref"]
            and (c["resolved"] != "ok" if broken_only else True)]
    rows = rows[:30]
    return {"broken_only": broken_only, "total": len(rows),
            "items": [{"id": c["id"], "label": c["label"], "ref": c["ref"],
                       "resolved": c["resolved"], "reason": c["reason"],
                       "nodeId": c["nodeId"], "attId": c["attId"]} for c in rows],
            "counts": {"broken": board["broken"], "unresolved": board["unresolved"],
                       "ok": sum(1 for c in board["cards"] if c["resolved"] == "ok")}}


_MODES = {"outline": _outline, "cards": _cards, "links": _links, "refs": _refs}


def run(board: dict | None, args: dict, allowed=None) -> dict:
    """只读入口：board 为空说明用户没开白板，直接报清楚而不是硬猜。

    allowed 是园丁当前工作范围（None = 全库）。板的归属节点在范围外就拒绝，
    与附件 / 节点的范围口径一致——用户开着也不等于允许模型越界读。
    """
    if not board:
        return {"error": "当前没有打开的白板；让用户先打开一块板，再问板内结构"}
    node_id = board.get("nodeId")
    if allowed is not None and node_id is not None and node_id not in allowed:
        return {"error": "这块白板的归属节点在当前工作范围之外，看不了"}
    mode = str(args.get("mode") or "outline")
    handler = _MODES.get(mode)
    if handler is None:
        return {"error": f"没有这个模式：{mode}（可选 outline / cards / links / refs）"}
    out = handler(board, args or {})
    out.setdefault("mode", mode)
    return out
