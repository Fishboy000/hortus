"""节点内容历史接口。只做校验 + 转发（R4），门控与存储规则全在 service。"""
from __future__ import annotations

from app.api.dto import as_int, envelope
from app.services.node_history_service import NodeHistoryService


class HistoryApi:
    def __init__(self, service: NodeHistoryService):
        self.service = service

    @envelope
    def stats(self, params: dict) -> dict:
        return self.service.stats()

    @envelope
    def nodes(self, params: dict) -> dict:
        return self.service.list_nodes()

    @envelope
    def versions(self, params: dict) -> dict:
        return self.service.versions(as_int(params, "id"))

    @envelope
    def content(self, params: dict) -> dict:
        return self.service.content(as_int(params, "id"), as_int(params, "seq"))

    @envelope
    def flush(self, params: dict) -> dict:
        return self.service.flush(as_int(params, "id"))

    @envelope
    def restore(self, params: dict) -> dict:
        return self.service.restore(as_int(params, "id"), as_int(params, "seq"))

    @envelope
    def delete(self, params: dict) -> dict:
        return self.service.delete(as_int(params, "id"), as_int(params, "seq"))

    @envelope
    def clear(self, params: dict) -> dict:
        return self.service.clear(as_int(params, "id", required=False))
