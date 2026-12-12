"""正文分片存储（storage v2）：一篇一个文件 + 一份可重建索引。

布局：
    data/contents/index.json          # {id: {e, u, h, n}}，路径由 id 算出来
    data/contents/<id//100:03d>/<id>.md    # 明文正文，原样保存
    data/contents/<id//100:03d>/<id>.enc   # 加密正文（Fernet token）

为什么不是树状目录：节点不是附件，改名/移动/重排都不该动磁盘。路径只由 id 决定，
树仍然只存在 garden.json 与界面里。旧 `node_contents.json` 保留为只读后备，
`migrate()` 把它转成分片后改名留档；恢复旧备份时也走同一条转换。

索引里 `u` 是 updated_at、`h` 是 sha256、`n` 是字符数（统计页用）。索引整份重写
（780 篇约 96 KB，5k 篇约 600 KB），比整写 862 KB 正文便宜一个数量级；正文写入走
`json_store.atomic_text_write`，不生成逐篇 .bak，版本交给 node_history。
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import shutil
from datetime import datetime
from pathlib import Path

from app.data.json_store import (
    atomic_text_write, atomic_write, load_json, snapshot_bytes,
)

logger = logging.getLogger(__name__)

DIR_NAME = "contents"
INDEX_NAME = "index.json"
VERSION = 1
STAMP_FMT = "%Y%m%d_%H%M%S"


# ---------------------------------------------------------------- 路径与索引
def root_of(data_dir: Path | str) -> Path:
    return Path(data_dir) / DIR_NAME


def index_path(data_dir: Path | str) -> Path:
    return root_of(data_dir) / INDEX_NAME


def is_ready(data_dir: Path | str) -> bool:
    """索引存在，或目录里已有分片文件，都算「已迁移到分片存储」。

    索引是可重建的，不能因为它丢了就退回旧 JSON 把分片正文当不存在；
    反过来，空的 `contents/` 目录（迁移半途失败）也不算就绪。
    """
    if index_path(data_dir).is_file():
        return True
    root = root_of(data_dir)
    if not root.is_dir():
        return False
    return any(root.rglob("*.md")) or any(root.rglob("*.enc"))


def record_path(root: Path, node_id: int, encrypted: bool = False) -> Path:
    suffix = ".enc" if encrypted else ".md"
    return Path(root) / f"{int(node_id) // 100:03d}" / f"{int(node_id)}{suffix}"


def read_text(path: Path) -> str:
    """按字节原样读回：`newline=""` 防止 CRLF 被统一成 LF，正文必须逐字一致。"""
    with Path(path).open("r", encoding="utf-8", newline="") as f:
        return f.read()


def load_index(data_dir: Path | str) -> dict:
    """读索引；坏文件只记日志并返回空表，调用方会退回扫描文件重建。"""
    path = index_path(data_dir)
    if not path.is_file():
        return {}
    try:
        doc = load_json(path, {}) or {}
    except Exception as exc:                     # noqa: BLE001 - 索引坏了不该挡住开库
        logger.warning("正文索引读取失败，改为扫描文件：%s", exc)
        return {}
    items = doc.get("items") if isinstance(doc, dict) else None
    return items if isinstance(items, dict) else {}


def _scan_index(root: Path) -> dict:
    """索引丢了也不丢正文：按文件名 `<id>.md|.enc` 扫回来，hash/字数重算。"""
    items = {}
    if not Path(root).is_dir():
        return items
    for path in Path(root).rglob("*"):
        if not path.is_file() or path.name == INDEX_NAME:
            continue
        if path.suffix not in (".md", ".enc") or not path.stem.isdigit():
            continue
        nid = int(path.stem)
        text = read_text(path)
        items[str(nid)] = {
            "e": 1 if path.suffix == ".enc" else 0,
            "u": "",
            "h": hashlib.sha256(text.encode("utf-8")).hexdigest(),
            "n": len(text),
        }
    if items:
        logger.warning("正文索引缺失，已按 %d 个文件重建", len(items))
    return items


def load_all(data_dir: Path | str, legacy: dict | None = None,
             lazy: bool = False) -> tuple[dict, dict]:
    """读回 {id: {"c","e"}} 与索引。缺单篇时退回旧 JSON 的同一条记录。

    lazy=True 时只建记录、不读正文（`LazyText` 在第一次取 `c` 时才读文件）。
    开库走 lazy：5k 篇时启动只解析索引，不把 5k 个文件全读一遍；搜索 / 图谱 /
    备份这些确实要全文的入口照旧逐篇读，代价落在真正用的时候。
    """
    root = root_of(data_dir)
    items = load_index(data_dir) or _scan_index(root)
    legacy = legacy or {}
    contents: dict[str, dict] = {}
    for key, meta in items.items():
        if not str(key).isdigit():
            continue
        contents[str(int(key))] = _read_record(root, int(key), meta, legacy, lazy)
    return contents, items


def _read_record(root: Path, key: int, meta: dict, legacy: dict,
                 lazy: bool) -> dict:
    encrypted = bool(meta.get("e"))
    fallback = _fallback_record(legacy.get(str(key)))
    if lazy:
        # 不要在这里 is_file()：5k 次 stat 在 Windows 上就是几百毫秒。
        # 路径按索引推，读不到时 LazyText 自己记录兜底并告警。
        return LazyText(record_path(root, key, encrypted), encrypted, fallback)
    path = record_path(root, key, encrypted)
    if not path.is_file():                       # 索引在、文件丢了：换另一种后缀再试
        path = record_path(root, key, not encrypted)
    if path.is_file():
        return {"c": read_text(path), "e": 1 if path.suffix == ".enc" else 0}
    if fallback is not None:
        logger.warning("正文文件缺失，暂用旧库记录兜底：%s", key)
        return fallback
    logger.warning("正文文件缺失且旧库无记录：%s", key)
    return {"c": "", "e": 1 if encrypted else 0}


def _fallback_record(old) -> dict | None:
    if isinstance(old, dict):
        return {"c": str(old.get("c") or ""), "e": 1 if old.get("e") else 0}
    if isinstance(old, str):
        return {"c": old, "e": 0}
    return None


class LazyText(dict):
    """惰性正文记录：形状仍是 `{"c","e"}`，第一次取 `c` 才读磁盘。

    上层大量代码只做 `rec.get("c")` / `rec.get("e")`，继承 dict 让这些地方
    不用改；`get`/`__getitem__` 被覆写，`dict(record)` 这类 C 层遍历只会在
    真的需要整份复制时触发（加密快照清理走旧 JSON，不碰它）。
    """

    def __init__(self, path: Path, encrypted: bool, fallback: dict | None = None):
        super().__init__({"c": "", "e": 1 if encrypted else 0})
        self._path = path
        self._fallback = fallback
        self._loaded = False

    def _load(self) -> None:
        if self._loaded:
            return
        self._loaded = True
        try:
            text = read_text(self._path)
        except (OSError, UnicodeDecodeError):
            if self._fallback is not None:
                logger.warning("正文文件读不到，退回旧库记录：%s", self._path)
                dict.__setitem__(self, "c", self._fallback.get("c") or "")
                dict.__setitem__(self, "e", int(self._fallback.get("e") or 0))
            else:
                logger.warning("正文文件读不到且没有旧库兜底：%s", self._path)
            return
        dict.__setitem__(self, "c", text)
        dict.__setitem__(self, "e", 1 if self._path.suffix == ".enc" else 0)

    def get(self, key, default=None):
        if key == "c":
            self._load()
        return super().get(key, default)

    def __getitem__(self, key):
        if key == "c":
            self._load()
        return super().__getitem__(key)


def write_index(root: Path, items: dict, version: int = VERSION) -> None:
    atomic_write(Path(root) / INDEX_NAME, {"version": int(version), "items": items},
                 backup_keep=0, durable=False)


def write_one(root: Path, items: dict, node_id: int, text: str,
              encrypted: bool = False) -> dict:
    """写单篇正文并更新索引里的元数据；索引由调用方决定何时落盘。

    updated_at 默认取当前时间；调用方要沿用旧时间时，直接改返回的 meta["u"]，
    这样参数保持 5 个以内（体量检查的参数红线）。
    """
    nid = int(node_id)
    target = record_path(root, nid, encrypted)
    other = record_path(root, nid, not encrypted)
    target.parent.mkdir(parents=True, exist_ok=True)
    atomic_text_write(target, text, backup_keep=0)
    try:
        if other.is_file():                      # 加密状态切换：旧扩展名不能留着
            other.unlink()
    except OSError as exc:
        logger.warning("清理旧的正文文件失败 %s：%s", other, exc)
    meta = {
        "e": 1 if encrypted else 0,
        "u": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "h": hashlib.sha256(text.encode("utf-8")).hexdigest(),
        "n": len(text),
    }
    items[str(nid)] = meta
    return meta


def remove_one(root: Path, items: dict, node_id: int) -> None:
    for encrypted in (False, True):
        path = record_path(root, node_id, encrypted)
        try:
            path.unlink(missing_ok=True)
        except OSError as exc:
            logger.warning("删除正文文件失败 %s：%s", path, exc)
    items.pop(str(int(node_id)), None)


# ---------------------------------------------------------------- 导出与迁移
def export_doc(contents: dict) -> dict:
    """内存正文 → 旧 `node_contents.json` 形状，供备份/统计/恢复兼容用。"""
    doc = {"_version": VERSION}
    for key, rec in contents.items():
        if not str(key).isdigit():
            continue
        if isinstance(rec, dict):
            doc[str(int(key))] = {"c": str(rec.get("c") or ""),
                                  "e": 1 if rec.get("e") else 0}
        else:
            doc[str(int(key))] = {"c": str(rec), "e": 0}
    return doc


def export_doc_from_dir(data_dir: Path | str) -> dict:
    """从磁盘分片拼出旧 JSON（备份打包用，不依赖内存缓存）。"""
    contents, _items = load_all(data_dir)
    return export_doc(contents)


def snapshot_legacy(data_dir: Path | str, contents: dict,
                    keep: int = 10) -> str:
    """按当前正文导出一份旧格式 .bak 快照，供 SnapshotStore 整库恢复。

    分片模式没有「整写 node_contents.json」这个触发点；启动 / 关窗各写一份
    （同一秒的 garden.json 副本也写，SnapshotStore 要求两份核心快照同秒配对）。
    """
    data_dir = Path(data_dir)
    stamp = datetime.now().strftime(STAMP_FMT)
    doc = json.dumps(export_doc(contents), ensure_ascii=False,
                     separators=(",", ":")).encode("utf-8")
    snapshot_bytes(data_dir / "node_contents.json", doc, keep, stamp)
    garden = data_dir / "garden.json"
    if garden.is_file():
        snapshot_bytes(garden, garden.read_bytes(), keep, stamp)
    return stamp


def snapshot_due(data_dir: Path | str, hours: int = 6) -> bool:
    """最近一份正文快照是否已经超过 hours 小时；没有快照也算到期。"""
    latest = None
    for path in Path(data_dir).glob("node_contents.json.bak-*"):
        tail = path.name.rsplit(".bak-", 1)[-1][:15]
        try:
            at = datetime.strptime(tail, STAMP_FMT)
        except ValueError:
            continue
        if latest is None or at > latest:
            latest = at
    if latest is None:
        return True
    return (datetime.now() - latest).total_seconds() >= hours * 3600


def migrate(data_dir, apply: bool = True, legacy_name: str = "node_contents.json") -> dict:
    """兼容入口：迁移实现拆在 content_migrate.py，这里只做延迟导入。"""
    from app.data.content_migrate import migrate as _migrate
    return _migrate(data_dir, apply=apply, legacy_name=legacy_name)


def replace_with_legacy(data_dir: Path | str, legacy_name: str = "node_contents.json") -> dict:
    """恢复旧备份后调用：旧 JSON 覆盖分片，再整份转成分片。"""
    data_dir = Path(data_dir)
    stamp = datetime.now().strftime(STAMP_FMT)
    root = root_of(data_dir)
    old_root = None
    if root.exists():
        old_root = _unique_path(data_dir / f"contents.pre-restore-{stamp}")
        root.rename(old_root)
    try:
        return migrate(data_dir, apply=True, legacy_name=legacy_name)
    except Exception:
        # 转换失败时把原分片目录放回去：旧 JSON 仍在，下一次还能重试。
        if old_root is not None and old_root.exists() and not root.exists():
            old_root.rename(root)
        raise


def _unique_path(path: Path) -> Path:
    """同秒重跑迁移时别撞名：`x-20261209_120000` 已存在就加 -1、-2。"""
    if not Path(path).exists():
        return Path(path)
    for i in range(1, 1000):
        cand = Path(f"{path}-{i}")
        if not cand.exists():
            return cand
    raise FileExistsError(f"同名文件过多：{path}")


def _remove_dir(path: Path) -> None:
    if not Path(path).exists():
        return
    try:
        shutil.rmtree(path)
    except OSError as exc:
        logger.warning("清理临时目录失败 %s：%s", path, exc)
