"""在线音源的纯口径：平台表、临时曲目 id、搜索响应清洗、下载文件名。

在线曲目**不进曲库**：它的 id 只用于 `/media/online/<id>` 的临时试听分流；
入库是下载成文件后走本地曲库（scan → 稳定 id），两条路径不共用身份，
所以歌单 / 收藏 / 排序这些只认本地 id 的逻辑完全不用改。

无 IO、无第三方库。新增平台时在 PLATFORMS 补一行，并在 data/music_fetch.py
补对应的搜索与取链函数。
"""

from __future__ import annotations

import math
import re

# 目前只有网易云的公开链路能稳定拿到 128k 直链；QQ / 酷狗取链需要登录态或签名，
# 搜索能通但不能播，暂不入表。id_pattern 是最后一道 SSRF 防线：
# 在线 id 会被拼进上游 URL，绝不能放过非数字内容。只认 ASCII 0-9，
# 不用 \d（Python 的 \d 会匹配阿拉伯数字等 Unicode 数字），并配合 fullmatch 防末尾换行。
PLATFORMS = {
    "wy": {"name": "网易云", "id_pattern": r"^[0-9]{1,20}$"},
}

ONLINE_PREFIX = "online_"
# 歌单 / 专辑同样只认纯数字 id：它会拼进上游 URL，也是「临时来源」的身份。
PLAYLIST_PATTERN = r"^[0-9]{1,20}$"
_DIGITS = re.compile(r"[0-9]{1,20}")
MAX_PLAYLIST_NAME = 60
# 固定在线歌单（星标固定 + 本地快照）：来源 id 是 `online:<歌单 id>`，与本地歌单 id 不撞车。
PINNED_PREFIX = "online:"
MAX_PINNED_PLAYLISTS = 100
MAX_SNAPSHOT_TRACKS = 2000
# 收藏歌单里允许出现在线试听 id（online_wy_<数字>）：元数据存在 music.json 的 online_tracks。
MAX_ONLINE_TRACKS = 2000

# 128k 一小时约 55MB。上限既防误接大文件，也给定超时一个兜底。
MAX_DOWNLOAD_BYTES = 100 * 1024 * 1024
# 整首下载的总时长上限：socket 超时只管"单次读多久无响应"，
# 上游一卡一卡地吐字节时能拖到几分钟，前端就只有干等的「下载中」。
# 上游会对连续下载限速（实测同一首 2.5s ~ 10.6s 浮动），所以总量留宽一点。
MAX_DOWNLOAD_SECONDS = 120

MAX_TEXT = 80
MAX_STEM = 120

_ILLEGAL = re.compile(r'[\\/:*?"<>|\r\n\t]')
_SPACES = re.compile(r"\s+")


def online_id(platform: str, songid: str) -> str:
    """临时曲目 id：`online_wy_123`。下划线格式，前端 encodeURIComponent 后不变形。"""
    return f"{ONLINE_PREFIX}{platform}_{songid}"


def parse_online_id(ident: str) -> tuple[str, str] | None:
    """`online_wy_123` → ("wy", "123")。平台不认识或 id 不是纯数字一律 None。"""
    if not isinstance(ident, str) or not ident.startswith(ONLINE_PREFIX):
        return None
    platform, _, songid = ident[len(ONLINE_PREFIX):].partition("_")
    rule = PLATFORMS.get(platform)
    if rule is None or not songid:
        return None
    if not re.fullmatch(rule["id_pattern"], songid):
        return None
    return platform, songid


def platform_name(platform: str) -> str:
    return (PLATFORMS.get(platform) or {}).get("name") or platform


def _text(value, limit: int = MAX_TEXT) -> str:
    return _SPACES.sub(" ", str(value or "")).strip()[:limit]


def _seconds(ms) -> float:
    try:
        return round(float(ms or 0) / 1000, 1)
    except (TypeError, ValueError):
        return 0.0


def _artist_text(raw) -> str:
    """歌手串。两套字段都认：搜索用 artists，v3 歌单 / song/detail 用 ar。"""
    names = []
    for item in raw.get("artists") or raw.get("ar") or []:
        if isinstance(item, dict) and item.get("name"):
            names.append(_text(item.get("name")))
    return "/".join(names)


def _album_of(raw) -> dict:
    album = raw.get("album") or raw.get("al") or {}
    return album if isinstance(album, dict) else {}


def _song_row(raw) -> dict | None:
    """单条 songs[] → 前端行；不是对象或缺 id 的条目直接丢弃。

    两套字段都认：搜索接口用 artists/album/duration，v3 歌单与 song/detail
    用 ar/al/dt。少认一套就会把整张歌单的歌手、封面、时长全丢成空。
    """
    if not isinstance(raw, dict) or raw.get("id") is None:
        return None
    album = _album_of(raw)
    return {
        "online_id": online_id("wy", str(raw["id"])),
        "platform": "wy",
        "songid": str(raw["id"]),
        "title": _text(raw.get("name")),
        "artist": _artist_text(raw),
        "album": _text(album.get("name")),
        "cover": str(album.get("picUrl") or album.get("blurPicUrl") or ""),
        "duration": _seconds(raw.get("duration") or raw.get("dt")),
        "fee": raw.get("fee"),
    }


def clean_search_songs(rows: list) -> list[dict]:
    """网易云搜索响应 → 前端可直接渲染的曲目列表。坏条目跳过，不让一条脏数据拖垮整页。

    字段来源：songs[].id / name / artists[].name / album.name / duration(毫秒) / fee。
    `fee=1` 多为版权受限的原版，前端据此提示「可能不可播」。
    """
    return [row for row in (_song_row(raw) for raw in rows or []) if row]


def is_playlist_id(value) -> bool:
    return bool(_DIGITS.fullmatch(str(value or "")))


def _int(value) -> int:
    try:
        return max(0, int(value or 0))
    except (TypeError, ValueError, OverflowError):
        return 0


def clean_playlists(rows: list) -> list[dict]:
    """歌单搜索结果 → 前端卡片。缺 id / id 不是纯数字的条目跳过。

    字段来自 search(type=1000) 的 playlists[]：id / name / coverImgUrl /
    trackCount / creator.nickname / playCount。
    """
    out = []
    for raw in rows or []:
        if not isinstance(raw, dict) or not is_playlist_id(raw.get("id")):
            continue
        creator = raw.get("creator") if isinstance(raw.get("creator"), dict) else {}
        out.append({
            "playlist_id": str(raw["id"]),
            "name": _text(raw.get("name"), MAX_PLAYLIST_NAME) or "未命名歌单",
            "cover": str(raw.get("coverImgUrl") or ""),
            "track_count": _int(raw.get("trackCount")),
            "creator": _text(creator.get("nickname")),
            "play_count": _int(raw.get("playCount")),
        })
    return out


def clean_playlist_meta(raw) -> dict:
    """`netease_playlist()` 的返回值 → 前端可直用的歌单信息（不含曲目）。"""
    if not isinstance(raw, dict):
        return {"playlist_id": "", "name": "", "cover": "", "track_count": 0,
                "creator": "", "play_count": 0}
    return {
        "playlist_id": str(raw.get("id") or ""),
        "name": _text(raw.get("name"), MAX_PLAYLIST_NAME) or "未命名歌单",
        "cover": str(raw.get("cover") or ""),
        "track_count": _int(raw.get("track_count")),
        "creator": _text(raw.get("creator")),
        "play_count": _int(raw.get("play_count")),
    }


def pinned_ident(playlist_id) -> str:
    return PINNED_PREFIX + str(playlist_id or "").strip()


def pinned_id_of(ident) -> str | None:
    """`online:123` → "123"；不是合法的固定在线歌单 id 返回 None（防 SSRF 同样只认纯数字）。"""
    text = str(ident or "")
    if not text.startswith(PINNED_PREFIX):
        return None
    pid = text[len(PINNED_PREFIX):]
    return pid if _DIGITS.fullmatch(pid) else None


def _duration(value) -> float:
    try:
        num = float(value or 0)
    except (TypeError, ValueError):
        return 0.0
    if not math.isfinite(num):
        return 0.0
    return round(max(num, 0.0), 1)


def clean_snapshot_track(raw) -> dict | None:
    """固定歌单快照里的一首：只留播放 / 列表要用的字段，在线 id 必须合法。

    兼容两种写法：上游搜索行的 `online_id`，或前端用的 `id`。快照统一存 `online_id`。
    """
    if not isinstance(raw, dict):
        return None
    oid = str(raw.get("online_id") or raw.get("id") or "")
    parsed = parse_online_id(oid)
    if parsed is None or parsed[0] != "wy":
        return None
    return {
        "online_id": oid,
        "title": _text(raw.get("title")),
        "artist": _text(raw.get("artist")),
        "album": _text(raw.get("album")),
        "duration": _duration(raw.get("duration")),
        "fee": _int(raw.get("fee")),
    }


def clean_snapshot_tracks(rows) -> list[dict]:
    if not isinstance(rows, (list, tuple)):
        return []
    out: list[dict] = []
    seen: set[str] = set()
    for raw in rows:
        row = clean_snapshot_track(raw)
        if row is None or row["online_id"] in seen:
            continue
        seen.add(row["online_id"])
        out.append(row)
        if len(out) >= MAX_SNAPSHOT_TRACKS:
            break
    return out


def clean_online_meta(raw) -> dict | None:
    """在线收藏的曲目元数据（在线曲目不入曲库，收藏时存一份展示 / 播放用的快照）。

    id 必须是合法的网易云在线 id；标题 / 歌手 / 专辑 / 时长 / fee 按搜索行同口径清洗，
    缺字段给空值而不丢整条——收藏歌单详情靠它把在线收藏画成一行。
    """
    if not isinstance(raw, dict):
        return None
    ident = str(raw.get("id") or raw.get("online_id") or "")
    parsed = parse_online_id(ident)
    if parsed is None or parsed[0] != "wy":
        return None
    return {
        "id": ident,
        "title": _text(raw.get("title")),
        "artist": _text(raw.get("artist")),
        "album": _text(raw.get("album")),
        "duration": _duration(raw.get("duration")),
        "fee": _int(raw.get("fee")),
    }


def clean_pinned_playlist(raw) -> dict | None:
    """固定在线歌单存档清洗：歌单 id 必须是纯数字，名字为空时回退上游原名。

    `name` 是界面显示名（可被用户改），`origin_name` 是最近一次从上游拿到的原名；
    `renamed=True` 后刷新只更新 origin_name 与曲目，不覆盖用户自定义的名字。
    """
    if not isinstance(raw, dict):
        return None
    ident = str(raw.get("id") or "").strip()
    pid = str(raw.get("playlist_id") or "").strip() or (pinned_id_of(ident) or "")
    if not is_playlist_id(pid):
        return None
    if ident and ident != pinned_ident(pid):
        return None
    origin = _text(raw.get("origin_name"), MAX_PLAYLIST_NAME)
    name = _text(raw.get("name"), MAX_PLAYLIST_NAME) or origin
    origin = origin or name
    if not name:
        name = origin = "在线歌单"
    cover = raw.get("cover")
    return {
        "id": pinned_ident(pid),
        "playlist_id": pid,
        "platform": "wy",
        "name": name,
        "origin_name": origin,
        "renamed": raw.get("renamed") is True,
        "cover": cover[:500] if isinstance(cover, str) else "",
        "creator": _text(raw.get("creator")),
        "track_count": _int(raw.get("track_count")),
        "tracks": clean_snapshot_tracks(raw.get("tracks")),
        "fetched_at": _int(raw.get("fetched_at")),
    }


def pinned_summary(item: dict) -> dict:
    """列表接口用摘要：不带整份曲目快照，只给固定清单 / 管理页画行需要的字段。"""
    if not isinstance(item, dict):
        item = {}
    tracks = item.get("tracks")
    count = len(tracks) if isinstance(tracks, list) else 0
    cover = item.get("cover")
    return {
        "id": item.get("id") or "",
        "playlist_id": item.get("playlist_id") or "",
        "platform": item.get("platform") or "wy",
        "name": item.get("name") or "在线歌单",
        "origin_name": item.get("origin_name") or item.get("name") or "在线歌单",
        "renamed": item.get("renamed") is True,
        "cover": cover if isinstance(cover, str) else "",
        "creator": item.get("creator") or "",
        "track_count": count,
        "fetched_at": _int(item.get("fetched_at")),
    }


def safe_stem(artist: str, title: str, order: str = "artist-title") -> str:
    """入库文件名主干：默认 `歌手 - 歌名`，去掉 Windows 非法字符与首尾点号。

    order="title-artist" 反过来，给习惯「歌名在前」的曲库用。
    空标题回退「未命名」；不在这里判重名，重名由 service 加序号。
    """
    head = _text(artist)
    tail = _text(title, MAX_STEM) or "未命名"
    if order == "title-artist":
        head, tail = tail, head
        head = head or "未命名"
    stem = f"{head} - {tail}" if head and tail else (head or tail)
    stem = _ILLEGAL.sub(" ", stem)
    stem = _SPACES.sub(" ", stem).strip(" .")
    return (stem or "未命名")[:MAX_STEM]


def looks_like_audio(head: bytes) -> bool:
    """文件头判断。版权受限时网易云返回 107KB 的 HTML 错误页，必须当场识破。

    认 MP3(ID3/帧同步)、FLAC、OGG、M4A(ftyp)。真实音频也可能以别的容器开头，
    这里宁可放过（让播放器自己报错），不能把正常文件误删。
    """
    if not head:
        return False
    if head[:3] == b"ID3":
        return True
    if head[:2] in (b"\xff\xfb", b"\xff\xf3", b"\xff\xf2", b"\xff\xf4"):
        return True
    if head[:4] == b"fLaC":
        return True
    if head[:4] == b"OggS":
        return True
    if len(head) >= 8 and head[4:8] == b"ftyp":
        return True
    return False
