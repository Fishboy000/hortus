"""快捷记录模板的持久化：`data/quick_note.json`。

    {
      "version": 1,
      "templates": [
        {"id": "blank", "name": "空白", "target_node_id": 650, "body": ""},
        ...
      ]
    }

模板 id 是稳定字符串——前端靠它选模板、切模板，绝不按下标。旧版按下标存，
用户删掉中间一条之后，所有面板打开时选中的模板都会静默错位。

为什么不并进 `ui_state.json`：模板正文与目标位置是用户编辑的业务配置，
丢了要重写；独立文件才能单独留 .bak。为什么不并进 `garden.json`：模板改动
不该触发整库（含全部节点）的一次原子写与快照轮转。

文件缺失 / 损坏 / 形状不对一律回落到内置模板；只有 `templates` 键存在且
清洗后为空才认作「用户删光了」，不拿内置模板复活。
"""

from __future__ import annotations

import threading
from pathlib import Path

from app.core.quicknote import default_templates
from app.data.json_store import atomic_write, load_json, quarantine_corrupt

VERSION = 1
VERSION_KEY = "version"
TEMPLATES_KEY = "templates"
_KNOWN = {VERSION_KEY, TEMPLATES_KEY}


class QuickNoteStore:
    def __init__(self, path: Path | str):
        self._path = Path(path)
        self._lock = threading.RLock()

    def read(self) -> dict:
        with self._lock:
            try:
                raw = load_json(self._path, default=None)
            except Exception:                      # noqa: BLE001 - 模板坏了不该拖垮面板
                quarantine_corrupt(self._path)     # 留证，免得回落默认值后被 write 覆盖
                raw = None
        if not isinstance(raw, dict):
            return _payload(default_templates(), {})
        extra = {k: v for k, v in raw.items() if k not in _KNOWN}
        if TEMPLATES_KEY not in raw:
            return _payload(default_templates(), extra)
        items = _clean_list(raw.get(TEMPLATES_KEY))
        if not items and raw.get(TEMPLATES_KEY):
            items = default_templates()            # 全是脏条目，按损坏处理
        return _payload(items, extra)

    def write(self, templates: list[dict]) -> dict:
        with self._lock:
            data = self.read()
            out = dict(data["extra"])
            out["version"] = VERSION
            out[TEMPLATES_KEY] = _clean_list(templates)
            atomic_write(self._path, out, backup_keep=1)
        return self.read()


def _payload(templates: list[dict], extra: dict) -> dict:
    return {"version": VERSION, "templates": templates, "extra": extra}


def _clean_list(raw) -> list[dict]:
    if not isinstance(raw, (list, tuple)):
        return []
    out: list[dict] = []
    seen: set[str] = set()
    for item in raw:
        cleaned = _clean_template(item)
        if cleaned is None or cleaned["id"] in seen:
            continue
        seen.add(cleaned["id"])
        out.append(cleaned)
    return out


def _clean_template(item) -> dict | None:
    if not isinstance(item, dict):
        return None
    tpl_id = str(item.get("id") or "").strip()
    name = str(item.get("name") or "").strip()
    if not tpl_id or not name:
        return None
    body = item.get("body")
    return {
        "id": tpl_id,
        "name": name,
        "target_node_id": _target(item.get("target_node_id")),
        "body": body if isinstance(body, str) else "",
    }


def _target(raw) -> int | None:
    """目标 id 归一化：空 / bool / 非整数一律当「默认收件箱」。"""
    if raw is None or raw == "" or isinstance(raw, bool):
        return None
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return None
    return value
