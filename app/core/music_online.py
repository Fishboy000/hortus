"""在线音源的纯口径：平台表、临时曲目 id、搜索响应清洗、下载文件名。

在线曲目**不进曲库**：它的 id 只用于 `/media/online/<id>` 的临时试听分流；
入库是下载成文件后走本地曲库（scan → 稳定 id），两条路径不共用身份，
所以歌单 / 收藏 / 排序这些只认本地 id 的逻辑完全不用改。

无 IO、无第三方库。新增平台时在 PLATFORMS 补一行，并在 data/music_fetch.py
补对应的搜索与取链函数。
"""

from __future__ import annotations

import re

# 目前只有网易云的公开链路能稳定拿到 128k 直链；QQ / 酷狗取链需要登录态或签名，
# 搜索能通但不能播，暂不入表。id_pattern 是最后一道 SSRF 防线：
# 在线 id 会被拼进上游 URL，绝不能放过非数字内容。
PLATFORMS = {
    "wy": {"name": "网易云", "id_pattern": r"^\d{1,20}$"},
}

ONLINE_PREFIX = "online_"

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
    if not re.match(rule["id_pattern"], songid):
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


def _song_row(raw) -> dict | None:
    """单条 songs[] → 前端行；不是对象或缺 id 的条目直接丢弃。"""
    if not isinstance(raw, dict) or raw.get("id") is None:
        return None
    artists = raw.get("artists") or []
    album = raw.get("album") or {}
    return {
        "online_id": online_id("wy", str(raw["id"])),
        "platform": "wy",
        "songid": str(raw["id"]),
        "title": _text(raw.get("name")),
        "artist": "/".join(_text(a.get("name")) for a in artists if isinstance(a, dict)),
        "album": _text((album or {}).get("name")),
        "duration": _seconds(raw.get("duration")),
        "fee": raw.get("fee"),
    }


def clean_search_songs(rows: list) -> list[dict]:
    """网易云搜索响应 → 前端可直接渲染的曲目列表。坏条目跳过，不让一条脏数据拖垮整页。

    字段来源：songs[].id / name / artists[].name / album.name / duration(毫秒) / fee。
    `fee=1` 多为版权受限的原版，前端据此提示「可能不可播」。
    """
    return [row for row in (_song_row(raw) for raw in rows or []) if row]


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
