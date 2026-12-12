"""WebView2 图片另存为：立即压制原生保存框，再投递到主线程选路径。"""
from __future__ import annotations

import ctypes
import logging
import mimetypes
import os
import time
import tkinter as tk
from dataclasses import dataclass
from tkinter import filedialog

from app.platform import webview_events as com

logger = logging.getLogger(__name__)

c = ctypes
IID_CORE_25 = "b5a86092-df50-5b4f-a17b-6c8f8b40b771"
ADD_SAVE_AS_SHOWING = 128
REMOVE_SAVE_AS_SHOWING = 129
ARGS_GET_MIME = 3
ARGS_PUT_CANCEL = 4
ARGS_PUT_SUPPRESS = 6
ARGS_GET_DEFERRAL = 8
ARGS_PUT_PATH = 9
ARGS_GET_PATH = 10
ARGS_PUT_ALLOW_REPLACE = 11
DEFERRAL_COMPLETE = 3
FOLLOWUP_SECONDS = 15

_GET_DEFERRAL = c.WINFUNCTYPE(c.c_long, c.c_void_p, c.POINTER(c.c_void_p))
_PUT_TEXT = c.WINFUNCTYPE(c.c_long, c.c_void_p, c.c_wchar_p)
_ADD = com._ADD
_REMOVE = c.WINFUNCTYPE(c.c_long, c.c_void_p, c.c_longlong)
_NOARGS = c.WINFUNCTYPE(c.c_long, c.c_void_p)


def _put_bool(obj: int, slot: int, value: bool) -> bool:
    return com._call(com._PUT_BOOL, obj, slot, int(value)) == 0


def _put_path(obj: int, path: str) -> bool:
    return com._call(_PUT_TEXT, obj, ARGS_PUT_PATH, path) == 0


def _add_event(obj: int, sink: int) -> int:
    token = c.c_longlong()
    return token.value if com._call(_ADD, obj, ADD_SAVE_AS_SHOWING, sink,
                                    c.byref(token)) == 0 else -1


def _remove_event(obj: int, token: int) -> None:
    if token >= 0:
        com._call(_REMOVE, obj, REMOVE_SAVE_AS_SHOWING, token)


def _complete(deferral: int) -> None:
    if deferral:
        com._call(_NOARGS, deferral, DEFERRAL_COMPLETE)
        com._release(deferral)


def _h_save_as(this, sender, args):
    emit = com._payload(this)
    if not emit or not args:
        return 0
    deferral = c.c_void_p()
    retained = False
    try:
        call = _GET_DEFERRAL(com._vtbl(args)[ARGS_GET_DEFERRAL])
        if call(args, c.byref(deferral)) != 0 or not deferral.value:
            logger.warning("另存为事件无法取得 deferral，保留 WebView2 默认行为")
            return 0
        if com._call(com._H_REF, args, 1) is None:
            _complete(deferral.value)
            return 0
        retained = True
        if not _put_bool(args, ARGS_PUT_SUPPRESS, True):
            logger.warning("另存为事件无法隐藏默认保存框，保留 WebView2 默认行为")
            com._release(args)
            retained = False
            _complete(deferral.value)
            return 0
        emit(args, deferral.value)
    except Exception:  # COM 回调不能把异常抛回原生层
        logger.debug("另存为事件处理失败", exc_info=True)
        if retained:
            _put_bool(args, ARGS_PUT_CANCEL, True)
            com._release(args)
        _complete(deferral.value)
    return 0


@dataclass
class _Registration:
    core: int
    sink: int
    token: int


class SaveAsManager:
    def __init__(self, root, host, safe_filename, initial_directory) -> None:
        self.root = root
        self.host = host
        self.safe_filename = safe_filename
        self.initial_directory = initial_directory
        self.registrations = {}
        self._pending = {}
        self._closed = False

    def install(self, core: int, tid: int) -> None:
        if self._closed or tid in self.registrations:
            return
        core25 = com._query(core, IID_CORE_25)
        if not core25:
            logger.info("浏览器标签 %d 不支持原生另存为事件，保留默认行为", tid)
            return

        def emit(args, deferral):
            self.host.post("download", ("saveas", tid, args, deferral))

        sink = com._sink(_h_save_as, emit)
        token = _add_event(core25, sink)
        if token >= 0:
            self.registrations[tid] = _Registration(core25, sink, token)
            logger.info("浏览器标签 %d 原生另存为事件已挂上", tid)
            return
        com._release(core25)
        logger.warning("浏览器标签 %d 原生另存为事件注册失败，保留默认行为", tid)

    def detach(self, tid: int) -> None:
        self._pending.pop(tid, None)
        reg = self.registrations.pop(tid, None)
        if reg:
            _remove_event(reg.core, reg.token)
            com._release(reg.core)

    def shutdown(self) -> None:
        self._closed = True
        self._pending.clear()
        for tid in list(self.registrations):
            self.detach(tid)

    def remember_path(self, tid: int, path: str) -> None:
        self._pending[tid] = (path, time.monotonic())

    def take_path(self, tid: int, default_path: str) -> str:
        pending = self._pending.get(tid)
        if not pending:
            return ""
        path, created = pending
        if time.monotonic() - created > FOLLOWUP_SECONDS:
            self._pending.pop(tid, None)
            return ""
        if os.path.normcase(os.path.abspath(path)) != os.path.normcase(os.path.abspath(default_path)):
            return ""
        self._pending.pop(tid, None)
        return path

    def handle(self, value) -> None:
        if value and value[0] == "saveas":
            self._choose(value[1], value[2], value[3])

    def _choose(self, tid: int, args: int, deferral: int) -> None:
        try:
            if self._closed or tid not in self.registrations:
                _put_bool(args, ARGS_PUT_CANCEL, True)
                return
            default_path = com._read_text(args, ARGS_GET_PATH)
            mime = com._read_text(args, ARGS_GET_MIME)
            path = self._select_path(default_path, mime)
            if not path:
                _put_bool(args, ARGS_PUT_CANCEL, True)
                return
            if self._apply_path(args, path):
                self.remember_path(tid, path)
            else:
                _put_bool(args, ARGS_PUT_CANCEL, True)
        except Exception:
            logger.debug("另存为路径选择失败", exc_info=True)
            _put_bool(args, ARGS_PUT_CANCEL, True)
        finally:
            com._release(args)
            _complete(deferral)

    def _select_path(self, default_path: str, mime: str) -> str:
        name = self.safe_filename(default_path) if default_path else (
            "image" + (mimetypes.guess_extension(mime, strict=False) or ""))
        try:
            selected = filedialog.asksaveasfilename(
                parent=self.root, title="保存图片", initialdir=self.initial_directory(default_path),
                initialfile=name, confirmoverwrite=True)
        except (tk.TclError, OSError):
            selected = ""
        if not selected:
            return ""
        path = os.path.abspath(os.path.expanduser(selected))
        return path if os.path.isdir(os.path.dirname(path)) else ""

    def _apply_path(self, args: int, path: str) -> bool:
        return (_put_path(args, path)
                and _put_bool(args, ARGS_PUT_ALLOW_REPLACE, True)
                and _put_bool(args, ARGS_PUT_SUPPRESS, True))
