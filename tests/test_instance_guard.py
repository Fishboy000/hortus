"""单实例守卫的行为测试 —— 重点钉住「卡死」这条以前漏掉的分支。

判定依据是「pid 还活着 + 探活有应答」。旧版把「pid 活着但不应答」也归进
「没开」，于是第二次双击会再起一整套进程：两份同时写 `data/startpage.json`、
各开一块 WebView2（2026-11-16 06:37 整机内存见底那次的应用侧表现）。

这里不碰真端口、不碰真进程：`_pid_alive` / `_probe` 全部钉死，
标记文件落在临时目录（`LOCALAPPDATA` 指过去，`instance_dir()` 每次现读环境变量）。
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import main as entry
from app.platform import instance, instance_lock

URL = "http://127.0.0.1:1234/index.html"


class _Base(unittest.TestCase):
    def setUp(self) -> None:
        instance_lock.release_lock()     # 隔离上个用例可能留下的互斥锁
        self.addCleanup(instance_lock.release_lock)
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self._env = mock.patch.dict(os.environ, {"LOCALAPPDATA": str(self.root)})
        self._env.start()
        self.addCleanup(self._env.stop)
        self.addCleanup(self._tmp.cleanup)
        self.marker = instance.instance_file()
        p = mock.patch.object(instance, "_exe_name", return_value="pythonw.exe")
        self.exe = p.start()
        self.addCleanup(p.stop)

    def write_marker(self, pid: object = 4242, url: str = URL,
                     mode: str | None = "native") -> None:
        payload: dict = {"pid": pid, "url": url}
        if mode is not None:
            payload["mode"] = mode
        self.marker.write_text(json.dumps(payload), encoding="utf-8")

    def patch_alive(self, *values: bool):
        """按顺序返回，用完之后一直返回最后一个值（判定函数会被多次调用）。"""
        seq = list(values) or [True]
        state = {"i": 0}

        def fake(pid: int) -> bool:
            i = min(state["i"], len(seq) - 1)
            state["i"] += 1
            return seq[i]
        return mock.patch.object(instance, "_pid_alive", fake)

    def patch_probe(self, result: bool, seen: list | None = None):
        def fake(url: str, attempts: int = 1) -> bool:
            if seen is not None:
                seen.append((url, attempts))
            return result
        return mock.patch.object(instance, "_probe", fake)


class MarkerReading(_Base):
    """标记文件本身：缺失、半截、字段缺，都得当「没开」而不是抛异常。"""

    def test_missing_marker(self) -> None:
        self.assertIsNone(instance.find_running())
        self.assertIsNone(instance.find_stuck())

    def test_broken_json(self) -> None:
        self.marker.write_text('{"pid": 42, "url": ', encoding="utf-8")
        self.assertIsNone(instance.find_running())
        self.assertIsNone(instance.find_stuck())

    def test_missing_fields(self) -> None:
        self.marker.write_text(json.dumps({"mode": "native"}), encoding="utf-8")
        self.assertIsNone(instance.find_running())
        self.assertIsNone(instance.find_stuck())

    def test_payload_not_object(self) -> None:
        self.marker.write_text("[1, 2, 3]", encoding="utf-8")
        self.assertIsNone(instance.find_running())
        self.assertIsNone(instance.find_stuck())

    def test_mode_defaults_to_edge(self) -> None:
        self.write_marker(mode=None)
        with self.patch_alive(True), self.patch_probe(True):
            info = instance.find_running()
        self.assertIsNotNone(info)
        self.assertEqual(info["mode"], "edge")
        self.assertEqual(info["url"], URL)
        self.assertEqual(info["pid"], 4242)


class GuardState(_Base):
    """四态：没开 / 活得好 / 卡着 / 僵尸标记。"""

    def test_dead_pid_is_treated_as_not_running(self) -> None:
        self.write_marker()
        with self.patch_alive(False), self.patch_probe(True):
            self.assertIsNone(instance.find_running())
            self.assertIsNone(instance.find_stuck())

    def test_healthy_instance(self) -> None:
        self.write_marker()
        with self.patch_alive(True), self.patch_probe(True):
            info = instance.find_running()
            self.assertEqual(info, {"pid": 4242, "url": URL, "mode": "native"})
            # 活得好就不是「卡着」，两次判定结果不能互相打架
            self.assertIsNone(instance.find_stuck())

    def test_stuck_when_alive_but_silent(self) -> None:
        self.write_marker()
        with self.patch_alive(True), self.patch_probe(False):
            self.assertIsNone(instance.find_running())
            self.assertEqual(instance.find_stuck()["pid"], 4242)

    def test_stuck_probe_is_retried(self) -> None:
        """一次不应答可能是长 GC；判定卡死前要多探几次。"""
        self.write_marker()
        seen: list = []
        with self.patch_alive(True), self.patch_probe(False, seen):
            self.assertEqual(instance.find_stuck()["pid"], 4242)
        self.assertEqual(seen, [(URL, instance.STUCK_PROBES)])
        self.assertGreaterEqual(instance.STUCK_PROBES, 2)

    def test_exiting_process_is_not_stuck(self) -> None:
        """探活那几秒里进程退掉了 = 正在关闭，不能拦着用户重开。"""
        self.write_marker()
        with self.patch_alive(True, False), self.patch_probe(False):
            self.assertIsNone(instance.find_stuck())

    def test_pid_reused_by_other_program_is_not_stuck(self) -> None:
        """pid 被系统复用到别的程序上：宁可当成「没开」，也不能把人挡在门外。"""
        self.write_marker()
        self.exe.return_value = "chrome.exe"
        with self.patch_alive(True), self.patch_probe(False):
            self.assertIsNone(instance.find_stuck())

    def test_own_host_names_are_accepted(self) -> None:
        self.write_marker()
        for name in ("python.exe", "pythonw.exe"):
            self.exe.return_value = name
            with self.patch_alive(True), self.patch_probe(False):
                self.assertIsNotNone(instance.find_stuck(), name)
        self.assertEqual(instance.OWN_EXES, frozenset({"python.exe", "pythonw.exe"}))


class ClaimAndRelease(_Base):
    def test_claim_writes_current_process(self) -> None:
        instance.claim_instance(URL, mode="native")
        info = json.loads(self.marker.read_text(encoding="utf-8"))
        self.assertEqual(info["pid"], os.getpid())
        self.assertEqual(info["url"], URL)
        self.assertEqual(info["mode"], "native")

    def test_release_removes_own_marker(self) -> None:
        instance.claim_instance(URL, mode="native")
        instance.release_instance()
        self.assertFalse(self.marker.exists())

    def test_release_keeps_someone_elses_marker(self) -> None:
        """后起的实例可能已经改写标记，别把它的删了。"""
        self.write_marker(pid=os.getpid() + 1)
        instance.release_instance()
        self.assertTrue(self.marker.exists())

    def test_release_tolerates_broken_marker(self) -> None:
        self.marker.write_text("not json", encoding="utf-8")
        instance.release_instance()          # 不抛就算过
        self.assertTrue(self.marker.exists())


@unittest.skipUnless(os.name == "nt", "命名互斥锁只在 Windows 生效")
class NamedLock(_Base):
    """启动闸门必须是跨进程原子的，而不只是同进程里判断一下。"""

    def test_second_process_is_blocked_and_lock_releases_on_exit(self) -> None:
        repo = str(Path(__file__).resolve().parents[1])
        code = (
            "import sys, time\n"
            f"sys.path.insert(0, r'{repo}')\n"
            "from app.platform.instance_lock import acquire_lock\n"
            "print(acquire_lock(), flush=True)\n"
            "time.sleep(2)\n"
        )
        env = os.environ.copy()
        env.pop("GARDEN_HOME", None)
        child = subprocess.Popen(
            [sys.executable, "-c", code], env=env,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, encoding="utf-8")
        try:
            self.assertEqual(child.stdout.readline().strip(), "True")
            # 子进程正拿着锁：父进程不能再抢到
            self.assertFalse(instance_lock.acquire_lock())
        finally:
            child.terminate()
            try:
                child.wait(timeout=5)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()
            child.stdout.close()
            child.stderr.close()
        # 进程退出（哪怕被 terminate）系统会自动释放；不能留下「打不开」的锁
        for _ in range(20):
            if instance_lock.acquire_lock():
                break
            time.sleep(0.1)
        self.assertTrue(instance_lock._lock_handle is not None)
        instance_lock.release_lock()


class HomeIsolation(unittest.TestCase):
    """标记目录怎么选：正式版落 LOCALAPPDATA，演示 / 测试实例落 GARDEN_HOME。"""

    def test_home_puts_marker_under_runtime(self) -> None:
        """设了 GARDEN_HOME 就不能再占正式版那份实例标记。"""
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "demo"
            env = {
                "GARDEN_HOME": str(home),
                "LOCALAPPDATA": str(Path(tmp) / "appdata"),
            }
            with mock.patch.dict(os.environ, env):
                marker = instance.instance_file()
            self.assertEqual(marker, home / ".runtime" / "instance.json")
            self.assertTrue((home / ".runtime").is_dir())
            # 正式版那份一个字节都不该被创建
            self.assertFalse((Path(tmp) / "appdata" / "DigitalGardenV2").exists())

    def test_no_home_falls_back_to_localappdata(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp) / "appdata"
            with mock.patch.dict(os.environ, {"LOCALAPPDATA": str(base)}):
                os.environ.pop("GARDEN_HOME", None)
                marker = instance.instance_file()
            self.assertEqual(marker, base / "DigitalGardenV2" / "instance.json")


class LaunchGate(_Base):
    """main.guard_instance：决定「继续启动 / 亮窗 / 拦下」。"""

    def setUp(self) -> None:
        super().setUp()
        self.args = SimpleNamespace(no_open=False, force=False)
        p = mock.patch.object(entry, "reopen_existing")
        self.reopen = p.start()
        self.addCleanup(p.stop)
        p2 = mock.patch.object(entry, "_alert")
        self.alert = p2.start()
        self.addCleanup(p2.stop)
        p3 = mock.patch.object(entry, "acquire_lock", return_value=True)
        self.acquire = p3.start()
        self.addCleanup(p3.stop)
        p4 = mock.patch.object(entry, "release_lock")
        self.release = p4.start()
        self.addCleanup(p4.stop)

    def guard(self, running=None, stuck=None) -> int | None:
        with mock.patch.object(entry, "find_running", return_value=running), \
             mock.patch.object(entry, "find_stuck", return_value=stuck):
            return entry.guard_instance(self.args)

    def test_nothing_running_starts(self) -> None:
        self.assertIsNone(self.guard())
        self.reopen.assert_not_called()
        self.release.assert_not_called()     # 继续启动时必须一直握着闸门

    def test_second_launch_blocked_while_first_is_starting(self) -> None:
        """第一次还没写完 marker，第二次也不能再起一套。"""
        self.acquire.return_value = False
        self.assertEqual(self.guard(), 1)
        self.reopen.assert_not_called()
        self.alert.assert_called_once()

    def test_running_releases_start_lock(self) -> None:
        info = {"pid": 7, "url": URL, "mode": "native"}
        self.assertEqual(self.guard(running=info), 0)
        self.release.assert_called_once()

    def test_stuck_releases_start_lock(self) -> None:
        stuck = {"pid": 9, "url": URL, "mode": "native"}
        self.assertEqual(self.guard(stuck=stuck), 1)
        self.release.assert_called_once()

    def test_running_opens_existing_and_exits_zero(self) -> None:
        info = {"pid": 7, "url": URL, "mode": "native"}
        self.assertEqual(self.guard(running=info), 0)
        self.reopen.assert_called_once_with(info)

    def test_running_with_no_open_still_exits_zero(self) -> None:
        self.args.no_open = True
        self.assertEqual(self.guard(running={"pid": 7, "url": URL, "mode": "edge"}), 0)
        self.reopen.assert_not_called()

    def test_json_probe_routes_second_launch_to_existing_window(self) -> None:
        self.write_marker()
        response = mock.MagicMock()
        response.__enter__.return_value.status = 200
        with mock.patch.object(instance, "_pid_alive", return_value=True), \
             mock.patch.object(instance.urllib.request, "urlopen",
                               return_value=response) as urlopen:
            self.assertEqual(entry.guard_instance(self.args), 0)
        self.reopen.assert_called_once_with(
            {"pid": 4242, "url": URL, "mode": "native"})
        self.alert.assert_not_called()
        request = urlopen.call_args.args[0]
        self.assertEqual(request.full_url, f"{URL.rsplit('/index.html', 1)[0]}/api/nodes_stats")
        self.assertEqual(request.data, b"{}")
        self.assertEqual(request.get_method(), "POST")
        self.assertEqual(request.get_header("Content-type"), "application/json")

    def test_stuck_blocks_second_instance(self) -> None:
        self.assertEqual(self.guard(stuck={"pid": 9, "url": URL, "mode": "native"}), 1)
        self.reopen.assert_not_called()      # 卡死的窗口叫回来只会更懵
        self.alert.assert_called_once()      # pythonw 下必须弹框，否则等于没提示

    def test_stuck_can_be_overridden(self) -> None:
        self.args.force = True
        self.assertIsNone(self.guard(stuck={"pid": 9, "url": URL, "mode": "native"}))
        self.alert.assert_not_called()


class LaunchMode(unittest.TestCase):
    """启动外壳分流：默认原生、--app 才回 Edge 应用窗口。"""

    def test_shell_mode(self) -> None:
        cases = [
            ([], "native"),
            (["--window"], "native"),
            (["--native"], "native"),
            (["--app"], "app"),
            (["--browser"], "browser"),
            (["--no-open"], "serve"),
            (["--pywebview"], "pywebview"),
        ]
        for argv, want in cases:
            with self.subTest(argv=argv):
                self.assertEqual(entry._shell_mode(entry.parse_args(argv)), want)


if __name__ == "__main__":
    unittest.main()
