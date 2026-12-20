"""加密域接口。只做校验 + 转发，口令比对与密钥派生全部留在 service（R4）。

前端永远拿不到主密码、数据密钥或派生出的 KEK；这里的返回值只有状态和布尔式结果。
"""

from __future__ import annotations

from app.api.dto import as_int, as_str, envelope
from app.services.encryption_service import EncryptionService


class EncryptionApi:
    def __init__(self, service: EncryptionService):
        self.service = service

    @envelope
    def status(self, params: dict) -> dict:
        return self.service.status()

    @envelope
    def setup(self, params: dict) -> dict:
        return self.service.setup(as_str(params, "password"),
                                  hint=as_str(params, "hint"),
                                  with_recovery=bool(params.get("recovery")))

    @envelope
    def unlock(self, params: dict) -> dict:
        return self.service.unlock(as_str(params, "password"))

    @envelope
    def unlock_recovery(self, params: dict) -> dict:
        return self.service.unlock_recovery(as_str(params, "code"))

    @envelope
    def reset(self, params: dict) -> dict:
        return self.service.reset_password(as_str(params, "new"))

    @envelope
    def new_recovery(self, params: dict) -> dict:
        return self.service.new_recovery()

    @envelope
    def discard_unused(self, params: dict) -> dict:
        return self.service.discard_unused()

    @envelope
    def set_hint(self, params: dict) -> dict:
        return self.service.set_hint(as_str(params, "hint"))

    @envelope
    def lock(self, params: dict) -> dict:
        return self.service.lock()

    @envelope
    def change(self, params: dict) -> dict:
        return self.service.change_password(
            old_password=as_str(params, "old"), new_password=as_str(params, "new"))

    @envelope
    def encrypt_node(self, params: dict) -> dict:
        return self.service.encrypt_node(as_int(params, "id"))

    @envelope
    def decrypt_node(self, params: dict) -> dict:
        return self.service.decrypt_node(as_int(params, "id"))
