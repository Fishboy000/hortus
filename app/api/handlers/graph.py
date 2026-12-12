"""知识图谱域接口。只做校验 + 转发，不含业务规则（R4）。"""

from __future__ import annotations

from app.api.dto import envelope
from app.services.graph_service import GraphService


class GraphApi:
    def __init__(self, service: GraphService):
        self.service = service

    @envelope
    def data(self, params: dict) -> dict:
        # 布尔参数就地取，不为它新增 dto 函数；缺参数走默认（含 folder、不含断链、不限星标）
        return self.service.build(
            include_folders=bool(params.get("include_folders", True)),
            include_dangling=bool(params.get("include_dangling", False)),
            starred_only=bool(params.get("starred_only", False)),
        )
