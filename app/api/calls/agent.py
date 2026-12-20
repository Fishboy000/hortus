"""外部 agent 的调用面：扁平方法，和其余 calls 分片同构。

进 `/agent/*` 白名单的读写删都在这里：自检、认路、读单篇/附件/回收站、
「写一篇」、导附件、删节点、删附件。`/api` 侧的 `nodes_get` 等不带范围，
所以外部入口走 `agent_*` 专用方法，避免把全局读接口改写成范围版。

管理器（`agent_access_*` / `agent_token_*`）也放这里：它是本机 `/api` 的配置面，
不进口令白名单，只有窗口里的前端能调。
"""

from __future__ import annotations


class AgentCalls:
    # ---------------- `/agent/*` 白名单 ----------------
    def agent_ping(self, params: dict | None = None) -> dict:
        return self._ingest.ping(params or {})

    def agent_tree(self, params: dict | None = None) -> dict:
        # 不复用 nodes_get_tree：那个是给左树渲染的（全库 + 标签 + 星标），
        # 外部 agent 只需要按层认路，见 TreeQuery。
        return self._ingest.tree(params or {})

    def agent_nodes_get(self, params: dict | None = None) -> dict:
        return self._ingest.note_get(params or {})

    def agent_attachments_of(self, params: dict | None = None) -> dict:
        return self._ingest.attachments_of(params or {})

    def agent_trash_list(self, params: dict | None = None) -> dict:
        return self._ingest.trash_list(params or {})

    def notes_upsert(self, params: dict | None = None) -> dict:
        return self._ingest.upsert(params or {})

    def notes_attach(self, params: dict | None = None) -> dict:
        # 不复用 attachments_import：那个接口不转发 name（前端拖入用原文件名），
        # 外部 agent 需要能指定落进目录后的名字。
        return self._ingest.attachment_import(params or {})

    def notes_delete(self, params: dict | None = None) -> dict:
        # 唯一会删节点的外部入口：软删进回收站；dry_run 只报会删什么。
        return self._ingest.delete(params or {})

    def notes_detach(self, params: dict | None = None) -> dict:
        # 删附件：文件进系统回收站，记录与引用一起清；dry_run 只报是哪一个。
        return self._ingest.detach(params or {})

    # ---------------- `/api` 管理器 ----------------
    def agent_access_get(self, params: dict | None = None) -> dict:
        scope = self._agent_scope()
        if scope is None:
            return {"ok": False, "error": {"code": "AGENT_UNAVAILABLE",
                                           "message": "外部接入服务未装配"}}
        policy = scope.policy()
        return {"ok": True, "data": {
            "scopes": scope.describe(),
            "allow_overwrite": policy["allow_overwrite"],
            "allow_delete": policy["allow_delete"],
            "empty": not policy["scopes"],
            "recent": self._recent_audit(),
        }}

    def agent_access_save(self, params: dict | None = None) -> dict:
        """保存范围：只接受 `agent` 子树，整体替换，避免前端漏字段把旧值带回去。"""
        scope = self._agent_scope()
        if scope is None:
            return {"ok": False, "error": {"code": "AGENT_UNAVAILABLE",
                                           "message": "外部接入服务未装配"}}
        patch = (params or {}).get("patch")
        if not isinstance(patch, dict):
            return {"ok": False, "error": {"code": "INVALID_ARG",
                                           "message": "patch 必须是对象"}}
        current = scope.policy()
        merged = {
            "scopes": patch.get("scopes", current["scopes"]),
            "allow_overwrite": patch.get("allow_overwrite", current["allow_overwrite"]),
            "allow_delete": patch.get("allow_delete", current["allow_delete"]),
        }
        saved = self._settings.update({"patch": {"agent": merged}})
        if not saved.get("ok"):
            return saved
        return {"ok": True, "data": {
            "saved": True,
            "scopes": scope.describe(),
            "allow_overwrite": scope.policy()["allow_overwrite"],
            "allow_delete": scope.policy()["allow_delete"],
            "empty": not scope.policy()["scopes"],
            "recent": self._recent_audit(),
        }}

    def agent_token_get(self, params: dict | None = None) -> dict:
        token = getattr(self, "_agent_token", None)
        if token is None:
            return {"ok": False, "error": {"code": "AGENT_UNAVAILABLE",
                                           "message": "口令服务未装配"}}
        return {"ok": True, "data": token.info()}

    def agent_token_reset(self, params: dict | None = None) -> dict:
        token = getattr(self, "_agent_token", None)
        if token is None:
            return {"ok": False, "error": {"code": "AGENT_UNAVAILABLE",
                                           "message": "口令服务未装配"}}
        return {"ok": True, "data": token.reset()}

    # ---------------- 内部 ----------------
    def _agent_scope(self):
        service = getattr(self._ingest, "service", None) if self._ingest is not None else None
        return getattr(service, "scope", None)

    def _recent_audit(self) -> list[dict]:
        service = getattr(self._ingest, "service", None) if self._ingest is not None else None
        audit = getattr(service, "audit", None)
        return audit.recent(20) if audit is not None else []