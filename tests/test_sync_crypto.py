"""云端同步密码学原语（app/core/sync_crypto.py）：密钥包裹 + 分块 AEAD 的往返与篡改拒绝。"""
from __future__ import annotations

import unittest

from app.core import sync_crypto as sc
from app.errors import AppError

FAST = (1024, 8, 1)          # 单测用小 KDF 参数提速；默认参数另有一例覆盖


class TestKeyWrap(unittest.TestCase):
    def test_make_and_unwrap_meta(self):
        key = sc.new_key()
        meta = sc.make_meta("同步口令-123", key, params=FAST)
        self.assertEqual(sc.parse_meta(meta)[1], FAST)
        self.assertEqual(sc.unwrap_key("同步口令-123", meta), key)

    def test_default_params_roundtrip(self):
        key = sc.new_key()
        meta = sc.make_meta("passphrase", key)
        self.assertEqual((meta["n"], meta["r"], meta["p"]), (sc.KDF_N, sc.KDF_R, sc.KDF_P))
        self.assertEqual(sc.unwrap_key("passphrase", meta), key)

    def test_wrong_passphrase_returns_none(self):
        meta = sc.make_meta("right", sc.new_key(), params=FAST)
        self.assertIsNone(sc.unwrap_key("wrong", meta))
        self.assertIsNone(sc.unwrap_key("", meta))

    def test_parse_meta_rejects_unknown_or_out_of_range(self):
        meta = sc.make_meta("pw", sc.new_key(), params=FAST)
        self.assertIsNone(sc.parse_meta({**meta, "v": 2}))
        self.assertIsNone(sc.parse_meta({**meta, "kdf": "pbkdf2"}))
        self.assertIsNone(sc.parse_meta({**meta, "n": 1 << 21}))
        self.assertIsNone(sc.parse_meta({**meta, "n": 3000}))      # 非 2 的幂
        self.assertIsNone(sc.parse_meta({**meta, "r": 99}))
        self.assertIsNone(sc.parse_meta({**meta, "salt": "bogus!"}))
        self.assertIsNone(sc.parse_meta("not a dict"))

    def test_tampered_params_do_not_unwrap(self):
        meta = sc.make_meta("pw", sc.new_key(), params=FAST)
        lowered = {**meta, "n": 1024}
        self.assertEqual(sc.unwrap_key("pw", lowered), sc.unwrap_key("pw", meta))   # 同参数本身可解
        changed = {**meta, "n": 2048}                                              # 篡改参数 → AAD 不匹配
        self.assertIsNone(sc.unwrap_key("pw", changed))

    def test_tampered_wrapped_key_returns_none(self):
        meta = sc.make_meta("pw", sc.new_key(), params=FAST)
        raw = bytearray(sc._unb64(meta["wrapped"]))
        raw[-1] ^= 0xFF
        self.assertIsNone(sc.unwrap_key("pw", {**meta, "wrapped": sc._b64(bytes(raw))}))

    def test_make_meta_rejects_bad_key_length(self):
        with self.assertRaises(AppError):
            sc.make_meta("pw", b"too-short", params=FAST)


class TestSeal(unittest.TestCase):
    def setUp(self):
        self.key = sc.new_key()

    def test_roundtrip_empty_and_small(self):
        for plain in (b"", b"hello hortus", b"\x00" * 100):
            blob = sc.seal(self.key, plain, aad=b"dev1:1")
            self.assertTrue(blob.startswith(sc.MAGIC))
            self.assertEqual(sc.open_sealed(self.key, blob, aad=b"dev1:1"), plain)

    def test_roundtrip_exact_chunk_multiple_and_multi_chunk(self):
        for size in (sc.CHUNK_SIZE, sc.CHUNK_SIZE * 2, sc.CHUNK_SIZE * 3 + 7):
            plain = (b"abcdefgh" * (size // 8 + 1))[:size]
            blob = sc.seal(self.key, plain, aad=b"a")
            self.assertEqual(len(blob), sc.HEADER_SIZE + size + sc.TAG_SIZE * ((size - 1) // sc.CHUNK_SIZE + 1))
            self.assertEqual(sc.open_sealed(self.key, blob, aad=b"a"), plain)

    def test_seal_is_randomized(self):
        a = sc.seal(self.key, b"same")
        b = sc.seal(self.key, b"same")
        self.assertNotEqual(a, b)

    def test_wrong_key_fails(self):
        blob = sc.seal(self.key, b"secret text")
        with self.assertRaises(AppError) as ctx:
            sc.open_sealed(sc.new_key(), blob)
        self.assertEqual(ctx.exception.code, sc.BAD_DATA)

    def test_wrong_aad_fails(self):
        blob = sc.seal(self.key, b"secret text", aad=b"devA:1")
        with self.assertRaises(AppError):
            sc.open_sealed(self.key, blob, aad=b"devB:1")

    def test_flipped_bit_fails(self):
        blob = bytearray(sc.seal(self.key, b"x" * 1000))
        blob[sc.HEADER_SIZE + 10] ^= 0x01
        with self.assertRaises(AppError):
            sc.open_sealed(self.key, bytes(blob))

    def test_tampered_header_fails(self):
        blob = bytearray(sc.seal(self.key, b"x" * 10))
        blob[sc.HEADER_SIZE - 1] ^= 0x01          # nonce 前缀
        with self.assertRaises(AppError):
            sc.open_sealed(self.key, bytes(blob))

    def test_truncated_fails(self):
        blob = sc.seal(self.key, b"y" * (sc.CHUNK_SIZE * 2 + 10))
        for cut in (1, sc.TAG_SIZE, sc.CHUNK_SIZE + sc.TAG_SIZE):
            with self.assertRaises(AppError):
                sc.open_sealed(self.key, blob[:-cut])

    def test_swapped_chunks_fail(self):
        plain = b"A" * sc.CHUNK_SIZE + b"B" * sc.CHUNK_SIZE
        blob = sc.seal(self.key, plain)
        step = sc.CHUNK_SIZE + sc.TAG_SIZE
        body = blob[sc.HEADER_SIZE:]
        swapped = blob[:sc.HEADER_SIZE] + body[step:2 * step] + body[:step]
        with self.assertRaises(AppError):
            sc.open_sealed(self.key, swapped)

    def test_bad_magic_version_or_short(self):
        blob = sc.seal(self.key, b"abc")
        for bad in (b"NOTMAGIC" + blob[8:], blob[:8] + b"\x02" + blob[9:],
                    blob[:8] + bytes([1, 9]) + blob[10:], blob[:10], b""):
            with self.assertRaises(AppError) as ctx:
                sc.open_sealed(self.key, bad)
            self.assertEqual(ctx.exception.code, sc.BAD_DATA)


if __name__ == "__main__":
    unittest.main()