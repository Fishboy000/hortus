"""站点图标抓取与缓存：`data/cache/icons/<站点源 sha1>.<后缀>`。

起始页的图标盘要像应用图标，就得拿站点自己的图标。直接引用第三方 favicon 服务
（Google s2 / DuckDuckGo）在断网或墙内会整排空图，所以由本机抓一次、缓存下来：
命中缓存直接回文件，抓不到就回 None，前端用首字母色块兜底，页面上不留破图。

抓取顺序：`<源>/favicon.ico` → 首页 HTML 里的 `<link rel="…icon…">`。

安全边界：只抓 http(s)；只认图片类型（png/jpeg/ico/gif/webp/svg，svg 以 `<img>` 加载
时脚本不执行）；单文件 ≤ 256KB；超时 4 秒；首页 HTML 只读前 256KB。同一站点在进程内
串行，避免一串 `<img>` 同时回源。
缓存键用「协议 + 主机」而不是整条地址：同一站的深链页共用一个图标。
缓存只写不删会随站点数无限增长，所以每 `favicon_prune_every` 次成功写入
抽检一次，按 mtime 删最旧的（见 `prune_icons`）；命中缓存的请求不进抽检。
"""

from __future__ import annotations

import hashlib
import logging
import re
import threading
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urljoin, urlparse

from app.config import CONFIG

logger = logging.getLogger(__name__)

MAX_ICON_BYTES = 256 * 1024
MAX_PAGE_BYTES = 256 * 1024
TIMEOUT = 4.0
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) DigitalGarden/2.0"
TYPE_SUFFIX = {
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/x-icon": ".ico",
    "image/vnd.microsoft.icon": ".ico",
    "image/gif": ".gif",
    "image/webp": ".webp",
    "image/svg+xml": ".svg",       # 以 <img> 加载时脚本不执行，安全
}
SUFFIXES = set(TYPE_SUFFIX.values())
ICON_LINK = re.compile(r"<link[^>]+rel=[\"'][^\"']*icon[^\"']*[\"'][^>]*>", re.I)
HREF = re.compile(r"href=[\"']([^\"']+)[\"']", re.I)


class FaviconService:
    def __init__(self, cache_dir: Path | str):
        self._dir = Path(cache_dir)
        self._guard = threading.Lock()
        self._locks: dict[str, threading.Lock] = {}
        self._writes = 0

    def fetch(self, url: str) -> Path | None:
        """返回缓存里的图标文件；抓不到返回 None（调用方转 404，前端再兜底）。"""
        origin = _origin(url)
        if origin is None:
            return None
        key = hashlib.sha1(origin.encode("utf-8")).hexdigest()[:20]
        hit = self._cached(key)
        if hit is not None:
            return hit
        with self._lock_for(key):
            hit = self._cached(key)
            if hit is not None:
                return hit
            return self._download(origin, key)

    def _cached(self, key: str) -> Path | None:
        for path in sorted(self._dir.glob(key + ".*")):
            if path.is_file():
                return path
        return None

    def _lock_for(self, key: str) -> threading.Lock:
        with self._guard:
            lock = self._locks.get(key)
            if lock is None:
                lock = threading.Lock()
                self._locks[key] = lock
            return lock

    def _download(self, origin: str, key: str) -> Path | None:
        candidates = [origin + "/favicon.ico", *_declared(origin)]
        for candidate in candidates:
            grabbed = _grab(candidate)
            if grabbed is None:
                continue
            data, suffix = grabbed
            try:
                self._dir.mkdir(parents=True, exist_ok=True)
                target = self._dir / f"{key}{suffix}"
                target.write_bytes(data)
            except OSError as exc:
                logger.warning("图标缓存写入失败：%s（%s）", key, exc)
                return None
            self._maybe_prune()
            return target
        return None

    def _maybe_prune(self) -> None:
        """每 `favicon_prune_every` 次成功写入抽检一次，命中缓存不走这里。

        抽检目标留出 `prune_every` 的余量：两次抽检之间最多再写这么多份，
        目录因此始终不会涨过 `favicon_cache_max_files`。
        """
        every = max(1, int(CONFIG["favicon_prune_every"]))
        with self._guard:
            self._writes += 1
            due = self._writes % every == 0
        if not due:
            return
        cap = max(1, int(CONFIG["favicon_cache_max_files"]))
        prune_icons(self._dir, max(1, cap - every))


def _icon_stamps(folder: Path) -> list[tuple[int, Path]]:
    """按 mtime 从旧到新列出缓存图标；非图标后缀、目录一律不算。"""
    if not folder.is_dir():
        return []
    out: list[tuple[int, Path]] = []
    for path in folder.iterdir():
        if path.suffix.lower() not in SUFFIXES:
            continue
        try:
            if path.is_file():
                out.append((path.stat().st_mtime_ns, path))
        except OSError:                    # 并发删除 / 文件被占用：这轮跳过
            continue
    out.sort(key=lambda pair: pair[0])
    return out


def _unlink_oldest(victims) -> int:
    removed = 0
    for _, path in victims:
        try:
            path.unlink()
            removed += 1
        except OSError as exc:
            logger.debug("淘汰图标缓存失败：%s（%s）", path.name, exc)
    return removed


def prune_icons(folder: Path, limit: int | None = None) -> int:
    """按 mtime 淘汰最旧的图标缓存直到回到上限，返回删掉的张数。

    删了不影响显示：下一次请求会按同一个键重新抓一次。上限取
    `favicon_cache_max_files`，测试 / 抽检可直接传 limit。
    """
    cap = (int(CONFIG["favicon_cache_max_files"]) if limit is None
           else max(0, int(limit)))
    stamps = _icon_stamps(folder)
    if len(stamps) <= cap:
        return 0
    removed = _unlink_oldest(stamps[: len(stamps) - cap])
    if removed:
        logger.info("图标缓存淘汰 %d 张（上限 %d）", removed, cap)
    return removed


def _origin(raw: str) -> str | None:
    """只留 `scheme://host[:port]`；不是网页地址返回 None。"""
    text = str(raw or "").strip()
    if not text:
        return None
    parsed = urlparse(text if "://" in text else "https://" + text)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return None
    return f"{parsed.scheme}://{parsed.netloc}"


def _declared(origin: str) -> list[str]:
    """首页里声明的图标地址，最多取 4 个候选。"""
    html = _page_html(origin)
    if not html:
        return []
    found: list[str] = []
    for tag in ICON_LINK.findall(html):
        href = HREF.search(tag)
        if href:
            found.append(urljoin(origin + "/", href.group(1).replace("&amp;", "&")))
    return found[:4]


def _page_html(origin: str) -> str:
    try:
        req = urllib.request.Request(origin + "/", headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
            charset = resp.headers.get_content_charset() or "utf-8"
            return resp.read(MAX_PAGE_BYTES).decode(charset, "ignore")
    except (urllib.error.URLError, OSError, LookupError, ValueError) as exc:
        logger.debug("首页读取失败 %s：%s", origin, exc)
        return ""


def _suffix_of(ctype: str, url: str) -> str | None:
    """内容类型优先；有些站回 application/octet-stream，退回地址后缀判断。"""
    suffix = TYPE_SUFFIX.get(ctype)
    if suffix is not None:
        return suffix
    guess = Path(urlparse(url).path).suffix.lower()
    return guess if guess in SUFFIXES else None


def _grab(url: str) -> tuple[bytes, str] | None:
    try:
        req = urllib.request.Request(url, headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
            ctype = (resp.headers.get("Content-Type") or "").split(";")[0].strip().lower()
            suffix = _suffix_of(ctype, url)
            if suffix is None:
                return None
            data = resp.read(MAX_ICON_BYTES + 1)
            if not data or len(data) > MAX_ICON_BYTES:
                return None
            return data, suffix
    except (urllib.error.URLError, OSError, ValueError) as exc:
        logger.debug("图标抓取失败 %s：%s", url, exc)
        return None
