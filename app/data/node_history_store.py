"""节点内容历史的纯文件读写：`data/node_history/<id>.jsonl`，append-only。

刻意不走 `json_store.atomic_write`：那条路径每次覆盖前都会留一份 `.bak`（硬链接），
历史文件自身不需要再被快照；它也不在备份白名单里（`backup_archive.CORE_NAMES`），
所以核心 / 全量 / 增量备份都不会带上它。

每行一条完整版本（不做 diff）：删单个版本不会破坏恢复链，v1 实测 83 版才 61 KB。
`c` / `e` 就是 `node_contents.json` 里那条记录的原文：`e=1` 时 `c` 是密文，
历史层绝不解密、绝不落明文。`h` 是 `c` 的 sha256，用来去重与读时校验。
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import threading
from pathlib import Path

logger = logging.getLogger(__name__)
SUFFIX = ".jsonl"
READ_CHUNK = 65536


def digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class NodeHistoryStore:
    """按节点一个 jsonl；同一进程内串行写，避免自动保存与收口并发插行。"""

    def __init__(self, root: Path):
        self.root = Path(root)
        self.lock = threading.RLock()

    def path_of(self, node_id: int) -> Path:
        return self.root / f"{int(node_id)}{SUFFIX}"

    def ids(self) -> list[int]:
        if not self.root.is_dir():
            return []
        out = []
        for p in self.root.glob(f"*{SUFFIX}"):
            if p.stem.isdigit():
                out.append(int(p.stem))
        return sorted(out)

    def read(self, node_id: int) -> list[dict]:
        p = self.path_of(node_id)
        if not p.is_file():
            return []
        with self.lock, p.open("r", encoding="utf-8") as f:
            return _rows(f)

    def last(self, node_id: int) -> dict | None:
        """只读文件最后一行：长文单版可达 20 万字，不能每次自动保存都全量解析。"""
        p = self.path_of(node_id)
        if not p.is_file():
            return None
        with self.lock, p.open("rb") as f:
            line = _last_line(f)
        if not line:
            return None
        try:
            row = json.loads(line)
            return row if isinstance(row, dict) else None
        except (ValueError, UnicodeDecodeError) as exc:
            logger.warning("历史末行损坏 %s：%s", p.name, exc)
            return None

    def append(self, node_id: int, entry: dict) -> dict:
        with self.lock:
            self.root.mkdir(parents=True, exist_ok=True)
            p = self.path_of(node_id)
            prev = self.last(node_id)
            row = dict(entry)
            row["seq"] = int(prev.get("seq", 0)) + 1 if prev else 1
            with p.open("a", encoding="utf-8", newline="\n") as f:
                f.write(json.dumps(row, ensure_ascii=False) + "\n")
                f.flush()
                os.fsync(f.fileno())
            return row

    def rewrite(self, node_id: int, rows: list[dict]) -> None:
        """删单版 / 轮转：临时文件 + os.replace，不产生 `.bak`。"""
        with self.lock:
            p = self.path_of(node_id)
            if not rows:
                p.unlink(missing_ok=True)
                return
            tmp = p.with_suffix(".tmp")
            payload = "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows)
            with tmp.open("w", encoding="utf-8", newline="\n") as f:
                f.write(payload)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, p)

    def count(self, node_id: int) -> int:
        p = self.path_of(node_id)
        if not p.is_file():
            return 0
        with self.lock, p.open("rb") as f:
            return sum(1 for line in f if line.strip())

    def bytes_of(self, node_id: int) -> int:
        p = self.path_of(node_id)
        return p.stat().st_size if p.is_file() else 0

    def remove(self, node_id: int) -> None:
        with self.lock:
            self.path_of(node_id).unlink(missing_ok=True)

    def clear(self) -> int:
        with self.lock:
            ids = self.ids()
            for nid in ids:
                self.path_of(nid).unlink(missing_ok=True)
            return len(ids)

    def stats(self) -> dict:
        """只数行与字节，不解析正文：全库浏览时不能把 700 篇正文全读进内存。"""
        nodes = self.ids()
        return {"nodes": len(nodes),
                "versions": sum(self.count(nid) for nid in nodes),
                "bytes": sum(self.bytes_of(nid) for nid in nodes)}


def _rows(handle) -> list[dict]:
    out = []
    for line in handle:
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except (ValueError, UnicodeDecodeError):
            continue                     # 坏行跳过，不让一条坏记录废掉整篇历史
        if isinstance(row, dict):
            out.append(row)
    return out


def _last_line(handle) -> str:
    """从文件尾倒着读到上一个换行，取最后一行；单行再长也不会截断。"""
    handle.seek(0, os.SEEK_END)
    pos = handle.tell()
    buf = b""
    while pos > 0:
        step = min(READ_CHUNK, pos)
        pos -= step
        handle.seek(pos)
        buf = handle.read(step) + buf
        cut = buf.rfind(b"\n", 0, len(buf) - 1)
        if cut >= 0:
            return buf[cut + 1:].decode("utf-8", errors="replace").strip()
    return buf.decode("utf-8", errors="replace").strip()
