"""收藏的公共口径：地址归一与条目校验。

判重是收藏唯一的身份规则：同一页换个写法（协议 / 主机大小写 / 默认端口 /
末尾斜杠 / #锚点）不该收成两条。树形结构（文件夹、移动、重排）在
`app/core/bookmark_tree.py`；这里只留两边都要用的最小一口。

纯函数：不碰磁盘、不读配置。前端 `web/js/bm/model.js::urlKey` 必须与 `url_key`
同一口径，否则会出现「后端说已收藏、前端星标却暗着」。
"""

from __future__ import annotations

from app.core.url_key import url_key

__all__ = ["ALLOWED_SCHEMES", "STAMP_MAX", "text", "stamp", "url_key", "item", "added"]

ALLOWED_SCHEMES = ("http://", "https://")

# 时间戳上限：2100-01-01。挡的是把毫秒写成秒、或把字符串年份塞进来的脏数据。
STAMP_MAX = 4_102_444_800_000


def text(raw, limit: int) -> str:
    return str(raw or "").strip()[:limit]


def stamp(raw) -> int:
    """毫秒时间戳：非数字、负数、超上限一律落 0（0 = 不知道什么时候收的）。"""
    try:
        value = int(raw)
    except (TypeError, ValueError, OverflowError):
        return 0
    return value if 0 <= value <= STAMP_MAX else 0


def item(raw, fields=()) -> dict | None:
    """一条图标 / 收藏的公共校验：名称非空、地址必须是 http(s)。"""
    if not isinstance(raw, dict):
        return None
    name = text(raw.get("name"), 80)
    url = text(raw.get("url"), 2000)
    if not name or not url.startswith(ALLOWED_SCHEMES):
        return None
    out = {"id": text(raw.get("id"), 64) or url[:64], "name": name, "url": url}
    for key, limit in fields:
        out[key] = text(raw.get(key), limit)
    at = stamp(raw.get("at"))
    if at:
        out["at"] = at
    return out


def added(data: dict, added: bool) -> dict:
    """返回给前端的最小形状：只给判断结果与总条数，不搬整份收藏列表。"""
    return {"added": added, "duplicate": not added, "total": data["total"]}
