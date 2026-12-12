"""UI 状态域接口。只做转发，不含业务规则（R4）。"""

from __future__ import annotations

from app.api.dto import envelope
from app.services.ui_state_service import UiStateService


class UiStateApi:
    def __init__(self, service: UiStateService):
        self.service = service

    @envelope
    def get(self, params: dict) -> dict:
        return self.service.read()

    @envelope
    def update(self, params: dict) -> dict:
        return self.service.update(params.get("patch"))
