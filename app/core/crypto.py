"""整库加密的密码学原语：PBKDF2 派生 KEK + Fernet 包裹随机数据密钥。

两层密钥，换来两个好处：

1. **换主密码不重写正文**。主密码只派生 KEK，用来包裹一把随机数据密钥；
   正文永远用数据密钥加密。改密只需重新包裹数据密钥——不碰 node_contents.json，
   也就不存在「改到一半崩溃、新旧密文混着、旧密码解不开新密码也解不开」的窗口。
2. **密文体积可控**。Fernet 的 token 是 urlsafe-base64 文本，可直接放进
   node_contents.json 的 c 字段；`e` 标记为 1 表示这一段是密文。

Fernet = AES-128-CBC + HMAC-SHA256 + 时间戳，自带完整性校验：密文被改一个字节
就会抛 InvalidToken，不会被当成乱码正文展示。

本模块只做纯计算（文件系统、仓储、会话状态都不碰），方便单测；
「什么时候解锁、元数据存哪」由 app/services/encryption_service.py 决定。
"""

from __future__ import annotations

import base64
import hashlib
import os
from functools import lru_cache
from typing import TYPE_CHECKING

if TYPE_CHECKING:                    # 仅类型检查用，运行时由 _fernet_api 按需导入
    from cryptography.fernet import Fernet

from app.errors import ENCRYPTION_BAD_DATA, AppError

META_VERSION = 1
KDF_NAME = "pbkdf2-sha256"
SALT_BYTES = 16
KEY_BYTES = 32                      # PBKDF2 输出长度；Fernet 要求 32 字节再 base64
# 迭代数上限：`encryption` 元数据来自 garden.json，而 garden.json 可能是从别人的
# 备份导回来的——把它写成 10**9 就能让 unlock 卡在 PBKDF2 里几十分钟且无法中断
# （导入扩大了信任边界，这里必须跟着收口）。默认 600k 实测 0.41 秒，上限 10M
# 约 6.7 秒，留足将来调高的余量；超过按「元数据损坏」处理。
MAX_KDF_ITERATIONS = 10_000_000


def new_salt() -> bytes:
    return os.urandom(SALT_BYTES)


def generate_data_key() -> bytes:
    """一把新的 Fernet 数据密钥（urlsafe-base64 文本的 bytes）。"""
    fernet, _ = _fernet_api()
    return fernet.generate_key()


def derive_kek(password: str, salt: bytes, iterations: int) -> bytes:
    """主密码 → KEK。KEK 只用来包裹数据密钥，绝不直接加密正文。"""
    digest = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt, int(iterations), dklen=KEY_BYTES)
    return base64.urlsafe_b64encode(digest)


def make_metadata(password: str, data_key: bytes, iterations: int,
                  salt: bytes | None = None) -> dict:
    """生成要存进 garden.json 顶层 encryption 的元数据。"""
    salt = salt or new_salt()
    token = _cipher(derive_kek(password, salt, iterations)).encrypt(data_key)
    return {
        "version": META_VERSION,
        "kdf": KDF_NAME,
        "iterations": int(iterations),
        "salt": _b64(salt),
        "wrapped_key": token.decode("ascii"),
    }


def parse_metadata(meta) -> tuple[bytes, int, bytes] | None:
    """校验并拆出 (salt, iterations, wrapped_key)；结构不认识返回 None。"""
    if not isinstance(meta, dict) or meta.get("version") != META_VERSION:
        return None
    if meta.get("kdf") != KDF_NAME:
        return None
    try:
        salt = _unb64(meta.get("salt"))
        iterations = int(meta.get("iterations"))
        wrapped = str(meta.get("wrapped_key") or "").encode("ascii")
    except (TypeError, ValueError, UnicodeEncodeError):
        return None
    if not 0 < iterations <= MAX_KDF_ITERATIONS or not salt or not wrapped:
        return None
    return salt, iterations, wrapped


def unwrap_data_key(password: str, meta) -> bytes | None:
    """用主密码解开数据密钥。口令不对 / 元数据损坏都返回 None，由调用方给错误码。"""
    parsed = parse_metadata(meta)
    if parsed is None:
        return None
    salt, iterations, wrapped = parsed
    _, invalid_token = _fernet_api()
    try:
        data_key = _cipher(derive_kek(password, salt, iterations)).decrypt(wrapped)
    except invalid_token:
        return None
    return data_key if _is_fernet_key(data_key) else None


def encrypt_text(data_key: bytes, text: str) -> str:
    return _cipher(data_key).encrypt((text or "").encode("utf-8")).decode("ascii")


def generate_recovery_code() -> str:
    """离线恢复码：16 字节随机 → 26 位 base32，供用户抄写保存。"""
    return base64.b32encode(os.urandom(16)).decode("ascii").rstrip("=")


def normalize_recovery_code(code: str) -> str:
    """抄写时可能带空格 / 连字符 / 小写，统一归一后再派生。"""
    return "".join(str(code or "").split()).replace("-", "").upper()


def wrap_recovery(data_key: bytes, code: str, salt: bytes, iterations: int) -> str:
    """恢复码派生的 KEK 再包一层数据密钥（与主密码共用 salt/iterations）。"""
    kek = derive_kek(normalize_recovery_code(code), salt, iterations)
    return _cipher(kek).encrypt(data_key).decode("ascii")


def unwrap_recovery(code: str, meta) -> bytes | None:
    """用恢复码解数据密钥。没配恢复 / 码不对 / 元数据坏都返回 None。"""
    parsed = parse_metadata(meta)
    if parsed is None or not isinstance(meta, dict):
        return None
    wrapped = meta.get("wrapped_key_recovery")
    if not isinstance(wrapped, str) or not wrapped:
        return None
    salt, iterations, _ = parsed
    _, invalid_token = _fernet_api()
    try:
        kek = derive_kek(normalize_recovery_code(code), salt, iterations)
        data_key = _cipher(kek).decrypt(wrapped.encode("ascii"))
    except (invalid_token, ValueError, UnicodeEncodeError):
        return None
    return data_key if _is_fernet_key(data_key) else None


def decrypt_text(data_key: bytes, token: str) -> str:
    _, invalid_token = _fernet_api()
    try:
        raw = _cipher(data_key).decrypt(str(token).encode("ascii"))
        return raw.decode("utf-8")
    except (invalid_token, ValueError, UnicodeError) as exc:
        raise AppError(ENCRYPTION_BAD_DATA, "加密正文无法解开：主密码不对或数据已损坏") from exc


@lru_cache(maxsize=1)
def _fernet_api():
    """Fernet 与 InvalidToken 只在真正加解密时导入，启动路径不背这个依赖。"""
    from cryptography.fernet import Fernet, InvalidToken
    return Fernet, InvalidToken


def _cipher(key: bytes) -> Fernet:
    fernet, _ = _fernet_api()
    return fernet(key)


def _is_fernet_key(raw: bytes) -> bool:
    fernet, _ = _fernet_api()
    try:
        fernet(raw)
        return True
    except (ValueError, TypeError):
        return False


def _b64(raw: bytes) -> str:
    return base64.b64encode(raw).decode("ascii")


def _unb64(value) -> bytes:
    if not isinstance(value, str):
        raise TypeError("salt 必须是 base64 字符串")
    return base64.b64decode(value.encode("ascii"), validate=True)
