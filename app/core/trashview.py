"""回收站条目的信息提取。纯函数，无 IO，不碰仓储。

`trash` 里混着两种结构，字段还各不相同：嵌套（v2 写的，`items:[{node, content}]`）
与扁平（旧数据遗留，正文内联在 `content`）。两种都存着正文和完整元信息，但早先
列表只吐了名称与时间，用户反馈「只知道一个节点名，看不见里面是什么」。这一层把
两种结构统一成同一个视图模型：类型 / 正文摘要 / 子项名 / 原位置路径 / 时间 / 标签。

**条目身份用列表下标**：扁平结构里 id 会重复（实测旧数据 510 出现两次），按 id 找
必定命中错的那条。
"""

from __future__ import annotations

from typing import NamedTuple

from app.core.tree import build_path

SNIPPET_LEN = 200
CHILD_MAX = 8
PATH_MAX = 3
DETAIL_MAX = 20000

STATE_ROOT = "root"        # 原来就在根目录
STATE_OK = "ok"            # 原位置的父节点还活着
STATE_GONE = "gone"        # 原位置的父节点已被彻底删掉
STATE_TRASHED = "trashed"  # 父节点也在这批删除里，还在回收站躺着


class Ctx(NamedTuple):
    live: dict          # 现存节点 id → Node，用来还原原位置路径
    in_trash: dict      # 回收站条目 id → 名称，用来认领扁平结构的子项
    snippet_len: int = SNIPPET_LEN
    path_max: int = PATH_MAX
    detail_max: int = DETAIL_MAX


def is_tree(entry: dict) -> bool:
    return "root_id" in entry and "items" in entry


def plain_text(node: dict, text: str) -> str:
    """加密条目的 content 是 Fernet 密文，不能当正文展示，也不能暴露长度。"""
    return "" if node.get("is_encrypted") else text


def entry_name(entry: dict) -> str:
    if is_tree(entry):
        return str(entry.get("root_name") or "（未命名）")
    return str(entry.get("name") or "（未命名）")


def as_int(value) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError, OverflowError):
        return None


def tree_items(entry: dict) -> list[tuple[dict, str]]:
    """嵌套结构的 [(节点字典, 正文)]；脏条目跳过不崩。"""
    out: list[tuple[dict, str]] = []
    for item in entry.get("items") or []:
        if not isinstance(item, dict):
            continue
        node = item.get("node")
        if isinstance(node, dict):
            out.append((node, str(item.get("content") or "")))
    return out


def root_of(entry: dict) -> tuple[dict, str]:
    """条目的根节点字典 + 它的正文。嵌套结构找不到 root_id 就退用第一条。"""
    if not is_tree(entry):
        return entry, str(entry.get("content") or "")
    pairs = tree_items(entry)
    root_id = as_int(entry.get("root_id"))
    for node, text in pairs:
        if as_int(node.get("id")) == root_id:
            return node, text
    return pairs[0] if pairs else ({}, "")


def children_of(entry: dict, ctx: Ctx) -> list[dict]:
    """连带删除的子项，带类型与字数——让「含 N 项」可以核对。"""
    if is_tree(entry):
        return _tree_children(entry)
    return _flat_children(entry, ctx)


def _tree_children(entry: dict) -> list[dict]:
    root_id = as_int(entry.get("root_id"))
    out: list[dict] = []
    for node, text in tree_items(entry):
        if as_int(node.get("id")) == root_id:
            continue
        out.append({"name": str(node.get("name") or "（未命名）"),
                    "type": str(node.get("type") or "folder"),
                    "content_len": len(plain_text(node, text))})
    return out


def _flat_children(entry: dict, ctx: Ctx) -> list[dict]:
    """扁平结构只记了 child_ids；子项若已被单独彻底删，名字就查不到了。"""
    out: list[dict] = []
    for cid in _child_ids(entry):
        key = as_int(cid)
        name = ctx.in_trash.get(key) if key is not None else None
        out.append({"name": name or "（已彻底删除）", "type": "", "content_len": 0})
    return out


def _child_ids(entry: dict) -> list:
    """child_ids 必须是数组；导入/手改的字符串不能被逐字符当成子项。"""
    raw = entry.get("child_ids")
    return raw if isinstance(raw, (list, tuple)) else []


def entry_count(entry: dict, children: list[dict]) -> int:
    """连带删除的总条数（含自己）。

    扁平结构的 child_ids 是**删除时**的关系，子项后来可能被单独彻底删掉、名字查不到，
    但它确实曾被一起删——所以数量按 child_ids 长度算，名字查到几个显示几个。
    """
    if is_tree(entry):
        total = as_int(entry.get("count"))
        # count 是显示用的缓存，坏值 / 负数不能让整个回收站列表崩掉；
        # 缺省按「自己 + 已摊平的孩子」算。
        return total if total is not None and total >= 1 else 1 + len(children)
    return 1 + len(_child_ids(entry))


def fold_path(chain: list[str], limit: int) -> str:
    """超过 limit 层就折成「… / 最后几层」，一行放不下完整路径。"""
    if len(chain) <= limit or limit < 2:
        return " / ".join(chain)
    return "… / " + " / ".join(chain[-(limit - 1):])


def path_state(entry: dict, ctx: Ctx) -> tuple[str, str, str]:
    """(显示用路径, 完整路径, 状态)。显示用会折叠，完整路径给 hover。"""
    pid = as_int(entry.get("parent_id") if is_tree(entry)
                 else entry.get("original_parent_id", entry.get("parent_id")))
    if pid is None:
        return "根目录", "根目录", STATE_ROOT
    if pid in ctx.live:
        chain = [item["name"] for item in build_path(ctx.live, pid)]
        return fold_path(chain, ctx.path_max), " / ".join(chain), STATE_OK
    if pid in ctx.in_trash:
        label = f"「{ctx.in_trash[pid]}」（同批删除）"
        return label, label, STATE_TRASHED
    return "原位置已删除", "原位置已删除", STATE_GONE


def snippet(text: str, limit: int) -> str:
    """压掉换行与多余空白，取前 limit 字——列表里显示两行就够。"""
    flat = " ".join(text.split())
    return flat[:limit] + ("…" if len(flat) > limit else "")


def broken_brief(pos: int) -> dict:
    """结构坏掉的条目：照样占一个下标，让用户能把它删掉。"""
    return {
        "index": pos, "name": "（损坏的条目）", "type": "", "count": 0,
        "snippet": "", "content_len": 0, "child_names": [], "tags": [],
        "where": "无法识别", "where_full": "无法识别", "where_state": STATE_GONE,
        "deleted_at": "", "created_at": "", "starred": False, "is_encrypted": False,
        "broken": True,
    }


def brief(entry, pos: int, ctx: Ctx) -> dict:
    """列表项。不带全文，只带摘要——全文走 detail 按需取。"""
    if not isinstance(entry, dict):
        return broken_brief(pos)
    node, text = root_of(entry)
    text = plain_text(node, text)
    children = children_of(entry, ctx)
    where, where_full, state = path_state(entry, ctx)
    tags = node.get("tags") if isinstance(node.get("tags"), list) else []
    return {
        "index": pos,
        "name": entry_name(entry),
        "type": str(node.get("type") or "folder"),
        "count": entry_count(entry, children),
        "snippet": snippet(text, ctx.snippet_len),
        "content_len": len(text),
        "child_names": [c["name"] for c in children[:CHILD_MAX]],
        "where": where,
        "where_full": where_full,
        "where_state": state,
        "deleted_at": str(entry.get("deleted_at") or ""),
        "created_at": str(node.get("created_at") or ""),
        "tags": [str(t) for t in tags if str(t).strip()],
        "starred": bool(node.get("is_starred")),
        "is_encrypted": bool(node.get("is_encrypted")),
        "broken": False,
    }


def detail(entry, pos: int, ctx: Ctx) -> dict:
    """详情。正文超长时截断并标明——实测最长一篇 22 万字，全返会把界面拖死。"""
    if not isinstance(entry, dict):
        return {**broken_brief(pos), "content": "", "full_len": 0,
                "truncated": False, "children": [], "updated_at": ""}
    base = brief(entry, pos, ctx)
    node, text = root_of(entry)
    text = plain_text(node, text)
    over = len(text) > ctx.detail_max
    return {
        **base,
        "content": text[:ctx.detail_max] if over else text,
        "full_len": len(text),
        "truncated": over,
        "children": children_of(entry, ctx),
        "updated_at": str(node.get("updated_at") or ""),
    }
