"""UI 偏好持久化：右栏折叠、rail 配置等前端状态。

为什么独立于 settings：settings 在 garden.json 里走白名单校验，是「业务配置」；
这里是纯前端界面状态，量小、无校验价值，单独一份 JSON 免得互相干扰。
不生成 .bak 快照——丢了也只是回到默认布局，不值得占轮转名额。
"""

from __future__ import annotations

from pathlib import Path

from app.data.json_store import atomic_write, load_json


class UiStateService:
    """读写 data/ui_state.json。save 做浅合并：前端传哪些键就更新哪些。"""

    def __init__(self, path: Path):
        self._path = Path(path)

    def read(self) -> dict:
        data = load_json(self._path, default={})
        return data if isinstance(data, dict) else {}

    def update(self, patch: dict | None) -> dict:
        if not isinstance(patch, dict):
            patch = {}
        data = self.read()
        data.update(patch)
        atomic_write(self._path, data, backup_keep=1)
        return data
