"""云端同步的密码学原语：口令 → KEK 包裹随机数据密钥，快照分块 AES-256-GCM 封包。

设计口径见 docs/07-方案-云端同步（WebDAV加密中转）.md：
  - 两层密钥（同 Joplin）：随机 32 字节数据密钥 DK 只加密快照；同步口令经 scrypt
    派生 KEK，只包裹 DK。改口令只重包 DK，不用重传任何快照。
  - 分块 AEAD（同 rclone crypt / age STREAM）：每块 64 KiB，每块 AAD 绑定调用方
    附加上下文 + 文件头 + 块序号 + 末块标志；换序、截断、换文件都解不开。
  - 解密失败统一报 CLOUD_BAD_DATA，不区分「口令错 / 被改 / 截断」，不降级输出。

本模块只做纯计算（不碰文件、网络、状态），方便单测；云端目录与同步编排在
app/core/sync_cloud.py 与 app/services/cloud_sync.py。
"""

from __future__ import annotations

import base64
import os
import struct
from functools import lru_cache

from app.errors import AppError, invalid_arg

# ---- 快照密文格式 ----
MAGIC = b"HORTUS01"
FORMAT_VERSION = 1
ALG_AES_GCM = 1
NONCE_PREFIX_BYTES = 8
HEADER_SIZE = len(MAGIC) + 2 + NONCE_PREFIX_BYTES
CHUNK_SIZE = 64 * 1024
TAG_SIZE = 16
MAX_CHUNKS = (1 << 32) - 1

# ---- 密钥与元数据 ----
META_VERSION = 1
KDF_NAME = "scrypt"
KDF_N, KDF_R, KDF_P = 32768, 8, 1
MAX_KDF_N, MAX_KDF_R, MAX_KDF_P = 1 << 20, 16, 4
SALT_BYTES = 16
KEY_BYTES = 32
NONCE_BYTES = 12
META_AAD = b"hortus-sync-meta-v1"

BAD_DATA = "CLOUD_BAD_DATA"


def new_salt() -> bytes:
    return os.urandom(SALT_BYTES)


def new_key() -> bytes:
    return os.urandom(KEY_BYTES)


def _kdf_bytes(n: int, r: int, p: int) -> bytes:
    """scrypt 参数的规范化字节串：加进 KEK 的 AAD，防止参数被改后仍能解开。"""
    return f"n={n};r={r};p={p}".encode("ascii")


def derive_kek(passphrase: str, salt: bytes, params: tuple[int, int, int] = (KDF_N, KDF_R, KDF_P)) -> bytes:
    n, r, p = params
    scrypt_cls = _scrypt_cls()
    if not salt or not passphrase:
        raise invalid_arg("同步口令不能为空")
    kdf = scrypt_cls(salt=salt, length=KEY_BYTES, n=int(n), r=int(r), p=int(p))
    return kdf.derive(passphrase.encode("utf-8"))


def make_meta(passphrase: str, data_key: bytes, salt: bytes | None = None,
              params: tuple[int, int, int] = (KDF_N, KDF_R, KDF_P)) -> dict:
    """生成要写到云端的 meta（明文，只含公开 KDF 参数与被包裹的 DK）。"""
    if len(data_key) != KEY_BYTES:
        raise invalid_arg("数据密钥长度不对")
    n, r, p = params
    salt = salt or new_salt()
    kek = derive_kek(passphrase, salt, (n, r, p))
    wrapped = _seal_single(kek, data_key, _meta_aad(n, r, p))
    return {"v": META_VERSION, "kdf": KDF_NAME, "n": n, "r": r, "p": p,
            "salt": _b64(salt), "wrapped": _b64(wrapped)}


def parse_meta(meta) -> tuple[bytes, tuple[int, int, int], bytes] | None:
    """校验并拆出 (salt, (n, r, p), wrapped)；结构不合法返回 None。"""
    if not isinstance(meta, dict) or meta.get("v") != META_VERSION or meta.get("kdf") != KDF_NAME:
        return None
    try:
        n, r, p = int(meta.get("n")), int(meta.get("r")), int(meta.get("p"))
        salt = _unb64(meta.get("salt"))
        wrapped = _unb64(meta.get("wrapped"))
    except (TypeError, ValueError):
        return None
    if not _params_ok(n, r, p) or len(salt) != SALT_BYTES or not wrapped:
        return None
    return salt, (n, r, p), wrapped


def unwrap_key(passphrase: str, meta) -> bytes | None:
    """用同步口令解出 DK；口令不对 / 元数据坏都返回 None，由调用方给错误码。"""
    parsed = parse_meta(meta)
    if parsed is None or not passphrase:
        return None
    salt, (n, r, p), wrapped = parsed
    kek = derive_kek(passphrase, salt, (n, r, p))
    _, invalid_tag = _aes_api()
    try:
        key = _open_single(kek, wrapped, _meta_aad(n, r, p))
    except (invalid_tag, ValueError):
        return None
    return key if len(key) == KEY_BYTES else None


def seal(data_key: bytes, plaintext: bytes, aad: bytes = b"") -> bytes:
    """明文 → 魔数头 + 64 KiB 分块 GCM 密文。"""
    if len(data_key) != KEY_BYTES:
        raise invalid_arg("数据密钥长度不对")
    aead_cls, _ = _aes_api()
    aead = aead_cls(data_key)
    header = MAGIC + bytes([FORMAT_VERSION, ALG_AES_GCM]) + os.urandom(NONCE_PREFIX_BYTES)
    prefix = header[len(MAGIC) + 2:]
    chunks = _split_chunks(plaintext)
    out = bytearray(header)
    for idx, chunk in enumerate(chunks):
        last = idx == len(chunks) - 1
        nonce = _chunk_nonce(prefix, idx)
        out += aead.encrypt(nonce, chunk, _chunk_aad(aad, header, idx, last))
    return bytes(out)


def open_sealed(data_key: bytes, blob: bytes, aad: bytes = b"") -> bytes:
    """密文 → 明文。任何一步失败统一抛 CLOUD_BAD_DATA。"""
    if len(data_key) != KEY_BYTES:
        raise invalid_arg("数据密钥长度不对")
    aead_cls, invalid_tag = _aes_api()
    header, body = _split_header(blob)
    prefix = header[len(MAGIC) + 2:]
    aead = aead_cls(data_key)
    out = bytearray()
    step = CHUNK_SIZE + TAG_SIZE
    total = len(body)
    idx = 0
    while idx * step < total or idx == 0:
        start = idx * step
        piece = body[start:start + step]
        last = start + step >= total
        try:
            out += aead.decrypt(_chunk_nonce(prefix, idx), piece, _chunk_aad(aad, header, idx, last))
        except (invalid_tag, ValueError) as exc:
            raise AppError(BAD_DATA, "云端快照无法解密：同步口令不对或数据已损坏") from exc
        idx += 1
        if last:
            break
    return bytes(out)


def sha256_hex(raw: bytes) -> str:
    import hashlib
    return hashlib.sha256(raw).hexdigest()


# ---------------- 内部步骤 ----------------

def _params_ok(n: int, r: int, p: int) -> bool:
    if n < 1024 or n > MAX_KDF_N or (n & (n - 1)):
        return False
    return 1 <= r <= MAX_KDF_R and 1 <= p <= MAX_KDF_P


def _meta_aad(n: int, r: int, p: int) -> bytes:
    return META_AAD + b"|" + _kdf_bytes(n, r, p)


def _seal_single(key: bytes, data: bytes, aad: bytes) -> bytes:
    aead_cls, _ = _aes_api()
    nonce = os.urandom(NONCE_BYTES)
    return nonce + aead_cls(key).encrypt(nonce, data, aad)


def _open_single(key: bytes, blob: bytes, aad: bytes) -> bytes:
    aead_cls, _ = _aes_api()
    if len(blob) <= NONCE_BYTES:
        raise ValueError("密文太短")
    return aead_cls(key).decrypt(blob[:NONCE_BYTES], blob[NONCE_BYTES:], aad)


def _split_chunks(plaintext: bytes) -> list[bytes]:
    if not plaintext:
        return [b""]
    chunks = [plaintext[i:i + CHUNK_SIZE] for i in range(0, len(plaintext), CHUNK_SIZE)]
    if len(chunks) > MAX_CHUNKS:
        raise invalid_arg("快照太大，超出单文件分块上限")
    return chunks


def _split_header(blob: bytes) -> tuple[bytes, bytes]:
    if len(blob) < HEADER_SIZE + TAG_SIZE or blob[:len(MAGIC)] != MAGIC:
        raise AppError(BAD_DATA, "云端快照格式不认识或已损坏")
    if blob[len(MAGIC)] != FORMAT_VERSION or blob[len(MAGIC) + 1] != ALG_AES_GCM:
        raise AppError(BAD_DATA, "云端快照版本或算法不受支持")
    return blob[:HEADER_SIZE], blob[HEADER_SIZE:]


def _chunk_nonce(prefix: bytes, idx: int) -> bytes:
    return prefix + struct.pack(">I", idx)


def _chunk_aad(aad: bytes, header: bytes, idx: int, last: bool) -> bytes:
    return aad + header + struct.pack(">IB", idx, 1 if last else 0)


@lru_cache(maxsize=1)
def _aes_api():
    """AESGCM / InvalidTag 只在真正加解密时导入，启动路径不背这个依赖。"""
    from cryptography.exceptions import InvalidTag
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    return AESGCM, InvalidTag


@lru_cache(maxsize=1)
def _scrypt_cls():
    from cryptography.hazmat.primitives.kdf.scrypt import Scrypt
    return Scrypt


def _b64(raw: bytes) -> str:
    return base64.b64encode(raw).decode("ascii")


def _unb64(value) -> bytes:
    if not isinstance(value, str) or not value:
        raise ValueError("需要 base64 字符串")
    return base64.b64decode(value.encode("ascii"), validate=True)

