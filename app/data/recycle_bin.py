"""系统回收站的读与还原（Windows）。

附件删除走 `send2trash` / `SHFileOperationW`，文件进了系统回收站，`garden.json`
里的记录却被整条抹掉——用户想恢复只能去资源管理器翻半天，找到了还得重新拖进来。

回收站里的每一项由两个文件组成：

```
$Recycle.Bin/<SID>/$I<随机后缀>   元数据：原路径、大小、删除时间
$Recycle.Bin/<SID>/$R<随机后缀>   数据本体（名字已被改掉）
```

两个文件只靠**同一个随机后缀**配对，原路径只写在 `$I` 里。所以「读回收站」这件事
归根到底就是解析 `$I`——实测中文、空格、emoji 路径都能正确还原。

**只读得到自己的**：别的用户和 SYSTEM 的桶目录会抛 `WinError 5`，跳过即可。
按原路径前缀筛选，所以即便读得到别人的条目也不会误显示成自己的文件。

**缓存是可选的、由调用方给**：回收站是外部状态，用户在资源管理器里还原或清空，
本程序无从得知，所以目录每次都完整重扫；贵的只是「逐个读 `$I` 的内容」，而这部分
一旦读出来就不会再变（`$I` 名随机、不复用）。传 `cache_path` 就把读过的结果记下来
（见 `app/data/recycle_scan_cache.py`），不传就每次全量——默认行为仍是「不缓存」，
缓存策略和失效时机留给上层（`app/services/attachment_trash.py`）决定。
"""

from __future__ import annotations

import logging
import os
import shutil
import struct
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

from app.data import recycle_scan_cache as scan_cache
from app.data.attachment_files import unique_path

logger = logging.getLogger(__name__)

# $I 头部固定 8 字节版本号；2 = Vista 之后（路径为 UTF-16LE），1 = 更老的 ANSI
_HEAD = 28
_EPOCH = datetime(1601, 1, 1, tzinfo=timezone.utc)


def available() -> bool:
    return sys.platform == "win32"


def parse_meta(i_path: Path) -> dict | None:
    """解析 `$I`：返回 {size, deleted_at, orig}；结构不对返 None。

    旧版本（ver=1）的路径是 ANSI，新版本（ver=2）是 UTF-16LE 且带长度前缀。
    解析失败一律返 None 而不是抛错——回收站是别人的地盘，脏数据不该拖垮列表。
    """
    try:
        data = i_path.read_bytes()
    except OSError:
        return None
    if len(data) < _HEAD:
        return None
    ver, size, ft = struct.unpack_from("<QQQ", data, 0)
    if ver not in (1, 2):
        return None
    when = None
    if ft:
        try:
            when = (_EPOCH + timedelta(microseconds=ft / 10)).astimezone()
        except (OverflowError, OSError, ValueError):
            when = None
    try:
        length = struct.unpack_from("<I", data, 24)[0]
        body = data[_HEAD:_HEAD + length * (2 if ver == 2 else 1)]
        orig = body.decode("utf-16-le" if ver == 2 else "mbcs", "replace")
    except (struct.error, UnicodeError, LookupError):
        return None
    orig = orig.rstrip("\x00")
    if not orig:
        return None
    return {"size": size, "deleted_at": when, "orig": orig}


def list_under(roots, cache_path=None) -> list[dict]:
    """列出原路径落在任一 roots 之下的回收站条目，按删除时间倒序。

    每项带 `key`（`$I` 的文件名）——它对同一次删除是稳定的，可以当操作句柄用，
    比列表下标可靠：两次点击之间回收站可能被别处的操作改动过。

    成本主要在「读每个 `$I` 的内容」（原路径只写在文件里）：本机 8.9 万个，整趟
    20 秒级（8 线程读能压到 13 秒，再多也没用——杀软实时扫描把 open 串行化了）。所以：
    给 `cache_path` 时用扫描缓存——读过的 `$I` 不再重读，只有新出现的 key 才解析；
    目录仍然每次都完整 `scandir`（379 ms），用户在资源管理器里还原 / 清空能立刻反映。
    本机实测：首次 19.8 秒，之后 1.0 秒（缓存 2.2 MB）。
    """
    if not available():
        return []
    prefixes = [_prefix(r) for r in roots if r]
    prefixes = [p for p in prefixes if p]
    if not prefixes:
        return []
    cached, skip = scan_cache.load(cache_path)
    state = {"cached": cached, "skip": skip, "prefixes": prefixes,
             "before": (len(cached), len(skip)),
             "items": {}, "tasks": [], "out": []}
    for _bucket, metas, live in _buckets(roots):
        _walk_bucket(metas, live, state)
    for name, item in _read_entries(state["tasks"]):
        if item is not None:                     # 脏数据：不缓存，下次再看
            _keep(name, item, state)
    _save_if_changed(cache_path, state)
    state["out"].sort(key=lambda x: x.get("deleted_at") or _EPOCH, reverse=True)
    return state["out"]


def _walk_bucket(metas, live, state) -> None:
    """一个桶里的 `$I` 分三路：命中缓存 / 已知不是本库的（读过的）/ 需要读盘。"""
    for path in metas:
        name = path.name
        if "$R" + name[2:] not in live:          # $R 没了 = 空壳条目
            continue
        if not _replay(name, path, state):
            state["tasks"].append((path, live))


def _replay(name: str, path: Path, state) -> bool:
    """缓存能答上来就返回 True（不用读盘）；答不上来返回 False，交给调用方排任务。"""
    rec = state["cached"].get(name)
    item = scan_cache.rebuild(name, rec, path) if rec is not None else None
    if item is not None:                          # 读过：只重建，不读盘
        state["items"][name] = rec
        if _under(item["orig"], state["prefixes"]):
            state["out"].append(item)
        return True
    if name in state["skip"]:                     # 读过、确认不在本库下：跳过
        state["skip"].add(name)
        return True
    return False


def _keep(name: str, item: dict, state) -> None:
    """刚读出来的一条：在库下就进结果 + 缓存，不在就只进排除名单。"""
    if _under(item["orig"], state["prefixes"]):
        state["out"].append(item)
        state["items"][name] = scan_cache.record(item)
    else:
        state["skip"].add(name)


def _save_if_changed(cache_path, state) -> None:
    """有新读的、或有条目消失了才写盘（目录每次全扫，消失的条目靠这里修剪）。"""
    if cache_path is None:
        return
    before = state["before"]
    changed = (state["tasks"] or len(state["items"]) != before[0]
               or len(state["skip"]) != before[1])
    if changed:
        scan_cache.save(cache_path, state["items"], state["skip"])


def _read_entries(tasks, workers: int = 8) -> list[tuple[str, dict | None]]:
    """并行解析 `$I`，回 `($I` 名, 条目)`；条目少时不值得起线程池。"""
    def one(task):
        return (task[0].name, _entry(task[0], task[1]))

    if len(tasks) < 64:
        return [one(task) for task in tasks]
    with ThreadPoolExecutor(max_workers=workers) as pool:
        return list(pool.map(one, tasks))


def _entry(i_path: Path, live: set[str] | None = None) -> dict | None:
    """单个 `$I` → 条目；脏数据、`$R` 已丢失返回 None。**不判 roots**（留给调用方）。

    `live` 是同一个桶里所有 `$R` 的名字集合（`scandir` 顺手拿到）；不给时退回
    单次 `exists()`——`find` 只查一条，没必要为它整目录扫描。
    """
    meta = parse_meta(i_path)
    if meta is None:
        return None
    data_path = i_path.with_name("$R" + i_path.name[2:])
    alive = data_path.exists() if live is None else data_path.name in live
    if not alive:                                # $R 已不在 = 空壳条目，别显示
        return None
    return {"key": i_path.name, "name": Path(meta["orig"]).name,
            "orig": meta["orig"], "size": meta["size"],
            "deleted_at": meta["deleted_at"],
            "meta_path": i_path, "data_path": data_path}


def find(key: str, roots) -> dict | None:
    """按 `$I` 文件名重新定位一条——**直接按名字取，不枚举**。

    `$I` / `$R` 就躺在桶目录下，名字唯一、不复用，拼出来就能问「在不在」。
    以前这里是 `list_under` 之后线性查找：本机 8.6 万个 `$I`，一次十秒级——
    「点还原 / 彻底删除要等半天」就是它。改成按名取之后是几次 `is_file()`。
    """
    prefixes = [_prefix(r) for r in roots if r]
    prefixes = [p for p in prefixes if p]
    if not key or Path(key).name != key or not prefixes:   # key 必须是纯文件名
        return None
    for bin_dir in _bin_dirs(_letters(roots)):
        for sub in _subdirs(bin_dir):
            found, item = _find_in_bucket(sub, key, prefixes)
            if found:                            # `$I` 名唯一，找到就不再看别的桶
                return item
    return None


def _find_in_bucket(sub: Path, key: str, prefixes) -> tuple[bool, dict | None]:
    """(这个桶里有没有同名 `$I`, 条目)。有但脏 / 不归本库时条目为 None。"""
    path = sub / key
    try:
        if not path.is_file():
            return False, None
    except OSError:                              # 别人的桶：没权限就是没有
        return False, None
    item = _entry(path)
    if item is None or not _under(item["orig"], prefixes):
        return True, None
    return True, item


def restore(item: dict, dup: str = "({n})") -> dict:
    """把 `$R` 搬回原路径，再删掉 `$I`。

    原位已经有同名文件时**不覆盖**，改落到旁边的 `名字 (2).ext`——恢复是救回数据，
    不能以毁掉同名的另一个文件为代价。搬完才删 `$I`，中途失败就保持原样。

    **搬不动就退化成复制**（`residue=True`）。实测装了卡巴斯基的机器上，
    「回收站保护」会拦掉一切对 `$Recycle.Bin` 内部文件的 move / unlink
    （`WinError 5`），但对**读**是放行的——`shutil.copy2` 能把数据完整取回来。
    代价是 `$R` / `$I` 留在原地，需由上层记成「已还原」把它从列表里摘掉。

    失败时 `gone` 说明条目是真的没了（该让上层重扫）；`gone=False` 是权限 /
    占用这类「东西还在、就是不让动」，上层不必再扫一遍回收站。
    """
    if not item["data_path"].exists() and not item["meta_path"].exists():
        return {"ok": False, "gone": True, "reason": "条目已经不在回收站里了"}
    orig = Path(item["orig"])
    try:
        orig.parent.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        return {"ok": False, "gone": False, "reason": f"原目录建不出来：{exc}"}
    dst = unique_path(orig.parent, orig.name, dup)
    moved = True
    try:
        shutil.move(str(item["data_path"]), str(dst))
    except OSError:
        moved = False
        try:
            shutil.copy2(str(item["data_path"]), str(dst))
        except OSError as exc:
            gone = not item["data_path"].exists()
            return {"ok": False, "gone": gone, "reason": f"文件搬不回去：{exc}"}
        logger.warning("回收站不允许搬走原件（多半被安全软件保护），已改为复制：%s",
                       item["data_path"])
    residue = False
    if moved:
        try:
            item["meta_path"].unlink(missing_ok=True)
        except OSError as exc:                   # 数据已回家，元数据残留只影响回收站观感
            logger.warning("回收站元数据删不掉（文件已还原）：%s", exc)
            residue = True
    else:
        residue = not purge(item)["ok"]
    return {"ok": True, "gone": True, "path": dst, "renamed": dst != orig,
            "residue": residue}


def _unlink_once(path: Path, attempts: int):
    """删一个文件；被占用就退避重试。返回最后一次的异常，成功为 None。

    `missing_ok` 只吞「已经没了」，所以重试只对「被占用 / 无权限」有意义。
    """
    last = None
    for i in range(attempts):
        try:
            path.unlink(missing_ok=True)
            return None
        except OSError as exc:
            last = exc
            if i + 1 < attempts:
                time.sleep(0.2 * (i + 1))
    return last


def purge(item: dict, attempts: int = 3) -> dict:
    """彻底删除：`$R` 与 `$I` 一起抹掉。不可撤销，调用方必须先确认。

    单个文件删不掉不算失败——杀软 / 网盘客户端会短暂捏着刚进回收站的文件
    （实测 `WinError 5`），隔一下再来通常就松手了。三次都不过才算真失败。

    但**有些拦截是持续的**：卡巴斯基的「回收站保护」会永久拒绝删除
    `$Recycle.Bin` 里的文件（Win32 / SHFileOperation / IFileOperation 三条路
    全部 `WinError 5`，且后两者还假报成功）。所以失败原因里给出可操作的指引。

    `gone` 区分两种失败：两个文件都不在了 = 条目已经没了（幂等成功）；
    还在但删不掉 = 权限 / 占用，重扫回收站也不会变好。
    """
    errors = []
    for path in (item["data_path"], item["meta_path"]):
        if not path.exists():                    # 已经没了：该项无需再删
            continue
        last = _unlink_once(path, attempts)
        if last is not None:
            errors.append(f"{path.name}: {last}")
    if errors:
        return {"ok": False, "gone": False,
                "reason": "；".join(errors)
                          + "（若装了安全软件，它可能锁着回收站，可到资源管理器手动清空）"}
    return {"ok": True, "gone": True}


# ---------------- 内部 ----------------
def _prefix(root) -> str:
    """统一成「反斜杠结尾的小写绝对路径」，用于前缀比较。"""
    try:
        text = str(Path(root).resolve())
    except (OSError, ValueError):
        return ""
    return text.rstrip("\\").lower() + "\\"


def _under(orig: str, prefixes: list[str]) -> bool:
    text = orig.rstrip("\\").lower()
    return any(text == p.rstrip("\\") or text.startswith(p) for p in prefixes)


def _buckets(roots=None):
    """逐个桶目录产出 `(桶路径, [$I 路径], {$R 名字})`——一次列名拿全。

    `listdir` 拿名字只要 379 ms（17.7 万条），贵的是逐个读 `$I` 的内容。
    顺手把 `$R` 的名字收成集合，`_entry` 判存在性就不用再 stat 一遍。
    """
    for bin_dir in _bin_dirs(_letters(roots)):
        for sub in _subdirs(bin_dir):
            got = _scan_bucket(sub)
            if got is None:                      # WinError 5：不是自己的桶
                continue
            yield sub, got[0], got[1]


def _scan_bucket(sub: Path) -> tuple[list[Path], set[str]] | None:
    """一个桶目录里的 ($I 路径, $R 名字)；列不动就返回 None。"""
    try:
        names = os.listdir(sub)
    except OSError:
        return None
    metas = [sub / name for name in names if name.startswith("$I")]
    return metas, {name for name in names if name.startswith("$R")}


def _letters(roots) -> set[str]:
    """只扫 roots 落在的那些盘：C 盘的附件不可能被删进 D 盘的回收站。

    省的是「多盘机器把每个盘都翻一遍」的成本。UNC 路径没有盘符，收集不到就退回全盘。
    """
    got = set()
    for root in roots or ():
        try:
            drive = Path(root).drive
        except (OSError, ValueError):
            continue
        if drive[:1].isalpha():
            got.add(drive[0].upper())
    return got or set("ABCDEFGHIJKLMNOPQRSTUVWXYZ")


def _bin_dirs(letters):
    """各盘符的 `$Recycle.Bin`；不存在的盘直接跳过。"""
    for letter in sorted(letters):
        path = Path(f"{letter}:\\$Recycle.Bin")
        try:
            if path.is_dir():
                yield path
        except OSError:                          # 空光驱之类
            continue


def _subdirs(bin_dir: Path):
    """桶目录（按 SID 分）。别人的桶没有权限，跳过。"""
    try:
        children = list(bin_dir.iterdir())
    except OSError as exc:
        logger.debug("列回收站目录失败：%s（%s）", bin_dir, exc)
        return
    for child in children:
        try:
            if child.is_dir():
                yield child
        except OSError:
            continue
