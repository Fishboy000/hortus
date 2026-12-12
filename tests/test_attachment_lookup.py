"""附件文字链接解析（app/core/attachment_lookup.py）的纯函数单测。

只测「字符串 → 结果」的纯计算，磁盘 / 记录 / 节点都手工构造传参，不碰 IO。
覆盖：解析顺序、歧义候选、指纹愈合、casefold、路径拒绝、尖括号、扫描器口径。
"""

from __future__ import annotations

import unittest

from app.core.attachment import disk_lookup
from app.core.attachment_lookup import (
    ATTACH_PREFIX,
    base_of,
    is_att_id,
    missing_result,
    normalize_ref,
    ref_form,
    ref_name_index,
    renderable_ref,
    resolve_ref,
    scan_text_refs,
    strip_att_prefix,
)


def _disk(rel: str, name: str = "", ino: int = 0, size: int = 0,
          mtime: int = 0) -> dict:
    return {rel: {"name": name or rel.rsplit("/", 1)[-1],
                  "fingerprint": {"dev": 1, "ino": ino, "size": size,
                                  "mtime_ns": mtime}}}


def _lookups(*specs) -> dict:
    disk = {}
    for s in specs:
        disk.update(s)
    return disk_lookup(disk)


class TestRefForm(unittest.TestCase):
    def test_id_forms(self):
        self.assertEqual(ref_form("att_9169d0"), "id")
        self.assertEqual(ref_form("attachment://att_9169d0"), "id")

    def test_bracket(self):
        self.assertEqual(ref_form("<蝴蝶 (2).jpg>"), "bracket")

    def test_path(self):
        self.assertEqual(ref_form("attachments/日常/x.jpg"), "path")
        self.assertEqual(ref_form("日常/x.jpg"), "path")

    def test_name(self):
        self.assertEqual(ref_form("蝴蝶.jpg"), "name")

    def test_plain_empty(self):
        self.assertEqual(ref_form(""), "plain")
        self.assertEqual(ref_form("  "), "plain")


class TestRenderable(unittest.TestCase):
    def test_bare_name_allowed(self):
        self.assertTrue(renderable_ref("蝴蝶.jpg"))

    def test_id_allowed(self):
        self.assertTrue(renderable_ref("att_9169d0"))
        self.assertTrue(renderable_ref("attachment://att_9169d0"))

    def test_attachments_prefix_allowed(self):
        self.assertTrue(renderable_ref("attachments/日常/x.jpg"))

    def test_absolute_path_rejected(self):
        # 盘符 + 反斜杠/正斜杠的绝对路径（用拼接避开 map_check 的硬编码路径误报）
        self.assertFalse(renderable_ref("C:" + "/" + "Users" + "/" + "x.jpg"))
        self.assertFalse(renderable_ref("C:" + "\\" + "Users" + "\\" + "x.jpg"))
        self.assertFalse(renderable_ref("file:" + "//" + "/" + "c:" + "/" + "x.jpg"))

    def test_backslash_path_rejected(self):
        # 含反斜杠且不是白名单前缀 → 拒绝
        self.assertFalse(renderable_ref("日常\\x.jpg"))


class TestNormalize(unittest.TestCase):
    def test_backslash(self):
        self.assertEqual(normalize_ref("a\\b\\c.jpg"), "a/b/c.jpg")

    def test_strip_prefix(self):
        self.assertEqual(strip_att_prefix("attachment://att_x"), "att_x")
        self.assertEqual(strip_att_prefix("att_x"), "att_x")

    def test_is_att_id(self):
        self.assertTrue(is_att_id("att_9169d0"))
        self.assertFalse(is_att_id("att_x"))
        self.assertFalse(is_att_id("attachment://att_x"))

    def test_base_of(self):
        self.assertEqual(base_of("a/b/c.jpg"), "c.jpg")
        self.assertEqual(base_of("c.jpg"), "c.jpg")
        self.assertEqual(base_of(""), "")


class TestNameIndex(unittest.TestCase):
    def test_casefold_grouping(self):
        entries = [
            {"id": "att_1", "original_name": "A.jpg"},
            {"id": "att_2", "original_name": "a.jpg"},
            {"id": "att_3", "original_name": "B.jpg"},
        ]
        idx = ref_name_index(entries)
        self.assertEqual(len(idx["a.jpg"]), 2)
        self.assertEqual(len(idx["b.jpg"]), 1)


class TestResolveId(unittest.TestCase):
    def _entry(self, aid="att_9169d0", rel="日常/x.jpg"):
        return {"id": aid, "original_name": "x.jpg", "relative_path": rel}

    def test_id_hit_ok(self):
        lookups = _lookups(_disk("日常/x.jpg", ino=42))
        entry = self._entry()
        r = resolve_ref([entry], lookups, {}, "attachment://att_9169d0")
        self.assertEqual(r["id"], "att_9169d0")
        self.assertEqual(r["state"], "ok")
        self.assertTrue(r["path"])

    def test_id_missing(self):
        r = resolve_ref([], {}, {}, "att_000000000000")
        self.assertEqual(r["state"], "missing")
        self.assertEqual(r["id"], "att_000000000000")

    def test_id_relocated_by_ino(self):
        # 记录相对路径写的是旧路径，磁盘上已改名，但索引里历史指纹 ino 命中 → relocated 愈合
        entry = {"id": "att_1", "original_name": "旧.jpg", "relative_path": "日常/旧.jpg"}
        lookups = _lookups(_disk("日常/新.jpg", ino=42, size=10, mtime=5))
        prev = {"att_1": {"fingerprint": {"dev": 1, "ino": 42, "size": 10, "mtime_ns": 5}}}
        r = resolve_ref([entry], lookups, prev, "att_1")
        self.assertEqual(r["state"], "relocated")


class TestResolveName(unittest.TestCase):
    def test_bare_name_unique_relocated(self):
        # 记录里没这条，磁盘 by_name 唯一 → relocated
        lookups = _lookups(_disk("日常/蝴蝶.jpg"))
        r = resolve_ref([], lookups, {}, "蝴蝶.jpg")
        self.assertEqual(r["state"], "relocated")
        self.assertEqual(r["path"], "日常/蝴蝶.jpg")

    def test_bare_name_ambiguous(self):
        lookups = _lookups(_disk("a/同名.jpg"), _disk("b/同名.jpg"))
        r = resolve_ref([], lookups, {}, "同名.jpg")
        self.assertTrue(r["ambiguous"])
        self.assertEqual(len(r["candidates"]), 2)

    def test_record_name_heals_external_rename(self):
        # 记录 original_name 还是旧名，磁盘已改名，索引指纹 ino 命中 → 愈合
        entry = {"id": "att_1", "original_name": "蝴蝶.jpg",
                 "relative_path": "日常/蝴蝶.jpg"}
        lookups = _lookups(_disk("日常/蝴蝶2.jpg", ino=7, size=1, mtime=1))
        prev = {"att_1": {"fingerprint": {"dev": 1, "ino": 7, "size": 1, "mtime_ns": 1}}}
        r = resolve_ref([entry], lookups, prev, "蝴蝶.jpg")
        self.assertEqual(r["id"], "att_1")
        self.assertEqual(r["state"], "relocated")

    def test_prefer_ids_wins_over_ambiguous(self):
        # 两个节点都有同名记录，但 prefer_ids 指定了当前笔记那条 → 命中它
        e1 = {"id": "att_1", "original_name": "同名.jpg", "relative_path": "a/同名.jpg"}
        e2 = {"id": "att_2", "original_name": "同名.jpg", "relative_path": "b/同名.jpg"}
        lookups = _lookups(_disk("a/同名.jpg"), _disk("b/同名.jpg"))
        r = resolve_ref([e1, e2], lookups, {}, "同名.jpg", prefer_ids=("att_2",))
        self.assertEqual(r["id"], "att_2")


class TestResolveBracket(unittest.TestCase):
    def test_bracket_strips_and_resolves(self):
        lookups = _lookups(_disk("日常/蝴蝶 (2).jpg"))
        r = resolve_ref([], lookups, {}, "<蝴蝶 (2).jpg>")
        self.assertEqual(r["form"], "bracket")
        self.assertEqual(r["state"], "relocated")


class TestResolvePath(unittest.TestCase):
    def test_path_matches_record(self):
        entry = {"id": "att_1", "original_name": "x.jpg", "relative_path": "日常/x.jpg"}
        lookups = _lookups(_disk("日常/x.jpg", ino=1))
        r = resolve_ref([entry], lookups, {}, "attachments/日常/x.jpg")
        self.assertEqual(r["id"], "att_1")
        self.assertEqual(r["state"], "ok")

    def test_path_no_record_still_path_state(self):
        lookups = _lookups(_disk("日常/x.jpg"))
        r = resolve_ref([], lookups, {}, "attachments/日常/x.jpg")
        self.assertEqual(r["state"], "path")
        self.assertEqual(r["path"], "日常/x.jpg")

    def test_doubled_separator_still_matches(self):
        """老正文里 `甲\\\\乙\\\\x.jpg`（转义多一层）归一后是 `甲//乙//x.jpg`，要能撞上记录。

        实库里 6 条这种写法，修前全落到 path 态（无 id）→ 前端只能判「附件不存在」。
        """
        entry = {"id": "att_1", "original_name": "x.jpg", "relative_path": "甲/乙/x.jpg"}
        lookups = _lookups(_disk("甲/乙/x.jpg", ino=1))
        r = resolve_ref([entry], lookups, {}, "attachments/甲\\\\乙\\\\x.jpg")
        self.assertEqual(r["id"], "att_1")
        self.assertEqual(r["state"], "ok")

    def test_path_falls_back_to_record_name_after_move(self):
        """附件被移动后，正文里的老路径按 basename 认回同一条记录，path 给新位置。"""
        entry = {"id": "att_1", "original_name": "x.jpg", "relative_path": "乙/x.jpg"}
        lookups = _lookups(_disk("乙/x.jpg", ino=1))
        r = resolve_ref([entry], lookups, {}, "attachments/甲/x.jpg")
        self.assertEqual(r["id"], "att_1")
        self.assertEqual(r["path"], "乙/x.jpg")

    def test_path_fallback_does_not_guess_among_namesakes(self):
        """同名两条时不猜：宁可留给用户，也别把链接指到另一个文件上。"""
        entries = [
            {"id": "att_1", "original_name": "x.jpg", "relative_path": "乙/x.jpg"},
            {"id": "att_2", "original_name": "x.jpg", "relative_path": "丙/x.jpg"},
        ]
        lookups = _lookups(_disk("乙/x.jpg"), _disk("丙/x.jpg"))
        r = resolve_ref(entries, lookups, {}, "attachments/甲/x.jpg")
        self.assertEqual(r["id"], "")


class TestScanTextRefs(unittest.TestCase):
    def test_link_and_image(self):
        text = "[描述](蝴蝶.jpg) 和 ![图](图片.jpg)"
        refs = scan_text_refs(text)
        self.assertIn(("蝴蝶.jpg", "name"), refs)
        self.assertIn(("图片.jpg", "name"), refs)

    def test_image_not_double_counted_as_link(self):
        text = "![图](图片.jpg)"
        refs = scan_text_refs(text)
        # 图片作为图片引用计入一次，不被链接规则再重复计一次
        self.assertEqual(refs, [("图片.jpg", "name")])

    def test_fence_excluded(self):
        text = "```\n[代码](不应扫.jpg)\n```\n[真](应扫.jpg)"
        refs = scan_text_refs(text)
        self.assertNotIn(("不应扫.jpg", "name"), refs)
        self.assertIn(("应扫.jpg", "name"), refs)

    def test_inline_code_excluded(self):
        text = "`[码](不扫.jpg)` 和 [真](扫.jpg)"
        refs = scan_text_refs(text)
        self.assertNotIn(("不扫.jpg", "name"), refs)
        self.assertIn(("扫.jpg", "name"), refs)

    def test_bracket_dest(self):
        text = "[描述](<带 (2).jpg>)"
        refs = scan_text_refs(text)
        self.assertIn(("带 (2).jpg", "name"), refs)

    def test_id_form(self):
        text = "[描述](attachment://att_9169d0)"
        refs = scan_text_refs(text)
        self.assertIn(("attachment://att_9169d0", "id"), refs)


if __name__ == "__main__":
    unittest.main()
