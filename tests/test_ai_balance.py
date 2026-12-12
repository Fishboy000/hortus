"""余额查询链路：URL 口径 / 字段挑选 / 官方域名限制 / AIService 缓存。

余额接口只服务桌宠「报余额」这一件事，所以这里钉三件最容易回归的事：
① base_url 带 /v1 时也要打到根域 /user/balance；
② 非 DeepSeek 官方域名直接报 AI_BALANCE_UNSUPPORTED（前端静默跳过）；
③ 60s 缓存生效，别让概率事件每轮都打接口。
"""

import io
import json
import unittest
from unittest.mock import patch

from app.errors import AI_BAD_RESPONSE, AI_BALANCE_UNSUPPORTED, AppError
from app.services.ai_balance import BALANCE_TTL_SEC, AiBalance
from app.services.ai_client import ChatClient, _balance_of, _balance_url


class TestBalanceUrl(unittest.TestCase):
    def test_v1_prefix_stripped(self):
        self.assertEqual(_balance_url("https://api.deepseek.com/v1"),
                         "https://api.deepseek.com/user/balance")

    def test_root_url_kept(self):
        self.assertEqual(_balance_url("https://api.deepseek.com"),
                         "https://api.deepseek.com/user/balance")

    def test_proxy_host_rejected(self):
        with self.assertRaises(AppError) as ctx:
            _balance_url("https://proxy.example.com/v1")
        self.assertEqual(ctx.exception.code, AI_BALANCE_UNSUPPORTED)


class TestBalanceOf(unittest.TestCase):
    def test_prefers_cny(self):
        data = {"is_available": True, "balance_infos": [
            {"currency": "USD", "total_balance": "1.00",
             "granted_balance": "0.00", "topped_up_balance": "1.00"},
            {"currency": "CNY", "total_balance": "12.34",
             "granted_balance": "2.34", "topped_up_balance": "10.00"}]}
        got = _balance_of(data)
        self.assertEqual(got["currency"], "CNY")
        self.assertEqual(got["total"], "12.34")
        self.assertEqual(got["granted"], "2.34")
        self.assertEqual(got["topped_up"], "10.00")
        self.assertTrue(got["available"])

    def test_missing_entries_is_bad_response(self):
        with self.assertRaises(AppError) as ctx:
            _balance_of({"is_available": False, "balance_infos": []})
        self.assertEqual(ctx.exception.code, AI_BAD_RESPONSE)


class _Resp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class TestChatClientBalance(unittest.TestCase):
    def _client(self):
        return ChatClient({"base_url": "https://api.deepseek.com/v1",
                           "api_key": "sk-test", "model": "deepseek-chat"})

    def test_hits_root_endpoint_with_bearer(self):
        payload = json.dumps({"is_available": True, "balance_infos": [
            {"currency": "CNY", "total_balance": "8.50",
             "granted_balance": "0.00", "topped_up_balance": "8.50"}]}).encode()
        seen = {}

        def fake_urlopen(req, timeout=0):
            seen["url"] = req.full_url
            seen["auth"] = req.headers.get("Authorization")
            return _Resp(payload)

        with patch("app.services.ai_client.urllib.request.urlopen", fake_urlopen):
            got = self._client().balance()
        self.assertEqual(seen["url"], "https://api.deepseek.com/user/balance")
        self.assertEqual(seen["auth"], "Bearer sk-test")
        self.assertEqual(got["total"], "8.50")

    def test_no_key_raises_not_configured(self):
        client = ChatClient({"base_url": "https://api.deepseek.com/v1",
                             "api_key": "", "model": "deepseek-chat"})
        with self.assertRaises(AppError) as ctx:
            client.balance()
        self.assertEqual(ctx.exception.code, "AI_NOT_CONFIGURED")


class _Config:
    def credentials(self, defaults):
        return {"base_url": "https://api.deepseek.com/v1",
                "api_key": "sk-test", "model": "deepseek-chat"}


class _BalanceClient:
    calls = 0

    def balance(self):
        _BalanceClient.calls += 1
        return {"available": True, "currency": "CNY", "total": "3.00",
                "granted": "0.00", "topped_up": "3.00"}


class TestServiceCache(unittest.TestCase):
    def setUp(self):
        conf = _Config()
        self.service = AiBalance(
            lambda creds, timeout=0, retries=0: _BalanceClient(),
            lambda: conf.credentials({}))

    def test_second_call_hits_cache(self):
        _BalanceClient.calls = 0
        first = self.service.get()
        second = self.service.get()
        self.assertEqual(_BalanceClient.calls, 1)
        self.assertEqual(first["total"], second["total"])
        self.assertIn("checked_at", first)
        self.assertGreaterEqual(BALANCE_TTL_SEC, 30)


class TestApiHandler(unittest.TestCase):
    def test_balance_envelope(self):
        from app.api.handlers.ai import AiApi

        class _Bal:
            def get(self):
                return {"total": "6.00"}

        api = AiApi(None, None, None)
        api.balance_svc = _Bal()
        out = api.balance({})
        self.assertTrue(out["ok"])
        self.assertEqual(out["data"]["total"], "6.00")


if __name__ == "__main__":
    unittest.main()
