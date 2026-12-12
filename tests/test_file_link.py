# -*- coding: utf-8 -*-
"""正文里的本地文件链接：`[原文](C:\\...\\示例网页.html)`。

两段各管一头，合起来才叫「点得开」：

  1. 前端 `markdown.js` 把它渲染成 `.md-filelink`（以前落到 md-link-plain，只剩文字）；
     `attlinks.toFileUrl` 把磁盘路径编成 `file://`，网页交内置浏览器。
  2. 后端 `local_page` 判「这条 file:// 是不是真实存在的网页」（宿主放行用），
     `AttachmentOps.open_path` 处理其余后缀（交系统默认程序）。

这里的 URL 都用前端同一个 `encodeURI` 口径生成，专门覆盖中文路径的编码往返——
这一环对不上，表现就是「点了没反应」，查起来又像后端没实现。
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest import mock
from urllib.parse import quote

from app.errors import ATTACHMENT_NOT_FOUND, DENIED, AppError
from app.platform.browser_url import local_page, openable
from app.services import attachment_ops as ops_mod
from app.services.attachment_ops import AttachmentOps


def to_file_url(path: Path) -> str:
    """与 web/js/components/attlinks.js::toFileUrl 同口径（正斜杠 + encodeURI）。"""
    return "file:///" + quote(str(path).replace("\\", "/"))


class TestLocalPage(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.page = self.dir / "示例网页.html"
        self.page.write_text("<p>x</p>", encoding="utf-8")
        self.pdf = self.dir / "报告.pdf"
        self.pdf.write_bytes(b"%PDF-1.4")

    def test_html_page_allowed(self):
        self.assertTrue(local_page(to_file_url(self.page)))

    def test_chinese_path_roundtrip(self):
        # 前端 encodeURI 出的是百分号编码，后端必须解回中文才找得到文件
        url = to_file_url(self.page)
        self.assertIn(quote(self.page.name), url)
        self.assertTrue(local_page(url))

    def test_other_suffix_rejected(self):
        # 非 HTML 交给 WebView2 只会变成下载，不是「打开网页」该有的样子
        self.assertFalse(local_page(to_file_url(self.pdf)))

    def test_missing_file_rejected(self):
        self.assertFalse(local_page(to_file_url(self.dir / "nope.html")))

    def test_not_a_file_url(self):
        # 裸磁盘路径不是 URL：宿主只认 file://，正文里若把路径涂成 href 也不该被导航
        for url in ("https://a.b/c.html", "", None, "about:blank",
                    str(self.page), "//a.b/x.html"):
            self.assertFalse(local_page(url), url)


class TestOpenable(unittest.TestCase):
    """宿主 open_external 的唯一闸门：网页，或本地存在的 HTML。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.page = self.dir / "a.html"
        self.page.write_text("<p>x</p>", encoding="utf-8")
        self.pdf = self.dir / "a.pdf"
        self.pdf.write_bytes(b"%PDF")

    def test_http_and_local_page(self):
        self.assertTrue(openable("https://a.b/c"))
        self.assertTrue(openable("http://127.0.0.1:1/x"))
        self.assertTrue(openable(to_file_url(self.page)))

    def test_shells_and_missing_dropped(self):
        for url in ("", None, "about:blank", "data:text/html,<p>x</p>",
                    "blob:https://a.b/u", to_file_url(self.pdf),
                    to_file_url(self.dir / "没有了.html")):
            self.assertFalse(openable(url), url)


class TestOpenPath(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.txt = self.dir / "笔记.txt"
        self.txt.write_text("x", encoding="utf-8")

    def _ops(self) -> AttachmentOps:
        ops = AttachmentOps.__new__(AttachmentOps)
        ops.deny = {"exe", "bat", "ps1"}
        ops.open_gap = 0.0                     # 不节流，免得两条用例互相挡
        ops._opened = {}
        return ops

    def _opened_with(self, raw: str) -> Path:
        seen = []
        with mock.patch.object(ops_mod, "_launch", side_effect=seen.append):
            self._ops().open_path(raw)
        self.assertEqual(len(seen), 1, "应当只交给系统程序一次")
        return seen[0]

    def test_backslash_path(self):
        path = self._opened_with(str(self.txt))
        self.assertEqual(path.name, "笔记.txt")
        self.assertTrue(path.is_absolute())

    def test_file_url_path(self):
        # 前端可能直接给出 file://（正文本身就这么写的）
        path = self._opened_with(to_file_url(self.txt))
        self.assertEqual(path.name, "笔记.txt")

    def test_relative_rejected(self):
        with self.assertRaises(AppError) as ctx:
            self._ops().open_path("网络资讯/示例网页.html")
        self.assertIn("绝对路径", str(ctx.exception))

    def test_missing_file(self):
        with self.assertRaises(AppError) as ctx:
            self._ops().open_path(str(self.dir / "没有这个.pdf"))
        self.assertEqual(ctx.exception.code, ATTACHMENT_NOT_FOUND)

    def test_directory_rejected(self):
        with self.assertRaises(AppError) as ctx:
            self._ops().open_path(str(self.dir))
        self.assertEqual(ctx.exception.code, ATTACHMENT_NOT_FOUND)

    def test_executable_denied(self):
        exe = self.dir / "装点什么.exe"
        exe.write_bytes(b"MZ")
        with self.assertRaises(AppError) as ctx:
            self._ops().open_path(str(exe))
        self.assertEqual(ctx.exception.code, DENIED)

    def test_empty(self):
        for raw in ("", "   ", None):
            with self.assertRaises(AppError):
                self._ops().open_path(raw)


if __name__ == "__main__":
    unittest.main()
