# -*- coding: utf-8 -*-
"""数据仓库快照曲线：明文口径与「每天取最后一个能读的提交」。

这段逻辑原先埋在 stats_service 里（文件顶到 400 行红线），搬出来后行为必须逐条不变：
密文与空记录不算字数、同一天只取一个点、读不到就退到当天更早的提交、没仓库给空列表。
"""

from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest import mock

from app.data import stats_history as sh


def _proc(data: bytes) -> SimpleNamespace:
    return SimpleNamespace(stdout=data, returncode=0)


class TestPlainChars(unittest.TestCase):
    def test_encrypted_and_empty_records_do_not_count(self):
        records = {"1": {"c": "abc"}, "2": {"c": "hidden", "e": 1},
                   "3": {"c": ""}, "4": "not-a-dict"}
        self.assertEqual(sh.plain_chars(records), 3)

    def test_missing_content_field_is_zero(self):
        self.assertEqual(sh.plain_chars({"1": {}, "2": {"c": None}}), 0)


class TestGrowth(unittest.TestCase):
    def _run(self, log: bytes | None, blobs: dict):
        def fake(*args):
            if args[0] == "log":
                return None if log is None else _proc(log)
            return blobs.get(args[1])

        with mock.patch.object(sh, "_git", side_effect=fake):
            return sh.growth()

    def test_no_repo_returns_empty(self):
        self.assertEqual(self._run(None, {}), [])

    def test_one_point_per_day_from_newest_commit(self):
        log = b"2026-11-02 aaa\n2026-11-02 bbb\n2026-11-01 ccc\n"
        blobs = {"aaa:node_contents.json": _proc(b'{"1": {"c": "abcd"}}'),
                 "bbb:node_contents.json": _proc(b'{"1": {"c": "x"}}'),
                 "ccc:node_contents.json": _proc(b'{"1": {"c": "ab"}}')}
        out = self._run(log, blobs)
        self.assertEqual(out, [{"d": "2026-11-01", "chars": 2},
                               {"d": "2026-11-02", "chars": 4}])

    def test_missing_blob_falls_back_to_older_commit_same_day(self):
        log = b"2026-11-02 aaa\n2026-11-02 bbb\n"
        blobs = {"bbb:node_contents.json": _proc(b'{"1": {"c": "xy"}}')}
        self.assertEqual(self._run(log, blobs), [{"d": "2026-11-02", "chars": 2}])

    def test_broken_json_is_skipped(self):
        log = b"2026-11-02 aaa\n"
        self.assertEqual(self._run(log, {"aaa:node_contents.json": _proc(b"{oops")}), [])

    def test_malformed_log_line_is_skipped(self):
        log = b"not-a-date\naaa\n"
        self.assertEqual(self._run(log, {}), [])


if __name__ == "__main__":
    unittest.main()
