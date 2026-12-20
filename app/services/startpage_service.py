"""起始页的业务规则：壁纸文件校验、列表上限、上传落盘。

存储层（startpage_store）只保证形状安全，这里回答「这个值能不能用」：
壁纸必须真实存在于 wallpapers 目录、站点地址必须是 http(s)、列表不能无限长。

纯口径（值域收敛、背景块校验、三者同步、导入解析）在
`app/core/startpage_rules.py` 与 `app/core/startpage_state.py`：services 之间
不许互相 import，而这些规则要被本文件的 update / import 与单测共用，只有下沉
core 才能既共用又可单测。本文件只剩「读一次 / 写一次 / 碰磁盘」。

壁纸目录由 bootstrap 注入（CONFIG["wallpapers_dir"]），服务不自己拼数据根路径——
与附件服务「root 只走构造参数」同一条口径。
"""

from __future__ import annotations

import logging
import os
import random
import shutil
import threading
import time
import uuid
from pathlib import Path

from app.config import CONFIG
from app.core import app_grid
from app.core import bookmark_rules as rules
from app.core import bookmark_ops
from app.core import bookmark_tree
from app.core import startpage_rules as page_rules
from app.core import startpage_state as page_state
from app.data import wallpaper_encode
from app.data.startpage_store import StartPageStore
from app.errors import INVALID_ARG, AppError

logger = logging.getLogger(__name__)

MAX_APPS = 60
MAX_BOOKMARKS = 1000              # 收藏上限。300 对重度使用太紧，本地 JSON 撑得住
MAX_FOLDERS = 60
MAX_BACKGROUNDS = 30
ICON_MAX = 500
GROUP_MAX = bookmark_tree.FOLDER_MAX   # 文件夹名上限，与 startpage_store.GROUP_MAX 对齐
# 图标盘额外收的字段：(字段名, 长度上限)。收藏的树形字段由 bookmark_tree 管。
APP_FIELDS = (("icon", ICON_MAX),)
LIMITS = {"max_items": MAX_BOOKMARKS, "group_max": GROUP_MAX,
          "folder_max": MAX_FOLDERS}


class StartPageService:
    def __init__(self, store: StartPageStore, wallpapers: Path | str,
                 shrink=None):
        self._store = store
        self._wallpapers = Path(wallpapers)
        # 视频转码是唯一会跑几十秒的写路径，单测用假函数替掉（签名 (src, dst)）
        self._shrink = shrink if shrink is not None else wallpaper_encode.compact
        self._rotation_lock = threading.Lock()
        self._did_rotate = False

    # ---------------- 读 / 写 ----------------
    def _image_suffixes(self):
        """图片后缀白名单。每次读 CONFIG，测试 patch 配置时才能生效。"""
        return CONFIG["startpage_image_suffixes"]

    def read(self, rotate: bool = False) -> dict:
        data = self._store.read()
        # 存储层只保证 x/y 是合法单格（非法就干脆不写）；这里补空位并解冲突，
        # 前端拿到的永远是互不重叠的干净摆位，老 slot 数据也在 normalize 里升级
        data["apps"] = app_grid.normalize(data["apps"])
        page_state.forget_missing(data["wallpaper"], self.file_for)
        page_state.forget_missing_backgrounds(data, self.file_for)
        if rotate:
            self._rotate_on_start(data)
        return self._with_rows(data)

    def _with_rows(self, data: dict) -> dict:
        # 工具栏收藏小窗还按扁平行工作：投影一份，不逼它改成树
        data["bookmarkRows"] = bookmark_tree.flatten(data["bookmarks"])
        return data

    def update(self, patch) -> dict:
        """只覆盖 patch 里出现的块；前端每次传完整数组，删除才有语义。"""
        if not isinstance(patch, dict):
            raise AppError(INVALID_ARG, "起始页配置必须是对象")
        data = self.read()
        suffixes = self._image_suffixes()
        changed: set[str] = set()
        if "backgrounds" in patch:
            data["backgrounds"] = page_rules.backgrounds_list(
                patch["backgrounds"], self.file_for, suffixes, MAX_BACKGROUNDS)
            changed.add("backgrounds")
        if "wallpaper" in patch:
            data["wallpaper"] = page_rules.wallpaper_block(
                patch["wallpaper"], self.file_for, suffixes)
            changed.add("wallpaper")
        if "rotation" in patch:
            data["rotation"] = page_rules.rotation_block(
                patch["rotation"], len(data["backgrounds"]))
            changed.add("rotation")
        page_state.sync_background_state(data, changed, self.file_for, suffixes)
        if "apps" in patch:
            try:
                data["apps"] = app_grid.clean_items(patch["apps"], MAX_APPS)
            except ValueError as exc:
                raise AppError(INVALID_ARG, str(exc)) from exc
        if "bookmarks" in patch:
            items = bookmark_tree.normalize(patch["bookmarks"], patch.get("groups", []))
            data["bookmarks"] = self._bookmarks(items, data["bookmarks"])
        if "groups" in patch:
            if not isinstance(patch["groups"], (list, tuple)):
                raise AppError(INVALID_ARG, "分组名单必须是数组")
            data["bookmarks"] = bookmark_tree.ensure_folders(
                data["bookmarks"], patch["groups"])
        self._check_tree(data["bookmarks"])
        return self._with_rows(self._store.write(data))

    def add_bookmark(self, raw) -> dict:
        """把当前页收进收藏夹；同一地址已在里面就报 duplicate，不追加第二条。

        为什么不复用 `update`：前端要先读一份、改完再整份写回，那个读-改-写窗口里
        起始页自己的保存（收藏面板正开着、另一个窗口在加图标）会被后写的覆盖掉。
        去重与追加都放服务层，一次读、一次写。判重口径在 core/bookmark_rules.py。
        """
        params = raw if isinstance(raw, dict) else {}
        item = rules.item(params)
        if item is None:
            raise AppError(INVALID_ARG, "收藏需要名称与 http(s) 网址")
        data = self.read()
        key = rules.url_key(item["url"])
        if bookmark_tree.find_icon(data["bookmarks"], key) is not None:
            return rules.added({"total": bookmark_tree.count(data["bookmarks"])}, False)
        if bookmark_tree.count(data["bookmarks"]) >= MAX_BOOKMARKS:
            raise AppError(INVALID_ARG, f"收藏最多 {MAX_BOOKMARKS} 个")
        node = {"id": "b" + uuid.uuid4().hex[:10], "type": bookmark_tree.ICON,
                "name": item["name"], "url": item["url"],
                "at": int(time.time() * 1000)}
        tree, error = bookmark_ops.add(data["bookmarks"], node, params)
        if error:
            raise AppError(INVALID_ARG, error)
        self._check_tree(tree)
        data["bookmarks"] = tree
        saved = self._store.write(data)
        return rules.added({"total": bookmark_tree.count(saved["bookmarks"])}, True)

    def update_bookmark(self, raw) -> dict:
        """改一条收藏的名称 / 分组；地址是身份，换地址等于另收一条。

        与 `add_bookmark` 同一条理由：前端不整份写回（一次读、一次写），否则收藏
        面板与内置浏览器面板同时开着时，后写的那份会把对方刚改的盖掉。找不到就回
        `updated=False` 而不是报错——另一窗口刚删掉这条时，前端刷一次就自愈。
        """
        params = raw if isinstance(raw, dict) else {}
        url = rules.text(params.get("url"), 2000)
        if not url:
            raise AppError(INVALID_ARG, "要改哪一条收藏？缺 url")
        key = rules.url_key(url)
        data = self.read()
        tree, changed, item, error = bookmark_ops.update(data["bookmarks"], key, params)
        if error:
            raise AppError(INVALID_ARG, error)
        if changed:
            self._check_tree(tree)
            data["bookmarks"] = tree
            data = self._store.write(data)
            item = bookmark_tree.find_icon(data["bookmarks"], key) or item
        return {"updated": changed, "item": item,
                "total": bookmark_tree.count(data["bookmarks"])}

    def remove_bookmark(self, raw) -> dict:
        """按地址删一条收藏；本来就不在也回 `removed=False`（幂等）。

        前端是乐观更新（先摘掉再发请求，失败回滚），重复调用不该报错——否则
        「另一窗口已经删了」会变成一条红色错误提示。
        """
        params = raw if isinstance(raw, dict) else {}
        url = rules.text(params.get("url"), 2000)
        if not url:
            raise AppError(INVALID_ARG, "要删哪一条收藏？缺 url")
        key = rules.url_key(url)
        data = self.read()
        tree, removed = bookmark_ops.remove(data["bookmarks"], [key])
        if removed:
            data["bookmarks"] = tree
            data = self._store.write(data)
        return {"removed": bool(removed),
                "total": bookmark_tree.count(data["bookmarks"])}

    def batch_bookmarks(self, raw) -> dict:
        """管理页的所有写操作走这一条：移动 / 批量删除 / 分组增删改名排序 / 重排。

        为什么要批处理：清 20 条不能发 20 个「一次读一次写」——20 次落盘、20 次
        `.bak` 轮转，中间任何一次失败都会留下半截状态。这里一次读、一次写，
        `changed=0` 时连写都不写。返回落盘后的完整列表，前端拿回来直接重画。
        """
        params = raw if isinstance(raw, dict) else {}
        data = self.read()
        result = bookmark_ops.batch(data["bookmarks"], params, LIMITS)
        if result["error"]:
            raise AppError(INVALID_ARG, result["error"])
        if result["changed"]:
            self._check_tree(result["bookmarks"])
            data["bookmarks"] = result["bookmarks"]
            data = self._store.write(data)
        out = {"bookmarks": data["bookmarks"], "groups": data["groups"],
               "changed": result["changed"]}
        if "folder" in result:
            out["folder"] = result["folder"]
        return out

    def import_config(self, raw) -> dict:
        """导入一份导出的配置：整包还原，形状先校验再落盘。

        与普通 `update` 的差别（整包还原、壁纸原件不跟配置走）都在
        `app/core/startpage_state.py::import_patch` 里，这里只做「解析 → 写回来」。
        """
        patch, missing = page_state.import_patch(raw, self.file_for,
                                                 self._image_suffixes())
        data = self.update(patch)
        return {**data,
                "missing_wallpaper": missing,
                "imported": {"apps": len(data["apps"]),
                             "bookmarks": bookmark_tree.count(data["bookmarks"]),
                             "backgrounds": len(data["backgrounds"])}}

    def _rotate_on_start(self, data: dict) -> None:
        """进程内只轮换一次：`read(rotate=True)` 常被前端连调两三次。

        选哪一张是纯计算（`app/core/startpage_state.py::next_rotation_index`），
        `random.choice` 由这里传进去——测试 patch 的正是本模块的这个名字。
        """
        with self._rotation_lock:
            if self._did_rotate:
                return
            self._did_rotate = True
            index = page_state.next_rotation_index(data, random.choice)
            if index is None or index == page_rules.find_index(
                    data["backgrounds"], data["wallpaper"]["file"]):
                return
            page_state.set_current(data, index)
            self._store.write(data)

    # ---------------- 壁纸文件 ----------------
    def file_for(self, name: str) -> Path | None:
        """只认单层文件名，且必须是 wallpapers 目录里的真实文件。

        同时充当 core 侧校验的 `exists` 回调：返回 Path 而不是布尔值，
        是因为校验完要取回文件名的规范形态。
        """
        text = str(name or "").strip()
        if not text or text != Path(text).name or text.startswith("."):
            return None
        path = self._wallpapers / text
        return path if path.is_file() else None

    def temp_path(self, suffix: str) -> Path:
        """上传临时文件直接落在壁纸目录里：同盘才能用 os.replace 原子换名。"""
        self._wallpapers.mkdir(parents=True, exist_ok=True)
        return self._wallpapers / f".upload-{uuid.uuid4().hex}{suffix}"

    def save_upload(self, temp: Path, name: str, progress=None) -> dict:
        """把临时文件收进壁纸目录，返回可写进配置的文件名与类型。

        视频先过一遍「自动转 1080p」（交给 `data/wallpaper_encode.compact`）：4K
        母版直接挂上去，WebView2 会一直解 4K，GPU 进程能顶到 800 MB 以上。转码
        失败不阻断上传，原片照收——最多费点电，不能让用户传不上壁纸。体积上限
        先按原片判，免得白跑几十秒转码再报「太大」。progress 是 HTTP 上传进度
        轮询的可选回调，透传给转码；测试与内部调用不传时保持旧的两参约定。
        """
        suffix = page_rules.suffix_of(name)
        if suffix not in CONFIG["startpage_wallpaper_suffixes"]:
            raise AppError(INVALID_ARG, "只支持图片或 mp4/webm 视频")
        if not temp.is_file():
            raise AppError(INVALID_ARG, "上传内容没有落盘")
        limit = int(CONFIG["startpage_wallpaper_max_mb"]) * 1024 * 1024
        if temp.stat().st_size > limit:
            raise AppError(INVALID_ARG,
                           f"壁纸不能超过 {CONFIG['startpage_wallpaper_max_mb']} MB")
        if suffix in (".mp4", ".webm"):
            if progress is None:
                temp = self._shrink(temp, self._wallpapers)
            else:
                temp = self._shrink(temp, self._wallpapers, progress)
            suffix = page_rules.suffix_of(temp.name)
        target = self._wallpapers / f"wp_{time.strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:8]}{suffix}"
        try:
            os.replace(temp, target)
        except OSError:
            shutil.move(str(temp), str(target))    # 跨盘兜底，通常是同一块盘
        try:
            self._prune_wallpapers(target.name)
        except Exception as exc:                   # noqa: BLE001 - 清理失败不阻断上传
            logger.warning("壁纸清理异常，不影响本次上传：%s", exc)
        return {"file": target.name,
                "kind": page_rules.kind_of(suffix, self._image_suffixes())}

    def _prune_wallpapers(self, fresh: str) -> int:
        """上传成功后淘汰旧壁纸，返回删掉的份数。

        保留集合 = 「startpage.json 背景列表引用的全部文件」+「最近 keep 份未引用文件」。
        刚落盘的 fresh 参与未引用排序，不额外占保护名额：前端 wallpaper.js
        是先上传、再另调 startpage_set 写引用，这一刻配置仍指向上一张；fresh
        的 mtime 最新，必然落在 top-keep 里。keep=0 时额外强留 fresh，
        否则本次上传的文件会被自己清掉。

        收集 / 选择 / 删除拆成模块级纯函数，这里只做编排与记日志。
        """
        keep = max(0, int(CONFIG["startpage_wallpaper_keep"]))
        days = max(0, int(CONFIG["startpage_wallpaper_keep_days"]))
        stored = self._store.read()
        referenced = {str(item.get("file") or "").strip()
                      for item in stored.get("backgrounds", [])}
        current = str(stored.get("wallpaper", {}).get("file") or "").strip()
        if current:
            referenced.add(current)
        stamps = _wallpaper_stamps(self._wallpapers, referenced)
        kept = _wallpaper_kept(stamps, keep, self._wallpapers / fresh)
        cutoff = (time.time() - days * 86400) * 1e9 if days > 0 else 0.0
        removed = _unlink_victims(stamps, kept, cutoff)
        if removed:
            logger.info("壁纸清理 %d 份（保留 %d 个引用 + 最近 %d 份）",
                        removed, len(referenced), keep)
        return removed

    # ---------------- 收藏树的小工具 ----------------
    def _bookmarks(self, items, old) -> list[dict]:
        """整份替换收藏时保住 `at`：老配置不带时间，不该把收藏时间抹成 0。

        新条目自带 `at` 就用它（导入的导出文件带时间）；没带的按地址去现有树里
        继承。地址也换了（等于另收一条）才落到 0。
        """
        stamps = {rules.url_key(row["url"]): row.get("at", 0)
                  for row in bookmark_tree.flatten(old)}
        bookmark_tree.fill_stamps(items, stamps)
        return items

    def _check_tree(self, tree) -> None:
        if bookmark_tree.count(tree) > MAX_BOOKMARKS:
            raise AppError(INVALID_ARG, f"收藏最多 {MAX_BOOKMARKS} 个")
        if bookmark_tree.count_folders(tree) > MAX_FOLDERS:
            raise AppError(INVALID_ARG, f"文件夹最多 {MAX_FOLDERS} 个")


# ---------------- 旧壁纸淘汰：收集 / 选择 / 删除 ----------------
def _wallpaper_stamps(folder: Path, referenced: set[str]) -> list[tuple[int, Path]]:
    """按 mtime 从新到旧列出「可被淘汰」的壁纸；全部引用与临时文件不在其中。"""
    if not folder.is_dir():
        return []
    suffixes = CONFIG["startpage_wallpaper_suffixes"]
    stamps: list[tuple[int, Path]] = []
    for path in folder.iterdir():
        if not _is_wallpaper_file(path, referenced, suffixes):
            continue
        try:
            stamps.append((path.stat().st_mtime_ns, path))
        except OSError:                       # 并发删除 / 文件被占用：这轮跳过
            continue
    stamps.sort(key=lambda pair: pair[0], reverse=True)
    return stamps


def _is_wallpaper_file(path: Path, referenced: set[str], suffixes) -> bool:
    """只认壁纸后缀白名单里的真实文件：临时文件、全部引用、目录一律不碰。"""
    if path.name.startswith(".") or path.name in referenced:
        return False
    if path.suffix.lower() not in suffixes:
        return False
    try:
        return path.is_file()
    except OSError:
        return False


def _wallpaper_kept(stamps, keep: int, fresh: Path) -> set[Path]:
    """最近 keep 份 + 刚落盘的 fresh（keep=0 时它也不能被自己清掉）。"""
    kept = {path for _, path in stamps[:keep]}
    kept.add(fresh)
    return kept


def _unlink_victims(stamps, kept: set[Path], cutoff: float) -> int:
    """删掉不在保留集合里的；cutoff>0 时门槛内的超量文件也不删。"""
    removed = 0
    for mtime_ns, path in stamps:
        if path in kept:
            continue
        if cutoff and mtime_ns >= cutoff:
            continue
        try:
            path.unlink()
            removed += 1
        except OSError as exc:
            logger.warning("壁纸清理失败：%s（%s）", path.name, exc)
    return removed
