"""引用域接口。只做校验 + 转发，不含业务规则（R4）。"""

from __future__ import annotations

from app.api.dto import as_int, envelope
from app.services.reference_service import ReferenceService


class ReferenceApi:
    def __init__(self, service: ReferenceService):
        self.service = service

    @envelope
    def backlinks(self, params: dict) -> dict:
        return self.service.backlinks(as_int(params, "id"))

    @envelope
    def outlinks(self, params: dict) -> dict:
        return self.service.outlinks(as_int(params, "id"))

    @envelope
    def dangling(self, params: dict) -> dict:
        return self.service.dangling(as_int(params, "limit", required=False) or 100)

    @envelope
    def stats(self, params: dict) -> dict:
        return self.service.stats()

    @envelope
    def add(self, params: dict) -> dict:
        return self.service.add_reference(
            as_int(params, "source_id"), as_int(params, "target_id"))

    @envelope
    def remove(self, params: dict) -> dict:
        return self.service.remove_reference(
            as_int(params, "source_id"), as_int(params, "target_id"))
