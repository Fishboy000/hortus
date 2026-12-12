"""附件对账与寻址：记录里的 relative_path 能不能落到真实文件。

只读——不搬文件、不改记录。磁盘目录是唯一真相，记录是投影；身份判据用指纹
（app/core/attachment.py），旧库无指纹退回按文件名判。真实数据里「迁移后失效」根因：
relative_path 记的是当时的节点树路径，改名/移动之后不跟着变。
"""

from __future__ import annotations

import logging
from collections import Counter, defaultdict
from pathlib import Path

from app.core.attachment import (
    MAX_CANDIDATES,
    STATES,
    STATE_AMBIGUOUS,
    STATE_MISSING,
    STATE_NEW,
    STATE_OK,
    STATE_RELOCATED,
    base_name,
    build_folder_map,
    classify,
    count_by_node,
    cross_check,
    disk_lookup,
    in_scope,
    normalize_rel,
    refs_by_node,
    refs_of_scope,
    resolve_dir_node,
    suffix_score,
)
from app.core import attachment_dup, attachment_kind, canvas_ref
from app.core.attachment_lookup import resolve_ref
from app.core.attachment_paths import PathCache
from app.core.tree import scope_ids
from app.data.attachment_files import load_index, scan_disk
from app.data.repository import GardenStore

logger = logging.getLogger(__name__)


def index_disk(root: Path) -> tuple[dict[str, list[str]], int]:
    """扫盘 → ({文件名: [相对路径]}, 文件总数)。"""
    disk, total = scan_disk(Path(root))
    by_name: dict[str, list[str]] = defaultdict(list)
    for rel, meta in disk.items():
        by_name[meta["name"]].append(rel)
    return dict(by_name), total


def judge(entry: dict, root: Path, by_name: dict[str, list[str]],
          prev_fp: dict | None = None) -> dict:
    """旧口径：原路径能开 → ok；否则按文件名找，唯一就 relocated。"""
    rel = normalize_rel(entry.get("relative_path"))
    base = base_name(rel) or (entry.get("original_name") or "")
    item = {"id": entry.get("id"), "name": entry.get("original_name") or base,
            "recorded": rel, "actual": "", "state": STATE_MISSING}
    if not rel:
        return item
    if (root / rel).exists():
        return {**item, "state": STATE_OK, "actual": rel}
    hits = by_name.get(base, [])
    if len(hits) == 1:
        return {**item, "state": STATE_RELOCATED, "actual": hits[0]}
    if len(hits) > 1:
        ranked = sorted(hits, key=lambda p: (-suffix_score(rel, p), p))
        return {**item, "state": STATE_AMBIGUOUS, "actual": ranked[0],
                "candidates": ranked[:MAX_CANDIDATES]}
    return item


class AttachmentService:
    """附件读侧：对账 / 寻址 / 列表 / 计数。写操作在 attachment_ops。"""

    def __init__(self, store: GardenStore, root: Path, index_path: Path | None = None,
                 exclude_dirs: set[str] | frozenset[str] = frozenset()):
        self.store = store
        # 统一成长路径：Windows 的 8.3 短名（RUNNER~1）和长名（runneradmin）指向
        # 同一目录，但 pathlib.relative_to 只做字符串比较。GitHub Actions 的临时目录
        # 正好会给出短名，这里先归一，后面的 root / 子路径比较才不会互相打架。
        self.root = Path(root).resolve()
        self.index_path = Path(index_path) if index_path else None
        self.exclude_dirs = set(exclude_dirs)
        self._by_name: dict[str, list[str]] | None = None
        self._lookups: dict | None = None
        self._index: dict | None = None
        # 路径解析 + 存在性判定的缓存（全库 1086 条逐条 resolve 要 780ms，见 core）。
        self._paths = PathCache(self.root)
        # 白板可搜文字的缓存：键是 (路径, mtime_ns, size)，白板存盘改 mtime 即失效。
        self._canvas_texts: dict[tuple, str] = {}

    def refresh(self) -> None:
        """磁盘或索引变动后清缓存（写操作 end 时调用）。"""
        self._by_name = None
        self._lookups = None
        self._index = None
        self._paths.clear()
        self._canvas_texts.clear()

    def entries(self) -> list[dict]:
        return [e for e in (self.store.raw.get("attachments") or []) if isinstance(e, dict)]

    def canvas_texts(self) -> dict[int, str]:
        """白板里的可搜文字：归属节点 id → 拼接文本。

        兼容旧调用方（按节点合并）；搜索要分清「哪块板」，用 `canvas_boards`。
        """
        out: dict[int, str] = {}
        for board in self.canvas_boards():
            key = board["node_id"]
            out[key] = (out.get(key, "") + "\n" + board["text"]).strip()
        return out

    def canvas_boards(self) -> list[dict]:
        """每块白板一条：`{node_id, att_id, name, text}`。

        搜索要三件事，所以不能只在节点上合并一坨文字：
        - `name` 是白板名（去掉 `.canvas`），搜「净化流程」也得能搜到这块板；
        - `att_id` 让前端能说清具体是哪块板；
        - `node_id` 是它挂在哪篇笔记下（命中后还是定位到那篇笔记）。

        `text` 只装画布里的字（文本卡正文 / 各卡标题 / 文件与网页地址），
        不含板名——板名单独判命中，好把「搜板名」排在「板里有这字」前面。
        读文件走 `_canvas_text`，按 (路径, mtime_ns, size) 缓存。
        """
        out: list[dict] = []
        for entry in self.entries():
            if not canvas_ref.is_canvas(entry):
                continue
            owner = entry.get("node_id")
            if owner is None:
                owner = entry.get("source_node_id")
            if owner is None:
                continue
            text = self._canvas_text(entry)
            out.append({
                "node_id": int(owner),
                "att_id": entry.get("id") or "",
                "name": canvas_ref.plain_name(entry.get("original_name") or ""),
                "text": text,
            })
        return out

    def _canvas_text(self, entry: dict) -> str:
        """读一块白板里的可搜文字；读不出来当没有（不让搜索整条崩掉）。"""
        path, _state = self.file_for(f"attachment://{entry.get('id')}")
        if path is None:
            return ""
        try:
            stat = path.stat()
        except OSError:
            return ""
        key = (str(path), stat.st_mtime_ns, stat.st_size)
        if key in self._canvas_texts:
            return self._canvas_texts[key]
        try:
            raw = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return ""
        text = canvas_ref.text_of(canvas_ref.parse(raw))
        if len(self._canvas_texts) > 200:
            self._canvas_texts.clear()
        self._canvas_texts[key] = text
        return text

    # ---------------- 对账 ----------------
    def audit(self, only_problems: bool = True) -> dict:
        """全量对账。only_problems=True 时 items 只返 ok 之外的记录。"""
        if not self.root.is_dir():
            return self._unavailable()
        disk, disk_total = scan_disk(self.root, self.exclude_dirs)
        lookups = disk_lookup(disk)
        entries = self.entries()
        prev = self.index_data().get("entries") or {}
        items = [classify(e, lookups, (prev.get(e.get("id")) or {}).get("fingerprint"))
                 for e in entries]
        self._locate_dirs(items, entries)
        claimed = {item["actual"] for item in items if item.get("actual")}
        new_files = self._new_files(disk, claimed)
        counts = Counter(item["state"] for item in items)
        return {
            "root": str(self.root),
            "root_exists": True,
            "disk_files": disk_total,
            "total": len(entries),
            "states": {**{s: counts.get(s, 0) for s in STATES}, STATE_NEW: len(new_files)},
            "unrecorded_files": len(new_files),
            "new_files": new_files,
            "items": [it for it in items if it["state"] != STATE_OK] if only_problems else items,
            **cross_check(self.store.nodes, entries),
        }

    def _locate_dirs(self, items: list[dict], entries: list[dict]) -> None:
        """给提案补「跳到哪个目录」用的节点 id，供对账面板点一行就直接去看那个文件夹。

        目标路径优先 actual（relocated 之后文件在那边，ambiguous 是候选里选中的那个），
        没有才回落到 recorded；目录链反解不出节点（节点已改名 / 删除）时用记录的归属
        node_id 兜底——丢了文件的记录，它该在的目录就是归属节点。

        candidate_dirs 与 candidates 一一对应：同名多个时人挑哪个，就该去哪个目录看，
        所以不能只给一个 dir_node。
        """
        folder_map = build_folder_map(self.store.nodes)

        def at(rel: str) -> int | None:
            parts = normalize_rel(rel).split("/")[:-1] if rel else []
            return resolve_dir_node(parts, folder_map)[0]

        for item, entry in zip(items, entries):
            item["dir_node"] = at(item.get("actual") or item.get("recorded")) or entry.get("node_id")
            if item.get("candidates"):
                item["candidate_dirs"] = {rel: at(rel) for rel in item["candidates"]}

    def _new_files(self, disk: dict, claimed: set[str]) -> list[dict]:
        folder_map = build_folder_map(self.store.nodes)
        out: list[dict] = []
        for rel, meta in sorted(disk.items()):
            if rel in claimed:
                continue
            node_id, candidates = resolve_dir_node(rel.split("/")[:-1], folder_map)
            out.append({"rel": rel, "name": meta["name"],
                        "suggested_node": node_id, "candidates": candidates})
        return out

    def _unavailable(self) -> dict:
        """根目录不在了：报 fatal，绝不判成「一千多条全丢」。"""
        return {
            "root": str(self.root),
            "root_exists": False,
            "fatal": f"附件根目录不存在：{self.root}",
            "disk_files": 0,
            "total": len(self.entries()),
            "states": {s: 0 for s in STATES},
            "unrecorded_files": 0,
            "new_files": [],
            "items": [],
            "dangling_refs": [],
            "ghost_attachments": [],
            "orphan_attachments": [],
        }

    # ---------------- 寻址 ----------------
    def index_by_id(self) -> dict[str, dict]:
        return {e["id"]: e for e in self.entries() if e.get("id")}

    def by_name(self) -> dict[str, list[str]]:
        if self._by_name is None:
            # 复用同一份扫盘结果：既少一次 walk，也让 .trash（exclude_dirs）在
            # 按名兜底解析时同样不可见——归档掉的附件不该还能被 open 捞出来。
            self._by_name = self._disk_lookups()["by_name"]
        return self._by_name

    def file_for(self, ref: str, strict: bool = False) -> tuple[Path | None, str]:
        """各种引用写法 → 真实文件 + 状态；结果一定落在 attachments 根内。

        strict=True 只给要动盘的调用方用：同名候选没定下来（ambiguous）就不给路径，
        免得把兄弟节点的同名文件当成自己的去删/改名。
        """
        ref = (ref or "").strip().strip("\"'")
        if not ref:
            return None, STATE_MISSING
        aid = ref[len("attachment://"):] if ref.startswith("attachment://") else ref
        if aid.startswith("att_"):
            entry = self.index_by_id().get(aid)
            if not entry:
                return None, STATE_MISSING
            return self._resolve_recorded(entry, strict)
        rel = normalize_rel(ref)
        hit = self._paths.within(rel)
        if hit:
            return hit, STATE_OK
        return self._resolve_by_name(rel, base_name(rel), strict)

    def _resolve_recorded(self, entry: dict,
                          strict: bool = False) -> tuple[Path | None, str]:
        rel = normalize_rel(entry.get("relative_path"))
        hit = self._paths.within(rel) if rel else None
        if hit:
            return hit, STATE_OK
        prev = (self.index_data().get("entries") or {}).get(entry.get("id")) or {}
        item = classify(entry, self._disk_lookups(), prev.get("fingerprint"))
        state = item["state"]
        if (strict and state == STATE_AMBIGUOUS) or not item.get("actual"):
            return None, state
        hit = self._paths.within(item["actual"])
        return (hit, state) if hit else (None, state)

    def _resolve_by_name(self, rel: str, base: str,
                         strict: bool = False) -> tuple[Path | None, str]:
        if not base:
            return None, STATE_MISSING
        result = resolve_ref(self.entries(), self._disk_lookups(),
                             (self.index_data().get("entries") or {}), base)
        if result.get("ambiguous"):
            return self._ambiguous_open(rel, strict, result)
        path = result.get("path") or ""
        state = result.get("state") or STATE_MISSING
        hit = self._paths.within(path) if path else None
        return (hit, state) if hit else (None, state)

    def _ambiguous_open(self, rel: str, strict: bool, result: dict) -> tuple[Path | None, str]:
        if strict:
            return None, STATE_AMBIGUOUS
        cands = [c.get("path") for c in result.get("candidates") or [] if c.get("path")]
        best = sorted(cands, key=lambda p: (-suffix_score(rel, p), p))
        return (self.root / best[0], STATE_AMBIGUOUS) if best else (None, STATE_AMBIGUOUS)


    def _disk_lookups(self) -> dict:
        if self._lookups is None:
            disk, _total = scan_disk(self.root, self.exclude_dirs)
            self._lookups = disk_lookup(disk)
        return self._lookups

    def index_data(self) -> dict:
        """派生索引内容（指纹/rel 投影），写侧重建索引时读它做比对。"""
        if self._index is None:
            self._index = load_index(self.index_path) if self.index_path else {}
        return self._index

    # ---------------- 列表 / 计数 ----------------
    def node_attachments(self, node_id: int) -> list[dict]:
        """某节点名下的附件（认 node_id 与 attachment_ids 双口径）；每条带 is_ref
        标记区分主归属（原始）与引用，前端据此区分显示与删除语义。"""
        ids: set = refs_by_node(self.store.nodes).get(node_id, set())
        names = {n.id: n.name for n in self.store.nodes}
        out: list[dict] = []
        for entry in self.entries():
            if entry.get("id") not in ids and entry.get("node_id") != node_id:
                continue
            out.append(self._brief(entry, names, view_node_id=node_id))
        return out

    def find_duplicates(self, deep: bool = False, scope: set[int] | None = None) -> dict:
        """只读重复候选检测：默认同名 + 同大小，deep 才在候选组内算哈希；
        scope 非空时只在工作范围内的附件里找重复对手。"""
        refs = refs_of_scope(refs_by_node(self.store.nodes), scope)
        return attachment_dup.AttachmentDuplicates(self).find(deep, scope, refs)

    def list_all(self, node_id: int | None = None, recursive: bool = False,
                 keyword: str = "", kind: str = "") -> list[dict]:
        """附件视图数据源：按节点范围 + 名称 + 类型筛选。"""
        return attachment_kind.pick(self._matched(node_id, recursive, keyword), kind)

    def search_all(self, node_id: int | None = None, recursive: bool = False,
                   keyword: str = "", kind: str = "") -> dict:
        """筛选条要的两样：命中的子集 + 各类型条数（条数按整批算，不随选中项缩水）。"""
        return attachment_kind.page(self._matched(node_id, recursive, keyword), kind)

    def _matched(self, node_id: int | None, recursive: bool, keyword: str) -> list[dict]:
        """范围 + 名称过滤后的一批（排序在前），类型筛选交给 core 的纯函数。"""
        scope = scope_ids(self.store.nodes, node_id, recursive)
        refs = refs_of_scope(refs_by_node(self.store.nodes), scope)
        names = {n.id: n.name for n in self.store.nodes}
        q = (keyword or "").strip().lower()
        out = [self._brief(e, names, view_node_id=node_id)
               for e in self.entries() if in_scope(e, scope, refs)]
        out = [it for it in out if not q or q in (it["name"] or "").lower()]
        out.sort(key=lambda it: ((it["name"] or "").lower(), it["id"] or ""))
        return out

    def _brief(self, entry: dict, names: dict | None = None,
               view_node_id: int | None = None) -> dict:
        path, state = self._resolve_recorded(entry)
        name = entry.get("original_name") or base_name(entry.get("relative_path"))
        # 主归属：node_id 优先，老数据（node_id 空）回退 source_node_id，否则原始会被误标成引用
        owner_id = entry.get("node_id") or entry.get("source_node_id")
        owner = (names or {}).get(owner_id, "")
        # is_ref：主归属存在且不是当前查看节点；全库视图（view_node_id=None）不算引用
        is_ref = owner_id is not None and view_node_id is not None and owner_id != view_node_id
        return {
            "id": entry.get("id"), "name": name,
            "rel": normalize_rel(entry.get("relative_path")),
            "size": attachment_dup.size_of(path),
            "suffix": (name or "").rsplit(".", 1)[-1].lower(),
            "state": state, "exists": path is not None,
            "node_id": entry.get("node_id"), "node_name": owner,
            "source_node_id": entry.get("source_node_id"),
            "is_ref": is_ref,
        }

    def count_map(self) -> dict[str, int]:
        """节点 id → 名下附件数（徽标 / 是否画附件组）；与 node_attachments() 同口径。"""
        return count_by_node(self.entries(), refs_by_node(self.store.nodes))

    def total(self) -> int:
        """全库附件条数（含没有归属节点的记录），设置页统计用。"""
        return len(self.entries())
