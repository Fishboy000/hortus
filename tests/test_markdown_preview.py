# -*- coding: utf-8 -*-
"""本地 Markdown 在内置浏览器里打开（`/preview?p=`），不再弹 Typora。

为什么要绕一层预览页：Chromium 没有 .md 渲染器，`file://` 打开的是一屏纯文本
或直接下载。所以后端拼一页、前端用正文那份 `markdown.js` 排版——排版必须和正文区
一模一样，不能两套口径（这也是没在后端引 Markdown 库的原因）。

这里钉四件事：
  1. `preview_url` 的编码：中文 / 空格 / `#` 都要能过，`#` 漏了会被当锚点只显示半页；
  2. 服务端只收绝对路径 + md 后缀，别的后缀一律拒（这条口子是只读的，但不能读什么给什么）；
  3. 正文里的 `</script>` 不能提前闭合脚本块（经典注入，会让后半篇当 HTML 执行）；
  4. 只认回环 Host、拒 cross-site（挡 DNS rebinding 与「别的网页借 iframe 读本机笔记」）。
"""

from __future__ import annotations

import http.client
import json
import os
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock
from urllib.parse import quote

from app.config import WEB_DIR
from app.core import attachment_kind, preview_link
from app.errors import DENIED
from app.platform import http_preview
from app.platform.browser_url import openable
from app.platform.http_server import WebServer
from app.services import attachment_ops as ops_mod
from app.services.attachment_ops import AttachmentOps


class TestPreviewLink(unittest.TestCase):
    def test_same_path_and_suffixes_as_platform(self):
        """core 拼地址、platform 收地址，两层不许 import 对方，只能靠测试钉齐。"""
        self.assertEqual(preview_link.PREVIEW_PATH, http_preview.PREVIEW_PATH)
        self.assertEqual({"." + s for s in preview_link.SUFFIXES}, http_preview.SUFFIXES)
        self.assertEqual({"." + s for s in attachment_kind.MARKDOWN_SUFFIXES},
                         http_preview.SUFFIXES)

    def test_encodes_cjk_space_and_hash(self):
        # 路径运行时拼（避开「硬编码绝对路径」禁区）：要验的是编码，不是盘符
        url = preview_link.preview_url(Path(tempfile.gettempdir()) / "笔记 #1.md")
        self.assertTrue(url.startswith("/preview?p="), url)
        self.assertNotIn(" ", url)
        self.assertNotIn("笔记", url)                  # 中文必须百分号编码
        self.assertNotIn("#", url)                     # `#` 会被当成锚点，只显示半页

    def test_roundtrip_through_server(self):
        from urllib.parse import unquote
        raw = str(Path(tempfile.gettempdir()) / "示例网页 #1.md")
        encoded = preview_link.preview_url(raw).split("p=", 1)[1]
        self.assertEqual(unquote(encoded), raw)


class TestOpsBranches(unittest.TestCase):
    """只钉分支：`_safe` / `_abs_file` 打桩，真文件放临时目录。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.att = self.root / "attachments" / "甲"
        self.att.mkdir(parents=True)

    def _ops(self, gap: float = 0.0) -> AttachmentOps:
        ops = AttachmentOps.__new__(AttachmentOps)
        ops.deny = {"exe", "bat", "ps1"}
        ops.open_gap = gap
        ops._opened = {}
        return ops

    def _file(self, name: str, text: str = "# 标题") -> Path:
        path = self.att / name
        path.write_text(text, encoding="utf-8")
        return path

    def _open(self, ops, path, in_app):
        with mock.patch.object(ops, "_safe", return_value=path), \
                mock.patch.object(ops_mod, "probe_readable", return_value=""), \
                mock.patch.object(ops_mod, "_launch") as launch:
            res = ops.open("att_x", in_app)
        return res, launch

    def _open_path(self, ops, path, in_app):
        with mock.patch.object(ops_mod, "_abs_file", return_value=path), \
                mock.patch.object(ops_mod, "probe_readable", return_value=""), \
                mock.patch.object(ops_mod, "_launch") as launch:
            res = ops.open_path(str(path), in_app)
        return res, launch

    def test_markdown_in_app_returns_preview_url(self):
        path = self._file("人物记录 #1.md")
        res, launch = self._open(self._ops(), path, True)
        self.assertTrue(res["web_url"].startswith("/preview?p="), res["web_url"])
        self.assertIn("%23", res["web_url"])
        launch.assert_not_called()                     # 不许再弹 Typora

    def test_markdown_without_in_app_launches_system(self):
        """Edge 应用窗口 / 普通浏览器没有内置浏览器，仍交系统编辑器。"""
        path = self._file("人物记录.md")
        res, launch = self._open(self._ops(), path, False)
        self.assertNotIn("web_url", res)
        self.assertEqual(launch.call_count, 1)

    def test_md_extension_also_previewed(self):
        path = self._file("说明.markdown")
        res, launch = self._open(self._ops(), path, True)
        self.assertIn("/preview?p=", res["web_url"])
        launch.assert_not_called()

    def test_body_path_markdown_previewed(self):
        """正文里手写的绝对路径：同一条预览通道，且不需要附件记录。"""
        path = self.root / "外部.md"
        path.write_text("# 外部", encoding="utf-8")
        res, launch = self._open_path(self._ops(), path, True)
        self.assertIn("/preview?p=", res["web_url"])
        launch.assert_not_called()

    def test_body_path_without_in_app_launches_system(self):
        path = self.root / "外部.md"
        path.write_text("# 外部", encoding="utf-8")
        res, launch = self._open_path(self._ops(), path, False)
        self.assertNotIn("web_url", res)
        self.assertEqual(launch.call_count, 1)

    def test_html_body_path_still_launches_system(self):
        """正文里的 .html 由前端直接 hostOpen（file://），后端这条不抢活。"""
        path = self.root / "页.html"
        path.write_text("<p>x</p>", encoding="utf-8")
        res, launch = self._open_path(self._ops(), path, True)
        self.assertNotIn("web_url", res)
        self.assertEqual(launch.call_count, 1)

    def test_deny_suffix_wins(self):
        path = self._file("x.exe", "MZ")
        ops = self._ops()
        with mock.patch.object(ops, "_safe", return_value=path):
            with self.assertRaises(Exception) as ctx:
                ops.open("att_x", True)
        self.assertEqual(getattr(ctx.exception, "code", None), DENIED)

    def test_throttle_shared_with_preview_branch(self):
        path = self._file("a.md")
        ops = self._ops(gap=5.0)
        self._open(ops, path, True)
        with mock.patch.object(ops, "_safe", return_value=path), \
                mock.patch.object(ops_mod, "probe_readable", return_value=""):
            with self.assertRaises(Exception) as ctx:
                ops.open("att_x", True)
        self.assertEqual(getattr(ctx.exception, "code", None), "RATE_LIMITED")


class TestHandlerPassesFlag(unittest.TestCase):
    """路径随便给一个字符串就行：handler 只透传，校验在 ops 里。"""

    def test_in_app_forwarded(self):
        from app.api.handlers.attachments import AttachmentsApi
        ops = mock.Mock()
        ops.open_path.return_value = {"opened": True}
        AttachmentsApi(service=None, ops=ops).open_path({"path": "笔记.md", "in_app": True})
        self.assertEqual(ops.open_path.call_args.args, ("笔记.md", True))

    def test_defaults_to_false(self):
        from app.api.handlers.attachments import AttachmentsApi
        ops = mock.Mock()
        ops.open_path.return_value = {"opened": True}
        AttachmentsApi(service=None, ops=ops).open_path({"path": "笔记.md"})
        self.assertEqual(ops.open_path.call_args.args, ("笔记.md", False))


class TestPreviewEndpoint(unittest.TestCase):
    """真起一个 http 服务：静态资源的相对路径、Host 校验、注入转义都要过一遍。"""

    @classmethod
    def setUpClass(cls):
        cls.server = WebServer(WEB_DIR, "127.0.0.1", 0)
        cls.server.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.stop()

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def _get(self, url: str, headers: dict | None = None):
        conn = http.client.HTTPConnection("127.0.0.1", self.server.port, timeout=5)
        try:
            conn.request("GET", url, headers=headers or {})
            res = conn.getresponse()
            return res.status, res.read().decode("utf-8", "replace")
        finally:
            conn.close()

    def _md(self, name: str, text: str) -> Path:
        path = self.root / name
        path.write_text(text, encoding="utf-8")
        return path

    def test_renders_shell_and_embeds_source(self):
        path = self._md("笔记.md", "# 标题\n\n正文一段。")
        status, body = self._get(preview_link.preview_url(path))
        self.assertEqual(status, 200)
        self.assertIn('id="doc-src"', body)
        self.assertIn("/js/markdown.js", body)         # 排版复用正文那份渲染器
        self.assertIn("/css/markdown.css", body)
        payload = json.loads(body.split('id="doc-src">', 1)[1].split("</script>", 1)[0])
        self.assertEqual(payload["name"], "笔记.md")
        self.assertIn("正文一段。", payload["text"])

    def test_script_tag_in_body_is_escaped(self):
        """正文里写 `</script>` 不能提前闭合脚本块，否则后半篇会被当 HTML 执行。"""
        path = self._md("坏的.md", "前文\n\n</script><img src=x onerror=alert(1)>\n\n后文")
        status, body = self._get(preview_link.preview_url(path))
        self.assertEqual(status, 200)
        embedded = body.split('id="doc-src">', 1)[1].split("</script>", 1)[0]
        self.assertNotIn("</script>", embedded)
        self.assertIn("<\\/script>", embedded)
        payload = json.loads(embedded)
        self.assertIn("</script>", payload["text"])     # 还原后仍是原文

    def test_boot_theme_runs_before_stylesheets(self):
        """首帧底色脚本必须排在所有 `<link rel=stylesheet>` 之前。

        外链 CSS 是 render-blocking 的，但到达之前浏览器会先按默认白铺一帧。
        脚本放到后面就等于「白已经闪完了才设色」，改了等于没改。
        """
        path = self._md("顺序.md", "# 顺序")
        _, body = self._get(preview_link.preview_url(path))
        boot = body.index("dg-theme")
        first_css = body.index('<link rel="stylesheet"')
        self.assertLess(boot, first_css)

    def test_notice_page_also_has_boot_theme(self):
        """出错页同样会白闪——它也是同一片浏览器表面。"""
        _, body = self._get("/preview?p=" + quote(str(self.root / "不存在.md")))
        self.assertIn("dg-theme", body)
        self.assertLess(body.index("dg-theme"), body.index('<link rel="stylesheet"'))

    def test_boot_colors_match_tokens_css(self):
        """内联色值必须与 tokens.css 的 `--bg` 同值，否则「先深灰后浅灰」又是一次闪。"""
        from app.platform import http_preview
        text = (WEB_DIR / "css" / "tokens.css").read_text(encoding="utf-8")
        # 第一条是 :root（浅色）、第二条是 [data-theme="dark"]。不用 split 找段落——
        # 文件开头的注释里就写着 `[data-theme="dark"]`，按字符串切会在那儿断。
        found = re.findall(r"--bg:\s*(#[0-9a-fA-F]{6})", text)
        self.assertGreaterEqual(len(found), 2, found)
        self.assertEqual(http_preview.BOOT_BG["light"].lower(), found[0].lower())
        self.assertEqual(http_preview.BOOT_BG["dark"].lower(), found[1].lower())

    def test_preview_css_paints_html_background(self):
        """首帧脚本在 DOMContentLoaded 会让出内联色，`html` 得自己有一条。

        少了这条，让位那一刻露出的是浏览器默认白——「闪一下」换了个时机而已。
        """
        css = (WEB_DIR / "css" / "preview.css").read_text(encoding="utf-8")
        self.assertRegex(css, r"html\s*\{[^}]*background:\s*var\(--bg\)")

    def test_rejects_other_suffix(self):
        path = self.root / "x.html"
        path.write_text("<p>x</p>", encoding="utf-8")
        status, body = self._get(preview_link.preview_url(path))
        self.assertEqual(status, 400)
        self.assertIn("只渲染 Markdown", body)

    def test_rejects_missing_file(self):
        status, body = self._get(preview_link.preview_url(self.root / "没有.md"))
        self.assertEqual(status, 404)
        self.assertIn("文件不在了", body)

    def test_rejects_relative_path(self):
        status, _ = self._get("/preview?p=" + quote("相对/笔记.md"))
        self.assertEqual(status, 400)

    def test_rejects_foreign_host(self):
        """DNS rebinding：Host 不是回环名就当外部请求处理。"""
        path = self._md("a.md", "# a")
        status, _ = self._get(f"/preview?p={quote(str(path))}",
                              {"Host": "evil.example.com"})
        self.assertEqual(status, 403)

    def test_rejects_cross_site_fetch(self):
        path = self._md("a.md", "# a")
        status, _ = self._get(f"/preview?p={quote(str(path))}",
                              {"Sec-Fetch-Site": "cross-site"})
        self.assertEqual(status, 403)

    def test_preview_url_passes_host_gate(self):
        """补上 origin 之后得能过宿主闸门，否则 hostOpen 会静默丢掉。"""
        path = self._md("a.md", "# a")
        full = f"http://127.0.0.1:{self.server.port}{preview_link.preview_url(path)}"
        self.assertTrue(openable(full))


class TestReadText(unittest.TestCase):
    """读文件的两个坑：误指到大文件、中文 Windows 的老 GBK 笔记。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def test_truncates_big_file_without_reading_it_all(self):
        path = self.root / "big.md"
        path.write_text("甲" * 100, encoding="utf-8")
        with mock.patch.object(http_preview, "MAX_BYTES", 30):
            text, truncated = http_preview._read_text(path)
        self.assertTrue(truncated)
        self.assertLess(len(text), 100)                # 只读了前 30 字节

    def test_gbk_fallback(self):
        path = self.root / "老笔记.md"
        path.write_bytes("# 标题\n正文".encode("gbk"))
        text, truncated = http_preview._read_text(path)
        self.assertFalse(truncated)
        self.assertIn("标题", text)

    def test_bom_stripped(self):
        path = self.root / "记事本.md"
        path.write_bytes(b"\xef\xbb\xbf" + "# 标题".encode("utf-8"))
        text, _ = http_preview._read_text(path)
        self.assertTrue(text.startswith("# 标题"), text[:8])


class TestFirstPaintEnv(unittest.TestCase):
    """WebView2 的首帧底色换成环境变量下发（API 设色管不住控制器就绪前那一帧）。

    微软文档原话：设色仍可能留一次白闪，**改用环境变量才能解决**。这组钉住三件：
    值必须是 8 位 AARRGGBB（少于 8 位会被补成 `00` = 全透明，等于没设且不报错）、
    外部显式指定的优先、幂等（只写一次，环境只读一次）。
    """

    def setUp(self):
        from app.platform import webview_surface
        self.ws = webview_surface
        saved = (webview_surface._env_set,
                 os.environ.get(webview_surface.ENV_BACKGROUND))
        self.addCleanup(self._restore, saved)
        webview_surface._env_set = False
        os.environ.pop(webview_surface.ENV_BACKGROUND, None)

    def _restore(self, saved):
        flag, value = saved
        self.ws._env_set = flag
        if value is None:
            os.environ.pop(self.ws.ENV_BACKGROUND, None)
        else:
            os.environ[self.ws.ENV_BACKGROUND] = value

    def test_sets_opaque_argb(self):
        self.ws.ensure_env()
        value = os.environ[self.ws.ENV_BACKGROUND]
        self.assertEqual(len(value), 8, "少于 8 位会被 Runtime 补成全透明")
        self.assertEqual(value[:2], "FF", "A 必须是 FF：半透明在这个 API 上直接 E_INVALIDARG")
        self.assertEqual(value[2:], self.ws.loading_hex().lstrip("#").upper())

    def test_keeps_external_value(self):
        """外部设过就别覆盖——调试时想换个色不该改代码。"""
        os.environ[self.ws.ENV_BACKGROUND] = "FF112233"
        self.ws.ensure_env()
        self.assertEqual(os.environ[self.ws.ENV_BACKGROUND], "FF112233")

    def test_written_once(self):
        """环境变量只在 Runtime 建环境时读一次，重复写没有意义，还会盖掉别人。"""
        self.ws.ensure_env()
        os.environ[self.ws.ENV_BACKGROUND] = "FF445566"
        self.ws.ensure_env()
        self.assertEqual(os.environ[self.ws.ENV_BACKGROUND], "FF445566")

    def test_container_uses_same_color(self):
        """标签容器的底漆与首帧同色，否则建块那几十毫秒露出的系统浅灰一样扎眼。"""
        source = (Path(__file__).resolve().parents[1]
                  / "app" / "platform" / "browser_tabs.py").read_text(encoding="utf-8")
        self.assertIn("tk.Frame(host.root, bg=loading_hex())", source)


if __name__ == "__main__":
    unittest.main()
