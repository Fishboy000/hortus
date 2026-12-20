"""存量壁纸视频批量迁移到 1080p：保留原片，只把配置引用切到新文件。

只处理 `startpage.json` 当前壁纸与背景列表实际引用的 mp4/webm，按
`wallpaper_video.should_shrink` 判定，需要转码的产出 `<原名>_1080.mp4`；
原片一律保留。全部转码结束后重新读最新配置再统一原子写，期间用户改动不丢。
"""

from __future__ import annotations

import logging
import os
import threading
from pathlib import Path
from uuid import uuid4

from app.core import wallpaper_video as wv
from app.data import wallpaper_encode
from app.data.media_probe import probe_video

logger = logging.getLogger(__name__)
VIDEO_SUFFIXES = (".mp4", ".webm")
_LOCK = threading.Lock()


def _safe_file(folder: Path, name: str) -> Path | None:
    text = str(name or "").strip()
    if not text or text != Path(text).name or text.startswith("."):
        return None
    path = folder / text
    return path if path.is_file() else None


def _referenced_videos(data: dict) -> list[str]:
    names: list[str] = []
    wallpaper = data.get("wallpaper") if isinstance(data.get("wallpaper"), dict) else {}
    raw = [wallpaper.get("file")] + [
        item.get("file") for item in data.get("backgrounds", [])
        if isinstance(item, dict)
    ]
    for name in raw:
        text = str(name or "").strip()
        if text and text not in names and Path(text).suffix.lower() in VIDEO_SUFFIXES:
            names.append(text)
    return names


def _candidate_target(folder: Path, src: Path) -> Path:
    stem = src.stem
    if stem.endswith("_1080"):
        stem += "_opt"
    return folder / f"{stem}_1080.mp4"


def _unique_target(folder: Path, src: Path) -> Path:
    target = _candidate_target(folder, src)
    if not target.exists():
        return target
    base = target.stem[:-5] if target.stem.endswith("_1080") else target.stem
    seq = 2
    while (folder / f"{base}_1080_{seq}.mp4").exists():
        seq += 1
    return folder / f"{base}_1080_{seq}.mp4"


def _remove(path: Path) -> None:
    try:
        path.unlink(missing_ok=True)
    except OSError:
        pass


class WallpaperMigrator:
    """一次批量迁移的上下文：把 store / 目录 / 转码依赖收成属性，便于拆小函数。"""

    def __init__(self, store, folder, options: dict):
        self.store = store
        self.folder = Path(folder)
        opts = options if isinstance(options, dict) else {}
        self.dry_run = opts.get("dry_run") is True
        self.probe = opts.get("probe") or probe_video
        self.shrink = opts.get("shrink") or wallpaper_encode.shrink_video
        self.out = {"dry_run": self.dry_run, "scanned": 0, "converted": [],
                    "reused": [], "skipped": [], "failed": [],
                    "before_bytes": 0, "after_bytes": 0, "saved_bytes": 0}
        self.mapping: dict[str, str] = {}

    def run(self) -> dict:
        with _LOCK:
            for name in _referenced_videos(self.store.read()):
                self._handle(name)
            if self.mapping and not self.dry_run:
                self._apply_mapping()
                logger.info("存量壁纸迁移完成：%d 个引用，节省 %d 字节",
                            len(self.mapping), self.out["saved_bytes"])
        return self.out

    def _handle(self, name: str) -> None:
        self.out["scanned"] += 1
        src = _safe_file(self.folder, name)
        if src is None:
            self.out["skipped"].append({"file": name, "reason": "文件不存在，跳过"})
            return
        try:
            before = src.stat().st_size
            need, why = wv.should_shrink(self.probe(src))
        except Exception as exc:                   # noqa: BLE001
            self.out["skipped"].append({"file": name, "reason": f"探测失败：{exc}"})
            return
        if not need:
            self.out["skipped"].append({"file": name, "reason": why})
            return
        if self.dry_run:
            self._preview(name, src, (before, why))
            return
        target, note = self._encode_one(src, why)
        self._record(name, target, (before, note))

    def _preview(self, name: str, src: Path, meta: tuple[int, str]) -> None:
        before, why = meta
        reusable = self._reusable_target(src)
        to_name = (reusable or _candidate_target(self.folder, src)).name
        self.out["converted"].append({"from": name, "to": to_name, "before": before,
                                      "after": before,
                                      "note": why + "（预览，未修改）"})

    def _reusable_target(self, src: Path) -> Path | None:
        """已有同名 1080p 产物且确实更小、探测已达标时直接复用，不再重复转码。"""
        if src.stem.endswith("_1080"):
            return None
        target = _candidate_target(self.folder, src)
        if target == src or not target.is_file():
            return None
        try:
            if target.stat().st_size >= src.stat().st_size:
                return None
            need, _why = wv.should_shrink(self.probe(target))
            return None if need else target
        except Exception:                          # noqa: BLE001 - 复用失败就重新转
            return None

    def _encode_one(self, src: Path, why: str) -> tuple[Path | None, str]:
        """转码并原子落成 1080p 文件名；失败返回 (None, 原因)，不碰原片。"""
        reusable = self._reusable_target(src)
        if reusable is not None:
            return reusable, "复用已有 1080p 产物"
        tmp = self.folder / f".migrate-{uuid4().hex}.mp4"
        ok, note = self._try_shrink(src, tmp)
        if not ok:
            _remove(tmp)
            return None, note or "转码失败"
        try:
            if not (tmp.is_file() and 0 < tmp.stat().st_size < src.stat().st_size):
                _remove(tmp)
                return None, "转码产物没有更小，保留原片"
            target = _unique_target(self.folder, src)
            os.replace(tmp, target)
        except OSError as exc:
            _remove(tmp)
            return None, f"落盘失败：{exc}"
        return target, why

    def _try_shrink(self, src: Path, tmp: Path) -> tuple[bool, str]:
        try:
            return self.shrink(src, tmp)
        except Exception as exc:                   # noqa: BLE001 - 转码异常不阻断批量
            return False, str(exc)

    def _record(self, name: str, target: Path | None, meta: tuple[int, str]) -> None:
        before, note = meta
        if target is None:
            self.out["failed"].append({"file": name, "reason": note})
            return
        self.mapping[name] = target.name
        try:
            after = target.stat().st_size
        except OSError:
            after = 0
        item = {"from": name, "to": target.name, "before": before,
                "after": after, "note": note}
        bucket = "reused" if note == "复用已有 1080p 产物" else "converted"
        self.out[bucket].append(item)
        self.out["before_bytes"] += before
        self.out["after_bytes"] += after
        self.out["saved_bytes"] += max(0, before - after)

    def _apply_mapping(self) -> None:
        """在最新配置上换引用：不碰用户转码期间改的名称 / 顺序 / 其它字段。"""
        data = self.store.read()
        wall = data.get("wallpaper")
        if isinstance(wall, dict) and wall.get("file") in self.mapping:
            wall["file"] = self.mapping[wall["file"]]
        for item in data.get("backgrounds", []):
            if isinstance(item, dict) and item.get("file") in self.mapping:
                item["file"] = self.mapping[item["file"]]
        self.store.write(data)


def migrate_wallpapers(store, folder: Path | str, options: dict | None = None) -> dict:
    """批量迁移起始页引用的存量视频；options: dry_run / probe / shrink。"""
    return WallpaperMigrator(store, folder, options or {}).run()