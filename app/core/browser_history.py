"""浏览历史的公共口径：条目身份、合并、裁剪、输入历史。

只做纯计算：不碰磁盘、不读配置、不认端口。三条规则在这里定死，服务层与前端
（`web/js/bm/history-model.js`）必须同一口径：

1. **身份**：网页按 `url_key` 归一，搜索词按「去空白 + 小写」归一。同一页访问一百
   次是一条记录、`visits` 累加，不是一百条。
2. **保留**：`last` 早于 30 天、或条数超出 200，按「最近优先」淘汰。两个闸门都要，
   单看条数会在重度使用的那几天把一周前的东西顶掉。
3. **输入历史**（照 Firefox 的 adaptive history）：记「输入了什么 → 点开了哪一条」，
   `count = 0.9 * count + 1`（上限 10），精确命中时排序加权 ×2。目标条目被裁掉时，
   指向它的映射跟着消失，不留孤儿。
"""

from __future__ import annotations

import hashlib
from datetime import datetime, time as dtime
from urllib.parse import urlsplit

from app.core.url_key import url_key

KEEP_DAYS = 30
MAX_ENTRIES = 200
MAX_INPUTS = 200
DAY_MS = 86_400_000
HOUR_MS = 3_600_000
WEEK_MS = 7 * DAY_MS
QUERY_MAX = 200
TITLE_MAX = 300
URL_MAX = 2000
INPUT_MAX = 120
INPUT_CAP = 10.0
PAGE = "page"
SEARCH = "search"
RANGES = ("hour", "day", "week", "all")


def text(raw, limit: int) -> str:
    return str(raw or "").strip()[:limit]


def query(raw) -> str:
    """搜索词归一：连续空白压成单空格、首尾去掉；大小写留给 `query_key` 折。"""
    return " ".join(str(raw or "").split())[:QUERY_MAX]


def query_key(raw) -> str:
    return query(raw).casefold()


def page_key(url: str) -> str:
    return url_key(url)


def search_key(raw) -> str:
    return "s:" + query_key(raw)


def entry(raw, now: int) -> dict | None:
    """把上报的一条访问归一成存储形状；不合法回 None（服务层据此报 INVALID_ARG）。

    `page` 只收 http(s) / file：`about:`、`data:`、扩展协议没有重访价值。
    `search` 只认非空关键词——地址栏把空串交上来是「还没输入」，不是一次搜索。
    """
    if not isinstance(raw, dict):
        return None
    if _kind(raw) == SEARCH:
        return _search_entry(raw, now)
    return _page_entry(raw, now)


def _kind(raw: dict) -> str:
    kind = raw.get("kind")
    if kind in (PAGE, SEARCH):
        return kind
    return SEARCH if raw.get("query") else PAGE


def _search_entry(raw: dict, now: int) -> dict | None:
    q = query(raw.get("query"))
    if not q:
        return None
    key = search_key(q)
    return {"id": entry_id(key), "kind": SEARCH, "key": key, "query": q,
            "engine": text(raw.get("engine"), 40), "visits": 1, "typed": True,
            "at": now, "last": now}


def _page_entry(raw: dict, now: int) -> dict | None:
    url = text(raw.get("url"), URL_MAX)
    if not url or not _page_url(url):
        return None
    key = page_key(url)
    return {"id": entry_id(key), "kind": PAGE, "key": key, "url": url,
            "title": text(raw.get("title"), TITLE_MAX) or host_of(url) or url,
            "host": host_of(url), "visits": 1, "typed": raw.get("typed") is True,
            "at": now, "last": now}


def merge(entries: list[dict], item: dict) -> tuple[list[dict], bool]:
    """同 key 合并（次数 +1、时间取新、标题取新），否则追加。返回 (列表, 是否新增)。"""
    out = [dict(one) for one in entries]
    for one in out:
        if one.get("key") != item["key"]:
            continue
        one["visits"] = _int(one.get("visits")) + 1
        one["last"] = max(_int(one.get("last")), _int(item.get("last")))
        one["at"] = _int(one.get("at")) or _int(item.get("at"))
        one["typed"] = bool(one.get("typed")) or bool(item.get("typed"))
        if item.get("title"):
            one["title"] = item["title"]
        if item.get("host"):
            one["host"] = item["host"]
        return out, False
    out.append(dict(item))
    return out, True


def prune(entries: list[dict], now: int, days: int = KEEP_DAYS,
          cap: int = MAX_ENTRIES) -> list[dict]:
    """先按时间窗淘汰，再按条数封顶；两刀都照 `last` 排序，最近的在前面。"""
    cutoff = now - days * DAY_MS
    kept = [one for one in entries if _int(one.get("last")) >= cutoff]
    kept.sort(key=lambda one: _int(one.get("last")), reverse=True)
    return kept[:cap]


def merge_input(inputs: list[dict], raw, target: str, now: int) -> list[dict]:
    """记一次「输入词 → 目标条目」。空输入不记（那多半是回车键按出来的空串）。"""
    q = query(raw)
    if not q or not target:
        return [dict(one) for one in inputs]
    key = q.casefold()
    out = [dict(one) for one in inputs]
    for one in out:
        if one.get("qkey") != key or one.get("target") != target:
            continue
        one["count"] = min(INPUT_CAP, _float(one.get("count")) * 0.9 + 1)
        one["last"] = now
        return out
    out.append({"qkey": key, "q": q, "target": target, "count": 1.0,
                "last": now, "at": now})
    return out


def prune_inputs(inputs: list[dict], entries: list[dict], now: int) -> list[dict]:
    """映射只跟着还活着的条目走：目标被裁了就不该再被联想出来。"""
    targets = {one.get("key") for one in entries}
    cutoff = now - KEEP_DAYS * DAY_MS
    kept = [dict(one) for one in inputs
            if one.get("target") in targets and _int(one.get("last")) >= cutoff]
    kept.sort(key=lambda one: _int(one.get("last")), reverse=True)
    return kept[:MAX_INPUTS]


def cutoff(range_name: str, now: int) -> int:
    """「清除某时间段」的起点：小时 / 今天（本地零点）/ 7 天 / 全部。

    不认识的取值抛 ValueError——服务层转成 INVALID_ARG，别把它悄悄当成「全部」，
    那会一次抹掉用户没选的数据。
    """
    if range_name == "hour":
        return now - HOUR_MS
    if range_name == "week":
        return now - WEEK_MS
    if range_name == "all":
        return 0
    if range_name == "day":
        day = datetime.fromtimestamp(now / 1000).date()
        return int(datetime.combine(day, dtime.min).timestamp() * 1000)
    raise ValueError(f"不认识的时间段：{range_name!r}")


def _page_url(url: str) -> bool:
    try:
        parts = urlsplit(url)
    except ValueError:
        return False
    if parts.scheme in ("http", "https"):
        return bool(parts.hostname)
    return parts.scheme == "file" and bool(parts.path)


def _host(url: str) -> str:
    try:
        return urlsplit(url).hostname or ""
    except ValueError:
        return ""


def host_of(url: str) -> str:
    """显示用的主机名；畸形地址回空串，绝不抛。"""
    try:
        return urlsplit(url).hostname or ""
    except ValueError:
        return ""


def entry_id(key: str) -> str:
    """id 只用于前端行身份；同 key 必须稳定，所以取 key 的哈希而不是随机串。"""
    return "h" + hashlib.sha1(key.encode("utf-8")).hexdigest()[:12]


def _int(raw) -> int:
    try:
        return max(0, int(raw))
    except (TypeError, ValueError, OverflowError):
        return 0


def _float(raw) -> float:
    try:
        return float(raw)
    except (TypeError, ValueError):
        return 0.0

