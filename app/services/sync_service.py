"""手机 ↔ 电脑互联同步：状态持久化、配对记忆、双向安全合并与自动同步。

传输层在 app/core/sync_http.py（纯 stdlib HTTP 服务/客户端）；合并算法在
app/core/sync_merge.py；快照校验/防误删护栏在 app/core/sync_safety.py；
落盘备份与失败回滚在 app/data/sync_store.py。

  - 一端发起 pull：取对方快照（带数据修订号）→ 与本地 / 上次基点三份合并 →
    防误删护栏 → 先推回对方（对端会校验修订号，数据刚变则返回 SYNC_STALE
    让本端取新快照重试）→ 本机再写回合并结果；本机期间若又改动则跳过写回，
    下一轮自动同步再合并，绝不覆盖刚写的字。
  - 配对成功后记住对方地址与 6 位码（只存在本机 sync_state.json，不随快照外传），
    供 auto_pull 无感调用；换配对码导致失效时自动暂停并提示重新扫码。
  - 只同步节点树与正文（含加密标记），不含密码、回收站、设置和附件；
    每次写回前在 data/sync_backups/ 留核心备份，写回失败尝试回滚。
"""

from __future__ import annotations

import logging
import os
import platform
import threading
import uuid

from app.core.clock import now_str
from app.core.sync_http import (
    BASE_REV_HEADER,
    DEFAULT_PORT,
    SYNC_PATH,
    http_request,
    local_ips,
    parse_address,
    peer_unchanged,
    start_http_server,
    stop_http_server,
)
from app.core.sync_merge import merge
from app.core.sync_safety import safety_block, snapshot_fingerprint, validate_snapshot
from app.data.json_store import atomic_write, load_json
from app.errors import AppError, invalid_arg
from app.data.sync_store import SyncSnapshotStore

logger = logging.getLogger(__name__)

MAX_PULL_ATTEMPTS = 3


def _new_code() -> str:
    return f"{int.from_bytes(os.urandom(4), 'big') % 900000 + 100000}"


def _device_name() -> str:
    env = (os.environ.get("GARDEN_DEVICE_NAME") or "").strip()
    if env:
        return env
    if os.environ.get("GARDEN_DEVICE_KIND") == "mobile":
        return "安卓手机"
    return f"电脑 · {platform.node() or '本机'}"


def _paired(state: dict) -> bool:
    return bool(state.get("peer_address") and state.get("peer_code"))


def _auto_on(state: dict, paired: bool) -> bool:
    if not paired:
        return False
    return bool(state.get("auto_sync"))


def _val(state: dict, key: str, default=""):
    value = state.get(key)
    return default if value is None else value


class SyncService:
    def __init__(self, store, node_repo, content_repo):
        self.store = store
        self.node_repo = node_repo
        self.content_repo = content_repo
        self.data_dir = store.garden_path.parent
        self.state_path = self.data_dir / "sync_state.json"
        self.backups_dir = self.data_dir / "sync_backups"
        self._io = SyncSnapshotStore(store, content_repo, self.data_dir)
        self._lock = threading.RLock()
        self._pull_lock = threading.Lock()
        self._apply_lock = threading.Lock()
        self._server = None
        self._thread = None
        self._port = 0
        self._auto_error: dict = {}
        self._state = self._load_state()
        if self._state.get("enabled"):
            try:
                self.start_server()
            except Exception:                     # noqa: BLE001 - 自启失败不能拖垮主程序
                logger.warning("互联同步服务自启失败", exc_info=True)

    # ---------------- 状态 ----------------
    def _load_state(self) -> dict:
        doc = load_json(self.state_path, {}) or {}
        changed = False
        if not doc.get("device_id"):
            doc["device_id"] = uuid.uuid4().hex[:12]
            changed = True
        if not doc.get("code") or len(str(doc["code"])) != 6:
            doc["code"] = _new_code()
            changed = True
        for key, default in (("enabled", False), ("port", DEFAULT_PORT), ("base", {}),
                             ("last_result", {}), ("peer_address", ""), ("peer_code", ""),
                             ("auto_sync", False), ("last_peer_rev", "")):
            if key not in doc:
                doc[key] = default
                changed = True
        if changed:
            self._save_state(doc)
        return doc

    def _save_state(self, doc: dict) -> None:
        atomic_write(self.state_path, doc, backup_keep=0)

    @property
    def code(self) -> str:
        with self._lock:
            return str(self._state["code"])

    def info(self) -> dict:
        with self._lock:
            state = dict(self._state)
        count = len(self.store.raw.get("nodes") or [])
        return {"ok": True, "service": "hortus-sync", "version": 1,
                "device_id": state["device_id"], "name": _device_name(), "nodes": count,
                "rev": self.snapshot_rev()}

    def status(self) -> dict:
        with self._lock:
            state = self._state
            running = self._server is not None
            port = self._port or int(_val(state, "port", DEFAULT_PORT))
            err = dict(self._auto_error)
        paired = _paired(state)
        base = _val(state, "base", {})
        return {
            "enabled": bool(state.get("enabled")), "running": running, "port": port,
            "code": state["code"], "addresses": [f"{ip}:{port}" for ip in local_ips()],
            "name": _device_name(), "device_id": state["device_id"],
            "last_sync": _val(state, "last_sync"), "peer_name": _val(state, "peer_name"),
            "last_result": _val(state, "last_result", {}),
            "base_ready": bool(base.get("nodes")),
            "paired": paired, "peer_address": _val(state, "peer_address"),
            "auto_sync": _auto_on(state, paired), "last_error": err,
        }

    def set_enabled(self, on: bool) -> dict:
        with self._lock:
            self._state["enabled"] = bool(on)
            if on:
                self.start_server()
            else:
                self.stop_server()
            self._save_state(self._state)
        return self.status()

    def regenerate_code(self) -> dict:
        with self._lock:
            self._state["code"] = _new_code()
            self._save_state(self._state)
        return self.status()

    # ---------------- 本机监听 ----------------
    def start_server(self) -> int:
        with self._lock:
            if self._server is not None:
                return self._port
            pref = int(self._state.get("port") or DEFAULT_PORT)
            srv, th, port = start_http_server(self, pref)
            self._server, self._thread, self._port = srv, th, port
            self._state["port"] = port
            logger.info("互联同步服务已监听 0.0.0.0:%s", port)
            return port

    def stop_server(self) -> None:
        with self._lock:
            srv, th = self._server, self._thread
            self._server = self._thread = None
        stop_http_server(srv, th)

    def shutdown(self) -> None:
        self.stop_server()

    # ---------------- 快照读写 ----------------
    def local_snapshot(self) -> dict:
        with self._lock:
            device_id = self._state["device_id"]
        return self._io.local_snapshot(device_id, _device_name())

    def export_snapshot(self) -> bytes:
        return _dump_snapshot(self.local_snapshot())

    def export_snapshot_with_rev(self) -> tuple[bytes, str]:
        with self.store.lock:
            snap = self.local_snapshot()
            return _dump_snapshot(snap), snapshot_fingerprint(snap)

    def snapshot_rev(self) -> str:
        with self.store.lock:
            return snapshot_fingerprint(self.local_snapshot())

    def apply_snapshot(self, snapshot: dict, source: str = "remote") -> dict:
        "把快照写回本机；返回本次变化统计与安全备份名。"
        return self._io.apply(snapshot, source)

    # ---------------- 客户端：发起一次双向同步 ----------------
    def pull(self, address: str, code: str) -> dict:
        """连对方 → 取快照 → 三份合并 → 先推回对方 → 本机写回。"""
        if not self._pull_lock.acquire(blocking=False):
            raise AppError("SYNC_BUSY", "正在同步中，请稍候")
        try:
            return self._pull_retry(address, code)
        finally:
            self._pull_lock.release()

    def _pull_retry(self, address: str, code: str) -> dict:
        last: AppError | None = None
        for attempt in range(MAX_PULL_ATTEMPTS):
            try:
                return self._pull_once(address, code)
            except AppError as exc:
                if exc.code not in ("SYNC_STALE", "SYNC_LOCAL_CHANGED") or attempt == MAX_PULL_ATTEMPTS - 1:
                    raise
                last = exc
        raise last or AppError("SYNC_STALE", "同步数据变化太快，请稍后再试")

    def _base_for(self, peer_id) -> dict:
        with self._lock:
            if self._state.get("peer_id") == peer_id:
                return self._state.get("base") or {}
            return {}

    def _prepare_merge(self, remote: dict, peer_id):
        with self.store.lock:
            local = self.local_snapshot()
            use_base = self._base_for(peer_id)
            merged, stats = merge(local, remote, use_base)
            block = safety_block(local, remote, merged, use_base)
            if block:
                raise AppError("SYNC_SAFETY_BLOCK", block)
            before = self._io.diff_stats(local.get("nodes") or [], merged.get("nodes") or [],
                                         local.get("contents") or {}, merged.get("contents") or {})
            return merged, stats, before, snapshot_fingerprint(local)

    def _push_remote(self, base_url: str, code: str, merged: dict, remote_rev: str) -> dict:
        try:
            return http_request(base_url + "/apply", code, self._state["device_id"],
                                payload=merged,
                                opts={"timeout": 30, "headers": {BASE_REV_HEADER: remote_rev}}) or {}
        except AppError as exc:
            if exc.code == "SYNC_STALE":
                raise
            raise AppError("SYNC_PUSH_FAILED",
                           f"写回对方失败，本机数据未改动：{exc.message}") from exc

    def _pull_once(self, address: str, code: str) -> dict:
        base_url, code, peer_id, peer_name, remote, remote_rev, norm_addr = \
            self._fetch_remote(address, code)
        merged, stats, before, local_rev = self._prepare_merge(remote, peer_id)
        pushed = self._push_remote(base_url, code, merged, remote_rev)
        with self.store.lock:
            if snapshot_fingerprint(self.local_snapshot()) != local_rev:
                raise AppError("SYNC_LOCAL_CHANGED", "本机内容在同步期间有更新，正在重新合并")
            applied = self.apply_snapshot(merged, source="local")
        self._remember((peer_id, peer_name), merged, stats,
                       (norm_addr, code, self.snapshot_rev()))
        return {"peer": peer_name, "stats": stats, "local": before,
                "remote": pushed.get("stats") or {}, "changed": bool(applied.get("changed")),
                "safety_backup": applied.get("safety_backup") or "", "auto_sync": True}

    def _fetch_remote(self, address: str, code: str):
        host, port = parse_address(address)
        code = str(code or "").strip()
        if not code:
            raise invalid_arg("请填写对方的配对码")
        base_url = f"http://{host}:{port}{SYNC_PATH}"
        dev = self._state["device_id"]
        ping = http_request(base_url + "/ping", code, dev, opts={"timeout": 8})
        if ping.get("device_id") == dev:
            raise invalid_arg("这是本机地址，请填写另一台设备的地址（电脑端看设置里的「本机地址」）")
        remote, headers = http_request(base_url + "/snapshot", code, dev,
                                       opts={"timeout": 30, "with_headers": True})
        validate_snapshot(remote)
        rev = headers.get("x-hortus-rev") or snapshot_fingerprint(remote)
        return (base_url, code, ping.get("device_id"), ping.get("name") or f"{host}:{port}",
                remote, rev, f"{host}:{port}")

    # ---------------- 服务端：接收对方推回的合并结果 ----------------
    def receive_snapshot(self, snapshot: dict, peer_id: str, base_rev: str = "") -> dict:
        """对端把合并结果推过来：校验修订号与防误删护栏后写回，并记下共同基点。"""
        validate_snapshot(snapshot)
        with self._apply_lock:
            with self.store.lock:
                if base_rev and snapshot_fingerprint(self.local_snapshot()) != base_rev:
                    raise AppError("SYNC_STALE", "对方数据刚有更新，请重试同步")
                local = self.local_snapshot()
                with self._lock:
                    base = (self._state.get("base") or {}) if self._state.get("peer_id") == peer_id else {}
                block = safety_block(local, snapshot, snapshot, base)
                if block:
                    raise AppError("SYNC_SAFETY_BLOCK", block)
                result = self._io.apply(snapshot, source="remote")
                self.record_peer(snapshot, peer_id, result.get("stats") or {})
                return result

    # ---------------- 自动同步（用记住的配对） ----------------
    def auto_pull(self, force: bool = False) -> dict:
        with self._lock:
            state = dict(self._state)
        reason = self._auto_gate(state, force)
        if reason:
            return {"attempted": False, "ok": True, "reason": reason}
        if self._pull_lock.locked():
            return {"attempted": False, "ok": True, "reason": "busy"}
        try:
            # 轻量轮询：先比对双方修订号，两端都没变就跳过整包快照传输；
            # 这样手机端可以高频检查（有改动几秒内就同步），不用每轮都搬整库。
            if not force and peer_unchanged(state.get("peer_address"), state.get("peer_code"),
                                             state.get("device_id"), state.get("last_peer_rev"),
                                             self.snapshot_rev):
                return {"attempted": True, "ok": True, "changed": False, "skipped": "unchanged",
                        "stats": {"added": 0, "updated": 0, "deleted": 0}}
            res = self.pull(str(state.get("peer_address") or ""), str(state.get("peer_code") or ""))
        except AppError as exc:
            return self._auto_fail(exc)
        except Exception as exc:  # noqa: BLE001 - 自动同步不能把后台任务打崩
            logger.exception("自动同步出错")
            self._auto_error = {"code": "SYNC_INTERNAL", "message": str(exc), "at": now_str()}
            return {"attempted": True, "ok": False, "error": "SYNC_INTERNAL",
                    "message": "自动同步出错，已跳过本次"}
        return {"attempted": True, "ok": True, **res}

    @staticmethod
    def _auto_gate(state: dict, force: bool) -> str:
        if not state.get("peer_address") or not state.get("peer_code"):
            return "unpaired"
        if not state.get("enabled"):
            return "disabled"
        if not force and not state.get("auto_sync"):
            return "paused"
        return ""

    def _auto_fail(self, exc: AppError) -> dict:
        if exc.code == "SYNC_BUSY":
            return {"attempted": False, "ok": True, "reason": "busy"}
        self._auto_error = {"code": exc.code, "message": exc.message, "at": now_str()}
        if exc.code == "SYNC_BAD_CODE":
            with self._lock:
                self._state["auto_sync"] = False
                self._save_state(self._state)
        return {"attempted": True, "ok": False, "error": exc.code, "message": exc.message}

    # ---------------- 基点与配对记忆 ----------------
    def _remember(self, peer, merged: dict, stats: dict, pairing=None) -> None:
        peer_id, peer_name = peer
        with self._lock:
            self._state["peer_id"] = peer_id
            self._state["peer_name"] = peer_name
            self._state["last_sync"] = now_str()
            self._state["last_result"] = stats
            self._state["base"] = {"nodes": merged.get("nodes") or [],
                                   "contents": merged.get("contents") or {}}
            if pairing:
                address, code = pairing[0], pairing[1]
                if len(pairing) > 2 and pairing[2]:
                    self._state["last_peer_rev"] = str(pairing[2])
                if address:
                    self._state["peer_address"] = address
                if code:
                    self._state["peer_code"] = code
                if address and code:
                    self._state["auto_sync"] = True
            self._auto_error = {}
            self._save_state(self._state)

    def record_peer(self, snapshot: dict, peer_id: str, stats: dict) -> None:
        "远端把我写成了这份合并结果：记下基点与对方身份，下次从任一端发起都一致。"
        if not peer_id:
            return
        with self._lock:
            same = self._state.get("peer_id") == peer_id
            self._state["peer_id"] = peer_id
            self._state["peer_name"] = self._state.get("peer_name") if same else "对方设备"
            self._state["last_sync"] = now_str()
            self._state["last_result"] = stats
            self._state["base"] = {"nodes": snapshot.get("nodes") or [],
                                   "contents": snapshot.get("contents") or {}}
            self._state["last_peer_rev"] = self.snapshot_rev()
            self._save_state(self._state)

def _dump_snapshot(snap: dict) -> bytes:
    import json
    return json.dumps(snap, ensure_ascii=False).encode("utf-8")
