"""白板改名补链 · 真浏览器端到端（真 index.html + 真事件总线 + 真存盘回写）。

只测一件事：附件改名事件到达时，**正开着**的白板能不能自己活下来——
内存卡换到新路径、缩略图重新水合、不逼出多余存盘、之后存盘写回的是新路径。

用法：.venv/Scripts/python.exe tools/wb_live_check.py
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

PORT, DEBUG = 18965, 19784
EDGE = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
WEB = ROOT / "web"
handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(WEB))


class _Server(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True


srv = _Server(("127.0.0.1", PORT), handler)
threading.Thread(target=srv.serve_forever, daemon=True).start()
prof = Path(os.environ.get("TEMP", "/tmp")) / "dg_wb_live_prof"
shutil.rmtree(prof, ignore_errors=True)
proc = subprocess.Popen(
    [EDGE, f"--remote-debugging-port={DEBUG}", f"--user-data-dir={prof}",
     "--headless=new", "--no-first-run", "--disable-gpu", "--window-size=1280,900",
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


SAMPLE = {"nodes": [
    {"id": "n1", "type": "file", "x": 0, "y": 0, "width": 200, "height": 120,
     "file": "甲/图.png"},
    {"id": "n2", "type": "file", "x": 260, "y": 0, "width": 200, "height": 120,
     "file": "甲/图.png.old"},
    {"id": "n3", "type": "text", "x": 0, "y": 200, "width": 200, "height": 90,
     "text": "甲/图.png"}, ], "edges": []}

SETUP = r"""
(() => {
  document.documentElement.removeAttribute('data-locked');
  const g = document.getElementById('loginGate');
  if (g && g.parentNode) g.parentNode.removeChild(g);
  const SAMPLE = %s;
  window.__writes = [];
  window.__err = [];
  addEventListener('error', (e) => __err.push(String(e.message)));
  addEventListener('unhandledrejection', (e) => __err.push('reject:' + String(e.reason)));
  const api = Garden.api.api;
  api.attachmentsCanvasRead = async (id) => ({ id, name: '测试白板.canvas', node_id: 2,
    content: JSON.stringify(SAMPLE), referenced_node_ids: [], attachment_ids: [] });
  api.attachmentsCanvasWrite = async (id, content) => {
    window.__writes.push({ id, content });
    const data = JSON.parse(content);
    const as = [];
    for (const n of data.nodes || []) if (n.type === 'file') as.push('att_' + n.file);
    return { id, changed: true, referenced_node_ids: [], attachment_ids: as };
  };
  // 按路径给不同 id：缩略图地址能不能跟着新路径换，就靠这个看出来
  api.attachmentsResolve = async (ref) => ({ id: 'att_' + String(ref).replace(/[^\w]/g, '_'),
    name: String(ref).split('/').pop(), exists: true });
  api.detail = async (id) => ({ id, content: '正文' });
  api.attachmentsList = async () => ({ items: [] });
  Garden.editView.openId = () => 2;
  Garden.editView.reload = () => {};
  const origNodeOf = Garden.store.nodeOf.bind(Garden.store);
  const NODES = { 2: { id: 2, name: '归属节点', children: [] } };
  Garden.store.nodeOf = (id) => NODES[id] || origNodeOf(id);
  window.__pt = (x, y) => {
    const b = document.querySelector('.wb-stage').getBoundingClientRect();
    const v = window.BoardDemo.view;
    return { x: b.left + x * v.k + v.x, y: b.top + y * v.k + v.y };
  };
  window.__node = (id) => (window.BoardDemo.nodes || []).find((n) => n.id === id);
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


ev(SETUP)

# ---- A 打开白板：三张卡都水合出缩略图
ev("Garden.whiteboard.open('att_board')")
ck("白板打开", wait("Garden.whiteboard.isActive() && BoardDemo.nodes.length === 3"))
ck("三张卡都在", ev("BoardDemo.nodes.map((n)=>n.ref).join('|')")
   == "甲/图.png|甲/图.png.old|", str(ev("BoardDemo.nodes.map((n)=>n.ref).join('|')")))
ck("图片卡有缩略图", wait("!!__node('n1').thumbUrl"), ev("__node('n1').thumbUrl"))
ck("事件总线已接线", ev("typeof Garden.bus.bus.on === 'function'"))

old_thumb = ev("__node('n1').thumbUrl")
sib_thumb = ev("__node('n2').thumbUrl")

# ---- B 改名事件（软件内）：内存卡换新、缩略图重水合、不逼出存盘
ev("Garden.bus.bus.emit('attachments:changed', {action:'rename',"
   " old_rel:'甲/图.png', rel:'甲/图2.png'})")
ck("命中卡换到新路径", wait("__node('n1').ref === '甲/图2.png'"))
ck("相似名卡不动", ev("__node('n2').ref") == "甲/图.png.old")
ck("文本卡不动（文案里也写着旧路径）", ev("__node('n3').text") == "甲/图.png")
ck("缩略图换到新 id 的地址",
   wait("__node('n1').thumbUrl && __node('n1').thumbUrl !== %s"
        % json.dumps(old_thumb)), ev("__node('n1').thumbUrl"))
ck("相似名卡缩略图不变", ev("__node('n2').thumbUrl") == sib_thumb)  # 都不是图片，空对空
ck("没有因为补链而存盘", ev("__writes.length") == 0)

# ---- C 用户真改一下再存盘：写回的是新路径（补链本身不该逼存盘，改动才存）
ev("Garden.whiteboard.actions.run('grid')")      # 等价于用户动了板（置 dirty）
ev("Garden.whiteboard.save()")
ck("存盘发生了", wait("__writes.length >= 1", 4))
ck("存盘内容里是新路径",
   '"甲/图2.png"' in ev("__writes[0].content"),
   ev("__writes[0].content")[:80])
ck("存盘内容里没有被写回的旧路径",
   '"file":"甲/图.png"' not in ev("__writes[0].content").replace(" ", ""))

# ---- D 连续第二次改名：跟上，且不残留中间态
n_writes = ev("__writes.length")
ev("Garden.bus.bus.emit('attachments:changed', {action:'rename',"
   " old_rel:'甲/图2.png', rel:'甲/图3.png'})")
ck("第二次改名也跟上", wait("__node('n1').ref === '甲/图3.png'"))
ck("没有中间态残留", ev("__writes.length") == n_writes)
ck("缩略图跟着第二次换", wait("__node('n1').thumbUrl.indexOf('_3_') >= 0"),
   ev("__node('n1').thumbUrl"))

# ---- E 对账认领（relinks 数组）：一次两条
ev("Garden.bus.bus.emit('attachments:changed', {action:'apply', relinks:["
   "{old:'甲/图3.png', rel:'甲/图4.png'},"
   "{old:'甲/图.png.old', rel:'甲/旧图.png'}]})")
ck("relinks 第一条生效", wait("__node('n1').ref === '甲/图4.png'"))
ck("relinks 第二条生效", wait("__node('n2').ref === '甲/旧图.png'"))
ck("relinks 也不逼存盘", ev("__writes.length") == n_writes)

# ---- F 白板已关：事件是旁路，不许炸
ev("Garden.whiteboard.unmount()")
ck("已关闭", not ev("Garden.whiteboard.isActive()"))
ev("Garden.bus.bus.emit('attachments:changed', {action:'rename',"
   " old_rel:'甲/图4.png', rel:'甲/图5.png'})")
time.sleep(0.3)
ck("关着板收事件不报错", ev("__err.length") == 0, ev("__err"))

print()
print("FAILS: " + json.dumps(FAILS, ensure_ascii=False) if FAILS else "ALL PASS")
proc.terminate()
try:
    proc.wait(timeout=8)
except Exception:                                   # noqa: BLE001 - 收尾尽力而为
    proc.kill()
srv.shutdown()
sys.exit(1 if FAILS else 0)
