"""WebView2 原生下载：主线程选路径，COM 回调只取 deferral 并排队。"""
from __future__ import annotations

import ctypes
import logging
import os
import time
import tkinter as tk
from dataclasses import dataclass
from tkinter import filedialog

from app.platform import webview_events as com
from app.platform.download_notice import DownloadNotice
from app.platform.webview_download_paths import initial_directory, safe_filename
from app.platform.webview_save_as import SaveAsManager

logger = logging.getLogger(__name__)

c = ctypes
IID_CORE_4 = "20d02d59-6df2-42dc-bd06-f98a694b1302"
ADD_DOWNLOAD_STARTING = 75
REMOVE_DOWNLOAD_STARTING = 76
ARGS_GET_OPERATION = 3
ARGS_PUT_CANCEL = 5
ARGS_GET_PATH = 6
ARGS_PUT_PATH = 7
ARGS_PUT_HANDLED = 9
ARGS_GET_DEFERRAL = 10
DEFERRAL_COMPLETE = 3
OP_GET_URI = 9
OP_GET_TOTAL = 12
OP_GET_BYTES = 13
OP_GET_PATH = 15
OP_GET_STATE = 16
OP_GET_REASON = 17
OP_CANCEL = 18

STATE_IN_PROGRESS = 0
STATE_INTERRUPTED = 1
STATE_COMPLETED = 2
USER_CANCELED = 26
AUTO_RESUME_REASONS = {10, 11, 18}
POLL_MS = 200
RETRY_MS = 50
RETRY_TRIES = 40

_GET_OUT = com._GET_OUT
_GET_DEFERRAL = c.WINFUNCTYPE(c.c_long, c.c_void_p, c.POINTER(c.c_void_p))
_GET_I64 = c.WINFUNCTYPE(c.c_long, c.c_void_p, c.POINTER(c.c_longlong))
_GET_I32 = c.WINFUNCTYPE(c.c_long, c.c_void_p, c.POINTER(c.c_int))
_PUT_TEXT = c.WINFUNCTYPE(c.c_long, c.c_void_p, c.c_wchar_p)
_ADD = com._ADD
_REMOVE = c.WINFUNCTYPE(c.c_long, c.c_void_p, c.c_longlong)
_NOARGS = c.WINFUNCTYPE(c.c_long, c.c_void_p)

INTERRUPT_MESSAGES = {
    1: "文件写入失败", 2: "没有保存权限", 3: "磁盘空间不足",
    4: "文件名过长", 5: "文件过大", 6: "文件被安全策略拦截",
    7: "文件暂时无法访问", 8: "文件被本地策略阻止", 9: "安全检查失败",
    12: "网络连接失败", 13: "网络连接超时", 14: "网络已断开",
    15: "服务器不可用", 16: "下载请求无效", 17: "服务器处理失败",
    19: "服务器拒绝访问", 20: "服务器证书异常", 21: "服务器禁止下载",
    22: "服务器返回异常", 23: "下载内容不完整", 24: "下载地址发生异常跳转",
    27: "浏览器已关闭", 28: "下载进程已退出",
}


def format_size(value: int) -> str:
    size = max(0, int(value))
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if size < 1024 or unit == "TB":
            return f"{size:.0f} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024
    return f"{size:.1f} TB"


def _get_out(obj: int, slot: int) -> int:
    out = c.c_void_p()
    return out.value if com._call(_GET_OUT, obj, slot, c.byref(out)) == 0 else 0


def _get_number(obj: int, slot: int, proto, ctype) -> int:
    out = ctype()
    return out.value if com._call(proto, obj, slot, c.byref(out)) == 0 else 0


def _put_bool(obj: int, slot: int, value: bool) -> bool:
    return com._call(com._PUT_BOOL, obj, slot, int(value)) == 0


def _put_path(obj: int, path: str) -> bool:
    return com._call(_PUT_TEXT, obj, ARGS_PUT_PATH, path) == 0


def _add_event(obj: int, slot: int, sink: int) -> int:
    token = c.c_longlong()
    return token.value if com._call(_ADD, obj, slot, sink, c.byref(token)) == 0 else -1


def _remove_event(obj: int, slot: int, token: int) -> None:
    if token >= 0:
        com._call(_REMOVE, obj, slot, token)


def _complete(deferral: int) -> None:
    if deferral:
        com._call(_NOARGS, deferral, DEFERRAL_COMPLETE)
        com._release(deferral)


def _h_start(this, sender, args):
    emit = com._payload(this)
    if not emit or not args:
        return 0
    deferral = c.c_void_p()
    retained = False
    try:
        call = _GET_DEFERRAL(com._vtbl(args)[ARGS_GET_DEFERRAL])
        if call(args, c.byref(deferral)) != 0 or not deferral.value:
            logger.warning("下载事件无法取得 deferral，保留 WebView2 默认行为")
            return 0
        if com._call(com._H_REF, args, 1) is None:
            _complete(deferral.value)
            return 0
        retained = True
        if not _put_bool(args, ARGS_PUT_HANDLED, True):
            logger.warning("下载事件无法隐藏默认保存框，保留 WebView2 默认行为")
            com._release(args)
            retained = False
            _complete(deferral.value)
            return 0
        emit(args, deferral.value)
    except Exception:  # COM 回调不能把异常抛回原生层
        logger.debug("下载开始事件处理失败", exc_info=True)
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


@dataclass
class _Active:
    key: int
    tid: int
    operation: int
    path: str
    name: str


class DownloadManager:
    def __init__(self, root, host) -> None:
        self.root = root
        self.host = host
        self.notices = DownloadNotice(root)
        self.save_as = SaveAsManager(root, host, safe_filename, initial_directory)
        self.registrations = {}
        self.active = {}
        self._operations = set()
        self._installing = set()
        self._detached = set()
        self._seq = 0
        self._last_progress = {}
        self._closed = False
        self._poll_job = None

    def install(self, tab) -> None:
        self._install_attempt(tab.web, tab.id, 0)

    def _install_attempt(self, web, tid: int, tries: int) -> None:
        if self._closed or tid in self._detached:
            self._installing.discard(tid)
            return
        if tid in self.registrations or tid in self._installing:
            return
        self._installing.add(tid)
        core4 = self._query_core4(web)
        if core4:
            self._attach(core4, tid)
            return
        self._retry_or_stop(web, tid, tries)

    def _query_core4(self, web) -> int:
        core = com._core_handle(web)
        core4 = com._query(core, IID_CORE_4) if core else 0
        com._release(core)
        return core4

    def _attach(self, core4: int, tid: int) -> None:
        def emit(args, deferral):
            self.host.post("download", ("start", tid, args, deferral))
        sink = com._sink(_h_start, emit)
        token = _add_event(core4, ADD_DOWNLOAD_STARTING, sink)
        if token < 0:
            com._release(core4)
            self._installing.discard(tid)
            logger.warning("浏览器标签 %d 原生下载事件注册失败，保留 WebView2 默认行为", tid)
            return
        self.registrations[tid] = _Registration(core4, sink, token)
        self._installing.discard(tid)
        self.save_as.install(core4, tid)
        logger.info("浏览器标签 %d 原生下载事件已挂上", tid)

    def _retry_or_stop(self, web, tid: int, tries: int) -> None:
        alive = com.is_alive(web)
        if not alive or tries >= RETRY_TRIES:
            self._installing.discard(tid)
            if alive:
                logger.warning("当前 WebView2 不支持原生下载事件，保留默认下载行为")
            return
        try:
            self.root.after(RETRY_MS, lambda: self._install_attempt(web, tid, tries + 1))
        except tk.TclError:
            self._installing.discard(tid)

    def detach(self, tid: int) -> None:
        self._detached.add(tid)
        self._installing.discard(tid)
        reg = self.registrations.pop(tid, None)
        if reg:
            _remove_event(reg.core, REMOVE_DOWNLOAD_STARTING, reg.token)
            com._release(reg.core)
        self.save_as.detach(tid)

    def shutdown(self) -> None:
        self._closed = True
        if self._poll_job is not None:
            try:
                self.root.after_cancel(self._poll_job)
            except tk.TclError:
                pass
            self._poll_job = None
        for tid in list(self.registrations):
            self.detach(tid)
        self.save_as.shutdown()
        for key in list(self.active):
            self._release_active(key)
        self.notices.shutdown()

    def handle(self, value) -> None:
        if value and value[0] == "start":
            self._start(value[1], value[2], value[3])
        elif value and value[0] == "saveas":
            self.save_as.handle(value)

    def _start(self, tid: int, args: int, deferral: int) -> None:
        operation = 0
        tracked = False
        try:
            if self._closed or tid not in self.registrations:
                return
            operation = _get_out(args, ARGS_GET_OPERATION)
            if not operation:
                return
            if operation in self._operations:
                _put_bool(args, ARGS_PUT_HANDLED, True)
                return
            self._operations.add(operation)
            try:
                tracked = self._choose_and_track(tid, args, operation)
            finally:
                if not tracked:
                    self._operations.discard(operation)
        finally:
            if operation:
                com._release(operation)
            com._release(args)
            _complete(deferral)

    def _choose_and_track(self, tid: int, args: int, operation: int) -> bool:
        default_path = com._read_text(args, ARGS_GET_PATH) or com._read_text(operation, OP_GET_PATH)
        uri = com._read_text(operation, OP_GET_URI)
        name = safe_filename(default_path or uri)
        selected = self.save_as.take_path(tid, default_path)
        if not selected:
            try:
                selected = filedialog.asksaveasfilename(
                    parent=self.root, title="保存下载", initialdir=initial_directory(default_path),
                    initialfile=name, confirmoverwrite=True)
            except (tk.TclError, OSError):
                selected = ""
        if not selected:
            _put_bool(args, ARGS_PUT_HANDLED, True)
            _put_bool(args, ARGS_PUT_CANCEL, True)
            return False
        path = os.path.abspath(os.path.expanduser(selected))
        if not os.path.isdir(os.path.dirname(path)):
            _put_bool(args, ARGS_PUT_HANDLED, True)
            _put_bool(args, ARGS_PUT_CANCEL, True)
            self.notices.show(-1, safe_filename(path), "保存目录不存在，下载已取消")
            self.notices.expire(-1, 4500)
            return False
        self._seq += 1
        key = self._seq
        com._call(com._H_REF, operation, 1)
        active = _Active(key, tid, operation, path, safe_filename(path))
        self.active[key] = active
        self._schedule_poll()
        path_ok = _put_path(args, path)
        handled_ok = _put_bool(args, ARGS_PUT_HANDLED, True)
        if not (path_ok and handled_ok):
            self._release_active(key, release_operation=False)
            _put_bool(args, ARGS_PUT_HANDLED, True)
            _put_bool(args, ARGS_PUT_CANCEL, True)
            self.notices.show(-1, active.name, "保存路径设置失败，下载已取消")
            self.notices.expire(-1, 5000)
            return False
        self.notices.show(key, active.name, "正在准备下载…",
                          ("取消", lambda: self.cancel(key)))
        return True

    def cancel(self, key: int) -> None:
        active = self.active.get(key)
        if not active or self._closed:
            return
        com._call(_NOARGS, active.operation, OP_CANCEL)
        self.notices.show(key, active.name, "正在取消…")

    def _progress(self, key: int) -> None:
        active = self.active.get(key)
        if not active:
            return
        total = _get_number(active.operation, OP_GET_TOTAL, _GET_I64, c.c_longlong)
        received = _get_number(active.operation, OP_GET_BYTES, _GET_I64, c.c_longlong)
        percent = min(100, int(received * 100 / total)) if total > 0 else 0
        now = time.monotonic()
        if now - self._last_progress.get(key, 0) < 0.12 and percent < 100:
            return
        self._last_progress[key] = now
        detail = (f"{percent}% · {format_size(received)} / {format_size(total)}" if total > 0
                  else f"{format_size(received)} · 总大小未知")
        self.notices.show(key, active.name, detail, ("取消", lambda: self.cancel(key)))

    def _state(self, key: int) -> None:
        active = self.active.get(key)
        if not active:
            return
        state = _get_number(active.operation, OP_GET_STATE, _GET_I32, c.c_int)
        reason = _get_number(active.operation, OP_GET_REASON, _GET_I32, c.c_int)
        if state == STATE_IN_PROGRESS:
            return
        if state == STATE_INTERRUPTED:
            if reason in AUTO_RESUME_REASONS:
                self.notices.show(key, active.name, "连接中断，等待自动续传…",
                                  ("取消", lambda: self.cancel(key)))
            else:
                detail = "已取消下载" if reason == USER_CANCELED else (
                    "下载失败：" + INTERRUPT_MESSAGES.get(reason, "未知原因"))
                self._release_active(key)
                self.notices.show(key, active.name, detail)
                self.notices.expire(key, 4500)
            return
        if state == STATE_COMPLETED:
            path = com._read_text(active.operation, OP_GET_PATH) or active.path
            name = safe_filename(path)
            self._release_active(key)
            self.notices.show(key, name, "下载完成",
                              ("打开文件", lambda: self._open_file(path)))
            self.notices.expire(key, 7000)

    def _open_file(self, path: str) -> None:
        try:
            os.startfile(path)
        except OSError:
            self.notices.show(-1, safe_filename(path), "文件打不开，请检查是否仍存在")
            self.notices.expire(-1, 4500)

    def _release_active(self, key: int, release_operation: bool = True) -> None:
        active = self.active.pop(key, None)
        self._last_progress.pop(key, None)
        if active:
            self._operations.discard(active.operation)
            if release_operation:
                com._release(active.operation)

    def _schedule_poll(self) -> None:
        if self._poll_job is None and self.active and not self._closed:
            try:
                self._poll_job = self.root.after(POLL_MS, self._poll)
            except tk.TclError:
                pass

    def _poll(self) -> None:
        self._poll_job = None
        if self._closed:
            return
        for key in list(self.active):
            self._progress(key)
            self._state(key)
        self._schedule_poll()
