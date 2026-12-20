"""附件磁盘读写：扫盘指纹、移动 / 复制 / 回收站、派生索引读写。

data 层职责（`docs/02-架构与分层.md`）：只管把文件安全地读写出来，
不判断「该不该搬」（那是 service 的事）。所有函数都以 Path 为边界。
"""

from __future__ import annotations

import ctypes
import logging
import os
import sys
import threading
from datetime import datetime
from pathlib import Path

from app.core import canvas_paths, canvas_ref
from app.core.attachment import dup_tag, normalize_rel
from app.data.filecopy import copy_any
from app.data.json_store import atomic_text_write, atomic_write, load_json
from app.errors import ATTACHMENT_NOT_FOUND, STORE_FAILED, AppError

logger = logging.getLogger(__name__)
STAMP = "%Y%m%d_%H%M%S"
# 归档目录的侧车：记下「这份归档原本是哪条节点路径」，恢复时才能认领得准。
ARCHIVE_META = ".garden-archive.json"
# 「选落点 + 落盘」的临界区，只给 place_unique 用（原因见它的 docstring）。
_place_guard = threading.RLock()


# ---------------------------------------------------------------- 指纹与扫盘
def fingerprint(path: Path) -> dict:
    """四元组指纹。只 stat，不读内容（1089 个文件全量扫盘亚秒级）。"""
    st = os.stat(path)
    return {"dev": int(st.st_dev), "ino": int(st.st_ino),
            "size": int(st.st_size), "mtime_ns": int(st.st_mtime_ns)}


def scan_disk(root: Path, exclude_dirs: set[str] | frozenset[str] = frozenset()
              ) -> tuple[dict[str, dict], int]:
    """扫附件根目录 → ({相对路径: {name, fingerprint}}, 文件总数)。"""
    disk: dict[str, dict] = {}
    if not root.is_dir():
        return disk, 0
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in exclude_dirs]
        for name in filenames:
            full = Path(dirpath) / name
            try:
                meta = {"name": name, "fingerprint": fingerprint(full)}
            except OSError as exc:
                logger.warning("跳过无法读取的附件 %s：%s", full, exc)
                continue
            disk[full.relative_to(root).as_posix()] = meta
    return disk, len(disk)


# ---------------------------------------------------------------- 派生索引
def load_index(path: Path) -> dict:
    return load_json(path, {}) or {}


def save_index(path: Path, data: dict, backup_keep: int = 3) -> None:
    atomic_write(path, data, backup_keep)


# ---------------------------------------------------------------- 文件 / 目录搬运
def unique_path(folder: Path, name: str, dup: str = "({n})") -> Path:
    """目标名被占用时按 `名字 (2).ext` 递增，绝不覆盖已有文件。"""
    target = folder / name
    if not target.exists():
        return target
    stem, dot, ext = name.rpartition(".")
    if not dot or not stem:                       # 无扩展名 / 点开头（.gitignore）
        stem, ext = name, ""
    tail = f".{ext}" if ext else ""
    seq = 2
    while True:
        candidate = folder / f"{stem} {dup_tag(dup, seq)}{tail}"
        if not candidate.exists():
            return candidate
        seq += 1


def probe_readable(path: Path) -> str:
    """试读 1 字节：可读回 ''，否则回一句原因。

    NTFS 上 ACL 被改过的文件 exists / stat / is_file 全都正常，只有 open 抛
    PermissionError（2026-11-04 真实踩到 4 个）。这种文件交给 os.startfile 常常
    静默失败，页面表现是「点了没反应、日志也空白」，所以打开前先探一次。
    其它 OSError（被独占、设备坏）回 ''，仍旧交给系统程序自己报。
    """
    try:
        with open(path, "rb") as fh:
            fh.read(1)
        return ""
    except PermissionError:
        return "无读取权限（系统拒绝当前账户读取）"
    except OSError:
        return ""


def copy_file(src: Path, dst: Path) -> str:
    dst.parent.mkdir(parents=True, exist_ok=True)
    copy_any(src, dst)                      # 共享存储上 copy2 的元数据会被拒，copy_any 退回只拷字节
    return "copied"


def move_file(src: Path, dst: Path) -> str:
    """同盘 rename（ino 不变）；跨盘自动降级「复制 + 校验大小 + 删原」。"""
    try:
        dst.parent.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise AppError(STORE_FAILED, f"目标目录不可写：{dst.parent}（{exc}）") from exc
    try:
        os.replace(src, dst)
        return "renamed"
    except OSError:
        if not src.is_file():                      # TOCTOU：校验后被外部删了
            raise AppError(ATTACHMENT_NOT_FOUND, f"附件文件已经不在了：{src}")
        try:
            copy_any(src, dst)
            if dst.stat().st_size != src.stat().st_size:
                raise OSError("复制校验失败（大小不一致）")
            src.unlink()
            return "copied"
        except OSError as exc:
            raise AppError(STORE_FAILED, f"移动附件失败：{src} → {dst}（{exc}）") from exc


def place_unique(folder: Path, name: str, src: Path, move: bool = False,
                 dup: str = "({n})") -> Path:
    """挑一个不冲突的落点并当场把文件放下，两步合成一个临界区。

    `unique_path` 只看「此刻存不存在」，从挑完到落盘之间有个窗口：并发导入同一节点的
    同名文件会挑到同一个目标，而 `os.replace` 是覆盖语义——前一份数据直接没了，两条记录
    还都指向同一个文件。拖拽导入第一次让这条路径真的可能被并发走到（多文件、多窗口），
    所以把选位与落盘锁在一起。锁只盖住动盘这几行，不盖整库写盘。
    """
    with _place_guard:
        dst = unique_path(folder, name, dup)
        (move_file if move else copy_file)(src, dst)
        return dst


def move_tree(src: Path, dst: Path) -> tuple[str, dict[str, str]]:
    """搬整个附件目录 → (动作, {src 内相对路径: dst 内相对路径})。

    目标已存在则逐文件合并（不覆盖，重名加 (2)），映射里给出改名后的新位置，
    调用方据此改记录——否则合并过去的文件在记录里会指向一个不存在的名字。
    跨盘 rename 会抛 OSError(EXDEV)，由调用方决定「留原样 + 标记 relocated」，
    这里绝不自动复制 17GB 视频。
    """
    if not src.is_dir():
        return "absent", {}
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists():
        return "merged", _merge_into(src, dst)
    src.rename(dst)
    return "renamed", {}


def archive_tree(root: Path, archive_dir: str, dir_parts: tuple[str, ...],
                 node_id: int | None = None) -> str:
    """删除节点时把它的附件目录移进 `_trash/<时间戳>_<名字>`，不做物理删除。

    旁边落一份 `.garden-archive.json` 记「原本是哪条路径、属于哪个节点」——
    归档名里带时间戳和 `(2)`，光看名字认不出是谁的，恢复时只能靠这份侧车。
    """
    src = root.joinpath(*dir_parts) if dir_parts else root
    if not dir_parts or not src.is_dir():
        return ""
    archive_root = root / archive_dir
    archive_root.mkdir(parents=True, exist_ok=True)
    label = "_".join(dir_parts[-2:]) or "unnamed"
    stamp = datetime.now().strftime(STAMP)
    target = unique_path(archive_root, f"{stamp}_{label}")
    move_tree(src, target)
    atomic_write(target / ARCHIVE_META, {"parts": list(dir_parts), "node_id": node_id,
                                         "at": stamp}, backup_keep=1)
    return target.relative_to(root).as_posix()


def archive_meta(target: Path) -> dict:
    """读归档侧车；缺失或损坏返回空 dict（一份坏侧车不该让整次恢复失败）。"""
    try:
        data = load_json(target / ARCHIVE_META, {}) or {}
    except Exception:                            # noqa: BLE001 - 侧车坏了当没记过
        return {}
    return data if isinstance(data, dict) else {}


def find_archive(root: Path, archive_dir: str, dir_parts: tuple[str, ...] = (),
                 node_id: int | None = None) -> Path | None:
    """找回某节点的归档目录：先认节点 id，再认原路径；同一位置删过多次取最新那份。"""
    base = root / archive_dir
    if not base.is_dir():
        return None
    want = [str(p) for p in (dir_parts or ())]
    hits = [d for d in base.iterdir()
            if d.is_dir() and _archive_matches(archive_meta(d), want, node_id)]
    return max(hits, key=lambda p: p.name) if hits else None


def _archive_matches(meta: dict, want: list[str], node_id) -> bool:
    if node_id is not None and meta.get("node_id") == node_id:
        return True
    return bool(want) and [str(p) for p in (meta.get("parts") or [])] == want


def drop_archive_meta(target: Path) -> None:
    """搬回原位后侧车就该删掉，留着会被扫成「磁盘上有、库里没有」的多余文件。"""
    (target / ARCHIVE_META).unlink(missing_ok=True)


def _merge_into(src: Path, dst: Path) -> dict[str, str]:
    """src 里的文件逐个挪进 dst（重名走 unique_path）→ {旧相对路径: 新相对路径}。"""
    mapping: dict[str, str] = {}
    for dirpath, _dirs, files in os.walk(src):
        here = Path(dirpath)
        target_dir = dst / here.relative_to(src)
        for name in files:
            picked = unique_path(target_dir, name)
            move_file(here / name, picked)
            old_rel = (here / name).relative_to(src).as_posix()
            mapping[old_rel] = picked.relative_to(dst).as_posix()
    _prune_empty(src)
    return mapping


def _prune_empty(root: Path) -> None:
    for dirpath, _dirs, _files in os.walk(root, topdown=False):
        path = Path(dirpath)
        try:
            if not any(path.iterdir()):
                path.rmdir()
        except OSError:
            continue


# ---------------------------------------------------------------- 白板卡补链
def rewrite_canvas_cards(root, entries, mapping: dict[str, str],
                         prefixes: dict[str, str] | None = None) -> int:
    """把白板 `.canvas` 里 `"file"` 卡的旧路径换成新路径，返回改了几张卡。

    节点改名（`AttachmentDirSync`）与附件改名 / 移动（`AttachmentOps`）两条路都要用，
    所以落在 data 层；「怎么匹配」在 `canvas_paths::rewrite_refs`（纯函数）——
    整条全等、前缀带 `/` 边界，不认子串包含。这里只负责读、写、兜错：
    文件不在记录里、读不出来就跳过，写不进去只记日志（白板留着旧路径，用户还能重拖）。
    """
    cards = 0
    for entry in entries or ():
        if not isinstance(entry, dict) or not canvas_ref.is_canvas(entry):
            continue
        path = Path(root).joinpath(*normalize_rel(entry.get("relative_path")).split("/"))
        try:
            # newline="" 保持原样：Windows 上按默认读会把 CRLF 归一成 LF，
            # 再写回就改了用户文件的行尾（白板要「除那一处路径外字节不变」）。
            with path.open("r", encoding="utf-8", newline="") as fh:
                raw = fh.read()
        except (OSError, UnicodeDecodeError):
            continue
        text, hits = canvas_paths.rewrite_refs(raw, mapping, prefixes)
        if not hits:
            continue
        try:
            atomic_text_write(path, text)
        except OSError as exc:                   # 白板留着旧路径，下一次操作再补
            logger.warning("白板引用路径补链失败（%s）：%s", path, exc)
            continue
        cards += hits
    return cards


# ---------------------------------------------------------------- 系统回收站
def to_recycle_bin(path: Path) -> str:
    """文件进系统回收站。没有回收站能力的平台直接拒绝（绝不永久删除）。"""
    if not path.exists():
        return "already-gone"                # 用户已在系统里删掉：记录照常清理
    try:
        from send2trash import send2trash            # 可选依赖，装了就用
    except ImportError:
        pass
    else:
        send2trash(str(path))
        return "send2trash"
    if sys.platform == "win32":
        _shell_delete(path)
        return "recycle-bin"
    raise OSError("当前平台没有回收站支持，已取消删除（不会永久删除文件）")


def _shell_delete(path: Path) -> None:
    """Windows：SHFileOperationW(FO_DELETE + FOF_ALLOWUNDO) 删除到回收站。"""
    import ctypes.wintypes as wt

    class _Op(ctypes.Structure):
        _fields_ = [("hwnd", wt.HWND), ("wFunc", wt.UINT),
                    ("pFrom", wt.LPCWSTR), ("pTo", wt.LPCWSTR),
                    ("fFlags", wt.UINT), ("fAnyOperationsAborted", wt.BOOL),
                    ("hNameMappings", ctypes.c_void_p),
                    ("lpszProgressTitle", wt.LPCWSTR)]

    flags = 0x40 | 0x10 | 0x4 | 0x400        # ALLOWUNDO | NOCONFIRMATION | SILENT | NOERRORUI
    op = _Op()
    op.wFunc = 3                             # FO_DELETE
    op.pFrom = str(path.resolve()) + "\0\0"  # 双 NUL 结尾
    op.fFlags = flags
    result = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op))
    if result != 0 or op.fAnyOperationsAborted:
        raise OSError(f"移入回收站失败（代码 {result}）：{path}")
