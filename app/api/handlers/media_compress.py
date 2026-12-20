"""媒体压缩域接口：只做校验 + 转发，业务在 services。R4。

同步 scan/run 保留给旧调用方；页面走 *_start + job 两步，慢活不占 API 线程。
"""

from __future__ import annotations

from app.api.dto import as_int, as_str, envelope
from app.core.media_compress import ScanItem, ScanOptions, mode_of
from app.services.media_compress_service import MediaCompressService
from app.services.media_probe_service import MediaProbeService


def _mode(params: dict) -> str:
    """档位在边界就归一：认不出的值回默认档，后面 service / 缓存放心用。"""
    return mode_of(as_str(params, "mode")).key


class MediaCompressApi:
    def __init__(self, probe: MediaProbeService, compress: MediaCompressService):
        self.probe = probe
        self.compress = compress
        self.jobs = None

    def bind_jobs(self, jobs) -> None:
        """装配层挂后台任务服务；不挂时同步接口仍可用。"""
        self.jobs = jobs

    @envelope
    def scan(self, params: dict) -> dict:
        limit = as_int(params, "limit", required=False) or 200
        return self.probe.scan(ScanOptions(limit=limit, mode=_mode(params)))

    @envelope
    def scan_start(self, params: dict) -> dict:
        self.probe.attachments.refresh()
        attachments = self.probe.attachments
        entries = [ScanItem(e, *attachments.file_for(str(e.get("id") or "")))
                   for e in attachments.entries()]
        force = bool(params.get("force"))
        return self.jobs.start_scan(force=force, entries=entries, mode=_mode(params))

    @envelope
    def detail(self, params: dict) -> dict:
        return self.probe.detail(as_str(params, "id"), _mode(params))

    @envelope
    def run(self, params: dict) -> dict:
        return self.compress.compress(as_str(params, "id"),
                                      replace=bool(params.get("replace")),
                                      mode=_mode(params))

    @envelope
    def compress_start(self, params: dict) -> dict:
        return self.jobs.start_compress(as_str(params, "id"),
                                        replace=bool(params.get("replace")),
                                        mode=_mode(params))

    @envelope
    def adopt_start(self, params: dict) -> dict:
        """用已压副本替换原件：走后台任务，跨盘复制也不占 API 线程。"""
        return self.jobs.start_adopt(as_str(params, "id"))

    @envelope
    def reveal_copy(self, params: dict) -> dict:
        """在文件管理器里选中副本：副本在 data/compressed/，不该让用户自己翻。"""
        return self.compress.reveal_copy(as_str(params, "id"))

    @envelope
    def job(self, params: dict) -> dict:
        return self.jobs.status(as_str(params, "job_id"))
