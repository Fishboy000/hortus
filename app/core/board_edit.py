"""白板 AI 提案的声明、上下文与编排（纯函数，无 IO、不落盘）。

园丁打开白板时多一个 `board_propose` 工具：模型用一批 op 提交对当前白板的修改——
新增 / 修改 / 删除卡片与连线（逐条校验在 `board_ops.py`）。本模块只做声明、上下文、
批级上限与跨条目冲突检查，产出前端可直接预览的一份提案；真正落板在前端
（幽灵预览确认后走白板自己的撤销栈与存盘链路），所以这里不碰文件、不写 garden.json。

约定（与工具说明 / 前端 wb-ai / wb-ghost 对齐）：
- 新卡用 `key`（1-32 字符）在提案内被 add_edge / update_edge 引用；key 不能与已有卡 id 重名。
- 已有卡 / 连线只认 board_read 里的真实 id；引用卡只认 node_id / att_id，解析成相对路径。
- 单批上限：新卡 80 / 新线 200 / 修改或删除卡 80 / 修改或删除线 200；超一点整批拒绝。
- 颜色只收 #RRGGBB 或空字符串（清空）。
- `center` 是模型给的参考几何中心（世界坐标，px，左上原点、y 向下）；前端按内容算尺寸后
  再落盒 / 避让，update_card 的 center 对已有卡按新尺寸居中。
"""
from __future__ import annotations

import uuid

from app.core.attachment import refs_by_node, refs_of_scope
from app.core.board_ops import (
    KINDS, LAYOUTS, MAX_TITLE, add_card, add_edge, card_key, classify, delete_card,
    delete_edge, limit_error, update_card, update_edge,
)
from app.core.tree import build_index, build_path

SPEC = {
    "description": (
        "在当前打开的白板上提交一批修改（新增 / 修改 / 删除卡片与连线）。"
        "只生成预览、不直接落地：用户在前端看到幽灵预览并点「应用到白板」后才生效。"
        "粗做框架与精修细节都用它——可以一次提交几十张卡和连线，也可以只改一张卡的位置 / 文字。"
        "单批上限：新增 80 张卡 / 200 条连线、修改或删除 80 张卡 / 200 条连线，超过会整批报错。"
        "坐标系：画布世界坐标，左上为原点，x 向右、y 向下，单位 px；每张卡的几何中心是"
        " (x + w/2, y + h/2)，即 board_read outline 里的 cx / cy。"
        "add_card 可给 center（期望的几何中心，参考点）：前端会按内容算卡片宽高、"
        "在你给的中心落盒，再按连接关系与已有卡片做防重叠 / 对齐微调（不会照搬离谱坐标）。"
        "已有卡的 id / 标签 / 宽高 / 中心坐标看 board_read outline（cards 含 id、label、cx/cy/w/h，另有 viewport）。"
        "update_card 用 id 修改已有卡：center 移动（给新几何中心）、w/h 调尺寸、text 改文本卡 / 分组正文"
        "（引用卡文字跟着文件走不能改）、color 改颜色；至少给一项。"
        "delete_card 用 id 删除已有卡（与它相连的线会一并删除，不用逐条 delete_edge）。"
        "新卡用自取 key（1-32 个字母数字下划线中文，不能与已有卡 id 相同）供 add_edge / update_edge 引用；"
        "add_edge 的 from / to 可以是已有卡 id 或本轮新卡的 key；已有连线 id 见 board_read 的 links / outline。"
        "update_edge 用 id 改已有连线：from / to 换端点（已有卡 id 或本轮新卡 key）、dir 改方向、label 改文字、"
        "color 改颜色；delete_edge 用 id 删除已有连线。"
        "layout 默认 right（向右思维导图）；用户说「下面 / 向下 / 组织结构图」时传 down。"
        "颜色 color 可给 #RRGGBB（如 #7f77dd）或空字符串清空。"
        "引用卡只认 id：笔记引用给 node_id、附件引用给 att_id（找不到就先用 find_nodes / "
        "list_attachments 查，不要猜；不要给路径）。"
        "提交成功只代表预览已生成，白板此刻还没变；board_read 也看不到未确认的改动，"
        "不要让用户以为已经画好了。"
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "title": {"type": "string", "description": "提案标题，简短（如「把三张卡挪到下面」）"},
            "layout": {"type": "string", "enum": ["right", "down"],
                       "description": "新增内容的展开方向：默认 right（向右）；用户说下面/向下用 down"},
            "ops": {"type": "array", "items": {
                "type": "object",
                "properties": {
                    "kind": {"type": "string", "enum": list(KINDS)},
                    "id": {"type": "string",
                           "description": "update_card / delete_card 的卡片 id，或 update_edge / delete_edge 的连线 id（board_read 里的真实 id）"},
                    "key": {"type": "string",
                            "description": "add_card 必填：新卡临时键（1-32 字符，不与已有卡 id 重名）"},
                    "type": {"type": "string", "enum": ["text", "note", "attachment"],
                             "description": "add_card 卡片类型，默认 text"},
                    "text": {"type": "string",
                             "description": "text 卡正文 / update_card 改文本卡正文（Markdown，最多 2000 字）"},
                    "node_id": {"type": "integer", "description": "note 引用卡的节点 id"},
                    "att_id": {"type": "string", "description": "attachment 引用卡的附件 id（att_ 开头）"},
                    "center": {"type": "object",
                               "description": "add_card 可选 / update_card 移动：期望的几何中心（世界坐标 px）",
                               "properties": {"x": {"type": "number"}, "y": {"type": "number"}}},
                    "w": {"type": "number", "description": "update_card 可选：新宽度（160~4000 px）"},
                    "h": {"type": "number", "description": "update_card 可选：新高度（64~4000 px）"},
                    "from": {"type": "string",
                             "description": "add_edge 起点 / update_edge 新起点：已有卡 id 或本轮新卡 key"},
                    "to": {"type": "string",
                           "description": "add_edge 终点 / update_edge 新终点：已有卡 id 或本轮新卡 key"},
                    "dir": {"type": "string", "enum": ["forward", "both", "none"],
                            "description": "连线方向，默认 forward（from → to）；both 双向；none 无向"},
                    "label": {"type": "string", "description": "连线文字（最多 120 字）"},
                    "color": {"type": "string",
                              "description": "卡片 / 连线颜色：#RRGGBB（如 #7f77dd）或空字符串清空"},
                },
                "required": ["kind"]}},
        },
        "required": ["ops"],
    },
}


def _fail(message: str, **extra) -> dict:
    return dict({"error": message}, **extra)


def _note_paths(nodes: list) -> tuple[dict, dict]:
    index = build_index(nodes)
    out = {}
    for node in nodes:
        chain = build_path(index, node.id)
        if chain:
            out[node.id] = "/".join(part["name"] for part in chain) + ".md"
    return out, index


def _att_index(entries, self_id: str) -> dict:
    """附件 id → 记录（列表或 index_by_id 字典都收），排除白板自己。"""
    items = entries.values() if isinstance(entries, dict) else entries
    by_id = {}
    for entry in items:
        if not isinstance(entry, dict):
            continue
        aid = entry.get("id")
        if not aid or aid == self_id:
            continue
        by_id[aid] = entry
    return by_id


def _guard(board, allowed) -> str:
    if not board:
        return "当前没有打开的白板；让用户先打开一块板，再往上画"
    node_id = board.get("nodeId")
    if allowed is not None and node_id is not None and node_id not in allowed:
        return "这块白板的归属节点在当前工作范围之外，不能往上加内容"
    if board.get("readonly"):
        return "白板现在是只读模式，先退出只读再添加内容"
    return ""


def _context(board, nodes, entries, allowed) -> dict:
    note_paths, index = _note_paths(nodes)
    cards = {c["id"]: c for c in board.get("cards") or []
             if isinstance(c, dict) and isinstance(c.get("id"), str) and c.get("id")}
    edges = {e["id"]: e for e in board.get("edges") or []
             if isinstance(e, dict) and isinstance(e.get("id"), str) and e.get("id")}
    return {
        "allowed": allowed, "index": index, "note_paths": note_paths,
        "att": _att_index(entries, str(board.get("attId") or "")),
        "refs": refs_of_scope(refs_by_node(nodes), allowed),
        "existing": set(cards), "cards": cards, "edges": edges,
        "keys": set(), "deleted_cards": set(), "deleted_edges": set(),
    }


def _meta(args: dict) -> tuple[str, str]:
    layout = str(args.get("layout") or "right").strip()
    if layout not in LAYOUTS:
        layout = "right"
    title = str(args.get("title") or "").strip()[:MAX_TITLE] or "白板变更"
    return layout, title


def _build_cards(numbered: list, ctx: dict) -> tuple[list | None, str]:
    cards = []
    for pos, op in numbered:
        key, why = card_key(pos, op, len(cards), ctx)
        if why:
            return None, why
        card, why = add_card(op, key, ctx)
        if card is None:
            return None, f"第 {pos} 条 add_card：{why}"
        ctx["keys"].add(key)
        cards.append(card)
    return cards, ""


def _build_card_edits(numbered_updates, numbered_deletes, ctx):
    updates, seen = [], set()
    for pos, op in numbered_updates:
        item, why = update_card(op, ctx)
        if item is None:
            return None, None, f"第 {pos} 条 update_card：{why}"
        if item["id"] in seen:
            return None, None, f"第 {pos} 条 update_card：卡片 {item['id']} 在本批重复修改，请合并成一条"
        seen.add(item["id"])
        updates.append(item)
    deletes, gone = [], set()
    for pos, op in numbered_deletes:
        item, why = delete_card(op, ctx)
        if item is None:
            return None, None, f"第 {pos} 条 delete_card：{why}"
        if item["id"] in gone:
            return None, None, f"第 {pos} 条 delete_card：卡片 {item['id']} 重复删除"
        gone.add(item["id"])
        deletes.append(item)
        ctx["deleted_cards"].add(item["id"])
    clash = [u["id"] for u in updates if u["id"] in ctx["deleted_cards"]]
    if clash:
        return None, None, f"同一张卡不能同时修改又删除（{clash[0]}），请只留一种操作"
    return updates, deletes, ""


def _build_edges(numbered: list, ctx: dict) -> tuple[list | None, str]:
    out = []
    for pos, op in numbered:
        edge, why = add_edge(op, ctx)
        if edge is None:
            return None, f"第 {pos} 条 add_edge：{why}"
        out.append(edge)
    return out, ""


def _build_edge_updates(numbered, ctx):
    updates, seen = [], set()
    for pos, op in numbered:
        item, why = update_edge(op, ctx)
        if item is None:
            return None, f"第 {pos} 条 update_edge：{why}"
        if item["id"] in seen:
            return None, f"第 {pos} 条 update_edge：连线 {item['id']} 在本批重复修改，请合并成一条"
        seen.add(item["id"])
        base = ctx["edges"].get(item["id"]) or {}
        ends = (item.get("from") or base.get("f"), item.get("to") or base.get("t"))
        if ends[0] in ctx["deleted_cards"] or ends[1] in ctx["deleted_cards"]:
            return None, f"第 {pos} 条 update_edge：连线 {item['id']} 的一端卡片在本批被删除了"
        updates.append(item)
    return updates, ""


def _build_edge_deletes(numbered, ctx):
    deletes = []
    for pos, op in numbered:
        item, why = delete_edge(op, ctx)
        if item is None:
            return None, f"第 {pos} 条 delete_edge：{why}"
        if item["id"] in ctx["deleted_edges"]:
            return None, f"第 {pos} 条 delete_edge：连线 {item['id']} 重复删除"
        ctx["deleted_edges"].add(item["id"])
        deletes.append(item)
    return deletes, ""


def _build_edge_edits(numbered_updates, numbered_deletes, ctx):
    updates, why = _build_edge_updates(numbered_updates, ctx)
    if updates is None:
        return None, None, why
    deletes, why = _build_edge_deletes(numbered_deletes, ctx)
    if deletes is None:
        return None, None, why
    clash = [u["id"] for u in updates if u["id"] in ctx["deleted_edges"]]
    if clash:
        return None, None, f"同一条连线不能同时修改又删除（{clash[0]}），请只留一种操作"
    return updates, deletes, ""


def _groups(args, board, allowed):
    why = _guard(board, allowed)
    if why:
        return None, why
    ops = args.get("ops") if isinstance(args, dict) else None
    if not isinstance(ops, list) or not ops:
        return None, "ops 不能为空：至少要有一条操作"
    groups, why = classify(ops)
    if why:
        return None, why
    why = limit_error(groups)
    return (None, why) if why else (groups, "")


def _collect_parts(groups: dict, ctx: dict):
    cards, why = _build_cards(groups["add_card"], ctx)
    if cards is None:
        return None, why
    updates, deletes, why = _build_card_edits(groups["update_card"], groups["delete_card"], ctx)
    if updates is None:
        return None, why
    edges, why = _build_edges(groups["add_edge"], ctx)
    if edges is None:
        return None, why
    edge_updates, edge_deletes, why = _build_edge_edits(
        groups["update_edge"], groups["delete_edge"], ctx)
    if edge_updates is None:
        return None, why
    return {"cards": cards, "edges": edges, "updates": updates, "deletes": deletes,
            "edge_updates": edge_updates, "edge_deletes": edge_deletes}, ""


def _parts(args, board, nodes, entries, allowed):
    groups, why = _groups(args, board, allowed)
    if why:
        return None, why
    return _collect_parts(groups, _context(board, nodes, entries, allowed))


def build_proposal(args, board, nodes: list, entries: list, allowed) -> dict:
    """board_propose 工具的全部校验与整形。成功返回提案（带 counts / state），失败返回 error。

    board 是前端随对话带来的 sanitize 后快照；nodes / entries 是当前库的节点与附件记录；
    allowed 是园丁当前工作范围（None = 全库）。
    """
    parts, why = _parts(args, board, nodes, entries, allowed)
    if why:
        return _fail(why)
    layout, title = _meta(args)
    counts = {
        "cards": len(parts["cards"]), "edges": len(parts["edges"]),
        "updated_cards": len(parts["updates"]), "deleted_cards": len(parts["deletes"]),
        "updated_edges": len(parts["edge_updates"]), "deleted_edges": len(parts["edge_deletes"]),
    }
    return {
        "id": "bp-" + uuid.uuid4().hex[:10],
        "attId": str(board.get("attId") or ""),
        "title": title,
        "layout": layout,
        "cards": parts["cards"],
        "edges": parts["edges"],
        "updates": parts["updates"],
        "deletes": parts["deletes"],
        "edge_updates": parts["edge_updates"],
        "edge_deletes": parts["edge_deletes"],
        "counts": counts,
        "state": ("已提交白板预览，等用户在前端看预览、点「应用到白板」后才生效——"
                  "此刻白板还没有任何变化，别说得像已经改好了；board_read 也看不到未确认的改动"),
    }