"""正文预热：旧格式库不预热、分片库真的扫一遍、失败不传播。"""

import unittest
from unittest import mock

from app.data.content_warm import warm
from app.data.repository import ContentRepo


class _FakeStore:
    def __init__(self, file_mode: bool):
        self.file_mode = file_mode
        self.contents = {}


class TestContentWarm(unittest.TestCase):
    def test_legacy_store_skips(self):
        """正文还在整份 JSON 里时本来就在内存，不该起线程白扫一遍。"""
        self.assertIsNone(warm(_FakeStore(file_mode=False), delay=0))

    def test_file_mode_runs_once(self):
        store = _FakeStore(file_mode=True)
        with mock.patch.object(ContentRepo, "all_texts", return_value={}) as spy:
            thread = warm(store, delay=0)
            self.assertIsNotNone(thread)
            thread.join(2)
        self.assertEqual(spy.call_count, 1)
        self.assertFalse(thread.is_alive())

    def test_after_runs_after_content_is_ready(self):
        """搜索语料等后置预热必须等正文读完再跑，不能反过来。"""
        store = _FakeStore(file_mode=True)
        order = []

        def read():
            order.append("content")
            return {}

        with mock.patch.object(ContentRepo, "all_texts", side_effect=read):
            thread = warm(store, delay=0, after=lambda: order.append("after"))
            thread.join(2)
        self.assertEqual(order, ["content", "after"])

    def test_after_failure_is_swallowed(self):
        store = _FakeStore(file_mode=True)

        def boom():
            raise OSError("语料失败")

        with mock.patch.object(ContentRepo, "all_texts", return_value={}):
            thread = warm(store, delay=0, after=boom)
            thread.join(2)
        self.assertFalse(thread.is_alive())

    def test_failure_is_swallowed(self):
        """预热是锦上添花：读盘失败只记日志，不能把后台线程弄崩、更不能影响功能。"""
        store = _FakeStore(file_mode=True)
        with mock.patch.object(ContentRepo, "all_texts",
                               side_effect=OSError("磁盘抽风")):
            thread = warm(store, delay=0)
            thread.join(2)
        self.assertFalse(thread.is_alive())


if __name__ == "__main__":
    unittest.main()
