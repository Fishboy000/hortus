"""load_json 的并发口径：Windows 换文件瞬间的共享冲突不该报成「读取失败」。

并发导入（两个窗口 / 两次拖入撞车）实测三次里中一次：
另一个线程刚 os.replace 掉目录项，本线程 open 就拿到 Permission denied。
读是可重试的，这里把「刚好撞上」和「真的读不了」分开。
"""
from __future__ import annotations

import errno
import threading
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

from app.data import json_store
from app.errors import AppError


def _sharing(winerror: int = 32) -> OSError:
    exc = PermissionError(errno.EACCES, "Permission denied")
    exc.winerror = winerror
    return exc


class TestLoadJsonRetry(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = TemporaryDirectory()
        self.path = Path(self._tmp.name) / "attachments.index.json"
        self.path.write_text('{"a": 1}', encoding="utf-8")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _patch(self, errors: list[Exception | None]):
        """按顺序抛出 errors 里的异常；None 表示这次正常打开。"""
        real = Path.open
        state = {"n": 0}

        def fake(this, *args, **kwargs):
            index = state["n"]
            state["n"] += 1
            err = errors[index] if index < len(errors) else None
            if err is not None:
                raise err
            return real(this, *args, **kwargs)

        return mock.patch.object(Path, "open", fake), state

    def test_retries_sharing_violation(self) -> None:
        patcher, state = self._patch([_sharing(32), _sharing(5), None])
        with patcher:
            self.assertEqual(json_store.load_json(self.path), {"a": 1})
        self.assertEqual(state["n"], 3, "前两次共享冲突后应当重试成功")

    def test_gives_up_after_retries(self) -> None:
        patcher, state = self._patch([_sharing(32)] * json_store.LOAD_RETRIES)
        with patcher, self.assertRaises(AppError):
            json_store.load_json(self.path)
        self.assertEqual(state["n"], json_store.LOAD_RETRIES, "重试次数要封顶，不能无限等")

    def test_other_os_errors_fail_fast(self) -> None:
        patcher, state = self._patch([OSError(errno.EIO, "I/O error")])
        with patcher, self.assertRaises(AppError):
            json_store.load_json(self.path)
        self.assertEqual(state["n"], 1, "不是共享冲突就立刻报错，别拖着重试")

    def test_missing_file_still_returns_default(self) -> None:
        gone = Path(self._tmp.name) / "nope.json"
        self.assertEqual(json_store.load_json(gone, {"x": 1}), {"x": 1})
        self.assertEqual(json_store.load_json(gone), {})

    def test_concurrent_write_and_read_never_fail(self) -> None:
        """写盘窗口里读：按路径的锁把同一文件的读写串起来，读不该报错。"""
        shared = Path(self._tmp.name) / "shared.json"
        json_store.atomic_write(shared, {"n": -1})
        errors: list[Exception] = []

        def writer() -> None:
            for i in range(20):
                json_store.atomic_write(shared, {"n": i})

        def reader() -> None:
            for _ in range(20):
                try:
                    self.assertIsInstance(json_store.load_json(shared), dict)
                except Exception as exc:                 # noqa: BLE001 - 收口给断言
                    errors.append(exc)

        threads = [threading.Thread(target=writer), threading.Thread(target=reader)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=20)
        self.assertEqual(errors, [], "并发读写不许出现「读取失败」")


if __name__ == "__main__":
    unittest.main()
