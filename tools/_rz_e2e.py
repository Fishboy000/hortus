"""一次性端到端验证：真实 pywebview 窗口里跑 titlebar 的缩放链路。

用装了 pywebview 的解释器跑（会短暂弹窗，几秒后自动关）：
    "C:/path/to/venv/Scripts/python.exe" tools/_rz_e2e.py

验证三件事：
1. 窗口初始矩形完整落在工作区内（右/底边不越界，边缘热区才点得到）；
2. 注入合成鼠标事件拖「右边框 e」→ 窗口变宽；
3. 注入合成鼠标事件拖「顶边 n」→ 窗口变高、y 上移。
"""

import ctypes
import ctypes.wintypes as wt
import json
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
from app.platform.window import (                   # noqa: E402
    _resolve_sizes, create_window, enable_dpi_awareness, run_loop, workarea_logical,
)

import webview                                      # noqa: E402

TITLE = CONFIG["window"].get("title", "数字花园")


def rect_of(hwnd):
    r = wt.RECT()
    ctypes.windll.user32.GetWindowRect(hwnd, ctypes.byref(r))
    return {"x": r.left, "y": r.top, "w": r.right - r.left, "h": r.bottom - r.top}


def ev(win, code):
    return win.evaluate_js(code)


def drag(win, d, dx, dy):
    """在 #rz[data-d=d] 热区上按一下，再移动鼠标。

    注意：WebView2 里 `new MouseEvent({screenX})` 不生效（screenX 会落回真实光标），
    所以这里用 defineProperty 强行伪造 screenX/screenY。
    """
    js = """(function(){
      function mk(type, sx, sy) {
        const ev = new MouseEvent(type, {bubbles: true, cancelable: true, button: 0});
        Object.defineProperty(ev, 'screenX', {get: function(){ return sx; }});
        Object.defineProperty(ev, 'screenY', {get: function(){ return sy; }});
        return ev;
      }
      window.__mk = mk;
      const h = document.querySelector('#rz .rz-h[data-d="%s"]');
      if (!h) return null;
      const r = h.getBoundingClientRect();
      const sx = Math.round(r.left + r.width / 2);
      const sy = Math.round(r.top + r.height / 2);
      h.dispatchEvent(mk('mousedown', sx, sy));
      return [sx, sy, r.width, r.height];
    })()""" % d
    base = ev(win, js)
    if not base:
        return {"error": "热区不存在 " + d}

    def move(x, y):
        ev(win, "window.dispatchEvent(window.__mk('mousemove', %d, %d));" % (x, y))

    sx, sy = base[0], base[1]
    samples = []
    for i in (1, 2, 3):
        move(sx + dx * i / 3, sy + dy * i / 3)
        time.sleep(0.12)
        samples.append(ev(win, "[window.__mk('x',111,222).screenX, "
                               "window.__mk('x',111,222).screenY]"))
    time.sleep(0.35)
    ev(win, "window.dispatchEvent(window.__mk('mouseup', 0, 0));")
    time.sleep(0.2)
    return {"hotspot": [sx, sy, base[2], base[3]], "forge_check": samples}


def probe(win, ctrl, out):
    try:
        for _ in range(30):
            if ev(win, "document.body.classList.contains('frameless')"):
                break
            time.sleep(0.3)
        out["frameless"] = bool(ev(win, "document.body.classList.contains('frameless')"))
        out["inner"] = ev(win, "[window.innerWidth, window.innerHeight, window.devicePixelRatio]")
        out["hotspots"] = ev(win, """(function(){
          const r = {};
          document.querySelectorAll('#rz .rz-h').forEach(function(h){
            const b = h.getBoundingClientRect();
            r[h.getAttribute('data-d')] = [Math.round(b.left), Math.round(b.top),
                                           Math.round(b.width), Math.round(b.height)];
          });
          return r;
        })()""")
        out["rect_api"] = ctrl.rect()

        # --- 右边框 e ---
        before = ctrl.rect()
        out["e_drag"] = drag(win, "e", 160, 0)
        time.sleep(0.4)
        after_e = ctrl.rect()
        out["e_delta_w"] = after_e["w"] - before["w"]
        out["rect_after_e"] = after_e

        # --- 顶边 n ---
        before2 = ctrl.rect()
        out["n_drag"] = drag(win, "n", 0, -140)
        time.sleep(0.4)
        after_n = ctrl.rect()
        out["n_delta_h"] = after_n["h"] - before2["h"]
        out["n_delta_y"] = after_n["y"] - before2["y"]
        out["rect_after_n"] = after_n
    except Exception as exc:                        # noqa: BLE001
        out["error"] = repr(exc)
    finally:
        out["done"] = True
        print("E2E=" + json.dumps(out, ensure_ascii=False, default=str))
        try:
            win.destroy()
        except Exception:
            pass


def main():
    container = build()
    server = WebServer(WEB_DIR, port=0, api=container.api)
    url = server.start()
    scale = enable_dpi_awareness()
    sizes = _resolve_sizes(CONFIG["window"], scale)
    print("SIZES_LOGICAL=" + json.dumps({"sizes": sizes, "scale": scale,
                                         "workarea": workarea_logical(scale)}))
    window = create_window(container.api, url, CONFIG["window"])
    if window is None:
        print("NO_WINDOW")
        return 1
    ctrl = WinControl(window)
    attach_window(window, ctrl)
    out = {}
    run_loop_with = lambda: webview.start(lambda: probe(window, ctrl, out), private_mode=True)
    run_loop_with()
    server.stop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
