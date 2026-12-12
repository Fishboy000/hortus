"""换内容这一步的平台细节：只读原件、回滚点清理、错误翻译。

2026-11-20 真实报错：`千手观音.mp4` 带只读属性，`os.replace` 抛 WinError 5；
它的硬链接回滚点 `.bak` 同样只读，随后 `point.unlink()` 又抛一次，异常冲出
`_swap`，用户看到的是「后台替换失败：[WinError 5] ... .bak」和一串堆栈，
而不是「文件是只读的」。目录里还留下 5 个 .bak。
"""

from __future__ import annotations

import os
import stat
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app.data import media_swap as ms

NT = unittest.skipUnless(os.name == "nt", "只读属性是 Windows 的文件属性")


def _readonly(path: Path) -> None:
    os.chmod(path, path.stat().st_mode & ~stat.S_IWRITE)


def _writable(path: Path) -> None:
    os.chmod(path, path.stat().st_mode | stat.S_IWRITE)


def _oserror(winerror: int, errno: int = 13) -> OSError:
    exc = OSError(errno, "拒绝访问。")
    exc.winerror = winerror                    # 手工造一个带 winerror 的异常
    return exc


class Case(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)
        self.target = self.dir / "笔记.mp4"
        self.target.write_bytes(b"OLD")

    def tearDown(self):
        for p in self.dir.iterdir():           # 只读残留会让清理失败
            _writable(p)
        self._tmp.cleanup()

    def src(self, data: bytes = b"NEW") -> Path:
        path = self.dir / ".x.tmp"
        path.write_bytes(data)
        return path


class TestCommit(Case):
    def test_plain_replace_returns_empty(self):
        self.assertEqual(ms.commit(self.src(), self.target), "")
        self.assertEqual(self.target.read_bytes(), b"NEW")

    @NT
    def test_readonly_target_is_replaced_and_keeps_its_flag(self):
        """只读是拷贝留下的痕迹，不是「别动」：换得动，但换完属性原样还回去。"""
        _readonly(self.target)
        self.assertEqual(ms.commit(self.src(), self.target), "")
        self.assertEqual(self.target.read_bytes(), b"NEW")
        self.assertFalse(self.target.stat().st_mode & stat.S_IWRITE,
                         "替换不该悄悄把用户的只读设定改掉")

    def test_transient_sharing_violation_is_retried(self):
        """杀软扫描新写的 tmp 会短暂握住句柄（WinError 32），不该一次就判死。"""
        calls = []
        real = ms._swap_in

        def flaky(src, dst):
            calls.append(1)
            if len(calls) == 1:
                raise _oserror(32)
            return real(src, dst)

        with patch.object(ms, "_swap_in", flaky), \
                patch.object(ms, "SHARING_BACKOFF", 0):
            self.assertEqual(ms.commit(self.src(), self.target), "")
        self.assertEqual(len(calls), 2)
        self.assertEqual(self.target.read_bytes(), b"NEW")

    def test_giving_up_returns_a_readable_reason_not_a_type_name(self):
        with patch.object(ms, "_swap_in", side_effect=_oserror(32)), \
                patch.object(ms, "SHARING_BACKOFF", 0):
            error = ms.commit(self.src(), self.target)
        self.assertIn("被别的程序占用", error)
        self.assertNotIn("PermissionError", error)
        self.assertEqual(self.target.read_bytes(), b"OLD", "失败时原件必须原样还在")


class TestReason(unittest.TestCase):
    def test_each_winerror_gets_its_own_advice(self):
        self.assertIn("占用", ms.reason_of(_oserror(32)))
        self.assertIn("只读", ms.reason_of(_oserror(5)))
        self.assertIn("不在了", ms.reason_of(_oserror(3)))

    def test_unknown_error_keeps_the_type_for_debugging(self):
        self.assertIn("PermissionError", ms.reason_of(PermissionError(13, "拒绝访问。")))


class TestDiscard(Case):
    @NT
    def test_readonly_backup_is_removed_without_raising(self):
        """回滚点是原件的硬链接，原件只读时它也只读——这正是崩溃的来源。"""
        _readonly(self.target)
        backup = ms.point(self.target)
        self.assertIsNotNone(backup)
        self.assertTrue(ms.discard(backup))
        self.assertFalse(backup.exists())
        self.assertTrue(self.target.exists(), "删回滚点不该碰原件")

    def test_missing_file_is_not_an_error(self):
        self.assertTrue(ms.discard(self.dir / "没有这个文件.bak"))

    def test_failure_is_swallowed_and_reported_false(self):
        with patch.object(Path, "unlink", side_effect=PermissionError(13, "拒绝访问。")):
            self.assertFalse(ms.discard(self.src()))


class TestRestore(Case):
    @NT
    def test_rollback_works_on_a_readonly_original(self):
        """校验不过要换回原件：原件只读时，换回去这一步也不能被属性挡住。"""
        _readonly(self.target)
        backup = ms.point(self.target)
        # 模拟「已经换上新内容」：新内容是新 inode，回滚点还指着旧 inode
        broken = self.dir / "broken.tmp"
        broken.write_bytes(b"BROKEN")
        _writable(self.target)
        os.replace(broken, self.target)
        _readonly(self.target)
        ms.restore(backup, self.target)
        self.assertEqual(self.target.read_bytes(), b"OLD")


class TestStage(Case):
    def test_falls_back_to_copy_when_links_are_unsupported(self):
        self.target.write_bytes(b"COPY ME")
        with patch.object(ms.os, "link", side_effect=OSError(1, "不支持硬链接")):
            staged = ms.stage(self.target, self.dir / "落位.mp4")
        self.assertIsNotNone(staged)
        self.assertEqual(staged.read_bytes(), b"COPY ME")

    def test_nothing_staged_when_copy_also_fails(self):
        with patch.object(ms.os, "link", side_effect=OSError(1, "no link")), \
                patch.object(ms.shutil, "copy2", side_effect=OSError(28, "磁盘满")):
            self.assertIsNone(ms.stage(self.target, self.dir / "落位.mp4"))


if __name__ == "__main__":
    unittest.main()
