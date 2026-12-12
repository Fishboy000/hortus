"""一次性：并发压测静态资源，看服务端在 6 并发下会不会丢请求。

    C:\\Hortus\\.venv\\Scripts\\python.exe tools/_stress_static.py [轮数]
"""

import re
import sys
import threading
import urllib.error
import urllib.request
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.bootstrap import build                    # noqa: E402
from app.config import WEB_DIR                     # noqa: E402
from app.platform.http_server import WebServer     # noqa: E402

ROUNDS = int(sys.argv[1]) if len(sys.argv) > 1 else 10
WORKERS = 6


def collect_urls(base: str) -> list[str]:
    html = (WEB_DIR / "index.html").read_text("utf-8")
    urls = []
    for m in re.findall(r'(?:href|src)="([^"]+)"', html):
        if m.startswith(("http", "//", "#", "data:")):
            continue
        urls.append(base + "/" + m.lstrip("/"))
    return urls


def main() -> int:
    container = build()
    server = WebServer(WEB_DIR, port=0, api=container.api)
    url = server.start()
    base = url.rsplit("/", 1)[0]
    urls = collect_urls(base)
    print(f"[压测] {len(urls)} 个资源 × {ROUNDS} 轮 × {WORKERS} 并发")

    fails: Counter = Counter()
    ok: Counter = Counter()
    lock = threading.Lock()

    def worker(chunk: list[str]) -> None:
        for u in chunk:
            name = u.rsplit("/", 1)[-1]
            try:
                with urllib.request.urlopen(u, timeout=10) as r:
                    body = r.read()
                good = r.status == 200 and len(body) > 0
            except Exception:                       # noqa: BLE001
                good = False
            with lock:
                (ok if good else fails)[name] += 1

    for _ in range(ROUNDS):
        chunks = [urls[i::WORKERS] for i in range(WORKERS)]
        threads = [threading.Thread(target=worker, args=(c,)) for c in chunks]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

    total = sum(ok.values()) + sum(fails.values())
    print(f"[结果] 成功 {sum(ok.values())} / 总 {total}，失败 {sum(fails.values())}")
    for name, n in fails.most_common():
        print(f"  FAIL {n:>3}  {name}")
    server.stop()
    return 0 if not fails else 1


if __name__ == "__main__":
    sys.exit(main())
