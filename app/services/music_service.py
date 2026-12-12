"""音乐模块用例：扫描目录、曲库、歌单、播放定位。

R3：本服务不 import 任何其它 service。读配置走注入的 read_config，
不反向依赖 SettingsService。所有会写盘的动作都经 MusicStore，形状清洗在 core。
"""

from __future__ import annotations

import logging
import uuid
from pathlib import Path

from app.core.music_rules import (FAVORITE_ID, MAX_NAME, clean_playlist,
                                  clean_track, favorite_playlist,
                                  folder_options, folder_track_ids,
                                  remap_refs, rename_rel, sort_tracks,
                                  stable_id)
from app.data import music_history, music_settings
from app.data.music_scan import scan_dirs
from app.errors import AppError, NOT_FOUND, invalid_arg

logger = logging.getLogger(__name__)


def _dir_exists(raw: str) -> bool:
    """换账号 / 目录搬走 / 无权限都按「已失效」报给前端，不再冒泡成服务错误。"""
    try:
        return Path(raw).is_dir()
    except (OSError, ValueError, RuntimeError):
        return False


class MusicService:
    # 装配时注入：在线 id → 上游直链。None 时只有本地曲目，/music/<id> 不识别在线 id。
    online_resolver = None

    def __init__(self, store, read_config, reveal=None):
        self.store = store
        self._read_config = read_config          # () -> dict，注入而非反向依赖
        self.reveal = reveal                     # platform.reveal(path) -> bool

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
        data = self.store.read()
        normalized = str(path)
        if normalized not in data["dirs"]:
            data["dirs"].append(normalized)
            self.store.write(data)
        return {"dirs": data["dirs"], "added": normalized,
                "exists": _dir_exists(normalized)}

    def remove_dir(self, params: dict) -> dict:
        raw = str(params.get("path") or "")
        data = self.store.read()
        data["dirs"] = [d for d in data["dirs"] if d != raw]
        # 该目录下的曲目一并从曲库摘掉；歌单里的引用留着，重扫回来能复活。
        data["tracks"] = [t for t in data["tracks"] if t.get("dir") != raw]
        self.store.write(data)
        return {"dirs": data["dirs"], "tracks": len(data["tracks"])}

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
    def rescan(self, params: dict | None = None) -> dict:
        data = self.store.read()
        rows, skipped = scan_dirs(data["dirs"])
        clean = [item for item in (clean_track(row) for row in rows)
                 if item is not None]
        data["tracks"] = clean
        self.store.write(data)
        return {"tracks": len(clean), "skipped_dirs": skipped,
                "dirs": len(data["dirs"])}

    def tracks(self, params: dict | None = None) -> dict:
        params = params or {}
        data = self.store.read()
        rows = sort_tracks(data["tracks"])
        q = str(params.get("q") or "").strip().lower()
        if q:
            rows = [t for t in rows if q in (t.get("title", "") + " "
                    + t.get("artist", "") + " " + t.get("album", "")).lower()]
        limit = _limit(params)
        fav = set(self._favorite_tracks(data["playlists"]))
        out = [{**t, "favorite": t["id"] in fav} for t in rows[:limit]]
        return {"tracks": out, "total": len(rows), "returned": len(out)}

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

    # ---------------- 曲目改名（同步改磁盘文件） ----------------
    def track_rename(self, params: dict) -> dict:
        """改曲目文件名：磁盘 rename + 曲库 rel/id/title + 歌单引用一起改。

        id 由 rel 派生，故改名必换 id；歌单里的旧引用必须同步重映射，否则断链。
        顺序：先验所有前置条件 → 磁盘改名 → 写索引；写盘失败把文件改回。
        """
        ident = str(params.get("id") or "")
        new_name = str(params.get("name") or "")
        data = self.store.read()
        track = next((t for t in data["tracks"] if t["id"] == ident), None)
        if track is None:
            raise AppError(NOT_FOUND, f"曲目不存在：{ident}")
        rel = rename_rel(track["rel"], new_name)
        if rel is None:
            raise invalid_arg("文件名不合法（不能含 \\ / : * ? \" < > |）")
        source = self._safe_path(data, track)
        if source is None:
            raise AppError(NOT_FOUND, "曲目文件不在登记的目录内")
        target = source.with_name(rel.rsplit("/", 1)[-1])
        if target.exists():
            raise invalid_arg("同名文件已存在，换个名字")
        try:
            source.rename(target)
        except OSError as exc:
            raise AppError(500, f"文件改名失败：{exc}") from exc
        new_id = stable_id(rel)
        track.update({"id": new_id, "rel": rel, "title": new_name.strip()[:MAX_NAME]})
        data["playlists"] = remap_refs(data["playlists"], ident, new_id)
        try:
            self.store.write(data)
        except Exception:
            target.rename(source)                    # 索引写失败，文件回滚
            raise
        return {"track": track, "id": new_id,
                "playlists": data["playlists"]}

    # ---------------- 曲目删除（同步删磁盘文件） ----------------
    def track_delete(self, params: dict) -> dict:
        """删曲目：删磁盘文件 + 摘曲库 + 摘所有歌单引用。

        文件必须仍落在登记的目录内才删（越界一律不碰）；文件已不在（用户手动删过
        或目录已取消登记）不算失败，索引照样清理，返回 file_removed=False。
        文件删除失败直接抛错且不写索引，避免「索引没了、文件还在」的假成功，
        下次重扫会把文件重新收回来。
        """
        ident = str(params.get("id") or "")
        data = self.store.read()
        track = next((t for t in data["tracks"] if t["id"] == ident), None)
        if track is None:
            raise AppError(NOT_FOUND, f"曲目不存在：{ident}")
        source = self._safe_path(data, track)
        removed = False
        if source is not None:
            try:
                source.unlink()
            except OSError as exc:
                raise AppError(500, f"文件删除失败：{exc}") from exc
            removed = True
        data["tracks"] = [t for t in data["tracks"] if t["id"] != ident]
        data["playlists"] = [
            {**p, "tracks": [x for x in p.get("tracks") or [] if x != ident]}
            for p in data["playlists"]
        ]
        self.store.write(data)
        return {"id": ident, "file_removed": removed,
                "playlists": data["playlists"], "tracks": len(data["tracks"])}

    # ---------------- 曲目定位（在系统文件管理器里选中） ----------------
    def track_reveal(self, params: dict) -> dict:
        """在文件管理器里选中曲目文件：路径照旧过 _safe_path，越界与缺席一律拒绝。"""
        ident = str(params.get("id") or "")
        data = self.store.read()
        track = next((t for t in data["tracks"] if t["id"] == ident), None)
        if track is None:
            raise AppError(NOT_FOUND, f"曲目不存在：{ident}")
        source = self._safe_path(data, track)
        if source is None:
            raise AppError(NOT_FOUND, "文件已不在登记目录里，可能被手动删除或移走了")
        if self.reveal is None or not self.reveal(source):
            raise AppError(NOT_FOUND, "文件管理器没能打开这个位置")
        return {"id": ident, "name": source.name}

    @staticmethod
    def _safe_path(data: dict, track: dict) -> Path | None:
        """按曲目记录拼绝对路径，校验仍落在登记目录内（含符号链接越界）。"""
        root = track.get("dir") or ""
        if root not in data["dirs"]:
            return None
        try:
            base = Path(root).resolve()
            target = (Path(root) / track["rel"]).resolve()
            target.relative_to(base)
        except (ValueError, OSError):
            return None
        return target if target.is_file() else None

    # ---------------- 歌单 ----------------
    def playlists(self, params: dict | None = None) -> dict:
        data = self.store.read()
        rows = [{**p, "fav": p["id"] == FAVORITE_ID} for p in data["playlists"]]
        return {"playlists": rows, "tracks": len(data["tracks"])}

    def _save_playlists(self, playlists: list) -> dict:
        data = self.store.read()
        data["playlists"] = playlists
        self.store.write(data)
        return {"playlists": data["playlists"]}

    def playlist_create(self, params: dict) -> dict:
        name = str(params.get("name") or "").strip()[:MAX_NAME]
        if not name:
            raise invalid_arg("请填写歌单名称")
        data = self.store.read()
        item = clean_playlist({"id": uuid.uuid4().hex[:12],
                               "name": name, "tracks": []})
        data["playlists"].append(item)
        self.store.write(data)
        return {"playlist": item, "playlists": data["playlists"]}

    def playlist_rename(self, params: dict) -> dict:
        ident = str(params.get("id") or "")
        name = str(params.get("name") or "").strip()[:MAX_NAME]
        if not name:
            raise invalid_arg("请填写歌单名称")
        if ident == FAVORITE_ID:
            raise invalid_arg("收藏歌单是内置默认歌单，不能改名")
        data = self.store.read()
        found = False
        for p in data["playlists"]:
            if p["id"] == ident:
                p["name"] = name
                found = True
                break
        if not found:
            raise AppError(NOT_FOUND, f"歌单不存在：{ident}")
        self.store.write(data)
        return {"playlists": data["playlists"]}

    def playlist_delete(self, params: dict) -> dict:
        ident = str(params.get("id") or "")
        if ident == FAVORITE_ID:
            raise invalid_arg("收藏歌单是内置默认歌单，不能删除")
        data = self.store.read()
        data["playlists"] = [p for p in data["playlists"] if p["id"] != ident]
        self.store.write(data)
        return {"playlists": data["playlists"]}

    def playlist_add(self, params: dict) -> dict:
        ident, tid = str(params.get("id") or ""), str(params.get("track_id") or "")
        data = self.store.read()
        known = {t["id"] for t in data["tracks"]}
        if tid not in known:
            raise AppError(NOT_FOUND, f"曲目不存在：{tid}")
        for p in data["playlists"]:
            if p["id"] == ident and tid not in p["tracks"]:
                p["tracks"].append(tid)
                break
        self.store.write(data)
        return {"playlists": data["playlists"]}

    def playlist_import_folder(self, params: dict) -> dict:
        """按文件夹批量加曲目：dir 是扫描根，prefix 是相对子目录（空=整棵）。

        只认曲库里真实存在的曲目 id，已在该歌单的跳过，不重复写。
        """
        ident = str(params.get("id") or "")
        directory = str(params.get("dir") or "")
        prefix = str(params.get("prefix") or "")
        data = self.store.read()
        ids = folder_track_ids(data["tracks"], directory, prefix)
        if not ids:
            raise invalid_arg("该文件夹下没有可导入的曲目，请先重新扫描")
        target = next((p for p in data["playlists"] if p["id"] == ident), None)
        if target is None:
            raise AppError(NOT_FOUND, f"歌单不存在：{ident}")
        existing = set(target["tracks"])
        before = len(existing)
        for tid in ids:
            if tid not in existing:
                existing.add(tid)
                target["tracks"].append(tid)
        self.store.write(data)
        return {"playlist": target, "added": len(target["tracks"]) - before,
                "matched": len(ids)}

    def playlist_remove(self, params: dict) -> dict:
        ident, tid = str(params.get("id") or ""), str(params.get("track_id") or "")
        data = self.store.read()
        for p in data["playlists"]:
            if p["id"] == ident:
                p["tracks"] = [t for t in p["tracks"] if t != tid]
                break
        self.store.write(data)
        return {"playlists": data["playlists"]}

    def playlist_reorder(self, params: dict) -> dict:
        ident = str(params.get("id") or "")
        order = params.get("track_ids")
        if not isinstance(order, list):
            raise invalid_arg("track_ids 必须是列表")
        data = self.store.read()
        for p in data["playlists"]:
            if p["id"] == ident:
                wanted = [str(t) for t in order]
                # 只按给定顺序重排已有条目，不凭空加入新 id
                present = set(p["tracks"])
                p["tracks"] = [t for t in wanted if t in present] + [
                    t for t in p["tracks"] if t not in wanted]
                break
        self.store.write(data)
        return {"playlists": data["playlists"]}

    def playlist_detail(self, params: dict) -> dict:
        ident = str(params.get("id") or "")
        data = self.store.read()
        by_id = {t["id"]: t for t in data["tracks"]}
        fav = set(self._favorite_tracks(data["playlists"]))
        for p in data["playlists"]:
            if p["id"] == ident:
                tracks = [{**by_id[t], "favorite": t in fav}
                          for t in p["tracks"] if t in by_id]
                return {"playlist": {**p, "fav": p["id"] == FAVORITE_ID},
                        "tracks": tracks}
        raise AppError(NOT_FOUND, f"歌单不存在：{ident}")

    # ---------------- 收藏（写内置收藏歌单） ----------------
    def favorites(self, params: dict | None = None) -> dict:
        """收藏曲目 id 全量列表（音乐卡 musicFav.setApi 的 load 契约）。"""
        return {"ids": self._favorite_tracks(self.store.read()["playlists"])}

    def favorite_set(self, params: dict) -> dict:
        """收藏 / 取消收藏：就是往内置收藏歌单里加、摘曲目 id。

        契约与音乐卡一致：入参 {id, liked}，返回 {id, liked}。
        """
        ident = str(params.get("id") or "")
        data = self.store.read()
        if not any(t["id"] == ident for t in data["tracks"]):
            raise AppError(NOT_FOUND, f"曲目不存在：{ident}")
        liked = bool(params.get("liked"))
        fav = next((p for p in data["playlists"]
                    if p["id"] == FAVORITE_ID), favorite_playlist())
        if liked and ident not in fav["tracks"]:
            fav["tracks"].append(ident)
        elif not liked:
            fav["tracks"] = [t for t in fav["tracks"] if t != ident]
        self.store.write(data)
        return {"id": ident, "liked": liked}

    # ---------------- 播放定位 ----------------
    def stream_path(self, ident: str) -> Path | None:
        """按曲目 id 找绝对路径，并校验仍落在登记的目录内。越界返回 None。"""
        data = self.store.read()
        track = next((t for t in data["tracks"] if t["id"] == ident), None)
        if track is None:
            return None
        root = track.get("dir") or ""
        if root not in data["dirs"]:
            return None                          # 目录已取消登记，不再播
        try:
            base = Path(root).resolve()
            target = (Path(root) / track["rel"]).resolve()
            target.relative_to(base)             # 越界（.. / 符号链接）会抛 ValueError
        except (ValueError, OSError):
            return None
        return target if target.is_file() else None


def _limit(params: dict) -> int:
    try:
        return max(1, min(int(params.get("limit") or 1000), 20000))
    except (TypeError, ValueError):
        return 1000
