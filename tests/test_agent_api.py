"""外部入口的 API 映射与管理器装配。

守两件事：`/agent/nodes_get` 必须落到带范围的 `agent_nodes_get`，不能走页面
用的全库 `nodes_get`；管理器的读/存只碰 `settings.agent` 与口令文件，不碰园丁。
"""

from __future__ import annotations

import unittest

from app.api.bridge import Api


class _Scope:
    def __init__(self):
        self.policy_value = {"scopes": [{"id": 7, "read": True, "write": True}],
                             "allow_overwrite": False, "allow_delete": False}

    def policy(self):
        return self.policy_value

    def describe(self):
        return [{"id": 7, "name": "根", "path": "根", "type": "folder",
                 "valid": True, "read": True, "write": True}]


class _Service:
    def __init__(self):
        self.scope = _Scope()
        self.audit = None


class _Ingest:
    def __init__(self):
        self.service = _Service()
        self.calls = []

    def note_get(self, params):
        self.calls.append(("note_get", params))
        return {"ok": True, "data": {"id": params.get("id")}}

    def tree(self, params):
        self.calls.append(("tree", params))
        return {"ok": True, "data": {"items": []}}

    def upsert(self, params):
        self.calls.append(("upsert", params))
        return {"ok": True, "data": {"id": 1}}

    def attachment_import(self, params):
        self.calls.append(("attachment_import", params))
        return {"ok": True, "data": {"id": "a1"}}

    def delete(self, params):
        self.calls.append(("delete", params))
        return {"ok": True, "data": {"trash": True}}

    def detach(self, params):
        self.calls.append(("detach", params))
        return {"ok": True, "data": {"removed": ["a1"]}}

    def ping(self, params):
        self.calls.append(("ping", params))
        return {"ok": True, "data": {"agent": True}}

    def attachments_of(self, params):
        self.calls.append(("attachments_of", params))
        return {"ok": True, "data": {"items": []}}

    def trash_list(self, params):
        self.calls.append(("trash_list", params))
        return {"ok": True, "data": {"items": []}}


class _Settings:
    def __init__(self):
        self.patch = None

    def update(self, patch):
        self.patch = patch
        return {"ok": True, "data": {"updated": ["agent"]}}


class TestInvokeAgent(unittest.TestCase):
    def setUp(self):
        self.api = object.__new__(Api)
        self.api._lock = None
        self.api._ingest = _Ingest()
        self.api._settings = _Settings()

    def test_read_maps_to_scoped_method(self):
        out = self.api.invoke_agent("nodes_get", {"id": 7})
        self.assertTrue(out["ok"])
        self.assertEqual(self.api._ingest.calls, [("note_get", {"id": 7})])

    def test_other_public_names_map(self):
        pairs = {
            "agent_ping": "ping", "agent_tree": "tree",
            "attachments_of": "attachments_of", "trash_list": "trash_list",
            "notes_upsert": "upsert", "notes_attach": "attachment_import",
            "notes_delete": "delete", "notes_detach": "detach",
        }
        for public, internal in pairs.items():
            out = self.api.invoke_agent(public, {"x": 1})
            self.assertTrue(out["ok"], public)
            self.assertEqual(self.api._ingest.calls[-1][0], internal, public)

    def test_unknown_is_no_such(self):
        out = self.api.invoke_agent("nodes_delete", {})
        self.assertFalse(out["ok"])
        self.assertEqual(out["error"]["code"], "NO_SUCH_API")

    def test_api_can_still_read_notes(self):
        """页面自己的读接口不能被 Agent 白名单误封：草稿箱 #650 正文锁事故回归。"""
        class _Nodes:
            def get(self, params):
                return {"ok": True, "data": {"id": params.get("id"), "content": "正文"}}

        class _Att:
            def of_node(self, params):
                return {"ok": True, "data": []}

        class _Trash:
            def list(self, params):
                return {"ok": True, "data": []}

        self.api._nodes = _Nodes()
        self.api._att = _Att()
        self.api._trash = _Trash()
        for name, params in (("nodes_get", {"id": 650}),
                             ("attachments_of", {"id": 650}),
                             ("trash_list", {})):
            out = self.api.invoke(name, params)
            self.assertTrue(out["ok"], name)
        self.assertEqual(self.api._nodes.get({"id": 650})["data"]["content"], "正文")

    def test_api_cannot_reach_agent_write(self):
        """`Api` 继承 `AgentCalls`，但 `/api` 不能命中外部写入口。"""
        for name in ("notes_upsert", "notes_attach", "notes_delete",
                     "notes_detach", "agent_nodes_get", "agent_ping"):
            out = self.api.invoke(name, {})
            self.assertFalse(out["ok"], name)
            self.assertEqual(out["error"]["code"], "NO_SUCH_API", name)
        self.assertEqual(self.api._ingest.calls, [])

    def test_manager_get_and_save(self):
        got = self.api.agent_access_get({})
        self.assertTrue(got["ok"])
        self.assertEqual(got["data"]["scopes"][0]["id"], 7)
        saved = self.api.agent_access_save({"patch": {
            "scopes": [{"id": 7, "read": True, "write": False}],
            "allow_overwrite": True,
        }})
        self.assertTrue(saved["ok"])
        self.assertEqual(self.api._settings.patch["patch"]["agent"]["scopes"][0]["write"], False)
        self.assertTrue(self.api._settings.patch["patch"]["agent"]["allow_overwrite"])
        self.assertFalse(self.api._settings.patch["patch"]["agent"]["allow_delete"])


if __name__ == "__main__":
    unittest.main()