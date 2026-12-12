"""深聊那句暗号：前端发出去的、探针拿去实测的，必须是同一句。

为什么单开一个文件：这条契约横跨前端 JS 与 tools/ 下的探针，不属于多档案后端
（`test_ai_agents.py` 的职责），而且那个文件已经贴着 600 行红线。

2026-11-19 踩过一次：改了 `DEEP_PROMPT` 的措辞，忘了同步探针里的手抄副本。
后果不是报错，是探针跑出来的「深聊查库率」测的根本不是线上文案，数字还要拿去
决定下一步改不改提示词。所以这里把「逐字一致」和两句要害措辞一起钉住。
"""

from __future__ import annotations

import ast
import re
import unittest
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]


def deep_prompt(path: str) -> str:
    """两份副本的取值方式不同：JS 是单引号字面量，Python 是括号拼接。"""
    text = (_ROOT / path).read_text(encoding="utf-8")
    if path.endswith(".py"):
        for node in ast.parse(text).body:
            names = [t.id for t in getattr(node, "targets", [])
                     if isinstance(t, ast.Name)]
            if "DEEP_PROMPT" in names:
                return ast.literal_eval(node.value)
        raise AssertionError(f"{path} 里找不到 DEEP_PROMPT")
    return re.search(r"const DEEP_PROMPT = '(.+?)';", text, re.S).group(1)


class TestDeepPromptWording(unittest.TestCase):
    def test_probe_uses_the_same_sentence_as_the_frontend(self):
        self.assertEqual(deep_prompt("web/js/components/gardener-dom.js"),
                         deep_prompt("tools/deep_probe.py"))

    def test_lookup_comes_before_asking_and_nothing_is_filed(self):
        """措辞两处要害：不许整场不碰库，检索要排在「问我」之前。

        「不用整理库里的资料」被读成「整场不碰库」；「必要时可以询问我」原先排在
        检索前面，成了不查的合法出口——两处都改过，改回去就等于把 bug 放回来。
        """
        front = deep_prompt("web/js/components/gardener-dom.js")
        self.assertIn("先不用做整理动作", front)
        self.assertNotIn("不用整理库里的资料", front)
        self.assertLess(front.index("先去翻库里的记录再开口"),
                        front.index("翻不到再问我"),
                        "「询问我」排在检索前面就成了不查的出口")


if __name__ == "__main__":
    unittest.main()
