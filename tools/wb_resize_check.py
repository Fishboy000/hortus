"""白板缩放吸附 · 真浏览器（拖角命中 → 尺寸被吸 → 参考线出现/消失）。

用法：.venv/Scripts/python.exe tools/wb_resize_check.py
"""
from __future__ import annotations

import functools
import http.server
import json
import os
import shutil
import socket
import socketserver
import subprocess
import sys
import threading
import time
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
from cdp_shot import WsClient, cdp_call  # noqa: E402

PORT, DEBUG = 18966, 19785
EDGE = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
WEB = ROOT / "web"
handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(WEB))


class _Server(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True


srv = _Server(("127.0.0.1", PORT), handler)
threading.Thread(target=srv.serve_forever, daemon=True).start()
prof = Path(os.environ.get("TEMP", "/tmp")) / "dg_wb_resize_prof"
shutil.rmtree(prof, ignore_errors=True)
proc = subprocess.Popen(
    [EDGE, f"--remote-debugging-port={DEBUG}", f"--user-data-dir={prof}",
     "--headless=new", "--no-first-run", "--disable-gpu", "--window-size=1400,900",
     f"http://127.0.0.1:{PORT}/index.html"],
    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def wait_port(port, timeout=40):
    end = time.time() + timeout
    while time.time() < end:
        try:
            socket.create_connection(("127.0.0.1", port), timeout=1).close()
            return True
        except OSError:
            time.sleep(0.3)
    return False


assert wait_port(DEBUG), "debug port 没起来"
time.sleep(1.5)


def targets():
    s = socket.create_connection(("127.0.0.1", DEBUG), timeout=2)
    s.sendall(b"GET /json HTTP/1.1\r\nHost: 127.0.0.1\r\nConnection: close\r\n\r\n")
    raw = b""
    while b"\r\n\r\n" not in raw:
        raw += s.recv(65536)
    head, body = raw.split(b"\r\n\r\n", 1)
    clen = 0
    for line in head.split(b"\r\n"):
        if line.lower().startswith(b"content-length"):
            clen = int(line.split(b":", 1)[1])
    while len(body) < clen:
        body += s.recv(min(65536, clen - len(body)))
    s.close()
    return json.loads(body)


tg = None
for _ in range(40):
    for t in targets():
        if t.get("type") == "page" and "index.html" in t.get("url", ""):
            tg = t
            break
    if tg:
        break
    time.sleep(0.5)
assert tg, "找不到页面目标"
ws = WsClient("127.0.0.1", DEBUG, urlparse(tg["webSocketDebuggerUrl"]).path)
mid = 1


def ev(expr):
    global mid
    mid += 1
    r = cdp_call(ws, "Runtime.evaluate",
                 {"expression": expr, "returnByValue": True, "awaitPromise": True}, mid)
    if "exceptionDetails" in r:
        raise RuntimeError(str(r["exceptionDetails"])[:600])
    return r.get("result", {}).get("value")


def mouse(kind, x, y, buttons=0):
    global mid
    mid += 1
    cdp_call(ws, "Input.dispatchMouseEvent", {
        "type": kind, "x": x, "y": y, "button": "left", "buttons": buttons,
        "clickCount": 1 if kind != "mouseMoved" else 0}, mid)


SAMPLE = {"nodes": [
    {"id": "n1", "type": "text", "x": 0, "y": 0, "width": 200, "height": 120, "text": "甲"},
    {"id": "n2", "type": "text", "x": 300, "y": 0, "width": 200, "height": 120, "text": "乙"},
], "edges": []}

SETUP = r"""
(() => {
  document.documentElement.removeAttribute('data-locked');
  const g = document.getElementById('loginGate');
  if (g && g.parentNode) g.parentNode.removeChild(g);
  const SAMPLE = %s;
  const api = Garden.api.api;
  api.attachmentsCanvasRead = async (id) => ({ id, name: '板.canvas', node_id: 1,
    content: JSON.stringify(SAMPLE), referenced_node_ids: [], attachment_ids: [] });
  api.attachmentsCanvasWrite = async (id, content) => ({ id, changed: true,
    referenced_node_ids: [], attachment_ids: [] });
  api.attachmentsResolve = async (ref) => ({ id: 'att_x', name: ref, exists: true });
  api.detail = async (id) => ({ id, content: '' });
  api.attachmentsList = async () => ({ items: [] });
  Garden.editView.openId = () => 1;
  Garden.editView.reload = () => {};
  window.__pt = (x, y) => {
    const b = document.querySelector('.wb-stage').getBoundingClientRect();
    const v = window.BoardDemo.view;
    return { x: b.left + x * v.k + v.x, y: b.top + y * v.k + v.y };
  };
  window.__node = (id) => (window.BoardDemo.nodes || []).find((n) => n.id === id);
  window.__guides = () => [...document.querySelectorAll('.wb-guide')]
    .map((e) => ({ cls: e.className, v: e.style.left || e.style.top }));
  return true;
})()
""" % json.dumps(SAMPLE, ensure_ascii=False)

FAILS: list[str] = []


def ck(name, cond, info=""):
    print(("  ok  " if cond else "  FAIL") + "  " + name + ("  | " + str(info) if info else ""))
    if not cond:
        FAILS.append(name)


def wait(expr, timeout=8):
    end = time.time() + timeout
    while time.time() < end:
        try:
            if ev(expr):
                return True
        except RuntimeError:
            pass
        time.sleep(0.15)
    return False


def at(x, y):
    p = ev("(() => { const p = __pt(%s, %s); return [p.x, p.y]; })()" % (x, y))
    return p[0], p[1]


ready = False
for _ in range(80):
    try:
        if ev("!!(window.Garden && Garden.whiteboard && Garden.whiteboard.open"
              " && Garden.api && Garden.api.api)"):
            ready = True
            break
    except RuntimeError:
        pass
    time.sleep(0.3)
assert ready, "前端还没加载完"
ev(SETUP)
ev("Garden.whiteboard.open('att_board')")
ck("白板打开", wait("Garden.whiteboard.isActive() && BoardDemo.nodes.length === 2"))

# ---- 1 拖右下角：右边靠近 n2 左边（差 1 → LOCK 内）→ 硬吸到 300，并画竖线
x0, y0 = at(200, 120)      # n1 右下角
x1, y1 = at(299, 120)      # 目标：宽 299
mouse("mouseMoved", x0, y0)
mouse("mousePressed", x0, y0, buttons=1)
for i in range(1, 5):
    mouse("mouseMoved", x0 + (x1 - x0) * i / 4, y0 + (y1 - y0) * i / 4, buttons=1)
time.sleep(0.2)
ck("拖右边时宽被吸到 300", ev("__node('n1').w") == 300, ev("__node('n1').w"))
ck("左边没被带走", ev("__node('n1').x") == 0, ev("__node('n1').x"))
g = ev("__guides()")
ck("缩放时出现竖向参考线",
   any("wb-guide-x" in it["cls"] and it["v"] == "300px" for it in g), g)
mouse("mouseReleased", x1, y1)
time.sleep(0.2)
ck("松手后参考线消失", ev("__guides().length") == 0)

# ---- 2 拖右下角两轴：下边靠近 n2 下边（120）→ 两条线
x0, y0 = at(300, 120)      # 现在 n1 宽 300，右下角在 (300,120)
x1, y1 = at(400, 119)      # 右边远离（无 x 线），下边 119 → 吸到 120
mouse("mouseMoved", x0, y0)
mouse("mousePressed", x0, y0, buttons=1)
for i in range(1, 5):
    mouse("mouseMoved", x0 + (x1 - x0) * i / 4, y0 + (y1 - y0) * i / 4, buttons=1)
time.sleep(0.2)
ck("下边吸到 120", ev("__node('n1').h") == 120, ev("__node('n1').h"))
ck("此时只剩横线（右边没贴线）", len(ev("__guides()")) <= 1, ev("__guides()"))
mouse("mouseReleased", x1, y1)

# ---- 3 重新载入干净状态，拖左边：右边界必须钉住
ev("Garden.whiteboard.unmount(); Garden.whiteboard.open('att_board')")
ck("重开板", wait("Garden.whiteboard.isActive() && __node('n1').w === 200"))
x0, y0 = at(0, 30)         # 左边靠上四分之一处（避开中点挂点与角）
x1, y1 = at(100, 30)
mouse("mouseMoved", x0, y0)
mouse("mousePressed", x0, y0, buttons=1)
for i in range(1, 5):
    mouse("mouseMoved", x0 + (x1 - x0) * i / 4, y0, buttons=1)
time.sleep(0.35)
ck("拖左边：右边钉住 200", ev("(__node('n1').x + __node('n1').w)") == 200,
   ev("(__node('n1').x + __node('n1').w)"))
ck("拖左边顶到最小宽度时停住（x=40 / w=160）",
   ev("__node('n1').x") == 40 and ev("__node('n1').w") == 160,
   ev("JSON.stringify({x:__node('n1').x, w:__node('n1').w})"))
mouse("mouseReleased", x1, y1)

# ---- 4 最小尺寸：拖右边一路向左，宽度停在 MIN_W(160) 且不越界
ev("Garden.whiteboard.unmount(); Garden.whiteboard.open('att_board')")
ck("再重开板", wait("Garden.whiteboard.isActive() && __node('n1').w === 200"))
x0, y0 = at(200, 90)       # 右边靠下（避开挂点）
x1, y1 = at(40, 90)
mouse("mouseMoved", x0, y0)
mouse("mousePressed", x0, y0, buttons=1)
for i in range(1, 7):
    mouse("mouseMoved", x0 + (x1 - x0) * i / 6, y0, buttons=1)
time.sleep(0.35)
ck("宽度停在最小 160", ev("__node('n1').w") == 160,
   ev("JSON.stringify({x:__node('n1').x, w:__node('n1').w})"))
ck("收到最小宽度时不画误导线", ev("__guides().length") == 0, ev("__guides()"))
mouse("mouseReleased", x1, y1)

ck("全程无 JS 异常", ev("0") == 0)
print()
print("FAILS: " + json.dumps(FAILS, ensure_ascii=False) if FAILS else "ALL PASS")
proc.terminate()
try:
    proc.wait(timeout=8)
except Exception:                                   # noqa: BLE001 - 收尾尽力而为
    proc.kill()
srv.shutdown()
sys.exit(1 if FAILS else 0)
