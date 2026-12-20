# -*- coding: utf-8 -*-
"""外部 agent 入口 /agent/*：口令、白名单、读 body 的先后顺序。

只测 platform/http_agent.py 的判定层（fake handler 口径同 test_client_log.py），
不发真请求、不碰真实 data/。这里守的是**安全边界**——顺序错了就是「任何本机
进程都能写库」，所以每条拒绝都要断言「api 一次都没被调用」。
"""

from __future__ import annotations

import io
import json
import tempfile
import unittest
from pathlib import Path

from app.config import CONFIG
from app.platform import agent_token, http_agent


class _Api:
    def __init__(self):
        self.calls = []

    def invoke(self, name, params):
        self.calls.append((name, params))
        return {"ok": True, "data": {"echo": name}}


class _FakeHandler:
    def __init__(self, path: str, body: bytes = b"{}", headers=None):
        self.path = path
        self.api = _Api()
        self.headers = headers if headers is not None else {
            "Content-Type": "application/json",
            "Content-Length": str(len(body)),
        }
        self.rfile = io.BytesIO(body)
        self.close_connection = False
        self.status = None
        self.payload = None

    def _send_json(self, payload, status=200):
        self.status = status
        self.payload = payload


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self._old = {k: CONFIG.get(k) for k in ("data_dir", "agent_enabled")}
        CONFIG["data_dir"] = self.tmp.name
        CONFIG["agent_enabled"] = True
        self.token = agent_token.ensure()

    def tearDown(self):
        for k, v in self._old.items():
            CONFIG[k] = v
        self.tmp.cleanup()

    def _handler(self, name="agent_ping", body=b"{}", token=None, **headers):
        head = {"Content-Type": "application/json",
                "Content-Length": str(len(body))}
        if token is not None:
            head[agent_token.HEADER] = token
        head.update(headers)
        return _FakeHandler(f"/agent/{name}", body, head)

    def _call(self, h):
        http_agent.serve_agent(h)
        return h


class TestAuth(Base):
    def test_missing_token_is_401(self):
        h = self._call(self._handler())
        self.assertEqual(h.status, 401)
        self.assertEqual(h.payload["error"]["code"], "AGENT_UNAUTHORIZED")
        self.assertEqual(h.api.calls, [])

    def test_wrong_token_is_401(self):
        h = self._call(self._handler(token="not-the-token"))
        self.assertEqual(h.status, 401)
        self.assertEqual(h.api.calls, [])

    def test_disabled_beats_token(self):
        CONFIG["agent_enabled"] = False
        h = self._call(self._handler(token=self.token))
        self.assertEqual(h.status, 403)
        self.assertEqual(h.payload["error"]["code"], "AGENT_DISABLED")
        self.assertEqual(h.api.calls, [])


class TestWhitelist(Base):
    def test_unknown_method_is_404(self):
        h = self._call(self._handler(name="nodes_delete", token=self.token))
        self.assertEqual(h.status, 404)
        self.assertEqual(h.payload["error"]["code"], "NO_SUCH_AGENT_API")
        self.assertEqual(h.api.calls, [])

    def test_allowed_method_reaches_api(self):
        body = json.dumps({"name": "标题"}).encode("utf-8")
        h = self._call(self._handler(name="notes_upsert", body=body, token=self.token))
        self.assertEqual(h.status, 200)
        self.assertTrue(h.payload["ok"])
        self.assertEqual(h.api.calls, [("notes_upsert", {"name": "标题"})])

    def test_trailing_slash_tolerated(self):
        h = self._call(self._handler(name="agent_ping/", token=self.token))
        self.assertEqual(h.status, 200)

    def test_empty_method_is_404(self):
        h = self._call(self._handler(name="", token=self.token))
        self.assertEqual(h.status, 404)

    def test_delete_and_read_methods_allowed(self):
        """读写删都开到位：删只开 notes_delete / notes_detach，不开 UI 原件。"""
        for name in ("notes_delete", "notes_detach", "attachments_of", "trash_list"):
            h = self._call(self._handler(name=name, body=b'{"id":1}', token=self.token))
            self.assertEqual(h.status, 200, name)
            self.assertEqual(h.api.calls[0][0], name)

    def test_purge_and_raw_delete_stay_404(self):
        """彻底删 / 清空 / 原始 UI 删除一律不开放：删到头只能是回收站。"""
        for name in ("attachments_delete", "nodes_delete_many", "trash_purge", "trash_empty"):
            h = self._call(self._handler(name=name, token=self.token))
            self.assertEqual(h.status, 404, name)
            self.assertEqual(h.api.calls, [])


class TestBody(Base):
    def test_wrong_content_type_is_415(self):
        h = self._call(self._handler(token=self.token, **{"Content-Type": "text/plain"}))
        self.assertEqual(h.status, 415)
        self.assertEqual(h.api.calls, [])

    def test_oversize_is_413_and_closes(self):
        h = self._call(self._handler(token=self.token,
                                     **{"Content-Length": str(10 ** 9)}))
        self.assertEqual(h.status, 413)
        self.assertEqual(h.payload["error"]["code"], "PAYLOAD_TOO_LARGE")
        self.assertTrue(h.close_connection)
        self.assertEqual(h.api.calls, [])

    def test_bad_json_is_400(self):
        h = self._call(self._handler(body=b"{oops", token=self.token))
        self.assertEqual(h.status, 400)
        self.assertEqual(h.payload["error"]["code"], "BAD_REQUEST")
        self.assertEqual(h.api.calls, [])

    def test_json_array_is_400(self):
        h = self._call(self._handler(body=b"[]", token=self.token))
        self.assertEqual(h.status, 400)
        self.assertEqual(h.api.calls, [])

    def test_bad_length_header_is_400(self):
        h = self._call(self._handler(token=self.token, **{"Content-Length": "abc"}))
        self.assertEqual(h.status, 400)
        self.assertEqual(h.api.calls, [])

    def test_empty_body_means_empty_params(self):
        h = self._call(self._handler(body=b"", token=self.token))
        self.assertEqual(h.status, 200)
        self.assertEqual(h.api.calls, [("agent_ping", {})])


class TestTokenFile(Base):
    def test_file_is_created_and_reused(self):
        path = Path(self.tmp.name) / CONFIG["agent_token_json"]
        self.assertTrue(path.is_file())
        self.assertEqual(agent_token.ensure(), self.token)

    def test_broken_file_regenerates(self):
        path = Path(self.tmp.name) / CONFIG["agent_token_json"]
        path.write_text("{坏的", encoding="utf-8")
        fresh = agent_token.ensure()
        self.assertNotEqual(fresh, self.token)
        self.assertTrue(agent_token.check(fresh))
        self.assertFalse(agent_token.check(self.token))

    def test_info_exposes_hint_not_logging(self):
        info = agent_token.info()
        self.assertEqual(info["token"], self.token)
        self.assertEqual(info["hint"], "…" + self.token[-4:])
        self.assertTrue(info["created_at"])

    def test_reset_revokes_old_token(self):
        old = self.token
        fresh = agent_token.reset()
        self.assertNotEqual(fresh["token"], old)
        self.assertFalse(agent_token.check(old))
        self.assertTrue(agent_token.check(fresh["token"]))


if __name__ == "__main__":
    unittest.main()