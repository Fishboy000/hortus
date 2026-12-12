#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""自绘边框改造的浏览器模式回归（一次性校验脚本，可随时删）。

验证三件事：
1. HTTP 模式下 win_* 全部返回 NO_WINDOW 信封（不是 Python 异常、不是 500）；
2. NO_WINDOW 信封能被前端 callQuiet 正确降级为 null（不抛、不弹 toast）；
3. 静态资源 titlebar.js / titlebar.css 可正常加载，且前端不再直连
   window.pywebview.api（该直连是原 bug 的 TypeError 来源）。

用法：python tools/_rz_regress.py
退出码：0 全过，1 有失败
"""

from __future__ import annotations

import json
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.bootstrap import build  # noqa: E402
from app.config import WEB_DIR  # noqa: E402
from app.platform.http_server import WebServer  # noqa: E402

WIN_METHODS = ["win_get_rect", "win_move", "win_set_rect",
               "win_minimize", "win_toggle_max", "win_close"]

FAILS: list[str] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    print(("  [PASS] " if ok else "  [FAIL] ") + name + (f" — {detail}" if detail else ""))
    if not ok:
        FAILS.append(name)


def post(base: str, method: str, params: dict) -> tuple[int, dict]:
    req = urllib.request.Request(
        base + "/api/" + method,
        data=json.dumps(params).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST")
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read().decode("utf-8") or "{}")


def main() -> int:
    container = build()
    api = container.api
    server = WebServer(WEB_DIR, port=0, api=api)
    base = server.start()
    base = base[: base.rindex("/")]          # 去掉 /index.html，只留 origin
    print(f"[环境] HTTP 模式已启动：{base}")

    print("[1] win_* 在无窗口环境下返回 NO_WINDOW 信封")
    for m in WIN_METHODS:
        status, payload = post(base, m, {"x": 10, "y": 10, "w": 1200, "h": 800})
        ok = (status == 200
              and payload.get("ok") is False
              and (payload.get("error") or {}).get("code") == "NO_WINDOW")
        check(f"{m} → NO_WINDOW", ok, f"HTTP {status} / {payload}")

    print("[2] 静态资源可加载")
    for asset in ("/js/components/titlebar.js", "/css/titlebar.css", "/js/api.js"):
        try:
            with urllib.request.urlopen(base + asset, timeout=10) as resp:
                body = resp.read().decode("utf-8")
            check(f"{asset} 200", resp.status == 200 and len(body) > 0,
                  f"{len(body)} 字节")
        except Exception as e:  # noqa: BLE001
            check(f"{asset} 200", False, repr(e))

    print("[3] titlebar.js 不再直连 window.pywebview.api")
    tb = (ROOT / "web" / "js" / "components" / "titlebar.js").read_text(encoding="utf-8")
    check("代码中无 window.pywebview.api 直连", "pywebview.api." not in tb
          and "pywebview.api[" not in tb)
    check("无裸 api.win_move( 调用（snake_case 直连）", "api.win_move(" not in tb)
    check("解构后端方法表（const api = G.api.api）", "const api = G.api.api" in tb)
    check("走 api.winGetRect", "api.winGetRect" in tb)
    apijs = (ROOT / "web" / "js" / "api.js").read_text(encoding="utf-8")
    check("api.js 导出 callQuiet", "callQuiet" in apijs)
    n = apijs.count("callQuiet('win_")
    check("win_* 走 callQuiet", n == 6, f"命中 {n} 处")

    server.stop()
    print()
    if FAILS:
        print(f"结论：FAIL —— {len(FAILS)} 项不通过：{FAILS}")
        return 1
    print("结论：PASS（浏览器模式回归全过）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
