"""已压台账：记下哪些附件压过，扫描时据此跳过，别对同一份原件反复推荐、反复压。

只存「附件 id → 原件指纹 + 结果摘要」，指纹与扫描缓存同口径（体积 + mtime_ns）：
原件被改动或被替换，旧标记自动失效；副本模式下副本被手动删掉，也当没压过。
这是可丢弃的派生物，删掉只是回到「可能重复压」，不影响附件索引与正文引用。

和 media_scan_cache 的区别：那个记「探测到了什么」，这个记「用户压过什么」，
所以压缩成功才写、换机器/删缓存后仍然有效（文件本身在 data/ 下）。
"""

from __future__ import annotations

import logging
import threading
from datetime import datetime
from pathlib import Path

from app.data.json_store import atomic_write, load_json

VERSION = 1

logger = logging.getLogger(__name__)


def signature(path) -> dict:
    """一条文件的轻量指纹：只 stat，不读文件头。"""
    st = Path(path).stat()
    return {"size": int(st.st_size), "mtime_ns": int(st.st_mtime_ns)}


class MediaDoneStore:
    """data/media_done.json 的读写器；扫描线程读、压缩线程写，共用一份。"""

    def __init__(self, path):
        self.path = Path(path)
        self._rows: dict = {}
        self._loaded = False
        self._stamp = None
        self._lock = threading.Lock()

    def get(self, att_id: str, sig: dict) -> dict | None:
        """指纹一致才算压过；不一致说明原件换了，顺手把那行剔掉（下次 record 落盘）。"""
        with self._lock:
            rows = self._sync()
            row = rows.get(att_id)
            if not isinstance(row, dict):
                return None
            if row.get("sig") != sig:
                rows.pop(att_id, None)
                return None
            if row.get("mode") != "replace" and not self._copy_ok(row):
                rows.pop(att_id, None)
                return None
            return row

    def hit(self, att_id: str, path) -> dict | None:
        """按当前文件指纹查一次；stat 不到就返回 None，让压缩流程自己去报错。"""
        try:
            sig = signature(path)
        except OSError:
            return None
        return self.get(att_id, sig)

    def lookup(self, att_id: str) -> dict | None:
        """不看指纹地取一行，给「用副本替换原件」报准确原因用。

        get() 会把过期行顺手剔掉，于是「没压过」和「副本被删了」都变成 None，
        用户看到的是同一句「没有记录」。这里保留原行，由 core 的 adopt_refusal
        分出到底是哪种情况。
        """
        with self._lock:
            row = self._sync().get(att_id)
            return dict(row) if isinstance(row, dict) else None

    def record(self, att_id: str, src, result: dict) -> None:
        """压缩成功后记一笔；写盘失败只记日志，不把已经成功的压缩判成失败。"""
        if not result.get("ok"):
            return
        row = self._entry(src, result)
        if row is None:
            return
        with self._lock:
            rows = self._sync()
            rows[att_id] = row
            self._save(rows)
            self._loaded = False                 # 让下一次 get 重新按文件校准

    @staticmethod
    def _entry(src, result: dict) -> dict | None:
        """把回执折成一行台账：替换模式指纹取产物（原件已被换掉），副本模式取原件。"""
        replaced = bool(result.get("replaced"))
        target = Path(result.get("path") or src) if replaced else Path(src)
        try:
            sig = signature(target)
        except OSError:
            return None
        return {
            "sig": sig,
            "before": int(result.get("before") or 0),
            "after": int(result.get("after") or 0),
            "mode": "replace" if replaced else "copy",
            "copy": "" if replaced else str(result.get("path") or ""),
            "at": datetime.now().strftime("%Y-%m-%d %H:%M"),
        }

    def _save(self, rows: dict) -> None:
        try:
            atomic_write(self.path, {"version": VERSION, "entries": rows},
                         backup_keep=0)
        except OSError:
            # 台账写不进去不该影响已经压好的文件：只是下次还会被推荐一次
            logger.warning("已压台账写入失败", exc_info=True)

    def _sync(self) -> dict:
        """文件被别的实例改写后必须重读，不然一直用第一次读到的旧表。

        判据是 mtime_ns + size：压缩线程写完是原子替换，这两个值必然会变。
        """
        try:
            st = self.path.stat()
            stamp = (st.st_mtime_ns, st.st_size)
        except OSError:
            stamp = None
        if not self._loaded or stamp != self._stamp:
            data = load_json(self.path, {}) or {}
            rows = data.get("entries") if isinstance(data, dict) else None
            ok = isinstance(data, dict) and data.get("version") == VERSION
            self._rows = rows if ok and isinstance(rows, dict) else {}
            self._loaded = True
            self._stamp = stamp
        return self._rows

    @staticmethod
    def _copy_ok(row: dict) -> bool:
        """副本被手动删掉就不再算「已压过」，否则这个附件永远压不了第二次。"""
        copy = str(row.get("copy") or "")
        return bool(copy) and Path(copy).is_file()
