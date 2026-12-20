"""引用与反链：把 [[名字]] 和 referenced_node_ids 统一成一张链接图。

原软件的反链只做 [[名字]] 精确匹配（main_window.py::_get_backlinks），实测有三个真问题（下文节点名已脱敏，出现次数与 id 取自真实库）：

1. **改名即断链**，而且没有任何地方提示。真实数据里 [[老张]] 出现 4 次，
   实际节点叫「老陈」（id 440）——这类笔误只有把断链列出来才看得见。
2. **重名节点分不清**。真实数据里「陶罐」有 3 个、「Linus」「几张照片」「竹编」
   「高原做饭记」各 2 个，[[陶罐]] 到底指哪个，原软件根本不告诉用户。
3. **代码块里的示例被当成真链接**。节点 767「18 笔记怎么管」的 markdown 代码块
   里写了 [[张三]] [[支付系统]]，节点 462 直接贴了源码 f"[[{current_name}]]"。

另外真实数据里两套引用机制都在用：正文 [[..]] 有 91 个节点 230 条，
referenced_node_ids 有 21 条。只读其中一套会漏掉近一半关系，所以两条都算。

字符串层面的判据（代码块、疑似代码、近似名推荐）在 app/core/linktext.py，
本模块只负责「这个目标指向哪个节点」。全部只读，不改数据。
"""

from __future__ import annotations

from collections import Counter

from app.core.link_offsets import locate_dangling
from app.core.linktext import (
    backlink_via,
    collect_dangling,
    extract_links,
    link_pairs,
    link_snippet,
    looks_like_code,
    name_hints,
    scan_links,
)
from app.core.models import Node
from app.data.repository import ContentRepo, NodeRepo, now_str
from app.errors import invalid_arg
from app.events import emit


def _isolated_nodes(nodes: list, inbound: dict, outbound: dict) -> list[dict]:
    """既无入链也无出链的节点；两条引用路径都算过，这里只做汇总。"""
    return [{"id": node.id, "name": node.name} for node in nodes
            if not inbound[node.id] and not outbound.get(node.id)]


def _resolved_targets(nid: int, targets: list, index: dict) -> set:
    hits: set = set()
    for target in targets:
        if looks_like_code(target):
            continue
        hits.update(hit.id for hit in index.get(target, []) if hit.id != nid)
    return hits


def _resolve_link(target: str, index: dict[str, list[Node]],
                  names: list[str], body: str) -> dict:
    """把一个 [[目标]] 解析成 ok / ambiguous / dangling / code。"""
    base = {"text": target, "via": "link", "snippet": link_snippet(body, target)}
    if looks_like_code(target):
        return {**base, "state": "code", "ids": [], "hints": []}
    hits = index.get(target, [])
    if not hits:
        return {**base, "state": "dangling", "ids": [],
                "hints": name_hints(target, names)}
    state = "ambiguous" if len(hits) > 1 else "ok"
    return {**base, "state": state, "ids": [n.id for n in hits], "hints": []}


def _resolve_ref(ref_id: int, by_id: dict[int, Node]) -> dict:
    """解析 referenced_node_ids 里的一个 id。"""
    node = by_id.get(ref_id)
    if node is None:
        return {"text": f"#{ref_id}", "via": "ref", "snippet": "",
                "state": "dangling", "ids": [], "hints": []}
    return {"text": node.name, "via": "ref", "snippet": "",
            "state": "ok", "ids": [node.id], "hints": []}


def _inbound_counts(nodes: list[Node], scanned: dict[int, list[str]],
                    index: dict[str, list[Node]],
                    by_id: dict[int, Node]) -> tuple[Counter[int], set[str]]:
    """统计每个节点被引用多少次，同时收集断链目标名。两条引用路径都算。"""
    inbound: Counter[int] = Counter()
    dangling: set[str] = set()
    for nid, target in link_pairs(scanned):
        if looks_like_code(target):
            continue
        hits = index.get(target, [])
        if not hits:
            dangling.add(target)
        # 用 Counter.update 代替 for + if，省一层嵌套
        inbound.update(hit.id for hit in hits if hit.id != nid)
    for node in nodes:
        refs = node.referenced_node_ids or []
        inbound.update(r for r in refs if r in by_id and r != node.id)
    return inbound, dangling


def _outbound(scanned: dict, index: dict, nodes: list, by_id: dict) -> dict:
    """每个节点指向谁：正文 [[链接]] 解析出的 id，加 referenced_node_ids。"""
    out: dict[int, set[int]] = {
        nid: resolved for nid, targets in scanned.items()
        if (resolved := _resolved_targets(nid, targets, index))
    }
    for node in nodes:
        for ref_id in node.referenced_node_ids or []:
            if ref_id in by_id and ref_id != node.id:
                out.setdefault(node.id, set()).add(ref_id)
    return out


def _health(nodes: list, texts: dict, index: dict,
            by_id: dict) -> tuple[dict[int, list[str]], dict]:
    """一次扫描的体检结果，同时回传扫描中间结果供断链明细复用。"""
    scanned = scan_links(nodes, texts)
    inbound, dangling = _inbound_counts(nodes, scanned, index, by_id)
    outbound = _outbound(scanned, index, nodes, by_id)
    isolated = _isolated_nodes(nodes, inbound, outbound)
    top = sorted(inbound.items(), key=lambda kv: (-kv[1], kv[0]))[:10]
    return scanned, {
        "nodes": len(nodes),
        "linked_nodes": len(scanned),
        "links": sum(len(v) for v in scanned.values()),
        "dangling": len(dangling),
        "ambiguous": sum(1 for hits in index.values() if len(hits) > 1),
        "referenced": sum(1 for n in nodes if n.referenced_node_ids),
        "isolated_total": len(isolated),
        "isolated_items": isolated,
        "top_linked": [{"id": nid, "name": by_id[nid].name, "count": cnt}
                       for nid, cnt in top if nid in by_id],
    }


def _dangling_page(scanned: dict, index: dict, by_id: dict,
                   texts: dict, limit: int) -> dict:
    """断链清单：按被引次数降序，带逐处位置与近似名推荐。"""
    sources, code_like = collect_dangling(scanned, index, by_id)
    names = list(index)
    items = [
        {"text": text, "count": len(src), "sources": src,
         "hints": name_hints(text, names)}
        for text, src in sources.items()
    ]
    items.sort(key=lambda it: (-it["count"], it["text"]))
    page = items[:limit]
    located = locate_dangling(texts, {row["text"] for row in page},
                              {nid: node.name for nid, node in by_id.items()})
    for row in page:
        places = located.get(row["text"], [])
        row["locations"] = places[:5]
        row["locations_total"] = len(places)
    return {"total": len(items), "code_like": code_like,
            "truncated": len(items) > len(page), "items": page}


class ReferenceService:
    """链接图查询。只读。"""

    def __init__(self, node_repo: NodeRepo, content_repo: ContentRepo):
        self.nodes = node_repo
        self.contents = content_repo

    def _index(self, nodes: list | None = None) -> tuple[dict[str, list[Node]], dict[int, Node]]:
        """名字 → 节点列表（重名会多条）；同时给出 id → 节点。"""
        by_name: dict[str, list[Node]] = {}
        by_id: dict[int, Node] = {}
        for node in (nodes if nodes is not None else self.nodes.all()):
            by_name.setdefault(node.name, []).append(node)
            by_id[node.id] = node
        return by_name, by_id

    def backlinks(self, node_id: int) -> dict:
        """谁引用了这个节点。正文 [[名字]] 与 referenced_node_ids 都算。"""
        node = self.nodes.get(node_id)
        nodes = self.nodes.all()
        texts = self.contents.all_texts()
        scanned = scan_links(nodes, texts)

        items: list[dict] = []
        for other in nodes:
            found = backlink_via(other, node, scanned, texts)
            if found:
                items.append(self._brief(other, *found))

        items.sort(key=lambda it: (it["via"] != "link", it["name"]))
        return {
            "id": node.id,
            "name": node.name,
            # 重名时同名节点共享同一批反链，前端必须提示，否则用户以为找错了
            "shared": sum(1 for n in nodes if n.name == node.name) > 1,
            "total": len(items),
            "items": items,
        }

    @staticmethod
    def _brief(node: Node, via: str, snippet: str) -> dict:
        return {
            "id": node.id,
            "name": node.name,
            "type": node.type,
            "tags": list(node.tags),
            "via": via,
            "snippet": snippet,
        }

    def outlinks(self, node_id: int) -> dict:
        """这个节点引用了谁。断链带近似名推荐，方便就地修。"""
        node = self.nodes.get(node_id)
        index, by_id = self._index()
        names = list(index)
        body, is_cipher = self.contents.get_record(node.id)
        if is_cipher:
            body = ""                     # 密文不是正文，绝不拿 token 去匹配 [[链接]]

        items = [_resolve_link(t, index, names, body) for t in extract_links(body)]
        seen: set[int] = set()
        for ref_id in node.referenced_node_ids or []:
            if ref_id in seen:
                continue
            seen.add(ref_id)
            items.append(_resolve_ref(ref_id, by_id))

        counts = Counter(it["state"] for it in items)
        return {
            "id": node.id,
            "name": node.name,
            "total": len(items),
            "counts": {k: counts.get(k, 0) for k in ("ok", "ambiguous", "dangling", "code")},
            "items": items,
        }

    def dangling(self, limit: int = 100, allowed=None) -> dict:
        """全库断链清单，按被引用次数降序——次数多的更值得先修。

        `locations` 每处给 source_node_id / offset（0 基）/ line（1 基）/ snippet，
        offset 是 `[[` 的起点，基于保长度遮罩后的原文。`sources` 保持旧口径
        （按节点去重），`locations` 才是逐处明细。
        """
        return self.report(allowed, limit)[1]

    def health(self, allowed=None) -> dict:
        """链接图体检：断链 / 歧义 / 孤立节点（既无入链也无出链）。"""
        return self.report(allowed)[0]

    def report(self, allowed=None, limit: int | None = None):
        """一次扫描同时产出体检与断链清单；limit 为 None 时不算断链明细。"""
        nodes = [n for n in self.nodes.all() if allowed is None or n.id in allowed]
        ids = {n.id for n in nodes}
        texts = {nid: text for nid, text in self.contents.all_texts().items()
                 if nid in ids}
        index, by_id = self._index(nodes)
        scanned, health = _health(nodes, texts, index, by_id)
        if limit is None:
            return health, None
        return health, _dangling_page(scanned, index, by_id, texts, limit)

    def stats(self) -> dict:
        """兼容原调用方：只回体检里的计数与 Top 被引。"""
        data = self.health()
        keys = ("nodes", "linked_nodes", "links", "dangling", "ambiguous",
                "referenced", "top_linked")
        return {key: data[key] for key in keys}

    # ---------------- 写（节点引用） ----------------
    # referenced_node_ids 是「目标节点显式挂出的关联清单」：把 source 加到 target 名下，
    # 反链 / 图谱 / 出链三条读链路都会认它。语义对齐 v1 的 add_node_reference /
    # remove_node_reference（source=被引用的源节点，target=引用方）。
    def add_reference(self, source_id: int, target_id: int) -> dict:
        """把 source 作为引用加到 target 的 referenced_node_ids（去重）。"""
        if source_id == target_id:
            raise invalid_arg("不能引用节点自己")
        source = self.nodes.get(source_id)
        target = self.nodes.get(target_id)
        refs = list(target.referenced_node_ids or [])
        changed = False
        if source_id not in refs:
            refs.append(source_id)
            target.referenced_node_ids = refs
            target.updated_at = now_str()
            self.nodes.store.persist_nodes()
            changed = True
        emit("references:changed", {"target_id": target_id, "source_id": source_id})
        return {"source_id": source_id, "target_id": target_id,
                "source_name": source.name, "target_name": target.name,
                "changed": changed}

    def remove_reference(self, source_id: int, target_id: int) -> dict:
        """从 target 的 referenced_node_ids 摘掉 source；不存在也幂等返回。"""
        target = self.nodes.get(target_id)
        refs = list(target.referenced_node_ids or [])
        changed = False
        if source_id in refs:
            refs.remove(source_id)
            target.referenced_node_ids = refs
            target.updated_at = now_str()
            self.nodes.store.persist_nodes()
            changed = True
        emit("references:changed", {"target_id": target_id, "source_id": source_id})
        return {"source_id": source_id, "target_id": target_id,
                "target_name": target.name, "changed": changed}
