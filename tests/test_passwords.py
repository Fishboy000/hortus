"""登录口令哈希原语的单测：格式自描述、盐随机、比较恒定、坏串一律拒绝。"""

from __future__ import annotations

import unittest

from app.core import passwords


class TestPasswords(unittest.TestCase):
    def test_roundtrip(self):
        record = passwords.hash_password("s3cret", iterations=1000)
        self.assertTrue(record.startswith("pbkdf2_sha256$1000$"))
        self.assertTrue(passwords.verify(record, "s3cret"))

    def test_rejects_wrong_password(self):
        record = passwords.hash_password("s3cret", iterations=1000)
        for bad in ("s3cret ", "S3cret", "", "s3cret2"):
            self.assertFalse(passwords.verify(record, bad), bad)

    def test_salt_is_random(self):
        a = passwords.hash_password("same", iterations=1000)
        b = passwords.hash_password("same", iterations=1000)
        self.assertNotEqual(a, b)
        self.assertTrue(passwords.verify(a, "same"))
        self.assertTrue(passwords.verify(b, "same"))

    def test_unicode_password(self):
        record = passwords.hash_password("中文口令🔒", iterations=1000)
        self.assertTrue(passwords.verify(record, "中文口令🔒"))
        self.assertFalse(passwords.verify(record, "中文口令"))

    def test_iterations_are_read_from_record(self):
        # 迭代数写在串里，日后调高默认值不影响旧记录
        record = passwords.hash_password("s3cret", iterations=2000)
        self.assertTrue(passwords.verify(record, "s3cret"))

    def test_malformed_records_rejected(self):
        good = passwords.hash_password("s3cret", iterations=1000)
        scheme, iters, salt, digest = good.split("$")
        cases = [
            None, "", "s3cret", 42, [],
            f"bcrypt${iters}${salt}${digest}",
            f"{scheme}$oops${salt}${digest}",
            f"{scheme}$0${salt}${digest}",
            f"{scheme}${iters}$!!!${digest}",
            f"{scheme}${iters}${salt}$AAAA",
            "$".join([scheme, iters, salt]),
        ]
        for record in cases:
            self.assertFalse(passwords.verify(record, "s3cret"), record)

    def test_tampered_digest_rejected(self):
        good = passwords.hash_password("s3cret", iterations=1000)
        scheme, iters, salt, digest = good.split("$")
        flipped = ("A" if digest[0] != "A" else "B") + digest[1:]
        self.assertFalse(passwords.verify(f"{scheme}${iters}${salt}${flipped}", "s3cret"))


if __name__ == "__main__":
    unittest.main()
