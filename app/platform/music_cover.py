"""曲目内嵌封面：从标签里抠出图片字节，缓存成可直接发送的小文件。

为什么单独一层：`platform/http_music.py` 只该管路由，tinytag 的读图与落盘缓存
属于「取素材」，和缩略图缓存（http_files）同一类事情，但不能复用那套路径——
那边的键是附件路径 + 宽度，这边是曲目路径 + 源文件 size/mtime。

缓存键含源文件 size + mtime：换歌 / 重打标签后自动换新键，旧图由 prune 按时间淘汰。
读不到图（没装 tinytag、标签里没有、格式坏了）一律返回 None，调用方回 404，
前端自己回退到首字母块，不把「没有封面」做成错误。
"""

from __future__ import annotations

import hashlib
import io
import logging
import os
from pathlib import Path

from app.config import data_path

logger = logging.getLogger(__name__)

COVER_SUFFIX = "/cover"
MAX_COVER_BYTES = 8 * 1024 * 1024
MAX_STORED_PX = 640            # 入库前缩到这个尺寸：320 的卡片够用，一张能省一个数量级
STORE_QUALITY = 86
CACHE_MAX_FILES = 400
CACHE_MAX_BYTES = 96 * 1024 * 1024
MIME_EXT = {"image/jpeg": ".jpg", "image/jpg": ".jpg", "image/png": ".png",
            "image/webp": ".webp", "image/gif": ".gif", "image/bmp": ".bmp"}
DEFAULT_EXT = ".jpg"
PRUNE_EVERY = 32
_builds = 0


def cover_dir() -> Path:
    return data_path("attachment_thumb_dir").parent / "music_covers"


def _key(src: Path, stat: os.stat_result) -> str:
    name = hashlib.sha1(str(src).casefold().encode("utf-8")).hexdigest()[:16]
    return f"{name}-{stat.st_size:x}-{stat.st_mtime_ns:x}"


def _cached(folder: Path, key: str) -> Path | None:
    for ext in set(MIME_EXT.values()) | {DEFAULT_EXT}:
        path = folder / f"{key}{ext}"
        try:
            if path.stat().st_size > 0:
                return path
        except OSError:
            continue
        try:                                   # 0 字节残件（上次写到一半被杀）：删掉重生成
            path.unlink()
        except OSError:
            pass
    return None


def _extract(src: Path) -> tuple[bytes, str] | None:
    """读内嵌图。tinytag 缺席 / 没图 / 坏标签都返回 None。"""
    try:
        from tinytag import TinyTag
    except ImportError:                                # 少装依赖不该让人看不了歌
        return None
    try:
        tag = TinyTag.get(str(src), image=True)
        image = tag.images.any if tag.images else None
        blob = getattr(image, "data", None)
        if not blob or len(blob) > MAX_COVER_BYTES:
            return None
        mime = str(getattr(image, "mime_type", "") or "").lower()
        return blob, mime
    except Exception as exc:                           # noqa: BLE001 - 坏封面不该拖垮播放
        logger.debug("封面读取失败 %s：%s", src.name, exc)
        return None


def _shrink(blob: bytes, mime: str) -> tuple[bytes, str]:
    """大图入库前缩到 MAX_STORED_PX：内嵌封面常是 1000~3000px 的扫描图，
    存原图一张就好几百 KB，20k 曲库能攒出 1GB 缓存。缩放到 640 对 320 卡片无损感。
    不是图片 / Pillow 缺席 / 解码失败就原样返回，宁可贵一点也别丢封面。
    """
    try:
        from PIL import Image
    except ImportError:
        return blob, mime
    try:
        with Image.open(io.BytesIO(blob)) as im:
            if max(im.size) <= MAX_STORED_PX:
                return blob, mime
            ratio = MAX_STORED_PX / max(im.size)
            size = (max(1, int(im.width * ratio)), max(1, int(im.height * ratio)))
            out = io.BytesIO()
            im.convert("RGB").resize(size).save(out, "JPEG", quality=STORE_QUALITY,
                                               optimize=True)
            return out.getvalue(), "image/jpeg"
    except Exception as exc:                           # noqa: BLE001 - 怪图别拖垮播放
        logger.debug("封面缩放失败，按原图缓存：%s", exc)
        return blob, mime


def _prune(folder: Path) -> None:
    """按 mtime 淘汰，直到文件数与总字节都回到上限内；失败不阻断。"""
    try:
        files = sorted(folder.glob("*"), key=lambda p: p.stat().st_mtime_ns)
    except OSError:
        return
    total = 0
    for path in files:
        try:
            total += path.stat().st_size
        except OSError:
            continue
    count = len(files)
    for old in files:
        if count <= CACHE_MAX_FILES and total <= CACHE_MAX_BYTES:
            break
        try:
            size = old.stat().st_size
            old.unlink()
            total -= size
            count -= 1
        except OSError:
            pass


def cover_for(src: Path) -> Path | None:
    """曲目文件 → 可直接 send_file 的封面路径；没有就 None。"""
    global _builds
    try:
        stat = src.stat()
    except OSError:
        return None
    folder = cover_dir()
    key = _key(src, stat)
    hit = _cached(folder, key)
    if hit is not None:
        return hit
    got = _extract(src)
    if got is None:
        return None
    blob, mime = _shrink(*got)
    ext = MIME_EXT.get(mime, DEFAULT_EXT)
    target = folder / f"{key}{ext}"
    try:
        folder.mkdir(parents=True, exist_ok=True)
        tmp = target.with_name(f".{target.name}.{os.getpid()}.tmp")
        tmp.write_bytes(blob)
        os.replace(tmp, target)
    except OSError as exc:
        logger.warning("封面缓存写入失败（回退原图直发）：%s", exc)
        return None
    _builds += 1
    if _builds % PRUNE_EVERY == 0:
        _prune(folder)
    return target