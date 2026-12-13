"""把「全量 + 后面的增量」合并成一份自包含的全量包。

增量只存变化文件，基线一删就再也拼不出完整还原点——这是格式本身的物理限制，
不是删除逻辑能绕开的。合并把整条链（最新那份 → 最旧的全量）逐条从 zip 里抄进
一个新包：不读活库、不重扫附件树，索引与核心都取自还原点自己的 manifest；新包
过一遍 `plan_snapshot` 校验之后才删旧链，任何一步失败都留着原件。

写的是 `.<名字>.zip.tmp`，成功后 `os.replace` 换名；进程被杀留下的半截包由
`backup_folder._clean_stale` 在下次拿到锁时清掉。
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import shutil
import zipfile
from datetime import datetime
from pathlib import Path

from app.data.backup_archive import MANIFEST_NAME, MANIFEST_VERSION
from app.data.backup_chain import ensure_space, plan_snapshot
from app.data.backup_snapshot import _unlink, referenced_bases
from app.errors import STORE_FAILED, AppError, invalid_arg

logger = logging.getLogger(__name__)

CHUNK = 1024 * 1024
DISPLAY_FMT = "%Y-%m-%d %H:%M:%S"


def foldable_problem(backups_dir: Path, name: str) -> str:
    """能不能合并：空串表示可以，否则一句人话（UI 直接显示）。"""
    try:
        plan = plan_snapshot(backups_dir, name)
    except AppError as exc:
        return exc.message
    if name in referenced_bases(backups_dir):
        return "后面还有更新的增量引用它；请对最新那份增量做合并"
    if len(plan["chain"]) < 2:
        return "这份备份本身就是单份全量，没有要合并的增量"
    if plan["unsourced"]:
        return f"链上缺 {len(plan['unsourced'])} 个附件，合并出来的包也还原不了"
    return ""


def fold_chain(backups_dir: Path, name: str, target: Path,
               job: dict | None = None) -> dict:
    """把 `name` 这条链合并成 `target`（一份新全量），成功后才删旧链。"""
    backups_dir = Path(backups_dir)
    target = Path(target)
    plan = plan_snapshot(backups_dir, name)
    total = (sum(meta["bytes"] for meta in plan["index"].values())
             + sum(len(raw) for raw in plan["core"].values()))
    ensure_space(backups_dir, total)
    if job is not None:
        job.update(bytes_total=total,
                   files_total=len(plan["core"]) + len(plan["index"]))

    tmp = target.with_name("." + target.name + ".tmp")
    try:
        _write_package(tmp, backups_dir, plan, job)
        os.replace(tmp, target)
    except OSError as exc:
        _drop(tmp)
        raise AppError(STORE_FAILED, f"合并写入失败：{exc}") from exc
    except Exception:
        _drop(tmp)
        raise
    _check_target(backups_dir, target, plan)
    removed, kept = _drop_chain(plan["chain"])
    return {"name": target.name, "kind": "full", "bytes": target.stat().st_size,
            "files": len(plan["index"]), "removed": removed, "kept": kept,
            "folded": name, "at": datetime.now().strftime(DISPLAY_FMT)}


def _check_target(backups_dir: Path, target: Path, plan: dict) -> None:
    """新包自己都过不了校验，不能拿它换掉旧链。"""
    try:
        _verify(backups_dir, target, plan)
    except AppError:
        _drop(target)
        raise


def _write_package(tmp: Path, backups_dir: Path, plan: dict, job: dict | None) -> None:
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_STORED, allowZip64=True) as out:
        for core_name, raw in plan["core"].items():
            out.writestr(core_name, raw, compress_type=zipfile.ZIP_DEFLATED)
            _bump(job, len(raw), 1)
        for src_name in _by_source(plan):
            rels = _copy_source(out, backups_dir, src_name, plan)
            _bump(job, sum(plan["index"][rel]["bytes"] for rel in rels), len(rels))
        manifest = _manifest(plan)
        out.writestr(MANIFEST_NAME,
                     json.dumps(manifest, ensure_ascii=False, indent=2),
                     compress_type=zipfile.ZIP_DEFLATED)


def _copy_source(out: zipfile.ZipFile, backups_dir: Path, src_name: str,
                 plan: dict) -> list[str]:
    """同一份来源 zip 只开一次，整批附件顺着往里抄；返回抄了哪些。"""
    rels = [rel for rel in sorted(plan["index"]) if plan["sources"][rel] == src_name]
    with zipfile.ZipFile(backups_dir / src_name) as src:
        for rel in rels:
            _copy_one(src, out, rel)
    return rels


def _by_source(plan: dict) -> dict[str, list[str]]:
    """同一份 zip 只开一次：1181 个附件逐个开包会把 15 GB 的合并拖成几倍时间。"""
    grouped: dict[str, list[str]] = {}
    for rel in sorted(plan["index"]):
        grouped.setdefault(plan["sources"][rel], []).append(rel)
    return grouped


def _copy_one(src: zipfile.ZipFile, out: zipfile.ZipFile, rel: str) -> None:
    member = f"attachments/{rel}"
    # 单个附件可能超过 2GB（视频）；不预留 zip64 头会在收尾时直接报错
    with src.open(member) as fh, out.open(member, "w", force_zip64=True) as dst:
        shutil.copyfileobj(fh, dst, CHUNK)


def _manifest(plan: dict) -> dict:
    """新包按「全量」写：base 空、changed 即全集、deleted 空、核心摘要现算。"""
    return {
        "version": MANIFEST_VERSION,
        "kind": "full",
        "created_at": datetime.now().strftime(DISPLAY_FMT),
        "base": "",
        "core": [{"name": name, "bytes": len(raw),
                  "sha256": hashlib.sha256(raw).hexdigest()}
                 for name, raw in plan["core"].items()],
        "attachments": plan["index"],
        "changed": sorted(plan["index"]),
        "deleted": [],
    }


def _verify(backups_dir: Path, target: Path, plan: dict) -> None:
    """新包必须能被还原链读懂：索引一致、附件全有、核心摘要对得上。"""
    try:
        check = plan_snapshot(backups_dir, target.name)
    except AppError as exc:
        raise AppError(STORE_FAILED, f"合并出来的备份校验失败：{exc.message}") from exc
    if check["unsourced"]:
        raise AppError(STORE_FAILED,
                       f"合并出来的备份缺 {len(check['unsourced'])} 个附件，已放弃")
    if set(check["index"]) != set(plan["index"]):
        raise AppError(STORE_FAILED, "合并出来的备份索引与来源不一致，已放弃")
    if check["docs"] != plan["docs"]:
        raise AppError(STORE_FAILED, "合并出来的核心数据与来源不一致，已放弃")


def _drop_chain(paths: list[Path]) -> tuple[list[str], list[str]]:
    """从最新往最旧删；中间有一份删不掉就停手，免得把后面那份变成孤儿。"""
    removed, kept = [], []
    for index, path in enumerate(paths):
        why = _unlink(path)
        if why:
            kept = [p.name for p in paths[index:]]
            logger.warning("合并完成但旧包删不掉：%s（%s）；先留着，下次再清",
                           path.name, why)
            break
        removed.append(path.name)
    if removed:
        logger.info("链已合并，删掉旧包 %d 份：%s", len(removed), "、".join(removed))
    return removed, kept


def _bump(job: dict | None, size: int, files: int) -> None:
    if job is None:
        return
    job["bytes_done"] = job.get("bytes_done", 0) + size
    job["files_done"] = job.get("files_done", 0) + files


def _drop(path: Path) -> None:
    try:
        path.unlink(missing_ok=True)
    except OSError as exc:
        logger.warning("清理合并临时文件失败 %s：%s", path, exc)


def check_name(name: str) -> str:
    """只收 backups/ 下的文件名，挡住 `..\\` / 绝对路径。"""
    name = str(name or "").strip()
    if not name or Path(name).name != name or not name.lower().endswith(".zip"):
        raise invalid_arg(f"备份文件名不合法：{name!r}")
    return name


__all__ = ["foldable_problem", "fold_chain", "check_name"]


