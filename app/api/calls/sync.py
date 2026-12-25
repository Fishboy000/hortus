"""互联同步：API 方法按域拆在这里，Api 只负责拼装。"""

from __future__ import annotations


class SyncCalls:
    def sync_status(self, params: dict | None = None) -> dict:
        return self._sync.status(params or {})

    def sync_enable(self, params: dict | None = None) -> dict:
        return self._sync.enable(params or {})

    def sync_new_code(self, params: dict | None = None) -> dict:
        return self._sync.new_code(params or {})

    def sync_pull(self, params: dict | None = None) -> dict:
        return self._sync.pull(params or {})

    def sync_auto(self, params: dict | None = None) -> dict:
        return self._sync.auto(params or {})

    # ---- 云端同步（WebDAV 加密中转） ----
    def cloud_status(self, params: dict | None = None) -> dict:
        return self._sync.cloud_status(params or {})

    def cloud_configure(self, params: dict | None = None) -> dict:
        return self._sync.cloud_configure(params or {})

    def cloud_sync(self, params: dict | None = None) -> dict:
        return self._sync.cloud_sync(params or {})

    def cloud_auto(self, params: dict | None = None) -> dict:
        return self._sync.cloud_auto(params or {})

    def cloud_check(self, params: dict | None = None) -> dict:
        return self._sync.cloud_check(params or {})

    def cloud_set_delay(self, params: dict | None = None) -> dict:
        return self._sync.cloud_set_delay(params or {})
