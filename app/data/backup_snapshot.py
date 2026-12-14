"""全量 / 增量备份的附件快照索引：扫描、读取、比较、命名与轮转。

只做文件系统盘点与只读解包，不写 zip；写入侧在 backup_folder.py。
索引形状：{相对路径: {"bytes": 字节数, "mtime_ns": 修改时间}}，用于增量比对。
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import time
import zipfile
from datetime import datetime
from pathlib import Path

from app.data.backup_archive import (
    CORE_NAMES,
    MANIFEST_NAME,
    MANIFEST_VERSION,
    MAX_CHAIN,
    OPTIONAL_NAMES,
    optional_problem,
)
from app.data import content_files
from app.errors import STORE_FAILED, AppError

logger = logging.getLogger(__name__)

FOLDER_KINDS = ("full", "incr")
STAMP_FMT = "%Y%m%d_%H%M%S"
STAMP_LEN = len("20261030_120000")

# 单类备份（full / incr 各自）上限。旧 8 GiB 时一份 15.5 GiB 全量就顶满，
# 只剩「唯一恢复点不删」的警告；2026-12-13 按用户决定调到 20 GiB，留约 4.5 GiB 余量。
# 想改就加 CONFIG["backup_max_bytes"]，不用动这里。
DEFAULT_MAX_BYTES = 20 * 1024 ** 3


def scan_attachments(root: Path) -> dict:
    """扫附件根 → 快照索引。读不到的文件跳过并记日志，不让整份备份失败。"""
    index = {}
    for dirpath, dirnames, filenames in os.walk(root):
        # .trash 是删除节点时的归档，不属于在用附件；隐藏项一并跳过（临时文件等）
        dirnames[:] = sorted(d for d in dirnames if not d.startswith("."))
        for name in sorted(filenames):
            if name.startswith("."):
                continue
            full = Path(dirpath) / name
            try:
                stat = full.stat()
            except OSError as exc:
                logger.warning("跳过无法读取的附件 %s：%s", full, exc)
                continue
            rel = full.relative_to(root).as_posix()
            index[rel] = {"bytes": stat.st_size, "mtime_ns": stat.st_mtime_ns}
    return index


def core_files(data_dir: Path) -> list[tuple]:
    """[(文件名, 原始字节, manifest 条目)]；字节只读一次，避免清单与内容错位。

    分片模式下 node_contents.json 是导出出来的兼容副本；全量/增量包与核心包
    因此都能被旧恢复链读取，不用在 zip 里再放一棵 contents/ 目录。
    """
    data_dir = Path(data_dir)
    core = []
    for name in CORE_NAMES:
        if name == "node_contents.json" and content_files.is_ready(data_dir):
            raw = json.dumps(content_files.export_doc_from_dir(data_dir),
                             ensure_ascii=False, separators=(",", ":")).encode("utf-8")
            core.append((name, raw))
        else:
            core.append((name, (data_dir / name).read_bytes()))
    rows = []
    for name, raw in core + [(p.name, p.read_bytes()) for p in optional_core_files(data_dir)]:
        entry = {"name": name, "bytes": len(raw),
                 "sha256": hashlib.sha256(raw).hexdigest()}
        rows.append((name, raw, entry))
    return rows


def optional_core_files(data_dir: Path) -> list[Path]:
    """可选核心文件：存在、能解析成 JSON、形状也过得去才纳入备份。

    坏文件不该让整份备份失败；`load_json` 式的宽容在这里同样适用——漫游配置
    坏了本身会回落空范围，少备份这一份比「备份直接做不了」好。

    但「能解析」不够：`[]` / `{"apps": {}}` 这种形状不对的文件若打进去，恢复侧
    会整包拒绝——备份成功却永远装不回来，比不备份更糟。所以这里直接问
    backup_archive 要同一把尺（optional_problem），跳过而不写进包。
    """
    found = []
    for name in OPTIONAL_NAMES:
        path = Path(data_dir) / name
        if not path.is_file():
            continue
        try:
            doc = json.loads(path.read_text("utf-8-sig"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            logger.warning("跳过无法解析的可选文件 %s：%s", name, exc)
            continue
        problem = optional_problem(name, doc)
        if problem:
            logger.warning("跳过形状不对的可选文件 %s：%s", name, problem)
            continue
        found.append(path)
    return found


def load_index(path: Path) -> dict:
    """读上一份全量 / 增量备份里的附件索引；格式不对就整份拒绝。"""
    try:
        with zipfile.ZipFile(path) as zf:
            manifest = json.loads(zf.read(MANIFEST_NAME).decode("utf-8"))
    except (OSError, KeyError, ValueError, zipfile.BadZipFile) as exc:
        raise AppError(STORE_FAILED, f"读取上次备份清单失败：{exc}") from exc
    if manifest.get("version") != MANIFEST_VERSION:
        raise AppError(STORE_FAILED, "上次备份的清单版本不受支持")
    if manifest.get("kind") not in FOLDER_KINDS:
        raise AppError(STORE_FAILED, "上次备份不是全量 / 增量")
    index = manifest.get("attachments")
    return index if isinstance(index, dict) else {}


def latest_base(backups_dir: Path) -> Path | None:
    """全量 / 增量里时间最新的一份（同秒看序号），增量以它为基点。

    只认普通文件：目录里同名的文件夹（`xxx.zip/`）不参与比较，否则基点会指向它。
    序号按 kind 各算各的，同一秒里 `full_…_1` 与 `incr_…_1` 可以同序；这时按
    文件名排会把全量误判成比增量还旧（`i > f`），新增量就接错了基点，轮转还得
    护着旧增量不删。同秒同序时看那条增量的 base：base 正是这个全量 ⇒ 增量在后，
    否则全量是后做的新链。文件 mtime 在 Windows 上粒度粗，连着写的小包会拿到
    同一戳，不能当判据。
    """
    rows = []
    for path in backups_dir.glob("*.zip"):
        kind, stamp, seq = parse_name(path.stem)
        if kind in FOLDER_KINDS and path.is_file():
            rows.append((stamp, seq, kind, path))
    if not rows:
        return None
    top = max((stamp, seq) for stamp, seq, _kind, _path in rows)
    tied = [row for row in rows if (row[0], row[1]) == top]
    if len(tied) > 1:
        picked = _pick_tied(tied)
        if picked is not None:
            return picked
    return max(tied, key=lambda row: row[3].name)[3]


def _pick_tied(tied: list[tuple]) -> Path | None:
    """同秒同序时定先后：看增量的 base 是否正指向这个全量。

    平局只有 full/incr 各一份才需要判；其余形状交回调用方按文件名取大。
    """
    full = next((p for _s, _q, k, p in tied if k == "full"), None)
    incr = next((p for _s, _q, k, p in tied if k == "incr"), None)
    if full is None or incr is None:
        return None
    try:
        base = read_manifest(incr).get("base")
    except AppError:
        base = None
    return incr if base == full.name else full


def read_manifest(path: Path) -> dict:
    """只读一份包的 manifest（zip 中央目录 + 一个小 JSON），不做内容校验。"""
    try:
        with zipfile.ZipFile(path) as zf:
            manifest = json.loads(zf.read(MANIFEST_NAME).decode("utf-8"))
    except Exception as exc:                    # noqa: BLE001 - 外部文件，任何读不了都算损坏
        raise AppError(STORE_FAILED, f"读取备份清单失败：{exc}") from exc
    if not isinstance(manifest, dict) or manifest.get("version") != MANIFEST_VERSION:
        raise AppError(STORE_FAILED, f"{path.name} 的清单版本不受支持")
    return manifest


def referenced_bases(backups_dir: Path) -> set[str]:
    """被现有增量当成「基点」的备份名。

    删掉它们 = 让那些增量永久还原不了（`_base_of`/`chain_problem` 都会在还原时
    报「基点备份不存在」）。删除入口用这份清单拦一下，别让用户手滑把链拆了。
    清单读不出来的包（外部工具产物 / 损坏）不算引用——它们本来就恢复不了。
    """
    refs: set[str] = set()
    for path in Path(backups_dir).glob("*.zip"):
        if not path.is_file() or parse_name(path.stem)[0] != "incr":
            continue
        try:
            base = read_manifest(path).get("base")
        except AppError:
            continue
        if isinstance(base, str) and base:
            refs.add(base)
    return refs


def chain_problem(base: Path) -> str:
    """从 base 沿 manifest.base 走回全量；链完整返回空串，否则返回一句人话。

    造增量之前先用它验一遍：基点自己存在不代表这条链还回得到全量——被改名的
    全量、被轮转掉的旧基点，都会让新做的增量一出生就不能恢复，而创建时一切正常。
    """
    seen, path = {base.name}, Path(base)
    while True:
        problem, nxt = _chain_step(path, seen)
        if problem or nxt is None:
            return problem
        path = nxt


def _chain_step(path: Path, seen: set) -> tuple[str, Path | None]:
    """走一跳：返回（问题描述, 下一份）；问题为空且下一份为 None 表示已经到全量。"""
    try:
        manifest = read_manifest(path)
    except AppError as exc:
        return f"{path.name} 的清单读不出来：{exc.message}", None
    kind = manifest.get("kind")
    if kind == "full":
        return "", None
    if kind not in FOLDER_KINDS:
        return f"{path.name} 不是全量 / 增量备份", None
    name = manifest.get("base") or ""
    if not name:
        return f"{path.name} 缺少基点", None
    if name in seen or len(seen) > MAX_CHAIN:
        return "备份链成环", None
    seen.add(name)
    nxt = path.parent / name
    if Path(name).name != name or not nxt.is_file():
        return f"基点备份不存在：{name}", None
    return "", nxt


def next_name(backups_dir: Path, kind: str) -> str:
    """同秒连点一直加序号，不补空位：补空位会让新备份排到更旧的位置。"""
    stamp = datetime.now().strftime(STAMP_FMT)
    base = f"{kind}_{stamp}"
    top = max((parse_name(p.stem)[2] for p in backups_dir.glob(f"{base}*.zip")),
              default=0)
    return f"{base}.zip" if not top else f"{base}_{top + 1}.zip"


def _sizes(paths: list[Path]) -> dict:
    sizes = {}
    for path in paths:
        try:
            sizes[path] = path.stat().st_size
        except OSError:
            sizes[path] = 0
    return sizes


def _byte_doomed(kept: list[Path], sizes: dict, max_bytes: int | None,
                 kind: str) -> set:
    """体积规则：从最旧删到总体积达标；最新一份保底，宁可只记 warning。"""
    if not max_bytes or max_bytes <= 0:
        return set()
    remaining = sum(sizes[p] for p in kept)
    if remaining <= max_bytes:
        return set()
    doomed = set()
    for old in kept[:-1]:
        doomed.add(old)
        remaining -= sizes[old]
        if remaining <= max_bytes:
            break
    if remaining > max_bytes:
        logger.warning(
            "%s 备份仅剩最新一份仍有 %d 字节，超过上限 %d；"
            "不自动删除唯一恢复点，请手动处理或调大 backup_max_bytes",
            kind, remaining, max_bytes)
    return doomed


def _unlink(path: Path, tries: int = 4, pause: float = 0.05) -> str:
    """删一个文件，被占用就退避重试；删掉了回空串，删不掉回失败原因。

    Windows 上刚写完的 zip 会被杀软 / 索引器短暂握住（`WinError 32 另一个程序
    正在使用此文件`），几百毫秒后自己就松手。一次失败就放弃的话，轮转看起来
    「什么都没删」——目录继续涨，而日志里只有一行 warning。所以这里退避重试
    （0.05 + 0.10 + 0.15 秒），把这类瞬时占用挡在调用方看不到的地方。
    """
    for i in range(max(1, tries)):
        try:
            path.unlink()
            return ""
        except FileNotFoundError:
            return ""                  # 别人先删掉了，想要的终态已经达成
        except OSError as exc:
            if i + 1 >= max(1, tries):
                return str(exc)
            time.sleep(pause * (i + 1))
    return ""


def _remove(paths: list[Path], doomed: set) -> tuple[int, dict]:
    """删掉的份数 + 没删掉的 {文件名: 原因}。失败不再静默丢弃。"""
    removed, failed = 0, {}
    for old in paths:
        if old not in doomed:
            continue
        why = _unlink(old)
        if why:
            failed[old.name] = why
            logger.warning("清理旧备份失败（已重试 %d 次）：%s：%s",
                           4, old.name, why)
        else:
            removed += 1
    return removed, failed


def prune(backups_dir: Path, kind: str, keep: int,
          max_bytes: int | None = None) -> int:
    """按份数 + 总体积双重轮转，返回实际删掉的份数（详见 `prune_detail`）。"""
    return prune_detail(backups_dir, kind, keep, max_bytes)["removed"]


def prune_detail(backups_dir: Path, kind: str, keep: int,
                 max_bytes: int | None = None) -> dict:
    """轮转，返回 {removed, failed, left}。

    份数规则与原来一致（保留最新 keep 份）。体积规则是后加的兜底：只删最旧的，
    **最新一份永不删**——哪怕它自己就超过上限，也只记 warning。悄悄删掉用户
    唯一的恢复点，比多占几个 G 糟糕得多。

    `failed` 非空表示有旧备份因为被别的程序占着、重试后仍没删掉。这在 Windows
    上不算错误，下次轮转会再试；但不能只是打一行日志——份额超限的现场只有这里
    知道，调用方和测试都得能看见。
    """
    paths = [p for p in backups_dir.glob(f"{kind}_*.zip")
             if parse_name(p.stem)[0] == kind and p.is_file()]
    paths.sort(key=lambda p: parse_name(p.stem)[1:])
    if not paths:
        return {"removed": 0, "failed": {}, "left": 0}
    sizes = _sizes(paths)
    doomed = set(paths[:-max(1, keep)])
    kept = [p for p in paths if p not in doomed]   # 仍是旧 → 新
    doomed |= _byte_doomed(kept, sizes, max_bytes, kind)
    protected = _referenced_by_survivors(backups_dir, doomed)
    if protected:
        logger.warning("轮转跳过 %d 份仍被更新的备份引用的基点：%s",
                       len(protected), "、".join(sorted(p.name for p in protected)))
        doomed -= protected
    removed, failed = _remove(paths, doomed)
    return {"removed": removed, "failed": failed, "left": len(paths) - removed}


def _referenced_by_survivors(backups_dir: Path, doomed: set) -> set:
    """挑出「活着的那份备份还沿 base 引用着」的待删文件。

    增量不是独立包：删掉某个基点，后面整串立刻变成永远恢复不了的死包——而
    界面上它们看着一切正常，直到某天点「恢复」才报错。宁可多留几份，也不
    自动制造孤儿；要腾空间请手动删整条链。

    扫的是整个目录而不是当前轮转的那一类：删全量时，引用它的增量在另一类里。
    """
    needed = set()
    for path in sorted(backups_dir.glob("*.zip")):
        if path not in doomed and parse_name(path.stem)[0] in FOLDER_KINDS:
            needed |= _base_chain_names(path)
    return {p for p in doomed if p.name in needed}


def _base_chain_names(path: Path) -> set:
    """一份备份沿 base 引用到的所有文件名（只走增量段，走到全量就停）。"""
    names, node, seen = set(), path, {path.name}
    while True:
        try:
            manifest = read_manifest(node)
        except AppError:
            return names
        if manifest.get("kind") != "incr":
            return names
        base = manifest.get("base") or ""
        if not base or base in seen:
            return names
        seen.add(base)
        names.add(base)
        node = node.parent / base
        if not node.is_file():
            return names


def parse_name(stem: str) -> tuple[str, str, int]:
    """full_20261030_120000[_7] → (kind, 时间戳, 序号)；认不出序号按 1。"""
    kind, _, rest = stem.partition("_")
    if kind not in FOLDER_KINDS:
        return "other", "", 0
    stamp = rest[:STAMP_LEN]
    try:
        datetime.strptime(stamp, STAMP_FMT)
    except ValueError:
        return kind, "", 0
    tail = rest[STAMP_LEN:]
    seq = int(tail[1:]) if tail.startswith("_") and tail[1:].isdigit() else 1
    return kind, stamp, seq
