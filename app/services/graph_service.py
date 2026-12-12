"""知识图谱数据装配：把全库节点按「父子 + [[引用]] + referenced_node_ids」编成一张图。

口径复用 core，避免在别处漂出第二套判定：认 [[..]] 走 app/core/linktext.py::scan_links
（它已排除代码块里的伪链接）；未命中且疑似代码/模板的目标走 looks_like_code，不计为断链。

为什么没有 `from app.services.reference_service import _resolve_link`：map_check 的分层红线
里 services→services 是 FAIL（R3：service 不许互引），而本单铁规矩第 2 条要求 map_check
只许变绿。改用 core 的同一组原语得出等价结果，行为差异只有一处且是刻意的：**库里真存在
同名节点时按命中处理**（见 _collect_links）—— _resolve_link 会把含 () 之类字符的目标一律
判成 code，而真实数据里确实有名字里带括号和标点的笔记，那是一条真链接。
只读：build() 不写任何文件。"""

from __future__ import annotations

import logging
from collections import Counter
from dataclasses import dataclass
from datetime import datetime

from app.config import data_path
from app.core import canvas_ref
from app.core.linktext import looks_like_code, scan_links
from app.core.models import TYPE_NOTE, Node
from app.core.tree import build_children_map, build_index
from app.data.repository import ContentRepo, NodeRepo

logger = logging.getLogger(__name__)

GHOST_PREFIX = "d:"          # 幽灵节点 id 前缀：避免和真节点的整数 id 撞车
BOARD_PREFIX = "c:"          # 白板节点 id 前缀：同一个理由，且只看前缀就知道前端该拿它当附件
_BASE_SIZE = 6
_SIZE_GAIN = 12
_BOARD_SIZE = 4.5            # 白板是「附件」不是「内容」：比断链幽灵大一圈，比笔记明显小


@dataclass
class _Build:
    """一次装配的共享上下文：收在一处是为了让步骤函数不越过 5 个参数的红线。"""
    nodes: list[Node]
    texts: dict[int, str]
    index: dict[str, list[Node]]
    by_id: dict[int, Node]
    groups: dict
    depth: dict[int, int]


def _new_build(nodes: list[Node], texts: dict[int, str]) -> _Build:
    index: dict[str, list[Node]] = {}
    for node in nodes:
        index.setdefault(node.name, []).append(node)
    groups = build_children_map(nodes)
    return _Build(nodes, texts, index, build_index(nodes), groups, _depths(nodes, groups))


def _depths(nodes: list[Node], groups: dict) -> dict[int, int]:
    """根为 0，逐层 +1。已算过的不再展开，脏数据里的环不会把这里烧穿。"""
    depth: dict[int, int] = {}
    stack = [(root.id, 0) for root in groups.get(None, ())]
    depth.update(dict(stack))
    while stack:
        node_id, level = stack.pop()
        kids = [(k.id, level + 1) for k in groups.get(node_id, ()) if k.id not in depth]
        depth.update(dict(kids))
        stack.extend(kids)
    return {node.id: depth.get(node.id, 0) for node in nodes}


def _visible_ids(ctx: _Build, include_folders: bool, starred_only: bool) -> set:
    """结果集的节点 id：星标优先过滤，不看文件夹时只剩 note。"""
    skip_folders = not include_folders
    return {n.id for n in ctx.nodes if not (starred_only and not n.is_starred)
            and not (skip_folders and n.type != TYPE_NOTE)}


def _parent_edges(ctx: _Build, include_folders: bool) -> set:
    """父子边 parent → child；不看文件夹时只留两端都是 note 的，自引用一律丢。"""
    note_ids = {n.id for n in ctx.nodes if n.type == TYPE_NOTE}
    cands = [(n.parent_id, n.id) for n in ctx.nodes if n.parent_id and n.parent_id != n.id]
    keep = [p for p in cands
            if include_folders or (p[0] in note_ids and p[1] in note_ids)]
    return set(keep)


def _reference_edges(ctx: _Build) -> tuple[set, dict]:
    """[[名字]] → reference 边；顺带给出断链 {目标名: [源节点 id]}。"""
    acc: dict = {"edges": set(), "broken": {}}
    for nid, targets in scan_links(ctx.nodes, ctx.texts).items():
        _collect_links(ctx, nid, targets, acc)
    return acc["edges"], acc["broken"]


def _collect_links(ctx: _Build, nid: int, targets: list, acc: dict) -> None:
    """一个节点的若干链接目标：命中名字 → 边；没命中又不像代码 → 断链。"""
    for target in targets:
        hits = ctx.index.get(target, [])
        acc["edges"].update((nid, hit.id) for hit in hits if hit.id != nid)
        if not hits and not looks_like_code(target):
            acc["broken"].setdefault(target, []).append(nid)


def _ref_id_edges(ctx: _Build) -> set:
    """referenced_node_ids → reference 边；目标已不在库里的丢掉，否则 d3 找不到它会抛错。"""
    out: set = set()
    for node in ctx.nodes:
        out.update((node.id, rid) for rid in (node.referenced_node_ids or [])
                   if rid != node.id and rid in ctx.by_id)
    return out


def _node_dict(ctx: _Build, node: Node, inbound: Counter) -> dict:
    """⛔ 不带 content：正文动辄 200KB+，图谱用不到，详情按需走 nodes_get。
    kids / has_content 是给前端分层的轻字段：图里「有正文的 folder」其实是内容节点，
    只有空壳 folder 才是结构骨架；没有这两个标记，前端只能靠 type 一刀切。"""
    kids = len(ctx.groups.get(node.id, ()))
    body = ctx.texts.get(node.id, "")
    return {
        "id": node.id, "name": node.name, "type": node.type,
        "size": _BASE_SIZE + min(_SIZE_GAIN, inbound.get(node.id, 0) + kids),
        "level": 1 if node.parent_id is None else 2,
        "depth": ctx.depth.get(node.id, 0),
        "kids": kids,
        "has_content": bool(body.strip()) or node.is_encrypted,
        "tags": list(node.tags), "attachments": len(node.attachment_ids or []),
        "is_starred": node.is_starred, "is_encrypted": node.is_encrypted,
        "created_at": node.created_at, "updated_at": node.updated_at,
    }


def _ghost_parts(broken: dict, ids: set) -> tuple[list, list]:
    """断链目标 → 幽灵节点 + dangling 边（每个「源 → 目标」一条）。"""
    nodes: list = []
    links: list = []
    for name, sources in broken.items():
        gid = GHOST_PREFIX + name
        nodes.append({"id": gid, "name": name, "type": "dangling", "size": 4, "level": 2,
                      "depth": 0, "kids": 0, "has_content": False,
                      "tags": [], "attachments": 0, "is_starred": False,
                      "is_encrypted": False, "created_at": "", "updated_at": ""})
        links += [{"source": s, "target": gid, "type": "dangling"} for s in sources
                  if s in ids]
    return nodes, links


def _link_dicts(parent: set, reference: set, ids: set) -> list[dict]:
    """落成 {source, target, type}；两端都得在结果集里。排序保证多次调用输出稳定。"""
    pairs = sorted([(p, "parent") for p in parent] + [(r, "reference") for r in reference])
    keep = [pair for pair in pairs if pair[0][0] in ids and pair[0][1] in ids]
    return [{"source": s, "target": t, "type": kind} for (s, t), kind in keep]


def _board_parts(ctx: _Build, entries: list, ids: set) -> tuple[list, list]:
    """白板（`.canvas` 附件）落成「附件节点」+ canvas 边：归属节点 → 白板。

    数据模型不动：白板仍是 garden.json 里挂在节点下的附件记录，这里只是**给它在图上
    一个位置**。一条板只属于一个节点，所以边上只连归属那条，不连画布里的引用——
    那些引用是笔记之间的横线，画出来会把白板变成枢纽。
    归属不在结果集（星标过滤、不看文件夹）就不出板：开关的语义仍然是整套的。
    """
    nodes: list = []
    links: list = []
    for entry in entries:
        node = _board_node(ctx, entry, ids)
        if node is None:
            continue
        nodes.append(node)
        links.append({"source": node["owner"], "target": node["id"], "type": "canvas"})
    return nodes, links


def _board_node(ctx: _Build, entry: dict, ids: set) -> dict | None:
    """一条附件记录能不能当板画；不能就给 None（宁缺勿假）。"""
    if not canvas_ref.is_canvas(entry):
        return None
    owner = entry.get("node_id")
    att_id = str(entry.get("id") or "")
    if owner not in ids or owner not in ctx.by_id or not att_id:
        return None                 # 归属不可见 / 已不在库 / 记录没 id：认不回来就别出
    name = canvas_ref.plain_name(entry.get("original_name") or "")
    return {"id": BOARD_PREFIX + att_id, "name": name or "白板", "type": "board",
            "size": _BOARD_SIZE, "level": 2,
            "depth": ctx.depth.get(owner, 0) + 1,
            "kids": 0, "has_content": False,
            "tags": [], "attachments": 0, "is_starred": False,
            "is_encrypted": False, "created_at": "", "updated_at": "",
            "att_id": att_id, "owner": owner,
            "owner_name": ctx.by_id[owner].name}


def _stats(nodes: list, links: list, n_ghost: int, n_board: int) -> dict:
    """nodes 只数真节点，幽灵与白板各自单列。"""
    kinds = Counter(item["type"] for item in links)
    return {"nodes": len(nodes) - n_ghost - n_board, "links": len(links),
            "parent": kinds["parent"], "reference": kinds["reference"],
            "dangling": n_ghost, "canvas": kinds["canvas"],
            "generated_at": datetime.now().isoformat(timespec="seconds")}


def _mtimes() -> tuple:
    """数据文件与正文索引的 mtime：任一被写盘就让缓存失效。"""
    stamps = []
    for key in ("garden_json", "contents_json", "contents_index_json"):
        try:
            stamps.append(data_path(key).stat().st_mtime)
        except OSError:
            stamps.append(0.0)
    return tuple(stamps)


class GraphService:
    """全库关系图装配。只读；进程内按数据文件 mtime + 三个开关缓存。"""

    def __init__(self, node_repo: NodeRepo, content_repo: ContentRepo):
        self.nodes = node_repo
        self.contents = content_repo
        self._cache: dict | None = None
        self._stamp: tuple | None = None

    def build(self, *, include_folders: bool = True,
              include_dangling: bool = False, starred_only: bool = False) -> dict:
        stamp = (*_mtimes(), include_folders, include_dangling, starred_only)
        if self._cache is not None and self._stamp == stamp:
            return self._cache
        data = self._assemble(include_folders, include_dangling, starred_only)
        self._stamp = stamp
        self._cache = data
        stats = data["stats"]
        logger.info("图谱数据：节点 %d，边 %d（parent %d / reference %d / dangling %d / canvas %d）",
                    *(stats[k] for k in ("nodes", "links", "parent", "reference",
                                         "dangling", "canvas")))
        return data

    def _assemble(self, incl_folders: bool, incl_dangling: bool, starred: bool) -> dict:
        ctx = _new_build(self.nodes.all(), self.contents.all_texts())
        refs, broken = _reference_edges(ctx)
        # 同一对节点可能既是父子又被正文 [[引用]]：重合的按边去重、父子优先——
        # 独立复算脚本也是把三条来源并成一个 (source, target) 集合，两条都留会对不上口径
        parent = _parent_edges(ctx, incl_folders)
        reference = (refs | _ref_id_edges(ctx)) - parent
        ids = _visible_ids(ctx, incl_folders, starred)
        inbound = Counter(target for _, target in reference)
        nodes = [_node_dict(ctx, node, inbound) for node in ctx.nodes if node.id in ids]
        links = _link_dicts(parent, reference, ids)
        ghosts, ghost_links = _ghost_parts(broken, ids) if incl_dangling else ([], [])
        boards, board_links = _board_parts(ctx, self.nodes.raw.get("attachments") or [], ids)
        nodes += ghosts + boards
        links += ghost_links + board_links
        return {"nodes": nodes, "links": links,
                "stats": _stats(nodes, links, len(ghosts), len(boards))}
