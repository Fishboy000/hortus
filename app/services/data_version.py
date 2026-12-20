"""data/ 独立仓库的每日快照。

data/ 是单独一个 git 仓库（见 `data/README.md`）：主仓库要开源，私人正文不能跟着
走，但正文又需要能回滚。README 写的是「手动 `git add -A && git commit`」，实际从
2026-10-28 建仓算起再没提交过——五个月里只有一条初始快照，等于没有可回滚的历史点。
这里把那一步挪到每次启动的后台线程：当天没提交过就补一次。

只提交 README 点名的三份核心库，不用 `git add -A`：data/ 下还有 `cache/thumbs`
（1370 张 / 17MB，随时会变）、`ai_chat.jsonl`、`node_history/`，全塞进版本库会让
每天的提交变成几十 MB 的无意义变更，把真正要回滚的正文淹没掉。

任何失败只写日志：git 没装、`index.lock` 被另一个进程攥着、`user.name` 没配、
仓库是 FAT32 上的一堆怪事，都不该影响打开笔记。
"""

from __future__ import annotations

import logging
import os
import shutil
import subprocess
from datetime import date
from pathlib import Path

from app.config import CONFIG

logger = logging.getLogger(__name__)

# data/README.md 点名的核心库；storage v2 正文在 contents/ 下，按目录整体提交。
# 旧 node_contents.json 在迁移后改名留档，不再进版本库，避免每天复制一份全量正文。
CORE_FILES = ("garden.json", "node_contents.json", "contents", "ui_state.json")
GIT_TIMEOUT = 20                 # 秒：碰上大仓库 gc 也别把启动线程挂死
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def _git_candidates():
    """PATH 之外的常见安装位置。本机实测 `shutil.which("git")` 为 None，但客户端
    自带的工具链在 `%LOCALAPPDATA%\\hermes\\git` 里——之前 96 次「找不到 git」就是这么来的：
    每日快照一直没跑，日志里只留一行警告，看起来像「已跳过」。
    """
    local = os.environ.get("LOCALAPPDATA", "")
    if local:
        for rel in (os.path.join("hermes", "git", "cmd", "git.exe"),
                    os.path.join("Programs", "Git", "cmd", "git.exe")):
            yield Path(local) / rel
    for env in ("ProgramFiles", "ProgramW6432", "ProgramFiles(x86)"):
        base = os.environ.get(env, "")
        if base:
            yield Path(base) / "Git" / "cmd" / "git.exe"


def _git_exe() -> str:
    """可用的 git 路径：先 PATH，再常见安装位置；都没有返回空串。

    不做进程级缓存：测试会在同一个进程里改环境（patch `which`），缓存会让第二次
    调用沿用上一次的结论。
    """
    found = shutil.which("git")
    if found:
        return found
    for cand in _git_candidates():
        if cand.is_file():
            return str(cand)
    return ""


def _run(repo: Path, *args: str) -> subprocess.CompletedProcess | None:
    """跑一条 git 命令。非零退出、超时、找不到 git 一律返回 None。"""
    exe = _git_exe()
    if not exe:
        return None
    try:
        proc = subprocess.run([exe, "-C", str(repo), *args], capture_output=True,
                              text=True, encoding="utf-8", errors="replace",
                              timeout=GIT_TIMEOUT, creationflags=_NO_WINDOW)
    except (OSError, subprocess.SubprocessError) as exc:
        logger.warning("git %s 失败：%s", args[0], exc)
        return None
    if proc.returncode != 0:
        logger.warning("git %s 退出码 %s：%s", args[0], proc.returncode, proc.stderr.strip())
        return None
    return proc


def last_commit_day(repo: Path) -> str:
    """最后一条提交的日期（`YYYY-MM-DD`）；空仓库或读不出来返回空串。"""
    proc = _run(repo, "log", "-1", "--format=%cs")
    return proc.stdout.strip() if proc else ""


def snapshot_daily(data_dir: Path | str | None = None, today: str | None = None) -> str:
    """当天还没提交过，就给核心库补一次快照。

    返回一句结果短语（`committed` / `already` / `clean` / `no-repo` / `no-git` /
    `no-file` / `status-failed` / `add-failed` / `commit-failed`），调用方只拿它记日志。
    """
    repo = Path(data_dir) if data_dir is not None else Path(CONFIG["data_dir"])
    if not (repo / ".git").exists():
        return "no-repo"
    if not _git_exe():
        logger.warning("找不到 git（PATH 与常见安装位置都没有），跳过 data 仓库的每日快照")
        return "no-git"
    day = today or date.today().isoformat()
    if last_commit_day(repo) == day:
        return "already"
    files = [name for name in CORE_FILES if (repo / name).exists()]
    return _commit_core(repo, day, files) if files else "no-file"


def _commit_core(repo: Path, day: str, files: list[str]) -> str:
    """把核心库提交成当日快照；每一步失败都换算成状态短语（不抛）。"""
    status = _run(repo, "status", "--porcelain", "--", *files)
    if status is None:
        return "status-failed"
    if not status.stdout.strip():
        return "clean"
    if _run(repo, "add", "--", *files) is None:
        return "add-failed"
    if _run(repo, "commit", "-m", f"快照 {day}", "--", *files) is None:
        return "commit-failed"
    logger.info("data 仓库已补当日快照：%s（%d 个文件）", day, len(files))
    return "committed"
