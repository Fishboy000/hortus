"""主线程心跳看门狗：卡死时留一份全线程栈，只记不退。

`NativeHost.pump` 每 60ms 在主线程跑一轮，顺手更新心跳。主线程一旦卡在同步
COM 调用（`eval` / `navigate` / `destroy_web`）里，Tk 的 `after` 不再到期，
看门狗就是唯一还能动的观察者。**不做 `os._exit`**：那会跳过 lifecycle 清理，
可能留下写一半的正文；这里只往 `logs/hang.log` 追加栈，交给下一次排查。

2026-12-11 的 `AppHangXProcB1` 只有 WER 的进程级结论（pythonw 等 msedgewebview2），
没有 Python 栈，卡在哪一行只能靠猜；这份口供就是为下一次准备的。
"""

from __future__ import annotations

import faulthandler
import logging
import threading
import time
from datetime import datetime
from pathlib import Path

from app.config import CONFIG

logger = logging.getLogger(__name__)

WATCH_MS = 12000          # 超过这么久没泵消息就算卡住（正常 pump 间隔 60ms）
DUMP_GAP_MS = 30000       # 同一轮卡死最多 30s 一份，别刷屏


class HangWatch:
    """心跳看门狗。`beat` / `is_closing` 都是无参回调，跨线程只读。"""

    def __init__(self, beat, stop: threading.Event, is_closing) -> None:
        self._beat = beat
        self._stop = stop
        self._is_closing = is_closing
        self._dumped_at = 0.0
        self._file = None

    def start(self) -> None:
        threading.Thread(target=self._run, name="garden-hang-watch", daemon=True).start()

    def _run(self) -> None:
        while not self._stop.wait(2.0):
            if self._is_closing():
                return
            idle = time.monotonic() - self._beat()
            if idle * 1000 < WATCH_MS:
                continue
            if time.monotonic() - self._dumped_at < DUMP_GAP_MS / 1000.0:
                continue
            self._dumped_at = time.monotonic()
            self._dump(idle)

    def _dump(self, idle: float) -> None:
        try:
            if self._file is None:
                path = Path(CONFIG["log_dir"]) / "hang.log"
                path.parent.mkdir(parents=True, exist_ok=True)
                self._file = open(path, "a", encoding="utf-8")  # noqa: SIM115
            self._file.write(f"\n===== 主线程 {idle:.1f}s 没有泵消息 "
                             f"{datetime.now():%Y-%m-%d %H:%M:%S} =====\n")
            self._file.flush()
            faulthandler.dump_traceback(file=self._file, all_threads=True)
            self._file.flush()
        except Exception:                                  # noqa: BLE001 - 取证失败不拦主流程
            logger.debug("主线程卡死快照写入失败", exc_info=True)
