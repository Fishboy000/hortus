"""原生下载的右下角通知卡：进度、取消、完成与失败共用一张卡。"""
from __future__ import annotations

import tkinter as tk


class DownloadNotice:
    def __init__(self, root) -> None:
        self.root = root
        self.cards = {}
        self.timers = {}

    def show(self, key: int, name: str, detail: str, action=None) -> None:
        card = self.cards.get(key)
        if card is None:
            card = self._make(key)
            self.cards[key] = card
        card["name"].configure(text=name)
        card["detail"].configure(text=detail)
        button = card["action"]
        if action:
            label, command = action
            button.configure(text=label, command=command)
            button.pack(side="right", padx=(8, 0))
        else:
            button.pack_forget()
        self._cancel_timer(key)
        self._layout()

    def expire(self, key: int, delay: int) -> None:
        self._cancel_timer(key)
        if delay:
            self.timers[key] = self.root.after(delay, lambda: self.close(key))

    def _make(self, key: int) -> dict:
        win = tk.Toplevel(self.root)
        win.overrideredirect(True)
        win.attributes("-topmost", True)
        win.configure(bg="#202124")
        box = tk.Frame(win, bg="#202124", padx=12, pady=10)
        box.pack(fill="both", expand=True)
        top = tk.Frame(box, bg="#202124")
        top.pack(fill="x")
        name = tk.Label(top, bg="#202124", fg="#f1f3f4", anchor="w", justify="left",
                        font=("Microsoft YaHei UI", 9, "bold"), wraplength=285)
        name.pack(side="left", fill="x", expand=True)
        close = tk.Button(top, text="×", command=lambda: self.close(key), bd=0,
                          bg="#202124", fg="#9aa0a6", activeforeground="#ffffff",
                          font=("Microsoft YaHei UI", 11), width=2)
        close.pack(side="right")
        body = tk.Frame(box, bg="#202124")
        body.pack(fill="x", pady=(5, 0))
        action = tk.Button(body, text="取消", command=lambda: None, bd=0, padx=9,
                           bg="#303134", fg="#e8eaed", activebackground="#3c4043",
                           font=("Microsoft YaHei UI", 8))
        action.pack(side="right")
        detail = tk.Label(body, bg="#202124", fg="#bdc1c6", anchor="w", justify="left",
                          font=("Microsoft YaHei UI", 8), wraplength=240)
        detail.pack(side="left", fill="x", expand=True)
        return {"window": win, "name": name, "detail": detail, "action": action}

    def _cancel_timer(self, key: int) -> None:
        timer = self.timers.pop(key, None)
        if timer is not None:
            try:
                self.root.after_cancel(timer)
            except tk.TclError:
                pass

    def _layout(self) -> None:
        try:
            right = self.root.winfo_rootx() + self.root.winfo_width()
            bottom = self.root.winfo_rooty() + self.root.winfo_height()
            y = bottom - 12
            for key in reversed(list(self.cards)):
                card = self.cards[key]
                win = card["window"]
                height = max(74, win.winfo_reqheight())
                y -= height
                win.geometry(f"370x{height}+{max(0, right - 382)}+{max(0, y)}")
                y -= 8
        except tk.TclError:
            pass

    def close(self, key: int) -> None:
        self._cancel_timer(key)
        card = self.cards.pop(key, None)
        if card is not None:
            try:
                card["window"].destroy()
            except tk.TclError:
                pass
            self._layout()

    def shutdown(self) -> None:
        for key in list(self.cards):
            self.close(key)
