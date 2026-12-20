"""文件落位：副本命名、同目录临时文件、跨盘暂存、原子换内容与回滚点。

只关心 inode 与路径，不判断「值不值得压」「换完算不算成功」——那些在 service 与
core。放在 data 是因为这一层全是平台细节：硬链接、`os.replace` 的原子性、跨盘时
`os.replace` 直接报错得退回真复制。

替换原件的安全底线：**任何一步失败都要让原件原样还在**。所以先用硬链接留一个
回滚点（同盘不复制数据、几百 MB 也是毫秒级），换内容后再校验，校验不过就换回来。

Windows 只读属性（2026-11-20 实测踩到）：带「只读」的原件 `os.replace` 直接
`WinError 5 拒绝访问`，而它的硬链接回滚点同样只读，`unlink` 也是 WinError 5——
于是「换不动」之后连清理都失败，整个任务抛异常、.bak 留在目录里。所以这里两件事
必须成对出现：换之前摘掉只读、换完照原样挂回去；清理一律走 `discard`，永不抛。
"""

from __future__ import annotations

import logging
import os
import stat
import time
import uuid
from pathlib import Path

from app.data.filecopy import copy_any

logger = logging.getLogger(__name__)

# 换内容时的瞬时占用：杀软扫描新写的 tmp、网盘同步、缩略图生成都会短暂握住句柄。
SHARING_ERRORS = (32, 5)
SHARING_RETRIES = 3
SHARING_BACKOFF = 0.12


def copy_target(out_dir, name: str, ext: str = "") -> Path:
    """副本名：原名 + -压缩 + 后缀；视频统一 mp4，重名追加编号绝不覆盖。

    ext 传空就用原名后缀（图片保持原格式）。
    """
    base = Path(name).stem or "attachment"
    ext = ext or Path(name).suffix.lower().lstrip(".") or "bin"
    stem = f"{base}-压缩"
    candidate = Path(out_dir) / f"{stem}.{ext}"
    n = 2
    while candidate.exists():
        candidate = Path(out_dir) / f"{stem}({n}).{ext}"
        n += 1
    return candidate


def temp(dst) -> Path:
    """同目录临时文件：`os.replace` 才是原子的（跨盘会退化成复制 + 删）。"""
    target = Path(dst)
    return target.with_name(f".{target.name}.{uuid.uuid4().hex[:8]}.tmp")


def stage(src, target) -> Path | None:
    """把已有副本搬进目标目录的临时文件：同盘硬链接，跨盘才真复制。

    ⛔ 别直接 `os.replace(src, target)`：附件库与 data/compressed 不一定同盘，
    跨盘会抛 OSError；而且替换成功前不该把副本挪走——校验不过得让用户还能重来。
    """
    path = temp(target)
    try:
        os.link(src, path)
        return path
    except OSError:
        pass                                    # 跨盘 / FAT 之类没有硬链接
    try:
        copy_any(src, path)                     # 共享存储上 copy2 的元数据会被拒，copy_any 退回只拷字节
        return path
    except OSError:
        discard(path)
        return None


def point(target) -> Path | None:
    """回滚点：同目录硬链接，原 inode 一直留到校验通过，不复制数据。

    ⚠️ 硬链接继承原件的只读属性，所以这个 .bak 用普通 `unlink` 删不掉；
    删它一律走 `discard`。
    """
    path = Path(target)
    backup = path.with_name(f".{path.name}.{uuid.uuid4().hex[:8]}.bak")
    try:
        os.link(path, backup)
        return backup
    except OSError:
        return None                             # 目标目录不支持硬链接


def commit(tmp, target) -> str:
    """原子换内容；成功返回空串，失败返回一句**能直接给人看**的原因。

    原先只回异常类型名（`PermissionError`），用户看到等于没看到：只读、被占用、
    没权限三种情况给的建议完全不同。原因由 `reason_of` 统一翻成人话。
    """
    try:
        replace_retrying(tmp, target)
        return ""
    except OSError as exc:
        logger.warning("换内容失败 %s：%s", target, exc, exc_info=True)
        return reason_of(exc)


def restore(backup, target) -> None:
    """校验不过时把原件换回来；换不回来只能记日志（调用方仍要照实报错）。"""
    try:
        replace_retrying(backup, target)
    except OSError:
        logger.error("回滚失败，原件可能已被覆盖：%s", target, exc_info=True)


def replace_retrying(src, dst) -> None:
    """`os.replace` + 只读处理 + 瞬时占用重试。失败原样抛出，由调用方翻译。"""
    for attempt in range(SHARING_RETRIES):
        try:
            _swap_in(Path(src), Path(dst))
            return
        except OSError as exc:
            transient = getattr(exc, "winerror", None) in SHARING_ERRORS
            if not transient or attempt == SHARING_RETRIES - 1:
                raise
            time.sleep(SHARING_BACKOFF * (attempt + 1))


def readonly(path) -> bool:
    """目标当前是不是只读。给调用方在「换内容 → 清回滚点」之间记一下属性用。"""
    return os.name == "nt" and _is_readonly(Path(path))


def set_readonly(path, flag: bool) -> None:
    """把只读属性设回去。失败静默：属性丢一次不影响文件内容，不该阻断主流程。"""
    if os.name == "nt" and Path(path).exists():
        _set_writable(Path(path), not flag)


def discard(path) -> bool:
    """删自己造的临时文件 / 回滚点，**永不抛**。

    清理失败不该把一次「可读的替换失败」变成一次崩溃：2026-11-20 的报错正是
    `point.unlink()` 抛 WinError 5，用户看到的是 .bak 路径 + 堆栈，而不是
    「这个文件是只读的」。删不掉就留着并记日志，下一次重建索引也不会丢原件。
    """
    p = Path(path)
    try:
        if os.name == "nt" and p.exists() and _is_readonly(p):
            _set_writable(p, True)
        p.unlink(missing_ok=True)
        return True
    except OSError as exc:
        logger.warning("清理临时文件失败：%s（%s）", p.name, exc)
        return False


def reason_of(exc: OSError) -> str:
    """异常翻成人话：只读 / 被占用 / 不存在，三种给的建议完全不同。"""
    code = getattr(exc, "winerror", None)
    if code == 32:
        return "文件正被别的程序占用（播放器、看图、网盘同步或杀毒扫描），关掉它再试"
    if code == 5:
        return "文件是只读的，或当前账户没有写权限"
    if code == 3:
        return "文件已经不在了（可能刚被移走或删掉）"
    return f"{type(exc).__name__}：{exc.strerror or exc}"


def _swap_in(src: Path, dst: Path) -> None:
    """把 src 换到 dst。只读原件先摘属性、换完照原样挂回去。

    为什么不是直接拒绝：用户点的是「替换」，只读多半是拷贝 / 网盘 / 相册导出留下的
    痕迹，不是「别动这个文件」的声明。但替换完把属性原样还回去——这个文件在用户眼里
    还是只读的，我们的动作不该悄悄改掉他的设定。
    """
    readonly = os.name == "nt" and _is_readonly(dst)
    if readonly and not _set_writable(dst, True):
        raise PermissionError(13, "原件是只读的，且当前账户改不掉这个属性", str(dst))
    try:
        os.replace(src, dst)
    finally:
        if readonly:
            _set_writable(dst, False)


def _is_readonly(path: Path) -> bool:
    try:
        return not (path.stat().st_mode & stat.S_IWRITE)
    except OSError:
        return False


def _set_writable(path: Path, writable: bool) -> bool:
    """Windows 的「只读」是文件属性，`os.chmod` 只认这一位；改不动返回 False。"""
    try:
        mode = path.stat().st_mode
        os.chmod(path, mode | stat.S_IWRITE if writable else mode & ~stat.S_IWRITE)
        return True
    except OSError:
        return False
