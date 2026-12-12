"""知识库统计：给 web/ext/stats 那一页的只读聚合。

口径：字数 = len(正文)；时间取 updated_at（「静置」是久未修改，不是久未打开）；
不含回收站；附件只算磁盘占用。按数据文件 + 正文索引 + data/.git/HEAD 的 mtime 缓存，
当天补了快照曲线就能多一个点，不必重启。
"""

from __future__ import annotations

import collections
import datetime
import logging
import os
from pathlib import Path

from app.config import CONFIG, data_path
from app.data.stats_history import growth
from app.core.models import TYPE_FOLDER
from app.core.tree import build_children_map, build_index

logger = logging.getLogger(__name__)

BIG_NODE = 20_000        # 「巨型节点」阈值：≥2 万字，算板块占比时值得单独摘出来的量级
BIG_LIST = 5_000         # 待处理里的「过大」
NEAR_LIST = 3_000        # 接近之上限
STALE_DAYS = 90
STALE_MIN_CHARS = 200    # 静置清单只收真有内容的：碎片静着不算事
# 形态分档：中位字数定整库形态。阈值集中在这里，调档位只改这两个数（另一窗口定）。
SHAPE_CARD_MAX = 300     # 中位 < 300 → 卡片型
SHAPE_NOTE_MAX = 1_000   # 300 ≤ 中位 ≤ 1000 → 笔记型；> 1000 → 长文型
TOP_ATT = 8
MAX_STALE = 500          # 清单上限，防止某天库里全是老笔记时把响应撑成几 MB


class _Ctx:
    """一次聚合的共享上下文：收在一处，省得每个步骤都传五个参数。"""

    def __init__(self, nodes: list, texts: dict, recycle_id):
        self.nodes = nodes
        self.texts = texts
        self.by_id = build_index(nodes)
        self.kids = build_children_map(nodes)
        self.skip = _subtree(self.kids, recycle_id)
        self.today = datetime.date.today()

    def chars(self, node) -> int:
        return len(self.texts.get(node.id) or "")

    def chain(self, node) -> list[str]:
        """从根到自己的一串名字。父级缺失（孤儿 / 脏数据）当根处理。"""
        out, cur, guard = [], node, 0
        while cur is not None and guard < 40:
            out.append(cur.name)
            cur = self.by_id.get(cur.parent_id) if cur.parent_id is not None else None
            guard += 1
        return list(reversed(out))

    def path(self, node) -> str:
        return " / ".join(self.chain(node))

    def folder(self, node) -> str:
        """父级路径：清单里标题已经写了名字，再重复一遍是噪音。"""
        return " / ".join(self.chain(node)[:-1]) or "（根层）"

    def root(self, node) -> str:
        chain = self.chain(node)
        return chain[0] if chain else node.name

    def age(self, node) -> int | None:
        stamp = node.updated_at or ""
        if len(stamp) < 10:
            return None
        try:
            return (self.today - datetime.date.fromisoformat(stamp[:10])).days
        except ValueError:
            return None

    def live(self) -> list:
        """参与统计的节点：剔掉回收站子树。"""
        return [n for n in self.nodes if n.id not in self.skip]


def _subtree(kids: dict, root) -> set:
    """回收站整棵子树的 id 集合。"""
    if root is None:
        return set()
    out: set = set()
    stack = [root]
    while stack:
        cur = stack.pop()
        if cur in out:
            continue
        out.add(cur)
        stack.extend(k.id for k in kids.get(cur, ()))
    return out


def _rows(counter, total: int, limit: int = 10) -> list[dict]:
    return [{"name": k, "chars": v, "pct": round(v / max(total, 1) * 100, 1)}
            for k, v in counter.most_common(limit)]


def _shares(ctx: _Ctx) -> tuple[int, list, list]:
    """根层板块的字数占比，另给一份剔除巨型单篇的——一篇 22 万字会盖掉整张图。"""
    total = 0
    roots: collections.Counter = collections.Counter()
    roots_ex: collections.Counter = collections.Counter()
    for node in ctx.live():
        size = ctx.chars(node)
        total += size
        key = ctx.root(node)
        roots[key] += size
        if size < BIG_NODE:
            roots_ex[key] += size
    return total, _rows(roots, total), _rows(roots_ex, sum(roots_ex.values()))


def _lengths(ctx: _Ctx) -> tuple[list[dict], int, int, int]:
    """每篇字数分布 + 中位数 / 均值。这三个数就是这个库的形状。"""
    sizes = sorted(ctx.chars(n) for n in ctx.live() if ctx.chars(n) > 0)
    buckets: collections.Counter = collections.Counter()
    for size in sizes:
        key = ("0–200" if size < 200 else "200–1k" if size < 1000
               else "1k–5k" if size < BIG_LIST else "5k+")
        buckets[key] += 1
    hist = [{"k": k, "n": buckets.get(k, 0)} for k in ("0–200", "200–1k", "1k–5k", "5k+")]
    median = sizes[len(sizes) // 2] if sizes else 0
    avg = round(sum(sizes) / len(sizes)) if sizes else 0
    return hist, median, avg, len(sizes)


def _shape_label(median: int) -> str:
    """按中位字数给整库定性，前端只显示这个字串、不再写死「卡片型」。"""
    if median < SHAPE_CARD_MAX:
        return "卡片型"
    if median <= SHAPE_NOTE_MAX:
        return "笔记型"
    return "长文型"


def _depths(ctx: _Ctx) -> list[dict]:
    counter: collections.Counter = collections.Counter()
    for node in ctx.live():
        counter[max(len(ctx.chain(node)) - 1, 0)] += 1
    return [{"k": "第 " + str(k) + " 层", "n": v} for k, v in sorted(counter.items())]


def _months(ctx: _Ctx) -> list[dict]:
    counter: collections.Counter = collections.Counter()
    for node in ctx.live():
        stamp = node.updated_at or ""
        if len(stamp) >= 7:
            counter[stamp[:7]] += 1
    return [{"m": m, "n": counter[m]} for m in sorted(counter)]


def _stale(ctx: _Ctx) -> tuple[list[dict], list[dict]]:
    """很久没改的篇目，以及它们落在哪些板块。

    名字用「静置」不是「荒废」：日记、回忆、已经想明白的事，写下来就是定稿。
    这一块只回答「它们在哪」，不催人回看。
    """
    rows: list[dict] = []
    roots: collections.Counter = collections.Counter()
    for node in ctx.live():
        days = ctx.age(node)
        size = ctx.chars(node)
        if days is None or days <= STALE_DAYS or size < STALE_MIN_CHARS:
            continue
        rows.append({"name": node.name, "path": ctx.path(node), "dir": ctx.folder(node),
                     "days": days, "chars": size})
        roots[ctx.root(node)] += 1
    rows.sort(key=lambda r: -r["days"])
    dist = [{"name": k, "n": v, "pct": round(v / max(len(rows), 1) * 100)}
            for k, v in roots.most_common(6)]
    return rows[:MAX_STALE], dist, len(rows)


def _empties(ctx: _Ctx, att_counts: dict) -> tuple[list[dict], int, int]:
    """真的空的：0 字、无子节点、无附件、无引用。加密节点字数不可得，不判空。

    附件数直接取 AttachmentService.count_map()——它认 node_id 与 attachment_ids
    双口径，与树徽标、预览区同一套算法，别在统计页再写一份路径猜测。
    引用节点（referenced_node_ids）正文可能空，但指向别处的内容，不当空节点列。
    """
    rows: list[dict] = []
    att_only = ref_only = 0
    for node in ctx.live():
        if node.is_encrypted or ctx.chars(node) or ctx.kids.get(node.id):
            continue
        if att_counts.get(str(node.id)):
            att_only += 1
            continue
        if node.referenced_node_ids:
            ref_only += 1
            continue
        rows.append({"name": node.name, "path": ctx.path(node),
                     "dir": ctx.folder(node), "days": ctx.age(node) or 0})
    rows.sort(key=lambda r: -r["days"])
    return rows, att_only, ref_only


def _by_size(ctx: _Ctx, low: int, high: int | None = None) -> list[dict]:
    out = []
    for node in ctx.live():
        size = ctx.chars(node)
        if size < low or (high is not None and size >= high):
            continue
        out.append({"name": node.name, "path": ctx.path(node),
                    "dir": ctx.folder(node), "chars": size})
    out.sort(key=lambda r: -r["chars"])
    return out


def _attachments(entries: dict) -> dict:
    rows = [{"name": item.get("name") or "", "rel": item.get("rel") or "",
             "dir": os.path.dirname(str(item.get("rel") or "")).replace("\\", " / "),
             "size": (item.get("fingerprint") or {}).get("size") or 0}
            for item in entries.values()]
    rows.sort(key=lambda r: -r["size"])
    kinds = collections.Counter(os.path.splitext(r["name"])[1].lower() for r in rows)
    return {"rows": rows[:TOP_ATT], "total": len(rows),
            "bytes": sum(r["size"] for r in rows), "kinds": kinds.most_common(4)}


def _tags(ctx: _Ctx) -> dict:
    counter: collections.Counter = collections.Counter(
        t for node in ctx.live() for t in (node.tags or []))
    return {"n": len(counter),
            "once": sum(1 for v in counter.values() if v == 1),
            "top": counter.most_common(6)}


def _newest(ctx: _Ctx) -> dict | None:
    stamps = [(n.updated_at or "", n) for n in ctx.live()]
    stamps = [item for item in stamps if len(item[0]) >= 10]
    if not stamps:
        return None
    stamp, node = max(stamps, key=lambda item: item[0])
    return {"name": node.name, "dir": ctx.folder(node), "at": stamp[:16]}


def _shape(ctx: _Ctx) -> dict:
    """两个会被页脚引用的数：有多少 folder 其实装着正文（所以不能按 type 分类），
    以及加密节点几个（字数拿不到，得单列说明）。"""
    folders = [n for n in ctx.live() if n.type == TYPE_FOLDER]
    return {"folders": len(folders),
            "folders_written": sum(1 for n in folders if ctx.chars(n) > 0),
            "encrypted": sum(1 for n in ctx.live() if n.is_encrypted)}


# ---------------- 服务 ----------------
def _stamps() -> tuple:
    """任一数据文件或 data 仓库 HEAD 变了就让缓存失效。"""
    out = []
    for key in ("garden_json", "contents_json", "contents_index_json"):
        try:
            out.append(data_path(key).stat().st_mtime)
        except OSError:
            out.append(0.0)
    try:
        out.append((data_path("attachments_index_json")).stat().st_mtime)
    except OSError:
        out.append(0.0)
    try:
        out.append((Path(CONFIG["data_dir"]) / ".git" / "HEAD").stat().st_mtime)
    except OSError:
        out.append(0.0)
    return tuple(out)


class StatsService:
    """全库统计聚合。只读；进程内按数据文件与仓库 HEAD 的 mtime 缓存。"""

    def __init__(self, node_repo, content_repo, attachments):
        self.nodes = node_repo
        self.contents = content_repo
        self.attachments = attachments
        self._cache: dict | None = None
        self._stamp: tuple | None = None

    def kb(self) -> dict:
        stamp = _stamps()
        if self._cache is not None and self._stamp == stamp:
            return self._cache
        data = self._assemble()
        self._stamp = stamp
        self._cache = data
        logger.info("统计页：%d 字 / %d 篇有正文 / 静置 %d / 附件 %d 个",
                    data["total_chars"], data["lived"], data["stale"]["total"],
                    data["att"]["total"])
        return data

    def _assemble(self) -> dict:
        entries = self.attachments.index_data().get("entries") or {}
        ctx = _Ctx(self.nodes.all(), self.contents.all_texts(),
                   _recycle_id(self.nodes))
        counts = self.attachments.count_map()
        return {**_summary(ctx), **_lists(ctx, entries, counts)}


def _summary(ctx: _Ctx) -> dict:
    """概览与结构页：总量、形状、分桶、快照曲线。"""
    total, roots, roots_ex = _shares(ctx)
    hist, median, avg, lived = _lengths(ctx)
    big = _by_size(ctx, BIG_LIST)
    node_count = len(ctx.nodes) - len(ctx.skip)
    longest = big[0] if big else None
    return {
        "generated": datetime.datetime.now().strftime("%Y-%m-%d %H:%M"),
        "total_chars": total,
        "nodes": node_count,
        "lived": lived,
        "lived_pct": round(lived / max(node_count, 1) * 100),
        "median": median,
        "avg": avg,
        "shape_label": _shape_label(median),
        "longest": longest,
        "longest_share_pct": round(longest["chars"] / max(total, 1) * 100) if longest else 0,
        "wide_bucket": hist[-1] if hist else {"k": "", "n": 0},
        "roots": roots,
        "roots_no_big": roots_ex,
        "big_node_threshold": BIG_NODE,
        "hist": hist,
        "depth": _depths(ctx),
        "months": _months(ctx),
        "growth": growth(),
        "newest": _newest(ctx),
        "shape": _shape(ctx),
        "stale_days": STALE_DAYS,
    }


def _lists(ctx: _Ctx, entries: dict, att_counts: dict) -> dict:
    """清单类：静置、空的、过大、附件、标签。"""
    stale_rows, stale_roots, stale_total = _stale(ctx)
    empty_rows, att_only, ref_only = _empties(ctx, att_counts)
    big = _by_size(ctx, BIG_LIST)
    near = _by_size(ctx, NEAR_LIST, BIG_LIST)
    return {
        "stale": {"rows": stale_rows, "total": stale_total},
        "stale_roots": stale_roots,
        "empty": {"rows": empty_rows[:12], "total": len(empty_rows),
                  "att_only": att_only, "ref_only": ref_only},
        "big": {"rows": big, "total": len(big)},
        "near": {"rows": near[:6], "total": len(near)},
        "att": _attachments(entries),
        "tags": _tags(ctx),
    }


def _recycle_id(node_repo) -> int | None:
    """回收站根节点 id；老库里可能没有这个键。"""
    raw = node_repo.raw.get("recycle_bin_id")
    try:
        return int(raw) if raw is not None else None
    except (TypeError, ValueError):
        return None
