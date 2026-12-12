"""附件文字链接的解析服务：批量 resolve + 改名同步（扫描 / 预览 / 改写）。

只 import core / data（R3：服务间禁止互相 import），读侧只走 core 的纯函数与
data 层，写侧通过 store 直接改正文。改名同步的三道保险（方案 §5.3）：
  1. 只改严格解析到本附件的引用（id 形式不动、路径/裸名改写为新名）；
  2. 预览 + 确认：旧正文快照放进返回与日志，可翻回来；
  3. 扫描器排除围栏与行内代码（与 linktext.strip_code 同口径）。
"""

from __future__ import annotations

import logging

from app.core.attachment import (STATE_AMBIGUOUS, STATE_MISSING, normalize_rel,
                                 sanitize_folder_name)
from app.core.attachment_lookup import resolve_ref, scan_text_refs
from app.core.attachment_rewrite import entry_name, new_rel, ref_matches, replace_visible
from app.data.repository import ContentRepo

logger = logging.getLogger(__name__)


class AttachmentLinker:
    """附件文字链接：读侧解析（resolve / resolve_many / text_refs）与改名同步（预览 / 改写）。"""

    def __init__(self, store, service):
        self.store = store
        self.service = service
        self.content = ContentRepo(store)

    # ---------------- 读侧解析 ----------------
    def _lookups(self) -> dict:
        return self.service._disk_lookups()

    def _prev_index(self) -> dict:
        return self.service.index_data().get("entries") or {}

    def resolve(self, ref: str, node_id: int | None = None,
                strict: bool = False) -> dict:
        """解析一条附件引用。node_id 用于 prefer_ids 优先当前笔记附件。"""
        prefer = self._prefer_ids(node_id) if node_id is not None else ()
        result = resolve_ref(self.service.entries(), self._lookups(),
                             self._prev_index(), ref, prefer)
        if strict and result.get("state") == STATE_AMBIGUOUS:
            result = {**result, "path": ""}
        return self._shape(result, strict)

    def resolve_many(self, refs: list[str], node_id: int | None = None) -> dict:
        """批量解析（前端水合用）：去重 + 逐条 resolve。"""
        entries = self.service.entries()
        lookups = self._lookups()
        prev = self._prev_index()
        prefer = self._prefer_ids(node_id) if node_id is not None else ()
        out: dict[str, dict] = {}
        for ref in refs:
            key = normalize_rel(ref)
            if not key or key in out:
                continue
            result = resolve_ref(entries, lookups, prev, ref, prefer)
            out[key] = self._shape(result, False)
        return {"items": out}

    def text_refs(self, att_id: str) -> list[dict]:
        """某附件被哪些笔记正文引用（补上「被引用清单」能力）。"""
        entry = self.service.index_by_id().get((att_id or "").strip())
        if not entry:
            return []
        # 同名附件不止一条时，路径目录段对不上就不能按文件名认（会算成别人的引用）
        loose = not self._name_ambiguous(entry_name(entry), entry)
        out: list[dict] = []
        for nid, text in self.content.all_texts().items():
            count = len(self._strict_hits(text, entry, loose=loose))
            if count:
                out.append({"node_id": nid, "count": count})
        out.sort(key=lambda r: r["node_id"])
        return out

    # ---------------- 改名同步 ----------------
    def preview_rename(self, att_id: str, new_name: str) -> dict:
        """改名前的预览：哪些笔记正文会改、改几处、跳过哪些（歧义 / 加密）。"""
        entry = self.service.index_by_id().get((att_id or "").strip())
        if not entry:
            return {"ok": False, "reason": "not_found"}
        new_name = (new_name or "").strip()
        if not new_name:
            return {"ok": False, "reason": "empty_name"}
        # 报给用户的名字必须是**落盘的那个**（消毒后），否则确认页写着 `a:b.jpg`、
        # 磁盘上是 `a_b.jpg`，用户以为改成功了、正文却是另一个名字。
        final = sanitize_folder_name(new_name)
        old_name = entry_name(entry)
        if final == old_name:
            return {"ok": True, "changed": 0, "total": 0, "affected": [], "skipped": [],
                    "name_taken": 0}
        return {**self._preview(entry, old_name, final), "name": final}

    def apply_sync(self, att_id: str, old_name: str, new_name: str,
                   old_rel: str = "") -> dict:
        """执行改名同步：改写严格命中本附件的正文引用。返回受影响节点与快照。

        **必须按改名前的状态扫**：调用时记录已经是新名字/新路径，拿现记录去匹配
        正文里的旧写法会一处都命不中——这正是「改完名正文全报附件不存在」的成因。
        old_rel 缺省时按当前路径把末段换回旧名反推（改名只动最后一段）。
        """
        entry = self.service.index_by_id().get((att_id or "").strip())
        if not entry:
            return {"changed": 0, "affected": [], "skipped": []}
        rel = normalize_rel(entry.get("relative_path"))
        old = {**entry, "original_name": old_name,
               "relative_path": old_rel or new_rel(rel, old_name)}
        plan = self._preview(old, old_name, new_name)
        if not plan.get("ok"):
            return {"changed": 0, "affected": [], "skipped": plan.get("skipped", [])}
        affected: list[dict] = []
        changed = 0
        # 新名字与库里另一条附件同名：裸名写法改成路径，别的笔记里才不会变歧义
        pathify = self._name_ambiguous(new_name, {"id": att_id})
        for item in plan["affected"]:
            nid = item["node_id"]
            before = self.content.get(nid)
            if not before:
                continue
            after = self._rewrite_text(before, old, new_name, pathify)
            if after == before:
                continue
            self.content.save(nid, after)
            changed += item["count"]
            affected.append({"node_id": nid, "count": item["count"], "snapshot": before})
        logger.info("附件改名同步：%s → %s，改写 %d 处 / %d 篇",
                    old_name, new_name, changed, len(affected))
        return {"changed": changed, "affected": affected,
                "skipped": plan.get("skipped", [])}

    # ---------------- 内部 ----------------
    def _prefer_ids(self, node_id: int) -> tuple:
        """当前笔记名下的附件 id（node_id + attachment_ids 双口径），裸名解析时优先。"""
        ids = {e.get("id") for e in self.service.entries() if e.get("node_id") == node_id}
        for node in self.store.nodes:
            if node.id == node_id:
                ids.update(node.attachment_ids or [])
        return tuple(ids)

    def _shape(self, result: dict, strict: bool) -> dict:
        return {
            "ref": result.get("ref", ""),
            "form": result.get("form", ""),
            "state": result.get("state", STATE_MISSING),
            "exists": bool(result.get("path")),
            "id": result.get("id", ""),
            "name": result.get("name", ""),
            "path": result.get("path", ""),
            "candidates": result.get("candidates", []),
            "ambiguous": bool(result.get("ambiguous")),
            "strict": strict,
        }

    def _strict_hits(self, text: str, entry: dict,
                     include_id: bool = True, loose: bool = True) -> list[tuple[str, str]]:
        """严格命中本附件的引用（id 精确、路径/名唯一）。include_id=False 时排除 id 形式——改名同步不动 id。"""
        hits: list[tuple[str, str]] = []
        for ref, form in scan_text_refs(text):
            if not ref_matches(ref, form, entry, loose):
                continue
            if form == "id" and not include_id:
                continue
            hits.append((ref, form))
        return hits

    def _preview(self, entry: dict, old_name: str, new_name: str) -> dict:
        """扫描全库明文正文，算出受影响清单 + 跳过清单（不含 id 形式，id 不需要改）。"""
        ambiguous = self._name_ambiguous(old_name, entry)
        affected: list[dict] = []
        skipped: list[dict] = []
        for nid, text in self.content.all_texts().items():
            count = len(self._strict_hits(text, entry, include_id=False))
            if not count:
                continue
            if ambiguous:
                skipped.append({"node_id": nid, "reason": "ambiguous", "count": count})
            else:
                affected.append({"node_id": nid, "count": count})
        for node in self.store.nodes:
            if node.is_encrypted:
                skipped.append({"node_id": node.id, "reason": "encrypted", "count": 0})
        total = sum(a["count"] for a in affected)
        # 新名字与库里别的附件同名：别人的裸名引用会因此变歧义（本次不改它们），要提前说
        taken = sum(1 for e in self.service.entries()
                    if e.get("id") != entry.get("id")
                    and entry_name(e).casefold() == new_name.casefold())
        return {"ok": True, "changed": total, "total": total,
                "affected": affected, "skipped": skipped, "name_taken": taken}

    def _name_ambiguous(self, name: str, entry: dict | None = None) -> bool:
        """裸名撞名：同名记录不止一条就跳过改写。entry 传**改名前的快照**——改名后
        库里旧名那条已变成新名，不把它算回来会误判成「唯一」，照着改会指错文件。"""
        mine = (entry or {}).get("id")
        hits = [e for e in self.service.entries()
                if entry_name(e).casefold() == name.casefold() and e.get("id") != mine]
        return len(hits) + (entry is not None) > 1

    def _rewrite_text(self, text: str, entry: dict, new_name: str,
                      pathify: bool = False) -> str:
        """改写一篇正文里的引用：id 形式不动；路径/裸名/尖括号形式改写为新名。

        entry 是**改名前的快照**（名字与路径都得按旧状态算）。
        pathify=True（新名字与库里另一条附件撞名）时，裸名/尖括号写成路径形式——
        裸名在别的笔记里会变成歧义，路径才唯一。
        """
        rel = normalize_rel(entry.get("relative_path"))
        ctx = {"old": entry_name(entry), "new": new_name, "rel": rel,
               "rel_new": new_rel(rel, new_name), "pathify": pathify}
        return replace_visible(text, ctx)
