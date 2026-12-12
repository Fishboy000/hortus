"""桌宠接口的扁平方法名（前端 window.Garden.api.call('pet_chat_start')）。

跟园丁分开命名：桌宠不建会话、不写流水、不跑工具，混进 ai_* 会让人以为两者同源。
"""

from __future__ import annotations


class PetChatCalls:
    def pet_chat_start(self, params: dict | None = None) -> dict:
        return self._petchat.start(params or {})

    def pet_chat_job(self, params: dict | None = None) -> dict:
        return self._petchat.job(params or {})
