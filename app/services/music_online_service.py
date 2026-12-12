"""在线音源用例：搜索、把一首在线歌下载进本地曲库。

R3：不 import 其它 service。对本地曲库的依赖只有注入的两个口——
MusicStore（读扫描目录）和 rescan 回调（下完让曲库重新收一遍）。
在线曲目本身不入库：试听走 `/media/online/<id>` 的临时分流，只有下载成功的
文件才变成正式曲目，歌单 / 收藏 / 排序全部复用本地那套逻辑。
"""

from __future__ import annotations

import logging
from pathlib import Path

from app.core.music_online import (clean_search_songs, parse_online_id,
                                   platform_name, safe_stem)
from app.core.music_rules import stable_id
from app.data import music_fetch
from app.errors import ONLINE_FAILED, ONLINE_UNAVAILABLE, AppError, invalid_arg

logger = logging.getLogger(__name__)

SUPPORTED = "wy"


class MusicOnlineService:
    def __init__(self, store, rescan, fetch=None):
        self.store = store
        self._rescan = rescan
        self._fetch = fetch or music_fetch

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
        target = _free_path(root, stem)
        try:
            size = self._fetch.stream_audio(songid, target)
        except Exception as exc:                       # noqa: BLE001 - 同上
            logger.warning("在线入库失败 %s：%s", ident, exc)
            raise _import_error(exc) from exc

        self._rescan()
        track = _find_track(self.store, root, target)
        if track is None:
            raise AppError(ONLINE_FAILED, "文件已下载但曲库没收录，去「目录」重新扫描")
        track = self._backfill(track, params)
        return {"track": track, "path": str(target), "size": size}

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
        data = self.store.read()
        row = next((r for r in data["tracks"] if r.get("id") == track.get("id")), None)
        if row is None:
            return None
        stem = Path(str(track.get("rel") or "")).stem
        if title and (not str(row.get("title") or "").strip() or row.get("title") == stem):
            row["title"] = title
        if artist:
            row["artist"] = artist
        self.store.write(data)
        return dict(track, title=row.get("title"), artist=row.get("artist"))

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


def _free_path(root: Path, stem: str) -> Path:
    """重名加序号，最多试到 (99)；同名同歌手重复入库时不覆盖已有文件。"""
    target = root / f"{stem}.mp3"
    n = 2
    while target.exists() and n <= 99:
        target = root / f"{stem} ({n}).mp3"
        n += 1
    return target


def _limit(params: dict, fallback: int = 20) -> int:
    try:
        return max(1, min(int(params.get("limit") or fallback), 50))
    except (TypeError, ValueError):
        return fallback
