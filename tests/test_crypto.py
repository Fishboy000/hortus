"""密码学原语的单测：元数据包裹 / 密钥派生 / 加解密 / 篡改检测。

只用 1000 次迭代——正确性不依赖迭代数，跑 600k 会让整个测试套变慢几十秒。
真实迭代数由 CONFIG["encryption_kdf_iterations"] 决定，在服务层测。
"""

from __future__ import annotations

import base64
import subprocess
import sys
import unittest

from app.core import crypto
from app.errors import ENCRYPTION_BAD_DATA, AppError


class TestMetadata(unittest.TestCase):
    def make(self, password="主密码123", iterations=1000):
        key = crypto.generate_data_key()
        return key, crypto.make_metadata(password, key, iterations)

    def test_roundtrip(self):
        key, meta = self.make()
        self.assertEqual(meta["version"], crypto.META_VERSION)
        self.assertEqual(meta["kdf"], crypto.KDF_NAME)
        self.assertEqual(meta["iterations"], 1000)
        self.assertNotIn("主密码123", str(meta))          # 口令绝不进元数据
        self.assertEqual(crypto.unwrap_data_key("主密码123", meta), key)

    def test_wrong_password_returns_none(self):
        _, meta = self.make()
        self.assertIsNone(crypto.unwrap_data_key("错的", meta))
        self.assertIsNone(crypto.unwrap_data_key("", meta))

    def test_tampered_wrapped_key_returns_none(self):
        _, meta = self.make()
        meta["wrapped_key"] = meta["wrapped_key"][:-4] + "AAAA"
        self.assertIsNone(crypto.unwrap_data_key("主密码123", meta))

    def test_each_setup_gets_fresh_salt(self):
        _, first = self.make()
        _, second = self.make()
        self.assertNotEqual(first["salt"], second["salt"])

    def test_parse_rejects_bad_shapes(self):
        for bad in (None, [], {}, {"version": 99}, {"version": 1, "kdf": "x"},
                    {"version": 1, "kdf": crypto.KDF_NAME, "iterations": 0,
                     "salt": "AAAA", "wrapped_key": "x"},
                    {"version": 1, "kdf": crypto.KDF_NAME, "iterations": 1000,
                     "salt": "不是base64", "wrapped_key": "x"}):
            self.assertIsNone(crypto.parse_metadata(bad), bad)
            self.assertIsNone(crypto.unwrap_data_key("x", bad), bad)

    def test_迭代数上限挡住放大攻击(self):
        """导回来的 garden.json 可以把 iterations 写成 10**9。

        没有上限时 unlock 会卡在 PBKDF2 里几十分钟且无法中断——这里按
        「元数据损坏」直接拒绝（实测 600k 迭代 0.41 秒，上限 10M ≈ 6.7 秒）。
        """
        _, meta = self.make()
        meta["iterations"] = crypto.MAX_KDF_ITERATIONS + 1
        self.assertIsNone(crypto.parse_metadata(meta))
        self.assertIsNone(crypto.unwrap_data_key("主密码123", meta))

    def test_meta_is_json_friendly(self):
        _, meta = self.make()
        b64 = base64.b64decode(meta["salt"], validate=True)
        self.assertEqual(len(b64), crypto.SALT_BYTES)
        self.assertIsInstance(meta["wrapped_key"], str)


class TestText(unittest.TestCase):
    def setUp(self):
        self.key = crypto.generate_data_key()

    def test_roundtrip_unicode(self):
        text = "# 标题\n正文 with emoji 🌱 and [[链接]]"
        token = crypto.encrypt_text(self.key, text)
        self.assertNotIn("标题", token)
        self.assertEqual(crypto.decrypt_text(self.key, token), text)

    def test_empty_text(self):
        token = crypto.encrypt_text(self.key, "")
        self.assertTrue(token)
        self.assertEqual(crypto.decrypt_text(self.key, token), "")

    def test_tamper_detected(self):
        token = crypto.encrypt_text(self.key, "不能被改")
        broken = token[:-2] + ("AA" if token[-2:] != "AA" else "BB")
        with self.assertRaises(AppError) as ctx:
            crypto.decrypt_text(self.key, broken)
        self.assertEqual(ctx.exception.code, ENCRYPTION_BAD_DATA)

    def test_wrong_key_detected(self):
        token = crypto.encrypt_text(self.key, "正文")
        with self.assertRaises(AppError):
            crypto.decrypt_text(crypto.generate_data_key(), token)

    def test_garbage_token_detected(self):
        for bad in ("", "not-a-token", "12345"):
            with self.assertRaises(AppError):
                crypto.decrypt_text(self.key, bad)


class TestRecovery(unittest.TestCase):
    def make(self, iterations=1000):
        key = crypto.generate_data_key()
        meta = crypto.make_metadata("主密码123", key, iterations)
        code = crypto.generate_recovery_code()
        salt, iters, _ = crypto.parse_metadata(meta)
        meta["wrapped_key_recovery"] = crypto.wrap_recovery(key, code, salt, iters)
        return key, meta, code

    def test_code_shape(self):
        code = crypto.generate_recovery_code()
        self.assertEqual(len(code), 26)
        self.assertTrue(code.isalnum())
        self.assertNotEqual(code, crypto.generate_recovery_code())

    def test_roundtrip_and_normalization(self):
        key, meta, code = self.make()
        self.assertEqual(crypto.unwrap_recovery(code, meta), key)
        spaced = "-".join(code[i:i + 5] for i in range(0, len(code), 5)).lower()
        self.assertEqual(crypto.unwrap_recovery(f"  {spaced}  ", meta), key)

    def test_wrong_code_returns_none(self):
        _, meta, code = self.make()
        other = crypto.generate_recovery_code()
        self.assertNotEqual(other, code)
        self.assertIsNone(crypto.unwrap_recovery(other, meta))
        self.assertIsNone(crypto.unwrap_recovery("", meta))

    def test_no_recovery_configured_returns_none(self):
        key = crypto.generate_data_key()
        meta = crypto.make_metadata("主密码123", key, 1000)
        self.assertIsNone(crypto.unwrap_recovery("AAAA", meta))

    def test_tampered_recovery_wrap_returns_none(self):
        _, meta, code = self.make()
        meta["wrapped_key_recovery"] = meta["wrapped_key_recovery"][:-4] + "AAAA"
        self.assertIsNone(crypto.unwrap_recovery(code, meta))


class TestLazyImport(unittest.TestCase):
    def test_import_crypto_does_not_import_cryptography(self):
        """启动路径只导入纯函数；Fernet 留到真正加解密时再取。"""
        code = "import sys, app.core.crypto; print('cryptography' in sys.modules)"
        out = subprocess.run([sys.executable, "-c", code],
                             capture_output=True, text=True, check=True)
        self.assertEqual(out.stdout.strip(), "False")


if __name__ == "__main__":
    unittest.main()
