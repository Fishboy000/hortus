"""锁定后明文缓存泄漏的静态护栏（2026-11-17 加密 P0）。

行为验证在隔离实例冒烟里做；这里钉住三条已经踩过的坑，防顺手删掉：

1. 锁定瞬间必须全清正文缓存（只清当前节点会漏给悬停卡 / 切回旧笔记）。
2. edit.js 的缓存命中路径必须先判「加密且锁定」，否则旧明文直接灌进编辑器。
3. 悬停卡锁定态不走缓存也不发请求，只画加密占位。
"""

from __future__ import annotations

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


def _func(src: str, name: str) -> str:
    start = src.index(f"function {name}(")
    depth = 0
    steps = {"{": 1, "}": -1}
    for i in range(src.index("{", start), len(src)):
        depth += steps.get(src[i], 0)
        if src[i] == "}" and depth == 0:
            return src[start:i + 1]
    raise AssertionError(f"{name} 函数体没找到")


class TestLockClearsAllCache(unittest.TestCase):
    def test_reloadEncryptionView_锁定时全清缓存与编辑器(self):
        body = _func(_read("web/js/app.js"), "reloadEncryptionView")
        self.assertIn("prevUnlocked && !unlocked", body)
        self.assertIn("store.clearContents()", body)
        self.assertIn("shell.editor.clear()", body)

    def test_全清只在明确的整库刷新分支里(self):
        # clearContents 出现在 reloadLibrary（整库恢复）、refreshAfterSync（互联同步写回后
        # 重拉正文与树，保留当前节点视图）与 reloadEncryptionView（解锁转锁定全清）；
        # 其它单点刷新只清当前节点，别把三处混为一谈。
        src = _read("web/js/app.js")
        # refreshAfterSync 可带 keepId 保留正在编辑的那篇：三个整库刷新分支都在，
        # 其中锁定分支仍必须是全清（上一测试单独钉住）。
        self.assertEqual(src.count("store.clearContents("), 3)
        self.assertIn("store.clearContents(keepEditor ? openId : undefined)", src)


class TestEnsureContentGuard(unittest.TestCase):
    def test_缓存命中前先判锁定(self):
        body = _func(_read("web/js/views/edit.js"), "ensureContent")
        self.assertIn("node.is_encrypted", body)
        self.assertIn("G.encryption.state().unlocked", body)
        hit = re.search(r"if \(cached !== undefined[^)]*\)", body)
        self.assertIsNotNone(hit)
        self.assertIn("!locked", hit.group(0))


class TestHovercardGuard(unittest.TestCase):
    def test_锁定态先于缓存读取返回(self):
        body = _func(_read("web/js/components/hovercard.js"), "show")
        guard = body.index("fillLocked(node)")
        cache = body.index("store.contentOf(node.id)")
        self.assertLess(guard, cache)
        self.assertIn("node.is_encrypted", body)
        self.assertIn("!G.encryption.state().unlocked", body)

    def test_占位文案不暴露正文(self):
        body = _func(_read("web/js/components/hovercard.js"), "fillLocked")
        self.assertIn("已加密，解锁后可见", body)
        self.assertNotIn("previewText", body)


if __name__ == "__main__":
    unittest.main()