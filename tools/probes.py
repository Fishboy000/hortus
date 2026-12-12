"""Hortus 开发探针入口。

这些 `tools/_*.js` / `tools/_*.py` 是开发期回归探针，不是应用运行时依赖。
统一入口只做三件事：列出、批量跑无环境依赖的 JS 探针、单独跑某一个。

用法：
    python tools/probes.py list
    python tools/probes.py smoke
    python tools/probes.py run _a11y_labels.js
    python tools/probes.py run _bm_panel_probe.py -- --url http://127.0.0.1:8765

约定：
- `smoke` 只跑无头、无真实窗口、无外部服务的 JS 探针；需要 fixture / Edge / 真窗口的
  探针在 `list` 里标注，按 README 的说明单独跑。
- 所有命令都从仓库根执行，探针内部自己用 `__file__` 找仓库根，不依赖当前目录。
- 可用 `HORTUS_NODE` 指定 node，`HORTUS_PYTHON` 指定 Python；默认用当前解释器。
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOOLS = ROOT / "tools"

# 需要 fixture / 真浏览器 / 真窗口，不进入 smoke。
NEEDS_ENV = {
    "_rf_check.js": "需要 _rf_probe.py 先写 fixture",
    "_bm_panel_probe.py": "需要本机 Edge；可传 --url",
    "_browser_history.js": "跑真实浏览器历史库，耗时约 7s",
    "_rz_e2e.py": "需要 pywebview + 真实窗口",
    "_win_grab.py": "需要真实窗口截图",
    "_launch_vbs.js": "只做静态检查，可跑；列在这里提醒它不测真实启动",
}


def _find(name: str) -> Path:
    if not name:
        raise SystemExit("用法：python tools/probes.py run <探针文件名>")
    p = TOOLS / name
    if p.exists():
        return p
    hits = sorted(TOOLS.glob(f"_{name}")) + sorted(TOOLS.glob(f"_{name}.*"))
    if len(hits) == 1:
        return hits[0]
    raise SystemExit(f"找不到探针：{name}")


def _cmd(p: Path) -> list[str]:
    if p.suffix == ".js":
        return [os.environ.get("HORTUS_NODE") or shutil.which("node") or "node", str(p)]
    if p.suffix == ".py":
        return [os.environ.get("HORTUS_PYTHON") or sys.executable, str(p)]
    raise SystemExit(f"不支持的探针类型：{p}")


def _run(p: Path, extra: list[str], timeout: int) -> int:
    cmd = _cmd(p) + extra
    print("$ " + " ".join(cmd))
    started = time.time()
    try:
        result = subprocess.run(cmd, cwd=ROOT, timeout=timeout)
        code = result.returncode
    except subprocess.TimeoutExpired:
        print(f"TIMEOUT  {p.name}  > {timeout}s")
        return 124
    print(f"exit={code}  {time.time() - started:.1f}s")
    return code


def cmd_list() -> int:
    js = sorted(TOOLS.glob("_*.js"))
    py = sorted(TOOLS.glob("_*.py"))
    print(f"JS 探针 {len(js)} 个（无头；smoke 默认跑不需要环境依赖的全部）：")
    for p in js:
        note = NEEDS_ENV.get(p.name, "")
        print(f"  {p.name:32} {'[' + note + ']' if note else ''}")
    print(f"\nPython 探针 {len(py)} 个（按需跑，通常要 venv / Edge / 真窗口）：")
    for p in py:
        note = NEEDS_ENV.get(p.name, "")
        print(f"  {p.name:32} {'[' + note + ']' if note else ''}")
    print("\nsmoke 跳过：")
    for name, why in NEEDS_ENV.items():
        if name.endswith(".js"):
            print(f"  {name:32} {why}")
    return 0


def cmd_smoke(extra: list[str], timeout: int) -> int:
    failed = []
    ran = 0
    for p in sorted(TOOLS.glob("_*.js")):
        if p.name in NEEDS_ENV:
            continue
        ran += 1
        print(f"\n===== {p.name} =====")
        if _run(p, extra, timeout) != 0:
            failed.append(p.name)
    print(f"\n探针 smoke：{ran - len(failed)}/{ran} 通过")
    if failed:
        print("失败：" + ", ".join(failed))
        return 1
    return 0


def main(argv: list[str]) -> int:
    args = argv[1:]
    if not args or args[0] in {"-h", "--help", "help"}:
        print(__doc__.strip())
        return 0
    cmd = args[0]
    if cmd == "list":
        return cmd_list()
    if cmd == "smoke":
        extra = args[1:]
        timeout = 90
        if "--timeout" in extra:
            i = extra.index("--timeout")
            timeout = int(extra[i + 1])
            del extra[i:i + 2]
        return cmd_smoke(extra, timeout)
    if cmd == "run":
        p = _find(args[1] if len(args) > 1 else "")
        extra = args[2:]
        if extra and extra[0] == "--":
            extra = extra[1:]
        return _run(p, extra, 300)
    raise SystemExit(f"未知命令：{cmd}\n\n{__doc__.strip()}")


if __name__ == "__main__":
    sys.exit(main(sys.argv))
