"""附件落盘的路径与命名小工具：安全文件名、上传临时文件闸门、附件记录构造。

从 `attachment_ops` 拆出来——那个文件贴着 400 行红线，而这三件事都是无状态的小工具，
放在一起更好找，也不掺进写操作的事务里。
"""
from __future__ import annotations

import secrets
import tempfile
from pathlib import Path

from app.config import CONFIG
from app.core.attachment import sanitize_folder_name
from app.data.repository import now_str
from app.errors import invalid_arg


def safe_name(name: str) -> str:
    return sanitize_folder_name((name or "").strip()) or "unnamed"


def upload_temp(temp: str) -> Path:
    """只放行上传通道自己落的临时文件（前缀 + 系统临时目录双重校验），防任意路径被搬进附件库。"""
    src = Path(temp or "")
    if not src.name.startswith(CONFIG["upload_temp_prefix"]):
        raise invalid_arg("不是本次上传的临时文件")
    if src.is_symlink() or src.parent.resolve() != Path(tempfile.gettempdir()).resolve():
        raise invalid_arg("上传的临时文件不在临时目录")
    if not src.is_file():
        raise invalid_arg("上传的临时文件不存在")
    return src


def new_record(rel: str, name: str, node_id: int | None) -> dict:
    return {
        "id": "att_" + secrets.token_hex(6),
        "original_name": name,
        "node_id": node_id,
        "source_node_id": None,
        "relative_path": rel,
        "backups": [],
        "created_at": now_str(),
    }
