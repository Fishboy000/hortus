"""移动类撤销 / 重做的扁平接口。

与正文历史（history_*）分开：那边看的是每次保存的版本，这边只回退「刚才那次移动」。
"""

from __future__ import annotations


class MoveUndoCalls:
    def move_undo_state(self, params: dict | None = None) -> dict:
        return self._move_undo.state(params or {})

    def move_undo(self, params: dict | None = None) -> dict:
        return self._move_undo.undo(params or {})

    def move_redo(self, params: dict | None = None) -> dict:
        return self._move_undo.redo(params or {})
