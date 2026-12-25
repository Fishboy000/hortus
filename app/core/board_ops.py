"""白板 AI 提案的逐条操作校验与整形（纯函数，无 IO）。

`board_edit.py` 负责声明、上下文和编排；这里收每条 op 的校验细节：
add_card / add_edge / update_card / delete_card / update_edge / delete_edge。
约定与工具说明、前端 wb-ai / wb-ghost 对齐：新卡 key 只在本轮有效；
已有卡 / 连线只认 board_read 里的真实 id；颜色只收 #RRGGBB 或空字符串清空。
"""
from __future__ import annotations

import math
import re

from app.core.attachment import base_name, in_scope, normalize_rel

MAX_CARDS = 80
MAX_EDGES = 200
MAX_CARD_EDITS = 80
MAX_EDGE_EDITS = 200
MAX_TEXT = 2000
MAX_LABEL = 120
MAX_TITLE = 60
KEY_MAX = 32
COORD_LIMIT = 100000
MIN_W = 160
MIN_H = 64
MAX_SIZE = 4000
LAYOUTS = ("right", "down")
DIRS = ("forward", "both", "none")
CARD_TYPES = ("text", "note", "attachment")
KINDS = ("add_card", "add_edge", "update_card", "delete_card", "update_edge", "delete_edge")
KEY_RE = re.compile(r"^[A-Za-z0-9_\-\u4e00-\u9fff]{1,32}$")
COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")


def is_num(value) -> bool:
    return (isinstance(value, (int, float)) and not isinstance(value, bool)
            and math.isfinite(value))


def center_ref(op: dict) -> dict | None:
    """add_card 的参考中心：缺 / 不是有限数 / 离原点夸张远 → 当没给。"""
    raw = op.get("center")
    if not isinstance(raw, dict):
        return None
    x, y = raw.get("x"), raw.get("y")
    if not (is_num(x) and is_num(y)):
        return None
    if abs(float(x)) > COORD_LIMIT or abs(float(y)) > COORD_LIMIT:
        return None
    return {"x": round(float(x), 1), "y": round(float(y), 1)}


def parse_color(op: dict) -> tuple[str | None, str]:
    """返回 (颜色或 None=没写, 错误)；显式空串表示恢复默认色。"""
    if "color" not in op:
        return None, ""
    raw = op.get("color")
    if raw is None:
        return "", ""
    if not isinstance(raw, str):
        return None, "颜色只支持 #RRGGBB（如 #7f77dd）或空字符串"
    value = raw.strip()
    if value == "":
        return "", ""
    if not COLOR_RE.match(value):
        return None, f"颜色 {value!r} 不合法：只支持 #RRGGBB（如 #7f77dd）或空字符串"
    return value, ""


def _fill_text(op: dict, card: dict, _ctx: dict) -> str:
    text = op.get("text")
    if not isinstance(text, str) or not text.strip():
        return "text 卡的 text 不能为空"
    if len(text) > MAX_TEXT:
        return f"文本卡正文 {len(text)} 字，超过上限 {MAX_TEXT} 字，请拆成多张卡"
    card["text"] = text.strip()
    return ""


def _fill_note(op: dict, card: dict, ctx: dict) -> str:
    nid = op.get("node_id")
    if not isinstance(nid, int) or isinstance(nid, bool):
        return "笔记引用卡必须给整数 node_id（先用 find_nodes / search_notes 查）"
    node = ctx["index"].get(nid)
    if node is None:
        return f"找不到节点 id {nid}；先用 find_nodes / search_notes 查到真实 id"
    if ctx["allowed"] is not None and nid not in ctx["allowed"]:
        return f"节点「{node.name}」(id {nid}) 在当前工作范围之外，不能引用"
    card.update({"node_id": nid, "name": node.name, "ref": ctx["note_paths"][nid]})
    return ""


def _fill_attachment(op: dict, card: dict, ctx: dict) -> str:
    aid = str(op.get("att_id") or "").strip()
    if not aid:
        return "附件引用卡必须给 att_id（att_ 开头，先用 list_attachments 查）"
    entry = ctx["att"].get(aid)
    if entry is None:
        return f"找不到附件 id {aid}；先用 list_attachments 查（不能引用这块白板自己）"
    if not in_scope(entry, ctx["allowed"], ctx["refs"]):
        return f"附件 {aid} 在当前工作范围之外，不能引用"
    ref = normalize_rel(entry.get("relative_path") or "")
    if not ref:
        return f"附件 {aid} 的路径缺失，无法引用"
    card.update({"att_id": aid, "name": entry.get("original_name") or base_name(ref),
                 "ref": ref})
    return ""


_FILLERS = {"text": _fill_text, "note": _fill_note, "attachment": _fill_attachment}


def add_card(op: dict, key: str, ctx: dict) -> tuple[dict | None, str]:
    ctype = str(op.get("type") or "text").strip()
    if ctype not in CARD_TYPES:
        return None, f"卡片类型 {ctype!r} 不支持（只能是 text / note / attachment）"
    card = {"key": key, "type": ctype}
    why = _FILLERS[ctype](op, card, ctx)
    if why:
        return None, why
    color, why = parse_color(op)
    if why:
        return None, why
    if color is not None:
        card["color"] = color
    center = center_ref(op)
    if center is not None:
        card["center"] = center
    return card, ""


def card_key(pos: int, op: dict, count: int, ctx: dict) -> tuple[str | None, str]:
    raw_key = op.get("key")
    key = f"c{count + 1}" if raw_key is None or str(raw_key).strip() == "" else str(raw_key).strip()
    if not KEY_RE.match(key):
        return None, f"第 {pos} 条 add_card 的 key {key!r} 不合法（1-32 位字母数字下划线中文）"
    if key in ctx["existing"]:
        return None, f"第 {pos} 条 add_card 的 key {key!r} 与白板上已有的卡 id 重名，换一个"
    if key in ctx["keys"]:
        return None, f"第 {pos} 条 add_card 的 key {key!r} 重复了"
    return key, ""


def edge_ref(name: str, value, ctx: dict) -> tuple[str | None, str]:
    if not isinstance(value, str) or not value.strip():
        return None, f"{name} 必须是非空字符串（已有卡 id 或本轮新卡 key）"
    ref = value.strip()
    if ref in ctx["deleted_cards"]:
        return None, f"{name}={ref!r} 的卡片在同一批里被删除了，不能连它"
    if ref not in ctx["keys"] and ref not in ctx["existing"]:
        return None, (f"{name}={ref!r} 既不是本轮新卡 key，也不是当前白板上的卡 id"
                      "（已有卡 id 先用 board_read 的 outline 取）")
    return ref, ""


def edge_label(op: dict) -> tuple[str, str]:
    label = op.get("label")
    if label is None:
        return "", ""
    if not isinstance(label, str):
        return "", "连线文字 label 必须是字符串"
    label = label.strip()
    if len(label) > MAX_LABEL:
        return "", f"连线文字 {len(label)} 字，超过上限 {MAX_LABEL} 字"
    return label, ""


def add_edge(op: dict, ctx: dict) -> tuple[dict | None, str]:
    frm, why = edge_ref("from", op.get("from"), ctx)
    if why:
        return None, why
    to, why = edge_ref("to", op.get("to"), ctx)
    if why:
        return None, why
    if frm == to:
        return None, f"连线不能自己连自己（{frm}）"
    direction = str(op.get("dir") or "forward").strip()
    if direction not in DIRS:
        return None, f"连线方向 {direction!r} 不支持（只能是 forward / both / none）"
    label, why = edge_label(op)
    if why:
        return None, why
    color, why = parse_color(op)
    if why:
        return None, why
    out = {"from": frm, "to": to, "dir": direction, "label": label}
    if color is not None:
        out["color"] = color
    return out, ""


def _existing_card(op: dict, ctx: dict) -> tuple[dict | None, str]:
    cid = op.get("id")
    if not isinstance(cid, str) or not cid.strip():
        return None, "必须给卡片 id（board_read outline 里的真实 id）"
    card = ctx["cards"].get(cid.strip())
    if card is None:
        return None, f"找不到卡片 id {cid!r}；先用 board_read 的 outline 查真实 id"
    return card, ""


def _card_center(op: dict, _card: dict, out: dict) -> tuple[bool, str]:
    if "center" not in op:
        return False, ""
    center = center_ref(op)
    if center is None:
        return False, "update_card 的 center 必须是有限坐标 {x, y}"
    out["center"] = center
    return True, ""


def _card_sizes(op: dict, _card: dict, out: dict) -> tuple[bool, str]:
    changed = False
    for axis, low in (("w", MIN_W), ("h", MIN_H)):
        if axis not in op:
            continue
        val = op.get(axis)
        if not is_num(val) or not (low <= float(val) <= MAX_SIZE):
            return False, f"update_card 的 {axis} 必须在 {low}~{MAX_SIZE} 之间"
        out[axis] = round(float(val), 1)
        changed = True
    return changed, ""


def _card_text(op: dict, card: dict, out: dict) -> tuple[bool, str]:
    if "text" not in op:
        return False, ""
    text = op.get("text")
    if not isinstance(text, str):
        return False, "update_card 的 text 必须是字符串"
    if card.get("type") not in ("text", "group") or card.get("ref"):
        return False, "只有文本卡 / 分组能改文字；引用卡的文字跟着文件走，不能改"
    if len(text) > MAX_TEXT:
        return False, f"文本卡正文 {len(text)} 字，超过上限 {MAX_TEXT} 字"
    out["text"] = text.strip()
    return True, ""


def _color_field(op: dict, _card_or_edge, out: dict) -> tuple[bool, str]:
    if "color" not in op:
        return False, ""
    color, why = parse_color(op)
    if why:
        return False, why
    out["color"] = color
    return True, ""


def update_card(op: dict, ctx: dict) -> tuple[dict | None, str]:
    card, why = _existing_card(op, ctx)
    if why:
        return None, why
    out = {"id": card["id"], "label": card.get("label") or "卡片"}
    changed = False
    for setter in (_card_center, _card_sizes, _card_text, _color_field):
        ok, why = setter(op, card, out)
        if why:
            return None, why
        changed = changed or ok
    if not changed:
        return None, "update_card 至少要给 center / w / h / text / color 中的一项"
    return out, ""


def delete_card(op: dict, ctx: dict) -> tuple[dict | None, str]:
    card, why = _existing_card(op, ctx)
    if why:
        return None, why
    return {"id": card["id"], "label": card.get("label") or "卡片"}, ""


def _existing_edge(op: dict, ctx: dict) -> tuple[dict | None, str]:
    eid = op.get("id")
    if not isinstance(eid, str) or not eid.strip():
        return None, "必须给连线 id（board_read 的 links / outline 里的真实 id）"
    edge = ctx["edges"].get(eid.strip())
    if edge is None:
        return None, f"找不到连线 id {eid!r}；先用 board_read 的 links / outline 查真实 id"
    return edge, ""


def _edge_end(op, name, current, ctx):
    if name not in op:
        return current, False, ""
    ref, why = edge_ref(name, op.get(name), ctx)
    if why:
        return None, False, why
    return ref, True, ""


def _edge_ends(op: dict, edge: dict, out: dict, ctx: dict) -> tuple[bool, str]:
    frm, f_ok, why = _edge_end(op, "from", edge["f"], ctx)
    if why:
        return False, why
    to, t_ok, why = _edge_end(op, "to", edge["t"], ctx)
    if why:
        return False, why
    if (f_ok or t_ok) and frm == to:
        return False, f"连线不能自己连自己（{frm}）"
    if f_ok:
        out["from"] = frm
    if t_ok:
        out["to"] = to
    return f_ok or t_ok, ""


def _edge_dir(op: dict, _edge, out: dict) -> tuple[bool, str]:
    if "dir" not in op:
        return False, ""
    direction = str(op.get("dir") or "").strip()
    if direction not in DIRS:
        return False, f"连线方向 {direction!r} 不支持（只能是 forward / both / none）"
    out["dir"] = direction
    return True, ""


def _edge_label_field(op: dict, _edge, out: dict) -> tuple[bool, str]:
    if "label" not in op:
        return False, ""
    label, why = edge_label(op)
    if why:
        return False, why
    out["label"] = label
    return True, ""


def update_edge(op: dict, ctx: dict) -> tuple[dict | None, str]:
    edge, why = _existing_edge(op, ctx)
    if why:
        return None, why
    out = {"id": edge["id"], "name": edge.get("label") or "连线"}
    changed = False
    for setter in (lambda o, _e, out_: _edge_ends(o, edge, out_, ctx), _edge_dir,
                   _edge_label_field, _color_field):
        ok, why = setter(op, edge, out)
        if why:
            return None, why
        changed = changed or ok
    if not changed:
        return None, "update_edge 至少要给 from / to / dir / label / color 中的一项"
    return out, ""


def delete_edge(op: dict, ctx: dict) -> tuple[dict | None, str]:
    edge, why = _existing_edge(op, ctx)
    if why:
        return None, why
    return {"id": edge["id"], "name": edge.get("label") or "连线"}, ""


def classify(ops: list) -> tuple[dict | None, str]:
    groups = {k: [] for k in KINDS}
    for pos, op in enumerate(ops, start=1):
        if not isinstance(op, dict):
            return None, f"第 {pos} 条不是对象"
        kind = op.get("kind")
        if kind not in groups:
            return None, (f"第 {pos} 条操作 {kind!r} 不支持：只支持 "
                          + " / ".join(KINDS))
        groups[kind].append((pos, op))
    return groups, ""


def limit_error(groups: dict) -> str:
    n, m = len(groups["add_card"]), len(groups["add_edge"])
    if n > MAX_CARDS or m > MAX_EDGES:
        return (f"本批 {n} 张新卡 / {m} 条新连线，超过单批上限 "
                f"{MAX_CARDS} 张卡 / {MAX_EDGES} 条连线；请分多轮提交（先画主干，再补细节）")
    cu = len(groups["update_card"]) + len(groups["delete_card"])
    if cu > MAX_CARD_EDITS:
        return f"本批修改 / 删除卡片 {cu} 张，超过单批上限 {MAX_CARD_EDITS} 张；请分多轮提交"
    ce = len(groups["update_edge"]) + len(groups["delete_edge"])
    if ce > MAX_EDGE_EDITS:
        return f"本批修改 / 删除连线 {ce} 条，超过单批上限 {MAX_EDGE_EDITS} 条；请分多轮提交"
    return ""