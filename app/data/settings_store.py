"""设置的持久化：读写 garden.json 顶层的 `settings` 与 `button_layout`。

只负责"把值安全地读出来 / 写回去"，不做校验也不定默认值——那是 service 的事。

**必须保留未知键**：旧数据里 `settings` 还有 `shortcuts`（10 个快捷键）、`font_size`、
`max_recent_nodes`，v2 目前不全用，但一个都不能丢——用户回到旧软件还要用它们。
所以写入一律是"读出 → 合并 → 写回"，绝不是整体替换。
"""

from __future__ import annotations

from app.data.repository import GardenStore

SETTINGS_KEY = "settings"
LAYOUT_KEY = "button_layout"


class SettingsStore:
    def __init__(self, store: GardenStore):
        self.store = store

    def read(self) -> dict:
        raw = self.store.raw.get(SETTINGS_KEY)
        return dict(raw) if isinstance(raw, dict) else {}

    def write(self, values: dict) -> None:
        """合并写入：原有键（含 v2 不认识的）全部保留，只覆盖传入的。"""
        merged = self.read()
        merged.update(values)
        self.store.raw[SETTINGS_KEY] = merged
        self.store.persist_nodes()

    def read_layout(self) -> list:
        raw = self.store.raw.get(LAYOUT_KEY)
        return list(raw) if isinstance(raw, list) else []

    def write_layout(self, ids: list) -> None:
        self.store.raw[LAYOUT_KEY] = list(ids)
        self.store.persist_nodes()
