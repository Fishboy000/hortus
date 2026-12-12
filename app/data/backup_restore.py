"""全量 / 增量备份的还原执行：把规划好的内容写进 restore_dir/<备份名>/。

规划（链、校验、取源、空间）在 backup_chain.py 里完成，这里只负责落盘：先写进
同级隐藏临时目录，整份成功后一次 os.replace 换名，失败就删掉半成品。
v2 现用数据与 legacy 附件目录一个字节都不碰。
"""

from __future__ import annotations

import contextlib
import json
import logging
import os
import shutil
import threading
import zipfile
import zlib
from datetime import datetime
from pathlib import Path

from app.config import CONFIG
from app.data.backup_archive import MANIFEST_VERSION
from app.data.backup_chain import plan_restore
from app.data.backup_folder import CHUNK, DISPLAY_FMT, new_job
from app.errors import BUSY, STORE_FAILED, AppError

logger = logging.getLogger(__name__)

# 还原目录留几份历史：还原是「取一个时点出来看 / 取件」，不是长期存档。
# 每份动辄十几 GB（附件全在里面），不清理会一直堆到磁盘满。
RESTORE_KEEP = 1


class FolderRestore:
    """全量 / 增量的链式还原。与备份共用锁和 job 槽，同一时刻只有一件事在跑。"""

    def __init__(self, backups_dir, lock, owner, restore_dir=None):
        self.backups_dir = Path(backups_dir)
        self.lock = lock
        self.owner = owner                       # FolderBackup：借它的 job 槽给前端轮询
        self.restore_dir = Path(restore_dir or CONFIG["restore_dir"])

    def start(self, name: str) -> dict:
        self._prune_old(Path(name).stem)
        plan = plan_restore(self.backups_dir, name, self.restore_dir)
        self._begin(plan)
        threading.Thread(target=self._thread_main, args=(plan,), daemon=True).start()
        return {"started": True, "kind": "restore", "name": plan["name"],
                "target": str(plan["target"]), "job": self.owner.snapshot()}

    def run(self, name: str) -> dict:
        """同步跑一次（单测用）。失败抛错，job 里同样留下 error。"""
        self._prune_old(Path(name).stem)
        plan = plan_restore(self.backups_dir, name, self.restore_dir)
        self._begin(plan)
        try:
            return self._execute(plan)
        finally:
            self.lock.release()

    def _prune_old(self, current: str = "", keep: int = RESTORE_KEEP) -> None:
        """清掉旧的还原目录，只认 `full_*` / `incr_*`，别的东西一概不碰。

        在 `plan_restore` 之前跑：空间检查才有意义（先腾地方再问够不够）。
        删不掉不算失败——`ensure_space` 会把真正的空间问题报出来。
        """
        if not self.restore_dir.is_dir():
            return
        cands = []
        for path in self.restore_dir.iterdir():
            try:
                if (path.is_dir() and path.name != current
                        and path.name.startswith(("full_", "incr_"))):
                    cands.append((path.stat().st_mtime, path))
            except OSError:                       # 正在被删 / 权限异常：这一份跳过
                continue
        cands.sort(key=lambda pair: pair[0], reverse=True)
        for _, old in cands[keep:]:
            try:
                shutil.rmtree(old)
                logger.info("还原前清掉旧还原目录：%s", old.name)
            except OSError as exc:
                logger.warning("旧还原目录删不掉：%s（%s）", old, exc)

    def _begin(self, plan: dict) -> None:
        if not self.lock.acquire(blocking=False):
            raise AppError(BUSY, "已有备份、恢复或导回正在进行，请稍后再试")
        try:
            job = new_job("restore", plan["name"])
            job.update(bytes_total=plan["bytes"], target=str(plan["target"]),
                       folder=plan["target"].name, chain=[p.name for p in plan["chain"]],
                       files_total=len(plan["core"]) + len(plan["index"]))
            self.owner.job = job
        except Exception:
            self.lock.release()
            raise

    def _thread_main(self, plan: dict) -> None:
        try:
            self._execute(plan)
        except Exception:                       # noqa: BLE001 - 已写进 job，线程安静收尾
            logger.debug("后台还原结束：%s", plan["name"])
        finally:
            self.lock.release()

    def _execute(self, plan: dict) -> dict:
        try:
            result = self._extract(plan)
        except AppError as exc:
            self._fail(exc.message)
            raise
        except Exception as exc:                # noqa: BLE001 - 转成 job 里的可读错误
            logger.exception("还原失败")
            self._fail(str(exc) or "还原失败")
            raise
        if self.owner.job:
            self.owner.job.update(state="done", bytes=result["bytes"], files=result["files"],
                                  folder=result["folder"], target=result["target"],
                                  chain=result["chain"],
                                  finished_at=datetime.now().strftime(DISPLAY_FMT))
        return result

    def _fail(self, message: str) -> None:
        if self.owner.job:
            self.owner.job.update(state="error", error=message,
                                  finished_at=datetime.now().strftime(DISPLAY_FMT))

    def _extract(self, plan: dict) -> dict:
        dest = plan["target"]
        staging = dest.with_name(f".{dest.name}.tmp")
        done = False
        try:
            dest.parent.mkdir(parents=True, exist_ok=True)
            _remove(staging)                    # 上次崩溃留下的半成品
            staging.mkdir()
            with contextlib.ExitStack() as stack:
                zips = {p.name: stack.enter_context(zipfile.ZipFile(p)) for p in plan["chain"]}
                for name, raw in plan["core"].items():
                    (staging / name).write_bytes(raw)
                    self._bump(len(raw))
                self._write_attachments(zips, plan, staging)
                _write_meta(plan, staging)
            os.replace(staging, dest)
            done = True
        except OSError as exc:
            raise AppError(STORE_FAILED, f"还原失败：{exc}") from exc
        except (zipfile.BadZipFile, zlib.error) as exc:
            raise AppError(STORE_FAILED, f"备份包损坏或无法读取：{exc}") from exc
        except KeyError as exc:
            raise AppError(STORE_FAILED, f"备份链缺少文件：{exc}") from exc
        finally:
            if not done:
                _remove(staging)
        return {"name": plan["name"], "kind": plan["kind"], "target": str(dest),
                "folder": dest.name, "bytes": plan["bytes"],
                "files": len(plan["index"]), "chain": [p.name for p in plan["chain"]]}

    def _write_attachments(self, zips: dict, plan: dict, root: Path) -> None:
        for rel, meta in plan["index"].items():
            dest = root / "attachments" / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            with zips[plan["sources"][rel]].open(f"attachments/{rel}") as src, \
                    open(dest, "wb") as out:
                self._pump(src, out)
            mtime = meta.get("mtime_ns")
            if isinstance(mtime, int) and mtime > 0:
                try:
                    os.utime(dest, ns=(mtime, mtime))
                except OSError as exc:
                    logger.warning("设置修改时间失败 %s：%s", dest, exc)
            if self.owner.job:
                self.owner.job["files_done"] += 1

    def _pump(self, src, out) -> None:
        while True:
            chunk = src.read(CHUNK)
            if not chunk:
                return
            out.write(chunk)
            self._bump(len(chunk))

    def _bump(self, size: int) -> None:
        if self.owner.job:
            self.owner.job["bytes_done"] += size


def _remove(path: Path) -> None:
    try:
        if path.is_dir():
            shutil.rmtree(path)
        elif path.exists():
            path.unlink()
    except OSError as exc:
        logger.warning("清理还原临时目录失败 %s：%s", path, exc)


def _write_meta(plan: dict, root: Path) -> None:
    meta = {"version": MANIFEST_VERSION, "source": plan["name"], "kind": plan["kind"],
            "created_at": plan["created_at"], "restored_at": datetime.now().strftime(DISPLAY_FMT),
            "chain": [p.name for p in plan["chain"]], "core": list(plan["core"]),
            "attachments": len(plan["index"]), "bytes": plan["bytes"]}
    (root / "restore.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
