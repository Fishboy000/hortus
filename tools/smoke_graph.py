"""图谱冒烟回归：起 headless Edge → 走一遍最容易崩的交互 → 逐条断言。

为什么单独一份：图谱的层级 / 搜索 / 聚焦 / 键盘全在浏览器里，靠人眼点截图验收
漏得住一次漏不住第十次（聚焦视图那两个"布局崩坏"就是这么被拍到的）。
这里把踩过坑的路径固化成断言，一条命令跑完，改完图谱先过一遍。

用法：
    python tools/smoke_graph.py                 # 自动从 logs/garden.log 抓端口
    python tools/smoke_graph.py --url http://127.0.0.1:1983/index.html
    python tools/smoke_graph.py --start         # 服务没起时自己起（venv 解释器）
    python tools/smoke_graph.py --shots         # 每步留图到 logs/smoke/

退出码：0 全过；1 有失败（失败项逐条打印实际值 vs 期望）。
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT))

import cdp_shot as C   # noqa: E402 - 复用它的 CDP 客户端与 target 发现

EDGE_CANDIDATES = [
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
]


def port_alive(port: int) -> bool:
    try:
        s = socket.create_connection(("127.0.0.1", port), timeout=1.5)
        s.close()
        return True
    except OSError:
        return False


def port_from_log() -> int:
    log = ROOT / "logs" / "garden.log"
    if not log.exists():
        return 0
    text = log.read_text(encoding="utf-8", errors="replace").splitlines()
    for line in reversed(text[-40:]):
        mark = "前端服务已启动：http://127.0.0.1:"
        if mark in line:
            tail = line.split(mark, 1)[1]
            digits = "".join(ch for ch in tail if ch.isdigit())
            return int(digits[:5]) if digits else 0
    return 0


def start_service() -> int:
    py = ROOT / ".venv" / "Scripts" / "python.exe"
    exe = str(py) if py.exists() else sys.executable
    subprocess.Popen([exe, "main.py", "--no-open"], cwd=str(ROOT),
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(40):
        time.sleep(0.5)
        p = port_from_log()
        if p and port_alive(p):
            return p
    return port_from_log()


def launch_edge(port: int) -> subprocess.Popen | None:
    exe = next((p for p in EDGE_CANDIDATES if Path(p).exists()), None)
    if not exe:
        return None
    profile = Path(tempfile.gettempdir()) / "dg_smoke_profile"
    return subprocess.Popen([
        exe, "--remote-debugging-port={}".format(C.DEBUG_PORT),
        "--user-data-dir={}".format(profile), "--headless=new",
        "--no-first-run", "--no-default-browser-check", "--disable-sync",
        "--window-size=1440,900", "http://127.0.0.1:{}/index.html".format(port),
    ], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


class Session:
    def __init__(self, ws, shots: bool):
        self.ws = ws
        self.mid = 10
        self.shots = shots
        self.failures: list[str] = []

    def js(self, expr: str):
        res = C.cdp_call(self.ws, "Runtime.evaluate",
                         {"expression": expr, "returnByValue": True,
                          "awaitPromise": True}, self.mid, timeout=25)
        self.mid += 1
        if res.get("exceptionDetails"):
            detail = res["exceptionDetails"].get("exception", {}).get("description", "")
            raise RuntimeError("JS 抛错: " + detail[:200])
        return res.get("result", {}).get("value")

    def click(self, selector: str) -> None:
        C.run_plan_click(self.ws, selector, self.mid)
        self.mid += 1

    def key(self, k: str) -> None:
        self.js("window.dispatchEvent(new KeyboardEvent('keydown',{key:%s,bubbles:true}))"
                % json.dumps(k))

    def shot(self, name: str) -> None:
        if not self.shots:
            return
        shot = C.cdp_call(self.ws, "Page.captureScreenshot", {"format": "png"}, self.mid)
        self.mid += 1
        out = ROOT / "logs" / "smoke" / (name + ".png")
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(base64.b64decode(shot["data"]))

    def check(self, name: str, ok: bool, detail: str) -> None:
        print(("  [PASS] " if ok else "  [FAIL] ") + name + ("  " + detail if detail else ""))
        if not ok:
            self.failures.append(name)


NODES = "document.querySelectorAll('#graphCanvas circle.gv-node').length"
ZOOMK = "(document.querySelector('#graphCanvas svg')||{}).__zoom ? document.querySelector('#graphCanvas svg').__zoom.k : 0"


def run(s: Session) -> None:
    print("[1] 打开图谱")
    s.click('button.tab[data-tab="graph"]')
    time.sleep(9)
    s.check("图谱渲染出节点", s.js(NODES) > 0, "nodes=%s" % s.js(NODES))
    base_nodes = s.js(NODES)
    s.shot("1-open")

    print("[2] 键盘缩放 +/-")
    k0 = s.js(ZOOMK)
    s.key("+")
    time.sleep(0.8)
    k1 = s.js(ZOOMK)
    s.check("加号放大", k1 > k0, "k %.2f -> %.2f" % (k0, k1))
    s.key("-")
    time.sleep(0.8)
    k2 = s.js(ZOOMK)
    s.check("减号缩小", k2 < k1, "k %.2f -> %.2f" % (k1, k2))

    print("[3] 聚焦视图（切图必须换坐标空间）")
    seed = s.js("(function(){var c=document.querySelectorAll('#graphCanvas circle.gv-node')[0];"
                "c.dispatchEvent(new MouseEvent('click',{bubbles:true}));return c.dataset.nodeId;})()")
    time.sleep(1)
    s.click('.gv-zoom [data-gvz="focus"]')
    time.sleep(3)
    s.shot("3-focus")
    got = s.js("({n:%s,focus:window.Garden.graphexpand.focus(),k:%s,"
               "bw:Math.round(document.querySelector('#graphCanvas svg g').getBBox().width)})"
               % (NODES, ZOOMK))
    s.check("聚焦命中选中节点", str(got["focus"]) == str(seed), "focus=%s" % got["focus"])
    s.check("聚焦数收敛到邻域", got["n"] <= 40, "nodes=%s" % got["n"])
    s.check("聚焦不靠 4x 硬放大", got["k"] <= 1.95, "k=%.2f" % got["k"])
    s.check("聚焦布局不被撑成一条线", got["bw"] <= 1200, "bbox宽=%s" % got["bw"])

    print("[4] Esc 逐层收（回全图必须重新适配）")
    s.key("Escape")
    time.sleep(1)
    s.key("Escape")
    time.sleep(3)
    s.shot("4-back")
    back = s.js("({n:%s,focus:window.Garden.graphexpand.focus(),k:%s})" % (NODES, ZOOMK))
    s.check("退出聚焦", back["focus"] is None, "focus=%s" % back["focus"])
    s.check("节点数回到全图", abs(back["n"] - base_nodes) <= 2, "%s -> %s" % (base_nodes, back["n"]))
    s.check("全图重新适配", back["k"] < 1.0, "k=%.2f" % back["k"])

    print("[5] 搜索浮层 → 选中 → 收起")
    s.click('.gv-zoom [data-gvz="search"]')
    time.sleep(1)
    word = s.js("(function(){var c=document.querySelectorAll('#graphCanvas circle.gv-node')[1];"
                "var t=document.querySelector('#graphCanvas text.gv-label[data-node-id=\"'+c.dataset.nodeId+'\"]');"
                "return t ? t.textContent.slice(0,2) : 'a';})()") or "a"
    s.js("(function(){var i=document.getElementById('gvSearch');i.value=%s;"
         "i.dispatchEvent(new Event('input',{bubbles:true}));return true;})()" % json.dumps(word))
    time.sleep(1.2)
    rows = s.js("document.querySelectorAll('#gvSearchDd .gs-item').length")
    s.check("搜索列出候选", rows > 0, "关键词=%s 条数=%s" % (word, rows))
    if rows:
        s.click("#gvSearchDd .gs-item")
        time.sleep(1.5)
        s.shot("5-pick")
        picked = s.js("({float:document.getElementById('gvSearchFloat').hidden,"
                      "panel:document.getElementById('graphDetail').hidden})")
        s.check("选中后浮层收起", picked["float"] is True, "hidden=%s" % picked["float"])
        s.check("选中后详情面板打开", picked["panel"] is False, "hidden=%s" % picked["panel"])


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description="图谱冒烟回归")
    ap.add_argument("--url", default="")
    ap.add_argument("--start", action="store_true")
    ap.add_argument("--shots", action="store_true")
    args = ap.parse_args(argv[1:])

    port = 0
    if args.url:
        port = int(args.url.split("//", 1)[1].split("/", 1)[0].rsplit(":", 1)[-1])
    else:
        port = port_from_log()
        if (not port or not port_alive(port)) and args.start:
            port = start_service()
    if not port or not port_alive(port):
        print("服务没起（或端口变了）。先跑 `.venv\\Scripts\\python.exe main.py --no-open`，"
              "或加 --start 让本脚本自己起。")
        return 2

    proc = None
    try:
        C.find_edge_target(timeout=1.0)
        print("复用已在跑的 CDP")
    except RuntimeError:
        proc = launch_edge(port)
        if not proc:
            print("找不到 Edge/Chrome 可执行文件，先手动起 headless Edge 再跑本脚本。")
            return 2
        time.sleep(3)

    target = C.find_edge_target(timeout=30.0, url_part=str(port))
    ws_path = "/" + target["webSocketDebuggerUrl"].split("://", 1)[1].split("/", 1)[1]
    ws = C.WsClient("127.0.0.1", C.DEBUG_PORT, ws_path)
    C.cdp_call(ws, "Page.enable", {}, 1)
    C.cdp_call(ws, "Runtime.enable", {}, 2)
    C.cdp_call(ws, "Emulation.setDeviceMetricsOverride",
               {"width": 1265, "height": 783, "deviceScaleFactor": 1, "mobile": False}, 3)
    time.sleep(2.5)

    s = Session(ws, args.shots)
    try:
        run(s)
    except Exception as err:                     # noqa: BLE001 - 冒烟脚本只负责报错，不吞栈
        s.failures.append("异常中断: %s" % err)
        print("  [FAIL] 异常中断: %s" % err)
    try:
        C.cdp_call(ws, "Browser.close", {}, 99, timeout=5)
    except (RuntimeError, OSError):
        pass
    if proc:
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()

    print("\n结论：%s（失败 %d 项）" % ("PASS" if not s.failures else "FAIL", len(s.failures)))
    for name in s.failures:
        print("  - " + name)
    return 0 if not s.failures else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
