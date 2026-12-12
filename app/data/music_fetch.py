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
from pathlib import Path

from app.core.music_online import MAX_DOWNLOAD_BYTES, MAX_DOWNLOAD_SECONDS, looks_like_audio

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0 Safari/537.36")
BASE_HEADERS = {"User-Agent": UA, "Referer": "https://music.163.com/"}
SEARCH_URL = "https://music.163.com/api/search/get/web"
OUTER_URL = "https://music.163.com/song/media/outer/url"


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


def search_netease(keyword: str, limit: int = 20) -> list[dict]:
    """公开搜索接口 → 原始 songs 列表。解析失败按空结果处理，不猜结构。"""
    query = urllib.parse.urlencode(
        {"s": keyword, "type": 1, "limit": limit, "offset": 0})
    url = f"{SEARCH_URL}?{query}"

    def read():
        with _open(url) as resp:
            return resp.read(4_000_000)

    try:
        raw = _retry_once(read)
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise FetchError(f"搜索请求失败：{exc}") from exc
    try:
        data = json.loads(raw.decode("utf-8", "replace"))
    except ValueError as exc:
        raise FetchError("搜索响应不是 JSON") from exc
    if not isinstance(data, dict):
        raise FetchError("搜索响应结构异常")
    return (data.get("result") or {}).get("songs") or []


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
