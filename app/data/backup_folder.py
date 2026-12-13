"""全量 / 增量备份：把核心 JSON 与附件打进同一个 zip。

全量 = 核心 JSON + 全部附件；增量 = 以最近一份全量 / 增量为基点，只写变化的附件。
manifest 里保留完整附件快照索引（相对路径 → 字节数 + mtime_ns）以及本次 changed /
deleted，所以增量可以连续接力（全量 → 增量1 → 增量2 依次叠）。
附件用 ZIP_STORED 原样写入，视频之类本来压不动，省一次 CPU；JSON 走 DEFLATED。

还原在 backup_restore.py::FolderRestore：沿 base 链还原到 restore/<备份名>/。
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import threading
import zipfile
from datetime import datetime
from pathlib import Path

from app.config import CONFIG
from app.data import content_files
from app.data.backup_archive import MANIFEST_NAME, MANIFEST_VERSION
from app.data.backup_snapshot import (
    DEFAULT_MAX_BYTES, FOLDER_KINDS, chain_problem, core_files, latest_base, load_index,
    next_name, prune, scan_attachments,
)
from app.errors import BUSY, STORE_FAILED, AppError, invalid_arg

logger = logging.getLogger(__name__)

DISPLAY_FMT = "%Y-%m-%d %H:%M:%S"
CHUNK = 1024 * 1024
SPACE_MARGIN = 512 * 1024 * 1024       # 写包之外还要留的余量：元数据 / 系统缓存 / 别的程序
STALE_GLOB = ".*.zip.tmp"              # 上次进程被杀时没来得及换名的半截包


def missing_core(data_dir: Path) -> list[str]:
    """核心文件缺哪些。正文认分片目录，也认迁移前的 node_contents.json。

    2026-12-09 起正文在 data/contents/ 分片里，磁盘上不再有 node_contents.json；
    只按旧文件名点卯的话，全量备份会被一句「数据文件缺失」永久挡死（用户实测）。
    """
    missing = [] if (data_dir / "garden.json").is_file() else ["garden.json"]
    if not content_files.is_ready(data_dir) \
            and not (data_dir / "node_contents.json").is_file():
        missing.append("node_contents.json（或分片目录 contents/）")
    return missing


class FolderBackup:
    """全量 / 增量写入器。同一把锁与核心备份互斥，job 供前端轮询 stats 拿进度。"""

    def __init__(self, data_dir, backups_dir, attachments_dir, lock):
        self.data_dir = Path(data_dir)
        self.backups_dir = Path(backups_dir)
        self.attachments_dir = Path(attachments_dir) if attachments_dir else None
        self.lock = lock
        self.job = None
        self._thread = None
        self._stop = threading.Event()     # 关窗时叫停，别让半截 15 GB 的 tmp 留在盘上

    # ------------------------------------------------------------ 对外
    def snapshot(self) -> dict | None:
        return dict(self.job) if self.job else None

    def start(self, kind: str) -> dict:
        """校验能做的都在这儿做完，返回即开跑；结果靠 stats().job 轮询。"""
        if kind not in FOLDER_KINDS:
            raise invalid_arg(f"不支持的备份类型：{kind}")
        self._precheck(kind)
        if not self.lock.acquire(blocking=False):
            raise AppError(BUSY, "已有备份、恢复或导回正在进行，请稍后再试")
        try:
            self._stop.clear()
            _clean_stale(self.backups_dir)
            name = next_name(self.backups_dir, kind)
            self.job = new_job(kind, name)
        except Exception:
            self.lock.release()
            raise
        self._thread = threading.Thread(target=self._thread_main, args=(kind, name), daemon=True)
        self._thread.start()
        return {"started": True, "kind": kind, "name": name, "job": self.snapshot()}

    def run(self, kind: str) -> dict:
        """同步跑一份（单测用）。失败会抛错，job 里同样留下 error。"""
        if kind not in FOLDER_KINDS:
            raise invalid_arg(f"不支持的备份类型：{kind}")
        self._precheck(kind)
        if not self.lock.acquire(blocking=False):
            raise AppError(BUSY, "已有备份、恢复或导回正在进行，请稍后再试")
        try:
            self._stop.clear()
            _clean_stale(self.backups_dir)
            name = next_name(self.backups_dir, kind)
            self.job = new_job(kind, name)
            return self._execute(kind, name)
        finally:
            self.lock.release()

    def stop(self, wait: float = 2.0) -> None:
        """叫停正在写的包并等它收尾；等不到也不强杀，半截 tmp 留给下次 start 清。

        主线程退出时 daemon 线程会被直接掐掉，zip 的 finally 来不及跑——一份 15 GB
        的全量就变成盘上一个永远用不上的隐藏包。正常关窗走这条路，至少能删干净。
        """
        self._stop.set()
        thread = self._thread
        if thread and thread.is_alive():
            thread.join(timeout=wait)
            if thread.is_alive():
                logger.warning("备份线程 %.1f 秒内没有停下，半截临时包留到下次备份时清理", wait)

    # ------------------------------------------------------------ 任务
    def _thread_main(self, kind: str, name: str) -> None:
        _background_priority()
        try:
            self._execute(kind, name)
        except _Stopped:
            logger.info("备份已取消：%s", name)
        except Exception:                       # noqa: BLE001 - 已写进 job，线程安静收尾
            logger.debug("背景备份结束：%s", name)
        finally:
            self._thread = None
            self.lock.release()

    def _execute(self, kind: str, name: str) -> dict:
        try:
            result = self._build(kind, name)
        except AppError as exc:
            self._fail(exc.message)
            raise
        except Exception as exc:                # noqa: BLE001 - 转成 job 里的可读错误
            logger.exception("备份失败")
            self._fail(str(exc) or "备份失败")
            raise
        self._done(result)
        return result

    def _fail(self, message: str) -> None:
        if self.job:
            self.job.update(state="error", error=message,
                            finished_at=datetime.now().strftime(DISPLAY_FMT))

    def _done(self, result: dict) -> None:
        if self.job:
            self.job.update(state="done", bytes=result["bytes"], base=result["base"],
                            deleted=result["deleted"], skipped=result["skipped"],
                            finished_at=datetime.now().strftime(DISPLAY_FMT))

    # ------------------------------------------------------------ 写入
    def _build(self, kind: str, name: str) -> dict:
        max_bytes = int(CONFIG.get("backup_max_bytes", DEFAULT_MAX_BYTES))
        plan = self._plan(kind)
        self._set_totals(plan)
        _warn_oversized(plan, max_bytes)
        _require_space(self.backups_dir, plan)
        target = self.backups_dir / name
        tmp = target.with_name(f".{name}.tmp")
        done = False
        try:
            self.backups_dir.mkdir(parents=True, exist_ok=True)
            self._write_package(tmp, plan)
            os.replace(tmp, target)
            done = True
        except OSError as exc:
            raise AppError(STORE_FAILED, f"写备份失败：{exc}") from exc
        finally:
            if not done:                    # zipfile 的 RuntimeError 不是 OSError，也得清
                _drop(tmp)
        prune(self.backups_dir, kind, int(CONFIG.get(f"backup_keep_{kind}", 10)),
              max_bytes=max_bytes)
        return _result(target, plan)

    def _plan(self, kind: str) -> dict:
        index = scan_attachments(self.attachments_dir)
        core = core_files(self.data_dir)
        base, deleted = "", []
        if kind == "full":
            changed = sorted(index)
        else:
            base_path = latest_base(self.backups_dir)
            base = base_path.name
            old = load_index(base_path)
            changed = sorted(rel for rel, meta in index.items() if old.get(rel) != meta)
            deleted = sorted(set(old) - set(index))
        return {"kind": kind, "base": base, "index": index, "changed": changed,
                "deleted": deleted, "core": core, "skipped": []}

    def _write_package(self, tmp: Path, plan: dict) -> None:
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_STORED, allowZip64=True) as zf:
            for name, raw, _entry in plan["core"]:
                zf.writestr(name, raw, compress_type=zipfile.ZIP_DEFLATED)
                self._bump(len(raw))
            written = self._write_attachments(zf, plan)
            _write_manifest(zf, plan, written)

    def _write_attachments(self, zf: zipfile.ZipFile, plan: dict) -> list[str]:
        written = []
        for rel in plan["changed"]:
            src = self.attachments_dir / rel
            try:
                fh = open(src, "rb")            # 源文件打不开可跳过；写失败是整份失败，不能吞
            except OSError as exc:
                logger.warning("跳过读取失败的附件 %s：%s", src, exc)
                plan["skipped"].append(rel)
                continue
            # 单个附件可能超过 2GB（视频）；不预留 zip64 头会在收尾时直接报错
            with fh, zf.open(f"attachments/{rel}", "w", force_zip64=True) as out:
                size = self._pump(fh, out)
            # 清单记**实际写进去**的字节，不回填扫描时的数字：扫描到落包之间文件
            # 被改写时，索引若写旧值，这份包以后每个读者都判定「大小与索引不符」，
            # 一个附件就能让整份备份永远还原不了（老实现就是这么废掉整条链的）。
            plan["index"][rel] = {**plan["index"][rel], "bytes": size}
            written.append(rel)
            if self.job:
                self.job["files_done"] += 1
        return written

    def _pump(self, fh, out) -> int:
        """转发一块附件，返回实际写出的字节数（清单用它对账）。"""
        total = 0
        while True:
            if self._stop.is_set():
                raise _Stopped()
            chunk = fh.read(CHUNK)
            if not chunk:
                return total
            out.write(chunk)
            total += len(chunk)
            self._bump(len(chunk))

    def _bump(self, size: int) -> None:
        if self.job:
            self.job["bytes_done"] += size

    def _set_totals(self, plan: dict) -> None:
        if not self.job:
            return
        core_bytes = sum(len(raw) for _n, raw, _e in plan["core"])
        picked = sum(plan["index"][rel]["bytes"] for rel in plan["changed"])
        self.job.update(bytes_total=core_bytes + picked,
                        files_total=len(plan["core"]) + len(plan["changed"]))

    # ------------------------------------------------------------ 前置校验
    def _precheck(self, kind: str) -> None:
        missing = missing_core(self.data_dir)
        if missing:
            raise AppError(STORE_FAILED, f"数据文件缺失：{'、'.join(missing)}")
        if not self.attachments_dir or not self.attachments_dir.is_dir():
            raise AppError(STORE_FAILED, "附件目录不存在，无法做全量备份")
        if kind == "incr":
            base = latest_base(self.backups_dir)
            if not base:
                raise invalid_arg("还没有全量备份，先做一次全量再生成增量")
            # 基点存在 ≠ 这条链还回得到全量：全量被改名 / 被删过时，新做的增量
            # 一出生就是永远恢复不了的死包，而创建时一切看起来正常。
            problem = chain_problem(base)
            if problem:
                raise AppError(STORE_FAILED,
                               f"上次的增量链已断（{problem}），先做一次全量再重开增量")


class _Stopped(AppError):
    """应用关窗时从写入循环里掀桌；走 AppError 才不会被 _execute 记成崩溃。"""

    def __init__(self):
        super().__init__(BUSY, "应用退出，备份已取消")


def _clean_stale(backups_dir: Path) -> None:
    """清掉上次进程被杀时留下的半截包：它没有清单，恢复不了，只是白占一份全量的盘。

    只在拿到备份锁、准备开始新任务时调用，此时不会有别的备份线程正在写同一个目录。
    """
    removed = 0
    for tmp in backups_dir.glob(STALE_GLOB):
        try:
            size = tmp.stat().st_size
            tmp.unlink()
        except OSError as exc:
            logger.warning("清理上次中断的临时备份失败 %s：%s", tmp, exc)
            continue
        removed += 1
        logger.info("已清理上次中断的临时备份：%s（%.1f GiB）", tmp.name, size / 1024 ** 3)
    if removed:
        logger.info("共清理 %d 份未完成的临时包", removed)


def _plan_bytes(plan: dict) -> int:
    core = sum(len(raw) for _name, raw, _entry in plan["core"])
    return core + sum(plan["index"][rel]["bytes"] for rel in plan["changed"])


def _require_space(backups_dir: Path, plan: dict) -> None:
    """写包前先看余量：15 GiB 的全量写到一半才发现盘满，留下的半截包比不备份更糟。"""
    need = _plan_bytes(plan)
    probe = backups_dir if backups_dir.exists() else backups_dir.parent
    try:
        free = shutil.disk_usage(probe).free
    except OSError as exc:
        logger.warning("无法读取备份目录的磁盘余量 %s：%s", probe, exc)
        return
    if need + SPACE_MARGIN > free:
        raise AppError(
            STORE_FAILED,
            f"磁盘空间不足：这份备份约需 {need / 1024 ** 3:.1f} GB，"
            f"可用 {free / 1024 ** 3:.1f} GB；先删旧备份或腾出空间再试")


def _background_priority() -> None:
    """备份线程降到后台优先级：同一进程里还跑着 Tk / WebView2，顺序写 15 GB 会把界面拖死。"""
    if os.name != "nt":
        return
    try:
        import ctypes                # 只有 Windows 需要；延迟导入，别的平台不背依赖

        kernel32 = ctypes.windll.kernel32
        kernel32.SetThreadPriority(kernel32.GetCurrentThread(), -1)   # BELOW_NORMAL
    except Exception as exc:         # noqa: BLE001 - 降优先级失败不该让备份做不成
        logger.debug("设置备份线程优先级失败：%s", exc)


def new_job(kind: str, name: str) -> dict:
    return {"kind": kind, "name": name, "state": "running", "bytes_done": 0,
            "bytes_total": 0, "files_done": 0, "files_total": 0,
            "started_at": datetime.now().strftime(DISPLAY_FMT), "finished_at": "",
            "error": "", "base": "", "deleted": 0, "bytes": 0, "skipped": 0}


def _write_manifest(zf: zipfile.ZipFile, plan: dict, written: list[str]) -> None:
    skipped = set(plan["skipped"])
    manifest = {
        "version": MANIFEST_VERSION,
        "kind": plan["kind"],
        "created_at": datetime.now().strftime(DISPLAY_FMT),
        "base": plan["base"],
        "core": [entry for _name, _raw, entry in plan["core"]],
        "attachments": {rel: meta for rel, meta in plan["index"].items()
                        if rel not in skipped},
        "changed": written,
        "deleted": plan["deleted"],
    }
    zf.writestr(MANIFEST_NAME, json.dumps(manifest, ensure_ascii=False, indent=2),
                compress_type=zipfile.ZIP_DEFLATED)


def _warn_oversized(plan: dict, max_bytes: int) -> None:
    """全量会把活库附件整份再打一遍，动手前先把量级讲清楚。

    这些文件本体仍在活库里，备份的主要价值是历史快照与索引；日志里点明这一点，
    免得用户以为磁盘被悄悄吃掉。
    """
    if plan["kind"] != "full" or max_bytes <= 0:
        return
    picked = sum(plan["index"][rel]["bytes"] for rel in plan["changed"])
    if picked <= max_bytes:
        return
    logger.warning(
        "全量备份将打包 %.2f GiB 附件副本（单类上限 %.2f GiB）；"
        "文件本体仍在活库，备份价值主要是历史快照；写完只留最新一份全量，旧包会被删掉",
        picked / 1024 ** 3, max_bytes / 1024 ** 3)


def _drop(tmp: Path) -> None:
    try:
        tmp.unlink(missing_ok=True)
    except OSError as exc:
        logger.warning("清理临时备份失败 %s：%s", tmp, exc)


def _result(target: Path, plan: dict) -> dict:
    try:
        size = target.stat().st_size
    except OSError:
        size = 0
    return {"name": target.name, "kind": plan["kind"], "bytes": size,
            "files": len(plan["changed"]) - len(plan["skipped"]),
            "deleted": len(plan["deleted"]), "base": plan["base"],
            "skipped": len(plan["skipped"])}
