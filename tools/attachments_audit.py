"""附件对账 CLI：只读，不搬文件、不改记录、不写 garden.json。

用法：
  python tools/attachments_audit.py
  python tools/attachments_audit.py --root "D:/别处的/attachments"
  python tools/attachments_audit.py --json logs/attachments_audit.json
  python tools/attachments_audit.py --limit 40      # 明细最多打多少条

判定口径：
  ok         记录路径直接能打开
  relocated  路径对不上，但按文件名全库找到唯一同名文件（节点改名/移动导致）
  ambiguous  全库有多个同名文件，需人工确认
  missing    全库都找不到，文件确实没了
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.config import CONFIG, data_path            # noqa: E402
from app.data.repository import GardenStore         # noqa: E402
from app.services.attachment_service import (       # noqa: E402
    STATE_AMBIGUOUS,
    STATE_MISSING,
    STATE_OK,
    STATE_RELOCATED,
    AttachmentService,
)

LABELS = {
    STATE_OK: "路径可用",
    STATE_RELOCATED: "路径已变·可修",
    STATE_AMBIGUOUS: "同名多个·待定",
    STATE_MISSING: "文件丢失",
}


def main() -> int:
    ap = argparse.ArgumentParser(description="附件对账（只读）")
    ap.add_argument("--root", default=str(CONFIG["attachments_dir"]),
                    help="附件根目录，默认取 config 的 attachments_dir")
    ap.add_argument("--json", default="", help="把完整明细写到这个路径")
    ap.add_argument("--limit", type=int, default=30, help="终端最多打印多少条明细")
    args = ap.parse_args()

    store = GardenStore(data_path("garden_json"), data_path("contents_json"))
    store.load()
    report = AttachmentService(store, Path(args.root)).audit()

    if report.get("fatal"):
        print(f"\n[致命] {report['fatal']}")
        print("  附件按决定常驻 legacy 目录，不随 v2 迁移。请确认该目录是否被改名、")
        print("  移走或换了盘符（用 --root 指定新位置即可复检）。")
        print("  注意：这不等于文件丢失，不要据此清理或重写任何附件记录。")
        return 2

    print_summary(report)
    print_items(report, args.limit)
    print_cross(report)

    if args.json:
        out = Path(args.json)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"\n完整明细已写入 {out}")
    return 0


def print_summary(report: dict) -> None:
    states = report["states"]
    total = report["total"] or 1
    print(f"\n附件根目录：{report['root']}")
    print(f"  存在：{report['root_exists']}   磁盘文件：{report['disk_files']}   "
          f"记录条数：{report['total']}")
    print(f"\n{'状态':<14}{'条数':>6}{'占比':>9}")
    print("-" * 31)
    for state in (STATE_OK, STATE_RELOCATED, STATE_AMBIGUOUS, STATE_MISSING):
        n = states[state]
        print(f"{LABELS[state]:<14}{n:>6}{n / total * 100:>8.1f}%")
    fixable = states[STATE_RELOCATED] + states[STATE_AMBIGUOUS]
    print(f"\n可修复（路径已变 + 同名多个）：{fixable} 条，"
          f"真丢失：{states[STATE_MISSING]} 条")


def print_items(report: dict, limit: int) -> None:
    focus = [it for it in report["items"] if it["state"] != STATE_OK]
    if not focus:
        print("\n没有异常条目。")
        return
    print(f"\n=== 异常明细（共 {len(focus)} 条，显示前 {min(limit, len(focus))} 条）===")
    for it in focus[:limit]:
        print(f"\n[{LABELS[it['state']]}] {it['id']}  {it['name']}")
        print(f"    记录：{it['recorded'] or '（空路径）'}")
        if it["state"] == STATE_RELOCATED:
            print(f"    实际：{it['actual']}")
        elif it["state"] == STATE_AMBIGUOUS:
            for cand in it.get("candidates", []):
                print(f"    候选：{cand}")
    if len(focus) > limit:
        print(f"\n… 还有 {len(focus) - limit} 条，用 --limit 调整或用 --json 导出")


def print_cross(report: dict) -> None:
    print("\n=== 引用体检 ===")
    print(f"  节点引用了不存在的附件：{len(report['dangling_refs'])} 处")
    for d in report["dangling_refs"][:5]:
        print(f"     [{d['node_id']}] {d['node_name']} → {d['attachment_id']}")
    print(f"  附件指向不存在的节点：{len(report['ghost_attachments'])} 条")
    print(f"  没被任何节点引用的孤儿附件：{len(report['orphan_attachments'])} 条")
    print(f"  磁盘上无记录的文件（按文件名粗算）：{report['unrecorded_files']} 个")


if __name__ == "__main__":
    raise SystemExit(main())
