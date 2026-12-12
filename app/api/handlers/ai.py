"""园丁接口：状态、配置、对话任务、计划执行与撤销。只校验入参 + 转发（R4）。"""

from __future__ import annotations

from app.api.dto import as_int, as_list, as_str, envelope
from app.core.agent import (DEFAULT_AGENT, PROFILES, profile_brief,
                            public_profile, profile_of)
from app.core.gardener_plan_brief import plan_brief
from app.errors import AI_NOT_CONFIGURED, AI_PLAN_NOT_FOUND, AppError
from app.services.ai_service import AIService
from app.services.gardener_service import GardenerService
from app.services.gardener_runner import GardenerRunner


class AiApi:
    def __init__(self, ai: AIService, gardener: GardenerService,
                 runner: GardenerRunner):
        self.ai = ai
        self.gardener = gardener
        self.runner = runner

    @envelope
    def status(self, params: dict) -> dict:
        agent = profile_of(as_str(params, "agent_id", ""))
        return {"agent": public_profile(agent),
                "agents": [profile_brief(p) for p in PROFILES.values()],
                "default_agent": DEFAULT_AGENT,
                "model": self.ai.status(),
                "plans": [plan_brief(p) for p in self.gardener.recent_plans()
                          if p.get("agent_id") == agent.id]}

    @envelope
    def balance(self, params: dict) -> dict:
        # 桌宠「报余额」用：只读查询，带 60s 缓存（见 AiBalance）。
        # balance 由 Api.__init__ 从 Handlers 补挂（4 参数钩子装不下，见 bridge.py）。
        bal = getattr(self, "balance_svc", None)
        if bal is None:
            raise AppError(AI_NOT_CONFIGURED, "余额服务未装配", "")
        return bal.get()

    @envelope
    def chat_start(self, params: dict) -> dict:
        scope = params.get("scope") if isinstance(params.get("scope"), dict) else {}
        spot = {"at": as_int(params, "at", required=False) or 0}
        if isinstance(params.get("board"), dict):
            spot["board"] = params["board"]       # 只读快照，和 at 一样只描述位置
        sid = as_str(params, "session_id", "")
        if sid:
            spot["session_id"] = sid         # 老前端不传，AIService 保持旧行为
        return self.ai.start(agent_id=as_str(params, "agent_id", ""),
                             text=as_str(params, "text"), scope=scope, spot=spot)

    @envelope
    def job(self, params: dict) -> dict:
        return self.ai.job(as_str(params, "job_id"))

    @envelope
    def history(self, params: dict) -> list[dict]:
        limit = as_int(params, "limit", required=False)
        sid = as_str(params, "session_id", "")
        if sid:
            return self.ai.history(limit or 0, as_str(params, "agent_id", ""), sid)
        return self.ai.history(limit or 0, as_str(params, "agent_id", ""))

    @envelope
    def session_new(self, params: dict) -> dict:
        return self.ai.new_session(as_str(params, "agent_id", ""))

    @envelope
    def session_list(self, params: dict) -> dict:
        return self.ai.session_list(as_str(params, "keyword", ""))

    @envelope
    def session_rename(self, params: dict) -> dict:
        return self.ai.session_rename(as_str(params, "session_id", ""),
                                      as_str(params, "title", ""))

    @envelope
    def session_archive(self, params: dict) -> dict:
        return self.ai.session_archive(as_str(params, "session_id", ""))

    @envelope
    def session_restore(self, params: dict) -> dict:
        return self.ai.session_restore(as_str(params, "session_id", ""))

    @envelope
    def session_delete(self, params: dict) -> dict:
        raw = params.get("archived")
        # 不能 bool()：字符串 "false" 会被当成真，把归档区误删。
        archived = raw is True or (isinstance(raw, str)
                                   and raw.strip().lower() in ("true", "1"))
        return self.ai.session_delete(as_str(params, "session_id", ""), archived)

    @envelope
    def history_clear(self, params: dict) -> dict:
        return self.ai.clear_history(as_str(params, "agent_id", ""))

    @envelope
    def config_get(self, params: dict) -> dict:
        return self.ai.status()

    @envelope
    def config_set(self, params: dict) -> dict:
        patch = {"base_url": as_str(params, "base_url", ""),
                 "model": as_str(params, "model", "")}
        key = as_str(params, "api_key", "")
        if key:                                    # 空 = 不动已存的 Key
            patch["api_key"] = key
        if "blocked_node_ids" in params:           # 没带这个键就不动屏蔽名单
            patch["blocked_node_ids"] = as_list(params, "blocked_node_ids")
        return self.ai.set_config(patch)

    @envelope
    def plan_detail(self, params: dict) -> dict:
        plan = self.gardener.plan_of(as_str(params, "plan_id"))
        if plan is None:
            raise AppError(AI_PLAN_NOT_FOUND, "计划不存在或已被清理")
        return plan

    @envelope
    def plan_exec(self, params: dict) -> dict:
        return self.runner.execute(as_str(params, "plan_id"),
                                   [str(x) for x in as_list(params, "op_ids")])

    @envelope
    def plan_drop(self, params: dict) -> dict:
        return self.gardener.discard_plan(as_str(params, "plan_id"))

    @envelope
    def plan_undo(self, params: dict) -> dict:
        return self.runner.undo(as_str(params, "plan_id"))
