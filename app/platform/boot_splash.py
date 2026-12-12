"""启动骨架：先把窗框给出去，再往里填内容。

Tk 窗口在 mainloop 跑起来之前不会 map 到屏幕。而 build() 里建 WebView2 要花半秒多，
于是「双击之后、窗口出现之前」有整整一秒多是对着桌面的。这里在建完窗框、还没建控件
的时候逼一次 update()，让窗口先以底色 + 一行提示出现，等应用页建好再撤掉。

纯 Tk 控件，不依赖 WebView2——它出现的时候 WebView2 还不存在。
"""

from __future__ import annotations

import logging
import tkinter as tk

logger = logging.getLogger(__name__)

FONT = "Microsoft YaHei UI"
TEXT = "正在载入…"
DARK_INK = "#c8c8c8"
LIGHT_INK = "#3a3a3a"


def _ink(background: str) -> str:
    """按底色亮度挑前景色：深底浅字，浅底深字。"""
    try:
        raw = str(background).lstrip("#")
        r, g, b = (int(raw[i:i + 2], 16) / 255 for i in (0, 2, 4))
    except (ValueError, IndexError):
        return DARK_INK
    return LIGHT_INK if 0.299 * r + 0.587 * g + 0.114 * b > 0.6 else DARK_INK


def show(root, background: str, text: str = TEXT):
    """铺一块底色 + 居心提示并立刻映射窗口；失败返回 None（不影响启动）。"""
    try:
        label = tk.Label(root, text=text, bg=background, fg=_ink(background),
                         bd=0, font=(FONT, 11))
        label.place(relx=0.5, rely=0.5, anchor="center")
        root.update_idletasks()
        root.update()          # 这一下之前，桌面上连窗框都没有
        return label
    except Exception as exc:                           # noqa: BLE001 - 骨架不值得挡住启动
        logger.debug("启动骨架没显示出来：%s", exc)
        return None


def hide(label) -> None:
    """应用页已经铺上，撤掉骨架。"""
    if label is None:
        return
    try:
        label.destroy()
    except Exception as exc:                           # noqa: BLE001 - 窗口可能已被销毁
        logger.debug("撤启动骨架时忽略：%s", exc)
