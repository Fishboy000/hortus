"""全量 / 增量备份导回当前库。

只补当前库缺失的附件：已存在且大小一致视为同一份，大小不一致视为冲突并整单中止。
附件补齐后才原子覆盖两份核心 JSON（node_contents 先、garden 后），顺序与核心恢复
一致。失败只删本次新建的文件，现用数据与已有附件一个字节都不动；备份里有而当前库
多出来的附件不删，避免误伤备份之后新增的内容。
"""

from __future__ import annotations

import contextlib
import logging
import os
import stat
import tempfile
import threading
import zipfile
import zlib
from datetime import datetime
from pathlib import Path

from app.data.backup_archive import OPTIONAL_NAMES
from app.data.backup_chain import ensure_space, plan_snapshot
from app.data.backup_folder import CHUNK, DISPLAY_FMT, new_job
from app.data.json_store import atomic_write
from app.data import content_files
from app.errors import BUSY, STORE_FAILED, AppError, invalid_arg

logger = logging.getLogger(__name__)
CORE_ORDER = ("node_contents.json", "garden.json")


def plan_import(backups_dir, name, attachments_dir) -> dict:
    """链式规划 + 当前库附件对账；冲突、空间不足都在写盘前报出来。"""
    plan = plan_snapshot(backups_dir, name)
    root = Path(attachments_dir)
    missing, skipped, conflicts, blocked = _reconcile(root, plan["index"])
    _reject(conflicts, blocked)
    _require_from_chain(plan, missing)
    need = sum(plan["index"][rel]["bytes"] for rel in missing)
    ensure_space(root, need)
    return {**plan, "missing": missing, "skipped": skipped, "copy_bytes": need}


def _require_from_chain(plan: dict, missing: list) -> None:
    """只对「当前库也没有」的附件要求链上有原件。

    导回的语义是「把备份导回当前库，只补缺失的附件」：当前库里已有、大小一致的
    附件根本不会从链上拷，链上有没有它不影响这次导回。老规矩按整条链必须齐来判，
    会让「基点包被替换成精简版、但活库其实完好」的备份白白导不回来。
    """
    unsourced = set(plan.get("unsourced") or ())
    lack = [rel for rel in missing if rel in unsourced]
    if lack:
        head = "、".join(lack[:3])
        bad = plan.get("mismatched") or {}
        extra = f"（其中 {len(bad)} 个在链上找到的字节数与索引不符）" if bad else ""
        raise AppError(STORE_FAILED,
                       f"备份链缺少 {len(lack)} 个附件（如 {head}）{extra}，当前库里也没有，"
                       "无法导回；多半是基点全量包被替换或删减过")


def _reconcile(root: Path, index: dict) -> tuple[list, int, list, list]:
    """逐个附件对账：缺失 / 跳过 / 大小或类型冲突 / 中间目录被文件占住。"""
    missing, skipped, conflicts, blocked = [], 0, [], []
    for rel, meta in index.items():
        live = root / rel
        size = _live_size(live)
        if size is None:
            holder = _blocking_parent(root, rel)
            if holder:
                blocked.append((rel, holder))
            else:
                missing.append(rel)
        elif isinstance(size, str) or size != meta["bytes"]:
            conflicts.append((rel, size, meta["bytes"]))
        else:
            skipped += 1
    return missing, skipped, conflicts, blocked


def _reject(conflicts: list, blocked: list) -> None:
    if conflicts:
        head = "、".join(f"{rel}（现用 {live} / 备份 {bak} 字节）"
                         for rel, live, bak in conflicts[:3])
        raise AppError(STORE_FAILED,
                       f"当前库有 {len(conflicts)} 个附件与备份不一致（如 {head}），"
                       "已中止；请先移走这些文件再导回")
    if blocked:
        head = "、".join(f"{rel}（{name} 是文件）" for rel, name in blocked[:3])
        raise AppError(STORE_FAILED,
                       f"当前库有 {len(blocked)} 个位置被同名文件占住（如 {head}），"
                       "已中止；请先移走这些文件再导回")


def _live_size(path: Path) -> int | str | None:
    """当前库里的附件：不存在 → None，普通文件 → 字节数，其他（目录等）→ 类型描述。"""
    try:
        info = path.stat()
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise AppError(STORE_FAILED, f"读取当前附件失败 {path.name}：{exc}") from exc
    if not stat.S_ISREG(info.st_mode):
        return "目录" if stat.S_ISDIR(info.st_mode) else "非普通文件"
    return info.st_size


def _blocking_parent(root: Path, rel: str) -> str:
    """附件缺失时检查祖先：中间某级已经是同名的普通文件就返回它，否则返回空串。"""
    path = root
    for part in Path(rel).parts[:-1]:
        path = path / part
        try:
            if path.exists() and not path.is_dir():
                return part
        except OSError:
            return ""
    return ""


class FolderImport:
    """把一份全量 / 增量快照导回当前库。与备份 / 还原共用锁和 job 槽。"""

    def __init__(self, paths, owner, safety, store_get=None):
        """paths=(data_dir, backups_dir, attachments_dir)；owner 提供锁与 job 槽。"""
        data_dir, backups_dir, attachments_dir = paths
        self.data_dir = Path(data_dir)
        self.backups_dir = Path(backups_dir)
        self.attachments_dir = Path(attachments_dir) if attachments_dir else None
        self.lock = owner.lock
        self.owner = owner                       # FolderBackup：借它的 job 槽给前端轮询
        self.safety = safety                     # callable → 导回前的核心安全备份
        self.store_get = store_get               # 成功后让内存副本重读（延迟取，装配顺序）

    def start(self, name: str) -> dict:
        plan = self._plan(name)
        self._begin(plan)
        threading.Thread(target=self._thread_main, args=(plan,), daemon=True).start()
        return {"started": True, "kind": "import", "name": plan["name"],
                "job": self.owner.snapshot()}

    def run(self, name: str) -> dict:
        """同步跑一次（单测用）。失败抛错，job 里同样留下 error。"""
        plan = self._plan(name)
        self._begin(plan)
        try:
            return self._execute(plan)
        finally:
            self.lock.release()

    def _plan(self, name: str) -> dict:
        if not self.attachments_dir:
            raise invalid_arg("没有配置附件目录，无法导回")
        return plan_import(self.backups_dir, name, self.attachments_dir)

    def _begin(self, plan: dict) -> None:
        if not self.lock.acquire(blocking=False):
            raise AppError(BUSY, "已有备份、恢复或导回正在进行，请稍后再试")
        try:
            job = new_job("import", plan["name"])
            job.update(bytes_total=plan["copy_bytes"], files_total=len(plan["missing"]),
                       skipped=plan["skipped"], target=str(self.attachments_dir),
                       chain=[p.name for p in plan["chain"]])
            self.owner.job = job
        except Exception:
            self.lock.release()
            raise

    def _thread_main(self, plan: dict) -> None:
        try:
            self._execute(plan)
        except Exception:                       # noqa: BLE001 - 已写进 job，线程安静收尾
            logger.debug("后台导回结束：%s", plan["name"])
        finally:
            self.lock.release()

    def _execute(self, plan: dict) -> dict:
        try:
            result = self._run(plan)
        except AppError as exc:
            self._fail(exc.message)
            raise
        except Exception as exc:                # noqa: BLE001 - 转成 job 里的可读错误
            logger.exception("导回失败")
            self._fail(str(exc) or "导回失败")
            raise
        if self.owner.job:
            self.owner.job.update(state="done", bytes=result["bytes"],
                                  files=result["copied"], skipped=result["skipped"],
                                  safety=result["safety"], chain=result["chain"],
                                  finished_at=datetime.now().strftime(DISPLAY_FMT))
        return result

    def _fail(self, message: str) -> None:
        if self.owner.job:
            self.owner.job.update(state="error", error=message,
                                  finished_at=datetime.now().strftime(DISPLAY_FMT))

    def _run(self, plan: dict) -> dict:
        safety = self._make_safety()
        created = _Created()
        try:
            self._copy_missing(plan, created)
            self._replace_core(plan)
        except Exception:
            created.rollback()
            raise
        return {"name": plan["name"], "kind": plan["kind"], "safety": safety,
                "copied": len(plan["missing"]), "skipped": plan["skipped"],
                "bytes": plan["copy_bytes"], "chain": [p.name for p in plan["chain"]],
                "imported_at": datetime.now().strftime(DISPLAY_FMT)}

    def _replace_core(self, plan: dict) -> None:
        """覆盖核心 JSON 并让内存副本重读，两步之间不许 API 写插进来。

        文件级锁只保证两次写不交错，不保证「谁的内容算数」——写完盘、还没 load
        的窗口里来一次 API 写，会把恢复前的内存副本存回磁盘，这次导回等于白做。
        只锁这两步：附件拷贝（可能几分钟）不占锁，界面是短暂阻塞而不是整段停摆。

        getattr + isinstance 而不是判 `__enter__`：单测里的假 store 是 Mock，
        任何属性都会存在，`hasattr` 会被它骗过去。
        """
        store = self.store_get() if self.store_get else None
        lock = getattr(store, "lock", None)
        usable = isinstance(lock, contextlib.AbstractContextManager)
        with (lock if usable else contextlib.nullcontext()):
            self._write_core(plan)
            if store:                           # 内存副本必须跟着换，否则读的还是旧库
                store.load()

    def _make_safety(self) -> str:
        """导回前的核心安全备份；空库 / 核心文件不全时没有可备份的东西，返回空串。

        这条路径正是灾难恢复：新机器、data/ 被清空的机器都在这上面导回，不能因为
        「没东西可做安全备份」把唯一的救命入口堵死。
        """
        try:
            result = self.safety()
        except AppError:
            raise
        except Exception as exc:                # noqa: BLE001 - 统一成可读原因
            raise AppError(STORE_FAILED, f"导回前安全备份失败：{exc}") from exc
        return result["name"] if result else ""

    def _copy_missing(self, plan: dict, created: "_Created") -> None:
        if not plan["missing"]:
            return
        with contextlib.ExitStack() as stack:
            zips = {p.name: stack.enter_context(zipfile.ZipFile(p)) for p in plan["chain"]}
            for rel in plan["missing"]:
                self._take_one(zips, plan, rel, created)
                if self.owner.job:
                    self.owner.job["files_done"] += 1

    def _take_one(self, zips: dict, plan: dict, rel: str, created: "_Created") -> None:
        """从链上那份包里解出一个附件。

        包内字节读不出来（CRC 对不上 / 压缩流坏了）时换成一句人话：以前这里把
        `zipfile.BadZipFile: Bad CRC-32 for file ...` 原样抛给前端，既看不懂也不知道
        该干什么。附件本身救不回来，但整个库不该因此变成「未知错误」。
        """
        try:
            with zips[plan["sources"][rel]].open(f"attachments/{rel}") as src:
                self._install(src, self.attachments_dir / rel, plan["index"][rel], created)
        except (zipfile.BadZipFile, zlib.error) as exc:
            raise AppError(STORE_FAILED,
                           f"备份包里的附件读不出来（{rel}）：包已损坏，这一个救不回来；"
                           "其余附件与核心数据未受影响，可以重做一份全量") from exc

    def _install(self, src, dest: Path, meta: dict, created: "_Created") -> None:
        if dest.exists():                       # 规划后有人放了同名文件，绝不覆盖
            raise AppError(STORE_FAILED, f"导回途中目标已存在：{dest.name}，已中止")
        created.dirs.extend(_make_parents(dest.parent))
        tmp = None
        try:
            # 唯一临时名：同目录里恰有同名 .import.tmp 时也不会被截断
            fd, name = tempfile.mkstemp(dir=str(dest.parent), prefix=f".{dest.name}.",
                                        suffix=".import.tmp")
            tmp = Path(name)
            with os.fdopen(fd, "wb") as out:    # src 由 _take_one 的 with 负责关闭
                self._pump(src, out)
            if dest.exists():
                raise AppError(STORE_FAILED, f"导回途中目标已存在：{dest.name}，已中止")
            os.replace(tmp, dest)
        except OSError as exc:
            raise AppError(STORE_FAILED, f"写入附件失败 {dest.name}：{exc}") from exc
        finally:
            if tmp is not None:
                tmp.unlink(missing_ok=True)
        created.files.append(dest)
        mtime = meta.get("mtime_ns")
        if isinstance(mtime, int) and mtime > 0:
            try:
                os.utime(dest, ns=(mtime, mtime))
            except OSError as exc:
                logger.warning("设置修改时间失败 %s：%s", dest, exc)

    def _pump(self, src, out) -> None:
        while True:
            chunk = src.read(CHUNK)
            if not chunk:
                return
            out.write(chunk)
            if self.owner.job:
                self.owner.job["bytes_done"] += len(chunk)

    def _write_core(self, plan: dict) -> None:
        store = self.store_get() if self.store_get else None
        keep = store.backup_keep if store else 10
        # node_contents 先写、garden 最后落：garden 是索引，坏在半路时旧索引不会指向新正文
        for name in CORE_ORDER:
            try:
                atomic_write(self.data_dir / name, plan["docs"][name], keep)
            except AppError as exc:
                raise AppError(STORE_FAILED, f"导回 {name} 失败：{exc.message}") from exc
        for name in (n for n in OPTIONAL_NAMES if n in plan["docs"]):
            try:
                atomic_write(self.data_dir / name, plan["docs"][name], keep)
            except AppError as exc:
                raise AppError(STORE_FAILED, f"导回 {name} 失败：{exc.message}") from exc
        # 导回的是旧格式核心库；分片索引若不重建，紧接着 store.load() 会继续读旧内存/旧分片。
        try:
            content_files.replace_with_legacy(self.data_dir)
        except Exception as exc:               # noqa: BLE001 - 统一报成 STORE_FAILED
            raise AppError(STORE_FAILED, f"导回后重建正文分片失败：{exc}") from exc


class _Created:
    """本次新建的附件文件与目录，失败时倒序回滚。"""

    def __init__(self):
        self.files: list[Path] = []
        self.dirs: list[Path] = []

    def rollback(self) -> None:
        for path in reversed(self.files):
            try:
                path.unlink(missing_ok=True)
            except OSError as exc:
                logger.warning("回滚附件失败 %s：%s", path, exc)
        for path in reversed(self.dirs):
            try:
                path.rmdir()
            except OSError:                     # 非空或已被别的进程占用就留着
                pass


def _make_parents(folder: Path) -> list[Path]:
    made, path = [], folder
    while not path.exists() and path.parent != path:
        made.append(path)
        path = path.parent
    for item in reversed(made):
        try:
            item.mkdir(exist_ok=True)
        except OSError as exc:
            raise AppError(STORE_FAILED, f"创建附件目录失败 {item}：{exc}") from exc
    return made
