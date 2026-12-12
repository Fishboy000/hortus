"""园丁接口的扁平方法名（前端 window.Garden.api.call('ai_xxx')）。"""

from __future__ import annotations


class AiCalls:
    def ai_status(self, params: dict | None = None) -> dict:
        return self._ai.status(params or {})

    def ai_balance(self, params: dict | None = None) -> dict:
        return self._ai.balance(params or {})

    def ai_chat_start(self, params: dict | None = None) -> dict:
        return self._ai.chat_start(params or {})

    def ai_job(self, params: dict | None = None) -> dict:
        return self._ai.job(params or {})

    def ai_history(self, params: dict | None = None) -> dict:
        return self._ai.history(params or {})

    def ai_session_new(self, params: dict | None = None) -> dict:
        return self._ai.session_new(params or {})

    def ai_session_list(self, params: dict | None = None) -> dict:
        return self._ai.session_list(params or {})

    def ai_session_archive(self, params: dict | None = None) -> dict:
        return self._ai.session_archive(params or {})

    def ai_session_restore(self, params: dict | None = None) -> dict:
        return self._ai.session_restore(params or {})

    def ai_session_delete(self, params: dict | None = None) -> dict:
        return self._ai.session_delete(params or {})

    def ai_session_rename(self, params: dict | None = None) -> dict:
        return self._ai.session_rename(params or {})

    def ai_history_clear(self, params: dict | None = None) -> dict:
        return self._ai.history_clear(params or {})

    def ai_config_get(self, params: dict | None = None) -> dict:
        return self._ai.config_get(params or {})

    def ai_config_set(self, params: dict | None = None) -> dict:
        return self._ai.config_set(params or {})

    def ai_plan_detail(self, params: dict | None = None) -> dict:
        return self._ai.plan_detail(params or {})

    def ai_plan_exec(self, params: dict | None = None) -> dict:
        return self._ai.plan_exec(params or {})

    def ai_plan_undo(self, params: dict | None = None) -> dict:
        return self._ai.plan_undo(params or {})

    def ai_plan_drop(self, params: dict | None = None) -> dict:
        return self._ai.plan_drop(params or {})
