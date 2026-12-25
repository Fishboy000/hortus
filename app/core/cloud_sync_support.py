"""CloudSyncService 的纯辅助与远程轻量检查（无状态、不直接持有服务状态）。"""

from __future__ import annotations

import json
import logging
import os
import platform

from app.core import sync_cloud as layout
from app.core import sync_crypto as sc
from app.core.sync_webdav import WebDAVClient
from app.errors import AppError

logger = logging.getLogger(__name__)

PAUSE_CODES = frozenset({"CLOUD_BAD_PASS", "CLOUD_BAD_META", "CLOUD_AUTH_FAILED"})
CFG_KEYS = ("url", "user", "password", "passphrase")
ZERO_STATS = {"added": 0, "updated": 0, "deleted": 0}


def device_name() -> str:
    env = (os.environ.get("GARDEN_DEVICE_NAME") or "").strip()
    if env:
        return env
    if os.environ.get("GARDEN_DEVICE_KIND") == "mobile":
        return "安卓手机"
    return f"电脑 · {platform.node() or '本机'}"


def configured(state: dict) -> bool:
    return all(str(state.get(key) or "").strip() for key in CFG_KEYS)


def add_stats(left: dict, right: dict) -> dict:
    return {key: int(left.get(key) or 0) + int((right or {}).get(key) or 0)
            for key in ("added", "updated", "deleted")}


def parse_json(raw: bytes):
    try:
        return json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise AppError("CLOUD_BAD_META", "云端同步元数据损坏（不是合法 JSON）") from None


def make_client(state: dict, timeout: float | None = None, retry_delays=None) -> WebDAVClient:
    client = WebDAVClient(state["url"], state["user"], state["password"])
    if timeout is not None:
        client.timeout = timeout
    if retry_delays is not None:
        client.retry_delays = retry_delays
    return client


def verify_remote(client: WebDAVClient, path: str, cipher: bytes) -> bool:
    back = client.get(path)
    return bool(back) and sc.sha256_hex(back) == sc.sha256_hex(cipher)


def remote_has_changes(client: WebDAVClient, state: dict) -> bool:
    """轻量判断：只列设备目录与对端最新修订号，不下载任何快照。"""
    entries = client.list_dir(layout.devices_dir(state["meta_id"]))
    seen = state.get("seen") or {}
    for peer in layout.device_ids_from_listing(entries or []):
        if peer == state["device_id"]:
            continue
        listing = client.list_dir(layout.device_dir(state["meta_id"], peer)) or []
        latest = layout.latest_snapshot([e.name for e in listing if not e.is_dir])
        if latest is not None and not layout.should_skip_replay(seen.get(peer, 0), latest[0]):
            return True
    return False


def run_exit_sync(svc, timeout: float, box: dict) -> None:
    try:
        box["result"] = svc.sync(timeout=min(2.0, timeout / 2), retry_delays=(0.05, 0.1))
    except AppError as exc:
        box["error"] = {"code": exc.code, "message": exc.message}
    except Exception as exc:                       # noqa: BLE001 - 退出兜底不能抛
        logger.exception("退出时云端同步异常")
        box["error"] = {"code": "CLOUD_INTERNAL", "message": str(exc)}