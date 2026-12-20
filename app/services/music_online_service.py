"""在线音源用例：搜索、把一首在线歌下载进本地曲库。

R3：不 import 其它 service。对本地曲库的依赖只有注入的两个口——
MusicStore（读扫描目录）和 rescan 回调（下完让曲库重新收一遍）。
在线曲目本身不入库：试听走 `/media/online/<id>` 的临时分流，只有下载成功的
文件才变成正式曲目，歌单 / 排序全部复用本地那套逻辑；收藏歌单例外——允许
直接收在线 id（元数据快照存 music.json 的 online_tracks，由 MusicService 维护）。
入库按「目标文件夹已有同名文件」去重：第二次下载不重复落盘，返回 duplicate=True。
"""

from __future__ import annotations

import logging
import time
from pathlib import Path

from app.core.music_online import (MAX_PINNED_PLAYLISTS, MAX_PLAYLIST_NAME,
                                   clean_pinned_playlist, clean_playlist_meta,
                                   clean_playlists, clean_search_songs,
                                   clean_snapshot_tracks, is_playlist_id,
                                   parse_online_id, pinned_ident, pinned_id_of,
                                   pinned_summary, platform_name, safe_stem)
from app.core.music_rules import stable_id
from app.data import music_fetch
from app.data.music_online_cache import PlaylistCache
from app.data.music_online_loader import PlaylistLoader
from app.data.music_scan import row_for
from app.errors import (NOT_FOUND, ONLINE_FAILED, ONLINE_UNAVAILABLE,
                        AppError, invalid_arg)

logger = logging.getLogger(__name__)

SUPPORTED = "wy"


class MusicOnlineService:
    def __init__(self, store, rescan, fetch=None):
        self.store = store
        self._rescan = rescan
        self._fetch = fetch or music_fetch
        cache = PlaylistCache(Path(store.path).parent / "music_online_cache.json")
        self._loader = PlaylistLoader(cache, self._load_playlist)

    # ---------------- 播放分流 ----------------
    def stream_url(self, ident: str) -> str | None:
        """在线 id → 上游直链；不是在线 id 返回 None，交回本地曲库按路径取。

        挂到 MusicService.online_resolver 上供 platform/http_music 调用，
        platform 因此不需要 import 本模块，也不接触 platform→core 的反向依赖。
        """
        parsed = parse_online_id(ident)
        if parsed is None or parsed[0] != SUPPORTED:
            return None
        return music_fetch.netease_stream_url(parsed[1])

    # ---------------- 搜索 ----------------
    def search(self, params: dict) -> dict:
        q = str(params.get("q") or "").strip()[:64]
        if not q:
            raise invalid_arg("请输入搜索关键词")
        limit = _limit(params, self._settings()["search_limit"])
        try:
            rows = self._fetch.search_netease(q, limit)
        except Exception as exc:                       # noqa: BLE001 - 上游异常统一给用户话术
            logger.warning("在线搜索失败 %s：%s", q, exc)
            raise AppError(ONLINE_FAILED, "在线搜索失败，检查网络后重试") from exc
        tracks = clean_search_songs(rows)
        return {"tracks": tracks, "total": len(tracks), "provider": SUPPORTED,
                "provider_name": platform_name(SUPPORTED)}

    # ---------------- 歌单 ----------------
    def search_playlists(self, params: dict) -> dict:
        """搜歌单：只负责「找到并列出」，曲目等用户点开再拉，别为一张列表打十几次请求。"""
        q = str(params.get("q") or "").strip()[:64]
        if not q:
            raise invalid_arg("请输入搜索关键词")
        limit = _limit(params, 12, cap=30)
        try:
            rows = self._fetch.search_netease_playlists(q, limit)
        except Exception as exc:                       # noqa: BLE001 - 上游异常统一给用户话术
            logger.warning("在线歌单搜索失败 %s：%s", q, exc)
            raise AppError(ONLINE_FAILED, "歌单搜索失败，检查网络后重试") from exc
        playlists = clean_playlists(rows)
        return {"playlists": playlists, "total": len(playlists),
                "provider": SUPPORTED, "provider_name": platform_name(SUPPORTED)}

    def playlist_detail(self, params: dict) -> dict:
        """歌单 → 曲目。曲目仍是临时在线 id，可整单试听；入库仍按单首走。

        附带 pinned / pinned_name：前端据此决定点开已固定歌单时按「默认来源」播。
        """
        pid = str(params.get("playlist_id") or "").strip()
        if not is_playlist_id(pid):
            raise invalid_arg("歌单 id 不合法")
        force = params.get("refresh") is True
        meta, tracks, cached, stale = self._loader.get(pid, force=force)
        pinned = self._pinned_entry(self.store.read(), pinned_ident(pid))
        return {"playlist": meta, "tracks": tracks, "total": len(tracks),
                "provider": SUPPORTED, "provider_name": platform_name(SUPPORTED),
                "pinned": bool(pinned),
                "pinned_name": pinned["name"] if pinned else "",
                "cached": cached, "stale": stale}

    def _load_playlist(self, pid: str) -> tuple[dict, list[dict]]:
        """拉上游歌单：返回（歌单信息, 带封面的搜索行）；失败统一给用户话术。"""
        try:
            raw = self._fetch.netease_playlist(pid)
        except Exception as exc:                       # noqa: BLE001 - 同上
            logger.warning("在线歌单读取失败 %s：%s", pid, exc)
            raise AppError(ONLINE_FAILED, "歌单读取失败，检查网络后重试") from exc
        meta = clean_playlist_meta(raw)
        meta["playlist_id"] = pid
        rows = clean_search_songs(raw.get("tracks") if isinstance(raw, dict) else [])
        return meta, rows

    # ---------------- 固定在线歌单（星标 + 本地快照） ----------------
    @staticmethod
    def _pinned_entry(data: dict, ident: str) -> dict | None:
        return next((p for p in data.get("online_playlists") or []
                     if p["id"] == ident), None)

    @staticmethod
    def _pinned_ident(params: dict) -> str:
        ident = str(params.get("id") or "").strip()
        if not ident:
            pid = str(params.get("playlist_id") or "").strip()
            if not is_playlist_id(pid):
                raise invalid_arg("在线歌单 id 不合法")
            ident = pinned_ident(pid)
        if pinned_id_of(ident) is None:
            raise invalid_arg("在线歌单 id 不合法")
        return ident

    def _snapshot(self, pid: str, force: bool = False) -> tuple[dict, list[dict]]:
        if force:
            meta, rows = self._loader.fetch(pid)
        else:
            meta, rows, _cached, _stale = self._loader.get(pid)
        return meta, clean_snapshot_tracks(rows)

    def pin_playlist(self, params: dict) -> dict:
        """固定在线歌单：拉一次歌单把曲目存成快照；已固定则幂等返回旧快照。"""
        pid = str(params.get("playlist_id") or "").strip()
        if not is_playlist_id(pid):
            raise invalid_arg("歌单 id 不合法")
        ident = pinned_ident(pid)
        existing = self._pinned_entry(self.store.read(), ident)
        if existing is not None:
            return {"playlist": pinned_summary(existing), "added": False,
                    "online_playlists": self._pinned_rows(self.store.read())}
        if len(self.store.read().get("online_playlists") or []) >= MAX_PINNED_PLAYLISTS:
            raise invalid_arg("固定在线歌单已达上限，先移除几个再固定")
        meta, tracks = self._snapshot(pid)
        name = meta["name"] or "未命名歌单"
        item = clean_pinned_playlist({
            "id": ident, "playlist_id": pid, "platform": SUPPORTED,
            "name": name, "origin_name": name, "renamed": False,
            "cover": meta["cover"], "creator": meta["creator"],
            "track_count": meta["track_count"], "tracks": tracks,
            "fetched_at": int(time.time() * 1000),
        })
        if item is None:
            raise AppError(ONLINE_FAILED, "歌单数据不完整，固定失败")
        with self.store.transaction() as data:
            saved = self._pinned_entry(data, ident)
            if saved is None:
                # 拉上游期间可能有另一个固定请求先落盘，锁内再判一次上限，防并发超额。
                if len(data.get("online_playlists") or []) >= MAX_PINNED_PLAYLISTS:
                    raise invalid_arg("固定在线歌单已达上限，先移除几个再固定")
                data.setdefault("online_playlists", []).append(item)
                saved = data["online_playlists"][-1]
                added = True
            else:
                added = False
            rows = self._pinned_rows(data)
        return {"playlist": pinned_summary(saved), "added": added, "online_playlists": rows}

    def unpin_playlist(self, params: dict) -> dict:
        ident = self._pinned_ident(params)
        with self.store.transaction() as data:
            if self._pinned_entry(data, ident) is None:
                raise AppError(NOT_FOUND, f"在线歌单不存在：{ident}")
            data["online_playlists"] = [p for p in data.get("online_playlists") or []
                                        if p["id"] != ident]
            rows = self._pinned_rows(data)
        return {"online_playlists": rows}

    def rename_playlist(self, params: dict) -> dict:
        """改名：只改显示名并记 renamed，之后刷新快照不会把自定义名冲掉。"""
        ident = self._pinned_ident(params)
        name = " ".join(str(params.get("name") or "").split())[:MAX_PLAYLIST_NAME]
        if not name:
            raise invalid_arg("请填写歌单名称")
        with self.store.transaction() as data:
            target = self._pinned_entry(data, ident)
            if target is None:
                raise AppError(NOT_FOUND, f"在线歌单不存在：{ident}")
            target["name"] = name
            target["renamed"] = True
            rows = self._pinned_rows(data)
            playlist = pinned_summary(target)
        return {"playlist": playlist, "online_playlists": rows}

    def refresh_playlist(self, params: dict) -> dict:
        """刷新快照：拉上游最新曲目写回；失败不改旧快照，离线仍能播旧列表。"""
        ident = self._pinned_ident(params)
        before = self._pinned_entry(self.store.read(), ident)
        if before is None:
            raise AppError(NOT_FOUND, f"在线歌单不存在：{ident}")
        meta, tracks = self._snapshot(before["playlist_id"], force=True)
        # 上游偶发只回歌单壳 / 曲目接口失败会清洗成空列表；本地原本有曲目时不让空结果把快照清掉。
        if before.get("tracks") and not tracks:
            raise AppError(ONLINE_FAILED, "上游没有返回曲目，已保留本地快照")
        with self.store.transaction() as data:
            target = self._pinned_entry(data, ident)
            if target is None:
                raise AppError(NOT_FOUND, f"在线歌单不存在：{ident}")
            target["origin_name"] = meta["name"] or target.get("origin_name") or target["name"]
            if not target.get("renamed"):
                target["name"] = target["origin_name"]
            if meta["cover"]:
                target["cover"] = meta["cover"]
            if meta["creator"]:
                target["creator"] = meta["creator"]
            target["track_count"] = meta["track_count"]
            target["tracks"] = tracks
            target["fetched_at"] = int(time.time() * 1000)
            rows = self._pinned_rows(data)
            playlist = pinned_summary(target)
            out_rows = [dict(row) for row in target["tracks"]]
        return {"playlist": playlist, "tracks": out_rows, "total": len(out_rows),
                "online_playlists": rows, "provider": SUPPORTED,
                "provider_name": platform_name(SUPPORTED)}

    @staticmethod
    def _pinned_rows(data: dict) -> list[dict]:
        return [pinned_summary(p) for p in data.get("online_playlists") or []]

    # ---------------- 入库 ----------------
    def import_track(self, params: dict) -> dict:
        ident = str(params.get("online_id") or "")
        parsed = parse_online_id(ident)
        if parsed is None:
            raise invalid_arg("在线曲目 id 不合法")
        platform, songid = parsed
        if platform != SUPPORTED:
            raise invalid_arg(f"暂不支持从{platform_name(platform)}入库")

        root = self._target_dir()
        settings = self._settings()
        stem = safe_stem(str(params.get("artist") or ""), str(params.get("title") or ""),
                         settings["name_format"])
        target = root / f"{stem}.mp3"
        if target.exists():
            return self._existing(root, target, ident, params)
        try:
            size = self._fetch.stream_audio(songid, target)
        except Exception as exc:                       # noqa: BLE001 - 同上
            logger.warning("在线入库失败 %s：%s", ident, exc)
            raise _import_error(exc) from exc

        track = self._index(root, target)
        if track is None:
            raise AppError(ONLINE_FAILED, "文件已下载但曲库没收录，去「目录」重新扫描")
        track = self._backfill(track, params)
        return {"track": track, "path": str(target), "size": size, "duplicate": False}

    def _existing(self, root: Path, target: Path, ident: str, params: dict) -> dict:
        """去重：目标文件夹已有同名曲目就不再下载，把已有那首找回来并标 duplicate。"""
        track = _find_track(self.store, root, target) or self._index(root, target)
        if track is None:
            raise AppError(ONLINE_FAILED, "目标文件夹已有同名文件，但曲库没收录，去「目录」重新扫描")
        track = self._backfill(track, params)
        try:
            size = int(target.stat().st_size)
        except OSError:
            size = 0
        logger.info("在线入库去重 %s：目标已有 %s", ident, target.name)
        return {"track": track, "path": str(target), "size": size, "duplicate": True}

    def _index(self, root: Path, target: Path) -> dict | None:
        """把刚下好的这一首直接写进索引（代替整库重扫）。

        目录没登记时退回 rescan：否则会写进一条 dir 不在 dirs 里的行，播不了。
        """
        data = self.store.read()
        if str(root) not in data["dirs"]:
            self._rescan()
            return _find_track(self.store, root, target)
        row = row_for(target, root)
        if row is None:
            return None
        with self.store.transaction() as fresh:
            fresh["tracks"] = [t for t in fresh["tracks"] if t["id"] != row["id"]]
            fresh["tracks"].append(row)
        return next((t for t in self.store.read()["tracks"] if t["id"] == row["id"]), None)

    def _backfill(self, track: dict, params: dict) -> dict:
        """空标签回填：在线 mp3 大多没写 ID3，tinytag 只能拿文件名当标题、歌手留空，
        曲库里就成了「某某 - 某某」一整串、艺人列空。用搜索结果补一次。"""
        if str(track.get("artist") or "").strip():
            return track
        title = str(params.get("title") or "").strip()[:80]
        artist = str(params.get("artist") or "").strip()[:80]
        if not title and not artist:
            return track
        tagged = self._write_tags(track, title, artist)
        return tagged if tagged is not None else track

    def _write_tags(self, track: dict, title: str, artist: str) -> dict | None:
        """在曲库里找到同一行补字段并写回；找不到返回 None。"""
        stem = Path(str(track.get("rel") or "")).stem
        with self.store.transaction() as data:
            row = next((r for r in data["tracks"] if r.get("id") == track.get("id")), None)
            if row is None:
                return None
            if title and (not str(row.get("title") or "").strip() or row.get("title") == stem):
                row["title"] = title
            if artist:
                row["artist"] = artist
            return dict(row, title=row.get("title"), artist=row.get("artist"))

    def _target_dir(self) -> Path:
        """设置里指定的下载位置优先；没设 / 目录没了就回退到第一个仍存在的扫描目录。

        设置值失效不报错而是静默回退：用户把 U 盘里的歌库拔了，不该连入库都点不动。
        """
        data = self.store.read()
        saved = str(data["settings"].get("download_dir") or "")
        if saved:
            try:
                if Path(saved).is_dir():
                    return Path(saved)
            except (OSError, ValueError):
                pass
        for raw in data["dirs"]:
            try:
                path = Path(raw)
                if path.is_dir():
                    return path
            except (OSError, ValueError):
                continue
        raise invalid_arg("还没有可用的音乐目录：先到「目录」添加一个本地文件夹，"
                          "或在「在线 → 设置」里指定下载位置")

    def _settings(self) -> dict:
        return self.store.read()["settings"]


def attach(music):
    """给曲库服务挂上在线分流，返回在线源；曲库缺席时返回 None。

    装配只在这里发生一次：bootstrap 不需要知道在线源的构造细节，
    也不需要先建 online 再回头挂 resolver。
    """
    if music is None:
        return None
    online = MusicOnlineService(music.store, music.rescan)
    music.online_resolver = online.stream_url
    return online


def _import_error(exc: Exception) -> AppError:
    """上游异常 → 用户能看懂的错误。三种情况分开说，别一律「检查网络」。"""
    text = str(exc)
    if "不是音频" in text or "版权" in text:
        return AppError(ONLINE_UNAVAILABLE, "这首歌版权受限，上游没给音频，换一首试试")
    if "超时" in text or "timed out" in text.lower():
        return AppError(ONLINE_FAILED, "下载超时，上游可能限速，稍等一会儿再点一次")
    return AppError(ONLINE_FAILED, "下载失败，检查网络后重试")


def _find_track(store, root: Path, target: Path) -> dict | None:
    try:
        rel = target.relative_to(root).as_posix()
    except ValueError:
        return None
    ident = stable_id(rel)
    return next((t for t in store.read()["tracks"] if t["id"] == ident), None)


def _limit(params: dict, fallback: int = 20, cap: int = 50) -> int:
    try:
        return max(1, min(int(params.get("limit") or fallback), cap))
    except (TypeError, ValueError):
        return fallback
