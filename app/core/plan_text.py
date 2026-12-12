"""计划入参的文本清洗：形状校验与编辑类操作共用同一口径。"""

from __future__ import annotations

from typing import Any

NAME_MAX_LEN = 200
APPEND_MAX_LEN = 2000
REPLACE_MAX_LEN = 20000


def text(value: Any) -> str:
    return "" if value is None else str(value).strip()


def pos_int(value: Any) -> int | None:
    """接受 int 或纯数字串（模型有时会返回 "920"），其它一律当非法。"""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if value > 0 else None
    raw = text(value)
    if not raw.isdigit():
        return None
    num = int(raw)
    return num if num > 0 else None


def clean_name(value: Any) -> str:
    """节点/附件新名字：压掉换行、去首尾空白、限长；空名字由调用方拒。"""
    name = text(value).replace("\r", " ").replace("\n", " ")
    return name[:NAME_MAX_LEN].strip()


def clean_body(value: Any) -> str:
    """追加正文：保留段落与缩进，只统一换行并去首尾空白。"""
    body = "" if value is None else str(value)
    return body.replace("\r\n", "\n").replace("\r", "\n").strip()
