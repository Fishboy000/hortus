"""起始页的背景状态机与导入解析（纯函数）。

三件事放在一起，是因为它们共用同一套「当前背景 / 轮换游标 / 背景列表」三者的
同步规则，拆开就要来回传同一组字段：

1. `sync_background_state`：改过背景、壁纸或轮换设置之后，把三者对齐；
2. `next_rotation_index`：按开启 / 模式 / 当前项算出下一张，随机档由调用方
   传入 `pick`（services 侧传 `random.choice`，测试仍能 patch 到它）；
3. `import_patch`：把导出文件解析成 `update()` 的 patch，文件缺失只标记不抛错。

不碰磁盘：文件存在性走 `exists` 回调，与 `startpage_rules` 同一口径。
"""

from __future__ import annotations

from app.core.startpage_rules import background_block, find_index
from app.errors import INVALID_ARG, AppError


# ---------------- 三者同步 ----------------
def set_current(data: dict, index: int) -> None:
    """把第 index 个背景设为当前壁纸，同时把轮换游标停在它上面。"""
    item = data["backgrounds"][index]
    data["wallpaper"] = {"file": item["file"], "kind": item["kind"],
                         "dim": item["dim"], "blur": item["blur"],
                         "ink": item["ink"]}
    data["rotation"]["cursor"] = index


def _clear_wallpaper(data: dict) -> None:
    """没有可用背景时回落纯色，保留用户调过的浓度 / 模糊 / 配色。"""
    wallpaper = data["wallpaper"]
    data["wallpaper"] = {"file": "", "kind": "none",
                         "dim": wallpaper["dim"], "blur": wallpaper["blur"],
                         "ink": wallpaper["ink"]}
    data["rotation"]["cursor"] = -1


def sync_background_state(data: dict, changed, exists, image_suffixes) -> None:
    """`changed` 是本轮 patch 出现过的块名集合（backgrounds / wallpaper / rotation）。

    三块都没动就直接返回——这是 `update` 每次都要走的一步，不该为没改的东西
    做一次全量对齐。
    """
    if not changed:
        return
    if "wallpaper" in changed:
        _sync_by_wallpaper(data, exists, image_suffixes)
        return
    _sync_by_selection(data, "rotation" in changed)


def _sync_by_wallpaper(data: dict, exists, image_suffixes) -> None:
    """换了壁纸：背景列表里没有它就补一条，有它就把外观字段刷成新值，游标跟着走。"""
    wallpaper = data["wallpaper"]
    if not wallpaper["file"]:
        data["rotation"]["cursor"] = -1
        return
    index = find_index(data["backgrounds"], wallpaper["file"])
    if index < 0:
        backgrounds = data["backgrounds"]
        backgrounds.append(background_block({**wallpaper, "name": wallpaper["file"]},
                                            exists, image_suffixes))
        index = len(backgrounds) - 1
    else:
        data["backgrounds"][index].update({"kind": wallpaper["kind"],
                                          "dim": wallpaper["dim"],
                                          "blur": wallpaper["blur"],
                                          "ink": wallpaper["ink"]})
    data["rotation"]["cursor"] = index


def _sync_by_selection(data: dict, rotation_changed: bool) -> None:
    """没换壁纸、只改了背景列表或轮换设置：让当前项与游标在现有列表里重新落位。"""
    backgrounds = data["backgrounds"]
    index = find_index(backgrounds, data["wallpaper"]["file"])
    if index < 0:
        if not data["wallpaper"]["file"]:
            data["rotation"]["cursor"] = -1
            return
        index = 0 if backgrounds else -1
    cursor = data["rotation"].get("cursor")
    if (rotation_changed and isinstance(cursor, int) and not isinstance(cursor, bool)
            and 0 <= cursor < len(backgrounds)):
        index = cursor
    if index >= len(backgrounds):
        # 列表比游标短（删了背景 / 导入了一份更短的列表）时，沿到最后一张，
        # 不能拿旧下标去 set_current，否则列表页直接 IndexError。
        index = len(backgrounds) - 1
    if index >= 0:
        set_current(data, index)
    else:
        _clear_wallpaper(data)


def next_rotation_index(data: dict, pick) -> int | None:
    """启动轮换的下一张：不开启 / 不足两张返回 None，其余返回目标下标。

    随机档排除当前项再由 `pick` 选——`pick` 由调用方传，测试才能继续
    patch `random.choice`，不会因为函数搬进 core 而让断言落到空处。
    """
    rotation = data["rotation"]
    backgrounds = data["backgrounds"]
    if not rotation["enabled"] or len(backgrounds) < 2:
        return None
    current = find_index(backgrounds, data["wallpaper"]["file"])
    if rotation["mode"] == "random":
        choices = [i for i in range(len(backgrounds)) if i != current]
        return pick(choices) if choices else None
    return (current + 1) % len(backgrounds) if current >= 0 else 0


# ---------------- 文件不见了 ----------------
def forget_missing(wallpaper: dict, exists) -> None:
    """用户把壁纸文件删了：配置回落纯色背景，不报错。"""
    if wallpaper.get("file") and exists(wallpaper["file"]) is None:
        wallpaper.update({"file": "", "kind": "none"})


def forget_missing_backgrounds(data: dict, exists) -> None:
    """整份背景列表里挑出仍存在的那些；当前项被删就一起回落并把游标重算。"""
    backgrounds = data["backgrounds"]
    wallpaper = data["wallpaper"]
    kept = [item for item in backgrounds
            if item.get("file") and exists(item["file"]) is not None]
    if len(kept) == len(backgrounds):
        return
    backgrounds[:] = kept
    if wallpaper.get("file") and find_index(backgrounds, wallpaper["file"]) < 0:
        wallpaper.update({"file": "", "kind": "none"})
    data["rotation"]["cursor"] = find_index(backgrounds, wallpaper.get("file", ""))


# ---------------- 配置导入 ----------------
def import_patch(raw, exists, image_suffixes) -> tuple[dict, bool]:
    """把导出的配置解析成 `update()` 的 patch；返回 (patch, 是否缺壁纸原件)。

    与普通 update 的两处差别都体现在这里：
    - apps / bookmarks 必须是数组，缺块当空数组（整包还原，不继承旧数据）；
    - 壁纸原件不跟着配置走，文件不在也只标记 `missing`，不报错。
    """
    if not isinstance(raw, dict):
        raise AppError(INVALID_ARG, "配置文件必须是对象")
    apps = _seq(raw.get("apps", []), "图标与收藏必须是数组")
    bookmarks = _seq(raw.get("bookmarks", []), "图标与收藏必须是数组")
    groups = _seq(raw.get("groups", []), "分组名单必须是数组")
    wall = _optional_map(raw.get("wallpaper"), "壁纸配置必须是对象")
    raw_backgrounds = _optional_seq(raw.get("backgrounds"), "背景列表必须是数组")
    raw_rotation = _optional_map(raw.get("rotation"), "轮换设置必须是对象")

    patch: dict = {"apps": apps, "bookmarks": bookmarks, "groups": list(groups)}
    missing, imported_wall = _import_wallpaper(wall, exists)
    if imported_wall is not None:
        patch["wallpaper"] = imported_wall
    if raw_backgrounds is not None:
        items, bg_missing = _import_backgrounds(raw_backgrounds, exists)
        patch["backgrounds"] = items
        missing = missing or bg_missing
    elif imported_wall is not None:
        patch["backgrounds"] = [imported_wall] if imported_wall.get("file") else []
    if raw_rotation is not None:
        patch["rotation"] = raw_rotation
    return patch, missing


def _import_wallpaper(wall, exists) -> tuple[bool, dict | None]:
    """壁纸原件不在就回落纯色；返回 (是否缺失, 要写进 patch 的壁纸块)。"""
    if wall is None:
        return False, None
    value = dict(wall)
    name = str(value.get("file") or "").strip()
    if not name or exists(name) is not None:
        return False, value
    value["file"], value["kind"] = "", "none"
    return True, value


def _import_backgrounds(items, exists) -> tuple[list[dict], bool]:
    """逐条收下，文件不在的跳过并记一次缺失；条目不是对象直接拒绝。"""
    out: list[dict] = []
    missing = False
    for item in items:
        if not isinstance(item, dict):
            raise AppError(INVALID_ARG, "背景条目必须是对象")
        name = str(item.get("file") or "").strip()
        if name and exists(name) is None:
            missing = True
            continue
        if name:
            out.append(item)
    return out, missing


def _seq(value, message):
    if not isinstance(value, (list, tuple)):
        raise AppError(INVALID_ARG, message)
    return value


def _optional_seq(value, message):
    return None if value is None else _seq(value, message)


def _map(value, message):
    if not isinstance(value, dict):
        raise AppError(INVALID_ARG, message)
    return value


def _optional_map(value, message):
    return None if value is None else _map(value, message)
