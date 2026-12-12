"""附件可读性体检：找出「记录在、文件在、但打不开」的附件。只读。

为什么单独一个工具：`tools/attachments_audit.py` 判的是「记录 → 文件」对不对得上
（stat / is_file 口径），而 NTFS 上 ACL 被改过的文件 stat 成功、open 却被拒。这类
文件在页面上表现为「图片找不到」，点开也没反应——从记录侧完全看不出来。

用法：
  python tools/attachment_readcheck.py
  python tools/attachment_readcheck.py --root "D:/别处的/attachments"

退出码：0 = 全部可读，1 = 有不可读文件。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.config import CONFIG, data_path                # noqa: E402

PROBE_BYTES = 4


def entries(index_path: Path) -> dict:
    if not index_path.exists():
        return {}
    return (json.loads(index_path.read_text(encoding="utf-8")).get("entries") or {})


def probe(path: Path) -> str:
    """能读 → ''，否则回错误说明。"""
    if not path.exists():
        return "文件不存在"
    try:
        with open(path, "rb") as fh:
            fh.read(PROBE_BYTES)
        return ""
    except PermissionError:
        return "无读取权限（NTFS ACL 拒绝当前账户）"
    except OSError as exc:
        return f"打不开：{exc}"


def main() -> int:
    ap = argparse.ArgumentParser(description="附件可读性体检（只读）")
    ap.add_argument("--root", default=str(CONFIG["attachments_dir"]))
    ap.add_argument("--index", default=str(data_path("attachments_index_json")))
    args = ap.parse_args()
    root = Path(args.root)
    items = entries(Path(args.index))
    print(f"\n附件根目录：{root}")
    print(f"记录条数：{len(items)}")
    if not items:
        print("索引为空或不存在，先把应用启动一次让索引重建。")
        return 0
    bad = []
    for att_id, entry in items.items():
        rel = entry.get("rel") or entry.get("relative_path") or ""
        if not rel:
            continue
        reason = probe(root / rel)
        if reason:
            bad.append((att_id, entry.get("name") or Path(rel).name, rel, reason))
    if not bad:
        print("\n全部可读。")
        return 0
    print(f"\n不可读：{len(bad)} 条")
    for att_id, name, rel, reason in bad:
        print(f"\n  {name}  ({att_id})")
        print(f"    {rel}")
        print(f"    → {reason}")
    print("\n修复（只改 ACL、不动文件内容）：")
    print("  python tools/attachment_fix_read.py --apply")
    print("  它会自己请求管理员。别把 takeown/icacls 粘进 Git Bash：")
    print("  `/f`、`/grant` 会被当成路径改写，报的是「无效参数」而非权限错误。")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
