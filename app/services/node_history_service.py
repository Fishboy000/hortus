"""节点内容历史：门控写入、离开节点收口、版本浏览与恢复。

与整库 `.bak` 是两件事：这里按节点存「编辑过的内容版本」，用于溯源 / 回滚；
`.bak` 是断电或文件损坏后救整库的最后一道防线，不在本模块的范围里。

门控口径（用户拍板）：
  1. 与**上一版快照**相比累计改动 ≥ `history_min_chars`（默认 50，可调，0 = 关闭门控）；
  2. 离开节点时只要有改动就收口成一版，不设阈值，也不提供开关；
  3. 与上一版完全相同（sha256）不写。
首次编辑会先把「编辑前的正文」记为第 1 版，保证恢复链里一定有原文。

加密节点暂不记录：Fernet 密文每次保存都不同，无法在密文上算改动量；
而把明文或明文哈希写进历史都会削弱加密（v1 正是这么泄漏的）。
"""
from __future__ import annotations

import logging
import threading
from datetime import datetime, timedelta

from app.config import CONFIG
from app.core.clock import TIME_FMT, now_str
from app.data.node_history_store import NodeHistoryStore, digest
from app.errors import invalid_arg, not_found
from app.events import emit

logger = logging.getLogger(__name__)
MIN_CHARS_RANGE = (0, 500)
KEEP_RANGE = (5, 100)
REASONS = {"baseline": "编辑前", "threshold": "达到阈值",
           "leave": "离开节点", "before_restore": "恢复前"}


def changed_chars(a: str, b: str) -> int:
    """两版之间的「插入 + 删除」字符数：最长公共前后缀之外的部分。

    纯 O(n) 扫描，不用 difflib——自动保存每 800ms 一次，220k 字的长文也扛得住。
    分散在多处的小改会高估，但门控只需要一个稳定的下界，不需要精确编辑距离。
    """
    if a == b:
        return 0
    limit = min(len(a), len(b))
    head = 0
    while head < limit and a[head] == b[head]:
        head += 1
    tail = 0
    while tail < limit - head and a[len(a) - 1 - tail] == b[len(b) - 1 - tail]:
        tail += 1
    return (len(a) - head - tail) + (len(b) - head - tail)


def _clamp(value, low: int, high: int, fallback: int) -> int:
    try:
        return max(low, min(high, int(value)))
    except (TypeError, ValueError):
        return fallback


def _stamp(row: dict) -> str:
    return str(row.get("ts") or "")


def _fresh(row: dict, days: int) -> bool:
    try:
        at = datetime.strptime(_stamp(row), TIME_FMT)
    except ValueError:
        return True                     # 时间坏了就先留着，不擅自丢版本
    return at >= datetime.now() - timedelta(days=days)


class NodeHistoryService:
    def __init__(self, store: NodeHistoryStore, contents, settings_get):
        self.store = store
        self.contents = contents
        self.settings_get = settings_get       # 零参回调 → 当前 settings 字典
        self.nodes = None                      # 由 bootstrap 注入，避免 service 互引
        self._tail: dict[int, dict | None] = {}
        self._lock = threading.RLock()

    # ---------------- 读 ----------------
    def stats(self) -> dict:
        data = self.store.stats()
        conf = self._conf()
        latest = ""
        for nid in self.store.ids():
            row = self._last(nid)
            if row and _stamp(row) > latest:
                latest = _stamp(row)
        return {**data, "latest": latest, "dir": str(self.store.root),
                "min_chars": conf["min_chars"], "keep": conf["keep"],
                "keep_days": conf["days"]}

    def list_nodes(self) -> dict:
        """方法名不能叫 nodes：那已经被注入的 NodeRepo 占用了。"""
        items = []
        for nid in self.store.ids():
            row = self._last(nid)
            items.append({"id": nid, "name": self._name(nid),
                          "versions": self.store.count(nid),
                          "latest": _stamp(row) if row else "",
                          "bytes": self.store.bytes_of(nid)})
        items.sort(key=lambda x: x["latest"], reverse=True)
        return {"items": items}

    def versions(self, node_id: int) -> dict:
        rows = self.store.read(node_id)
        items = [_meta(row) for row in rows]
        items.reverse()
        return {"node_id": node_id, "name": self._name(node_id),
                "items": items, "encrypted": any(i["e"] for i in items)}

    def content(self, node_id: int, seq: int) -> dict:
        row = self._find(node_id, seq)
        if row.get("e"):
            raise invalid_arg("密文版本不可预览，请先解密该节点")
        return dict(row)

    # ---------------- 写 ----------------
    def observe(self, node_id: int, before, after) -> dict:
        """每次 `save_content` 后调用：先补编辑前基线，再按累计改动量门控。"""
        if after[1]:
            return {"written": False, "reason": "encrypted"}
        conf = self._conf()
        if not self._ensure_baseline(node_id, before, after):
            return {"written": False, "reason": "unchanged"}
        last = self._last(node_id)
        if last.get("h") == digest(after[0]):
            return {"written": False, "reason": "unchanged"}
        delta = changed_chars(str(last.get("c") or ""), after[0])
        if conf["min_chars"] and delta < conf["min_chars"]:
            return {"written": False, "reason": "below_threshold", "delta": delta}
        return self._write(node_id, after, "threshold")

    def _ensure_baseline(self, node_id: int, before, after) -> bool:
        """第一次编辑先把「编辑前的正文」留成第 1 版，恢复链里才有原文。"""
        if self._last(node_id) is not None:
            return True
        if before[0] == after[0]:
            return False
        self._write(node_id, before, "baseline")
        return True

    def flush(self, node_id: int) -> dict:
        """离开节点收口：与上一版不同就写一版，不看阈值。"""
        record = self.contents.get_record(node_id)
        if record[1]:
            return {"written": False, "reason": "encrypted"}
        last = self._last(node_id)
        if last is None:
            return {"written": False, "reason": "no_baseline"}
        if last.get("h") == digest(record[0]):
            return {"written": False, "reason": "unchanged"}
        return self._write(node_id, record, "leave")

    def restore(self, node_id: int, seq: int) -> dict:
        row = self._find(node_id, seq)
        if row.get("e"):
            raise invalid_arg("密文版本不可直接恢复，请先解密该节点")
        node = self.nodes.get(node_id) if self.nodes else None
        if node is None:
            raise not_found("节点", node_id)
        if node.is_encrypted:
            raise invalid_arg("节点已加密，历史版本不可直接恢复")
        current = self.contents.get_record(node_id)
        self._write(node_id, current, "before_restore")
        self.contents.save(node_id, str(row.get("c") or ""), encrypted=False)
        self.nodes.update(node_id, {})
        emit("node:updated", {"id": node_id})
        logger.info("节点 %s 已恢复到历史版本 %s", node_id, seq)
        return {"node_id": node_id, "seq": seq,
                "backup_seq": (self._last(node_id) or {}).get("seq")}

    def delete(self, node_id: int, seq: int) -> dict:
        rows = self.store.read(node_id)
        kept = [r for r in rows if int(r.get("seq", 0)) != seq]
        if len(kept) == len(rows):
            raise not_found("历史版本", seq)
        self.store.rewrite(node_id, kept)
        self._tail.pop(node_id, None)
        return {"node_id": node_id, "seq": seq, "remaining": len(kept)}

    def clear(self, node_id: int | None = None) -> dict:
        if node_id is None:
            removed = self.store.clear()
            self._tail.clear()
        else:
            self.store.remove(node_id)
            self._tail.pop(node_id, None)
            removed = 1
        return {"removed_nodes": removed}

    def guard(self, payload: dict) -> None:
        """节点被加密时立刻抹掉它的历史：那是加密前留下的明文，不能继续躺在盘上。

        挂在 `node:updated` 上（加解密与每次正文保存都会发），只对 `is_encrypted`
        为真且带 id 的那一次动手；加密节点本来就不写历史，所以这里删的一定是旧明文。
        """
        nid = payload.get("id")
        if not isinstance(nid, int) or self.nodes is None:
            return
        try:
            encrypted = self.nodes.get(nid).is_encrypted
        except Exception:                     # noqa: BLE001 - 节点刚被删，无需处理
            return
        if encrypted:
            self.store.remove(nid)
            self._tail.pop(nid, None)

    # ---------------- 内部 ----------------
    def _conf(self) -> dict:
        stored = self.settings_get() or {}
        return {
            "min_chars": _clamp(stored.get("history_min_chars"),
                                *MIN_CHARS_RANGE, CONFIG["history_min_chars"]),
            "keep": _clamp(stored.get("history_keep"),
                           *KEEP_RANGE, CONFIG["history_keep"]),
            "days": int(CONFIG["history_keep_days"]),
        }

    def _write(self, node_id: int, record, reason: str) -> dict:
        text = str(record[0])
        entry = {"ts": now_str(), "c": text, "e": 1 if record[1] else 0,
                 "h": digest(text), "chars": len(text), "reason": reason}
        with self._lock:
            row = self.store.append(node_id, entry)
            self._tail[node_id] = row
            self._prune(node_id, self._conf(), int(row["seq"]))
        return {"written": True, "reason": reason, "seq": row["seq"],
                "chars": len(text)}

    def _prune(self, node_id: int, conf: dict, seq: int) -> None:
        """只在版本数涨到上限两倍时整轮一次，避免每次自动保存都重读长文。"""
        if seq < conf["keep"] * 2:
            return
        rows = self.store.read(node_id)
        kept = [r for r in rows if _fresh(r, conf["days"])][-conf["keep"]:]
        if len(kept) == len(rows):
            return
        self.store.rewrite(node_id, kept)
        self._tail[node_id] = kept[-1] if kept else None

    def _last(self, node_id: int) -> dict | None:
        if node_id not in self._tail:
            self._tail[node_id] = self.store.last(node_id)
        return self._tail[node_id]

    def _find(self, node_id: int, seq: int) -> dict:
        for row in self.store.read(node_id):
            if int(row.get("seq", 0)) == seq:
                return row
        raise not_found("历史版本", seq)

    def _name(self, node_id: int) -> str:
        if self.nodes is None:
            return f"节点 {node_id}"
        try:
            return self.nodes.get(node_id).name
        except Exception:                     # noqa: BLE001 - 已删节点只显示编号
            return f"（已删除 {node_id}）"


def _meta(row: dict) -> dict:
    return {"seq": int(row.get("seq", 0)), "ts": _stamp(row),
            "chars": int(row.get("chars") or len(str(row.get("c") or ""))),
            "reason": REASONS.get(str(row.get("reason") or ""), "历史版本"),
            "reason_key": str(row.get("reason") or ""),
            "e": int(row.get("e") or 0), "h": str(row.get("h") or ""),
            "bytes": len(str(row.get("c") or "").encode("utf-8"))}
