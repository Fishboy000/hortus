"""本地入口边界：安全响应头、Host / Origin / Content-Type 闸。

这些闸拦的是浏览器带进来的外部页面（DNS rebinding、跨站写请求、
WebSocket CSWSH），不是正常的前端调用——所以每条都同时钉「拦得住坏请求」
与「放得过本机请求」，避免以后收紧成把正常功能一起挡掉。
"""

from __future__ import annotations

import http.client
import json
import socket
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.platform.http_server import WebServer


class FakeApi:
    def __init__(self):
        self.calls = []

    def invoke(self, name, params):
        self.calls.append((name, params))
        return {"ok": True, "data": params}


class TestHttpGuard(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.api = FakeApi()
        cls.server = WebServer(Path(__file__).resolve().parent.parent / "web",
                               "127.0.0.1", 0, api=cls.api)
        cls.server.start()
        cls.port = cls.server.port

    @classmethod
    def tearDownClass(cls):
        cls.server.stop()

    def setUp(self):
        self.api.calls.clear()

    def _request(self, method, path, body=None, headers=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        try:
            conn.request(method, path, body=body, headers=headers or {})
            resp = conn.getresponse()
            return resp.status, dict(resp.getheaders()), resp.read()
        finally:
            conn.close()

    # ---------------- 安全响应头 ----------------
    def test_app_document_has_security_headers(self):
        status, headers, _ = self._request("GET", "/index.html")
        self.assertEqual(status, 200)
        self.assertEqual(headers.get("X-Frame-Options"), "DENY")
        self.assertEqual(headers.get("X-Content-Type-Options"), "nosniff")
        self.assertEqual(headers.get("Referrer-Policy"), "no-referrer")
        csp = headers.get("Content-Security-Policy", "")
        self.assertIn("default-src 'self'", csp)
        self.assertIn("script-src 'self'", csp)
        self.assertIn(f"ws://127.0.0.1:{self.port}", csp,
                      "CSP 的 connect-src 必须放行同端口 ws，否则实时推送会被拦")

    def test_boot_theme_precedes_stylesheets(self):
        """首帧主题必须同步定色：外链脚本 + 内联底色，都在第一个样式表之前。

        主文档 CSP 不许内联脚本（正文注入防执行），所以走外链 boot-theme.js；
        底色用内联 style 是因为 CSS 到达前浏览器先按白铺一帧，深色那道光就是闪白。
        """
        status, _, raw = self._request("GET", "/index.html")
        self.assertEqual(status, 200)
        body = raw.decode("utf-8")
        boot = body.index('src="js/boot-theme.js"')
        paint = body.index("<style>")
        first_css = body.index('<link rel="stylesheet"')
        self.assertLess(boot, first_css)
        self.assertLess(paint, first_css)
        self.assertLess(boot, paint)          # 先定 data-theme，再按它上色

    def test_boot_theme_colors_match_tokens(self):
        """首帧两个底色必须与 tokens.css 的 --bg 同值，否则深浅切换时又闪一次。"""
        raw = self._request("GET", "/index.html")[2].decode("utf-8")
        self.assertIn('background:#f7f8fa', raw)      # 默认主题包「峡湾」的浅 / 深底色
        self.assertIn('background:#151a20', raw)
        tokens = (Path(__file__).resolve().parent.parent / "web" / "css" /
                  "tokens.css").read_text(encoding="utf-8")
        import re
        found = re.findall(r"--bg:\s*(#[0-9a-fA-F]{6})", tokens)
        self.assertGreaterEqual(len(found), 2)
        self.assertEqual(found[0].lower(), "#f7f8fa")
        self.assertEqual(found[1].lower(), "#151a20")

    def test_static_asset_has_no_csp(self):
        """CSP 只发主文档：预览页/起始页有内联启动脚本，套上会白屏。"""
        status, headers, _ = self._request("GET", "/js/ui.js")
        self.assertEqual(status, 200)
        self.assertNotIn("Content-Security-Policy", headers)
        self.assertEqual(headers.get("X-Content-Type-Options"), "nosniff")

    # ---------------- Host ----------------
    def test_get_rejects_foreign_host(self):
        status, _, _ = self._request("GET", "/index.html", headers={"Host": "evil.example"})
        self.assertEqual(status, 403)

    def test_post_rejects_foreign_host(self):
        status, _, _ = self._request(
            "POST", "/api/echo", body=json.dumps({}),
            headers={"Host": "evil.example", "Content-Type": "application/json"})
        self.assertEqual(status, 403)
        self.assertEqual(self.api.calls, [], "被 Host 闸拦下时不能执行接口")

    # ---------------- Origin / Sec-Fetch-Site ----------------
    def test_post_rejects_cross_site_fetch(self):
        status, _, _ = self._request(
            "POST", "/api/echo", body=json.dumps({}),
            headers={"Content-Type": "application/json", "Sec-Fetch-Site": "cross-site"})
        self.assertEqual(status, 403)
        self.assertEqual(self.api.calls, [])

    def test_post_rejects_null_origin(self):
        status, _, _ = self._request(
            "POST", "/api/echo", body=json.dumps({}),
            headers={"Content-Type": "application/json", "Origin": "null"})
        self.assertEqual(status, 403)

    def test_post_rejects_foreign_origin(self):
        status, _, _ = self._request(
            "POST", "/api/echo", body=json.dumps({}),
            headers={"Content-Type": "application/json",
                     "Origin": "http://evil.example"})
        self.assertEqual(status, 403)

    def test_post_accepts_same_origin_json(self):
        self.api.calls.clear()
        status, _, raw = self._request(
            "POST", "/api/echo", body=json.dumps({"v": 1}),
            headers={"Content-Type": "application/json",
                     "Origin": f"http://127.0.0.1:{self.port}"})
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(raw)["ok"])
        self.assertEqual(self.api.calls, [("echo", {"v": 1})])

    # ---------------- Content-Type ----------------
    def test_post_requires_json_content_type(self):
        self.api.calls.clear()
        status, _, raw = self._request(
            "POST", "/api/echo", body="v=1",
            headers={"Content-Type": "application/x-www-form-urlencoded"})
        self.assertEqual(status, 415)
        self.assertEqual(json.loads(raw)["error"]["code"], "BAD_REQUEST")
        self.assertEqual(self.api.calls, [], "非 JSON 请求不能进来")

    # ---------------- WebSocket ----------------
    def test_ws_rejects_foreign_origin(self):
        sock = socket.create_connection(("127.0.0.1", self.port), timeout=5)
        try:
            sock.sendall(
                b"GET /ws HTTP/1.1\r\nHost: 127.0.0.1\r\n"
                b"Upgrade: websocket\r\nConnection: Upgrade\r\n"
                b"Sec-WebSocket-Key: MDEyMzQ1Njc4OWFiY2RlZg==\r\n"
                b"Sec-WebSocket-Version: 13\r\n"
                b"Origin: http://evil.example\r\n\r\n")
            head = b""
            while b"\r\n\r\n" not in head:
                chunk = sock.recv(1)
                if not chunk:
                    break
                head += chunk
            self.assertIn(b"403", head.split(b"\r\n", 1)[0])
        finally:
            sock.close()


if __name__ == "__main__":
    unittest.main()
