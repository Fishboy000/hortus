"""白板观察层的纯逻辑自检：调用 node 跑 tools/_wb_observe_check.js。

前端只在浏览器里跑，但 wb-observe / wb-model / wb-ref-locate 都是纯逻辑，
用 vm 起一个只有 window.Garden 的沙箱就能验，不必起 CDP。没有 node 的环境跳过，
不让 CI 因为缺运行时变红。
"""
from __future__ import annotations

import shutil
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "tools" / "_wb_observe_check.js"


class ObserveCase(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "本机没有 node，跳过前端纯逻辑自检")
    def test_observe_contract(self):
        proc = subprocess.run([shutil.which("node"), str(SCRIPT)],
                              cwd=str(ROOT), capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=60)
        self.assertEqual(proc.returncode, 0,
                         f"stdout:\n{proc.stdout}\nstderr:\n{proc.stderr}")
        self.assertIn("[PASS]", proc.stdout)


if __name__ == "__main__":
    unittest.main()
