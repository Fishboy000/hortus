"""设置域接口。只做校验 + 转发，不含业务规则（R4）。"""

from __future__ import annotations

from app.api.dto import envelope
from app.services.settings_service import SettingsService


class SettingsApi:
    def __init__(self, service: SettingsService):
        self.service = service

    @envelope
    def get(self, params: dict) -> dict:
        return self.service.read()

    @envelope
    def update(self, params: dict) -> dict:
        return self.service.update(params.get("patch"))
