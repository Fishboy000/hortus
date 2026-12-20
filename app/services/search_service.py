"""全文 / 按名 / 按路径搜索。只读，不改数据。

默认口径：空白分词、全部词命中（AND）、名称精度优先；严格命中为零时才
依次退化到「近似名称」与「拼音首字母」——正常搜索不会被模糊结果稀释。
含 `/` 的词仍走路径模式：匹配节点完整路径 + 附件相对路径，命中都定位到节点。
命中规则本身在 `app/core/search_text.py`，这里只管遍历数据与拼 DTO。
"""

from __future__ import annotations

import logging
from typing import NamedTuple

from app.core import search_text as st
from app.core import search_corpus as sc
from app.core.attachment import normalize_rel
from app.core.tree import build_index, path_text
from app.data.repository import ContentRepo, NodeRepo
from app.errors import invalid_arg
from app.events import subscribe

logger = logging.getLogger(__name__)
DEFAULT_LIMIT = 50
PATH_SEP = "/"
make_snippet = sc.make_snippet                  # 兼容既有 import 来源


class _Plan(NamedTuple):
    """一次查询的定型：原文、词表、整串（小写）、大小写开关、片段长度。"""
    raw: str
    terms: tuple[str, ...]
    key: str
    case_sensitive: bool
    snippet_len: int


class SearchService:
    def __init__(self, node_repo: NodeRepo, content_repo: ContentRepo,
                 attachments=None):
        self.nodes = node_repo
        self.contents = content_repo
        self.attachments = attachments
        self._wire_cache()

    def _wire_cache(self) -> None:
        """归一化与语料快照跟搜索服务绑定。

        缓存的是正文明文/归一化副本，不能只靠 LRU 自然淘汰：节点变更、换库、
        锁屏都要清。假数据（测试里的 FakeNodes）没有 store，直接跳过，
        不污染事件总线；真实 store 才启用预归一化语料。
        """
        store = getattr(self.nodes, "store", None)
        if store is None or getattr(store, "_search_cache_wired", False):
            return
        sc.ensure_lock(store)
        self._drop_cache()
        subscribe("node:updated", self._on_node_updated)
        for event in ("tree:reloaded", "encryption:changed"):
            subscribe(event, self._drop_cache)
        previous_reload = store.on_reload

        def reload() -> None:
            try:
                if previous_reload is not None:
                    previous_reload()
            finally:
                self._drop_cache()

        store.on_reload = reload
        store._search_cache_wired = True

    def _on_node_updated(self, payload: dict | None = None) -> None:
        """单节点变更只换语料中的一条；改名 / 删除等结构事件仍整库重建。"""
        st.clear_normalize_cache()
        store = getattr(self.nodes, "store", None)
        if store is None:
            return
        node_id = (payload or {}).get("id")
        try:
            node_id = int(node_id)
            node = next((n for n in self.nodes.all() if n.id == node_id), None)
            if node is None:
                raise LookupError(node_id)
            body = ("" if self.contents.is_encrypted(node_id)
                    else self.contents.get(node_id))
        except (TypeError, ValueError, LookupError):
            sc.drop(store)
            return
        sc.replace_entry(store, node_id, node, body)

    def _drop_cache(self, _payload: dict | None = None) -> None:
        st.clear_normalize_cache()
        sc.drop(getattr(self.nodes, "store", None))

    def prewarm(self) -> None:
        """后台建一次语料；失败只记日志，query 仍会按需重建。"""
        try:
            sc.entries(getattr(self.nodes, "store", None), self.nodes.all(),
                       self.contents.all_texts, False)
        except Exception:                # noqa: BLE001 - 预热不该影响可用性
            logger.warning("搜索语料预热失败（不影响使用）", exc_info=True)

    def query(self, keyword: str, limit: int = DEFAULT_LIMIT,
              snippet_len: int = 80, **flags) -> list[dict]:
        """分词 AND 检索；严格命中为零才降级到近似 / 拼音首字母。"""
        q = (keyword or "").strip()
        if not q:
            return []
        if not bool(flags.get("literal", True)):
            raise invalid_arg("暂不支持正则 / 非字面检索；请用 literal=true（按字面子串匹配）")
        case_sensitive = bool(flags.get("case_sensitive", False))
        plan = _Plan(q, st.terms_of(q, case_sensitive),
                     st.compact(st.normalize(q)), case_sensitive, snippet_len)
        if PATH_SEP in q:
            hits = self._path_hits(q, st.normalize(q, case_sensitive), case_sensitive)
        else:
            hits = self._text_hits(plan)
        hits.sort(key=_order)
        for hit in hits:
            hit.pop("_rank", None)                   # 细粒度只用于排序，不外泄
        return hits[:limit]

    def _text_hits(self, plan: _Plan) -> list[dict]:
        """三级降级：严格 → 近似名称 → 拼音首字母，上一级非空就停。"""
        by_node = self._boards_by_node()
        entries = sc.entries(
            getattr(self.nodes, "store", None), self.nodes.all(),
            self.contents.all_texts, plan.case_sensitive)
        if entries is not None:
            out = self._strict_prepared(entries, by_node, plan)
        else:
            out = self._strict_texts(self.contents.all_texts(), by_node, plan)
        for mode in ("fuzzy", "pinyin"):
            if out:
                break
            out = self._loose_hits(by_node, plan, mode)
        return out

    def _boards_by_node(self) -> dict[int, list[dict]]:
        by_node: dict[int, list[dict]] = {}
        for board in self._canvas_hits():
            by_node.setdefault(board["node_id"], []).append(board)
        return by_node

    def _strict_prepared(self, entries: tuple[sc.CorpusEntry, ...],
                         by_node: dict, plan: _Plan) -> list[dict]:
        out = []
        for entry in entries:
            out.extend(_entries_with_hit(
                (entry.node, entry.body, by_node.get(entry.node.id, [])),
                plan, sc.hit_prepared(entry, plan.terms, plan.snippet_len)))
        return out

    def _strict_texts(self, texts: dict, by_node: dict, plan: _Plan) -> list[dict]:
        out = []
        for node in self.nodes.all():
            ctx = (node, texts.get(node.id, ""), by_node.get(node.id, []))
            out.extend(self._entries(ctx, plan))
        return out

    @staticmethod
    def _entries(ctx: tuple, plan: _Plan) -> list[dict]:
        """一个节点出的条目：节点自己命中一条；节点没命中就每块板各出一条。

        节点已经命中时只额外收**板名命中**的板：板里的同款文字不重复刷，
        不然搜一个词、同一篇笔记下会冒两条几乎一样的行。
        """
        node, body, boards = ctx
        return _entries_with_hit(ctx, plan, _hit(node, body, plan))

    def _loose_hits(self, by_node: dict, plan: _Plan, mode: str) -> list[dict]:
        """近似 / 拼音兜底：只认名称（含白板名），不扫正文，避免大面积误报。"""
        key = st.compact(st.normalize(plan.raw))
        out = []
        for node in self.nodes.all():
            score = _loose(node.name, key, mode)
            if score is None:
                out.extend(self._loose_boards(
                    (node, by_node.get(node.id, []), key), plan, mode))
                continue
            out.append(_approx_hit(node, score, mode))
        return out

    @staticmethod
    def _loose_boards(ctx: tuple, plan: _Plan, mode: str) -> list[dict]:
        """兜底也认白板名：一块板一条，坏板不挡路。"""
        node, boards, key = ctx
        out = []
        for board in boards:
            score = _loose(board.get("name") or "", key, mode)
            if score is not None:
                out.append(_canvas_hit(node, board, plan, (score, True, "")))
        return out

    def _canvas_hits(self) -> list[dict]:
        """每块白板一条（`node_id` / `att_id` / `name` / `text`）。

        白板是附件，正文搜索原来扫不到；而且一块板归一篇笔记、一篇下面可能好几块板，
        按节点合并就分不清是哪块。数据源交给 `AttachmentService.canvas_boards()`
        （那边带 mtime 缓存），这里只做「有没有这个能力」的判断，不自己读文件。
        `getattr` 是因为有些调用方（测试 / 旧装配）注入的附件对象没有这个方法，
        没这个能力就当没有白板，不该为了一句搜索刷一条异常日志。
        """
        reader = getattr(self.attachments, "canvas_boards", None)
        if reader is None:
            return []
        try:
            return reader()
        except Exception:                            # noqa: BLE001 - 搜索不该因一块烂板整条失败
            logger.warning("读取白板文字失败", exc_info=True)
            return []

    def _path_hits(self, q: str, needle: str, case_sensitive: bool) -> list[dict]:
        """路径模式：节点完整路径 + 附件相对路径，命中都归到节点。

        同一节点可被多条附件命中，按 id 去重只留精度最高的一条——下拉里
        同一篇出现四遍没有意义，命中路径已经写在副标题上。
        """
        nodes = self.nodes.all()
        index = build_index(nodes)
        target = _path_hay(needle, case_sensitive)
        if not target:
            return []
        out = [h for h in (_node_path_hit(n, index, target, case_sensitive)
                           for n in nodes) if h]
        out.extend(self._attachment_path_hits(index, target, case_sensitive))
        best: dict[int, dict] = {}
        for hit in out:
            cur = best.get(hit["id"])
            if cur is None or hit["score"] > cur["score"]:
                best[hit["id"]] = hit
        return list(best.values())

    def _attachment_path_hits(self, index: dict, target: str,
                              case_sensitive: bool) -> list[dict]:
        """附件 rel 命中 → 定位到归属节点；无归属的附件不进结果。"""
        if self.attachments is None:
            return []
        out = []
        for entry in self.attachments.entries():
            rel = normalize_rel(entry.get("relative_path") or "")
            if not rel:
                continue
            hay = _path_hay(rel, case_sensitive)
            if target not in hay:
                continue
            node_id = _owner_id(entry, index)
            if node_id is None:
                continue
            node = index[node_id]
            name = entry.get("original_name") or _base_name(rel)
            out.append(_attach_hit(node, rel, name, target,
                                   _path_score(hay, target)))
        return out


def _entries_with_hit(ctx: tuple, plan: _Plan, hit: dict | None) -> list[dict]:
    """节点命中与白板条目的共同去重规则。"""
    node, body, boards = ctx
    found = [(board, _board_found(board, plan)) for board in boards]
    if hit:
        return [hit] + [_canvas_hit(node, b, plan, f)
                        for b, f in found if f and f[1]]
    return [_canvas_hit(node, b, plan, f) for b, f in found if f]


def _hit(node, body: str, plan: _Plan) -> dict | None:
    """节点命中：名称精度优先，其次「名称 + 正文」合并判定。

    `score` 仍只给两档（名称 2 / 正文 1，老调用方与白板检查都认这个），
    精确度放进 `_rank` 只参与排序，返回前剥掉——不改变对外契约。
    """
    found = st.judge(node.name, body, plan.terms, plan.case_sensitive)
    if found is None:
        return None
    return sc.hit_dto(node, body, found, (plan.snippet_len, plan.case_sensitive))



def _approx_hit(node, score: int, mode: str) -> dict:
    """近似 / 拼音命中：`approx` 只用于排查，前端不认这个字段也不影响显示。"""
    return {
        "id": node.id, "name": node.name, "type": node.type,
        "tags": list(node.tags), "matched_in": "name",
        "approx": mode, "snippet": "", "score": 2, "_rank": score,
    }


def _order(hit: dict) -> tuple:
    """排序键：先细粒度精度，再短名优先，最后按名字稳定定序。"""
    return -hit.get("_rank", hit["score"]), len(hit["name"]), hit["name"]


def _loose(name: str, key: str, mode: str) -> int | None:
    """兜底匹配的唯一入口：换算法只改 `search_text`，这里不判规则。"""
    if mode == "fuzzy":
        return st.fuzzy_score(name, key)
    return st.pinyin_score(name, key)


def _norm_path(text: str) -> str:
    """查询词归一：反斜杠 / 带空格的 ` / ` 都折成单个 `/`，去首尾斜杠。"""
    return (text or "").replace("\\", "/").replace(" / ", PATH_SEP).strip(PATH_SEP)


def _path_hay(text: str, case_sensitive: bool) -> str:
    """路径匹配口径：先做与正文相同的 NFKC / 空白归一，再折路径分隔符。

    查询词走 `search_text.normalize`，路径原文也必须过同一道 NFKC，
    否则全角括号（如“（待整理）”）会和查询里的半角括号对不上。
    """
    return _norm_path(st.normalize(text, case_sensitive))


def _base_name(rel: str) -> str:
    return rel.rsplit(PATH_SEP, 1)[-1]


def _path_score(hay: str, target: str) -> int:
    """路径匹配精度：整段相等 > 以查询词结尾 > 以查询词开头 > 中间包含。"""
    if hay == target:
        return 4
    if hay.endswith(PATH_SEP + target):
        return 3
    if hay.startswith(target + PATH_SEP):
        return 2
    return 1


def _owner_id(entry: dict, index: dict) -> int | None:
    """附件归属：记录 node_id 优先，老数据回退 source_node_id。"""
    for key in ("node_id", "source_node_id"):
        value = entry.get(key)
        if value is not None and int(value) in index:
            return int(value)
    return None


def _node_path_hit(node, index: dict, target: str, case_sensitive: bool) -> dict | None:
    """节点完整路径命中；路径归一后按子串比，精度越高排越前。"""
    path = path_text(index, node.id)
    hay = _path_hay(path, case_sensitive)
    if target not in hay:
        return None
    return _path_hit(node, path, target, _path_score(hay, target))


def _path_hit(node, path: str, target: str, score: int) -> dict:
    """节点路径命中：定位到节点，snippet 给下拉副行用。"""
    return {
        "id": node.id, "name": node.name, "type": node.type,
        "tags": list(node.tags), "matched_in": "path", "path": path,
        "att_name": "", "snippet": make_snippet(path, target, 80), "score": score,
    }


def _attach_hit(node, rel: str, att_name: str, target: str, score: int) -> dict:
    """附件命中：定位到所属节点，att_name 与 path 供下拉副行用。"""
    return {
        "id": node.id, "name": node.name, "type": node.type,
        "tags": list(node.tags), "matched_in": "attachment", "path": rel,
        "att_name": att_name, "snippet": "", "score": score,
    }


def _board_found(board: dict, plan: _Plan) -> tuple[int, bool, str] | None:
    """白板命中：(分数, 是否板名命中, 片段)。板里的同款文字按正文口径算。"""
    name = board.get("name") or ""
    text = board.get("text") or ""
    found = st.judge(name, text, plan.terms, plan.case_sensitive)
    if found is None:
        return None
    score, where, needle = found
    snippet = "" if where == "name" else make_snippet(
        text, needle, plan.snippet_len, plan.case_sensitive)
    return score, where == "name", snippet


def _canvas_hit(node, board: dict, plan: _Plan,
                found: tuple[int, bool, str] | None = None) -> dict | None:
    """白板命中：一块板一条，带 `board_name` 与 `att_id`，仍然定位到归属节点。

    板名（去后缀）算「名称命中」，板里的文字算「正文命中」——搜「净化流程」时
    这块板要排在「别的笔记正文里恰好有这几个字」前面。
    `found` 由调用方预算，便于「所属节点已命中时只收板名命中」这条去重规则。
    仍然给 `id = node.id`：点一条结果就走 `jumpNote` 打开那篇笔记。
    """
    if found is None:
        found = _board_found(board, plan)
    if found is None:
        return None
    score, name_hit, snippet = found
    return {
        "id": node.id, "name": node.name, "type": node.type,
        "tags": list(node.tags), "matched_in": "whiteboard",
        "board_name": board.get("name") or "", "att_id": board.get("att_id") or "",
        "path": "", "att_name": "",
        "snippet": "" if name_hit else snippet,
        "score": 2 if name_hit else 1, "_rank": score,
    }
