"""安卓嵌入入口（app/mobile_entry.py）冒烟：子进程 + 临时 GARDEN_HOME，不碰真实 data/。"""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _clean_env() -> dict:
    env = dict(os.environ)
    for name in ("GARDEN_HOME", "GARDEN_DATA_DIR", "GARDEN_WEB_DIR",
                 "GARDEN_LEGACY_DATA_DIR", "GARDEN_ATTACHMENTS_DIR"):
        env.pop(name, None)
    return env


def _run(args: list, env: dict, timeout: int = 180) -> subprocess.CompletedProcess:
    return subprocess.run(args, cwd=str(ROOT), env=env, capture_output=True,
                          text=True, encoding="utf-8", errors="replace", timeout=timeout)


class TestMobileEntry(unittest.TestCase):
    def test_selftest_uses_temp_home_only(self):
        """起服务、自检首页 + 只读接口；数据全落临时 home，真实库 mtime 不变。"""
        real = ROOT / "data" / "garden.json"
        before = real.stat().st_mtime_ns if real.exists() else None
        with tempfile.TemporaryDirectory() as home:
            proc = _run([sys.executable, "-m", "app.mobile_entry",
                         "--home", home, "--selftest"], _clean_env())
            self.assertEqual(proc.returncode, 0,
                             msg=(proc.stdout or "") + (proc.stderr or ""))
            self.assertIn("[手机端] 自检通过", proc.stdout)
            # 手机端地址必须带 host=mobile：前端 boot-theme.js 靠它首帧挂 data-host；
            # 同时带 theme（新库默认 light）：首帧底色不依赖随机端口下的 localStorage
            self.assertIn("index.html?host=mobile&theme=light&accent=fjord", proc.stdout)
            # 固定回环端口：同一 origin 才能跨启动保留 localStorage 目录缓存
            self.assertIn("127.0.0.1:17321/index.html", proc.stdout)
            self.assertTrue((Path(home) / "data").is_dir())
            self.assertTrue((Path(home) / "logs").is_dir())
        after = real.stat().st_mtime_ns if real.exists() else None
        self.assertEqual(before, after)

    def test_web_dir_env_override(self):
        """GARDEN_WEB_DIR 能改前端静态目录（安卓把 web/ 解压到应用目录后指过来）。"""
        with tempfile.TemporaryDirectory() as web:
            env = _clean_env()
            env["GARDEN_WEB_DIR"] = web
            code = "from app.config import WEB_DIR; print(WEB_DIR)"
            proc = _run([sys.executable, "-c", code], env)
            self.assertEqual(proc.returncode, 0, msg=proc.stderr)
            self.assertEqual(Path(proc.stdout.strip()).resolve(), Path(web).resolve())

    def test_mobile_export_dir_skips_folder_dialog(self):
        """安卓端没有系统文件夹选择器：直接落到共享目录 exports/，导出菜单在手机上可用。"""
        with tempfile.TemporaryDirectory() as home:
            env = _clean_env()
            env["GARDEN_HOME"] = home
            env["GARDEN_DEVICE_KIND"] = "mobile"
            code = ("from app.platform.folder_picker import pick_directory; "
                    "from app.config import CONFIG; "
                    "p = pick_directory('选择导出位置', ''); "
                    "print(p); print(CONFIG['export_dir'])")
            proc = _run([sys.executable, "-c", code], env)
            self.assertEqual(proc.returncode, 0, msg=proc.stderr)
            got, expected = proc.stdout.strip().splitlines()
            self.assertEqual(Path(got).resolve(), Path(expected).resolve())
            self.assertTrue(Path(got).is_dir())
            self.assertEqual(Path(got).name, "exports")


if __name__ == "__main__":
    unittest.main()