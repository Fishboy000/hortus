"""CDP 取证工具：起 Edge → 连 DevTools 协议 → 执行 JS / 截图 → 汇报。

用法：
    先在 shell 里启动带调试端口的 Edge（沙箱会拦截本工具内部 Popen，且 Edge 只能
    在同一条 shell 命令内存活，跨命令会被回收）：
        "$EDGE" --remote-debugging-port=19731 --user-data-dir=%TEMP%\\dg_cdp_shot_profile \
            --headless=new --no-first-run <url> &
    再运行本工具：
    python tools/cdp_shot.py <url> [--view WxH] [--js "expr"]... [--out png]
    python tools/cdp_shot.py <url> --script plan.txt
        plan 每行一条指令（# 开头为注释）：
            js <表达式>          页面内执行并打印返回值
            click <css选择器>    点击元素
            shot <相对路径>      截图到 logs/<path>
            sleep <秒>           等待（过渡动画用）
            theme <light|dark>   切主题（等价 data-theme 直改）
        用于一次连接完成整套交互截图序列。

依赖：仅标准库（CDP WebSocket 客户端自带掩码，不引第三方）。
注意：访问 127.0.0.1 必须绕过系统代理（HTTP_PROXY），本工具用 socket 直连。
"""
from __future__ import annotations

import base64
import json
import socket
import struct
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

DEBUG_PORT = 19731


# ---------- 极简 WebSocket 客户端（客户端→服务端帧必须掩码） ----------

class WsClient:
    def __init__(self, host: str, port: int, path: str):
        self.sock = socket.create_connection((host, port), timeout=10)
        key = base64.b64encode(b"0123456789abcdef").decode()
        req = (f"GET {path} HTTP/1.1\r\nHost: {host}:{port}\r\n"
               "Upgrade: websocket\r\nConnection: Upgrade\r\n"
               f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n")
        self.sock.sendall(req.encode())
        buf = b""
        while b"\r\n\r\n" not in buf:
            buf += self.sock.recv(4096)
        if b"101" not in buf.split(b"\r\n", 1)[0]:
            raise RuntimeError(f"握手失败: {buf[:120]!r}")

    def send(self, text: str) -> None:
        payload = text.encode()
        mask = b"\x11\x22\x33\x44"
        masked = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
        n = len(payload)
        if n < 126:
            head = struct.pack("!BB", 0x81, 0x80 | n)
        elif n < 65536:
            head = struct.pack("!BBH", 0x81, 0x80 | 126, n)
        else:
            head = struct.pack("!BBQ", 0x81, 0x80 | 127, n)
        self.sock.sendall(head + mask + masked)

    def recv_msg(self) -> str:
        buf = b""
        while True:
            hdr = self._recv_exact(2)
            opcode = hdr[0] & 0x0F
            ln = hdr[1] & 0x7F
            if ln == 126:
                ln = struct.unpack("!H", self._recv_exact(2))[0]
            elif ln == 127:
                ln = struct.unpack("!Q", self._recv_exact(8))[0]
            payload = self._recv_exact(ln) if ln else b""
            if opcode == 0x9:                        # ping → pong
                self.sock.sendall(bytes([0x8A, 0x80]) + b"\x00\x00\x00\x00")
                continue
            if opcode == 0x8:
                raise RuntimeError("closed by peer")
            buf += payload
            if hdr[0] & 0x80:                        # fin
                return buf.decode("utf-8", "replace")

    def _recv_exact(self, n: int) -> bytes:
        buf = b""
        while len(buf) < n:
            chunk = self.sock.recv(n - len(buf))
            if not chunk:
                raise RuntimeError("socket eof")
            buf += chunk
        return buf


def cdp_call(ws: WsClient, method: str, params: dict, msg_id: int, timeout: float = 15.0) -> dict:
    ws.send(json.dumps({"id": msg_id, "method": method, "params": params}))
    deadline = time.time() + timeout
    while time.time() < deadline:
        msg = json.loads(ws.recv_msg())
        if msg.get("id") == msg_id:
            if "error" in msg:
                raise RuntimeError(f"{method}: {msg['error']}")
            return msg.get("result", {})
    raise RuntimeError(f"{method} 超时")


def find_edge_target(timeout: float = 25.0, url_part: str = "127.0.0.1",
                     port: int = DEBUG_PORT) -> dict:
    """轮询 /json 直到出现目标 page（绕过系统代理，socket 直连）。

    Edge headless 会先弹 edge://sync-confirmation-dialog 占一个 page 目标，
    必须按 URL 过滤，不能抓第一个。
    """
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            s = socket.create_connection(("127.0.0.1", port), timeout=2)
            s.sendall(b"GET /json HTTP/1.1\r\nHost: 127.0.0.1\r\nConnection: close\r\n\r\n")
            # 按 Content-Length 读：Edge 的 /json 响应不主动关连接，
            # 按"读到 EOF"会一直挂到超时（实测 1165 字节后 recv 超时）。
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
            targets = json.loads(body)
            pages = [t for t in targets
                     if t.get("type") == "page" and url_part in t.get("url", "")]
            if pages:
                return pages[0]
        except (OSError, ValueError):
            pass
        time.sleep(0.5)
    seen = []
    try:
        s = socket.create_connection(("127.0.0.1", port), timeout=2)
        s.sendall(b"GET /json HTTP/1.1\r\nHost: 127.0.0.1\r\nConnection: close\r\n\r\n")
        raw = b""
        while True:
            chunk = s.recv(65536)
            if not chunk:
                break
            raw += chunk
        s.close()
        for t in json.loads(raw.split(b"\r\n\r\n", 1)[1]):
            seen.append(f"{t.get('type')}: {t.get('url','')[:90]}")
    except OSError:
        seen.append("(CDP 端口已无响应)")
    raise RuntimeError("CDP 就绪但找不到目标 page。实际 targets:\n  " + "\n  ".join(seen))


def run_plan(ws: WsClient, plan_path: str, first_id: int) -> int:
    """按行执行脚本指令，返回下一个可用 msg id。"""
    lines = (ROOT / plan_path).read_text(encoding="utf-8").splitlines()
    mid = first_id
    for raw in lines:
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        verb, _, rest = line.partition(" ")
        rest = rest.strip()
        if verb == "js":
            res = cdp_call(ws, "Runtime.evaluate",
                           {"expression": rest, "returnByValue": True,
                            "awaitPromise": True}, mid, timeout=20)
            mid += 1
            val = res.get("result", {}).get("value")
            if res.get("exceptionDetails"):
                print(f"[js 失败] {rest[:80]}: "
                      f"{res['exceptionDetails'].get('exception', {}).get('description', '')[:200]}")
            elif val is not None:
                print(f"[js] {json.dumps(val, ensure_ascii=False)[:400]}")
        elif verb == "click":
            run_plan_click(ws, rest, mid)
            mid += 1
            print(f"[click] {rest}")
        elif verb == "shot":
            shot = cdp_call(ws, "Page.captureScreenshot", {"format": "png"}, mid)
            mid += 1
            out_path = ROOT / "logs" / rest
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_bytes(base64.b64decode(shot["data"]))
            print(f"[shot] {out_path}")
        elif verb == "sleep":
            time.sleep(float(rest))
            print(f"[sleep] {rest}s")
        elif verb == "theme":
            cdp_call(ws, "Runtime.evaluate",
                     {"expression": f"document.documentElement.dataset.theme='{rest}'",
                      "returnByValue": True}, mid)
            mid += 1
            print(f"[theme] {rest}")
        else:
            print(f"[忽略] 未知指令: {line[:60]}")
    return mid


def run_plan_click(ws: WsClient, selector: str, mid: int) -> None:
    expr = f"document.querySelector({json.dumps(selector)}).click()"
    res = cdp_call(ws, "Runtime.evaluate",
                   {"expression": expr, "returnByValue": True,
                    "awaitPromise": True}, mid, timeout=15)
    if res.get("exceptionDetails"):
        detail = res["exceptionDetails"].get("exception", {}).get("description", "")
        raise RuntimeError(f"点击 {selector} 失败: {detail[:200]}")


def main(argv: list[str]) -> int:
    args = [a for a in argv[1:]]
    view = "1265x783"
    js_list: list[str] = []
    out = "logs/cdp.png"
    url = ""
    filt = "127.0.0.1"
    plan = ""
    i = 0
    while i < len(args):
        if args[i] == "--view":
            i += 1; view = args[i]
        elif args[i] == "--js":
            i += 1; js_list.append(args[i])
        elif args[i] == "--out":
            i += 1; out = args[i]
        elif args[i] == "--filter":
            i += 1; filt = args[i]
        elif args[i] == "--script":
            i += 1; plan = args[i]
        elif not url:
            url = args[i]
        i += 1
    if not url or (not plan and not out):
        print("用法: cdp_shot.py <url> [--view WxH] [--js expr]... [--out png] "
              "[--script plan.txt] [--filter part]")
        return 1
    w, h = (int(x) for x in view.split("x"))

    target = find_edge_target(url_part=filt)
    # Edge 返回的 webSocketDebuggerUrl 不带端口（ws://127.0.0.1/devtools/page/...），
    # 不能按 "port" split，直接取 path 部分。
    ws_path = "/" + target["webSocketDebuggerUrl"].split("://", 1)[1].split("/", 1)[1]
    ws = WsClient("127.0.0.1", DEBUG_PORT, ws_path)
    cdp_call(ws, "Page.enable", {}, 1)
    cdp_call(ws, "Runtime.enable", {}, 2)
    cdp_call(ws, "Emulation.setDeviceMetricsOverride",
             {"width": w, "height": h, "deviceScaleFactor": 1, "mobile": False}, 3)
    time.sleep(2.5)                                  # 等 SPA 拉数据渲染
    mid = 10
    if plan:
        mid = run_plan(ws, plan, mid)
    else:
        for expr in js_list:
            res = cdp_call(ws, "Runtime.evaluate",
                           {"expression": expr, "returnByValue": True,
                            "awaitPromise": True}, mid, timeout=20)
            mid += 1
            val = res.get("result", {}).get("value")
            if val is not None:
                print("js:", json.dumps(val, ensure_ascii=False)[:400])
            time.sleep(0.8)                          # 给过渡动画留时间
        shot = cdp_call(ws, "Page.captureScreenshot", {"format": "png"}, mid)
        mid += 1
        out_path = ROOT / out
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_bytes(base64.b64decode(shot["data"]))
        print(f"截图 → {out_path}  ({w}x{h})")
    try:                                             # 用完关掉 headless 浏览器，不留残留
        cdp_call(ws, "Browser.close", {}, 99, timeout=5)
    except (RuntimeError, OSError):
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
