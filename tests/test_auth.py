"""登录门禁的单测（服务 + 接口信封）。

要紧的四条：
1. 密码口径与旧软件字节级一致：输入 .strip()、存储值不 strip、空口令兜底 123456。
   任一处走样，就会出现「旧软件能登、v2 登不进」。
2. 旧明文 password 只在一次成功登录时升级为哈希并删除，明文不再落盘；
   升级之后校验只读（garden.json 一个字节都不动）。
3. 错误口令不触发任何写盘。
4. 背景图任何一步失败都退化成空串，不能因为壁纸问题登不了。
"""

from __future__ import annotations

import base64
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app.api.handlers.auth import AuthApi
from app.config import data_path
from app.data.json_store import atomic_write
from app.errors import AppError
from app.data.repository import GardenStore, NodeRepo
from app.migrations.import_legacy import import_if_missing
from app.services.auth_service import DEFAULT_PASSWORD, AuthService

ROOT = Path(__file__).resolve().parents[1]


class TestAuthService(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.garden = self.root / "garden.json"
        self.contents = self.root / "node_contents.json"
        atomic_write(self.garden, {"nodes": [], "password": "s3cret"})
        atomic_write(self.contents, {})
        self.store = GardenStore(self.garden, self.contents)
        self.store.load()
        self.svc = AuthService(NodeRepo(self.store))

    def tearDown(self):
        self.tmp.cleanup()

    # ---------------------------------------------------------- 口令
    def test_accepts_exact_and_padded_input(self):
        self.assertTrue(self.svc.check("s3cret")["accepted"])
        self.assertTrue(self.svc.check("  s3cret\t")["accepted"])   # 输入先 strip

    def test_rejects_wrong_or_empty(self):
        for bad in ("s3cret2", "", "   ", None, 123, ["s3cret"]):
            self.assertFalse(self.svc.check(bad)["accepted"], bad)

    def test_saved_value_is_not_stripped(self):
        # 旧软件比对时只 strip 输入、不 strip 存储值 ⇒ 存储值带前后空格就等于永远进不去。
        # 改密写回的是 strip 后的值，正常数据不会落到这个分支；这里固化口径，防止有人
        # 顺手「优化」成两边都 strip（那会让带空格的旧口令突然可用/不可用，属于行为漂移）。
        self.store.raw["password"] = " s3cret "
        self.assertFalse(self.svc.check("s3cret")["accepted"])
        self.assertFalse(self.svc.check(" s3cret ")["accepted"])

    def test_empty_saved_falls_back_to_initial(self):
        for empty in ("", None):
            self.store.raw["password"] = empty
            self.assertTrue(self.svc.check(DEFAULT_PASSWORD)["accepted"])
            self.assertFalse(self.svc.check("s3cret")["accepted"])
        self.store.raw.pop("password")
        self.assertTrue(self.svc.check(DEFAULT_PASSWORD)["accepted"])

    def test_plaintext_upgraded_and_removed(self):
        self.assertTrue(self.svc.check("s3cret")["accepted"])
        self.assertNotIn("password", self.store.raw)
        self.assertTrue(self.store.raw["password_hash"].startswith("pbkdf2_sha256$"))
        text = self.garden.read_text("utf-8")
        self.assertNotIn('"password"', text)
        self.assertNotIn("s3cret", text)
        snaps = sorted(self.root.glob("garden.json.bak-*"))
        self.assertEqual(len(snaps), 1)          # 写哈希时留下的滚动快照
        for snap in snaps:                       # 快照里的明文也必须一并升级
            body = snap.read_text("utf-8")
            self.assertNotIn("s3cret", body)
            self.assertNotIn('"password"', body)
            self.assertIn("password_hash", body)
        self.assertTrue(self.svc.check("s3cret")["accepted"])
        self.assertFalse(self.svc.check("nope")["accepted"])

    def test_upgrade_scrubs_older_snapshots(self):
        older = self.root / "garden.json.bak-20260101_000000"
        older.write_text(json.dumps({"nodes": [], "password": "old-pass"}), encoding="utf-8")
        self.assertTrue(self.svc.check("s3cret")["accepted"])
        body = older.read_text("utf-8")
        self.assertNotIn("old-pass", body)
        self.assertNotIn('"password"', body)
        self.assertIn("password_hash", body)

    def test_check_is_read_only_after_upgrade(self):
        self.svc.check("s3cret")
        before = self.garden.read_bytes()
        self.svc.check("s3cret")
        self.svc.check("wrong")
        self.assertEqual(self.garden.read_bytes(), before)

    def test_wrong_password_does_not_touch_disk(self):
        before = self.garden.read_bytes()
        self.assertFalse(self.svc.check("nope")["accepted"])
        self.assertEqual(self.garden.read_bytes(), before)
        self.assertEqual(self.store.raw["password"], "s3cret")

    def test_default_login_stays_read_only(self):
        # 没有明文可升级时，初始密码不该被顺手写成哈希（登录门禁保持只读）
        self.store.raw.pop("password")
        before = self.garden.read_bytes()
        self.assertTrue(self.svc.check(DEFAULT_PASSWORD)["accepted"])
        self.assertNotIn("password_hash", self.store.raw)
        self.assertEqual(self.garden.read_bytes(), before)

    def test_hash_takes_precedence_over_plaintext(self):
        from app.core import passwords
        self.store.raw["password_hash"] = passwords.hash_password("newpass")
        self.store.raw["password"] = "oldpass"
        self.assertTrue(self.svc.check("newpass")["accepted"])
        self.assertFalse(self.svc.check("oldpass")["accepted"])

    # ---------------------------------------------------------- 背景图
    def test_background_missing(self):
        self.assertEqual(self.svc.background()["uri"], "")
        self.store.raw["login_background"] = ""
        self.assertEqual(self.svc.background()["uri"], "")
        self.store.raw["login_background"] = 42
        self.assertEqual(self.svc.background()["uri"], "")

    def test_background_file_absent(self):
        self.store.raw["login_background"] = str(self.root / "nope.png")
        self.assertEqual(self.svc.background()["uri"], "")

    def test_background_real_image(self):
        try:
            from PIL import Image
        except ImportError:
            self.skipTest("未安装 Pillow")
        path = self.root / "wall.png"
        Image.new("RGB", (64, 48), (30, 90, 60)).save(path)
        self.store.raw["login_background"] = str(path)
        uri = self.svc.background()["uri"]
        self.assertTrue(uri.startswith("data:image/jpeg;base64,"))
        self.assertGreater(len(uri), 200)

    def test_background_raw_fallback_without_decoder(self):
        # 缩图失败（坏图 / 没装 Pillow）时要原样传，不能让壁纸变成一片渐变
        path = self.root / "wall.png"
        payload = b"\x89PNG\r\n\x1a\n" + b"not-a-real-png" * 4
        path.write_bytes(payload)
        self.store.raw["login_background"] = str(path)
        uri = self.svc.background()["uri"]
        self.assertTrue(uri.startswith("data:image/png;base64,"))
        self.assertEqual(uri.split(",", 1)[1], base64.b64encode(payload).decode("ascii"))

    def test_background_relative_path_resolves_against_legacy_root(self):
        from app.config import CONFIG
        try:
            from PIL import Image
        except ImportError:
            self.skipTest("未安装 Pillow")
        saved = CONFIG["legacy_data_dir"]
        try:
            CONFIG["legacy_data_dir"] = self.root / "legacy" / "data"
            (self.root / "legacy").mkdir(parents=True)
            Image.new("RGB", (32, 32), (20, 60, 40)).save(self.root / "legacy" / "wall.png")
            self.store.raw["login_background"] = "wall.png"
            uri = self.svc.background()["uri"]
            self.assertTrue(uri.startswith("data:image/jpeg;base64,"))
        finally:
            CONFIG["legacy_data_dir"] = saved

    # ---------------------------------------------------------- 接口层
    def test_handler_envelope(self):
        api = AuthApi(self.svc)
        good = api.check({"password": "s3cret"})
        self.assertEqual(good, {"ok": True, "data": {"accepted": True}})
        bad = api.check({"password": "nope"})
        self.assertEqual(bad, {"ok": True, "data": {"accepted": False}})
        self.assertEqual(api.check({})["data"], {"accepted": False})
        self.assertEqual(api.background({}), {"ok": True, "data": {"uri": ""}})

    def test_json_password_upgrades_in_place(self):
        # 真正的数据文件里 password 是 JSON 字符串，不是我们造的 Python 对象
        atomic_write(self.garden, {"nodes": [], "password": "中文口令"})
        self.store.load()
        self.assertTrue(self.svc.check("中文口令")["accepted"])
        disk = json.loads(self.garden.read_text("utf-8"))
        self.assertNotIn("password", disk)
        self.assertTrue(disk["password_hash"].startswith("pbkdf2_sha256$"))
        self.assertNotIn("中文口令", self.garden.read_text("utf-8"))


class TestAuthSettings(unittest.TestCase):
    """设置页「登录」的写入口径：与原门禁同一份数据，但不污染真实 data 目录。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.garden = self.root / "garden.json"
        self.contents = self.root / "node_contents.json"
        atomic_write(self.garden, {"nodes": [], "password": "s3cret"})
        atomic_write(self.contents, {})
        self.store = GardenStore(self.garden, self.contents)
        self.store.load()
        self.svc = AuthService(NodeRepo(self.store))
        from app.config import CONFIG
        self.config = CONFIG
        self.saved_data_dir = CONFIG["data_dir"]
        CONFIG["data_dir"] = self.root / "data"

    def tearDown(self):
        self.config["data_dir"] = self.saved_data_dir
        self.tmp.cleanup()

    def test_status_never_leaks_secret(self):
        st = self.svc.status()
        self.assertTrue(st["password_configured"])
        self.assertFalse(st["has_background"])
        self.assertEqual(st["min_password"], 6)
        self.assertNotIn("s3cret", json.dumps(st, ensure_ascii=False))

    def test_status_default_and_background(self):
        self.store.raw.pop("password")
        self.assertFalse(self.svc.status()["password_configured"])
        base = data_path("login_wallpapers_dir")
        base.mkdir(parents=True, exist_ok=True)
        (base / "ok.png").write_bytes(b"\x89PNG\r\n\x1a\n")
        self.store.raw["login_background"] = str(base / "ok.png")
        self.assertTrue(self.svc.status()["has_background"])

    def test_change_password_writes_hash_only(self):
        self.svc.change_password("s3cret", "new-secret")
        self.assertNotIn("password", self.store.raw)
        self.assertTrue(self.store.raw["password_hash"].startswith("pbkdf2_sha256$"))
        self.assertTrue(self.svc.check("new-secret")["accepted"])
        self.assertFalse(self.svc.check("s3cret")["accepted"])

    def test_change_password_from_default(self):
        self.store.raw.pop("password")
        self.svc.change_password(DEFAULT_PASSWORD, "brand-new")
        self.assertTrue(self.svc.check("brand-new")["accepted"])

    def test_wrong_old_password_is_read_only(self):
        before = self.garden.read_bytes()
        with self.assertRaises(AppError):
            self.svc.change_password("nope", "new-secret")
        self.assertEqual(self.garden.read_bytes(), before)
        self.assertTrue(self.svc.check("s3cret")["accepted"])

    def test_short_new_password_is_read_only(self):
        before = self.garden.read_bytes()
        with self.assertRaises(AppError):
            self.svc.change_password("s3cret", "12345")
        self.assertEqual(self.garden.read_bytes(), before)

    # ---------------------------------------------------------- 门禁开关
    def test_disable_gate_accepts_anything_without_writing(self):
        self.svc.set_disabled(True)
        self.assertTrue(self.svc.status()["disabled"])
        before = self.garden.read_bytes()
        for guess in ("wrong", "", None, "s3cret"):
            self.assertTrue(self.svc.check(guess)["accepted"], guess)
        self.assertEqual(self.garden.read_bytes(), before)   # 校验零写盘，也不顺手升级明文
        self.assertIn("password", self.store.raw)            # 口令本体留着，随时能开回来

    def test_enable_gate_restores_original_password(self):
        self.svc.set_disabled(True)
        self.svc.set_disabled(False)
        self.assertFalse(self.svc.status()["disabled"])
        self.assertNotIn("login_disabled", self.store.raw)
        self.assertTrue(self.svc.check("s3cret")["accepted"])
        self.assertFalse(self.svc.check("wrong")["accepted"])

    def test_disable_gate_rejects_non_bool(self):
        before = self.garden.read_bytes()
        for bad in (1, "true", None, []):
            with self.assertRaises(AppError):
                self.svc.set_disabled(bad)
        self.assertEqual(self.garden.read_bytes(), before)

    def test_handler_set_disabled(self):
        api = AuthApi(self.svc)
        self.assertEqual(api.set_disabled({"disabled": True}),
                         {"ok": True, "data": {"disabled": True}})
        self.assertTrue(api.check({"password": ""})["data"]["accepted"])
        self.assertFalse(api.set_disabled({"disabled": "false"})["ok"])

    def test_background_accepts_owned_image_only(self):
        base = data_path("login_wallpapers_dir")
        base.mkdir(parents=True, exist_ok=True)
        img = base / "login_ok.png"
        img.write_bytes(b"\x89PNG\r\n\x1a\n")
        self.assertEqual(self.svc.set_background(str(img))["path"], str(img.resolve()))
        self.assertEqual(self.store.raw["login_background"], str(img.resolve()))
        self.assertTrue(self.svc.status()["has_background"])

    def test_background_rejects_outside_and_video(self):
        outside = self.root / "outside.png"
        outside.write_bytes(b"x")
        with self.assertRaises(AppError):
            self.svc.set_background(str(outside))
        base = data_path("login_wallpapers_dir")
        base.mkdir(parents=True, exist_ok=True)
        video = base / "login_vid.mp4"
        video.write_bytes(b"x")
        with self.assertRaises(AppError):
            self.svc.set_background(str(video))

    def test_background_clear_prunes_old_files(self):
        base = data_path("login_wallpapers_dir")
        base.mkdir(parents=True, exist_ok=True)
        old = base / "old.png"
        new = base / "new.png"
        old.write_bytes(b"x")
        new.write_bytes(b"y")
        self.svc.set_background(str(new))
        self.assertFalse(old.exists())
        self.svc.set_background("")
        self.assertEqual(self.store.raw["login_background"], "")
        self.assertFalse(new.exists())

    def test_handler_envelope(self):
        api = AuthApi(self.svc)
        self.assertTrue(api.status({})["ok"])
        self.assertIn("password_configured", api.status({})["data"])
        self.assertFalse(api.change_password({"old_password": "nope",
                                              "new_password": "new-secret"})["ok"])


class FirstRunDefaultsTest(unittest.TestCase):
    """没有口令的库默认免登录；有口令的库保持原开关。"""

    def _load(self, root: Path):
        from app import bootstrap
        mapping = {
            "garden_json": root / "garden.json",
            "contents_json": root / "node_contents.json",
        }
        with patch("app.bootstrap.data_path", side_effect=lambda key: mapping[key]):
            return bootstrap._load_store()

    def test_new_library_disables_login_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            store = self._load(root)
            self.assertTrue(store.raw.get("login_disabled"))
            self.assertTrue(store.raw.get("login_default_migrated"))
            self.assertTrue((root / "garden.json").is_file())
            self.assertTrue(json.loads((root / "garden.json").read_text("utf-8"))["login_disabled"])

    def test_existing_library_with_password_keeps_its_own_gate_setting(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            garden = root / "garden.json"
            atomic_write(garden, {"nodes": [], "password": "s3cret"})
            store = self._load(root)
            self.assertNotIn("login_disabled", store.raw)
            self.assertEqual(store.raw["password"], "s3cret")

    def test_existing_unconfigured_library_is_migrated_to_no_login(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            atomic_write(root / "garden.json", {"nodes": []})
            store = self._load(root)
            self.assertTrue(store.raw.get("login_disabled"))
            self.assertTrue(store.raw.get("login_default_migrated"))

    def test_enabled_gate_survives_restart(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            store = self._load(root)
            AuthService(NodeRepo(store)).set_disabled(False)
            self.assertNotIn("login_disabled", store.raw)
            again = self._load(root)
            self.assertNotIn("login_disabled", again.raw)
            self.assertTrue(again.raw.get("login_default_migrated"))


class ImportLegacyTest(unittest.TestCase):
    """无 legacy 的干净安装：初始化空库；legacy 路径可由环境变量覆盖。"""

    def test_missing_legacy_initializes_empty_library(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            target = root / "data"
            self.assertFalse(import_if_missing(root / "not-there", target))
            self.assertEqual(
                json.loads((target / "garden.json").read_text(encoding="utf-8")),
                {"nodes": []},
            )
            self.assertEqual(
                json.loads((target / "node_contents.json").read_text(encoding="utf-8")),
                {},
            )
            self.assertEqual(
                sorted(p.name for p in target.iterdir()),
                ["garden.json", "node_contents.json"],
            )

    def test_existing_legacy_is_copied_without_touching_source(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            legacy, target = root / "legacy", root / "data"
            legacy.mkdir()
            (legacy / "garden.json").write_text('{"nodes":[{"id":1}]}', encoding="utf-8")
            (legacy / "node_contents.json").write_text('{"1":"hi"}', encoding="utf-8")
            self.assertTrue(import_if_missing(legacy, target))
            self.assertEqual(
                json.loads((target / "garden.json").read_text(encoding="utf-8")),
                {"nodes": [{"id": 1}]},
            )
            self.assertEqual(
                json.loads((legacy / "garden.json").read_text(encoding="utf-8")),
                {"nodes": [{"id": 1}]},
            )

    def _config_paths(self, env):
        code = (
            "from app.config import LEGACY_DATA_DIR, CONFIG; "
            "print(LEGACY_DATA_DIR); print(CONFIG['attachments_dir'])"
        )
        out = subprocess.check_output(
            [sys.executable, "-c", code], cwd=ROOT, env=env, text=True
        )
        return out.strip().splitlines()

    def test_legacy_dir_can_be_overridden_by_env(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = os.environ.copy()
            env["GARDEN_LEGACY_DATA_DIR"] = tmp
            lines = self._config_paths(env)
            self.assertEqual(lines[0], tmp)
            self.assertEqual(lines[1], str(Path(tmp) / "attachments"))

    def test_attachments_dir_can_be_overridden_by_env(self):
        with tempfile.TemporaryDirectory() as tmp:
            custom = Path(tmp) / "my-attachments"
            env = os.environ.copy()
            env["GARDEN_ATTACHMENTS_DIR"] = str(custom)
            lines = self._config_paths(env)
            self.assertEqual(lines[1], str(custom))


if __name__ == "__main__":
    unittest.main()
