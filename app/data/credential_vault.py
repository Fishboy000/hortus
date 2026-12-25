"""云端同步本地凭据保护：状态文件里的网盘应用密码与同步口令不落明文。

方案：
- Windows：DPAPI（CryptProtectData，CurrentUser 范围），密文绑定当前 Windows 用户；
- 其他平台（以及 DPAPI 不可用时）：数据目录内 0600 权限的随机密钥文件 + Fernet。
状态文件只存 {v, scheme, data} 密文信封；旧版明文状态在加载时自动迁移，
内存中仍保留明文供同步使用。密钥文件不入库、不随状态文件之外的东西上传。
"""

from __future__ import annotations

import base64
import ctypes
import os
from pathlib import Path

KEY_FILENAME = ".cloud_credentials.key"
SECRET_FIELDS = (("password", "password_enc"), ("passphrase", "passphrase_enc"))
_ENTROPY = b"Hortus.cloud-sync.credentials.v1"
_VERSION = 1


def hydrate_state_secrets(data_dir, doc: dict) -> tuple[dict, bool]:
    """把状态文件读入内存：密文字段解密回明文；旧版明文字段标记为需迁移。"""
    out = dict(doc or {})
    migrated = False
    for key, enc_key in SECRET_FIELDS:
        plain = str(out.get(key) or "")
        blob = out.get(enc_key)
        if plain:
            migrated = True                 # 旧版明文（或调用方刚写入）：落盘时改密文
        elif isinstance(blob, dict) and blob:
            out[key] = unprotect_text(data_dir, blob)
        else:
            out[key] = ""
    return out, migrated


def protect_state_secrets(data_dir, doc: dict) -> dict:
    """生成落盘副本：清除明文字段，写入密文信封；空值保留原密文不动。"""
    disk = dict(doc or {})
    for key, enc_key in SECRET_FIELDS:
        plain = str(doc.get(key) or "")
        disk[key] = ""
        if plain:
            disk[enc_key] = protect_text(data_dir, plain)
        elif not isinstance(disk.get(enc_key), dict):
            disk[enc_key] = {}
    return disk


def protect_text(data_dir, text: str, use_dpapi: bool | None = None) -> dict:
    """明文 → 密文信封；Windows 默认 DPAPI，失败时回退本地密钥文件。"""
    raw = str(text).encode("utf-8")
    prefer = (os.name == "nt") if use_dpapi is None else bool(use_dpapi)
    if prefer:
        try:
            cipher = _dpapi_protect(raw)
            return {"v": _VERSION, "scheme": "dpapi",
                    "data": base64.b64encode(cipher).decode("ascii")}
        except Exception:                    # noqa: BLE001 - DPAPI 不可用/被策略禁用时回退
            pass
    token = _fernet(_local_key(data_dir)).encrypt(raw).decode("ascii")
    return {"v": _VERSION, "scheme": "localkey", "data": token}


def unprotect_text(data_dir, blob) -> str:
    """密文信封 → 明文；格式不认识或密钥不匹配（如换 Windows 用户）返回空串。"""
    if not isinstance(blob, dict) or blob.get("v") != _VERSION:
        return ""
    data = blob.get("data")
    if not isinstance(data, str) or not data:
        return ""
    try:
        if blob.get("scheme") == "dpapi":
            raw = _dpapi_unprotect(base64.b64decode(data.encode("ascii"), validate=True))
        elif blob.get("scheme") == "localkey":
            raw = _fernet(_local_key(data_dir)).decrypt(data.encode("ascii"))
        else:
            return ""
        return raw.decode("utf-8")
    except Exception:                        # noqa: BLE001 - 凭据损坏不能拖垮启动
        return ""


def _fernet(key: bytes):
    from cryptography.fernet import Fernet
    return Fernet(base64.urlsafe_b64encode(key))


def _local_key(data_dir) -> bytes:
    folder = Path(data_dir)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / KEY_FILENAME
    if path.is_file():
        raw = path.read_bytes()
        if len(raw) == 32:
            return raw
    raw = os.urandom(32)
    try:
        fd = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as fh:
            fh.write(raw)
        return raw
    except FileExistsError:
        existing = path.read_bytes()
        if len(existing) == 32:
            return existing
        path.write_bytes(raw)
        return raw


class _DataBlob(ctypes.Structure):
    _fields_ = [("cbData", ctypes.c_uint32), ("pbData", ctypes.POINTER(ctypes.c_byte))]


def _win_blob(raw: bytes):
    buf = ctypes.create_string_buffer(raw, len(raw))
    return _DataBlob(len(raw), ctypes.cast(buf, ctypes.POINTER(ctypes.c_byte))), buf


def _dpapi_protect(raw: bytes) -> bytes:
    return _dpapi_call("CryptProtectData", raw)


def _dpapi_unprotect(raw: bytes) -> bytes:
    return _dpapi_call("CryptUnprotectData", raw)


def _dpapi_call(name: str, raw: bytes) -> bytes:
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    in_blob, in_buf = _win_blob(raw)
    entropy_blob, entropy_buf = _win_blob(_ENTROPY)
    out_blob = _DataBlob()
    ok = getattr(crypt32, name)(
        ctypes.byref(in_blob), None, ctypes.byref(entropy_blob),
        None, None, 0, ctypes.byref(out_blob))
    if not ok:
        raise OSError("DPAPI 调用失败")
    try:
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        if out_blob.pbData:
            kernel32.LocalFree(ctypes.cast(out_blob.pbData, ctypes.c_void_p))