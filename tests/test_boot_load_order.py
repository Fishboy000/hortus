"""boot 装载契约：正文脚本一律 `defer`，head 里的主题脚本必须同步且排在样式表之前。

为什么要钉住：`defer` 让 224 个脚本并行下载、不再阻塞解析（实测 domInteractive
从 ~1.25s 降到 ~0.14s，首绘与 DOMContentLoaded 不变），但它只保「按文档顺序执行」
这一条。两种静默回归要拦住：
1. 把 head 的 `boot-theme.js` 也加上 defer——首帧会按默认底色铺一帧再切深色（闪白），
   只在真窗口里看得见，单测与探针都不报错。
2. 正文脚本漏掉 defer——解析又被重新堵上，属于性能静默回退。
另外锁住 `tools/_load_order.js` 的正则：它必须允许 src 之后还有属性，否则整份脚本
清单会被跳过，探针「225 个全部通过」就成了假的。
"""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
INDEX = ROOT / "web" / "index.html"
PROBE = ROOT / "tools" / "_load_order.js"
_TAG = re.compile(r'<script\s+src="([^"]+)"([^>]*)></script>')


def _html() -> str:
    return INDEX.read_text(encoding="utf-8")


class BootLoadOrderTest(unittest.TestCase):
    def test_theme_script_in_head_is_synchronous_and_first(self):
        head = _html().split("</head>", 1)[0]
        tags = _TAG.findall(head)
        self.assertEqual(1, len(tags), "head 里只该有 boot-theme.js 一条脚本")
        src, attrs = tags[0]
        self.assertIn("boot-theme.js", src)
        self.assertNotIn("defer", attrs, "主题脚本必须同步：defer 会让首帧按默认底色铺一帧")
        self.assertLess(head.index("<script"), head.index("<link"),
                        "主题脚本必须排在第一条 <link> 之前")

    def test_body_scripts_are_all_deferred(self):
        body = _html().split("</head>", 1)[1]
        tags = _TAG.findall(body)
        self.assertGreaterEqual(len(tags), 200, "正文脚本数量不对，可能被同一次改动误删")
        missing = [src for src, attrs in tags if "defer" not in attrs]
        self.assertEqual([], missing, "正文脚本漏了 defer 会重新堵住解析")

    def test_load_order_probe_accepts_attributes(self):
        probe = PROBE.read_text(encoding="utf-8")
        self.assertIn(r'<script\s+src="([^"]+)"[^>]*>', probe,
                      "探针正则要允许带属性的标签，否则顺序检查会被静默跳过")


if __name__ == "__main__":
    unittest.main()
