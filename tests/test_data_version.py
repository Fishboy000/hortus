"""data/ 仓库的每日快照口径。

用的是真实 git（临时仓库），因为这条链路的价值全在「git 真的能提交上去」，
mock 掉 subprocess 就只剩自己的假设。git 不在 PATH 时整类跳过。

日期不靠入参伪造：`already` 判断比的是**提交时间戳**与今天，伪造 today 只会
让两者对不上。要造「昨天提交过」的场景就用 GIT_*_DATE 把提交倒签，这样
`last_commit_day` 读到的仍是真实提交元数据。
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

from app.services import data_version

HAVE_GIT = shutil.which("git") is not None
PAST = "2020-01-01"


def _git(repo: Path, *args: str, env: dict | None = None) -> str:
    proc = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True,
                          encoding="utf-8", errors="replace", check=True, env=env)
    return proc.stdout


@unittest.skipUnless(HAVE_GIT, "git 不在 PATH")
class DataSnapshotTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.repo = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)
        _git(self.repo, "init", "-q")
        _git(self.repo, "config", "user.name", "测试")
        _git(self.repo, "config", "user.email", "test@localhost")
        _git(self.repo, "config", "commit.gpgsign", "false")
        for name in data_version.CORE_FILES:
            (self.repo / name).write_text('{"v": 1}\n', encoding="utf-8")

    def _tracked(self) -> list[str]:
        return sorted(_git(self.repo, "ls-files").split())

    def _subjects(self) -> list[str]:
        return _git(self.repo, "log", "--format=%s").splitlines()

    def _commit_backdated(self) -> None:
        """把核心库倒签到 2020 年提交一次，制造「昨天提交过、今天还没提交」。"""
        env = dict(os.environ, GIT_AUTHOR_DATE=f"{PAST}T12:00:00",
                   GIT_COMMITTER_DATE=f"{PAST}T12:00:00")
        _git(self.repo, "add", "--", *data_version.CORE_FILES, env=env)
        _git(self.repo, "commit", "-q", "-m", "旧快照", "--", *data_version.CORE_FILES, env=env)

    def test_当天没提交过就补一次(self) -> None:
        self.assertEqual(data_version.snapshot_daily(self.repo), "committed")
        self.assertEqual(self._subjects(), [f"快照 {date.today().isoformat()}"])
        self.assertEqual(self._tracked(), sorted(data_version.CORE_FILES))

    def test_同一天不重复提交(self) -> None:
        data_version.snapshot_daily(self.repo)
        (self.repo / "garden.json").write_text('{"v": 2}\n', encoding="utf-8")
        self.assertEqual(data_version.snapshot_daily(self.repo), "already")
        self.assertEqual(len(self._subjects()), 1)

    def test_换了日子但内容没变不空提交(self) -> None:
        self._commit_backdated()
        self.assertEqual(data_version.snapshot_daily(self.repo), "clean")
        self.assertEqual(self._subjects(), ["旧快照"])

    def test_倒签之后再改内容会补一次(self) -> None:
        self._commit_backdated()
        (self.repo / "node_contents.json").write_text('{"v": 9}\n', encoding="utf-8")
        self.assertEqual(data_version.snapshot_daily(self.repo), "committed")
        self.assertEqual(len(self._subjects()), 2)

    def test_只提交三份核心库不碰缓存和聊天记录(self) -> None:
        (self.repo / "cache").mkdir()
        (self.repo / "cache" / "thumbs.jpg").write_bytes(b"x")
        (self.repo / "ai_chat.jsonl").write_text("{}\n", encoding="utf-8")
        data_version.snapshot_daily(self.repo)
        self.assertEqual(self._tracked(), sorted(data_version.CORE_FILES))

    def test_没有仓库时直接跳过(self) -> None:
        bare = self.repo / "nope"
        bare.mkdir()
        self.assertEqual(data_version.snapshot_daily(bare), "no-repo")

    def test_git缺席时只报状态不抛(self) -> None:
        with mock.patch.object(data_version.shutil, "which", return_value=None), \
             mock.patch.object(data_version, "_git_candidates", return_value=[]):
            self.assertEqual(data_version.snapshot_daily(self.repo), "no-git")
        self.assertEqual(self._tracked(), [])          # 命令行一条都没执行

    def test_PATH没配时按候选表兜底(self) -> None:
        with mock.patch.object(data_version.shutil, "which", return_value=None), \
             mock.patch.object(data_version, "_git_candidates",
                               return_value=[Path(sys.executable)]):
            self.assertEqual(data_version._git_exe(), sys.executable)

    def test_核心文件都不在时不算失败(self) -> None:
        for name in data_version.CORE_FILES:
            (self.repo / name).unlink()
        self.assertEqual(data_version.snapshot_daily(self.repo), "no-file")

    def test_最后提交日期读的是提交元数据(self) -> None:
        self._commit_backdated()
        self.assertEqual(data_version.last_commit_day(self.repo), PAST)


if __name__ == "__main__":
    unittest.main()
