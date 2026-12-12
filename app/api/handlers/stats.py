"""知识库统计接口。只做转发，不含聚合规则（R4）。"""

from __future__ import annotations

from app.api.dto import envelope
from app.services.stats_service import StatsService


class StatsApi:
    def __init__(self, service: StatsService):
        self.service = service

    @envelope
    def kb(self, params: dict) -> dict:
        return self.service.kb()
