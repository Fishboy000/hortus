"""内容级复制：先试 shutil.copy2（带时间戳 / 权限位），失败退回只拷字节。

为什么要这一步：Android 共享存储（/storage/emulated/0，FUSE / sdcardfs）不允许普通 App 对文件
chmod / utime，shutil.copy2 内部的 copystat 会抛 PermissionError（[Errno 1] Operation not permitted）。
结果是「内容本身明明能读写，但凡走 copy2 的路径整条挂掉」——2026-12-20 在 BlueStacks 上实测：
数据根挪到 Documents/Hortus 后，新建白板（copy_file → copy2）直接 INTERNAL 报错，
JSON 的 .bak 快照每次都记「快照失败（不阻断写入）」。退到 shutil.copyfile 就够。
"""

from __future__ import annotations

import shutil
from pathlib import Path


def copy_any(src: Path | str, dst: Path | str) -> None:
    """把 src 复制到 dst（父目录由调用方建）；copy2 的元数据写入被拒时退回只拷内容。"""
    src_s, dst_s = str(src), str(dst)
    try:
        shutil.copy2(src_s, dst_s)
    except OSError:
        # 元数据写不进去（Android 共享存储 EPERM）或别的复制期错误：先按纯内容再试一遍，
        # 真原因（源不可读 / 盘满）会在 copyfile 这步原样抛出，不会被吞掉。
        shutil.copyfile(src_s, dst_s)