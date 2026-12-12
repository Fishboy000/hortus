"""导出路径的纯函数：文件名清洗、同层重名、目录唯一化。

不碰磁盘、不认节点，只把「用户起的名字」变成「Windows 上能落盘、彼此不撞」的名字。
规则放在 core 是为了能单测：中文名、斜杠、保留设备名、大小写重名都在这里收口。
"""

from __future__ import annotations

import re

# Windows 文件名禁用字符（正斜杠 / 反斜杠都算路径分隔符）
_BAD = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
# 设备名不区分大小写；带后缀也不行（CON.txt 同样打不开）
_RESERVED = {
    "con", "prn", "aux", "nul",
    *(f"com{i}" for i in range(1, 10)),
    *(f"lpt{i}" for i in range(1, 10)),
}
_MAX_STEM = 80          # 给「 (2)」和 .md 后缀留余量，也避开 MAX_PATH 的长路径


def safe_name(raw: object, fallback: str = "未命名") -> str:
    """节点名 → 单个路径片段。保留中文与空格，剔除非法字符，压掉尾部的点/空格。"""
    text = str(raw or "")
    text = _BAD.sub("_", text).strip()
    text = re.sub(r"\s+", " ", text)
    text = text.rstrip(" .")
    if not text:
        text = fallback
    # Windows 认的是第一个点之前的设备名：CON.txt / COM1.tar.gz 同样打不开。
    if text.split(".", 1)[0].strip().casefold() in _RESERVED:
        text = f"_{text}"
    if len(text) > _MAX_STEM:
        text = text[:_MAX_STEM].rstrip(" .") or fallback
    return text


def unique_names(names: list[str], reserved: tuple[str, ...] = ()) -> list[str]:
    """同层名字去重：大小写不敏感，撞了就追加 (2)/(3)…。

    reserved 是这个目录里已经被内部占用的名字（例如附件目录 attachments），
    节点名撞上它也得让路。返回顺序与输入一致。
    """
    used = {str(item).casefold() for item in reserved}
    out: list[str] = []
    for raw in names:
        base = safe_name(raw)
        name = base
        index = 2
        while name.casefold() in used:
            name = f"{base} ({index})"
            index += 1
        used.add(name.casefold())
        out.append(name)
    return out


def unique_path(path, exists) -> object:
    """文件已存在时追加 (2)/(3)…；exists 由调用方注入，core 不碰磁盘。"""
    if not exists(path):
        return path
    index = 2
    while True:
        candidate = path.with_name(f"{path.stem} ({index}){path.suffix}")
        if not exists(candidate):
            return candidate
        index += 1


def unique_dir(path, exists) -> object:
    """目录已存在时在整名后追加 (2)/(3)…。

    不能复用 unique_path：目录名里的点（如「v1.2」）会被当成后缀，
    生成「v1 (2).2」这种把用户名字拆开的结果。
    """
    if not exists(path):
        return path
    index = 2
    while True:
        candidate = path.with_name(f"{path.name} ({index})")
        if not exists(candidate):
            return candidate
        index += 1
