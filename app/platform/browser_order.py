"""内置浏览器的标签顺序：只挪列表，不碰 WebView2 与选中态。

从 browser_tabs.py 拆出来有两个理由：那份文件已经贴着 400 行红线；
而「拖到哪个位置」是纯列表运算，与建块 / 销毁 / 铺放都没有关系，
单测可以直接喂假 Tab，不必假工厂也不起 Tk。
"""

from __future__ import annotations


def move_to(items, tid, to):
    """按 id 把一项挪到目标下标；认不出或没动就原样返回（同一对象）。"""
    try:
        want = int(tid)
        at = next(i for i, one in enumerate(items) if one.id == want)
        dst = int(to)
    except (TypeError, ValueError, StopIteration):
        return items
    dst = max(0, min(dst, len(items) - 1))
    if dst == at:
        return items
    moved = items[at]
    result = list(items)
    result.pop(at)
    result.insert(dst, moved)
    return result


class BrowserOrderMixin:
    """`BrowserTabs` 的调序与标签条动作分派。"""

    def reorder(self, tid, to) -> None:
        """拖完只改顺序，不重铺：标签显隐跟随 active，与先后无关。"""
        ordered = move_to(self.tabs, tid, to)
        if ordered is not self.tabs:
            self.tabs = ordered

    def command(self, value) -> None:
        """标签条动作：新建 / 切换 / 关闭 / 拖动调序。

        第 3 参是拖动落点；老桥只送两参，靠 `rest` 兜底而不是改桥签名。
        """
        action, tid, *rest = value
        if action == "move":
            self.reorder(tid, rest[0] if rest else 0)
            return
        self._click(action, tid)

    def _click(self, action, tid) -> None:
        """老三件套单独成函数：四个分支叠在一个函数里会顶到嵌套红线。"""
        if action == "new":
            self.open("", new=True)
        elif action == "pick":
            self.pick(tid)
        elif action == "close":
            self.close(tid)
