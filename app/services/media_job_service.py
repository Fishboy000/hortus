"""媒体后台任务：扫描与压缩都丢线程池，接口立刻回 job_id，前端轮询进度。

重活不占用 API 线程，也不持整库锁；只有压缩落位、改记录那一小段会短暂加锁。
两种任务各一个单线程池：既不会并发编码把机器拖垮，也不会让一个坏文件把整个
服务线程堵死。任务状态在 data/media_jobs 的内存表里。
"""

from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor
from typing import NamedTuple

from app.core.media_compress import ScanOptions
from app.data.media_jobs import Registry

logger = logging.getLogger(__name__)


class JobDeps(NamedTuple):
    """装配层注入的协作者；用 NamedTuple 避免构造函数参数过长。"""

    probe: object
    compress: object
    cache: object
    lock: object
    renamer: object = None


class MediaJobService:
    """把慢操作变成「发起 + 轮询」两步。"""

    def __init__(self, deps: JobDeps, ttl: int = 600):
        self.deps = deps
        self.registry = Registry(ttl)
        self._scans = ThreadPoolExecutor(max_workers=1, thread_name_prefix="dg-media-scan")
        self._encodes = ThreadPoolExecutor(max_workers=1, thread_name_prefix="dg-media-enc")

    def start_scan(self, force: bool = False, entries: object = None,
                   limit: int = 200, mode: str = "quality") -> dict:
        job = self.registry.create("scan", total=len(entries) if entries else 0)
        req = ScanOptions(limit=limit, force=force, entries=entries,
                          mode=mode,
                          progress=self._scan_progress(job["id"]), cache=self.deps.cache)
        self._scans.submit(self._run_scan, job["id"], req)
        return {"job_id": job["id"], "kind": "scan", "state": "running"}

    def start_compress(self, att_id: str, replace: bool = False,
                       mode: str = "quality") -> dict:
        job = self.registry.create("compress", total=1)
        job = self.registry.patch(job["id"], phase="准备压缩")
        self._encodes.submit(self._run_compress, job["id"], att_id, replace, mode)
        return {"job_id": job["id"], "kind": "compress", "state": "running"}

    def start_adopt(self, att_id: str) -> dict:
        """拿已压副本替换原件：不编码，只搬文件；跨盘复制时也不该占住 API 线程。"""
        job = self.registry.create("adopt", total=1)
        job = self.registry.patch(job["id"], phase="准备替换")
        self._encodes.submit(self._run_adopt, job["id"], att_id)
        return {"job_id": job["id"], "kind": "adopt", "state": "running"}

    def status(self, job_id: str) -> dict:
        return self.registry.get(job_id)

    def _scan_progress(self, jid: str):
        """把探测回调压成进度字段。命中缓存也算推进，进度条就不会卡住。"""
        def report(done: int, total: int, hits: int, probed: int) -> None:
            percent = int(done * 100 / total) if total else 100
            self.registry.patch(jid, done=done, total=total, percent=min(percent, 99),
                                message=f"扫描 {done}/{total} · 复用缓存 {hits} · 重新判定 {probed}")
        return report

    def _run_scan(self, jid: str, opts: ScanOptions) -> None:
        try:
            result = self.deps.probe.scan(opts)
        except Exception as exc:                      # noqa: BLE001 - 后台异常必须落状态
            logger.warning("后台扫描失败：%s", exc, exc_info=True)
            self.registry.patch(jid, state="error", error=self._reason(exc), percent=100)
            return
        self.registry.patch(jid, state="done", phase="扫描完成", percent=100,
                            done=result.get("total", 0),
                            total=result.get("total", 0), message="", result=result)

    def _run_compress(self, jid: str, att_id: str, replace: bool,
                      mode: str = "quality") -> None:
        try:
            result = self.deps.compress.compress(
                att_id, replace=replace, progress=self._encode_progress(jid), mode=mode)
        except Exception as exc:                      # noqa: BLE001 - 同上
            logger.warning("后台压缩失败：%s", exc, exc_info=True)
            result = {"ok": False, "error": self._reason(exc)}
        self._finish(jid, result, "压缩失败")

    def _run_adopt(self, jid: str, att_id: str) -> None:
        try:
            result = self.deps.compress.adopt(
                att_id, progress=self._encode_progress(jid))
        except Exception as exc:                      # noqa: BLE001 - 传文件也可能抛
            logger.warning("后台替换失败：%s", exc, exc_info=True)
            result = {"ok": False, "error": self._reason(exc)}
        self._finish(jid, result, "替换失败")

    def _finish(self, jid: str, result: dict, fallback: str) -> None:
        """终态落库：成功带 result 给前端，失败把原因放到 error 上（前端读这个）。"""
        ok = bool(result.get("ok"))
        self.registry.patch(jid, state="done" if ok else "error", percent=100, phase="完成",
                            message="", result=result,
                            error="" if ok else (result.get("error") or fallback))

    def _encode_progress(self, jid: str):
        """压缩回调：阶段文字 + 百分比。Pillow 没有流进度，给阶段值即可。"""
        def report(percent: int, phase: str) -> None:
            self.registry.patch(jid, percent=max(0, min(percent, 99)), phase=phase,
                                message=f"{phase} · {percent}%")
        return report

    @staticmethod
    def _reason(exc: Exception) -> str:
        return f"{type(exc).__name__}：{exc}"[:160]
