"""登录口令的哈希存储：PBKDF2-HMAC-SHA256 + 随机盐。

存储串自描述（算法 / 迭代数 / 盐 / 摘要），日后调高迭代数，旧记录仍能校验：
    pbkdf2_sha256$600000$<salt_b64>$<digest_b64>

登录门禁原本全程只读；旧库里的明文 `password` 会在一次成功登录后升级成本模块
产出的哈希串，明文随即从 garden.json 删除。初始密码 123456 没有明文可升级，
保持「缺失即回退」，不因此产生写盘。
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import os

SCHEME = "pbkdf2_sha256"
# OWASP 2023 对 PBKDF2-HMAC-SHA256 的建议量级；只在登录时算一次，约 0.2 秒。
ITERATIONS = 600_000
# 迭代数上限：记录自描述、旧库改迭代数后仍要能校验，但「从文件读到的数字」不能
# 无限大——garden.json 可能是导回来的别人的备份，写成 10**9 会让登录卡死几十分钟。
# 与 crypto.MAX_KDF_ITERATIONS 同值（两处都要能独立导入，不做跨模块依赖）。
MAX_ITERATIONS = 10_000_000
SALT_BYTES = 16
DIGEST_BYTES = 32


def hash_password(password: str, iterations: int = ITERATIONS) -> str:
    salt = os.urandom(SALT_BYTES)
    digest = _derive(password, salt, iterations)
    return f"{SCHEME}${int(iterations)}${_b64(salt)}${_b64(digest)}"


def verify(stored, password: str) -> bool:
    parsed = _parse(stored)
    if parsed is None:
        return False
    iterations, salt, expected = parsed
    return hmac.compare_digest(_derive(password, salt, iterations), expected)


def _derive(password: str, salt: bytes, iterations: int) -> bytes:
    return hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt, int(iterations), dklen=DIGEST_BYTES)


def _parse(stored):
    if not isinstance(stored, str):
        return None
    parts = stored.split("$")
    if len(parts) != 4 or parts[0] != SCHEME:
        return None
    try:
        iterations = int(parts[1])
        salt = _unb64(parts[2])
        expected = _unb64(parts[3])
    except (TypeError, ValueError):
        return None
    if not 0 < iterations <= MAX_ITERATIONS or len(salt) < 8 or len(expected) != DIGEST_BYTES:
        return None
    return iterations, salt, expected


def _b64(raw: bytes) -> str:
    return base64.b64encode(raw).decode("ascii")


def _unb64(value: str) -> bytes:
    return base64.b64decode(value.encode("ascii"), validate=True)
