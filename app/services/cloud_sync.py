"""云端同步（WebDAV 加密中转）的编排服务，设计见 docs/07-方案-云端同步（WebDAV加密中转）.md。

一次同步（sync）：
  1. 读/建云端 meta，用同步口令解出数据密钥 DK（口令不对 → CLOUD_BAD_PASS 并暂停自动同步）；
     meta 的哈希是「密钥纪元」meta_id（云端 meta 被重建时纪元变化 → 重置游标，只读新纪元目录）；
  2. 列 data/<meta_id>/devices/<id>/，每台对端取最大修订号（≤ 已见修订号视为回放，跳过）→ 下载 → 校验哈希
     → 解密（AAD 绑定设备与修订号）→ 解压 → validate_snapshot；
  3. 持 store.lock：本地快照 + 各对端快照 + 基点做三方合并 → safety_block 护栏 → 写回本机
     （SyncSnapshotStore.apply：写前备份、失败回滚、保留顶层 settings/password/trash）；
  4. 本地合并结果与上次已推送的指纹不同才推新修订：gzip → 封包 → PUT 新文件 → 读回校验哈希
     → 清理自己目录的旧快照（留最近 3 份）；
  5. 记住基点、各对端已见修订号、自己的修订号与已推送指纹。

状态文件 data/cloud_sync_state.json 只存在本机（与 sync_state.json 同信任级别，不进快照、不上传）；
status() 不返回密码与口令。网络/解密失败不修改本地数据。
"""

from __future__ import annotations

import json
import logging
import threading
import uuid

from app.core import sync_cloud as layout
from app.core import sync_crypto as sc
from app.core.clock import now_str
from app.core.sync_merge import merge
from app.core.sync_safety import push_block, safety_block, snapshot_fingerprint
from app.core.sync_webdav import WebDAVClient, normalize_base_url
from app.data.credential_vault import hydrate_state_secrets, protect_state_secrets
from app.data.json_store import atomic_write, load_json
from app.data.sync_store import SyncSnapshotStore
from app.errors import AppError, invalid_arg
from app.core.cloud_sync_support import (
    PAUSE_CODES, ZERO_STATS, add_stats, configured, device_name, make_client,
    parse_json, remote_has_changes, run_exit_sync, verify_remote,
)

logger = logging.getLogger(__name__)

MAX_ATTEMPTS = 3
EXIT_TIMEOUT = 4.0


class CloudSyncService:
    def __init__(self, store, node_repo, content_repo):
        self.store = store
        self.data_dir = store.garden_path.parent
        self.state_path = self.data_dir / "cloud_sync_state.json"
        self._io = SyncSnapshotStore(store, content_repo, self.data_dir)
        self._lock = threading.RLock()
        self._sync_lock = threading.Lock()
        self._key_cache: tuple[str, str, bytes] | None = None   # (口令, meta 哈希, DK)：免每轮重复 scrypt
        self._state = self._load_state()

    # ---------------- 状态持久化 ----------------
    def _load_state(self) -> dict:
        doc = load_json(self.state_path, {}) or {}
        doc, secrets_changed = hydrate_state_secrets(self.data_dir, doc)
        changed = bool(secrets_changed)
        if not layout.valid_device_id(doc.get("device_id") or ""):
            doc["device_id"] = uuid.uuid4().hex[:12]
            changed = True
        defaults = {"url": "", "user": "", "password": "", "passphrase": "", "meta_id": "", "rev": 0,
                    "seen": {}, "base": {}, "last_sync": "", "last_result": {}, "last_error": {},
                    "auto_sync": False, "last_pushed": "", "peers": [],
                    "delay_minutes": layout.DEFAULT_DELAY_MINUTES}
        for key, default in defaults.items():
            if key not in doc:
                doc[key] = default.copy() if isinstance(default, (dict, list)) else default
                changed = True
        delay = layout.delay_or_default(doc.get("delay_minutes"))
        if doc.get("delay_minutes") != delay:
            doc["delay_minutes"] = delay
            changed = True
        if changed:
            self._save_state(doc)
        return doc

    def _save_state(self, doc: dict) -> None:
        atomic_write(self.state_path, protect_state_secrets(self.data_dir, doc), backup_keep=0)

    def _snapshot_state(self) -> dict:
        with self._lock:
            state = dict(self._state)
            state["seen"] = dict(state.get("seen") or {})
            return state

    def status(self) -> dict:
        state = self._snapshot_state()
        configured_ = configured(state)
        return {
            "configured": configured_, "url": state.get("url") or "", "user": state.get("user") or "",
            "has_password": bool(state.get("password")), "has_passphrase": bool(state.get("passphrase")),
            "device_id": state.get("device_id") or "", "rev": int(state.get("rev") or 0),
            "auto_sync": bool(state.get("auto_sync")) if configured_ else False,
            "peers": list(state.get("peers") or []), "last_sync": state.get("last_sync") or "",
            "last_result": state.get("last_result") or {}, "last_error": state.get("last_error") or {},
            "delay_minutes": layout.delay_or_default(state.get("delay_minutes")),
            "pending": self._pending(state),
        }

    def set_delay(self, minutes) -> dict:
        value = layout.normalize_delay_minutes(minutes)
        with self._lock:
            self._state["delay_minutes"] = value
            self._save_state(self._state)
        return self.status()

    def pending(self) -> bool:
        """本机当前快照是否与上次成功上传云端的快照不同。"""
        return self._pending(self._snapshot_state())

    def _pending(self, state: dict) -> bool:
        if not configured(state):
            return False
        snap = self._io.local_snapshot(state.get("device_id") or "", device_name())
        return snapshot_fingerprint(snap) != str(state.get("last_pushed") or "")

    def configure(self, fields: dict) -> dict:
        """保存云端同步配置。换地址或换同步口令会重置本机的云端身份/修订号（旧云端数据不删）。"""
        url = normalize_base_url(fields.get("url"))
        user = str(fields.get("user") or "").strip()
        password = str(fields.get("password") or "")
        passphrase = str(fields.get("passphrase") or "")
        if not user:
            raise invalid_arg("请填写网盘账号")
        if not password:
            raise invalid_arg("请填写网盘应用密码")
        if len(passphrase) < 6:
            raise invalid_arg("同步口令至少 6 位（两台设备要填同一个）")
        with self._lock:
            state = self._state
            moved = configured(state) and (url != state.get("url") or passphrase != state.get("passphrase"))
            if moved:
                state.update({"rev": 0, "seen": {}, "base": {}, "last_pushed": "",
                              "peers": [], "meta_id": "", "device_id": uuid.uuid4().hex[:12]})
            state.update({"url": url, "user": user, "password": password,
                          "passphrase": passphrase, "auto_sync": True, "last_error": {}})
            self._key_cache = None
            self._save_state(state)
        return self.status()

    # ---------------- 同步入口 ----------------
    def sync(self, timeout: float | None = None, retry_delays=None) -> dict:
        if not self._sync_lock.acquire(blocking=False):
            raise AppError("CLOUD_BUSY", "云端同步正在进行中，请稍候")
        try:
            return self._sync_retry(timeout, retry_delays)
        finally:
            self._sync_lock.release()

    def _sync_retry(self, timeout: float | None = None, retry_delays=None) -> dict:
        last: AppError | None = None
        for attempt in range(MAX_ATTEMPTS):
            try:
                return self._sync_once(timeout, retry_delays)
            except AppError as exc:
                self._note_error(exc)
                if exc.code != "CLOUD_LOCAL_CHANGED" or attempt == MAX_ATTEMPTS - 1:
                    raise
                last = exc
        raise last or AppError("CLOUD_LOCAL_CHANGED", "本机内容一直在变，请稍后再试")

    def _sync_once(self, timeout: float | None = None, retry_delays=None) -> dict:
        state = self._snapshot_state()
        if not configured(state):
            raise invalid_arg("请先填写云端同步配置（地址、账号、应用密码、同步口令）")
        client = make_client(state, timeout, retry_delays)
        data_key, meta_id = self._ensure_key(client, state["passphrase"])
        state = layout.epoch_state(state, meta_id)    # 云端 meta 重建（新密钥纪元）→ 重置本机游标
        ctx = {"client": client, "data_key": data_key, "meta_id": meta_id}
        remotes = self._read_remotes(ctx, state)
        merged, applied, outcome = self._merge_and_apply(state, remotes)
        rev, pushed = self._maybe_push(ctx, state, merged)
        self._remember(merged, {"meta_id": meta_id, "peers": outcome[0], "stats": outcome[1],
                                "rev": rev, "pushed": pushed})
        return {"stats": outcome[1], "local": applied.get("stats") or dict(ZERO_STATS),
                "changed": bool(applied.get("changed")), "safety_backup": applied.get("safety_backup") or "",
                "pushed": pushed, "rev": rev, "peers": [item["name"] for item in outcome[0]]}

    def auto_sync(self, force: bool = False) -> dict:
        with self._lock:
            state = dict(self._state)
        if not configured(state):
            return {"attempted": False, "ok": True, "reason": "unconfigured"}
        if not state.get("auto_sync") and not force:
            return {"attempted": False, "ok": True, "reason": "paused"}
        if self._sync_lock.locked():
            return {"attempted": False, "ok": True, "reason": "busy"}
        try:
            result = self.sync()
        except AppError as exc:
            return {"attempted": True, "ok": False, "error": exc.code, "message": exc.message}
        except Exception as exc:               # noqa: BLE001 - 自动同步不能把后台任务打崩
            logger.exception("云端自动同步出错")
            return {"attempted": True, "ok": False, "error": "CLOUD_INTERNAL", "message": str(exc)}
        return {"attempted": True, "ok": True, **result}

    def pull_if_changed(self) -> dict:
        """启动/回前台轻量检查：只读 meta 与对端最新修订号，有变化才走整轮同步。"""
        state = self._snapshot_state()
        if not configured(state):
            return {"attempted": False, "ok": True, "reason": "unconfigured"}
        if not state.get("auto_sync"):
            return {"attempted": False, "ok": True, "reason": "paused"}
        if not self._sync_lock.acquire(blocking=False):
            return {"attempted": False, "ok": True, "reason": "busy"}
        try:
            try:
                client = make_client(state)
                raw = client.get(layout.META_PATH)
                if raw is None:
                    return {"attempted": True, "ok": True, "changed": False, "skipped": "empty"}
                state = layout.epoch_state(state, layout.meta_id_of(raw))
                if not remote_has_changes(client, state):
                    return {"attempted": True, "ok": True, "changed": False, "skipped": "unchanged"}
            except AppError as exc:
                self._note_error(exc)
                return {"attempted": True, "ok": False, "error": exc.code, "message": exc.message}
            try:
                result = self._sync_retry()
            except AppError as exc:
                return {"attempted": True, "ok": False, "error": exc.code, "message": exc.message}
            return {"attempted": True, "ok": True, **result}
        except Exception as exc:               # noqa: BLE001 - 轻量检查不能把前台任务打崩
            logger.exception("云端轻量检查出错")
            return {"attempted": True, "ok": False, "error": "CLOUD_INTERNAL", "message": str(exc)}
        finally:
            self._sync_lock.release()

    def flush_on_exit(self, timeout: float = EXIT_TIMEOUT) -> dict:
        """正常退出兜底：有待上传改动才同步一次；总等待受 timeout 硬限制。"""
        state = self._snapshot_state()
        if not configured(state) or not state.get("auto_sync"):
            return {"attempted": False, "ok": True, "reason": "inactive"}
        if not self._pending(state):
            return {"attempted": False, "ok": True, "reason": "clean"}
        box: dict = {}
        worker = threading.Thread(target=run_exit_sync, args=(self, timeout, box),
                                  name="cloud-exit-flush", daemon=True)
        worker.start()
        worker.join(max(0.0, timeout))
        if worker.is_alive():
            logger.warning("退出时云端同步超过 %.1f 秒，已放弃；下次启动或关闭再补", timeout)
            return {"attempted": True, "ok": False, "error": "CLOUD_EXIT_TIMEOUT"}
        if box.get("error"):
            logger.warning("退出时云端同步失败：%s", box["error"].get("message") or box["error"].get("code"))
            return {"attempted": True, "ok": False, **box["error"]}
        result = box.get("result") or {}
        return {"attempted": True, "ok": True, "pushed": bool(result.get("pushed")),
                "rev": int(result.get("rev") or 0)}

    def _note_error(self, exc: AppError) -> None:
        with self._lock:
            state = self._state
            state["last_error"] = {"code": exc.code, "message": exc.message, "at": now_str()}
            if exc.code in PAUSE_CODES:
                state["auto_sync"] = False
            self._save_state(state)

    # ---------------- 密钥引导 ----------------
    def _ensure_key(self, client: WebDAVClient, passphrase: str) -> tuple[bytes, str]:
        """返回 (数据密钥 DK, meta_id)。DK 按 (口令, meta 原始字节哈希) 缓存，免每轮重复 scrypt。"""
        raw = client.get(layout.META_PATH)
        if raw is None:
            return self._create_meta(client, passphrase)
        meta_hash = sc.sha256_hex(raw)
        cached = self._key_cache
        if cached and cached[0] == passphrase and cached[1] == meta_hash:
            return cached[2], layout.meta_id_of(raw)
        data_key = sc.unwrap_key(passphrase, parse_json(raw))
        if data_key is None:
            raise AppError("CLOUD_BAD_PASS", "同步口令不对，无法解密云端数据（请确认两台设备填的是同一个口令）")
        self._key_cache = (passphrase, meta_hash, data_key)
        return data_key, layout.meta_id_of(raw)

    def _create_meta(self, client: WebDAVClient, passphrase: str) -> tuple[bytes, str]:
        data_key = sc.new_key()
        meta = sc.make_meta(passphrase, data_key)
        client.put(layout.META_PATH, json.dumps(meta, ensure_ascii=False).encode("utf-8"))
        back = client.get(layout.META_PATH)
        if not back or sc.unwrap_key(passphrase, parse_json(back)) != data_key:
            raise AppError("CLOUD_META_RACE", "云端同步元数据刚被另一台设备创建，请再同步一次")
        self._key_cache = (passphrase, sc.sha256_hex(back), data_key)
        return data_key, layout.meta_id_of(back)

    # ---------------- 读远端 ----------------
    def _read_remotes(self, ctx: dict, state: dict) -> list[dict]:
        entries = ctx["client"].list_dir(layout.devices_dir(ctx["meta_id"]))
        out: list[dict] = []
        for peer in layout.device_ids_from_listing(entries or []):
            if peer == state["device_id"]:
                continue
            item = self._read_peer(ctx, peer, state["seen"].get(peer, 0))
            if item:
                out.append(item)
        return out

    def _read_peer(self, ctx: dict, peer: str, seen_rev) -> dict | None:
        client = ctx["client"]
        listing = client.list_dir(layout.device_dir(ctx["meta_id"], peer)) or []
        latest = layout.latest_snapshot([e.name for e in listing if not e.is_dir])
        if latest is None or layout.should_skip_replay(seen_rev, latest[0]):
            return None
        rev, hash16, filename = latest
        raw = client.get(layout.snapshot_path(ctx["meta_id"], peer, filename))
        if raw is None:                        # 列目录与下载之间被对端清理：下一轮再取
            return None
        if sc.sha256_hex(raw)[:16] != hash16:
            raise AppError("CLOUD_BAD_DATA", f"云端设备 {peer[:6]} 的快照校验失败（哈希不符），已中止同步")
        snapshot = layout.decode_snapshot(ctx["data_key"], raw, peer, rev)
        return {"device_id": peer, "rev": rev, "snapshot": snapshot,
                "name": str(snapshot.get("name") or peer[:6])}

    # ---------------- 合并与写回 ----------------
    def _merge_and_apply(self, state: dict, remotes: list[dict]):
        with self.store.lock:
            local = self._io.local_snapshot(state["device_id"], device_name())
            merged, peers, stats = self._merge_remotes(local, state.get("base") or {}, remotes)
            if snapshot_fingerprint(merged) != snapshot_fingerprint(local):
                applied = self._io.apply(merged, source="cloud")
            else:
                applied = {"stats": dict(ZERO_STATS), "safety_backup": "", "changed": False}
        return merged, applied, (peers, stats)

    @staticmethod
    def _merge_remotes(local: dict, base: dict, remotes: list[dict]):
        merged, peers, total = local, [], dict(ZERO_STATS)
        for item in remotes:
            remote = item["snapshot"]
            if not remote.get("nodes") and local.get("nodes"):
                logger.info("跳过云端空快照（新设备尚未初始化）：%s", item["device_id"][:6])
                continue
            candidate, stats = merge(merged, remote, base)
            block = safety_block(local, remote, candidate, base)
            if block:
                raise AppError("CLOUD_SAFETY_BLOCK", block)
            merged, peers, total = candidate, peers + [item], add_stats(total, stats)
        return merged, peers, total

    # ---------------- 推送自己的新快照 ----------------
    def _maybe_push(self, ctx: dict, state: dict, merged: dict):
        fingerprint = snapshot_fingerprint(merged)
        if fingerprint == state.get("last_pushed"):
            return int(state.get("rev") or 0), False
        block = push_block(state.get("base") or {}, merged)
        if block:
            raise AppError("CLOUD_SAFETY_BLOCK", block)
        rev = int(state.get("rev") or 0) + 1
        cipher = sc.seal(ctx["data_key"], layout.encode_snapshot(merged), layout.snapshot_aad(state["device_id"], rev))
        name = layout.snapshot_filename(rev, sc.sha256_hex(cipher))
        path = layout.snapshot_path(ctx["meta_id"], state["device_id"], name)
        ctx["client"].put(path, cipher)
        if not verify_remote(ctx["client"], path, cipher):
            raise AppError("CLOUD_VERIFY_FAILED", "云端快照上传后校验不一致，请重试同步")
        self._cleanup_old(ctx, state["device_id"])
        return rev, True

    def _cleanup_old(self, ctx: dict, device_id: str) -> None:
        try:
            client, meta_id = ctx["client"], ctx["meta_id"]
            listing = client.list_dir(layout.device_dir(meta_id, device_id)) or []
            for name in layout.obsolete_snapshots([e.name for e in listing if not e.is_dir]):
                client.delete(layout.snapshot_path(meta_id, device_id, name))
        except AppError as exc:                # 清理失败不影响本次同步结果
            logger.warning("清理云端旧快照失败：%s", exc.message)

    def _remember(self, merged: dict, outcome: dict) -> None:
        with self._lock:
            state = self._state
            state["base"] = {"nodes": merged.get("nodes") or [], "contents": merged.get("contents") or {}}
            seen = dict(state.get("seen") or {})
            for item in outcome["peers"]:
                seen[item["device_id"]] = int(item["rev"])
            state.update({"meta_id": outcome["meta_id"], "seen": seen,
                          "peers": [item["name"] for item in outcome["peers"]],
                          "last_sync": now_str(), "last_result": outcome["stats"], "last_error": {}})
            if outcome["pushed"]:
                state["rev"] = int(outcome["rev"])
                state["last_pushed"] = snapshot_fingerprint(merged)
            self._save_state(state)