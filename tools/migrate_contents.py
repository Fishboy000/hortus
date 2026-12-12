"""把 data/node_contents.json 迁移成 data/contents/ 分片 + 索引。

默认只盘点（dry-run），加 --apply 才动盘；迁移前请先关应用并整目录备份。
迁移先写 `.contents-build-*`、逐篇比对 sha256，全通过才换名；旧 JSON 改名
`node_contents.legacy-<时间>.json` 留档，失败不动现有文件。
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.config import CONFIG                      # noqa: E402
from app.data import content_files                 # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="node_contents.json → 分片正文")
    parser.add_argument("--data-dir", default=str(CONFIG["data_dir"]))
    parser.add_argument("--apply", action="store_true", help="真写盘；不加只盘点")
    args = parser.parse_args()
    data_dir = Path(args.data_dir)
    if content_files.is_ready(data_dir):
        print(f"已经是分片存储：{content_files.index_path(data_dir)}")
        return 0
    try:
        result = content_files.migrate(data_dir, apply=args.apply)
    except Exception as exc:                       # noqa: BLE001 - CLI 错误直接给人看
        print(f"迁移失败：{exc}", file=sys.stderr)
        return 1
    print(f"数据目录：{data_dir}")
    print(f"正文：{result['files']} 篇 / {result['chars']} 字符 / "
          f"加密 {result['encrypted']} 篇 / 版本 {result['version']}")
    if result.get("applied"):
        print(f"已迁移，索引：{content_files.index_path(data_dir)}")
        print("旧 node_contents.json 已改名留档；确认无误后可手动删除。")
    else:
        print("这是 dry-run；确认后加 --apply 再跑。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
