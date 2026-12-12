"""起始页的纯口径：值域收敛、壁纸 / 背景块校验、轮换参数。

为什么在 core 而不在 `services/startpage_service.py`：项目契约 R3 禁止 services
之间互相 import，而起始页的校验既被 `update` 与 `import_config` 共用，又要能被
单测直接钉住。这里只做「输入 → 值 / 抛错」，不碰磁盘：文件是否存在由调用方以
`exists` 回调传入（services 侧传 `StartPageService.file_for`），于是同一套口径
既能判真实文件，也能在测试里喂假目录。

错误码与文案与原实现逐字一致——搬家的目的只是分开「算」与「存」，不是改行为。
"""

from __future__ import annotations

import hashlib
import math
from pathlib import Path

from app.errors import INVALID_ARG, AppError

DEFAULT_DIM = 0.35
DEFAULT_BLUR = 0
DIM_MAX = 0.85
BLUR_MAX = 40
INK_MODES = ("auto", "light", "dark")     # 文字配色：自动按亮度 / 锁定浅色 / 锁定深色
ROTATION_MODES = ("sequence", "random")
WALLPAPER_KINDS = ("none", "image", "video")

BACKGROUND_NAME_MAX = 80
BACKGROUND_ID_MAX = 64


# ---------------- 值域与身份 ----------------
def suffix_of(name: str) -> str:
    """文件名的后缀（小写）。只认扩展名，不做路径解析。"""
    return Path(str(name or "")).suffix.lower()


def kind_of(suffix: str, image_suffixes) -> str:
    """后缀白名单里的图片算 image，其余（含 mp4/webm）算 video。"""
    return "image" if suffix in image_suffixes else "video"


def background_id(file_name: str) -> str:
    """背景身份：由文件名派生。同一文件重复出现在列表里时 id 会撞上，由调用方查重拒掉。"""
    return "bg_" + hashlib.sha1(file_name.encode("utf-8")).hexdigest()[:12]


def find_index(backgrounds: list[dict], file_name: str) -> int:
    """按文件名找回背景下标；不在列表里返回 -1（不抛错，调用方按语义分支）。"""
    for index, item in enumerate(backgrounds):
        if item["file"] == file_name:
            return index
    return -1


def dim_of(raw) -> float:
    """遮罩浓度：坏值落默认，超界夹进 0..0.85。"""
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return DEFAULT_DIM
    # JSON 里的 NaN 能过 float()，再 min/max 会把 NaN 原样带进样式；
    # Infinity 仍按「超界」夹到两端。
    if math.isnan(value):
        return DEFAULT_DIM
    return min(max(value, 0.0), DIM_MAX)


def blur_of(raw) -> int:
    """模糊半径：坏值落 0，超界夹进 0..40。"""
    try:
        value = int(raw)
    except (TypeError, ValueError, OverflowError):
        return DEFAULT_BLUR
    return min(max(value, 0), BLUR_MAX)


def ink_of(raw) -> str:
    """文字配色：只认白名单，其余一律 auto。"""
    return raw if raw in INK_MODES else "auto"


# ---------------- 块校验 ----------------
def wallpaper_block(raw, exists, image_suffixes) -> dict:
    """壁纸块的收敛与校验。

    空文件名是合法的「纯色背景」；非空时必须是 `exists` 认得的真实文件。
    `exists` 返回 Path 或 None——返回 Path 是为了取回文件名的规范形态。
    """
    if not isinstance(raw, dict):
        raise AppError(INVALID_ARG, "壁纸配置必须是对象")
    name = str(raw.get("file") or "").strip()
    if not name:
        return {"file": "", "kind": "none", "dim": dim_of(raw.get("dim")),
                "blur": blur_of(raw.get("blur")), "ink": ink_of(raw.get("ink"))}
    path = exists(name)
    if path is None:
        raise AppError(INVALID_ARG, "壁纸文件不存在，请重新选择")
    return {"file": path.name, "kind": kind_of(suffix_of(path.name), image_suffixes),
            "dim": dim_of(raw.get("dim")), "blur": blur_of(raw.get("blur")),
            "ink": ink_of(raw.get("ink"))}


def background_block(raw, exists, image_suffixes) -> dict:
    """背景条目 = 壁纸块 + id / 名称。壁纸块校验原样复用，所以非法值一样会抛。"""
    wall = wallpaper_block(raw, exists, image_suffixes)
    if not wall["file"]:
        raise AppError(INVALID_ARG, "背景缺少文件")
    name = str(raw.get("name") or wall["file"]).strip()[:BACKGROUND_NAME_MAX]
    ident = str(raw.get("id") or "").strip()[:BACKGROUND_ID_MAX]
    return {"id": ident or background_id(wall["file"]),
            "file": wall["file"], "kind": wall["kind"], "name": name,
            "dim": wall["dim"], "blur": wall["blur"], "ink": wall["ink"]}


def backgrounds_list(raw, exists, image_suffixes, max_items) -> list[dict]:
    """整份背景列表：逐条校验 + 文件 / id 去重 + 上限。"""
    if not isinstance(raw, (list, tuple)):
        raise AppError(INVALID_ARG, "背景列表必须是数组")
    if len(raw) > max_items:
        raise AppError(INVALID_ARG, f"背景最多 {max_items} 个")
    out: list[dict] = []
    seen_files: set[str] = set()
    seen_ids: set[str] = set()
    for item in raw:
        background = background_block(item, exists, image_suffixes)
        if background["file"] in seen_files or background["id"] in seen_ids:
            raise AppError(INVALID_ARG, "背景列表包含重复项")
        seen_files.add(background["file"])
        seen_ids.add(background["id"])
        out.append(background)
    return out


def rotation_block(raw, count: int) -> dict:
    """轮换参数：模式走白名单，游标夹进 -1..count-1（-1 = 没有当前项）。"""
    if not isinstance(raw, dict):
        raise AppError(INVALID_ARG, "轮换设置必须是对象")
    mode = raw.get("mode", "sequence")
    if mode not in ROTATION_MODES:
        raise AppError(INVALID_ARG, "轮换方式只能是按顺序或随机")
    try:
        cursor = int(raw.get("cursor", -1))
    except (TypeError, ValueError, OverflowError):
        cursor = -1
    return {"enabled": raw.get("enabled") is True, "mode": mode,
            "cursor": min(max(cursor, -1), max(-1, count - 1))}
