"""设置页拆分护栏（2026-12-15）。

登录凭据只能有一个写入口：设置 → 安全与加密。登录页只留背景图；
恢复码流程必须挂在加密组件里，不能又退回「设置时静默不生成、忘了就锁死」。
"""

from __future__ import annotations

import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


class TestSettingsSplit(unittest.TestCase):
    def test_登录页只剩背景图(self):
        src = read("web/js/components/settings-login.js")
        self.assertIn("登录背景图", src)
        self.assertNotIn("authChangePassword", src)
        self.assertNotIn("authSetDisabled", src)
        self.assertIn("label: '登录页'", src)

    def test_安全页接管登录凭据与笔记加密(self):
        src = read("web/js/components/settings-security.js")
        self.assertIn("label: '安全与加密'", src)
        self.assertIn("authChangePassword", src)
        self.assertIn("authSetDisabled", src)
        self.assertIn("G.encryption.promptRecoveryUnlock", src)
        self.assertIn("G.encryption.promptNewRecovery", src)

    def test_恢复码弹窗必须确认保存(self):
        src = read("web/js/components/encryption-recovery.js")
        self.assertIn("function showCode", src)
        self.assertIn("我已保存到安全位置", src)
        self.assertIn("data-saved", src)
        self.assertIn("done.disabled = !check.checked", src)
        self.assertIn("mask.appendChild(form)", src)          # 只建遮罩不挂表单 = 全屏空白锁死
        self.assertIn("encryption-recovery.js", read("web/index.html"))

    def test_加密弹窗必须声明为模态(self):
        """设置页也是 aria-modal；加密弹窗不声明就会被焦点陷阱拉回设置页，输入框打不了字。"""
        enc = read("web/js/components/encryption.js")
        self.assertIn("form.setAttribute('role', 'dialog')", enc)
        self.assertIn("form.setAttribute('aria-modal', 'true')", enc)
        recovery = read("web/js/components/encryption-recovery.js")
        self.assertIn("form.setAttribute('role', 'dialog')", recovery)
        self.assertIn("form.setAttribute('aria-modal', 'true')", recovery)

    def test_加密状态区分未设置与已设置(self):
        src = read("web/js/components/settings-security.js")
        self.assertIn("尚未设置主密码。设置后才能加密笔记。", src)
        self.assertIn("如果这不是你设置的，可以清除这段未使用的加密设置。", src)
        self.assertIn("清除未使用的加密设置", src)
        self.assertIn("const empty = count === 0", src)
        self.assertIn("锁定后可清除这段未使用的加密设置。", src)
        self.assertIn("refs.encActions.appendChild(action('立即锁定', doLock));", src)

    def test_快捷记录也声明为模态(self):
        """快捷记录也会盖在设置页上；不声明 aria-modal 会被设置页的焦点陷阱抢焦点。"""
        src = read("web/js/components/quicknote-dom.js")
        self.assertIn("dlg.setAttribute('role', 'dialog')", src)
        self.assertIn("dlg.setAttribute('aria-modal', 'true')", src)

    def test_脚本与样式已接线(self):
        html = read("web/index.html")
        self.assertIn("css/settings-security.css", html)
        self.assertIn("js/components/settings-security.js", html)
        self.assertLess(html.index("settings-login.js"), html.index("settings-security.js"))


if __name__ == "__main__":
    unittest.main()