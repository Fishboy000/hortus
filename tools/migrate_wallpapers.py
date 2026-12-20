"""把起始页引用的存量壁纸视频批量迁移到 1080p。

默认只预览不落盘；确认后加 `--apply`：
    .venv\\Scripts\\python.exe tools\\migrate_wallpapers.py --dry-run
    .venv\\Scripts\\python.exe tools\\migrate_wallpapers.py --apply

原片保留在 data/wallpapers，只把 startpage.json 的引用切到新 `<原名>_1080.mp4`；
转码完成后才重新读最新配置再写，期间用户在起始页改的其它字段不会丢。
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import data_path  # noqa: E402
from app.data.startpage_store import StartPageStore  # noqa: E402
from app.services.wallpaper_migration import migrate_wallpapers  # noqa: E402


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="迁移起始页存量壁纸视频到 1080p")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", help="只预览，不写盘（默认）")
    mode.add_argument("--apply", action="store_true", help="执行转码并更新引用")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    store = StartPageStore(data_path("startpage_json"))
    result = migrate_wallpapers(store, data_path("wallpapers_dir"),
                                {"dry_run": not args.apply})
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())