"""recall_history：模型翻自己这段对话的原文。

存在的理由：注入只带最近 200 条 / 2 万字，更早的压成梗概；梗概是归纳，人名与结论会走形。
没有这个入口时，模型想核实「你上次怎么说的」只能凭梗概推，于是出现「我记着但没记全」。
"""

import unittest

from app.core import ai_recall


def _rows():
    return [
        {"role": "user", "text": "小葵花最近怎么样", "ts": "2026-11-19T21:00:00"},
        {"role": "assistant", "text": "你说过她是你表姐，后来去杭州了"},
        {"role": "system", "text": "不该被翻出来的系统行"},
        {"role": "user", "text": "对，小葵花上周回来了", "ts": "2026-11-19T21:05:00"},
        {"role": "assistant", "text": "那你要不要见一面"},
        {"role": "user", "text": "  "},
    ]


class TestRecall(unittest.TestCase):
    def test_keyword_hits_newest_first(self):
        out = ai_recall.recall(_rows(), {"q": "小葵花"})
        self.assertEqual(out["total"], 2)
        self.assertEqual(out["matches"][0]["text"], "对，小葵花上周回来了")
        self.assertEqual(out["matches"][1]["text"], "小葵花最近怎么样")

    def test_sequence_number_is_the_session_position(self):
        """n 是整段对话里的第几条，模型可以直接说「第 4 条」。"""
        out = ai_recall.recall(_rows(), {"q": "小葵花"})
        self.assertEqual([row["n"] for row in out["matches"]], [4, 1])

    def test_who_says_user_or_assistant(self):
        out = ai_recall.recall(_rows(), {"q": "表姐"})
        self.assertEqual(out["matches"][0]["who"], "你")
        self.assertEqual(ai_recall.recall(_rows(), {"q": "小葵花"})["matches"][0]["who"],
                         "他")

    def test_system_and_blank_rows_are_skipped(self):
        out = ai_recall.recall(_rows(), {})
        self.assertNotIn("不该被翻出来", str(out["matches"]))
        self.assertEqual(out["total"], 4)

    def test_no_keyword_gives_recent_rows(self):
        out = ai_recall.recall(_rows(), {"limit": 2})
        self.assertEqual([row["text"] for row in out["matches"]],
                         ["那你要不要见一面", "对，小葵花上周回来了"])
        self.assertTrue(out["has_more"])
        self.assertEqual(out["next_offset"], 2)

    def test_paging_walks_backwards(self):
        first = ai_recall.recall(_rows(), {"limit": 2})
        second = ai_recall.recall(_rows(), {"limit": 2, "offset": 2})
        self.assertFalse(second["has_more"])
        self.assertIsNone(second["next_offset"])
        self.assertNotEqual(first["matches"][0]["n"], second["matches"][0]["n"])

    def test_limit_and_offset_are_clamped(self):
        out = ai_recall.recall(_rows(), {"limit": 99, "offset": -5})
        self.assertEqual(out["returned"], 4)
        self.assertEqual(out["offset"], 0)
        bad = ai_recall.recall(_rows(), {"limit": "很多", "offset": None})
        self.assertEqual(bad["returned"], 4)

    def test_long_text_is_clipped_with_remainder(self):
        rows = [{"role": "user", "text": "长" * 500}]
        out = ai_recall.recall(rows, {}, window=100)
        self.assertEqual(len(out["matches"][0]["text"]), 100)
        self.assertEqual(out["matches"][0]["more"], 400)

    def test_miss_says_it_is_not_a_library_search(self):
        """查不到必须说清「这是翻会话」，否则模型会当成「库里没有这个人」。"""
        out = ai_recall.recall(_rows(), {"q": "张三"})
        self.assertEqual(out["matches"], [])
        self.assertIn("不是检索知识库", out["note"])

    def test_timestamp_is_humanized(self):
        out = ai_recall.recall(_rows(), {"q": "小葵花"})
        self.assertEqual(out["matches"][0]["ts"], "2026-11-19 21:05:00")

    def test_empty_history(self):
        out = ai_recall.recall([], {"q": "小葵花"})
        self.assertEqual(out["total"], 0)
        self.assertIn("没有出现", out["note"])


if __name__ == "__main__":
    unittest.main()
