"""移动类撤销 / 重做接口：只读状态 + 两个动作，具体逆操作在 MoveUndoService。"""

from __future__ import annotations

from app.api.dto import envelope


class MoveUndoApi:
    def __init__(self, service):
        self.service = service

    @envelope
    def state(self, params: dict) -> dict:
        return self.service.state()

    @envelope
    def undo(self, params: dict) -> dict:
        return self.service.undo()

    @envelope
    def redo(self, params: dict) -> dict:
        return self.service.redo()
