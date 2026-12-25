"""浏览历史的业务规则：哪些访问能记、合并与清理、删除与清空。

存储层（`app/data/browser_history_store.py`）只保证形状安全；「搜索页不算一次网页
访问」「应用内部页不记」「30 天 / 200 条」这些判断在这里。判重与合并的纯计算在
`app/core/browser_history.py`，前端联想必须与它同一口径。

为什么落库走服务层而不是宿主：`app/platform` 独立、不许 import services；宿主只知道
地址，不知道「这条该不该记」。应用页拿到宿主推来的状态后走 API，与收藏同一条路。
"""

from __future__ import annotations

import logging
import time
from urllib.parse import urlsplit

from app.config import CONFIG
from app.core import browser_history as rules
from app.data.browser_history_store import BrowserHistoryStore
from app.errors import INVALID_ARG, AppError

logger = logging.getLogger(__name__)

# 应用自己的页面：起始页、收藏夹管理、历史面板、Markdown 预览。它们不是「访问过的
# 网页」，记进来只会把真正的历史挤掉。前端也会挡一次；这边再挡一次是因为接口是
# 公开面，不能靠调用方守规矩。
INTERNAL_PATHS = ("/", "/index.html", "/start.html", "/preview", "/history.html",
                  "/bookmarks.html", "/browser-error.html")


class BrowserHistoryService:
    def __init__(self, store: BrowserHistoryStore):
        self._store = store

    # ---------------- 读 ----------------
    def read(self) -> dict:
        data = self._store.read()
        entries = sorted(data["entries"], key=lambda one: _int(one.get("last")),
                         reverse=True)
        return {"entries": entries, "total": len(entries),
                "limits": {"days": rules.KEEP_DAYS, "max": rules.MAX_ENTRIES}}

    # ---------------- 写 ----------------
    def add(self, raw) -> dict:
        """记一次访问或一次搜索。重复只加次数，不追加第二条。

        什么时候算「访问过」不在这里判断：应用页要等加载完成、地址驻留 1 秒才上报，
        宿主那边一收到 `reportUrl` 就记会把重定向和 SPA 连跳都写进来。
        """
        params = raw if isinstance(raw, dict) else {}
        now = int(time.time() * 1000)
        item = rules.entry(params, now)
        if item is None:
            raise AppError(INVALID_ARG, "历史条目需要 http(s)/file 地址或搜索词")
        if item["kind"] == rules.PAGE and (self._is_internal(item["url"])
                                           or self._is_search_page(item["url"])):
            return {"added": False, "total": self.read()["total"]}
        data = self._store.read()
        entries, created = rules.merge(data["entries"], item)
        inputs = data["inputs"]
        if params.get("input"):
            inputs = rules.merge_input(inputs, params.get("input"), item["key"], now)
        entries = rules.prune(entries, now)
        inputs = rules.prune_inputs(inputs, entries, now)
        saved = self._store.write({"entries": entries, "inputs": inputs})
        return {"added": created, "total": len(saved["entries"])}

    def remove(self, raw) -> dict:
        """按 id 或 key 删一条；本来就不在也回 removed=False（幂等）。

        前端是乐观更新（先摘掉再发请求，失败回滚），重复调用不该报错——否则
        「另一窗口刚清过」会变成一条红色错误提示。
        """
        params = raw if isinstance(raw, dict) else {}
        target = rules.text(params.get("id"), 64) or rules.text(params.get("key"), 400)
        if not target:
            raise AppError(INVALID_ARG, "要删哪一条历史？缺 id")
        data = self._store.read()
        kept = [one for one in data["entries"]
                if target not in (one.get("id"), one.get("key"))]
        removed = len(data["entries"]) - len(kept)
        if not removed:
            return {"removed": False, "total": len(data["entries"])}
        self._store.write({"entries": kept,
                           "inputs": rules.prune_inputs(data["inputs"], kept,
                                                        int(time.time() * 1000))})
        return {"removed": True, "total": len(kept)}

    def clear(self, raw) -> dict:
        """按时间段清空：最近 1 小时 / 今天 / 7 天 / 全部。"""
        params = raw if isinstance(raw, dict) else {}
        range_name = rules.text(params.get("range"), 10) or "all"
        now = int(time.time() * 1000)
        try:
            cutoff = rules.cutoff(range_name, now)
        except ValueError as exc:
            raise AppError(INVALID_ARG, f"不认识的时间段：{range_name}") from exc
        data = self._store.read()
        kept = [one for one in data["entries"] if _int(one.get("last")) < cutoff]
        removed = len(data["entries"]) - len(kept)
        if removed:
            self._store.write({"entries": kept,
                               "inputs": rules.prune_inputs(data["inputs"], kept, now)})
        return {"removed": removed, "total": len(kept)}

    # ---------------- 过滤 ----------------
    @staticmethod
    def _is_search_page(url: str) -> bool:
        """搜索结果页不再记一条：地址栏已经按搜索词记过，两行说的是同一件事。

        与 `browser.search_url` 比 host + path，不比 query——`?q=` 后面才是内容。
        """
        try:
            left = urlsplit(url)
            right = urlsplit(str(CONFIG["browser"]["search_url"]))
        except (KeyError, ValueError):
            return False
        return (left.hostname or "").lower() == (right.hostname or "").lower() \
            and left.path == right.path

    @staticmethod
    def _is_internal(url: str) -> bool:
        parts = urlsplit(url)
        if (parts.hostname or "") not in ("127.0.0.1", "localhost", "::1"):
            return False
        return parts.path in INTERNAL_PATHS


def _int(raw) -> int:
    try:
        return int(raw)
    except (TypeError, ValueError):
        return 0
