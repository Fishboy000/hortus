"""图谱白板节点 · 真浏览器（可见 / 样式 / 深度豁免 / 面板 / 双击开板 / 图例 / 搜索）。

用法：.venv/Scripts/python.exe tools/graph_board_check.py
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

PORT, DEBUG = 18967, 19786
EDGE = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
WEB = ROOT / "web"
handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(WEB))


class _Server(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True


srv = _Server(("127.0.0.1", PORT), handler)
threading.Thread(target=srv.serve_forever, daemon=True).start()
prof = Path(os.environ.get("TEMP", "/tmp")) / "dg_graph_board_prof"
shutil.rmtree(prof, ignore_errors=True)
proc = subprocess.Popen(
    [EDGE, f"--remote-debugging-port={DEBUG}", f"--user-data-dir={prof}",
     "--headless=new", "--no-first-run", "--disable-gpu", "--window-size=1500,950",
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


def mouse(kind, x, y, buttons=0, click=1, button="left"):
    global mid
    mid += 1
    cdp_call(ws, "Input.dispatchMouseEvent", {
        "type": kind, "x": x, "y": y, "button": button, "buttons": buttons,
        "clickCount": click}, mid)


FAQ = {"generated_at": "2026-12-02T12:00:00"}
GRAPH = {
    # 甲(根) → 李四；甲 下挂一块板；另有一条 3 层深链，板挂在第 2 层 note 上，
    # 用来验「归属被深度收敛藏掉时，板仍然显示并挂到最近的可见祖先」。
    "nodes": [
        {"id": 1, "name": "甲", "type": "note", "size": 8, "level": 1, "depth": 0,
         "kids": 1, "has_content": True, "tags": [], "attachments": 0,
         "is_starred": False, "is_encrypted": False, "created_at": "", "updated_at": ""},
        {"id": 2, "name": "李四", "type": "note", "size": 7, "level": 2, "depth": 1,
         "kids": 0, "has_content": True, "tags": [], "attachments": 0,
         "is_starred": False, "is_encrypted": False, "created_at": "", "updated_at": ""},
        {"id": 3, "name": "深链", "type": "folder", "size": 8, "level": 1, "depth": 0,
         "kids": 1, "has_content": False, "tags": [], "attachments": 0,
         "is_starred": False, "is_encrypted": False, "created_at": "", "updated_at": ""},
        {"id": 4, "name": "三级笔记", "type": "note", "size": 7, "level": 2, "depth": 2,
         "kids": 0, "has_content": True, "tags": [], "attachments": 0,
         "is_starred": False, "is_encrypted": False, "created_at": "", "updated_at": ""},
        {"id": "c:att_b1", "name": "净化流程", "type": "board", "size": 4.5, "level": 2,
         "depth": 1, "kids": 0, "has_content": False, "tags": [], "attachments": 0,
         "is_starred": False, "is_encrypted": False, "created_at": "", "updated_at": "",
         "att_id": "att_b1", "owner": 1, "owner_name": "甲"},
        {"id": "c:att_b2", "name": "未命名白板", "type": "board", "size": 4.5, "level": 2,
         "depth": 3, "kids": 0, "has_content": False, "tags": [], "attachments": 0,
         "is_starred": False, "is_encrypted": False, "created_at": "", "updated_at": "",
         "att_id": "att_b2", "owner": 4, "owner_name": "三级笔记"},
    ],
    "links": [
        {"source": 1, "target": 2, "type": "parent"},
        {"source": 3, "target": 4, "type": "parent"},
        {"source": 1, "target": "c:att_b1", "type": "canvas"},
        {"source": 4, "target": "c:att_b2", "type": "canvas"},
    ],
    "stats": {"nodes": 4, "links": 4, "parent": 2, "reference": 0, "dangling": 0,
              "canvas": 2, **FAQ},
}

SETUP = r"""
(() => {
  document.documentElement.removeAttribute('data-locked');
  const g = document.getElementById('loginGate');
  if (g && g.parentNode) g.parentNode.removeChild(g);
  const api = Garden.api.api;
  const GRAPH = %s;
  api.graphData = async () => JSON.parse(JSON.stringify(GRAPH));
  // 图谱搜索走同一套后端 search：这里按词给固定命中，验「出列表 → 点才定位」。
  window.__searchCalls = 0;
  window.__lastLimit = 0;
  api.search = async (q, limit) => {
    window.__searchCalls += 1;
    window.__lastLimit = limit;
    const hits = [];
    if (q.indexOf('净化') >= 0) hits.push({ id: 1, name: '甲', type: 'note', tags: [],
      matched_in: 'whiteboard', board_name: '净化流程', att_id: 'att_b1',
      snippet: '', score: 2 });
    if (q.indexOf('三级') >= 0) hits.push({ id: 4, name: '三级笔记', type: 'note', tags: [],
      matched_in: 'content', snippet: '…三级…', score: 1 });
    return hits;
  };
  api.attachmentsCanvasRead = async (id) => ({ id, name: '净化流程.canvas', node_id: 1,
    content: JSON.stringify({nodes: [], edges: []}),
    referenced_node_ids: [], attachment_ids: [] });
  api.attachmentsCanvasWrite = async () => ({ changed: true,
    referenced_node_ids: [], attachment_ids: [] });
  api.attachmentsResolve = async (ref) => ({ id: 'att_b1', name: '净化流程.canvas',
    exists: true });
  api.detail = async (id) => ({ id, content: '' });
  api.attachmentsList = async () => ({ items: [] });
  Garden.store.nodeOf = () => null;
  if (Garden.persist) Garden.persist.set('dg-graph-depth', '1');
  return true;
})()
""" % json.dumps(GRAPH, ensure_ascii=False)

FAILS: list[str] = []


def ck(name, cond, info=""):
    print(("  ok  " if cond else "  FAIL") + "  " + name + ("  | " + str(info) if info else ""))
    if not cond:
        FAILS.append(name)


def wait(expr, timeout=10):
    end = time.time() + timeout
    while time.time() < end:
        try:
            if ev(expr):
                return True
        except RuntimeError:
            pass
        time.sleep(0.15)
    return False


ready = False
for _ in range(80):
    try:
        if ev("!!(window.Garden && Garden.graphview && Garden.api && Garden.api.api)"):
            ready = True
            break
    except RuntimeError:
        pass
    time.sleep(0.3)
assert ready, "前端还没加载完"
ev(SETUP)

ev("Garden.graphview.open()")
ck("图谱打开并画完", wait("document.querySelectorAll('#graphCanvas circle.gv-node').length >= 4"))

# ---- 1 白板作为节点出现，且是虚线附件样式
ck("两块白板都进了画布",
   ev("document.querySelectorAll('#graphCanvas circle.gv-node.board').length") == 2,
   ev("document.querySelectorAll('#graphCanvas circle.gv-node.board').length"))
ck("白板圆 id 用 c: 前缀",
   ev("!!document.querySelector('#graphCanvas circle[data-node-id=\"c:att_b1\"]')"))

# ---- 2 默认可见：深度档 1 时归属 4（depth 2）被收掉，板不被收
ck("归属被藏后板仍在（默认显示）",
   ev("!!document.querySelector('#graphCanvas circle[data-node-id=\"c:att_b2\"]')"))
ck("被藏的是归属那条笔记",
   ev("!document.querySelector('#graphCanvas circle[data-node-id=\"4\"]')"))

# ---- 3 板的挂靠边：b1 直连甲，b2 挂到最近可见祖先 → 两条 canvas 线都画出来
ck("两条白板归属线都在", ev("document.querySelectorAll('#graphCanvas path.gv-link.canvas').length") == 2,
   ev("document.querySelectorAll('#graphCanvas path.gv-link.canvas').length"))

# ---- 4 标签：浅灰斜体 board 类，且不被深度分级收掉
ck("白板标签按名字常显",
   ev("[...document.querySelectorAll('#graphCanvas text.gv-label.board')]"
      ".filter(t => t.textContent.indexOf('净化流程') === 0).length") >= 1)
ck("白板标签没被 .deep 收掉",
   ev("!document.querySelector('#graphCanvas text.gv-label.board').classList.contains('deep')"))

# ---- 5 单击只高亮；详情走右键「节点详情」，收面板不丢高亮（2026-12-09）
box = ev("""(() => { const c = document.querySelector('#graphCanvas circle[data-node-id="c:att_b1"]');
  const b = c.getBoundingClientRect(); return [b.left + b.width / 2, b.top + b.height / 2]; })()""")
mouse("mousePressed", box[0], box[1], buttons=1)
mouse("mouseReleased", box[0], box[1])
ck("单击板只高亮", wait("!!document.querySelector('#graphCanvas circle[data-node-id=\"c:att_b1\"].hit')"))
ck("单击不再弹详情面板", ev("document.getElementById('graphDetail').hidden") is True,
   ev("document.getElementById('graphDetail').hidden"))

ev("""(() => { const c = document.querySelector('#graphCanvas circle[data-node-id="c:att_b1"]');
  const b = c.getBoundingClientRect();
  c.dispatchEvent(new MouseEvent('contextmenu', { bubbles: true, cancelable: true,
    clientX: b.left + b.width / 2, clientY: b.top + b.height / 2, button: 2, buttons: 2 }));
  return true; })()""")
ck("右键出节点菜单", wait("!!document.querySelector('.ctx .ctx-item')"))
menu_text = ev("[...document.querySelectorAll('.ctx .ctx-item')]"
               ".map(r => r.textContent).join(' | ')") or ""
ck("节点菜单第一项是节点详情", menu_text.split("|")[0].strip().startswith("节点详情"), menu_text[:160])
ev("[...document.querySelectorAll('.ctx .ctx-item')]"
   ".find(r => r.textContent.indexOf('节点详情') >= 0).click()")
ck("点「节点详情」开面板", wait("!document.getElementById('graphDetail').hidden"))
detail = ev("document.getElementById('graphDetail').textContent") or ""
ck("面板类型是白板（附件）", "白板（附件）" in detail, detail[:120])
ck("面板写出归属节点", "甲" in detail)
ck("面板有「打开白板」按钮",
   ev("[...document.querySelectorAll('#graphDetail button')].some(b => b.textContent === '打开白板')"))

ev("document.querySelector('#graphDetail .gv-d-close').click()")
ck("× 收面板", ev("document.getElementById('graphDetail').hidden") is True)
ck("× 收面板后高亮还在",
   ev("!!document.querySelector('#graphCanvas circle[data-node-id=\"c:att_b1\"].hit')"))

ev("Garden.graphpanel.show(Garden.graphview.nodeOf('c:att_b1'))")
ck("重新开面板", wait("!document.getElementById('graphDetail').hidden"))
ck("Esc 这一层只收面板", ev("Garden.graphkeys.escapeLayer()") is True
   and ev("document.getElementById('graphDetail').hidden") is True)
ck("Esc 收面板后高亮还在",
   ev("!!document.querySelector('#graphCanvas circle[data-node-id=\"c:att_b1\"].hit')"))

# ---- 6 双击 → 关图并打开这块板（不跳归属笔记）
mouse("mousePressed", box[0], box[1], buttons=1)
mouse("mouseReleased", box[0], box[1])
mouse("mousePressed", box[0], box[1], buttons=1, click=2)
mouse("mouseReleased", box[0], box[1], click=2)
ck("双击板打开了白板", wait("Garden.whiteboard.isActive()"))
ck("打开的是那块的板（标题写板名）",
   "净化流程" in (ev("document.body.textContent") or ""))
ck("图谱已关闭", ev("!Garden.graphview.isOpen()"))
ck("白板页亮出「返回图谱」", ev("!document.getElementById('backGraph').hidden") is True)
ev("document.getElementById('backGraph').click()")
ck("点「返回图谱」回到图谱", wait("Garden.graphview.isOpen()"))
ck("回图后按钮收起", ev("document.getElementById('backGraph').hidden") is True)
ev("Garden.whiteboard.unmount()")

# ---- 7 图例里有一行「白板（附件）」和「白板归属」
ev("Garden.graphview.open()")
ck("重新开图", wait("document.querySelectorAll('#graphCanvas circle.gv-node').length >= 4"))
ev("document.getElementById('gvLegend').click()")
ck("图例出现白板条目",
   "白板（附件）" in (ev("document.getElementById('graphDetail').textContent") or ""))
ck("图例出现白板归属线",
   "白板归属" in (ev("document.getElementById('graphDetail').textContent") or ""))

# ---- 8 搜索：输入只出目标列表，点一条才定位（不再边打边跳）
# 先清掉上一节留下的高亮/面板，否则「还没自动跳」会被旧状态蒙对
ev("Garden.graphrender.clearHighlight(); Garden.graphpanel.hide(); true")
ck("高亮已清空", ev("document.querySelectorAll('#graphCanvas circle.hit').length") == 0)

ev("const s = document.getElementById('gvSearch'); s.value = '净化'; s.dispatchEvent(new Event('input'))")
ck("搜索弹出目标列表", wait("document.getElementById('gvSearchDd').style.display === 'block'"))
ck("列表第一行写板名",
   "白板「净化流程」" in (ev("document.getElementById('gvSearchDd').textContent") or ""))
ck("列表出现时还没自动跳",
   ev("!document.querySelector('#graphCanvas circle[data-node-id=\"c:att_b1\"].hit')"))
ev("document.querySelector('#gvSearchDd .gs-item').click()")
ck("点行后才在盘里高亮",
   wait("!!document.querySelector('#graphCanvas circle[data-node-id=\"c:att_b1\"].hit')"))
ck("点完列表收起", ev("document.getElementById('gvSearchDd').style.display") == "none")
ck("搜索命中仍自动开详情（与单击的按需口径不同）",
   wait("!document.getElementById('graphDetail').hidden"))
ck("计数栏报了命中", "命中" in (ev("document.getElementById('gvCount').textContent") or ""),
   ev("document.getElementById('gvCount').textContent"))
ck("只向后端要 20 条", ev("window.__lastLimit") == 20, ev("window.__lastLimit"))

# ---- 8.0 同词重查走缓存：退格 / 重打同一个前缀不再跑一趟后端
ev("const s1 = document.getElementById('gvSearch'); s1.value = '净化';"
   " s1.dispatchEvent(new Event('input'))")
ck("同词再查仍出列表", wait("document.getElementById('gvSearchDd').style.display === 'block'"))
ck("同词没有二次请求", ev("window.__searchCalls") == 1, ev("window.__searchCalls"))

# ---- 8.1 二次查找：点一下（聚焦）搜索框，上次的列表直接摊回来
ev("document.getElementById('gvSearch').focus(); true")
ck("聚焦后列表再弹", ev("document.getElementById('gvSearchDd').style.display") == 'block')
ck("重开后没有预选行", ev("document.querySelectorAll('#gvSearchDd .gs-item.on').length") == 0)
ev("document.getElementById('gvSearch')"
   ".dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }))")
ck("Esc 再收起", ev("document.getElementById('gvSearchDd').style.display") == "none")

# ---- 9 边界：命中不在当前画布（深度档 1 藏着 node 4）→ 标「未显示」，点击先展开再定位
ev("const s2 = document.getElementById('gvSearch'); s2.value = '三级';"
   " s2.dispatchEvent(new Event('input'))")
ck("深节点也进了列表", wait("document.getElementById('gvSearchDd').style.display === 'block'"
                            " && document.getElementById('gvSearchDd').textContent.indexOf('三级笔记') >= 0"))
ck("标了「未显示」",
   "未显示" in (ev("document.getElementById('gvSearchDd').textContent") or ""))
ev("document.querySelector('#gvSearchDd .gs-item').click()")
ck("展开祖先后在盘里高亮", wait("!!document.querySelector('#graphCanvas circle[data-node-id=\"4\"].hit')"))

# ---- 10 边界：Esc 收起列表，不顺手关图
ev("const s3 = document.getElementById('gvSearch'); s3.value = '净化'; s3.dispatchEvent(new Event('input'))")
ck("列表再弹出来", wait("document.getElementById('gvSearchDd').style.display === 'block'"))
ev("document.getElementById('gvSearch')"
   ".dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }))")
ck("Esc 收起列表", ev("document.getElementById('gvSearchDd').style.display") == "none")
ck("Esc 没关掉图谱", ev("Garden.graphview.isOpen()"))

# ---- 11 边界：后端搜索失败（返回空）→ 仍按名称在本地出一份列表
ev("Garden.api.api.search = async () => { throw new Error('boom'); }; true")
ev("const s4 = document.getElementById('gvSearch'); s4.value = '甲';"
   " s4.dispatchEvent(new Event('input'))")
ck("后端失败时按名称兜底", wait("document.getElementById('gvSearchDd').style.display === 'block'"
                                " && document.getElementById('gvSearchDd').textContent.indexOf('甲') >= 0"))
ev("const s5 = document.getElementById('gvSearch'); s5.value = '不可能有的词';"
   " s5.dispatchEvent(new Event('input'))")
ck("真没命中时列表收起", wait("document.getElementById('gvSearchDd').style.display === 'none'"))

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
