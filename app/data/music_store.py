"""读写 data/music.json：曲库索引 / 扫描目录 / 歌单。

独立成文件而非并进 garden.json：曲库和歌单会频繁写（重扫、加歌、拖动排序），
并进整库会每次触发 700KB 主库原子写 + .bak 快照轮转，把有价值的节点历史冲掉。
形状安全在这一层（类型不对回落默认），业务规则在 services/music_service.py。
"""

from __future__ import annotations

import logging
from pathlib import Path

from app.core.music_rules import (MAX_PLAYLISTS, MAX_TRACKS, VERSION,
                                  clean_history, clean_playlist,
                                  clean_settings, clean_track,
                                  default_data, ensure_favorite)
from app.data.json_store import atomic_write, load_json, quarantine_corrupt

logger = logging.getLogger(__name__)


def _clean_dirs(raw: dict) -> list[str]:
    return [str(d) for d in raw.get("dirs") or [] if isinstance(d, str) and d][:MAX_TRACKS]


def _clean_list(raw: dict, key: str, limit: int, fn) -> list[dict]:
    items = (raw.get(key) or [])[:limit]
    return [out for out in (fn(x) for x in items) if out is not None]


class MusicStore:
    def __init__(self, path: Path | str):
        self.path = Path(path)

    def read(self) -> dict:
        try:
            raw = load_json(self.path, None)
        except Exception as exc:                       # noqa: BLE001 - 坏 JSON 回落默认，不让音乐模块崩
            logger.warning("music.json 读取失败，按空曲库处理：%s", exc)
            quarantine_corrupt(self.path)              # 留证：否则下次 write 用空库覆盖原始损坏文件
            return default_data()
        if not isinstance(raw, dict):
            return default_data()
        return {
            "version": VERSION,
            "dirs": _clean_dirs(raw),
            "tracks": _clean_list(raw, "tracks", MAX_TRACKS, clean_track),
            "playlists": ensure_favorite(
                _clean_list(raw, "playlists", MAX_PLAYLISTS, clean_playlist)),
            "settings": clean_settings(raw.get("settings")),
            "history": clean_history(raw.get("history")),
        }

    def write(self, data: dict) -> None:
        atomic_write(self.path, data)
