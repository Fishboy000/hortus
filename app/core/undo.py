"""会话级撤销 / 重做栈（纯内存，不落盘）。

只存「怎么做逆操作」的描述，不存整库快照：
  · 一次拖拽可能带整棵子树，存快照等于每次移动都复制一份树；
  · 逆操作必须校验现场（节点 / 文件还在不在），快照回写会把用户此后的修改一起抹掉。

栈刻意短（默认 20 步）且不设 TTL：撤销是「刚做完、马上后悔」的动作，
会话结束就清空；重启后拿旧描述去改盘比不能撤销更危险。
"""

from __future__ import annotations

from dataclasses import dataclass, field

MAX_STEPS = 20


@dataclass
class UndoStack:
    """双栈：undo / redo 各一份，push 新操作时清空 redo。

    条目是 `{label, undo, redo}` 的普通字典；`undo` / `redo` 各是一段
    「执行器认识的描述」，本模块不解释内容。
    """

    limit: int = MAX_STEPS
    _undo: list[dict] = field(default_factory=list)
    _redo: list[dict] = field(default_factory=list)

    def push(self, entry: dict) -> None:
        """记录一次新操作：进入 undo 栈，并清空旧的 redo 分支。"""
        if not entry:
            return
        self._append_undo(entry)
        self._redo.clear()

    def push_undo(self, entry: dict) -> None:
        """重做成功后把条目放回 undo 栈；保留剩余 redo，连续重做才不会断。"""
        if not entry:
            return
        self._append_undo(entry)

    def _append_undo(self, entry: dict) -> None:
        self._undo.append(entry)
        del self._undo[:-self.limit]

    def pop_undo(self) -> dict | None:
        return self._undo.pop() if self._undo else None

    def pop_redo(self) -> dict | None:
        return self._redo.pop() if self._redo else None

    def push_redo(self, entry: dict) -> None:
        if entry:
            self._redo.append(entry)

    def back_to_undo(self, entry: dict) -> None:
        """撤销失败时把条目放回原栈，不让一次文件冲突吞掉整段历史。"""
        if entry:
            self._undo.append(entry)

    def back_to_redo(self, entry: dict) -> None:
        if entry:
            self._redo.append(entry)

    def clear(self) -> None:
        self._undo.clear()
        self._redo.clear()

    def state(self) -> dict:
        undo_top = self._undo[-1] if self._undo else None
        redo_top = self._redo[-1] if self._redo else None
        return {
            "can_undo": bool(undo_top),
            "can_redo": bool(redo_top),
            "undo_label": (undo_top or {}).get("label"),
            "redo_label": (redo_top or {}).get("label"),
            "undo_count": len(self._undo),
            "redo_count": len(self._redo),
        }
