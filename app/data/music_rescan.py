"""曲库重扫的编排：并发闸门、进度状态、统计与落盘。

从 MusicService 拆出来（那边已贴 400 行红线）。遍历与增量复用在
`app/data/music_scan.py`（纯函数、无锁），这里只回答四件事：
什么时候允许扫、扫的时候进度怎么报、扫完怎么写回、并发点按怎么处理。

写回走 MusicStore.transaction：扫描本身不在事务里（可能几十秒），只在最后
「读最新 → 换 tracks → 写」这一小段落锁，因此扫的时候收藏 / 建歌单不会丢。
"""

from __future__ import annotations

import logging
import threading
import time

from app.core.music_rules import clean_track
from app.data.music_scan import scan_dirs

logger = logging.getLogger(__name__)


def _blank_state() -> dict:
    return {"running": False, "done": 0, "total": 0, "phase": "idle",
            "started_at": 0.0, "elapsed": 0.0, "tracks": 0, "reused": 0,
            "added": 0, "removed": 0, "skipped_dirs": 0, "error": ""}


class MusicScanRunner:
    def __init__(self, store):
        self.store = store
        self._lock = threading.Lock()
        self._state = _blank_state()

    def status(self) -> dict:
        """进度快照。前端轮询它画进度条，不参与业务判断。"""
        return {"status": dict(self._state)}

    def _progress(self, done: int, total: int) -> None:
        started = self._state["started_at"] or time.monotonic()
        self._state.update({"done": done, "total": total,
                            "elapsed": round(time.monotonic() - started, 2)})

    def rescan(self) -> dict:
        """同步返回（调用方等这一次扫描），但只在自身闸门上排队。

        不持有 Api 的整库锁：2 万首扫一分钟，抱着那把锁等于把笔记保存一起冻住。
        并发点按「重新扫描」时第二次直接返回当前进度，不叠一次全盘遍历。
        """
        if not self._lock.acquire(blocking=False):
            return {"started": False, **self.status()}
        started = time.monotonic()
        try:
            data = self.store.read()
            dirs = list(data["dirs"])
            previous = list(data["tracks"])
            self._state = {**_blank_state(), "running": True, "phase": "scan",
                           "total": len(previous), "tracks": len(previous),
                           "started_at": started}
            stats: dict = {}
            rows, skipped = scan_dirs(dirs, previous=previous,
                                      progress=self._progress, stats=stats)
            clean = [item for item in (clean_track(row) for row in rows)
                     if item is not None]
            with self.store.transaction() as fresh:
                # 扫描期间可能有人把目录摘了：只收仍在登记目录里的行，别把死路径写回去。
                allowed = set(fresh["dirs"])
                clean = [t for t in clean if t["dir"] in allowed]
                fresh["tracks"] = clean
            elapsed = time.monotonic() - started
            self._state.update({
                "running": False, "phase": "idle", "done": len(clean),
                "total": len(clean), "elapsed": round(elapsed, 2),
                "tracks": len(clean), "reused": stats.get("reused", 0),
                "added": stats.get("added", 0), "removed": stats.get("removed", 0),
                "skipped_dirs": skipped})
            return {"started": True, "tracks": len(clean), "skipped_dirs": skipped,
                    "dirs": len(dirs), "reused": stats.get("reused", 0),
                    "added": stats.get("added", 0), "removed": stats.get("removed", 0),
                    "elapsed": round(elapsed, 2), **self.status()}
        except Exception as exc:
            self._state.update({"running": False, "phase": "idle",
                                "error": str(exc)})
            raise
        finally:
            self._lock.release()
