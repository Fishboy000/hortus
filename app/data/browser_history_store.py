"""浏览器历史的数据文件：`data/browser_history.json`。

为什么不并进 `startpage.json`：历史是高频写入（每访问一页至少一次），起始页也高频，
两块混在一个文件里会互相触发整份重写与 `.bak` 轮转；而且历史是「可以随时清空」的
数据，单独一个文件才清得干净。

形状（version 固定 1）：
    {
      "version": 1,
      "entries": [
        {"id": "h…", "kind": "page", "key": "…", "url": "https://…",
         "title": "…", "host": "example.com", "visits": 3, "typed": true,
         "at": 1764…, "last": 1764…},
        {"id": "h…", "kind": "search", "key": "s:…", "query": "重庆 天气",
         "engine": "", "visits": 1, "typed": true, "at": …, "last": …}
      ],
      "inputs": [
        {"qkey": "…", "q": "…", "target": "<entries[].key>", "count": 2.3,
         "at": …, "last": …}
      ]
    }

这一层只做形状安全（类型、长度、去重），合并与裁剪在 `app/core/browser_history.py`。
"""

from __future__ import annotations

import threading
from pathlib import Path

from app.core import browser_history as rules
from app.data.json_store import atomic_write, load_json, quarantine_corrupt

VERSION = 1
_KNOWN = {"version", "entries", "inputs"}


class BrowserHistoryStore:
    def __init__(self, path: Path | str):
        self._path = Path(path)
        self._lock = threading.RLock()

    def read(self) -> dict:
        return _view(self._load())

    def write(self, data: dict) -> dict:
        """整包写入；历史是旁路数据，`.bak` 只留 2 份，不跟核心库抢快照预算。"""
        with self._lock:
            out = dict(_extra(self._load()))
            out["version"] = VERSION
            out["entries"] = _clean_entries(data.get("entries"))
            out["inputs"] = _clean_inputs(data.get("inputs"), out["entries"])
            atomic_write(self._path, out, backup_keep=2)
        return _view(out)

    def _load(self):
        with self._lock:
            try:
                return load_json(self._path, default=None)
            except Exception:                      # noqa: BLE001 - 历史坏了不该拖垮启动
                quarantine_corrupt(self._path)     # 留证，免得回落空表后被 write 覆盖
                return None


def _view(raw) -> dict:
    data = raw if isinstance(raw, dict) else {}
    entries = _clean_entries(data.get("entries"))
    return {
        "version": VERSION,
        "entries": entries,
        "inputs": _clean_inputs(data.get("inputs"), entries),
    }


def _extra(raw) -> dict:
    data = raw if isinstance(raw, dict) else {}
    return {k: v for k, v in data.items() if k not in _KNOWN}


def _clean_entries(raw) -> list[dict]:
    if not isinstance(raw, (list, tuple)):
        return []
    out: list[dict] = []
    seen: set[str] = set()
    for item in raw:
        cleaned = _clean_entry(item)
        if cleaned is None or cleaned["key"] in seen:
            continue
        seen.add(cleaned["key"])
        out.append(cleaned)
    return out


def _clean_entry(item) -> dict | None:
    if not isinstance(item, dict):
        return None
    kind = item.get("kind")
    if kind == rules.SEARCH:
        q = rules.query(item.get("query"))
        if not q:
            return None
        key = rules.search_key(q)
        return {"id": _id(item, key), "kind": rules.SEARCH, "key": key, "query": q,
                "engine": rules.text(item.get("engine"), 40),
                "visits": _int(item.get("visits"), 1), "typed": item.get("typed") is not False,
                "at": _int(item.get("at")), "last": _int(item.get("last"))}
    if kind != rules.PAGE:
        return None
    url = rules.text(item.get("url"), rules.URL_MAX)
    if not url:
        return None
    key = rules.page_key(url)
    return {"id": _id(item, key), "kind": rules.PAGE, "key": key, "url": url,
            "title": rules.text(item.get("title"), rules.TITLE_MAX) or url,
            "host": rules.text(item.get("host"), 200) or rules.host_of(url),
            "visits": _int(item.get("visits"), 1), "typed": item.get("typed") is True,
            "at": _int(item.get("at")), "last": _int(item.get("last"))}


def _clean_inputs(raw, entries: list[dict]) -> list[dict]:
    if not isinstance(raw, (list, tuple)):
        return []
    keys = {one["key"] for one in entries}
    out: list[dict] = []
    seen: set[tuple[str, str]] = set()
    for item in raw:
        cleaned = _clean_input(item, keys)
        if cleaned is None:
            continue
        pair = (cleaned["qkey"], cleaned["target"])
        if pair in seen:
            continue
        seen.add(pair)
        out.append(cleaned)
    return out


def _clean_input(item, keys: set[str]) -> dict | None:
    if not isinstance(item, dict):
        return None
    qkey = rules.query_key(item.get("q"))
    target = rules.text(item.get("target"), 400)
    if not qkey or target not in keys:
        return None
    return {"qkey": qkey, "q": rules.query(item.get("q")) or qkey,
            "target": target, "count": _float(item.get("count"), 1.0),
            "at": _int(item.get("at")), "last": _int(item.get("last"))}


def _id(item: dict, key: str) -> str:
    given = rules.text(item.get("id"), 40)
    return given if given.startswith("h") else rules.entry_id(key)


def _int(raw, default: int = 0) -> int:
    try:
        return max(0, int(raw))
    except (TypeError, ValueError):
        return default


def _float(raw, default: float) -> float:
    try:
        return min(rules.INPUT_CAP, max(0.0, float(raw)))
    except (TypeError, ValueError):
        return default

