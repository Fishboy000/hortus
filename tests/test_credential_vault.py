"""本地云端凭据保护模块单测：DPAPI / 本地密钥回退、状态 JSON 信封迁移辅助。"""

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from app.data import credential_vault as vault


class TestCredentialVault(unittest.TestCase):
    def test_local_key_fallback_roundtrips_and_rejects_other_key(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp) / "vault"
            blob = vault.protect_text(folder, "本地口令 secret", use_dpapi=False)
            self.assertEqual(blob["scheme"], "localkey")
            self.assertNotIn("secret", json.dumps(blob, ensure_ascii=False))
            self.assertTrue((folder / vault.KEY_FILENAME).is_file())
            self.assertEqual(vault.unprotect_text(folder, blob), "本地口令 secret")
            other = Path(tmp) / "other"
            other.mkdir()
            self.assertEqual(vault.unprotect_text(other, blob), "", "换密钥文件不能解密")

    def test_dpapi_on_windows_and_fallback_when_disabled(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            dpapi = vault.protect_text(folder, "口令 dpapi")
            if dpapi["scheme"] == "dpapi":
                self.assertEqual(vault.unprotect_text(folder, dpapi), "口令 dpapi")
            local = vault.protect_text(folder, "口令 local", use_dpapi=False)
            self.assertEqual(local["scheme"], "localkey")
            self.assertEqual(vault.unprotect_text(folder, local), "口令 local")

    def test_protect_and_hydrate_state_secrets_clear_plaintext(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            doc = {"device_id": "d1", "password": "app-secret", "passphrase": "sync-secret"}
            disk = vault.protect_state_secrets(folder, doc)
            self.assertEqual(disk["password"], "")
            self.assertEqual(disk["passphrase"], "")
            self.assertTrue(disk["password_enc"]["data"])
            self.assertNotIn("app-secret", json.dumps(disk, ensure_ascii=False))
            loaded, migrated = vault.hydrate_state_secrets(folder, disk)
            self.assertFalse(migrated, "已是密文状态不需要再次迁移")
            self.assertEqual(loaded["password"], "app-secret")
            self.assertEqual(loaded["passphrase"], "sync-secret")
            legacy = {"password": "plain-app", "passphrase": "plain-sync"}
            loaded2, migrated2 = vault.hydrate_state_secrets(folder, legacy)
            self.assertTrue(migrated2, "旧明文状态加载后应触发迁移落盘")
            self.assertEqual(loaded2["password"], "plain-app")

    def test_corrupted_or_unknown_envelopes_degrade_to_empty(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            self.assertEqual(vault.unprotect_text(folder, None), "")
            self.assertEqual(vault.unprotect_text(folder, {"v": 1, "scheme": "nope", "data": "x"}), "")
            self.assertEqual(vault.unprotect_text(folder, {"v": 1, "scheme": "localkey", "data": "坏密文"}), "")
            self.assertEqual(vault.unprotect_text(folder, {"v": 99, "scheme": "dpapi", "data": "x"}), "")


if __name__ == "__main__":
    unittest.main()