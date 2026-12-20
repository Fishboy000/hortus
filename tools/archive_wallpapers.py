"""把 startpage.json 未引用的旧壁纸归档到 backups/，不直接删除。

默认只预览；确认后加 `--apply`：
    .venv\\Scripts\\python.exe tools\\archive_wallpapers.py --dry-run
    .venv\\Scripts\\python.exe tools\\archive_wallpapers.py --apply
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import CONFIG, data_path  # noqa: E402
from app.data.startpage_store import StartPageStore  # noqa: E402
from app.services.wallpaper_cleanup import archive_unreferenced  # noqa: E402


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="归档未引用的起始页壁纸")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", help="只预览，不移动（默认）")
    mode.add_argument("--apply", action="store_true", help="移动到 backups 归档目录")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    store = StartPageStore(data_path("startpage_json"))
    result = archive_unreferenced(
        store, data_path("wallpapers_dir"), CONFIG["backups_dir"],
        {"dry_run": not args.apply},
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())