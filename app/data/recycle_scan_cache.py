"""回收站扫描缓存：把「读过的 `$I`」分成两堆记下来。

为什么要有它：回收站里每个条目都要读一遍 `$I` 才知道原路径，本机 8.9 万个 `$I`
串行 23.6 秒、8 线程也只到 13 秒（杀软实时扫描把 open 串行化了）。而**条目一旦
进了回收站，`$I` 内容就不再变**——读过的结果可以一直用。

两堆分开存，是因为绝大多数条目**不属于附件库**（附件只占其中几条）：

- `items`：属于附件库的条目，带原路径 / 大小 / 删除时间，用来直接重建列表；
- `skip`：读过了、但原路径不在附件库下的 `$I` 名字，只留名字，判重靠 set。

只存一份大表的话，每次打开都要把 18.5 MB JSON 解析成 8.9 万个 dict（实测 4.8 秒）
——分堆之后 `skip` 只是字符串数组（约 2 MB），判断用 set，剩下的只有几条要重建。

目录仍然每次都完整 `scandir`（379 ms），所以用户在资源管理器里还原 / 清空，
下次打开立刻反映出来，不会留下幽灵条目。

缓存文件不进版本库：`data/.gitignore` 是白名单，新文件默认被忽略。
"""

from __future__ import annotations

import json
import logging
from datetime import datetime
from pathlib import Path

from app.data.json_store import atomic_write

logger = logging.getLogger(__name__)

VERSION = 2
TIME_FMT = "%Y-%m-%d %H:%M:%S"


def load(path) -> tuple[dict[str, dict], set[str]]:
    """(属于附件库的条目, 已排除的 key)；坏文件、旧版本一律当空，下次全量重建。"""
    if path is None:
        return {}, set()
    try:
        doc = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}, set()
    if not isinstance(doc, dict) or doc.get("version") != VERSION:
        return {}, set()
    items = doc.get("items")
    skip = doc.get("skip")
    return (items if isinstance(items, dict) else {},
            {k for k in skip if isinstance(k, str)} if isinstance(skip, list) else set())


def save(path, items: dict[str, dict], skip: set[str]) -> None:
    """整份重写；失败只记日志——缓存丢了顶多下次慢一遍。"""
    if path is None:
        return
    try:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        atomic_write(Path(path), {"version": VERSION, "items": items,
                                  "skip": sorted(skip)},
                     backup_keep=0, durable=False)
    except (OSError, ValueError) as exc:
        logger.warning("回收站扫描缓存写不进去：%s", exc)


def record(item: dict) -> dict:
    """回收站条目 → 可 JSON 化的记录（只留重建需要的字段）。"""
    when = item.get("deleted_at")
    return {"orig": item["orig"],
            "size": int(item.get("size") or 0),
            "deleted_at": when.strftime(TIME_FMT) if when else ""}


def rebuild(key: str, rec: dict, meta_path: Path) -> dict | None:
    """缓存记录 → 条目；字段坏了返回 None（当作没缓存，重新读 `$I`）。"""
    orig = rec.get("orig")
    if not isinstance(orig, str) or not orig:
        return None
    return {"key": key, "name": Path(orig).name, "orig": orig,
            "size": int(rec.get("size") or 0),
            "deleted_at": _parse_time(rec.get("deleted_at")),
            "meta_path": Path(meta_path),
            "data_path": Path(meta_path).with_name("$R" + key[2:])}


def _parse_time(text) -> datetime | None:
    try:
        return datetime.strptime(str(text), TIME_FMT)
    except (TypeError, ValueError):
        return None
