"""手机 ↔ 电脑互联同步（局域网）与云端同步（WebDAV 加密中转）接口：只做参数转发与统一信封。"""

from __future__ import annotations

from app.api.dto import as_bool, as_int, as_str, envelope
from app.errors import AppError, NOT_IMPLEMENTED
from app.services.sync_service import SyncService


class SyncApi:
    def __init__(self, service: SyncService, cloud=None):
        self.service = service
        self.cloud = cloud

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

    # ---------------- 云端同步（WebDAV 加密中转） ----------------
    def _cloud_service(self):
        if self.cloud is None:
            raise AppError(NOT_IMPLEMENTED, "云端同步服务未装配")
        return self.cloud

    @envelope
    def cloud_status(self, params: dict) -> dict:
        return self._cloud_service().status()

    @envelope
    def cloud_configure(self, params: dict) -> dict:
        fields = {key: as_str(params, key, "") for key in ("url", "user", "password", "passphrase")}
        return self._cloud_service().configure(fields)

    @envelope
    def cloud_sync(self, params: dict) -> dict:
        return self._cloud_service().sync()

    @envelope
    def cloud_auto(self, params: dict) -> dict:
        return self._cloud_service().auto_sync(force=as_bool(params, "force", False))

    @envelope
    def cloud_check(self, params: dict) -> dict:
        return self._cloud_service().pull_if_changed()

    @envelope
    def cloud_set_delay(self, params: dict) -> dict:
        return self._cloud_service().set_delay(as_int(params, "minutes"))
