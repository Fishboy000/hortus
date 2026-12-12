"""漫游域接口。只做转发，不含业务规则（R4）。"""

from __future__ import annotations

from app.api.dto import as_list, envelope
from app.services.wander_service import WanderService


class WanderApi:
    def __init__(self, service: WanderService):
        self.service = service

    @envelope
    def next(self, params: dict) -> dict:
        # 前端拿到 id 后自己跳转；历史在 service 里随选定一并记下
        return self.service.next()

    @envelope
    def scope(self, params: dict) -> dict:
        return self.service.scope()

    @envelope
    def scope_set(self, params: dict) -> dict:
        return self.service.set_scope(as_list(params, "ids"))
