"""JSON 原子读写 + .bak 快照。

data 层只管"把数据安全地读写出来"，不含任何业务规则。
原子性做法：写临时文件 → fsync → os.replace，断电不会产生半截 JSON。
"""

from __future__ import annotations

import json
import logging
import os
import tempfile
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from app.data.filecopy import copy_any
from app.errors import STORE_FAILED, AppError

logger = logging.getLogger(__name__)
_STAMP = "%Y%m%d_%H%M%S"
BAK_MARK = ".bak-"
KEEP_MARK = ".keep-"                 # 缩水保护：不参与 _prune 轮转，只有这一层管
EMPTY_GUARD_BYTES = 64 * 1024        # 旧文件小于这个大小不值得保护（小文件本来就有日快照）
EMPTY_RATIO = 0.2                    # 新内容不到旧文件两成，视为「被空库覆盖」
KEEP_SLOTS = 2                       # 同一种保护最多留两份，够回滚又不堆垃圾
# 快照分层轮转：核心库留两周日快照，AI 计划与附件索引留一周，旁路缓存只留最近两份。
# 只按份数轮转时，连续快速写盘会把所有长周期快照挤掉（曾实测 10 份全落在同一分钟内）；
# 反过来所有文件一律留 30 天，旁路缓存（音乐、媒体扫描）每写一次就多一份，实测堆到 236 份。
CORE_FILES = ("garden.json", "node_contents.json")
MID_FILES = ("ai_plans.json", "attachments.index.json")
CORE_KEEP, DAILY_KEEP_DAYS = 5, 14
MID_KEEP, MID_DAILY_KEEP_DAYS = 3, 7
SIDE_KEEP, SIDE_DAILY_KEEP_DAYS = 2, 0


def _tier(p: Path) -> tuple[int, int]:
    """按主文件名取 (最近份数上限, 每日首份天数)。

    只封顶不抬高：调用方显式传的 backup_keep=0/1（媒体缓存、UI 状态）必须照旧尊重，
    否则会把「这个缓存不该留历史」的意图改掉。
    """
    if p.name in CORE_FILES:
        return CORE_KEEP, DAILY_KEEP_DAYS
    if p.name in MID_FILES:
        return MID_KEEP, MID_DAILY_KEEP_DAYS
    return SIDE_KEEP, SIDE_DAILY_KEEP_DAYS
# 同一文件在进程内串行化：写盘是「临时文件 + fsync + os.replace」，持续几十毫秒，
# 这期间别的线程 open 同一路径会拿到 ERROR_SHARING_VIOLATION / ACCESS_DENIED。
# 并发导入实测三次里中一次「读取 attachments.index.json 失败」——不是数据坏了，
# 是撞在写盘窗口里。按路径加锁把窗口关掉，重试只留给跨进程（另一个实例在写）。
LOCKS: dict[str, threading.RLock] = {}
LOCKS_GUARD = threading.Lock()
LOAD_RETRIES = 3
LOAD_BACKOFF = 0.02
SHARING_ERRORS = (32, 5)


def _lock_for(p: Path) -> threading.RLock:
    key = str(p.resolve()).casefold()
    with LOCKS_GUARD:
        lock = LOCKS.get(key)
        if lock is None:
            lock = threading.RLock()                    # 可重入：调用方可能嵌套读写
            LOCKS[key] = lock
        return lock


def load_json(path: Path | str, default: Any = None) -> Any:
    """读取 JSON。文件不存在返回 default；损坏则抛 AppError（不静默吞）。"""
    p = Path(path)
    with _lock_for(p):
        return _load_locked(p, default)


def quarantine_corrupt(path: Path | str) -> Path | None:
    """把损坏文件改名留证，避免调用方回落默认值后一次写入把原始内容彻底覆盖。

    只在读失败时调用；改名失败只记日志、不阻断回落。返回隔离后的路径，供日志取证。
    """
    p = Path(path)
    try:
        target = p.with_name(f"{p.name}.corrupt-{datetime.now():%Y%m%d_%H%M%S}")
        seq = 2
        while target.exists():
            target = p.with_name(f"{p.name}.corrupt-{datetime.now():%Y%m%d_%H%M%S}-{seq}")
            seq += 1
        os.replace(p, target)
        logger.warning("损坏文件已隔离：%s", target.name)
        return target
    except OSError as exc:
        logger.warning("损坏文件隔离失败（原文件保留）：%s", exc)
        return None


def _load_locked(p: Path, default: Any) -> Any:
    for attempt in range(LOAD_RETRIES):
        if not p.exists():
            return default if default is not None else {}
        try:
            with p.open("r", encoding="utf-8-sig") as f:
                return json.load(f)
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise AppError(STORE_FAILED, f"读取 {p.name} 失败：{exc}") from exc
        except OSError as exc:
            transient = getattr(exc, "winerror", None) in SHARING_ERRORS
            if not transient or attempt == LOAD_RETRIES - 1:
                raise AppError(STORE_FAILED, f"读取 {p.name} 失败：{exc}") from exc
            time.sleep(LOAD_BACKOFF * (attempt + 1))


def atomic_write(path: Path | str, data: Any, backup_keep: int = 10,
                 durable: bool = True) -> None:
    """原子写入，并在覆盖前留一份 .bak 快照。keep 按文件分层封顶。

    durable=False 只用于可重建的旁路索引：省掉 fsync，断电最多丢最后一次索引
    更新，正文文件仍在，下次可扫文件重建；核心库不要用。
    """
    p = Path(path)
    with _lock_for(p):
        _write_locked(p, data, backup_keep, durable)


def _write_locked(p: Path, data: Any, backup_keep: int,
                  durable: bool = True) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(data, ensure_ascii=False, indent=2)
    if p.exists():
        _guard_shrink(p, text)
        if backup_keep > 0:                 # 0 = 明确不留快照（索引、缓存）
            _snapshot(p, min(backup_keep, _tier(p)[0]))

    fd, tmp_name = tempfile.mkstemp(dir=str(p.parent), prefix=p.stem + ".", suffix=".tmp")
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
            f.flush()
            if durable:
                os.fsync(f.fileno())
        os.replace(tmp, p)
        logger.debug("已写入 %s", p.name)
    except Exception as exc:                              # noqa: BLE001 - 转成统一错误
        tmp.unlink(missing_ok=True)
        raise AppError(STORE_FAILED, f"写入 {p.name} 失败：{exc}") from exc


def _guard_shrink(p: Path, text: str) -> None:
    """新内容比旧文件缩水到一个量级时，把旧文件另存一份不受轮转的快照。

    2026-12-06 实测：空库被连续写 6 次，把最近 5 份 `.bak` 全换成 0KB，真出事要
    回滚时手边最近的全是空文件（有数据的只剩日快照）。这里只在「旧文件足够大」
    且「新内容不到两成」时动手，普通小文件与正常增删不受影响；保护副本用
    `.keep-` 前缀，不进 `_prune` 的轮转池，自己按 KEEP_SLOTS 封顶。
    """
    try:
        old_size = p.stat().st_size
    except OSError:
        return
    new_size = len(text.encode("utf-8"))
    if old_size < EMPTY_GUARD_BYTES or new_size >= old_size * EMPTY_RATIO:
        return
    target = _keep_path(p)
    try:
        os.link(p, target)
    except OSError:
        try:
            copy_any(p, target)
        except OSError as exc:
            logger.warning("保留缩水前文件失败（不阻断写入）：%s", exc)
            return
    _prune_kept(p)
    logger.warning("写入 %s 比旧文件小 %d%%，旧文件已另存为 %s",
                   p.name, 100 - int(new_size * 100 / max(old_size, 1)), target.name)


def _keep_path(p: Path) -> Path:
    """保护副本的文件名：同秒内多次触发时追加毫秒与序号，不覆盖上一份。"""
    now = datetime.now()
    base = f"{p.name}{KEEP_MARK}{now.strftime(_STAMP)}"
    target = p.with_name(base)
    if not target.exists():
        return target
    ms = now.strftime("%f")[:3]
    target = p.with_name(f"{base}_{ms}")
    seq = 2
    while target.exists():
        target = p.with_name(f"{base}_{ms}-{seq}")
        seq += 1
    return target


def _prune_kept(p: Path) -> None:
    kept = sorted(p.parent.glob(f"{p.name}{KEEP_MARK}*"))
    for old in kept[:-KEEP_SLOTS] if KEEP_SLOTS > 0 else kept:
        try:
            old.unlink()
        except OSError as exc:
            logger.warning("清理旧保护副本失败：%s", exc)


def atomic_text_write(path: Path | str, text: str, backup_keep: int = 0) -> None:
    """原样原子写文本（白板 .canvas 用）：不经过 json.dump，不改格式。

    默认不留快照——白板保存频繁，留快照会把 .bak 池冲垮；内容由调用方校验。
    """
    p = Path(path)
    with _lock_for(p):
        p.parent.mkdir(parents=True, exist_ok=True)
        if p.exists() and backup_keep > 0:
            _snapshot(p, min(backup_keep, _tier(p)[0]))
        fd, tmp_name = tempfile.mkstemp(dir=str(p.parent), prefix=p.stem + ".", suffix=".tmp")
        tmp = Path(tmp_name)
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
                f.write(text)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, p)
        except Exception as exc:                              # noqa: BLE001 - 转成统一错误
            tmp.unlink(missing_ok=True)
            raise AppError(STORE_FAILED, f"写入 {p.name} 失败：{exc}") from exc


def rewrite_snapshots(path: Path | str, transform) -> int:
    """对每份 .bak 快照调用 transform(data)；返回需要写回的份数。

    写回不产生新快照（快照的快照会把轮转池越滚越大）。用于抹掉旧文件里
    已经不该落盘的字段，例如登录口令明文。
    """
    p = Path(path)
    return sum(_rewrite_one(bak, transform)
               for bak in sorted(p.parent.glob(f"{p.name}{BAK_MARK}*")))


def _rewrite_one(bak: Path, transform) -> int:
    try:
        data = load_json(bak)
        if not isinstance(data, dict) or not transform(data):
            return 0
        _replace_file(bak, data)
        return 1
    except (AppError, OSError, ValueError) as exc:
        logger.warning("快照改写失败：%s（%s）", bak.name, exc)
        return 0


def _replace_file(p: Path, data: Any) -> None:
    fd, tmp_name = tempfile.mkstemp(dir=str(p.parent), prefix=p.stem + ".", suffix=".tmp")
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, p)
    except Exception as exc:                              # noqa: BLE001 - 转成统一错误
        tmp.unlink(missing_ok=True)
        raise AppError(STORE_FAILED, f"写入 {p.name} 失败：{exc}") from exc


def _snapshot(p: Path, keep: int) -> None:
    """.bak 快照：文件名带时间戳，轮转时保留最近 keep 份 + 分层每日首份。

    落硬链接是为了「建链接时不复制整份库」，写盘成本确实低；但**不能当成省磁盘**：
    `os.replace` 把主文件换成新 inode 后，旧 inode 只剩快照一个引用，nlink 回落 1，
    占的还是完整一份。实测 236 份快照 nlink 全为 1、合计 98.83MB 实占，
    所以空间只能靠分层轮转控制，不靠链接方式。跨盘 / 非 NTFS / 权限不许链接 / Android 共享存储
    （copy2 写元数据被拒）时退回 `copy_any`（只拷内容），两条路都不成只记日志、不阻断写入。
    """
    target = _snapshot_path(p)
    try:
        os.link(p, target)
    except OSError:
        try:
            copy_any(p, target)
        except OSError as exc:
            logger.warning("快照失败（不阻断写入）：%s", exc)
            return
    _prune(p, keep)


def snapshot_bytes(path: Path | str, data: bytes, keep: int,
                   stamp: str | None = None) -> Path:
    """把给定字节写成一份 `.bak-*` 快照（不动主文件）。

    分片存储没有「每次保存重写 node_contents.json」这个动作，自动快照因此没有触发点；
    启动 / 关窗时用当前正文导出旧格式字节写一份，既保留整库恢复时点，也不把
    每次编辑都变成 800 KB 的写盘。
    """
    p = Path(path)
    target = _snapshot_path_at(p, stamp) if stamp else _snapshot_path(p)
    tmp = target.with_name(f".{target.name}.tmp")
    try:
        with open(tmp, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, target)
    except OSError as exc:
        tmp.unlink(missing_ok=True)
        raise AppError(STORE_FAILED, f"写快照 {target.name} 失败：{exc}") from exc
    _prune(p, keep)
    return target


def _snapshot_path_at(p: Path, stamp: str) -> Path:
    """指定秒级时间戳的快照名；同一秒重名时追加毫秒 / 序号。"""
    base = f"{p.name}{BAK_MARK}{stamp}"
    target = p.with_name(base)
    if not target.exists():
        return target
    ms = datetime.now().strftime("%f")[:3]
    target = p.with_name(f"{base}_{ms}")
    seq = 2
    while target.exists():
        target = p.with_name(f"{base}_{ms}-{seq}")
        seq += 1
    return target


def _snapshot_path(p: Path) -> Path:
    """算快照文件名：同秒内再次写盘时追加毫秒，仍冲突则递增序号。

    旧实现的时间戳只到秒，同一秒内多次写盘会算出同一个文件名，
    copy2 直接覆盖，那一次的快照就静默丢了。
    """
    now = datetime.now()
    base = f"{p.name}{BAK_MARK}{now.strftime(_STAMP)}"
    target = p.with_name(base)
    if not target.exists():
        return target
    ms = now.strftime("%f")[:3]
    target = p.with_name(f"{base}_{ms}")
    seq = 2
    while target.exists():
        target = p.with_name(f"{base}_{ms}-{seq}")
        seq += 1
    return target


def _prune(p: Path, keep: int) -> None:
    """轮转：保留最近 keep 份，另按文件分层为最近 N 天各留一份当天首份。"""
    baks = sorted(p.parent.glob(f"{p.name}{BAK_MARK}*"))
    if len(baks) <= keep:
        return
    # [-0:] 等于整个切片，keep=0 时必须显式判 0，否则「不留快照」变成「全留」。
    protected = set(baks[-keep:]) if keep > 0 else set()
    days = _tier(p)[1]
    if days > 0:
        protected.update(_daily_firsts(baks, days))
    for old in baks:
        if old in protected:
            continue
        try:
            old.unlink()
        except OSError as exc:
            logger.warning("清理旧快照失败：%s", exc)


def _daily_firsts(baks: list[Path], days: int) -> list[Path]:
    """每天取时间戳最小的那份，只返回最近 days 天。"""
    daily: dict[str, Path] = {}
    for f in baks:
        day = _day_of(f)
        if day and (day not in daily or f.name < daily[day].name):
            daily[day] = f
    return sorted(daily.values())[-days:]


def _day_of(bak: Path) -> str:
    """从 .bak-<YYYYMMDD>_... 名里取日期段；格式不符返回空串。"""
    tail = bak.name.rsplit(BAK_MARK, 1)[-1]
    return tail[:8] if len(tail) >= 8 and tail[:8].isdigit() else ""
