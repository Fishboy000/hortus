"""登录域接口。只做校验 + 转发，不含业务规则（R4）。

密码比对必须留在 Python：前端只拿 accepted 布尔值，永远拿不到正确口令。
"""

from __future__ import annotations

from app.api.dto import envelope
from app.services.auth_service import AuthService


class AuthApi:
    def __init__(self, service: AuthService):
        self.service = service

    @envelope
    def check(self, params: dict) -> dict:
        return self.service.check(params.get("password"))

    @envelope
    def background(self, params: dict) -> dict:
        return self.service.background()

    @envelope
    def status(self, params: dict) -> dict:
        return self.service.status()

    @envelope
    def change_password(self, params: dict) -> dict:
        return self.service.change_password(
            params.get("old_password"), params.get("new_password"))

    @envelope
    def set_background(self, params: dict) -> dict:
        return self.service.set_background(params.get("path"))

    @envelope
    def set_disabled(self, params: dict) -> dict:
        return self.service.set_disabled(params.get("disabled"))
