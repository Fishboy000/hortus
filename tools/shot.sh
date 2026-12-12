#!/bin/bash
# UI 验证快捷流程：起 headless Edge(CDP) -> 跑 cdp_shot.py（浏览器由工具收尾关闭）
# 用法: bash tools/shot.sh [url] [--out png] [--js "expr"]... [--view WxH] [--filter part]
#       url 缺省为应用首页；截 demo 用 file:///C:/path/to/demo.html --filter demo
# 注意：上一次 Browser.close 后 profile 锁释放需要时间，必须先等锁再启动，否则 Edge 起不来。
set -e
GARDEN="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PROFILE="$(cygpath -w "${TEMP:-/tmp}/dg_cdp_shot_profile")"
TARGET_URL="${1:-http://127.0.0.1:18899/index.html}"
case "$1" in http*|file*) shift;; esac
EDGE=$(cd "$GARDEN" && "$GARDEN/.venv/Scripts/python.exe" -c "import sys;sys.path.insert(0,'.');from main import find_edge;print(find_edge())")

# 1) 等上一个实例完全退出（CDP 端口消失）
for i in $(seq 1 24); do
  curl -s --noproxy 127.0.0.1 -m 1 http://127.0.0.1:19731/json/version >/dev/null 2>&1 || break
  sleep 0.5
done

# 2) 启动并轮询 CDP 就绪（最多 15s）
"$EDGE" --remote-debugging-port=19731 \
        --user-data-dir="$PROFILE" \
        --no-first-run --headless=new \
        "$TARGET_URL" >/dev/null 2>&1 &
READY=0
for i in $(seq 1 30); do
  if curl -s --noproxy 127.0.0.1 -m 1 http://127.0.0.1:19731/json/version >/dev/null 2>&1; then
    READY=1; break
  fi
  sleep 0.5
done
if [ "$READY" != "1" ]; then echo "Edge CDP 15s 未就绪"; exit 1; fi

# ⚠️ 脚本路径必须过 cygpath：Windows 版 python.exe 会把 MSYS 的 /c/... 解析成 C:\c\...
"$GARDEN/.venv/Scripts/python.exe" -u "$(cygpath -w "$GARDEN/tools/cdp_shot.py")" "$TARGET_URL" --view 1265x783 "$@"
