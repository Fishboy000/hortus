"""媒体扫描缓存：stat 指纹 → 上次探测结果，文件没变就不重复跑 ffmpeg。

缓存只放在 data/ 下，是可丢弃的派生物（删掉后下轮全量重建）。写入复用 json_store
的原子写；不进备份白名单，也不碰 garden.json。指纹口径沿用附件索引的四元组思路，
但这里额外带上文件名与相对路径，改了归属/改名也算变化。
"""

from __future__ import annotations

from pathlib import Path

from app.data.json_store import atomic_write, load_json

VERSION = 1


def signature(path: Path, entry: dict) -> dict:
    """一条附件的轻量指纹：只 stat，不读文件头。"""
    st = path.stat()
    return {
        "size": int(st.st_size),
        "mtime_ns": int(st.st_mtime_ns),
        "name": str(entry.get("original_name") or ""),
        "rel": str(entry.get("relative_path") or ""),
    }


class MediaScanCache:
    """一次扫描过程的读写器。begin() 之后只保留本轮见过的 id。"""

    def __init__(self, path: Path):
        self.path = Path(path)
        self.entries: dict = {}
        self.seen: set[str] = set()

    def begin(self) -> dict:
        """开一轮：读旧缓存并清空 seen。版本不符/损坏都当没有缓存。"""
        self.seen = set()
        data = load_json(self.path, {}) or {}
        if not isinstance(data, dict) or data.get("version") != VERSION:
            self.entries = {}
            return {}
        stored = data.get("entries")
        self.entries = stored if isinstance(stored, dict) else {}
        return self.entries

    def get(self, att_id: str, sig: dict) -> dict | None:
        """指纹一致才给旧结果；不一致返回 None 让调用方重新探测。"""
        item = self.entries.get(att_id)
        if not isinstance(item, dict):
            return None
        row = item.get("row")
        return row if item.get("sig") == sig and isinstance(row, dict) else None

    def put(self, att_id: str, sig: dict, row: dict) -> None:
        """记一条新结果。seen 决定 save 时谁留下。"""
        self.entries[att_id] = {"sig": sig, "row": row}
        self.seen.add(att_id)

    def hit(self, att_id: str) -> None:
        """命中旧结果也要标记，否则增量扫描会把没变的文件从缓存里剔掉。"""
        self.seen.add(att_id)

    def save(self) -> None:
        """只写本轮见过的 id，顺手淘汰已删除的附件。"""
        kept = {k: v for k, v in self.entries.items() if k in self.seen}
        atomic_write(self.path, {"version": VERSION, "entries": kept}, backup_keep=0)
        self.entries = kept
