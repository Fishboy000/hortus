"""常驻预览服务：起 build()+WebServer，不判活、不开窗口，供截图工具链使用。

用法：python tools/preview.py [port]   # 默认 18899
退出：Ctrl+C 或杀进程。不属于产品功能，仅供开发期 UI 验证。

装配必须和 main.start_server 一致（hub + attachments）：少了 attachments，
`/attachment/*` 全回 404，视频封面、缩略图在预览里一律看不见 ——
截图取证会得出「图片也是坏的」这种假结论，而真实应用里一切正常。
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.bootstrap import build                       # noqa: E402
from app.config import CONFIG                         # noqa: E402
from app.platform.http_server import WebServer        # noqa: E402


def main() -> int:
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 18899
    c = build()
    from app.api.bridge import attach_hub
    from app.platform.ws_hub import Hub
    hub = Hub(c.api)
    attach_hub(hub)
    srv = WebServer(ROOT / "web", CONFIG["http"]["host"], port, api=c.api, hub=hub,
                    attachments=c.attachment_service)
    url = srv.start()
    print(f"[preview] {url}", flush=True)
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        srv.stop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
