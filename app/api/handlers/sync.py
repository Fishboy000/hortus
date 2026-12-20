"""手机 ↔ 电脑互联同步接口：只做参数转发与统一信封。"""

from __future__ import annotations

from app.api.dto import as_bool, as_str, envelope
from app.services.sync_service import SyncService


class SyncApi:
    def __init__(self, service: SyncService):
        self.service = service

    @envelope
    def status(self, params: dict) -> dict:
        return self.service.status()

    @envelope
    def enable(self, params: dict) -> dict:
        return self.service.set_enabled(as_bool(params, "on", True))

    @envelope
    def new_code(self, params: dict) -> dict:
        return self.service.regenerate_code()

    @envelope
    def pull(self, params: dict) -> dict:
        return self.service.pull(as_str(params, "address", ""), as_str(params, "code", ""))

    @envelope
    def auto(self, params: dict) -> dict:
        return self.service.auto_pull(force=as_bool(params, "force", False))
