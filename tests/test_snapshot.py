"""json_store 快照轮转的行为测试。

锁住三个已经踩过的隐患，防止改回去：

1. 时间戳只到秒 → 同一秒内多次写盘算出同一个文件名，copy2 直接覆盖，
   那一次的快照静默丢失（曾实测 10 份快照全落在同一分钟内）。
2. 只按「最近 keep 份」轮转 → 连续快速写盘会把长周期快照全部挤光，
   只剩最近几次，等于没有可回溯的历史点。
3. 快照改成硬链接后，必须保证「写新内容」不会顺手改掉旧快照。
"""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest import mock

from app.data import json_store
from app.data.json_store import (
    BAK_MARK,
    CORE_KEEP,
    DAILY_KEEP_DAYS,
    MID_DAILY_KEEP_DAYS,
    MID_KEEP,
    SIDE_DAILY_KEEP_DAYS,
    SIDE_KEEP,
    _day_of,
    _prune,
    _snapshot,
    _snapshot_path,
    atomic_write,
)


def _bak_names(d: str, name: str = "garden.json") -> list[str]:
    return sorted(f.name for f in Path(d).glob(f"{name}{BAK_MARK}*"))


class SnapshotPathTest(unittest.TestCase):
    """同秒内重复快照必须落到不同文件名，不能互相覆盖。"""

    def test_首次快照用纯秒级时间戳(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "garden.json"
            p.write_text("{}", encoding="utf-8")
            tail = _snapshot_path(p).name.split(BAK_MARK)[-1]
            self.assertEqual(len(tail), 15)          # YYYYMMDD_HHMMSS
            self.assertTrue(tail[:8].isdigit())

    def test_同秒内再次快照不覆盖已有文件(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "garden.json"
            p.write_text("{}", encoding="utf-8")
            first = _snapshot_path(p)
            first.write_text('{"v":1}', encoding="utf-8")
            second = _snapshot_path(p)
            self.assertNotEqual(first, second)
            self.assertEqual(first.read_text(encoding="utf-8"), '{"v":1}')

    def test_连续冲突会一直让位不回退到已存在的名字(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "garden.json"
            p.write_text("{}", encoding="utf-8")
            used = []
            for _ in range(4):
                target = _snapshot_path(p)
                self.assertNotIn(target, used)
                self.assertFalse(target.exists())
                used.append(target)
                target.write_text("x", encoding="utf-8")
            self.assertEqual(len({t.name for t in used}), 4)


class DayOfTest(unittest.TestCase):
    def test_解析各种后缀形态(self) -> None:
        self.assertEqual(_day_of(Path("garden.json.bak-20261027_123003")), "20261027")
        self.assertEqual(_day_of(Path("garden.json.bak-20261027_123003_456")), "20261027")
        self.assertEqual(_day_of(Path("garden.json.bak-20261027_123003_456-2")), "20261027")

    def test_格式不符返回空串(self) -> None:
        self.assertEqual(_day_of(Path("garden.json.bak-bad")), "")
        self.assertEqual(_day_of(Path("garden.json.bak-")), "")


class PruneTest(unittest.TestCase):
    @staticmethod
    def _make(d: str, names: list[str]) -> None:
        for n in names:
            (Path(d) / n).write_text("{}", encoding="utf-8")

    def test_keep为零时快照全部清理(self) -> None:
        """[-0:] 等于整个切片：媒体缓存传 0 表示不留历史，不能变成全留。"""
        with tempfile.TemporaryDirectory() as d:
            names = [f"media_done.json{BAK_MARK}20261027_12000{i}" for i in range(4)]
            self._make(d, names)
            _prune(Path(d) / "media_done.json", keep=0)
            self.assertEqual(_bak_names(d, "media_done.json"), [])

    def test_数量未超keep时不动(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            names = [f"garden.json{BAK_MARK}20261027_12000{i}" for i in range(3)]
            self._make(d, names)
            _prune(Path(d) / "garden.json", keep=10)
            self.assertEqual(_bak_names(d), sorted(names))

    def test_同一天内快速写盘仍保留当天首份(self) -> None:
        """关键回归：旧实现会把当天最早那份也挤掉。"""
        with tempfile.TemporaryDirectory() as d:
            names = [f"garden.json{BAK_MARK}20261027_12000{i}" for i in range(7)]
            self._make(d, names)
            _prune(Path(d) / "garden.json", keep=3)
            self.assertEqual(_bak_names(d), sorted([names[0]] + names[-3:]))

    def test_跨天首份不被最近写盘挤掉(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            names = [
                "garden.json.bak-20261001_090000",
                "garden.json.bak-20261002_090000",
                "garden.json.bak-20261003_090000",
                "garden.json.bak-20261005_100000",
                "garden.json.bak-20261005_100100",
                "garden.json.bak-20261005_100200",
                "garden.json.bak-20261005_100300",
            ]
            self._make(d, names)
            _prune(Path(d) / "garden.json", keep=3)
            self.assertEqual(_bak_names(d), sorted(names))

    def test_每日首份受DAILY_KEEP_DAYS上限约束(self) -> None:
        d0 = date(2026, 1, 1)
        names = [
            f"garden.json{BAK_MARK}{(d0 + timedelta(days=i)).strftime('%Y%m%d')}_090000"
            for i in range(DAILY_KEEP_DAYS + 10)
        ]
        with tempfile.TemporaryDirectory() as d:
            self._make(d, names)
            _prune(Path(d) / "garden.json", keep=2)
            self.assertEqual(_bak_names(d), sorted(names[-DAILY_KEEP_DAYS:]))


class TierTest(unittest.TestCase):
    def test_core保留两周日快照(self) -> None:
        self.assertEqual((CORE_KEEP, DAILY_KEEP_DAYS), (5, 14))

    def test_mid保留一周日快照(self) -> None:
        self.assertEqual((MID_KEEP, MID_DAILY_KEEP_DAYS), (3, 7))

    def test_side不留跨天快照(self) -> None:
        self.assertEqual((SIDE_KEEP, SIDE_DAILY_KEEP_DAYS), (2, 0))

    def test_显式keep只封顶不抬高(self) -> None:
        """旁路的 backup_keep=1 不能被分层值 2 抬成 2，否则违背调用方意图。"""
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "ui_state.json"
            for i in range(8):
                atomic_write(p, {"v": i}, backup_keep=1)
            self.assertEqual(len(_bak_names(d, p.name)), 1)

    def test_旁路跨天写盘只留最近两份(self) -> None:
        """音乐库这样的旁路缓存，写几天也不会攒出按日快照。"""
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "music.json"
            atomic_write(p, {"v": 0})                    # 先建主文件，才有「覆盖前留快照」
            for i in range(6):
                day = f"2026110{i}_090000"
                (Path(d) / f"music.json{BAK_MARK}{day}").write_text("{}", encoding="utf-8")
            atomic_write(p, {"v": 1})
            self.assertEqual(len(_bak_names(d, p.name)), SIDE_KEEP)

    def test_核心跨天首份保留十四天(self) -> None:
        """核心库仍留长周期回溯点，不被分层收紧挤掉。"""
        d0 = date(2026, 1, 1)
        with tempfile.TemporaryDirectory() as d:
            for i in range(DAILY_KEEP_DAYS + 3):
                day = (d0 + timedelta(days=i)).strftime("%Y%m%d")
                (Path(d) / f"garden.json{BAK_MARK}{day}_090000").write_text(
                    "{}", encoding="utf-8")
            _prune(Path(d) / "garden.json", keep=CORE_KEEP)
            self.assertEqual(len(_bak_names(d)), DAILY_KEEP_DAYS)


class CorruptQuarantineTest(unittest.TestCase):
    def test_损坏文件被改名留证(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "music.json"
            p.write_text("{not json", encoding="utf-8")
            q = json_store.quarantine_corrupt(p)
            self.assertIsNotNone(q)
            self.assertFalse(p.exists())
            self.assertEqual(q.read_text(encoding="utf-8"), "{not json")
            self.assertIn(".corrupt-", q.name)

    def test_同名隔离不覆盖前一份(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "music.json"
            p.write_text("bad", encoding="utf-8")
            first = json_store.quarantine_corrupt(p)
            p.write_text("bad2", encoding="utf-8")
            second = json_store.quarantine_corrupt(p)
            self.assertNotEqual(first, second)
            self.assertEqual(first.read_text(encoding="utf-8"), "bad")


class AtomicWriteSnapshotTest(unittest.TestCase):
    def test_连续写入快照不会被同秒覆盖成一份(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "garden.json"
            for i in range(12):
                atomic_write(p, {"v": i}, backup_keep=5)
            # 首份 + 最近 5 份；若同秒覆盖生效，这里只会剩 1 份
            self.assertGreaterEqual(len(_bak_names(d)), 6)
            self.assertEqual(p.read_text(encoding="utf-8").strip().count('"v"'), 1)


class SnapshotLinkTest(unittest.TestCase):
    """快照走硬链接：省掉整份复制，但绝不能让新写入改到旧快照。"""

    @staticmethod
    def _seed(d: str) -> Path:
        p = Path(d) / "garden.json"
        p.write_text('{"v": 1}', encoding="utf-8")
        return p

    def test_快照与主文件共享inode(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            p = self._seed(d)
            _snapshot(p, keep=10)
            if p.stat().st_ino == 0:                     # 文件系统不提供 inode
                self.skipTest("该文件系统不返回 inode")
            bak = Path(d) / _bak_names(d)[0]
            self.assertEqual(bak.stat().st_ino, p.stat().st_ino)
            self.assertEqual(p.stat().st_nlink, 2)

    def test_写入新内容不会改到旧快照(self) -> None:
        """硬链接最容易出事的地方：原地写会把旧快照一起改掉。"""
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "garden.json"
            for value in (1, 2, 3):
                atomic_write(p, {"v": value})
            contents = [json.loads((Path(d) / n).read_text(encoding="utf-8"))["v"]
                        for n in _bak_names(d)]
            self.assertEqual(contents, [1, 2])
            self.assertEqual(json.loads(p.read_text(encoding="utf-8"))["v"], 3)

    def test_链接失败时退回复制(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            p = self._seed(d)
            with mock.patch.object(json_store.os, "link", side_effect=OSError(18, "跨卷")):
                _snapshot(p, keep=10)
            bak = Path(d) / _bak_names(d)[0]
            self.assertEqual(bak.read_text(encoding="utf-8"), '{"v": 1}')
            self.assertEqual(bak.stat().st_nlink, 1)     # 是复制，不是链接


class ShrinkGuardTest(unittest.TestCase):
    """空库覆盖真实库时，旧内容必须还能捞回来。

    2026-12-06 实测：空库连写 6 次，把最近 5 份 `.bak` 全换成 0KB；有数据的只剩
    日快照。保护副本走 `.keep-` 前缀，不进 `_prune` 的轮转池。
    """

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)
        self.path = self.dir / "garden.json"

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _kept(self) -> list[Path]:
        return sorted(self.dir.glob(f"garden.json{json_store.KEEP_MARK}*"))

    def _write_big(self) -> None:
        atomic_write(self.path, {"nodes": ["x" * 2000] * 40})     # 约 80KB

    def test_大文件被写空时留下保护副本(self) -> None:
        self._write_big()
        before = self.path.read_bytes()
        atomic_write(self.path, {})
        kept = self._kept()
        self.assertEqual(len(kept), 1)
        self.assertEqual(kept[0].read_bytes(), before)            # 旧内容完整
        self.assertEqual(json.loads(self.path.read_text(encoding="utf-8")), {})

    def test_普通缩减不产生保护副本(self) -> None:
        self._write_big()
        atomic_write(self.path, {"nodes": ["x" * 2000] * 20})     # 约一半，不该触发
        self.assertEqual(self._kept(), [])

    def test_小文件不受影响(self) -> None:
        atomic_write(self.path, {"a": 1})
        atomic_write(self.path, {})
        self.assertEqual(self._kept(), [])

    def test_保护副本按份数封顶(self) -> None:
        self._write_big()
        for _ in range(4):
            atomic_write(self.path, {})
            self._write_big()
        self.assertEqual(len(self._kept()), json_store.KEEP_SLOTS)


if __name__ == "__main__":
    unittest.main()
