"""快捷记录用例：打开面板取模板、提交记录、模板增删改。

业务规则全在这里，纯渲染在 `app/core/quicknote.py`，模板落盘在
`app/data/quicknote_store.py`。创建节点与写正文仍然走 `NodeService`——
本模块不绕过既有用例，也不 import 任何其他 service（R3）。

目标位置的优先级（打开与提交同口径）：
    模板指定的目标 → 默认收件箱（草稿箱）→ 根目录
目标失效时自动回落到下一档，并在返回里带 `fallback`，前端据此说明一句。
"""

from __future__ import annotations

from uuid import uuid4

from app.config import CONFIG
from app.core.models import TYPE_FOLDER, TYPE_NOTE
from app.core.quicknote import TITLE_TOKEN, derive_title, render_template, tidy
from app.errors import NOT_FOUND, AppError, invalid_arg

# 快捷记录的长度上限。自动取标题那条路本来就只取 48 字，但**显式填的标题**和正文
# 一路没有校验：实测一次能写进 1 万字标题 + 200 万字正文，树列表、JSON、备份都跟着胀
# （2026-11-28 体检 P2-25）。上限取得比正常使用宽得多，撞上就明确报错，不静默截断。
MAX_TITLE_CHARS = 200
MAX_BODY_CHARS = 200_000


class QuickNoteService:
    def __init__(self, node_service, store, inbox_id: int | None):
        self.node_service = node_service
        self.store = store
        self.inbox_id = inbox_id

    # ---------------- 读 ----------------
    def snapshot(self) -> dict:
        """面板 / 设置页共用的一份快照：模板（含渲染骨架）+ 可选目标 + 收件箱。"""
        inbox = self._folder_or_none(self.inbox_id)
        data = self.store.read()
        templates = [self._view(item, inbox) for item in data["templates"]]
        return {
            "templates": templates,
            "destinations": self._destinations(),
            "inbox": _inbox_brief(inbox),
        }

    def _view(self, item: dict, inbox) -> dict:
        stored = item["target_node_id"]
        target = inbox if stored is None else self._folder_or_none(stored)
        ok = stored is None or target is not None
        if target is None:
            target = inbox                       # 显式目标失效 → 默认收件箱
        rendered = render_template(item["body"])
        return {
            "id": item["id"],
            "name": item["name"],
            "body": item["body"],
            "target_node_id": stored,
            "target_ok": ok,
            "target_name": target.name if target is not None else "根目录",
            "resolved_target_id": target.id if target is not None else None,
            "skeleton": rendered["skeleton"],
            "caret": rendered["caret"],
            "title_index": rendered["title_index"],
        }

    def _destinations(self) -> list[dict]:
        out: list[dict] = []
        self._walk_dest(self.node_service.get_tree(), 0, "", out)
        return out

    def _walk_dest(self, items: list[dict], depth: int, prefix: str, out: list[dict]) -> None:
        for item in items:
            path = f"{prefix} › {item['name']}" if prefix else item["name"]
            if item["type"] == TYPE_FOLDER:
                out.append({"id": item["id"], "name": item["name"],
                            "depth": depth, "path": path})
                self._walk_dest(item.get("children") or [], depth + 1, path, out)
            else:
                self._walk_dest(item.get("children") or [], depth, prefix, out)

    # ---------------- 写：记一条 ----------------
    def submit(self, template_id: str, title: str, body: str,
               parent_id: int | None) -> dict:
        raw = (body or "").replace("\r\n", "\n").replace("\r", "\n")
        clean_title = _clean_text(title)
        if not clean_title and not raw.strip():
            raise invalid_arg("写点什么再记录")
        if len(clean_title) > MAX_TITLE_CHARS:
            raise invalid_arg(f"标题最长 {MAX_TITLE_CHARS} 字，现在 {len(clean_title)} 字")
        # 按字符数而不是字节数判：中文一个字算一个，用户看得懂这条提示
        if len(raw) > MAX_BODY_CHARS:
            raise invalid_arg(
                f"正文最长 {MAX_BODY_CHARS} 字，现在 {len(raw)} 字；长文请建笔记后在正文里写")

        name = self._title_of(clean_title, raw)
        text = tidy(raw.replace(TITLE_TOKEN, name))
        dest, fallback = self._destination(parent_id, template_id)
        node = self.node_service.create_node(name=name, parent_id=dest,
                                             node_type=TYPE_NOTE,
                                             allow_duplicate_names=True)
        self.node_service.save_content(node["id"], text)
        return {
            "id": node["id"],
            "name": name,
            "parent_id": dest,
            "destination": self._name_of(dest),
            "fallback": fallback,
        }

    def _title_of(self, clean_title: str, raw: str) -> str:
        if clean_title:
            return clean_title
        if TITLE_TOKEN in raw:
            # 模板里留了标题位、用户却没填：给一个明确占位，别把日期/分隔线当标题
            return "未命名记录"
        derived = derive_title(raw, CONFIG["quick_note_title_len"])
        return derived or "未命名记录"

    def _destination(self, parent_id: int | None, template_id: str) -> tuple[int | None, bool]:
        folder = self._folder_or_none(parent_id)
        if folder is not None:
            return folder.id, False
        folder = self._folder_or_none(self._template_target(template_id))
        if folder is not None:
            return folder.id, parent_id is not None
        folder = self._folder_or_none(self.inbox_id)
        return (folder.id if folder is not None else None), parent_id is not None

    def _template_target(self, template_id: str) -> int | None:
        for item in self.store.read()["templates"]:
            if item["id"] == template_id:
                return item["target_node_id"]
        return None

    # ---------------- 写：模板管理 ----------------
    def save_template(self, payload: dict) -> dict:
        data = self.store.read()
        items = list(data["templates"])
        name = _clean_text(payload.get("name"))
        if not name:
            raise invalid_arg("模板名称不能为空")
        if len(name) > CONFIG["quick_note_name_len"]:
            raise invalid_arg(f"模板名称最多 {CONFIG['quick_note_name_len']} 个字")
        body = payload.get("body") or ""
        if not isinstance(body, str):
            raise invalid_arg("模板正文必须是文本")

        target = _as_target(payload.get("target_node_id"))
        if target is not None and self._folder_or_none(target) is None:
            raise invalid_arg(f"模板目标文件夹不存在：{target}")

        tpl_id = str(payload.get("id") or "").strip() or self._new_id(items)
        item = {"id": tpl_id, "name": name, "target_node_id": target, "body": body}
        self.store.write(_replace_or_append(items, item))
        return self.snapshot()

    def set_target(self, template_id: str, target_node_id) -> dict:
        """只更新模板的目标文件夹（面板里「更换」即落盘），其余字段不动。"""
        tpl_id = str(template_id or "").strip()
        target = _as_target(target_node_id)
        if target is not None and self._folder_or_none(target) is None:
            raise invalid_arg(f"模板目标文件夹不存在：{target}")
        items = list(self.store.read()["templates"])
        for item in items:
            if item["id"] == tpl_id:
                item["target_node_id"] = target
                self.store.write(items)
                return self.snapshot()
        raise AppError(NOT_FOUND, f"模板不存在：{tpl_id}")

    def delete_template(self, template_id: str) -> dict:
        items = list(self.store.read()["templates"])
        if not any(item["id"] == template_id for item in items):
            raise AppError(NOT_FOUND, f"模板不存在：{template_id}")
        if len(items) <= 1:
            raise invalid_arg("至少保留一个模板")
        self.store.write([item for item in items if item["id"] != template_id])
        return self.snapshot()

    def _new_id(self, items: list[dict]) -> str:
        used = {item["id"] for item in items}
        while True:
            tpl_id = f"tpl-{uuid4().hex[:8]}"
            if tpl_id not in used:
                return tpl_id

    # ---------------- 小工具 ----------------
    def _folder_or_none(self, node_id):
        if node_id is None:
            return None
        try:
            node = self.node_service.nodes.get(int(node_id))
        except (AppError, TypeError, ValueError):
            return None
        return node if node.type == TYPE_FOLDER else None

    def _name_of(self, node_id: int | None) -> str:
        node = self._folder_or_none(node_id)
        return node.name if node is not None else "根目录"


def _inbox_brief(inbox) -> dict:
    return {
        "id": inbox.id if inbox is not None else None,
        "name": inbox.name if inbox is not None else "根目录",
        "exists": inbox is not None,
    }


def _replace_or_append(items: list[dict], item: dict) -> list[dict]:
    for index, current in enumerate(items):
        if current["id"] == item["id"]:
            items[index] = item
            return items
    items.append(item)
    return items


def _clean_text(value) -> str:
    return " ".join(str(value or "").split())


def _as_target(raw) -> int | None:
    if raw is None or raw == "" or isinstance(raw, bool):
        return None
    try:
        return int(raw)
    except (TypeError, ValueError) as exc:
        raise invalid_arg(f"目标必须是节点 id，收到 {raw!r}") from exc
