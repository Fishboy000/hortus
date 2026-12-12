"""备份链的体检与容错：断链、包被改过、轮转误删。

起因是一次真实事故：`full_*.zip` 被外部工具换成「只留 18 个独有附件」的精简包、
名字也改了，于是后面三个增量全部变成「点恢复就报基点不存在」。里面暴露出三类
问题，这里逐条钉住：
1. 造增量时只看基点文件在不在，不看这条链还回不回得到全量；
2. 轮转按份数删，会删掉还被更新的增量引用着的基点；
3. 导回只补当前库缺的附件，所以「链上缺件但活库齐全」不该整体失败——
   而以前 `plan_snapshot` 一律先要求整条链齐备。
全部用临时目录，绝不碰真实库。
"""

from __future__ import annotations

import json
import tempfile
import unittest
from datetime import datetime
import zipfile
from pathlib import Path
from unittest import mock

from app.data import backup_snapshot
from app.data.backup_chain import plan_restore, plan_snapshot
from app.data.backup_import import plan_import
from app.data.backup_snapshot import prune, prune_detail
from app.errors import AppError
from app.services.backup_service import BackupService


class TestBackupChainHealth(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.data = root / "data"
        self.backups = root / "backups"
        self.attachments = root / "attachments"
        self.restore = root / "restore"
        for path in (self.data, self.attachments, self.backups):
            path.mkdir(parents=True)
        (self.data / "garden.json").write_text('{"nodes": []}', encoding="utf-8")
        (self.data / "node_contents.json").write_text('{"1": {"c": "x"}}', encoding="utf-8")
        self.svc = BackupService(self.data, self.backups, self.attachments)

    def tearDown(self):
        self.tmp.cleanup()

    # ------------------------------------------------------------ 工具
    def write_att(self, rel: str, content: str = "x") -> None:
        path = self.attachments / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")

    def make(self, kind: str) -> str:
        return self.svc._folder.run(kind)["name"]

    def drop_member(self, name: str, member: str) -> None:
        """按原包复制一份、抽掉一个附件条目（清单照旧声明着）——审计里的「精简包」。"""
        src = self.backups / name
        tmp = self.backups / f".{name}.tmp"
        with zipfile.ZipFile(src) as zf, zipfile.ZipFile(tmp, "w") as out:
            for info in zf.infolist():
                if info.filename == member:
                    continue
                out.writestr(info, zf.read(info))
        tmp.replace(src)

    def read_manifest(self, name: str) -> dict:
        with zipfile.ZipFile(self.backups / name) as zf:
            return json.loads(zf.read("manifest.json").decode("utf-8"))

    def test_same_second_full_then_incr_keeps_creation_order(self):
        """同一秒里交替做全量/增量：新增量必须接刚做的全量，不能串到上一条增量。

        序号原先按 kind 各算各的，full_…_1 与 incr_…_1 同一秒撞名序，
        `latest_base` 按文件名排会把全量判得更旧，于是链错、轮转还护着旧增量。
        这里把时钟钉死在一秒上复现，不管真实测试跑到第几秒都该是绿的。
        """
        # 关键在秒边界：全量 1 在上一秒，增量 1 与全量 2 落在同一秒，
        # 两者名字同序；旧实现按文件名排会挑中 incr（i > f），把基点接错。
        clocks = [datetime(2026, 11, 20, 13, 31, 37)] + [
            datetime(2026, 11, 20, 13, 31, 38)] * 3

        class Clock:
            """钉住 now，strptime 仍交给真 datetime（parse_name 要靠它验时间戳）。"""

            @staticmethod
            def now():
                return clocks.pop(0)

            @staticmethod
            def strptime(*args, **kwargs):
                return datetime.strptime(*args, **kwargs)

        with mock.patch.object(backup_snapshot, "datetime", Clock):
            self.make("full")
            self.make("incr")
            full2 = self.make("full")
            second = self.make("incr")
        self.assertEqual(self.read_manifest(second)["base"], full2)
        # 序号仍按 kind 各算各的：incr_…_1 与 full_…_2 同秒同序，新增量叫 _2；
        # 同秒同序时 full 优先，下一增量要以这条新链的根为基点。
        self.assertEqual(second, "incr_20261120_133138_2.zip")

    # ------------------------------------------------------------ 链断在根上
    def test_incr_refuses_when_chain_root_is_gone(self):
        full = self.make("full")
        self.make("incr")
        (self.backups / full).rename(self.backups / f"unique_{full}")   # 外部改名，链根消失

        with self.assertRaises(AppError) as ctx:
            self.make("incr")
        self.assertIn("增量链已断", ctx.exception.message)

    def test_records_flag_incr_with_missing_base(self):
        full = self.make("full")
        incr = self.make("incr")
        (self.backups / full).unlink()

        items = {item["name"]: item for item in self.svc.records()["items"]}
        self.assertIn("基点备份不存在", items[incr]["problem"])
        self.assertFalse(items[incr]["restorable"])

    # ------------------------------------------------------------ 包被改过：导回可用、还原不行
    def test_import_works_when_live_already_has_everything(self):
        self.write_att("a.txt", "AAA")
        self.write_att("b/c.txt", "CCC")
        full = self.make("full")
        self.drop_member(full, "attachments/a.txt")        # 精简包：清单还写着 a.txt

        plan = plan_snapshot(self.backups, full)
        self.assertEqual(plan["unsourced"], ["a.txt"])

        imported = plan_import(self.backups, full, self.attachments)
        self.assertEqual(imported["missing"], [])          # 活库齐，不用从链上补
        self.assertEqual(imported["skipped"], 2)           # 两个都在库里，逐个跳过

    def test_import_refuses_when_live_also_lacks_it(self):
        self.write_att("a.txt", "AAA")
        full = self.make("full")
        self.drop_member(full, "attachments/a.txt")
        (self.attachments / "a.txt").unlink()              # 活库也没了

        with self.assertRaises(AppError) as ctx:
            plan_import(self.backups, full, self.attachments)
        self.assertIn("当前库里也没有", ctx.exception.message)

    def test_restore_to_folder_still_requires_every_attachment(self):
        self.write_att("a.txt", "AAA")
        full = self.make("full")
        self.drop_member(full, "attachments/a.txt")

        with self.assertRaises(AppError) as ctx:
            plan_restore(self.backups, full, self.restore)
        self.assertIn("无法完整还原", ctx.exception.message)

    # ------------------------------------------------------------ 轮转不许造孤儿
    def test_prune_spares_base_referenced_by_survivor(self):
        full = self.make("full")
        first = self.make("incr")
        second = self.make("incr")
        self.assertIn(full, self.read_manifest(first)["base"])

        removed = prune(self.backups, "incr", 1)           # 只留 1 份 → 想删 first
        self.assertEqual(removed, 0)                       # 但 second 的基点就是它
        self.assertTrue((self.backups / first).is_file())
        self.assertTrue((self.backups / second).is_file())

    def test_prune_spares_full_that_incr_still_needs(self):
        old_full = self.make("full")
        self.make("incr")                                  # 基点 = old_full
        new_full = self.make("full")

        removed = prune(self.backups, "full", 1)
        self.assertEqual(removed, 0)
        self.assertTrue((self.backups / old_full).is_file())
        self.assertTrue((self.backups / new_full).is_file())

    def test_prune_still_removes_free_increments(self):
        self.make("full")
        first = self.make("incr")
        self.make("full")                                  # 新全量：first 不再被引用
        self.make("incr")                                  # 基点 = 新全量

        detail = prune_detail(self.backups, "incr", 1)
        # 断言带上 failed：万一哪次真被外部程序锁住没删掉，报错要能直接看出原因，
        # 而不是只看到一个「0 != 1」。
        self.assertEqual(detail["removed"], 1, detail)
        self.assertEqual(detail["failed"], {}, detail)
        self.assertFalse((self.backups / first).is_file())

    # ------------------------------------------------------------ 被占用也不许静默
    def test_prune_retries_transient_lock_then_removes(self):
        """刚写完的 zip 常被杀软 / 索引器握住几百毫秒：重试后应该删得掉。"""
        self.make("full")
        first = self.make("incr")
        self.make("full")
        self.make("incr")

        real, calls = Path.unlink, []
        def flaky(path, *args, **kwargs):
            calls.append(path.name)
            if len(calls) <= 2:                            # 前两次报「正在使用」
                raise PermissionError(32, "另一个程序正在使用此文件")
            return real(path, *args, **kwargs)

        with mock.patch.object(Path, "unlink", flaky), \
                mock.patch.object(backup_snapshot.time, "sleep"):
            detail = prune_detail(self.backups, "incr", 1)
        self.assertEqual(detail["removed"], 1, detail)
        self.assertEqual(detail["failed"], {})
        self.assertEqual(calls, [first] * 3)               # 同一份重试到第三次才成
        self.assertFalse((self.backups / first).is_file())

    def test_prune_reports_package_it_could_not_delete(self):
        """重试到底仍被占着：removed 不虚报，failed 里点名，文件留着下次再删。"""
        self.make("full")
        first = self.make("incr")
        self.make("full")
        self.make("incr")

        real = Path.unlink
        def locked(path, *args, **kwargs):
            if path.name == first:
                raise PermissionError(32, "另一个程序正在使用此文件")
            return real(path, *args, **kwargs)

        with mock.patch.object(Path, "unlink", locked), \
                mock.patch.object(backup_snapshot.time, "sleep") as sleep:
            detail = prune_detail(self.backups, "incr", 1)
        self.assertEqual(detail["removed"], 0, detail)
        self.assertIn(first, detail["failed"])
        self.assertIn("正在使用", detail["failed"][first])
        self.assertEqual(sleep.call_count, 3)              # 4 次尝试 = 3 次退避
        self.assertEqual(prune(self.backups, "incr", 1), 1)   # 锁没了，下次照删
        self.assertFalse((self.backups / first).is_file())


if __name__ == "__main__":
    unittest.main()
