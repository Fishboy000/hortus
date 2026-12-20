"""园丁模型客户端：网络重试与错误归一化。"""

import http.client
import unittest
from unittest import mock

from app.errors import AI_REQUEST_FAILED, AppError
from app.services.ai_client import ChatClient


def _client(retries=2):
    return ChatClient({"base_url": "https://api.deepseek.com/v1",
                       "api_key": "sk-test", "model": "deepseek-chat"}, retries=retries)


class TestChatClientNetworkRetry(unittest.TestCase):
    def test_retries_on_connection_reset_during_read(self):
        client = _client()
        calls = []

        def post(_payload):
            calls.append(1)
            if len(calls) == 1:
                raise ConnectionResetError("connection reset by peer")
            return {"content": "好"}

        with mock.patch.object(client, "_post", side_effect=post), \
                mock.patch("app.services.ai_client.time.sleep"):
            self.assertEqual(client._retry({}), {"content": "好"})
        self.assertEqual(len(calls), 2)

    def test_retries_on_incomplete_read_then_wraps_as_app_error(self):
        client = _client(retries=2)

        def post(_payload):
            raise http.client.IncompleteRead(b'{"choices":')

        with mock.patch.object(client, "_post", side_effect=post), \
                mock.patch("app.services.ai_client.time.sleep"):
            with self.assertRaises(AppError) as ctx:
                client._retry({})
        self.assertEqual(ctx.exception.code, AI_REQUEST_FAILED)

    def test_does_not_retry_business_error(self):
        client = _client(retries=3)
        with mock.patch.object(client, "_post",
                               side_effect=AppError("AI_BAD_RESPONSE", "坏响应")) as post:
            with self.assertRaises(AppError):
                client._retry({})
        self.assertEqual(post.call_count, 1)


if __name__ == "__main__":
    unittest.main()