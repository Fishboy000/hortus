"""设置持久化的单测。

核心约束有两条，都是真会出事的地方：

1. **写入必须合并，不能整体替换**。garden.json 的 settings 里还有旧软件的
   `shortcuts`（10 个快捷键），v2 不用但一个都不能丢——用户回旧软件还要用。
2. **只放行白名单键**。garden.json 是用户的全部身家，前端不能随手往里写
   任意键（比如误写 password）。
"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from app.data.json_store import atomic_write
from app.data.repository import GardenStore
from app.data.settings_store import SettingsStore
from app.errors import AppError
from app.services.settings_service import SettingsService, boot_accent, boot_theme

LEGACY_SETTINGS = {
    "theme": "dark",
    "font_size": 16,
    "shortcuts": {"新建列表": "Control-n", "保存文本": "Control-s"},
    "max_recent_nodes": 20,
}


class TestSettings(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.garden = root / "garden.json"
        atomic_write(self.garden, {"nodes": [], "settings": dict(LEGACY_SETTINGS)})
        atomic_write(root / "node_contents.json", {})
        self.store = GardenStore(self.garden, root / "node_contents.json")
        self.store.load()
        self.svc = SettingsService(SettingsStore(self.store))

    def tearDown(self):
        self.tmp.cleanup()

    def on_disk(self) -> dict:
        return json.loads(self.garden.read_text(encoding="utf-8"))["settings"]

    def test_reads_stored_values(self):
        got = self.svc.read()["settings"]
        self.assertEqual(got["theme"], "dark")
        self.assertEqual(got["font_size"], 16)

    def test_boot_theme_reads_store_safely(self):
        self.assertEqual(boot_theme(self.store), "dark")
        self.store.raw["settings"] = {}
        self.assertEqual(boot_theme(self.store), "light")
        self.store.raw["settings"] = {"theme": "neon"}
        self.assertEqual(boot_theme(self.store), "light")

    def test_boot_accent_reads_store_safely(self):
        # 旧库没有 accent → 默认 fjord；三套主题包 id 原样返回；历史 tone 值与非法值回落默认
        self.assertEqual(boot_accent(self.store), "fjord")
        for pack in ("fjord", "paper", "broadsheet"):
            self.store.raw["settings"] = {"accent": pack}
            self.assertEqual(boot_accent(self.store), pack)
        for legacy in ("purple", "cyan", "gold", "neon", "", None, 1):
            self.store.raw["settings"] = {"accent": legacy}
            self.assertEqual(boot_accent(self.store), "fjord")

    def test_defaults_when_settings_missing(self):
        self.store.raw["settings"] = {}
        got = self.svc.read()["settings"]
        self.assertEqual(got["theme"], "light")
        self.assertEqual(got["accent"], "fjord")
        self.assertEqual(got["max_recent_nodes"], 20)

    def test_extra_keys_reported(self):
        # shortcuts 是 v2 不用的键，要能被看见（排查用），但不参与覆盖
        result = self.svc.read()
        self.assertEqual(result["extra_keys"], ["shortcuts"])
        self.assertEqual(result["writable"], [
            "accent", "agent", "browser_plugins", "enc_auto_lock_minutes", "font_size",
            "history_keep", "history_min_chars", "max_recent_nodes", "pet", "theme"])

    def test_write_keeps_unknown_keys(self):
        # 最要紧的一条：改主题不能把 shortcuts 弄丢
        self.svc.update({"theme": "light"})
        disk = self.on_disk()
        self.assertEqual(disk["theme"], "light")
        self.assertEqual(disk["shortcuts"], LEGACY_SETTINGS["shortcuts"])

    def test_write_only_touches_given_keys(self):
        self.svc.update({"font_size": 18})
        disk = self.on_disk()
        self.assertEqual(disk["font_size"], 18)
        self.assertEqual(disk["theme"], "dark")          # 没传的不动

    def test_rejects_unknown_key(self):
        with self.assertRaises(AppError):
            self.svc.update({"password": "x"})
        self.assertNotIn("password", self.on_disk())

    def test_rejects_bad_theme(self):
        with self.assertRaises(AppError):
            self.svc.update({"theme": "blue"})

    def test_writes_accent(self):
        # accent 字段现在存主题包 id（2026-12-25 起：fjord / paper / broadsheet）
        self.svc.update({"accent": "paper"})
        self.assertEqual(self.on_disk()["accent"], "paper")
        self.assertEqual(self.svc.read()["settings"]["accent"], "paper")

    def test_rejects_bad_accent(self):
        for bad in ("blue", "", None, 1):
            with self.assertRaises(AppError):
                self.svc.update({"accent": bad})

    def test_agent_policy_saved_and_normalized(self):
        self.svc.update({"agent": {
            "scopes": [{"id": 7, "read": False, "write": True}],
            "allow_overwrite": True,
            "allow_delete": False,
        }})
        disk = self.on_disk()["agent"]
        self.assertEqual(disk["scopes"], [{"id": 7, "read": True, "write": True}])
        self.assertTrue(disk["allow_overwrite"])
        self.assertEqual(self.svc.read()["settings"]["agent"]["scopes"][0]["id"], 7)

    def test_agent_policy_bad_row_rejected(self):
        for bad in (
            {"scopes": [{"id": 7}, {"id": 7}]},
            {"scopes": [{"id": True}]},
            {"allow_delete": 1},
            {"unknown": 1},
        ):
            with self.assertRaises(AppError):
                self.svc.update({"agent": bad})

    def test_rejects_out_of_range_numbers(self):
        for patch in ({"font_size": 4}, {"font_size": 99},
                      {"max_recent_nodes": 0}, {"max_recent_nodes": 500}):
            with self.assertRaises(AppError):
                self.svc.update(patch)

    def test_rejects_non_integer(self):
        with self.assertRaises(AppError):
            self.svc.update({"font_size": "十六"})

    def test_rejects_empty_patch(self):
        for bad in ({}, None, "theme"):
            with self.assertRaises(AppError):
                self.svc.update(bad)

    def test_dirty_settings_does_not_crash(self):
        # 库里 settings 被写成字符串（手改/旧版本），不能崩
        self.store.raw["settings"] = "坏数据"
        self.assertEqual(self.svc.read()["settings"]["theme"], "light")

    def test_auto_lock_default_and_bounds(self):
        self.assertEqual(self.svc.read()["settings"]["enc_auto_lock_minutes"], 15)
        self.svc.update({"enc_auto_lock_minutes": 0})
        self.assertEqual(self.on_disk()["enc_auto_lock_minutes"], 0)
        self.svc.update({"enc_auto_lock_minutes": 240})
        self.assertEqual(self.svc.read()["settings"]["enc_auto_lock_minutes"], 240)
        for bad in (-1, 241, "十五"):
            with self.assertRaises(AppError):
                self.svc.update({"enc_auto_lock_minutes": bad})

    # ---- 桌宠：一个键包 9 个子项，校验全在 check_pet ----

    def test_pet_default_when_missing(self):
        self.assertEqual(self.svc.read()["settings"]["pet"]["volume"], 70)
        self.assertEqual(self.svc.read()["settings"]["pet"]["react_len"], "long")
        self.assertEqual(self.svc.read()["settings"]["pet"]["size"], 100)
        self.assertEqual(self.svc.read()["settings"]["pet"]["quick_nodes"], [])

    def test_writes_pet_partial(self):
        # 只传一个子项：写入合并进 pet，别的子项不动（前端合并子默认值）
        self.svc.update({"pet": {"volume": 30}})
        disk = self.on_disk()["pet"]
        self.assertEqual(disk["volume"], 30)
        self.assertNotIn("enabled", disk)
        self.assertEqual(self.svc.read()["settings"]["pet"]["volume"], 30)

    def test_writes_pet_all_kinds(self):
        self.svc.update({"pet": {"enabled": False, "sfx": True, "idle_rotate": True,
                                 "work": False, "volume": 100, "rotate_sec": 120,
                                 "size": 150, "react_len": "short"}})
        disk = self.on_disk()["pet"]
        self.assertEqual(disk, {"enabled": False, "sfx": True, "idle_rotate": True,
                                "work": False, "volume": 100, "rotate_sec": 120,
                                "size": 150, "react_len": "short"})

    def test_pet_size_bounds(self):
        # 后端严格校验：超界直接拒绝（前端 clamp 保证不会传越界值）
        for bad in (49, 151):
            with self.assertRaises(AppError):
                self.svc.update({"pet": {"size": bad}})
        self.svc.update({"pet": {"size": 150}})
        self.assertEqual(self.svc.read()["settings"]["pet"]["size"], 150)

    def test_pet_quick_nodes_keeps_order_and_dedupes(self):
        # 前端拖拽后的顺序就是最终顺序；重复 id 只留第一次出现的位置。
        self.svc.update({"pet": {"quick_nodes": [33, 11, 33, 22]}})
        self.assertEqual(self.on_disk()["pet"]["quick_nodes"], [33, 11, 22])
        self.assertEqual(self.svc.read()["settings"]["pet"]["quick_nodes"], [33, 11, 22])

    def test_pet_quick_nodes_rejects_bad_values(self):
        for bad in ("3", [0], [-1], [True], ["11"], [[1]], list(range(1, 52))):
            with self.assertRaises(AppError):
                self.svc.update({"pet": {"quick_nodes": bad}})
        self.assertNotIn("pet", self.on_disk())

    def test_rejects_bad_pet(self):
        for bad in ("pet", 3, None,
                    {"volume": 101}, {"volume": -1}, {"rotate_sec": 9},
                    {"react_len": "huge"}, {"nightmare": True}, {"enabled": "yes"},
                    {"quick_nodes": "11"}):
            with self.assertRaises(AppError):
                self.svc.update({"pet": bad})
        # 校验失败不落盘
        self.assertNotIn("pet", self.on_disk())

    # ---- 内置浏览器插件：偏好必须跨重启存活，不能只靠 localStorage ----

    def test_plugin_defaults_when_missing(self):
        got = self.svc.read()["settings"]["browser_plugins"]
        self.assertEqual(got, {
            "translate": {"enabled": False, "shown": True,
                          "lang": "chinese_simplified"},
            "ndm": {"enabled": True, "shown": False},
        })

    def test_writes_plugin_prefs(self):
        # 关掉 NDM 是这套改动的主角：写进去什么样，重启读回来就什么样
        prefs = {"translate": {"enabled": False, "shown": True,
                               "lang": "english"},
                 "ndm": {"enabled": False, "shown": True}}
        self.svc.update({"browser_plugins": prefs})
        self.assertEqual(self.on_disk()["browser_plugins"], prefs)
        self.assertEqual(self.svc.read()["settings"]["browser_plugins"], prefs)

    def test_更新日志不整包打印嵌套设置(self):
        """整包 dump 一次两百多字符，日志会被刷满：只留子键名和截断后的标量。"""
        with self.assertLogs("app.services.settings_service", level="INFO") as logs:
            self.svc.update({"browser_plugins": {
                "translate": {"enabled": True, "lang": "chinese_simplified"},
                "ndm": {"enabled": False}}})
        line = logs.output[0]
        self.assertIn("browser_plugins=<dict translate/ndm>", line)
        self.assertNotIn("chinese_simplified", line)
        self.assertLess(len(line), 120)

    def test_rejects_bad_plugin_prefs(self):
        for bad in ("browser_plugins", 3, None,
                    {"downloader": {"enabled": True}},
                    {"ndm": "off"},
                    {"ndm": {"enabled": 1}},
                    {"ndm": {"enabled": False, "unknown": True}},
                    # 只有 translate 有 lang，且必须是非空字符串
                    {"ndm": {"enabled": False, "lang": "english"}},
                    {"translate": {"lang": 3}},
                    {"translate": {"lang": ""}},
                    {"translate": {"lang": "x" * 41}}):
            with self.assertRaises(AppError):
                self.svc.update({"browser_plugins": bad})
        self.assertNotIn("browser_plugins", self.on_disk())

    def test_writes_translate_lang(self):
        # 翻译 auto/lang 换了 origin 也不会丢：枚举交给前端清单，后端只挡脏值
        self.svc.update({"browser_plugins": {
            "translate": {"enabled": True, "lang": "  japanese  "}}})
        got = self.svc.read()["settings"]["browser_plugins"]["translate"]
        self.assertEqual(got["lang"], "japanese")
        self.assertIs(got["enabled"], True)


if __name__ == "__main__":
    unittest.main()
