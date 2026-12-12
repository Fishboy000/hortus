"""数据仓库的 git 快照读取：统计页「累计字数」曲线。

只读：`git log` 找每天最后一个提交，`git show` 取那一天的 node_contents.json。
数据仓库是独立 git 仓库（写侧在 services/data_version.py，启动时后台补快照），
没仓库、没 git、提交里没有正文文件——一律返回空列表，页面自己会把图藏掉，
不编一条假曲线。
"""

from __future__ import annotations

import json
import logging
import subprocess

from app.config import CONFIG

logger = logging.getLogger(__name__)

GIT_TIMEOUT = 20
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def growth() -> list[dict]:
    """每天取最后一个能读出正文的提交，数那边的明文总长。"""
    log = _git("log", "--pretty=%ad %H", "--date=short")
    if log is None:
        return []
    seen: dict[str, int] = {}
    for line in log.stdout.decode("utf-8", "replace").splitlines():
        day, sha = _commit_of(line)
        if sha is None or day in seen:
            continue
        chars = _blob_chars(sha)
        if chars is not None:
            seen[day] = chars
    return [{"d": k, "chars": v} for k, v in sorted(seen.items())]


def plain_chars(records: dict) -> int:
    """快照里的明文总字数：密文记录和空记录都不算。"""
    return sum(len(v.get("c") or "") for v in records.values()
               if isinstance(v, dict) and not v.get("e"))


def _commit_of(line: str) -> tuple[str, str | None]:
    """`YYYY-MM-DD sha` → (日期, sha)；格式不对给 (\"\", None)。"""
    parts = line.split()
    return (parts[0], parts[1]) if len(parts) == 2 else ("", None)


def _blob_chars(sha: str) -> int | None:
    """某个提交里的明文总字数；读不到（浅克隆 / 无该文件 / JSON 坏）返回 None。

    storage v2 提交的是 `contents/index.json`（每篇只存 n，不用把正文全读出来）；
    旧提交仍回退 `node_contents.json`，所以历史曲线跨迁移不断。
    """
    idx = _git("show", f"{sha}:contents/index.json")
    if idx is not None:
        try:
            doc = json.loads(idx.stdout.decode("utf-8"))
            items = doc.get("items") if isinstance(doc, dict) else None
            if isinstance(items, dict):
                return sum(int(v.get("n") or 0) for v in items.values()
                           if isinstance(v, dict) and not v.get("e"))
        except (ValueError, TypeError):
            pass
    blob = _git("show", f"{sha}:node_contents.json")
    if blob is None:
        return None
    try:
        return plain_chars(json.loads(blob.stdout.decode("utf-8")))
    except ValueError:
        return None


def _git(*args: str) -> subprocess.CompletedProcess | None:
    try:
        proc = subprocess.run(["git", "-C", CONFIG["data_dir"], *args],
                              capture_output=True, timeout=GIT_TIMEOUT,
                              creationflags=NO_WINDOW)
    except (OSError, subprocess.SubprocessError) as exc:
        logger.warning("统计页读 git 失败：%s", exc)
        return None
    return proc if proc.returncode == 0 else None
