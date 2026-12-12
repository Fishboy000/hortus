"""回收站域接口。只做校验 + 转发，不含业务规则（R4）。"""

from __future__ import annotations

from app.api.dto import as_int, envelope
from app.services.trash_service import TrashService


class TrashApi:
    def __init__(self, service: TrashService, attachments=None):
        self.service = service
        # 附件回收站（系统回收站里的附件）。缺省时列表退化成「没有附件」，
        # 而不是报错——回收站在非 Windows 上本来就没有可读的东西。
        self.attachments = attachments

    @envelope
    def list(self, params: dict) -> dict:
        """默认节点与附件一起返回；前端首屏只取节点，附件随后单独补。

        系统回收站扫描在 Windows 上要逐个读 `$I` 元数据，附件多了会明显拖慢
        打开面板。`nodes=False` / `attachments=False` 让同一接口能只取一侧，
        节点列表因此不必等附件扫描。
        """
        params = params or {}
        want_nodes = bool(params.get("nodes", True))
        want_attachments = bool(params.get("attachments", True))
        data = self.service.list_entries() if want_nodes else {"total": 0, "items": []}
        if want_attachments:
            data["attachments"] = (self.attachments.list_entries() if self.attachments
                                   else {"total": 0, "items": [], "supported": False})
        else:
            data["attachments"] = None
        return data

    @envelope
    def detail(self, params: dict) -> dict:
        return self.service.detail(as_int(params, "index"))

    @envelope
    def restore(self, params: dict) -> dict:
        return self.service.restore(as_int(params, "index"))

    @envelope
    def purge(self, params: dict) -> dict:
        return self.service.purge(as_int(params, "index"))

    @envelope
    def empty(self, params: dict) -> dict:
        return self.service.empty()

    # ---------------- 附件（系统回收站） ----------------
    @envelope
    def attachment_restore(self, params: dict) -> dict:
        key = str((params or {}).get("key") or "").strip()
        if not key:
            raise ValueError("缺少 key")
        return self.attachments.restore(key)

    @envelope
    def attachment_purge(self, params: dict) -> dict:
        key = str((params or {}).get("key") or "").strip()
        if not key:
            raise ValueError("缺少 key")
        return self.attachments.purge(key)

    @envelope
    def attachment_empty(self, params: dict) -> dict:
        return self.attachments.empty()
