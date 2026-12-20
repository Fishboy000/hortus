"""音乐设置的读写：下载位置 / 每页条数 / 入库命名。

单独一层是因为「下载位置必须能被扫描到」这条规则读和写都要用：写时把它补进
音乐目录，读时给选目录对话框当起点。塞回 MusicService 会把那个类撑成第二个职责。
"""

from __future__ import annotations

from pathlib import Path

from app.core.music_rules import SETTING_KEYS, clean_settings
from app.errors import invalid_arg


def read(store) -> dict:
    return store.read()["settings"]


def save(store, params: dict) -> dict:
    """白名单写入。下载位置必须存在，且要能被扫描到——否则下下来的歌曲库看不见。

    校验失败时抛错，transaction 不落盘（半截设置写进去比不写更难查）。
    """
    patch = {k: params[k] for k in SETTING_KEYS if k in params}
    with store.transaction() as data:
        saved = clean_settings({**data["settings"], **patch})
        target = saved["download_dir"]
        if target and not _dir_exists(target):
            raise invalid_arg("这个下载位置不存在，先建好文件夹再设")
        added = ""
        if target and not covered(target, data["dirs"]):
            data["dirs"].append(target)    # 补进音乐目录，入库后 rescan 才收录得到
            added = target
        data["settings"] = saved
    return {"settings": saved, "added_dir": added}


def pick_initial(store, preferred: str = "") -> str:
    """选目录对话框的起点：显式值 > 下载位置设置 > 第一个存在的曲库目录。

    三个都失效时返回空串，让系统对话框回到自己上次的位置。
    """
    data = store.read()
    for raw in (str(preferred or ""), str(data["settings"].get("download_dir") or "")):
        if raw and _dir_exists(raw):
            return raw
    for raw in data["dirs"]:
        if _dir_exists(raw):
            return raw
    return ""


def covered(target: str, dirs: list[str]) -> bool:
    """target 是否已被某个扫描目录覆盖（本身或它的子目录）。"""
    try:
        path = Path(target)
    except (OSError, ValueError):
        return False
    for raw in dirs:
        try:
            path.relative_to(Path(raw))    # 不同盘符会 ValueError，正好当作不覆盖
            return True
        except (ValueError, OSError):
            continue
    return False


def _dir_exists(raw: str) -> bool:
    try:
        return Path(raw).is_dir()
    except (OSError, ValueError, RuntimeError):
        return False
