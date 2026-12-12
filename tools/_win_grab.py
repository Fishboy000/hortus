"""一次性：起真实 pywebview 窗口 → 截图 → 关窗（用来看界面排版）。

    "C:/Hortus/.venv/Scripts/python.exe" tools/_win_grab.py logs/_ui_now.png
"""

import ctypes
import ctypes.wintypes as wt
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.api.bridge import attach_window            # noqa: E402
from app.bootstrap import build                     # noqa: E402
from app.config import CONFIG, WEB_DIR              # noqa: E402
from app.platform.http_server import WebServer      # noqa: E402
from app.platform.win_control import WinControl     # noqa: E402
from app.platform.window import create_window, run_loop  # noqa: E402

import webview                                      # noqa: E402

TITLE = CONFIG["window"].get("title", "数字花园")
OUT = sys.argv[1] if len(sys.argv) > 1 else "logs/_ui_now.png"


def grab(win, out):
    from PIL import ImageGrab
    u = ctypes.windll.user32
    time.sleep(2.5)
    hwnd = u.FindWindowW(None, TITLE)
    u.SetForegroundWindow(hwnd)
    time.sleep(0.6)
    r = wt.RECT()
    u.GetWindowRect(hwnd, ctypes.byref(r))
    img = ImageGrab.grab(bbox=(r.left, r.top, r.right, r.bottom), all_screens=True)
    img.save(out)
    print("GRAB " + out + " " + str(img.size) +
          " rect=" + str((r.left, r.top, r.right - r.left, r.bottom - r.top)))
    try:
        win.destroy()
    except Exception:
        pass


def main():
    container = build()
    server = WebServer(WEB_DIR, port=0, api=container.api)
    url = server.start()
    window = create_window(container.api, url, CONFIG["window"])
    if window is None:
        print("NO_WINDOW")
        return 1
    attach_window(window, WinControl(window))
    webview.start(lambda: grab(window, OUT), private_mode=True)
    server.stop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
