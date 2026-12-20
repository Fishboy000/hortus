"""在线音源的网络 IO：搜索、取直链、下载。只用标准库。

上游是歌单页同款的公开接口，不需要账号；因此这里没有任何凭证可泄露，
也不引入 requests / pycryptodome 这类第三方依赖。证书链异常的机器会降级
为不校验重试（与 tools 里的探针同一策略），只读公开音频，不放宽写权限。
"""

from __future__ import annotations

import json
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from app.core.music_online import MAX_DOWNLOAD_BYTES, MAX_DOWNLOAD_SECONDS, looks_like_audio

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0 Safari/537.36")
BASE_HEADERS = {"User-Agent": UA, "Referer": "https://music.163.com/"}
SEARCH_URL = "https://music.163.com/api/search/get/web"
OUTER_URL = "https://music.163.com/song/media/outer/url"
PLAYLIST_URL = "https://music.163.com/api/v3/playlist/detail"
SONG_DETAIL_URL = "https://music.163.com/api/song/detail"
# 实测一批 40 首稳定返回；再大上游开始截断到 10 首（song/detail 的隐性上限）。
TRACK_BATCH = 40
# 379 首歌单要 10 批，串行约 3 秒；并行 4 路把首次打开压到 1 秒上下。
TRACK_FETCH_WORKERS = 4
# 超长歌单只取前 500 首：再多就是几十次请求、几 MB 响应，试听队列也没必要那么长。
MAX_PLAYLIST_TRACKS = 500


class FetchError(Exception):
    """上游网络 / 格式异常。service 层负责转成给用户看的 AppError。"""


_insecure = ssl.create_default_context()
_insecure.check_hostname = False
_insecure.verify_mode = ssl.CERT_NONE


def _open(url: str, headers: dict | None = None, timeout: float = 10):
    req = urllib.request.Request(url, headers={**BASE_HEADERS, **(headers or {})})
    try:
        return urllib.request.urlopen(req, timeout=timeout)
    except urllib.error.URLError as exc:
        if "CERTIFICATE" not in str(exc).upper():
            raise
        return urllib.request.urlopen(req, timeout=timeout, context=_insecure)


def _retry_once(call):
    """网络类错误重试一次。上游偶发掐连接是常态，让用户白点一次更亏。

    只包「还没拿到正文」的步骤：重试等于从头再做一遍，成本就是再等一次。
    """
    try:
        return call()
    except (urllib.error.URLError, TimeoutError, OSError):
        time.sleep(0.4)
        return call()


def _get_json(url: str) -> dict:
    """GET → 已解析的 JSON 对象。网络与格式错误统一抛 FetchError，由 service 转话术。"""

    def read():
        with _open(url) as resp:
            return resp.read(4_000_000)

    try:
        raw = _retry_once(read)
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise FetchError(f"在线请求失败：{exc}") from exc
    try:
        data = json.loads(raw.decode("utf-8", "replace"))
    except ValueError as exc:
        raise FetchError("在线响应不是 JSON") from exc
    if not isinstance(data, dict):
        raise FetchError("在线响应结构异常")
    return data


def search_netease(keyword: str, limit: int = 20) -> list[dict]:
    """公开搜索接口 → 原始 songs 列表。解析失败按空结果处理，不猜结构。"""
    query = urllib.parse.urlencode(
        {"s": keyword, "type": 1, "limit": limit, "offset": 0})
    data = _get_json(f"{SEARCH_URL}?{query}")
    return (data.get("result") or {}).get("songs") or []


def search_netease_playlists(keyword: str, limit: int = 12) -> list[dict]:
    """歌单搜索：同一个搜索接口，`type=1000` 切到歌单。返回原始 playlists 列表。"""
    query = urllib.parse.urlencode(
        {"s": keyword, "type": 1000, "limit": limit, "offset": 0})
    data = _get_json(f"{SEARCH_URL}?{query}")
    return (data.get("result") or {}).get("playlists") or []


def _songs_by_ids(ids: list[str]) -> list[dict]:
    """按歌单 id 批量取曲目本体。空列表不发请求。"""
    nums = []
    for ident in ids:
        text = str(ident or "")
        if text.isdigit():
            nums.append(int(text))
    if not nums:
        return []
    payload = urllib.parse.quote(json.dumps(nums, separators=(",", ":")))
    data = _get_json(f"{SONG_DETAIL_URL}?ids={payload}")
    return data.get("songs") or []


def _track_ids(pl: dict) -> list[str]:
    """v3 详情里的全量曲目 id。缺字段 / 脏条目一律不认。"""
    out = []
    for item in pl.get("trackIds") or []:
        if not isinstance(item, dict):
            continue
        text = str(item.get("id") or "")
        if text.isdigit():
            out.append(text)
    return out


def _all_songs(ids: list[str]) -> list[dict]:
    batches = [ids[at:at + TRACK_BATCH] for at in range(0, len(ids), TRACK_BATCH)]
    if not batches:
        return []
    if len(batches) == 1:
        return _songs_by_ids(batches[0])
    workers = min(TRACK_FETCH_WORKERS, len(batches))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        # map 按输入顺序返回，每首歌在队列里的位置不受并发返回先后影响。
        parts = list(pool.map(_songs_by_ids, batches))
    tracks: list[dict] = []
    for part in parts:
        tracks.extend(part)
    return tracks


def _playlist_meta(pl: dict, pid: str, tracks: list[dict]) -> dict:
    creator = pl.get("creator") if isinstance(pl.get("creator"), dict) else {}
    return {
        "id": str(pl.get("id") or pid),
        "name": str(pl.get("name") or ""),
        "cover": str(pl.get("coverImgUrl") or ""),
        "track_count": pl.get("trackCount") or len(tracks),
        "creator": str(creator.get("nickname") or ""),
        "play_count": pl.get("playCount") or 0,
        "tracks": tracks,
    }


def netease_playlist(pid: str) -> dict:
    """歌单详情 + 完整曲目。

    v3 接口只在 `trackIds` 里给全量 id（`tracks` 永远只给前 10 首），
    曲目本体得用 song/detail 按 id 分批补。缺 `trackIds` 时退回那 10 首——
    宁可少给，也不假装已经拿全。
    """
    data = _get_json(f"{PLAYLIST_URL}?id={urllib.parse.quote(str(pid))}&n=1000&s=0")
    pl = data.get("playlist") or data.get("result") or {}
    ids = _track_ids(pl)[:MAX_PLAYLIST_TRACKS]
    tracks = _all_songs(ids) if ids else list(pl.get("tracks") or [])
    return _playlist_meta(pl, pid, tracks)


def netease_stream_url(songid: str) -> str:
    """outer 链：公开的 128k 跳转地址，浏览器 / 服务端都能直接拿 Range。"""
    return f"{OUTER_URL}?id={urllib.parse.quote(songid)}.mp3"


def _copy_body(resp, tmp: Path, head: bytes, deadline: float) -> int:
    """把响应体写进 .part 并返回字节数；边写边数，超上限 / 超时当场停。"""
    size = len(head)
    with tmp.open("wb") as fh:
        fh.write(head)
        chunk = resp.read(65536)
        while chunk:
            size += len(chunk)
            if size > MAX_DOWNLOAD_BYTES:
                raise FetchError("文件超过 100MB 上限")
            if time.monotonic() > deadline:
                raise FetchError("下载超时，上游太慢，稍后重试")
            fh.write(chunk)
            chunk = resp.read(65536)
    return size


def _open_head(url: str, timeout: float):
    """打开并读首页字节。这两步都还没往磁盘写东西，失败重试一次是安全的。"""

    def once():
        resp = _open(url, timeout=timeout)
        try:
            return resp, resp.read(8192)
        except BaseException:
            resp.close()
            raise

    return _retry_once(once)


def stream_audio(songid: str, target: Path, timeout: float = 30) -> int:
    """完整下载一首歌到 target，返回字节数。

    先写 `.part` 再原子替换：中途失败不会留下半首歌。首页字节先验音频头——
    版权受限时上游给的是 107KB 的 HTML 错误页，必须在落盘前就识破。
    timeout 是单次读的上限，deadline 是整首的总上限，两层都得有。
    正文开始写之后不再重试（重来一遍是白重复下载），首字节之前的失败才重试一次。
    """
    tmp = target.with_name(target.name + ".part")
    deadline = time.monotonic() + MAX_DOWNLOAD_SECONDS
    try:
        resp, head = _open_head(netease_stream_url(songid), timeout)
        with resp:
            if not looks_like_audio(head):
                raise FetchError("上游返回的不是音频（多半是版权受限）")
            size = _copy_body(resp, tmp, head, deadline)
        tmp.replace(target)
        return size
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
