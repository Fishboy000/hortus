"""附件纯文本读取：只认 .md / .markdown / .txt，一次只读一个有界片段。

单列一份的理由：读盘与编码兜底要能直接单测，且不该让 gardener_attach_tools
长出文件细节。这里不做范围判定（在工具层）、不做分页（复用 gardener_read.note_window，
保证与 get_note 同一套 offset / limit 口径）。
"""

from __future__ import annotations

from pathlib import Path

TEXT_SUFFIXES = frozenset({"md", "markdown", "txt"})
# 两个编解码器「只是结尾不完整」的报错理由；别的错误才说明编码猜错了。
_UNFINISHED = frozenset({"unexpected end of data", "incomplete multibyte sequence"})
MAX_BYTES = 2 * 1024 * 1024      # 只防「误指到几百 MB 的日志」，不是正常阅读上限
DEFAULT_READ = 4000              # 与 ai_tool_result_chars 一起约束单次回灌体量


def suffix_of(name: str) -> str:
    """文件名 → 小写后缀（不带点）；没有后缀返回空串。"""
    base = (name or "").rsplit("/", 1)[-1]
    return base.rsplit(".", 1)[-1].lower() if "." in base else ""


def is_text(suffix: str) -> bool:
    """后缀是不是我们能当纯文本读的类型。"""
    return (suffix or "").strip().lower().lstrip(".") in TEXT_SUFFIXES


def read_text(path: Path) -> tuple[str, bool]:
    """读文本，返回 (文本, 是否只读了开头)。

    编码先 UTF-8（带 BOM 的记事本文件很多），再 GBK（中文 Windows 的老文件），
    都不行就按 UTF-8 替换解码——宁可丢一个坏字符，也不能让整次读取失败。
    换行统一成 \\n：Windows 的 \\r\\n 会让按字符切的片段多带一个不可见字符。
    """
    size = path.stat().st_size
    capped = size > MAX_BYTES
    with open(path, "rb") as fh:
        data = fh.read(MAX_BYTES)
    return _decode(data, capped), capped


def _decode(data: bytes, capped: bool) -> str:
    """按字节上限截断后可能切坏最后一个多字节字符，不能因此改判编码。

    不特殊处理的话，一段 3MB 的 UTF-8 中文被切在字符中间会让 UTF-8 解码失败、
    转去 GBK「成功」解出满屏乱码；所以只在**错误发生在末尾**时按边界截掉残字节，
    错误在别处才真的换下一种编码。
    """
    for enc in ("utf-8-sig", "gbk"):
        try:
            return _newlines(data.decode(enc))
        except UnicodeDecodeError as exc:
            trimmed = _trimmed_tail(data, exc, enc, capped)
            if trimmed is not None:
                return _newlines(trimmed)
    return _newlines(data.decode("utf-8", "replace"))


def _trimmed_tail(data: bytes, exc: UnicodeDecodeError, enc: str,
                  capped: bool) -> str | None:
    """截断切坏末尾时按字符边界退一步再解；其余情况给 None，交给下一种编码。"""
    if not (capped and exc.reason in _UNFINISHED and exc.end >= len(data)):
        return None
    return _decode_prefix(data[:exc.start], enc)


def _decode_prefix(data: bytes, enc: str) -> str | None:
    try:
        return data.decode(enc)
    except UnicodeDecodeError:
        return None


def _newlines(text: str) -> str:
    return text.replace("\r\n", "\n").replace("\r", "\n")
