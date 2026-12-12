"""导出接口。只做参数校验与转发，路径规则、文件复制都在 ExportService。

文件夹选择器由装配层注入：api 层禁止反向 import platform（分层红线）。
"""

from __future__ import annotations

from app.api.dto import as_list, as_str, envelope
from app.services.export_service import ExportService


class ExportApi:
    def __init__(self, service: ExportService, folder_picker=None):
        self.service = service
        self.folder_picker = folder_picker

    @envelope
    def export_nodes(self, params: dict) -> dict:
        return self.service.export_nodes(as_list(params, "ids"), as_str(params, "dest"))

    @envelope
    def export_attachments(self, params: dict) -> dict:
        return self.service.export_attachments(
            as_list(params, "ids"), as_str(params, "dest"))

    @envelope
    def export_pick_dir(self, params: dict) -> dict:
        if self.folder_picker is None:
            return {"path": "", "cancel": True}
        initial = as_str(params, "initial") or str(self.service.default_dir)
        path = self.folder_picker(as_str(params, "title", "选择导出位置"), initial)
        return {"path": path or "", "cancel": not bool(path)}

    @envelope
    def export_open_dir(self, params: dict) -> dict:
        return self.service.open_dir(as_str(params, "path"))
