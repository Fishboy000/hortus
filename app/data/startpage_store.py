"""浏览器起始页的数据：`data/startpage.json`。

为什么不并进 `garden.json` 或 `settings`（与 quicknote_store 同一条理由）：
1. 壁纸、图标、收藏夹是用户内容，丢了要重写；独立文件才能单独留 `.bak`、单独恢复。
2. 拖动图标、增删站点会频繁写盘；并进整库会连带全部节点做一次原子写与快照轮转。
3. 文件损坏只该退回空起始页，不牵连主题、快捷键等主设置。

形状（version 固定 1，树形是 2026-11-16 起的口径）：
    {
      "version": 1,
      "wallpaper": {"file": "", "kind": "none", "dim": 0.35, "blur": 0},
      "backgrounds": [
        {"id": "bg_…", "file": "wp.jpg", "kind": "image", "name": "wp.jpg",
         "dim": 0.35, "blur": 0, "ink": "auto"}
      ],
      "rotation": {"enabled": false, "mode": "sequence", "cursor": 0},
      "apps":      [{"id": "…", "name": "…", "url": "…", "icon": "", "x": 0, "y": 0}],
      "bookmarks": [
        {"id": "f1", "type": "folder", "name": "工作", "children": [
          {"id": "b1", "type": "icon", "name": "MDN", "url": "https://…", "at": 0}
        ]}
      ]
    }

`bookmarks` 的根层同时放文件夹和站点条目，文件夹项带 children（最多三层）。
老文件里的 `bookmarks[].group` 与顶层 `groups` 名单由 `bookmark_tree.normalize`
在读取时迁移成同名文件夹；写回时只写树，不再写 `groups`。

`bookmarks[].at` 是收藏时间（毫秒），0 表示不知道（老数据）。它只用于排序与显示，
不参与判重。图标（apps）与收藏共用 `_clean_bookmark` 基座，但收藏的树形清洗在
app/core/bookmark_tree.py。

这一层只做形状安全：类型不对的字段一律回落默认，未知键原样保留（以后版本
加的字段，旧版读写一轮不能把它抹掉）。「文件是否真的存在」「地址是否合法」
这类业务判断在 services/startpage_service.py。
"""

from __future__ import annotations

import hashlib
import math
import threading
from pathlib import Path

from app.data.json_store import atomic_write, load_json, quarantine_corrupt
from app.core import app_grid
from app.core import bookmark_tree
from app.core.startpage_rules import (
    DEFAULT_BLUR, DEFAULT_DIM, INK_MODES, ROTATION_MODES, WALLPAPER_KINDS,
    background_id as _background_id,
)

VERSION = 1
NAME_MAX = 80
URL_MAX = 2000
ICON_MAX = 500
GROUP_MAX = bookmark_tree.FOLDER_MAX   # 文件夹名上限，与 services/startpage_service 对齐
_KNOWN = {"version", "wallpaper", "backgrounds", "rotation", "apps", "bookmarks", "groups"}


class StartPageStore:
    def __init__(self, path: Path | str):
        self._path = Path(path)
        self._lock = threading.RLock()

    def read(self) -> dict:
        return _view(self._load())

    def write(self, data: dict) -> dict:
        """整包写入（services 已经把完整三块拼好），保留未知键。"""
        with self._lock:
            out = dict(_extra(self._load()))
            out["version"] = VERSION
            out["wallpaper"] = _clean_wallpaper(data.get("wallpaper"))
            out["backgrounds"] = _clean_backgrounds(data.get("backgrounds"))
            out["rotation"] = _clean_rotation(data.get("rotation"),
                                               len(out["backgrounds"]))
            out["apps"] = _clean_list(data.get("apps"), _clean_app)
            out["bookmarks"] = _clean_bookmarks(data.get("bookmarks"), ())
            atomic_write(self._path, out, backup_keep=3)
        return _view(out)

    def _load(self):
        with self._lock:
            try:
                return load_json(self._path, default=None)
            except Exception:                      # noqa: BLE001 - 起始页坏了不该白屏
                quarantine_corrupt(self._path)     # 留证，免得回落空配置后被 write 覆盖
                return None


def _view(raw) -> dict:
    data = raw if isinstance(raw, dict) else {}
    bookmarks = _clean_bookmarks(data.get("bookmarks"), data.get("groups"))
    wallpaper = _clean_wallpaper(data.get("wallpaper"))
    backgrounds = _align_backgrounds(wallpaper,
                                     _clean_backgrounds(data.get("backgrounds")))
    rotation = _cursor_for(_clean_rotation(data.get("rotation"), len(backgrounds)),
                           wallpaper, backgrounds)
    return {
        "version": VERSION,
        "wallpaper": wallpaper,
        "backgrounds": backgrounds,
        "rotation": rotation,
        "apps": _clean_list(data.get("apps"), _clean_app),
        "bookmarks": bookmarks,
        "groups": bookmark_tree.tops(bookmarks),
    }


def _align_backgrounds(wallpaper: dict, backgrounds: list[dict]) -> list[dict]:
    """当前壁纸必须出现在背景列表里：列表空就补一条，有列表但缺它就插到最前。

    老配置只有 wallpaper 没有 backgrounds，不补这一步的话轮换和抽屉都看不到
    正在用的那张。没设壁纸时原样返回，不凭空造背景。
    """
    if not wallpaper["file"]:
        return backgrounds
    if not backgrounds:
        return [_background_from_wallpaper(wallpaper)]
    if _index_of_file(backgrounds, wallpaper["file"]) < 0:
        backgrounds.insert(0, _background_from_wallpaper(wallpaper))
    return backgrounds


def _cursor_for(rotation: dict, wallpaper: dict, backgrounds: list[dict]) -> dict:
    """游标还没落位（-1，老配置没存过）时，按当前壁纸找回它的下标。"""
    if rotation["cursor"] < 0 and wallpaper["file"]:
        rotation["cursor"] = _index_of_file(backgrounds, wallpaper["file"])
    return rotation


def _index_of_file(backgrounds: list[dict], file_name: str) -> int:
    for index, item in enumerate(backgrounds):
        if item["file"] == file_name:
            return index
    return -1


def _extra(raw) -> dict:
    data = raw if isinstance(raw, dict) else {}
    return {k: v for k, v in data.items() if k not in _KNOWN}


def _clean_wallpaper(raw) -> dict:
    data = raw if isinstance(raw, dict) else {}
    name = _basename(data.get("file"))
    kind = data.get("kind") if data.get("kind") in WALLPAPER_KINDS else ""
    if not name:
        kind = "none"
    return {
        "file": name,
        "kind": kind or "image",
        "dim": _clamp_float(data.get("dim"), 0.0, 0.85, DEFAULT_DIM),
        "blur": _clamp_int(data.get("blur"), 0, 40, DEFAULT_BLUR),
        "ink": data.get("ink") if data.get("ink") in INK_MODES else "auto",
    }


def _clean_backgrounds(raw) -> list[dict]:
    if not isinstance(raw, (list, tuple)):
        return []
    out: list[dict] = []
    seen_files: set[str] = set()
    seen_ids: set[str] = set()
    for item in raw:
        cleaned = _clean_background(item)
        if cleaned is None or cleaned["file"] in seen_files or cleaned["id"] in seen_ids:
            continue
        seen_files.add(cleaned["file"])
        seen_ids.add(cleaned["id"])
        out.append(cleaned)
    return out


def _clean_background(item) -> dict | None:
    if not isinstance(item, dict):
        return None
    file_name = _basename(item.get("file"))
    if not file_name:
        return None
    kind = item.get("kind") if item.get("kind") in ("image", "video") else "image"
    return {
        "id": _text(item.get("id"), 64) or _background_id(file_name),
        "file": file_name,
        "kind": kind,
        "name": _text(item.get("name"), NAME_MAX) or file_name,
        "dim": _clamp_float(item.get("dim"), 0.0, 0.85, DEFAULT_DIM),
        "blur": _clamp_int(item.get("blur"), 0, 40, DEFAULT_BLUR),
        "ink": item.get("ink") if item.get("ink") in INK_MODES else "auto",
    }


def _background_from_wallpaper(wallpaper: dict) -> dict:
    file_name = wallpaper["file"]
    return {"id": _background_id(file_name), "file": file_name,
            "kind": wallpaper["kind"], "name": file_name,
            "dim": wallpaper["dim"], "blur": wallpaper["blur"],
            "ink": wallpaper["ink"]}


def _clean_rotation(raw, count: int) -> dict:
    data = raw if isinstance(raw, dict) else {}
    mode = data.get("mode") if data.get("mode") in ROTATION_MODES else "sequence"
    cursor = _clamp_int(data.get("cursor"), -1, max(-1, count - 1), -1)
    return {"enabled": data.get("enabled") is True, "mode": mode,
            "cursor": cursor}


def _clean_list(raw, cleaner) -> list[dict]:
    if not isinstance(raw, (list, tuple)):
        return []
    out: list[dict] = []
    seen: set[str] = set()
    for item in raw:
        cleaned = cleaner(item)
        if cleaned is None or cleaned["id"] in seen:
            continue
        seen.add(cleaned["id"])
        out.append(cleaned)
    return out


def _clean_app(item) -> dict | None:
    base = _clean_bookmark(item)
    if base is None:
        return None
    base["icon"] = _text(item.get("icon"), ICON_MAX)
    base["iconType"] = item.get("iconType") if item.get("iconType") in app_grid.ICON_MODES else "auto"
    base["bg"] = _color(item.get("bg"))
    cell = app_grid.cell_of(item)
    if cell is None:
        slot = _slot(item.get("slot"))          # 老数据：slot → x/y，之后不再写回
        if slot >= 0:
            cell = (slot % app_grid.COLS, slot // app_grid.COLS)
    if cell is not None:
        base["x"], base["y"] = cell
    return base


def _color(raw) -> str:
    """只认 #rgb / #rrggbb；其余当空串，前端用默认底色。"""
    text = _text(raw, 9)
    if not text.startswith("#") or len(text) not in (4, 7):
        return ""
    return text if all(c in "0123456789abcdefABCDEF" for c in text[1:]) else ""


def _slot(raw) -> int:
    """图标格子的序号：只透传非负整数，其余折成 -1（= 待安放）。

    「-1 之后补哪个空位、重复怎么办」是业务规则（app_slots.assign），这里只保证
    存进 startpage.json 的一定是 int，别让字符串或小数混进数据。
    """
    if isinstance(raw, bool) or raw is None:
        return -1
    try:
        value = int(raw)
    except (TypeError, ValueError, OverflowError):
        return -1
    return value if value >= 0 else -1


def _clean_bookmark(item) -> dict | None:
    if not isinstance(item, dict):
        return None
    name = _text(item.get("name"), NAME_MAX)
    url = _text(item.get("url"), URL_MAX)
    if not name or not url:
        return None
    return {"id": _id_of(item, url), "name": name, "url": url}


def _clean_bookmarks(raw, groups) -> list[dict]:
    """树形收藏：迁移老 group / 顶层 groups、清洗形状、去重 id 都在纯函数层。"""
    return bookmark_tree.normalize(raw, groups)


def _id_of(item: dict, seed: str) -> str:
    given = _text(item.get("id"), 64)
    return given or hashlib.sha1(seed.encode("utf-8")).hexdigest()[:12]


def _basename(raw) -> str:
    """只留单层文件名：`..\\x` / `a/b` 这类一律折成最后一段或空串。"""
    text = _text(raw, 200)
    if not text:
        return ""
    return Path(text).name if Path(text).name not in (".", "..") else ""


def _text(raw, limit: int) -> str:
    if raw is None:
        return ""
    return str(raw).strip()[:limit]


def _clamp_float(raw, low: float, high: float, default: float) -> float:
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return default
    if math.isnan(value):                 # JSON 的 NaN 能过 float()，不能原样写回样式
        return default
    return min(max(value, low), high)


def _clamp_int(raw, low: int, high: int, default: int) -> int:
    try:
        value = int(raw)
    except (TypeError, ValueError, OverflowError):
        return default
    return min(max(value, low), high)
