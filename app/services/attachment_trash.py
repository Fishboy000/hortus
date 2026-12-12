"""附件回收站：把系统回收站里的附件接回软件回收站。

删除附件时文件进的是系统回收站（`attachment_ops.delete` → `to_recycle_bin`），
记录却从 `garden.json` 里整条抹掉了——于是「删了想找回来」只能去资源管理器翻，
翻到了还得重新拖进来一次。这个服务把两头接上：

**列表**：直接扫系统回收站，只认原路径落在附件根下的条目。归属节点按
`node_folder_map` 反查（目录段链 → 节点 id），所以节点改名后对不上也不会崩，
只会标成「原节点已不存在」，照样能恢复文件。

**对账**：系统回收站仍是主要真相——用户在资源管理器里还原或清空，下一次打开软件
回收站就同步消失。唯一的例外是「还原成功但条目清不掉」：装了卡巴斯基这类安全软件时，
它锁着 `$Recycle.Bin`，只允许读、不允许搬走或删除，`recycle_bin.restore` 只能改成
「复制回来」。这类 key 记在 `data/trash_restored.json` 里，列表时跳过；等回收站里
真的没了（用户手动清空），清单自动修剪，不会长成幽灵。

**恢复**：文件搬回原路径（同名不覆盖，落到旁边的 `(2)`），再补一条附件记录、
挂回节点的 `attachment_ids`。不补记录的话文件回来了却不出现在节点里，
等于没恢复。
"""

from __future__ import annotations

import copy
import json
import logging
import secrets
import threading
import time
from pathlib import Path

from app.core.attachment import node_folder_map, normalize_rel
from app.core.clock import now_str
from app.data import recycle_bin
from app.errors import ATTACHMENT_NOT_FOUND, DENIED, INVALID_ARG, AppError
from app.events import emit

logger = logging.getLogger(__name__)

TIME_FMT = "%Y-%m-%d %H:%M:%S"


class AttachmentTrash:
    # 秒。一次枚举要逐个读回收站里的 `$I`（本机 8.6 万个，实测 10 秒级），
    # 3 秒的「短缓存」等于没缓存：用户关掉再打开就又等一轮。
    # 本服务内的还原 / 彻底删除 / 清空会立刻 `_invalidate()`；
    # 用户在资源管理器里动过的，最多晚这么久反映出来——可接受。
    CACHE_TTL = 120.0

    def __init__(self, service, maintenance, options: dict | None = None, bin=None):
        """store / root 都从 service 取——同一个附件库不该有两个真相来源。

        `bin` 是回收站后端，默认就是 `app.data.recycle_bin`。单测换成内存实现，
        才能在不碰真实系统回收站的前提下验完整业务链路（真机路径另有一条慢用例）。
        """
        opts = options or {}
        self.service = service
        self.store = service.store
        self.maintenance = maintenance
        self.root = Path(service.root)
        self.dup = opts.get("dup") or "({n})"
        self.bin = bin or recycle_bin
        # 「还原了但清不掉」的 `$I` 名。安全软件（实测卡巴斯基）锁着回收站时，
        # `restore` 只能把数据复制回来、条目留在原地；记下来免得它反复出现。
        # 生产走 bootstrap 注入（本程序 `data/`）；不注入时退回附件根的上一级，测试用。
        self._state_path = Path(opts.get("state_path")
                                or Path(service.root).parent / "trash_restored.json")
        # 扫描缓存默认与清单同处；也要能单独注入（生产两者都在 `data/`）
        self._scan_cache = Path(opts["scan_cache_path"]) if opts.get("scan_cache_path") else None
        # 系统回收站枚举不便宜，而前端切 tab / 反复打开都会来问一次
        self._cache = None
        self._cache_at = 0.0
        self._raw = {}          # key → 底层条目（带 meta_path / data_path），供还原 / 删除复用
        self._lock = threading.Lock()

    # ---------------- 读 ----------------
    def list_entries(self) -> dict:
        """系统回收站里的附件。取不到就是空列表，不编造。

        结果缓存 CACHE_TTL 秒：本服务内的恢复 / 彻底删除 / 清空会立刻失效，
        用户自己在系统回收站里动过的，最多延迟一个 TTL 反映出来。
        """
        if not self.bin.available():
            return {"total": 0, "items": [], "supported": False}
        with self._lock:
            if self._cache is not None and time.monotonic() - self._cache_at < self.CACHE_TTL:
                return copy.deepcopy(self._cache)
            payload = self._scan()
            self._cache = payload
            self._cache_at = time.monotonic()
            return copy.deepcopy(payload)

    def _scan(self) -> dict:
        rev = self._reverse()
        skip = self._restored()
        items = []
        raws = {}
        live = set()
        for raw in self.bin.list_under([self.root],
                                      cache_path=self._scan_cache_path()):
            live.add(raw["key"])
            if raw["key"] in skip:            # 已还原、但条目被安全软件锁着删不掉
                continue
            rel = self._relative(raw["orig"])
            if rel is None:                   # 不在附件根下（比如别的盘）
                continue
            owner = self._owner(rel, rev)
            items.append({
                "key": raw["key"],
                "name": raw["name"],
                "path": rel,
                "size": raw["size"],
                "deleted_at": _stamp(raw.get("deleted_at")),
                "node_id": owner[0],
                "node_name": owner[1],
                "restorable": True,
                "reason": "" if owner[0] else "原节点已不存在，恢复后需重新指定归属",
            })
            raws[raw["key"]] = raw
        if skip - live:                       # 回收站里已经没了（用户在资源管理器清掉了）
            self._write_restored(skip & live)
        self._raw = raws
        return {"total": len(items), "items": items, "supported": True}

    # ---------------- 已还原清单 ----------------
    def _restored(self) -> set[str]:
        try:
            data = json.loads(self._state_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return set()
        keys = data.get("restored") if isinstance(data, dict) else None
        return {k for k in keys if isinstance(k, str)} if isinstance(keys, list) else set()

    def _write_restored(self, keys) -> None:
        try:
            self._state_path.parent.mkdir(parents=True, exist_ok=True)
            self._state_path.write_text(
                json.dumps({"restored": sorted(keys)}, ensure_ascii=False, indent=2),
                encoding="utf-8")
        except OSError as exc:
            logger.warning("已还原清单写不进去：%s", exc)

    def _mark_restored(self, key: str) -> None:
        self._write_restored(self._restored() | {key})

    def _invalidate(self) -> None:
        with self._lock:
            self._cache = None
            self._raw = {}

    def _scan_cache_path(self):
        """扫描缓存放哪：注入优先，否则与「已还原清单」同处；`data/.gitignore` 是白名单，不会入库。"""
        return self._scan_cache or Path(self._state_path).with_name("recycle_scan.json")

    def _cached_item(self, key: str) -> dict | None:
        """刚扫过的原始条目；**不卡 TTL**——只要缓存还在就直接用。

        `$I` 名是随机生成、不复用的，同一条目的 `$R` / `$I` 路径不会变；用户在
        资源管理器里动过的话，底层操作会明确返回「条目没了」（`gone`），那时才值得
        重扫。反过来，卡 TTL 会让「看了两分钟再点删除」多翻一遍十几万条的回收站
        ——本机实测单次十秒级，这是「删第一个文件很卡」的主要来源。
        """
        return self._raw.get(key)

    # ---------------- 写 ----------------
    def restore(self, key: str) -> dict:
        """按 `$I` 名找回再还原——两次点击之间回收站可能已经被别处改动过。"""
        item = self._cached_item(key) or self.bin.find(key, [self.root])
        if item is None:
            raise AppError(ATTACHMENT_NOT_FOUND,
                           "这条已经不在系统回收站里了（可能已被还原或彻底删除）")
        got = self.bin.restore(item, self.dup)
        if not got["ok"] and got.get("gone"):
            # 只有「条目真的没了」才值得重扫；权限 / 占用类失败再扫一遍也没用
            fresh = self.bin.find(key, [self.root])
            if fresh is None:
                raise AppError(ATTACHMENT_NOT_FOUND,
                               "这条已经不在系统回收站里了（可能已被还原或彻底删除）")
            got = self.bin.restore(fresh, self.dup)
        if not got["ok"]:
            raise AppError(DENIED, got.get("reason") or "还原失败")
        rel = self._relative(got["path"])
        if rel is None:
            raise AppError(INVALID_ARG, f"还原后的位置不在附件库里：{got['path']}")
        residue = bool(got.get("residue"))
        if residue:
            # 数据已经回来了，只是条目被安全软件锁着清不掉；记下来别再显示
            self._mark_restored(key)
            logger.warning("回收站条目清不掉（可能被安全软件保护），已从列表摘除：%s", key)
        node_id, node_name = self._owner(rel, self._reverse())
        record = self._record(rel, node_id)
        added = bool(record)
        self._attach(node_id, record)
        self._commit("restore_attachment")
        self._invalidate()
        logger.info("从系统回收站还原附件：%s → 节点 %s", rel, node_id)
        return {"name": Path(rel).name, "path": rel, "node_id": node_id,
                "node_name": node_name, "recorded": added,
                "renamed": bool(got.get("renamed")), "residue": residue}

    def purge(self, key: str) -> dict:
        """彻底删除：系统回收站里的原件一并抹掉。不可撤销。"""
        item = self._cached_item(key) or self.bin.find(key, [self.root])
        if item is None:
            raise AppError(ATTACHMENT_NOT_FOUND, "这条已经不在系统回收站里了")
        got = self.bin.purge(item)
        if not got["ok"] and got.get("gone"):
            # 条目在两次点击之间被外部清掉了：重扫一次确认。权限类失败不走这里
            fresh = self.bin.find(key, [self.root])
            if fresh is None:
                raise AppError(ATTACHMENT_NOT_FOUND, "这条已经不在系统回收站里了")
            got = self.bin.purge(fresh)
        if not got["ok"]:
            raise AppError(DENIED, got.get("reason") or "彻底删除失败")
        self._invalidate()
        logger.info("彻底删除回收站附件：%s", item["name"])
        return {"name": item["name"]}

    def empty(self) -> dict:
        """清空：只抹附件根下的条目，系统回收站里别的东西不碰。不可撤销。"""
        if not self.bin.available():
            return {"count": 0, "failed": []}
        count = 0
        failed = []
        for item in self.bin.list_under([self.root],
                                        cache_path=self._scan_cache_path()):
            if self._relative(item["orig"]) is None:
                continue
            got = self.bin.purge(item)
            if got["ok"]:
                count += 1
            else:
                failed.append({"name": item["name"],
                               "reason": got.get("reason") or "彻底删除失败"})
        logger.info("清空回收站附件，%d 项，%d 项失败", count, len(failed))
        self._invalidate()
        return {"count": count, "failed": failed}

    # ---------------- 内部 ----------------
    def _reverse(self) -> dict[str, int]:
        """目录段链 → 节点 id。大小写不敏感：Windows 路径本来就不分。"""
        mapping = node_folder_map(self.store.nodes, self.dup)
        return {"/".join(parts).casefold(): node_id
                for node_id, parts in mapping.items() if parts}

    def _owner(self, rel: str, rev: dict[str, int]) -> tuple[int | None, str]:
        parts = rel.split("/")[:-1]
        node_id = rev.get("/".join(parts).casefold()) if parts else None
        if node_id is None:
            return None, ""
        node = next((n for n in self.store.nodes if n.id == node_id), None)
        return node_id, (node.name if node else "")

    def _relative(self, orig: str) -> str | None:
        """绝对路径 → 附件根下的相对路径；不在根下返回 None。"""
        try:
            rel = Path(orig).resolve().relative_to(self.root.resolve())
        except (OSError, ValueError):
            return None
        text = normalize_rel(rel.as_posix())
        return text or None

    def _record(self, rel: str, node_id: int | None) -> dict | None:
        """补一条附件记录；同路径已经有记录就不重复加（幂等）。"""
        existing = self.service.entries()
        for entry in existing:
            if normalize_rel(entry.get("relative_path")).casefold() == rel.casefold():
                return None
        taken = {e.get("id") for e in existing}
        record = {
            "id": _new_id(taken),
            "original_name": rel.rsplit("/", 1)[-1],
            "node_id": node_id,
            "source_node_id": None,
            "relative_path": rel,
            "backups": [],
            "created_at": now_str(),
        }
        self.store.raw.setdefault("attachments", []).append(record)
        return record

    def _attach(self, node_id: int | None, record: dict | None) -> None:
        if node_id is None or record is None:
            return
        node = next((n for n in self.store.nodes if n.id == node_id), None)
        if node is None:
            return
        refs = list(node.attachment_ids or [])
        if record["id"] not in refs:
            refs.append(record["id"])
            node.attachment_ids = refs

    def _commit(self, action: str) -> None:
        self.store.persist_nodes()
        self.maintenance.rebuild()
        emit("attachments:changed", {"action": action})
        emit("trash:changed", {"action": action})


def _stamp(moment) -> str:
    return moment.strftime(TIME_FMT) if moment else ""


def _new_id(taken: set) -> str:
    """`att_` + 12 位十六进制；撞了就再摇一次（1086 条里撞的概率极低，但不赌）。"""
    while True:
        candidate = "att_" + secrets.token_hex(6)
        if candidate not in taken:
            return candidate
