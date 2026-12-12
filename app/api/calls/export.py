"""导出域 API 方法：右键菜单的节点导出、附件导出、选位置、打开目录。"""

from __future__ import annotations


class ExportCalls:
    def export_nodes(self, params: dict | None = None) -> dict:
        return self._export.export_nodes(params or {})

    def export_attachments(self, params: dict | None = None) -> dict:
        return self._export.export_attachments(params or {})

    def export_pick_dir(self, params: dict | None = None) -> dict:
        return self._export.export_pick_dir(params or {})

    def export_open_dir(self, params: dict | None = None) -> dict:
        return self._export.export_open_dir(params or {})
