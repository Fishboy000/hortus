#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""为 tools/_rf_check.js 生成夹具：真实数据 + 真实 AttachmentService 的返回值。

只读：不写 garden.json、不写索引、不动磁盘。
用法：python tools/_rf_probe.py <node_id> <输出 json>
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.config import CONFIG                               # noqa: E402
from app.data.repository import GardenStore                 # noqa: E402
from app.services.attachment_service import AttachmentService   # noqa: E402


def main() -> int:
    node_id = int(sys.argv[1])
    out = Path(sys.argv[2])
    store = GardenStore(ROOT / "data" / "garden.json", ROOT / "data" / "node_contents.json")
    store.load()
    # 与 bootstrap 同一口径：附件根目录来自 CONFIG，不能自己拼 data/attachments
    svc = AttachmentService(store, CONFIG["attachments_dir"],
                            ROOT / "data" / CONFIG["attachments_index_json"])
    items = svc.node_attachments(node_id)
    payload = {"node": node_id, "items": items,
               # 正文附件区走 attachments_of（同一份数据，这里留独立字段便于断言）
               "owner": {"items": items}}
    out.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    refs = [i for i in items if i.get("is_ref")]
    print(f"节点 {node_id}：附件 {len(items)}，引用 {len(refs)} → {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
