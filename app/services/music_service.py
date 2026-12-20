"""音乐模块用例：扫描目录、曲库、歌单、播放定位。

R3：本服务不 import 任何其它 service。读配置走注入的 read_config，
不反向依赖 SettingsService。所有会写盘的动作都经 MusicStore，形状清洗在 core。
"""

from __future__ import annotations

import logging
import uuid
from pathlib import Path

from app.core.music_online import clean_online_meta, pinned_id_of, pinned_summary
from app.core.music_rules import (FAVORITE_ID, MAX_NAME, clean_playlist,
                                  favorite_playlist, folder_options,
                                  folder_track_ids, sort_tracks)
from app.data import music_history, music_settings
from app.errors import AppError, NOT_FOUND, invalid_arg
from app.data.music_files import MusicFiles
from app.data.music_rescan import MusicScanRunner

logger = logging.getLogger(__name__)


def _dir_exists(raw: str) -> bool:
    """换账号 / 目录搬走 / 无权限都按「已失效」报给前端，不再冒泡成服务错误。"""
    try:
        return Path(raw).is_dir()
    except (OSError, ValueError, RuntimeError):
        return False


def _pinned_track(row: dict) -> dict:
    """快照曲目 → 播放器 / 管理页共用的行：id 与 online_id 同值，带 online 走在线流。"""
    oid = row.get("online_id") or ""
    return {"id": oid, "online_id": oid, "title": row.get("title") or "",
            "artist": row.get("artist") or "", "album": row.get("album") or "",
            "duration": row.get("duration") or 0, "fee": row.get("fee") or 0,
            "online": True}


class MusicService:
    # 装配时注入：在线 id → 上游直链。None 时只有本地曲目，/music/<id> 不识别在线 id。
    online_resolver = None

    def __init__(self, store, read_config, reveal=None):
        self.store = store
        self._read_config = read_config          # () -> dict，注入而非反向依赖
        self.reveal = reveal                     # platform.reveal(path) -> bool
        # 碰文件与扫描各成一体：本类只留曲库 / 歌单 / 收藏的业务编排。
        # reveal 走一层转发：测试与装配层会在构造后替换 self.reveal，绑死实例就换不动了。
        self._files = MusicFiles(store, self._reveal_hook)
        self._scanner = MusicScanRunner(store)

    def _reveal_hook(self, path) -> bool:
        return bool(self.reveal(path)) if self.reveal else False

    # ---------------- 目录 ----------------
    def dirs(self) -> dict:
        data = self.store.read()
        out = []
        for d in data["dirs"]:
            out.append({"path": d, "exists": _dir_exists(d)})
        return {"dirs": out}

    def add_dir(self, params: dict) -> dict:
        raw = str(params.get("path") or "").strip()
        if not raw:
            raise invalid_arg("请填写音乐目录路径")
        try:
            path = Path(raw).expanduser()
        except (OSError, ValueError, RuntimeError) as exc:
            raise invalid_arg("目录路径无法识别，请换成完整路径") from exc
        normalized = str(path)
        with self.store.transaction() as data:
            if normalized not in data["dirs"]:
                data["dirs"].append(normalized)
            dirs = list(data["dirs"])
        return {"dirs": dirs, "added": normalized,
                "exists": _dir_exists(normalized)}

    def remove_dir(self, params: dict) -> dict:
        raw = str(params.get("path") or "")
        with self.store.transaction() as data:
            data["dirs"] = [d for d in data["dirs"] if d != raw]
            # 该目录下的曲目一并从曲库摘掉；歌单里的引用留着，重扫回来能复活。
            data["tracks"] = [t for t in data["tracks"] if t.get("dir") != raw]
            dirs, count = list(data["dirs"]), len(data["tracks"])
        return {"dirs": dirs, "tracks": count}

    # ---------------- 设置 ----------------
    def settings(self) -> dict:
        return {"settings": music_settings.read(self.store)}

    def save_settings(self, params: dict) -> dict:
        return music_settings.save(self.store, params)

    def pick_initial(self, preferred: str = "") -> str:
        return music_settings.pick_initial(self.store, preferred)

    def history(self) -> dict:
        return {"history": music_history.read(self.store)}

    def save_history(self, params: dict) -> dict:
        return music_history.save(self.store, params.get("history"))

    # ---------------- 曲库 ----------------

    # ---------------- 曲库 ----------------
    def rescan(self, params: dict | None = None) -> dict:
        """重扫：增量复用未变的行，进度可轮询，且不占 Api 的整库锁（见 runner）。"""
        return self._scanner.rescan()

    def scan_status(self) -> dict:
        """扫描进度快照，前端轮询它画进度条。"""
        return self._scanner.status()

    def tracks(self, params: dict | None = None) -> dict:
        params = params or {}
        data = self.store.read()
        rows = sort_tracks(data["tracks"])
        q = str(params.get("q") or "").strip().lower()
        if q:
            rows = [t for t in rows if q in (t.get("title", "") + " "
                    + t.get("artist", "") + " " + t.get("album", "")).lower()]
        limit = _limit(params)
        offset = _offset(params)
        fav = set(self._favorite_tracks(data["playlists"]))
        page = rows[offset:offset + limit]
        out = [{**t, "favorite": t["id"] in fav} for t in page]
        return {"tracks": out, "total": len(rows), "returned": len(out),
                "offset": offset}

    @staticmethod
    def _favorite_tracks(playlists: list) -> list:
        for p in playlists:
            if p.get("id") == FAVORITE_ID:
                return p.get("tracks") or []
        return []

    # ---------------- 文件夹 ----------------
    def music_folders(self, params: dict | None = None) -> dict:
        """曲库里可批量导入的文件夹（扫描根 + 各级子目录，带曲目数）。"""
        return {"folders": folder_options(self.store.read()["tracks"])}

    # ---------------- 曲目文件（改名 / 删除 / 定位） ----------------
    def track_rename(self, params: dict) -> dict:
        """改文件名并同步索引与歌单引用（实现见 services/music_files）。"""
        return self._files.rename(params)

    def track_delete(self, params: dict) -> dict:
        """删磁盘文件并摘掉曲库与歌单引用（实现见 services/music_files）。"""
        return self._files.delete(params)

    def track_reveal(self, params: dict) -> dict:
        """在文件管理器里选中曲目（实现见 services/music_files）。"""
        return self._files.show(params)

    # ---------------- 歌单 ----------------
    def playlists(self, params: dict | None = None) -> dict:
        data = self.store.read()
        rows = [{**p, "fav": p["id"] == FAVORITE_ID} for p in data["playlists"]]
        pinned = [pinned_summary(p) for p in data.get("online_playlists") or []]
        return {"playlists": rows, "online_playlists": pinned, "tracks": len(data["tracks"])}

    def _save_playlists(self, playlists: list) -> dict:
        with self.store.transaction() as data:
            data["playlists"] = playlists
            saved = data["playlists"]
        return {"playlists": saved}

    @staticmethod
    def _playlist(data: dict, ident: str) -> dict:
        """按 id 取歌单，不存在就报错——写接口不能对不存在的歌单静默成功。"""
        for item in data["playlists"]:
            if item["id"] == ident:
                return item
        raise AppError(NOT_FOUND, f"歌单不存在：{ident}")

    def playlist_create(self, params: dict) -> dict:
        name = str(params.get("name") or "").strip()[:MAX_NAME]
        if not name:
            raise invalid_arg("请填写歌单名称")
        item = clean_playlist({"id": uuid.uuid4().hex[:12],
                               "name": name, "tracks": []})
        with self.store.transaction() as data:
            data["playlists"].append(item)
            saved = data["playlists"]
        return {"playlist": item, "playlists": saved}

    def playlist_rename(self, params: dict) -> dict:
        ident = str(params.get("id") or "")
        name = str(params.get("name") or "").strip()[:MAX_NAME]
        if not name:
            raise invalid_arg("请填写歌单名称")
        if ident == FAVORITE_ID:
            raise invalid_arg("收藏歌单是内置默认歌单，不能改名")
        with self.store.transaction() as data:
            self._playlist(data, ident)["name"] = name
            saved = data["playlists"]
        return {"playlists": saved}

    def playlist_delete(self, params: dict) -> dict:
        ident = str(params.get("id") or "")
        if ident == FAVORITE_ID:
            raise invalid_arg("收藏歌单是内置默认歌单，不能删除")
        with self.store.transaction() as data:
            if not any(p["id"] == ident for p in data["playlists"]):
                raise AppError(NOT_FOUND, f"歌单不存在：{ident}")
            data["playlists"] = [p for p in data["playlists"] if p["id"] != ident]
            saved = data["playlists"]
        return {"playlists": saved}

    def playlist_add(self, params: dict) -> dict:
        ident, tid = str(params.get("id") or ""), str(params.get("track_id") or "")
        with self.store.transaction() as data:
            known = {t["id"] for t in data["tracks"]}
            if tid not in known:
                raise AppError(NOT_FOUND, f"曲目不存在：{tid}")
            target = self._playlist(data, ident)
            added = tid not in target["tracks"]
            if added:
                target["tracks"].append(tid)
            saved = data["playlists"]
        return {"playlists": saved, "added": added}

    def playlist_import_folder(self, params: dict) -> dict:
        """按文件夹批量加曲目：dir 是扫描根，prefix 是相对子目录（空=整棵）。

        只认曲库里真实存在的曲目 id，已在该歌单的跳过，不重复写。
        """
        ident = str(params.get("id") or "")
        directory = str(params.get("dir") or "")
        prefix = str(params.get("prefix") or "")
        with self.store.transaction() as data:
            ids = folder_track_ids(data["tracks"], directory, prefix)
            if not ids:
                raise invalid_arg("该文件夹下没有可导入的曲目，请先重新扫描")
            target = self._playlist(data, ident)
            existing = set(target["tracks"])
            before = len(existing)
            for tid in ids:
                if tid not in existing:
                    existing.add(tid)
                    target["tracks"].append(tid)
            result = dict(target)
            result["tracks"] = list(target["tracks"])
            added = len(target["tracks"]) - before
        return {"playlist": result, "added": added, "matched": len(ids)}

    def playlist_remove(self, params: dict) -> dict:
        ident, tid = str(params.get("id") or ""), str(params.get("track_id") or "")
        with self.store.transaction() as data:
            target = self._playlist(data, ident)
            target["tracks"] = [t for t in target["tracks"] if t != tid]
            saved = data["playlists"]
        return {"playlists": saved}

    def playlist_reorder(self, params: dict) -> dict:
        ident = str(params.get("id") or "")
        order = params.get("track_ids")
        if not isinstance(order, list):
            raise invalid_arg("track_ids 必须是列表")
        with self.store.transaction() as data:
            target = self._playlist(data, ident)
            wanted = [str(t) for t in order]
            # 只按给定顺序重排已有条目，不凭空加入新 id
            present = set(target["tracks"])
            target["tracks"] = [t for t in wanted if t in present] + [
                t for t in target["tracks"] if t not in wanted]
            saved = data["playlists"]
        return {"playlists": saved}

    def playlist_detail(self, params: dict) -> dict:
        ident = str(params.get("id") or "")
        data = self.store.read()
        # 固定在线歌单：走本地快照出曲目（online 标记让播放器按在线流播放），离线也能恢复默认来源。
        if pinned_id_of(ident) is not None:
            return _pinned_detail(data, ident)
        by_id = {t["id"]: t for t in data["tracks"]}
        online = data.get("online_tracks") or {}
        fav = set(self._favorite_tracks(data["playlists"]))
        for p in data["playlists"]:
            if p["id"] == ident:
                return {"playlist": {**p, "fav": p["id"] == FAVORITE_ID},
                        "tracks": _playlist_tracks(p, by_id, online, fav)}
        raise AppError(NOT_FOUND, f"歌单不存在：{ident}")

    # ---------------- 收藏（写内置收藏歌单） ----------------
    def favorites(self, params: dict | None = None) -> dict:
        """收藏曲目 id 全量列表（音乐卡 musicFav.setApi 的 load 契约）。"""
        return {"ids": self._favorite_tracks(self.store.read()["playlists"])}

    def favorite_set(self, params: dict) -> dict:
        """收藏 / 取消收藏：往内置收藏歌单加、摘曲目 id（本地曲目与在线曲目都收）。

        在线试听 id（online_wy_<数字>）不在本地曲库里：收藏时把 params.track 给的
        元数据（标题 / 歌手 / 专辑 / 时长 / fee）存进 online_tracks，收藏歌单详情
        靠它把在线收藏画成一行；取消收藏时一并清掉。契约与音乐卡一致：{id, liked}。
        """
        ident = str(params.get("id") or "")
        liked = bool(params.get("liked"))
        with self.store.transaction() as data:
            local, meta = _favorite_id_meta(data, ident, params.get("track"))
            if not local and meta is None:
                raise AppError(NOT_FOUND, f"曲目不存在：{ident}")
            fav = _ensure_favorite(data)
            if liked:
                _set_online_meta(data, ident, meta)
                if ident not in fav["tracks"]:
                    fav["tracks"].append(ident)
            else:
                fav["tracks"] = [t for t in fav["tracks"] if t != ident]
                if not local:
                    data.setdefault("online_tracks", {}).pop(ident, None)
        return {"id": ident, "liked": liked}

    # ---------------- 播放定位 ----------------
    def stream_path(self, ident: str) -> Path | None:
        """按曲目 id 找绝对路径，并校验仍落在登记的目录内。越界返回 None。"""
        return self._files.stream_path(ident)


def _pinned_detail(data: dict, ident: str) -> dict:
    """固定在线歌单详情：走本地快照出曲目（online 标记让播放器按在线流播放）。"""
    for item in data.get("online_playlists") or []:
        if item["id"] == ident:
            tracks = [_pinned_track(row) for row in item["tracks"]]
            meta = pinned_summary(item)
            meta["online"] = True
            return {"playlist": meta, "tracks": tracks, "online": True}
    raise AppError(NOT_FOUND, f"歌单不存在：{ident}")


def _favorite_id_meta(data: dict, ident: str, raw) -> tuple[bool, dict | None]:
    """收藏入参身份：(是否本地曲目, 在线元数据)。本地曲目 / 合法在线 id 都收，其余 (False, None)。"""
    if any(t["id"] == ident for t in data["tracks"]):
        return True, None
    payload = dict(raw) if isinstance(raw, dict) else {}
    payload["id"] = ident
    return False, clean_online_meta(payload)


def _ensure_favorite(data: dict) -> dict:
    fav = next((p for p in data["playlists"] if p["id"] == FAVORITE_ID), None)
    if fav is None:                                  # 老库缺收藏歌单：补一条并置顶
        fav = favorite_playlist()
        data["playlists"].insert(0, fav)
    return fav


def _set_online_meta(data: dict, ident: str, meta: dict | None) -> None:
    """在线收藏元数据：已有完整标题时不拿空壳覆盖（重收藏只传了 id 的兜底）。"""
    online = data.setdefault("online_tracks", {})
    if meta is not None and (meta["title"] or ident not in online):
        online[ident] = meta


def _playlist_tracks(playlist: dict, by_id: dict, online: dict, fav: set) -> list[dict]:
    """歌单详情曲目：本地曲目出完整行；收藏歌单里的在线 id 用 online_tracks 补成在线行。"""
    rows = []
    for tid in playlist.get("tracks") or []:
        if tid in by_id:
            rows.append({**by_id[tid], "favorite": tid in fav})
        elif tid in online:
            rows.append(_online_favorite_row(online[tid]))
    return rows


def _online_favorite_row(meta: dict) -> dict:
    """收藏歌单里的在线曲目行：id 是在线 id，online=True 让播放器走在线流。"""
    return {"id": meta.get("id") or "", "online": True,
            "title": meta.get("title") or "未知曲目",
            "artist": meta.get("artist") or "", "album": meta.get("album") or "",
            "duration": meta.get("duration") or 0, "fee": meta.get("fee") or 0,
            "favorite": True}


def _limit(params: dict) -> int:
    """分页条数：没传 / 空串 / 非数字用默认 1000；0 与负数归一为 1。

    这里不能用 `params.get("limit") or 1000`——0 是假值，会被悄悄放大成 1000，
    与「负数夹到 1」的口径自相矛盾。
    """
    raw = params.get("limit")
    if raw is None or raw == "":
        return 1000
    try:
        return max(1, min(int(raw), 20000))
    except (TypeError, ValueError):
        return 1000


def _offset(params: dict) -> int:
    try:
        return max(0, int(params.get("offset") or 0))
    except (TypeError, ValueError):
        return 0

