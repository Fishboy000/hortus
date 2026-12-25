"""云端同步的目录布局规则（纯函数，无 IO）：路径、文件名、最新修订挑选、回放与清理判定。

云端布局（设计见 docs/07-方案-云端同步（WebDAV加密中转）.md）：
  hortus-sync/meta.json
  hortus-sync/devices/<device_id>/<rev:012d>-<sha16>.bin

每台设备只写自己的目录、文件只增不改（文件名含修订号与密文 SHA-256 前 16 位）；
读取时每台设备取最大修订号，比本机记住的「已见修订号」旧的快照一律拒收（防回放）。
本模块不碰网络与磁盘，由 app/services/cloud_sync.py 调用。
"""

from __future__ import annotations

import gzip
import hashlib
import json
import re

from app.core import sync_crypto as sc
from app.core.sync_safety import validate_snapshot
from app.errors import AppError, invalid_arg

ROOT = "hortus-sync"
META_PATH = f"{ROOT}/meta.json"
DATA_DIR = f"{ROOT}/data"
KEEP_PER_DEVICE = 3
MAX_PLAIN_BYTES = 64 * 1024 * 1024        # 与局域网同步 MAX_BODY 同口径
MAX_REV = 999_999_999_999
DEFAULT_DELAY_MINUTES = 15
MAX_DELAY_MINUTES = 1440                  # 最多 24 小时；0 表示改后立即上传

_DEVICE_RE = re.compile(r"^[0-9a-f]{8,32}$")
_SNAPSHOT_RE = re.compile(r"^(\d{12})-([0-9a-f]{16})\.bin$")


def valid_device_id(value: str) -> bool:
    return bool(_DEVICE_RE.match(str(value or "")))


def meta_id_of(meta_raw: bytes) -> str:
    """meta.json 原始字节的 SHA-256 前 12 位：一个 meta 一代密钥纪元（epoch）。
    云端 meta 被重建（新密钥）时 epoch 变化，数据目录随之换新，旧快照不会被误读。"""
    return hashlib.sha256(meta_raw).hexdigest()[:12]


def devices_dir(meta_id: str) -> str:
    if not valid_device_id(meta_id):
        raise ValueError(f"meta_id 不合法：{meta_id!r}")
    return f"{DATA_DIR}/{meta_id}/devices"


def device_dir(meta_id: str, device_id: str) -> str:
    if not valid_device_id(device_id):
        raise ValueError(f"设备 ID 不合法：{device_id!r}")
    return f"{devices_dir(meta_id)}/{device_id}"


def snapshot_path(meta_id: str, device_id: str, name: str) -> str:
    return f"{device_dir(meta_id, device_id)}/{name}"


def snapshot_filename(rev: int, cipher_sha256: str) -> str:
    return f"{int(rev):012d}-{str(cipher_sha256)[:16]}.bin"


def parse_snapshot_name(name: str) -> tuple[int, str] | None:
    """`000000000003-abcd...bin` → (修订号, 哈希前缀)；不认识的返回 None。"""
    match = _SNAPSHOT_RE.match(str(name or ""))
    if not match:
        return None
    rev = int(match.group(1))
    return (rev, match.group(2)) if 0 < rev <= MAX_REV else None


def device_ids_from_listing(entries) -> list[str]:
    """从 devices 目录的列出结果里挑出合法设备目录（忽略别的文件与怪异名字）。"""
    ids = []
    for entry in entries or []:
        if getattr(entry, "is_dir", False) and valid_device_id(entry.name):
            ids.append(entry.name)
    return sorted(ids)


def latest_snapshot(names) -> tuple[int, str, str] | None:
    """一组文件名里选修订号最大的那个 → (修订号, 哈希前缀, 文件名)；并列取哈希较大者。"""
    parsed = []
    for name in names or []:
        info = parse_snapshot_name(name)
        if info:
            parsed.append((info[0], info[1], name))
    if not parsed:
        return None
    return max(parsed, key=lambda item: (item[0], item[1]))


def should_skip_replay(seen_rev, candidate_rev: int) -> bool:
    """候选修订号不大于本机已见 → 旧快照 / 重放，跳过。"""
    try:
        return int(candidate_rev) <= int(seen_rev or 0)
    except (TypeError, ValueError):
        return False


def obsolete_snapshots(names, keep: int = KEEP_PER_DEVICE) -> list[str]:
    """该设备目录里可以清理的旧快照名：按修订号降序保留最新 keep 个，其余删。"""
    parsed = []
    for name in names or []:
        info = parse_snapshot_name(name)
        if info:
            parsed.append((info[0], info[1], name))
    parsed.sort(key=lambda item: (item[0], item[1]), reverse=True)
    return [name for _rev, _h, name in parsed[int(keep):]]


def snapshot_aad(device_id: str, rev: int) -> bytes:
    """每份快照的附加认证数据：把密文绑定到设备与修订号，换文件/换名都解不开。"""
    return f"hortus-sync|{device_id}|{int(rev)}".encode("ascii")


def normalize_delay_minutes(raw) -> int:
    """云端自动同步延迟（分钟）：0–1440 的整数；非法输入抛 INVALID_ARG。"""
    if isinstance(raw, bool) or (isinstance(raw, float) and not raw.is_integer()):
        raise invalid_arg("云端同步延迟必须是整数分钟")
    if isinstance(raw, str) and not raw.strip():
        raise invalid_arg(f"云端同步延迟需为 0–{MAX_DELAY_MINUTES} 分钟的整数")
    try:
        value = int(raw)
    except (TypeError, ValueError):
        raise invalid_arg(f"云端同步延迟需为 0–{MAX_DELAY_MINUTES} 分钟的整数") from None
    if not 0 <= value <= MAX_DELAY_MINUTES:
        raise invalid_arg(f"云端同步延迟需为 0–{MAX_DELAY_MINUTES} 分钟的整数")
    return value


def delay_or_default(raw) -> int:
    try:
        return normalize_delay_minutes(raw)
    except AppError:
        return DEFAULT_DELAY_MINUTES


def epoch_state(state: dict, meta_id: str) -> dict:
    """云端 meta 的密钥纪元变了（新云盘 / 云端被重置）：重置本机游标，旧纪元目录不再读。"""
    if state.get("meta_id") == meta_id:
        return state
    out = dict(state)
    out.update({"meta_id": meta_id, "rev": 0, "seen": {}, "base": {}, "last_pushed": "", "peers": []})
    return out


def encode_snapshot(snapshot: dict) -> bytes:
    raw = json.dumps(snapshot, ensure_ascii=False).encode("utf-8")
    if len(raw) > MAX_PLAIN_BYTES:
        raise AppError("CLOUD_TOO_LARGE", "知识库快照超过 64 MB 上限，暂不能走云端同步")
    return gzip.compress(raw, compresslevel=6, mtime=0)


def decode_snapshot(data_key: bytes, raw: bytes, peer: str, rev: int) -> dict:
    plain = sc.open_sealed(data_key, raw, snapshot_aad(peer, rev))
    try:
        snapshot = json.loads(gzip.decompress(plain).decode("utf-8"))
    except (OSError, UnicodeDecodeError, ValueError):
        raise AppError("CLOUD_BAD_DATA", f"云端设备 {peer[:6]} 的快照解压失败，已中止同步") from None
    try:
        validate_snapshot(snapshot)
    except AppError as exc:
        raise AppError("CLOUD_BAD_DATA", f"云端设备 {peer[:6]} 的快照内容不合法：{exc.message}") from exc
    return snapshot