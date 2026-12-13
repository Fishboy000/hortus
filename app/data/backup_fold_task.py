"""合并链的后台任务外壳：拿锁、起线程、把进度写进 `FolderBackup` 的 job 槽。

真正的合并写在 `app/data/backup_fold.py`；这里只管调度与状态，让 `stats().job`
与前端现有的 900ms 轮询不用另开一路。
"""

from __future__ import annotations

import logging
import threading
from datetime import datetime
from pathlib import Path

from app.data.backup_fold import check_name, fold_chain, foldable_problem
from app.data.backup_folder import _background_priority, _clean_stale, new_job
from app.data.backup_snapshot import next_name
from app.errors import BUSY, AppError, invalid_arg

logger = logging.getLogger(__name__)

DISPLAY_FMT = "%Y-%m-%d %H:%M:%S"


class BackupFold:
    """与备份 / 恢复共用一把锁；检查（`foldable_problem`）在拿锁之前做，接口能同步
    把「不能合并」的原因回给界面，只有真正开抄之后才转到后台线程。
    """

    def __init__(self, backups_dir, folder):
        self.backups_dir = Path(backups_dir)
        self.folder = folder
        self._thread = None

    def snapshot(self) -> dict | None:
        return self.folder.snapshot()

    def start(self, name: str) -> dict:
        name = check_name(name)
        problem = foldable_problem(self.backups_dir, name)
        if problem:
            raise invalid_arg(problem)
        if not self.folder.lock.acquire(blocking=False):
            raise AppError(BUSY, "已有备份、恢复或导回正在进行，请稍后再试")
        try:
            problem = foldable_problem(self.backups_dir, name)   # 锁内复核：预检后可能又冒出一份增量
            if problem:
                raise invalid_arg(problem)
            _clean_stale(self.backups_dir)
            target = self.backups_dir / next_name(self.backups_dir, "full")
            job = new_job("full", target.name)
            job["folded"] = name
            self.folder.job = job
            self._thread = threading.Thread(target=self._run, args=(name, target, job),
                                            daemon=True)
            self._thread.start()
        except Exception:
            self.folder.lock.release()
            raise
        return {"started": True, "job": dict(job)}

    def run(self, name: str) -> dict:
        """同步跑一遍（单测用）：不写 job，失败直接抛。"""
        name = check_name(name)
        problem = foldable_problem(self.backups_dir, name)
        if problem:
            raise invalid_arg(problem)
        if not self.folder.lock.acquire(blocking=False):
            raise AppError(BUSY, "已有备份、恢复或导回正在进行，请稍后再试")
        try:
            problem = foldable_problem(self.backups_dir, name)   # 锁内复核
            if problem:
                raise invalid_arg(problem)
            target = self.backups_dir / next_name(self.backups_dir, "full")
            return fold_chain(self.backups_dir, name, target)
        finally:
            self.folder.lock.release()

    def _run(self, name: str, target: Path, job: dict) -> None:
        try:
            _background_priority()
            result = fold_chain(self.backups_dir, name, target, job=job)
            job.update(state="done", finished_at=datetime.now().strftime(DISPLAY_FMT),
                       bytes=result["bytes"], files=result["files"],
                       removed=result["removed"], kept=result["kept"])
        except AppError as exc:
            _fail(job, exc.message)
            logger.warning("合并备份链失败：%s", exc.message)
        except Exception as exc:                    # noqa: BLE001 - 线程里不能把异常丢掉
            _fail(job, f"合并失败：{exc}")
            logger.exception("合并备份链未预期异常")
        finally:
            self.folder.lock.release()


def _fail(job: dict, message: str) -> None:
    job.update(state="error", error=message,
               finished_at=datetime.now().strftime(DISPLAY_FMT))


__all__ = ["BackupFold"]
