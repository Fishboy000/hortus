"""全量 / 增量还原前的只读规划：沿 base 链找回全量、校验核心、定位附件来源。

不写任何文件。还原点那份 manifest 的附件索引就是最终要落盘的文件全集；每个附件
到链上最新的、真正含它的 zip 里取，缺基点 / 缺附件 / 大小对不上都在这里报错。
"""

from __future__ import annotations

import hashlib
import json
import logging
import shutil
import zipfile
from pathlib import Path, PurePosixPath

from app.data.backup_archive import (
    CORE_NAMES, MANIFEST_NAME, MANIFEST_VERSION, OPTIONAL_NAMES, RESTORE_MAX_BYTES,
    validate_core_docs,
)
from app.data.backup_snapshot import FOLDER_KINDS, parse_name
from app.errors import NOT_FOUND, STORE_FAILED, AppError, invalid_arg

logger = logging.getLogger(__name__)

MAX_CHAIN = 100
SPACE_MARGIN = 1024 * 1024


def plan_snapshot(backups_dir: Path, name: str) -> dict:
    """校验、链路、取源一次做完；还原与导回共用，任何问题都在写盘前抛出来。

    `unsourced` 是「链上找不到原件」的附件清单，**不在这里报错**：导回时当前库里
    已有的附件根本不需要从链上取，由调用方按自己的规矩决定要不要拦（见
    `_require_sources` 与 `plan_import`）。
    """
    name = str(name or "").strip()
    if not name or Path(name).name != name or not name.lower().endswith(".zip"):
        raise invalid_arg(f"备份文件名不合法：{name!r}")
    target = Path(backups_dir) / name
    if not target.is_file():
        raise AppError(NOT_FOUND, "备份不存在，可能已被删除")
    chain = _load_chain(target)
    manifest = chain[0][1]
    index = _index(manifest)
    core, docs = _core_docs(chain[0][0], manifest)
    sources, unsourced, mismatched = _sources(chain, index)
    total = sum(m["bytes"] for m in index.values()) + sum(len(raw) for raw in core.values())
    return {"name": target.name, "kind": manifest["kind"],
            "created_at": manifest.get("created_at", ""), "chain": [p for p, _m in chain],
            "index": index, "sources": sources, "unsourced": unsourced,
            "mismatched": mismatched, "core": core, "docs": docs, "bytes": total}


def require_sources(plan: dict) -> None:
    """还原到文件夹必须每个附件都能从链上取到，缺一个就不完整。"""
    missing = plan.get("unsourced") or []
    if not missing:
        return
    bad = plan.get("mismatched") or {}
    detail = ""
    if bad:
        rel, (zip_name, size) = next(iter(bad.items()))
        detail = (f"；其中 {len(bad)} 个在链上找到的字节数与索引不符"
                  f"（如 {rel}：{zip_name} 里 {size} 字节，索引 {plan['index'][rel]['bytes']} 字节）")
    raise AppError(STORE_FAILED, f"备份链缺少 {len(missing)} 个附件"
                                 f"（如 {_head(missing)}），无法完整还原{detail}")


def bases_map(backups_dir: Path) -> dict[str, str]:
    """{包名: 基点名}。全量给空串；清单读不出来或文件名认不出的包不在表里。"""
    out: dict[str, str] = {}
    root = Path(backups_dir)
    if not root.is_dir():
        return out
    for path in root.glob("*.zip"):
        if not path.is_file() or parse_name(path.stem)[0] not in FOLDER_KINDS:
            continue
        try:
            manifest = _manifest(path)
        except AppError:
            continue
        base = manifest.get("base")
        out[path.name] = base if isinstance(base, str) else ""
    return out


def _children_map(backups_dir: Path) -> tuple[dict[str, list[str]], dict[str, str]]:
    bases = bases_map(backups_dir)
    children: dict[str, list[str]] = {}
    for child, base in bases.items():
        if base:
            children.setdefault(base, []).append(child)
    return children, bases


def _descend(children: dict[str, list[str]], name: str) -> set[str]:
    """直接或间接依赖 `name` 的包名集合。"""
    seen, stack = set(), list(children.get(name, []))
    while stack:
        cur = stack.pop()
        if cur in seen:
            continue
        seen.add(cur)
        stack.extend(children.get(cur, []))
    seen.discard(name)
    return seen


def chain_index(backups_dir: Path) -> dict[str, dict]:
    """每份包在链上的位置：{名字: {base, dependents}}。

    `dependents` 是直接或间接依赖它的包数（不含自己）：删除入口与列表展示共用
    这一份口径，避免「界面说 2 份、后端拦 3 份」。
    """
    children, bases = _children_map(backups_dir)
    return {name: {"base": base, "dependents": len(_descend(children, name))}
            for name, base in bases.items()}


def descendants(backups_dir: Path, name: str) -> list[str]:
    """直接或间接依赖 `name` 的包名，最新的在前——删链只能从最新往回删。"""
    children, _bases = _children_map(backups_dir)
    return sorted(_descend(children, name),
                  key=lambda n: parse_name(Path(n).stem)[1:], reverse=True)


def _head(rels: list) -> str:
    return "、".join(rels[:3])


def plan_restore(backups_dir: Path, name: str, restore_dir: Path) -> dict:
    """在快照规划上加还原落点与空间检查。"""
    plan = plan_snapshot(backups_dir, name)
    require_sources(plan)                      # 导出到文件夹：一个附件都不能缺
    dest = Path(restore_dir) / Path(plan["name"]).stem
    if dest.exists():
        raise invalid_arg(f"还原目录已存在：{dest}（先移走或改名再还原）")
    ensure_space(Path(restore_dir), plan["bytes"])
    return {**plan, "target": dest}


def _load_chain(target: Path) -> list[tuple[Path, dict]]:
    """从还原点沿 manifest.base 找回全量：[(zip, manifest), ...] 新 → 旧。"""
    chain, seen = [], {target.name}
    path, manifest = target, _manifest(target)
    while True:
        kind = manifest.get("kind")
        if kind not in FOLDER_KINDS:
            raise invalid_arg("只有全量 / 增量备份可以导回或还原到文件夹")
        chain.append((path, manifest))
        if kind == "full":
            return chain
        path = _base_of(path, manifest, seen)
        manifest = _manifest(path)


def _base_of(path: Path, manifest: dict, seen: set) -> Path:
    """校验 base 名字并在同目录解析出文件；缺 base / 成环 / 已轮转都报错。"""
    base = manifest.get("base") or ""
    if not base:
        raise AppError(STORE_FAILED, f"增量备份 {path.name} 缺少基点")
    if base in seen or len(seen) >= MAX_CHAIN:
        raise AppError(STORE_FAILED, "备份链出现循环，拒绝还原")
    if Path(base).name != base or parse_name(Path(base).stem)[0] not in FOLDER_KINDS:
        raise AppError(STORE_FAILED, f"基点备份名不合法：{base}")
    seen.add(base)
    resolved = path.parent / base
    if not resolved.is_file():
        raise AppError(STORE_FAILED, f"基点备份不存在：{base}（可能已被轮转清理）")
    return resolved


def _manifest(path: Path) -> dict:
    try:
        with zipfile.ZipFile(path) as zf:
            manifest = json.loads(zf.read(MANIFEST_NAME).decode("utf-8"))
    except Exception as exc:                    # noqa: BLE001 - 外部文件，损坏按读不了处理
        raise AppError(STORE_FAILED, f"读取备份清单失败：{exc}") from exc
    if not isinstance(manifest, dict) or manifest.get("version") != MANIFEST_VERSION:
        raise AppError(STORE_FAILED, f"{path.name} 的清单版本不受支持")
    return manifest


def _index(manifest: dict) -> dict:
    index = manifest.get("attachments")
    if not isinstance(index, dict):
        raise AppError(STORE_FAILED, "备份清单缺少附件索引，无法还原")
    clean, folded = {}, {}
    for rel, meta in index.items():
        if not isinstance(meta, dict) or not isinstance(meta.get("bytes"), int) or meta["bytes"] < 0:
            raise AppError(STORE_FAILED, f"附件索引条目损坏：{rel!r}")
        key = _safe_rel(rel)
        if key.casefold() in folded:            # Windows 下 A.txt 与 a.txt 是同一个文件
            raise AppError(STORE_FAILED, f"附件索引路径重复：{rel!r}")
        folded[key.casefold()] = key
        clean[key] = meta
    _check_layout(folded)
    return clean


def _check_layout(folded: dict) -> None:
    """索引里不能既有文件 x 又有子路径 x/y，否则落盘顺序决定谁覆盖谁。"""
    for key in folded.values():
        parts = key.split("/")
        for cut in range(1, len(parts)):
            if "/".join(parts[:cut]).casefold() in folded:
                raise AppError(STORE_FAILED, f"附件索引路径冲突：{key!r}")


def _safe_rel(rel: object) -> str:
    """备份里的相对路径：拒绝绝对路径、..、反斜杠、盘符与非规范写法，落盘只会在还原根下。"""
    if not isinstance(rel, str) or not rel or "\\" in rel or ":" in rel or "\x00" in rel:
        raise AppError(STORE_FAILED, f"备份里的附件路径不安全：{rel!r}")
    pure = PurePosixPath(rel)
    key = pure.as_posix()
    # 非规范写法（./a、a//b、a/./b、dir/、.）会让两个索引项落到同一个文件
    if pure.is_absolute() or ".." in pure.parts or key in ("", ".") or key != rel:
        raise AppError(STORE_FAILED, f"备份里的附件路径不安全：{rel!r}")
    return key


def _core_docs(path: Path, manifest: dict) -> tuple[dict, dict]:
    """读出还原点的两份核心 JSON，逐项校验 bytes + sha256 + 结构。"""
    entries = {e["name"]: e for e in manifest.get("core") or []
               if isinstance(e, dict) and isinstance(e.get("name"), str)}
    raws, docs = {}, {}
    try:
        with zipfile.ZipFile(path) as zf:
            names = set(zf.namelist())
            wanted = list(CORE_NAMES) + [n for n in OPTIONAL_NAMES if n in entries]
            for name in wanted:
                raws[name] = _one_core(zf, name, names, entries.get(name))
                docs[name] = _json_doc(raws[name], name)
    except AppError:
        raise
    except Exception as exc:                    # noqa: BLE001 - 外部 zip 的损坏形式很多
        raise AppError(STORE_FAILED, f"读取核心文件失败：{exc}") from exc
    validate_core_docs(docs)
    return raws, docs


def _one_core(zf: zipfile.ZipFile, name: str, names: set, entry) -> bytes:
    if not isinstance(entry, dict) or name not in names:
        raise AppError(STORE_FAILED, f"备份里缺少核心文件 {name}")
    size = zf.getinfo(name).file_size
    if size != entry.get("bytes") or size > RESTORE_MAX_BYTES:
        raise AppError(STORE_FAILED, f"{name} 大小与清单不符")
    raw = zf.read(name)
    if hashlib.sha256(raw).hexdigest() != entry.get("sha256"):
        raise AppError(STORE_FAILED, f"{name} 校验失败，备份可能损坏")
    return raw


def _json_doc(raw: bytes, name: str):
    try:
        return json.loads(raw.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise AppError(STORE_FAILED, f"{name} 不是合法 JSON：{exc}") from exc


def _sources(chain: list[tuple[Path, dict]], index: dict) -> tuple[dict, list, dict]:
    """每个附件都由链上最新的、且字节数与索引一致的那份 zip 提供。

    大小对不上就跳过这份、继续往旧找：同一个文件在更旧的包里可能存着与索引对得上
    的那一版（典型来源是「备份途中文件被改写」——索引记扫描时的字节、包里装写入时
    的字节）。以前第一份不符就直接抛错，一个附件能废掉整份包的还原与导回，而包本身
    完全读得出来。全都对不上才算缺件。

    返回 (来源, 缺件清单, {缺件: (提供者, 包内实际字节)})；缺件不在这里抛：
    导回时当前库已有的附件不必从链上取，是否放行由调用方按需判断。
    """
    wanted = {f"attachments/{rel}": (rel, meta["bytes"]) for rel, meta in index.items()}
    found: dict[str, str] = {}
    bad: dict[str, tuple[str, int]] = {}
    for path, _manifest in chain:               # 新 → 旧：先命中最新那份
        _fill(found, bad, path.name, _zip_sizes(path), wanted)
        if len(found) == len(wanted):
            break
    missing = [rel for rel in index if rel not in found]
    return found, missing, {rel: bad[rel] for rel in missing if rel in bad}


def _fill(found: dict, bad: dict, zip_name: str, sizes: dict, wanted: dict) -> None:
    for member, (rel, size) in wanted.items():
        if rel in found or member not in sizes:
            continue
        if sizes[member] != size:
            bad.setdefault(rel, (zip_name, sizes[member]))
            continue
        found[rel] = zip_name


def _zip_sizes(path: Path) -> dict:
    try:
        with zipfile.ZipFile(path) as zf:
            return {info.filename: info.file_size for info in zf.infolist()}
    except Exception as exc:                    # noqa: BLE001 - 外部文件，损坏按读不了处理
        raise AppError(STORE_FAILED, f"读取备份失败：{exc}") from exc


def ensure_space(root: Path, need: int) -> None:
    path = root
    while not path.exists() and path.parent != path:
        path = path.parent
    try:
        free = shutil.disk_usage(path).free
    except OSError as exc:
        logger.warning("无法读取磁盘余量 %s：%s", path, exc)
        return
    if need + SPACE_MARGIN > free:
        need_mb, free_mb = need // (1024 * 1024), free // (1024 * 1024)
        raise AppError(STORE_FAILED, f"磁盘空间不足：约需 {need_mb} MB，可用 {free_mb} MB")
