"""下载保存框共用的文件名与目录计算。"""
from __future__ import annotations

import os
import re
from urllib.parse import unquote, urlsplit


def safe_filename(value: str) -> str:
    raw = str(value or "")
    text = unquote(urlsplit(raw).path if "://" in raw else raw)
    text = text.replace("\\", "/").rsplit("/", 1)[-1]
    text = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", text).strip().rstrip(" .")
    stem, ext = os.path.splitext(text)
    if stem.upper() in {"CON", "PRN", "AUX", "NUL", *[f"COM{i}" for i in range(1, 10)],
                        *[f"LPT{i}" for i in range(1, 10)]}:
        text = "_" + text
    if len(text) > 180:
        text = stem[:160] + ext[:19]
    return text or "download"


def initial_directory(default_path: str) -> str:
    if default_path:
        folder = os.path.dirname(os.path.abspath(default_path))
        if os.path.isdir(folder):
            return folder
    downloads = os.path.join(os.path.expanduser("~"), "Downloads")
    return downloads if os.path.isdir(downloads) else os.path.expanduser("~")
