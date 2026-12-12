"""漫游配置的持久化：`data/wander_config.json`。

v2（当前）结构：

    {
      "version": 2,
      "scope_items":   [{"id": 68, "name": "日常琐记", "created_at": "2026-06-03 12:37:07"}],
      "history_items": [{"id": 766, "name": "...", "created_at": "..."}],
      "selected_node_ids": [68, 501, 111],    // 镜像：旧版软件 / 外部工具仍可读
      "wander_history": [766, ...]            // 镜像
    }

**为什么从「一串 id」升级成「带指纹的条目」——id 不是稳定身份。**
`NodeRepo.next_id()` 是 `max(id)+1`，删掉一篇笔记之后，新建的笔记会拿到同一个 id；
从回收站恢复旧笔记时若撞号，`core/trashplan.assign_ids` 会把整批**重新编号**。于是
配置里那个 id 可能已经指向另一篇完全不同的笔记，而界面上一点异常都看不出来——漫游
会静默走进别人家。带上 `created_at` 当指纹就能识破：改名不动它、id 被别的节点占用
时它必变。（实测当前库 706 个节点里 554 个带 `created_at` 且无一重复；剩下 21.5%
没有该字段的节点只能退化为「校验 id 是否还在」，这一点写在 service 的校验注释里。）

v1 仍然读得进来：老配置只有 id，读时自动升级为 v2，指纹留空表示"尚未取信"，
由 `WanderService` 在校验时按当前节点补齐。

为什么不并进 `ui_state.json`：那里是右栏折叠之类的纯界面偏好，丢了只是回到默认布局；
漫游范围是用户一个个挑出来的业务选择，丢了要重挑，值得留 .bak。

为什么不并进 `garden.json`：每点一次漫游都要写一次历史，而 `persist_nodes` 写的是整个
库（实测 700KB 量级）并连带一份快照，`backup_keep` 只有 10 份，几十次漫游就会把有价值
的历史快照全部轮转掉——这正是 `recent_write_gap` 存在的同一个坑。

本模块只做"安全读写 + 归一化"，范围与历史的语义规则在 `app/services/wander_service.py`。
"""

from __future__ import annotations

import threading
from pathlib import Path

from app.core.wander import Entry
from app.data.json_store import atomic_write, load_json

SELECTED_KEY = "selected_node_ids"          # v1 键；v2 里退化为镜像
HISTORY_KEY = "wander_history"              # 同上
SCOPE_KEY = "scope_items"                   # v2 真身
HISTORY_ITEMS_KEY = "history_items"         # v2 真身
VERSION = 2

_KNOWN = {SELECTED_KEY, HISTORY_KEY, SCOPE_KEY, HISTORY_ITEMS_KEY, "version"}


class WanderStore:
    def __init__(self, path: Path | str):
        self._path = Path(path)
        # emit 可能在后台线程触发删除钩子，与 HTTP 线程的读写要串行
        self._lock = threading.RLock()

    def read(self) -> dict:
        """读配置并归一化成 v2。

        返回 `{"version", "scope", "history", "extra", "upgraded"}`；文件不存在 /
        损坏 / 形状不对一律回落到空配置（不阻断漫游）。损坏时不抛：`load_json`
        对损坏文件会抛 AppError，但漫游配置的损坏没有修复价值（重挑一次即可），
        让整个漫游功能报错反而更糟。
        """
        with self._lock:
            try:
                raw = load_json(self._path, default=None)
            except Exception:                          # noqa: BLE001 - 配置坏了不该拖垮漫游
                raw = None
        if not isinstance(raw, dict):
            raw = {}
        extra = {k: v for k, v in raw.items() if k not in _KNOWN}

        # 用「键在不在」判断是不是 v2，而不是「列表空不空」：
        # 用户清空范围时 scope_items 就是 []，此时不能回落去读 v1 镜像。
        if SCOPE_KEY in raw or HISTORY_ITEMS_KEY in raw:
            scope = _entries(raw.get(SCOPE_KEY))
            history = _entries(raw.get(HISTORY_ITEMS_KEY))
            upgraded = raw.get("version") != VERSION
        else:
            scope = [Entry(nid) for nid in as_ids(raw.get(SELECTED_KEY))]
            history = [Entry(nid) for nid in as_ids(raw.get(HISTORY_KEY))]
            upgraded = True

        return {"version": VERSION, "scope": scope, "history": history,
                "extra": extra, "upgraded": upgraded}

    def write(self, scope: list[Entry] | None = None,
              history: list[Entry] | None = None) -> dict:
        """写配置。只覆盖传入的那一项，另一项沿用磁盘现状；未知键原样保留。"""
        with self._lock:
            data = self.read()
            scope = data["scope"] if scope is None else list(scope)
            history = data["history"] if history is None else list(history)
            out = dict(data["extra"])
            out["version"] = VERSION
            out[SCOPE_KEY] = [e.to_dict() for e in scope]
            out[HISTORY_ITEMS_KEY] = [e.to_dict() for e in history]
            out[SELECTED_KEY] = [e.id for e in scope]      # 镜像：只写不读
            out[HISTORY_KEY] = [e.id for e in history]     # 镜像：只写不读
            atomic_write(self._path, out, backup_keep=1)
        return {"version": VERSION, "scope": scope, "history": history,
                "extra": data["extra"], "upgraded": False}


def _entries(raw) -> list[Entry]:
    """把任意形状的条目列表清洗成 `Entry`：丢掉没有合法 id 的项，同 id 保留第一个。"""
    if not isinstance(raw, (list, tuple)):
        return []
    out: list[Entry] = []
    seen: set[int] = set()
    for item in raw:
        entry = _entry(item)
        if entry is None or entry.id in seen:
            continue
        seen.add(entry.id)
        out.append(entry)
    return out


def _entry(item) -> Entry | None:
    if not isinstance(item, dict):
        return None
    ids = as_ids([item.get("id")])
    if not ids:
        return None
    return Entry(id=ids[0],
                 name=str(item.get("name") or ""),
                 created_at=str(item.get("created_at") or "").strip())


def as_ids(raw) -> list[int]:
    """把任意形状的 id 列表清洗成「去重 + 保序」的 int 列表。

    旧数据里出现过字符串 id 与 None（同步工具写入的脏值），直接用会让
    `int()` 在漫游中途抛错，所以在入口一次性清干净。
    """
    if not isinstance(raw, (list, tuple)):
        return []
    out: list[int] = []
    seen: set[int] = set()
    for item in raw:
        if isinstance(item, bool):                     # bool 是 int 子类，别让 True 变成 1
            continue
        if isinstance(item, float):
            # 68.9 截断成 68 会静默指向**另一篇**笔记，比丢掉这个脏值危险得多
            if not item.is_integer():
                continue
            item = int(item)
        try:
            nid = int(item)
        except (TypeError, ValueError):
            continue
        if nid in seen:
            continue
        seen.add(nid)
        out.append(nid)
    return out
