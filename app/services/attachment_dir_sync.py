"""附件目录同步：节点改名 / 移动 / 删除 / 恢复时，让磁盘目录跟着走。

`目录路径 = 节点路径`（见 docs/08 决策 2），所以路径段一律由
`core.attachment.node_folder_map` 算，和附件归属反解用的是同一张表。
同步失败（跨盘 rename 等）只记日志、返回 failed，绝不阻塞节点操作——
记录留在旧路径，下一次对账会把它标成 relocated，由用户认领。
"""

from __future__ import annotations

import logging
from pathlib import Path

from app.core.attachment import node_folder_map, normalize_rel
from app.data.attachment_files import (
    archive_meta,
    archive_tree,
    drop_archive_meta,
    find_archive,
    move_tree,
    rewrite_canvas_cards,
)
from app.events import emit

logger = logging.getLogger(__name__)


class AttachmentDirSync:
    def __init__(self, store, root, options: dict | None = None, on_changed=None):
        opts = options or {}
        self.store = store
        self.root = Path(root)
        self.archive_dir = opts.get("archive_dir") or ".trash"
        self.dup = opts.get("dup") or "({n})"
        self.on_changed = on_changed

    def parts_of(self, node_id: int) -> tuple[str, ...]:
        """节点当前应有的目录段链（含同名节点的 (2) 后缀）。"""
        return node_folder_map(self.store.nodes, self.dup).get(int(node_id), ())

    def sync(self, old_parts, new_parts, note_map: dict[str, str] | None = None) -> dict:
        """把旧目录搬到新路径，并把记录里的 relative_path 一起对齐。

        `note_map` 是节点改名 / 移动后笔记路径的变化表（旧完整路径小写 → 新路径），
        只用来补白板里的引用卡（见 `_rewrite_canvases`），与目录搬家互不依赖。
        """
        old, new = tuple(old_parts), tuple(new_parts)
        if not old:
            # 根层节点没有附件目录可搬，但改名会让整棵树的笔记路径变，
            # 画布里的引用卡还是要补（见 _rewrite_canvases）。
            cards = self._rewrite_canvases(old, new, note_map) if note_map else 0
            if cards:
                self._notify("dir_sync", {"action": "relinked", "moved": 0,
                                          "cards": cards, "old": "", "new": ""})
            return {"changed": bool(cards), "action": "relinked", "cards": cards}
        if old == new:
            return {"changed": False, "action": "none"}
        src = self.root.joinpath(*old)
        if not src.is_dir():
            return {"changed": False, "action": "absent", "old": "/".join(old)}
        try:
            action, mapping = move_tree(src, self.root.joinpath(*new))
        except OSError as exc:                       # 跨盘：留原样，交给对账认领
            logger.warning("附件目录同步失败（记录保留旧路径）：%s", exc)
            return {"changed": False, "action": "failed", "error": str(exc)}
        moved = self._realign(old, new, mapping)
        cards = self._rewrite_canvases(old, new, note_map)
        self._notify("dir_sync", {"action": action, "moved": moved, "cards": cards,
                                  "old": "/".join(old), "new": "/".join(new)})
        return {"changed": True, "action": action, "moved": moved, "cards": cards,
                "new": "/".join(new)}

    def _rewrite_canvases(self, old: tuple[str, ...], new: tuple[str, ...],
                          note_map: dict[str, str] | None = None,
                          extra: dict[str, str] | None = None) -> int:
        """节点改名 / 移动后，把白板 `file` 卡里的旧路径换成新路径。

        画布里的 `file` 卡存的是**相对路径**：笔记是 `<父目录链>/名字.md`、
        附件是 `<节点目录链>/文件`。节点一动这两类路径就过期——白板层级少一行、
        双击打不开，用户只能把卡删了重拖。正文的 `[[链接]]` 有改名同步，这是缺的那一半。

        两类各走一条：附件卡按**目录前缀**换（整段目录一起搬），笔记卡按
        `note_map` 精确换（笔记在父目录、不在自己的附件目录里）。

        ⚠️ 只覆盖「节点动了」这一半；**附件自己改名 / 移动**不走这里（节点没动），
        那条路由 `AttachmentOps::_rewrite` 直接调同一个 data 助手。
        """
        mapping = dict(note_map or {})
        mapping.update(extra or {})          # extra 的键由调用方保证已小写
        prefixes = {"/".join(old): "/".join(new)} if old and new else {}
        if not mapping and not prefixes:
            return 0
        cards = rewrite_canvas_cards(self.root, self.store.raw.get("attachments") or [],
                                     mapping, prefixes)
        if cards:
            logger.info("白板引用补链：%s → %s，改 %d 张卡",
                        "/".join(old), "/".join(new), cards)
        return cards

    def archive(self, parts, node_id: int | None = None) -> dict:
        """删除节点：附件目录移进 `<root>/<archive_dir>/`，不做物理删除。"""
        parts = tuple(parts)
        if not parts:
            return {"changed": False, "action": "none"}
        try:
            rel = archive_tree(self.root, self.archive_dir, parts, node_id)
        except OSError as exc:
            logger.warning("归档附件目录失败（不阻断删除）：%s", exc)
            return {"changed": False, "action": "failed", "error": str(exc)}
        if rel:
            self._notify("archive", {"path": rel})
        return {"changed": bool(rel), "action": "archived" if rel else "absent",
                "path": rel}

    def restore(self, node_id: int) -> dict:
        """从回收站恢复节点：把当初归档走的附件目录搬回它现在该在的位置。

        只搬「目标位置当前没有目录」的那份——原位已经有目录说明同名节点又建了
        新附件，覆盖别人等于删数据，宁可让这份归档继续躺在 `.trash` 里。
        """
        parts = self.parts_of(node_id)
        if not parts:
            return {"changed": False, "action": "none"}
        dst = self.root.joinpath(*parts)
        if dst.is_dir():
            return {"changed": False, "action": "occupied", "path": "/".join(parts)}
        src = find_archive(self.root, self.archive_dir, parts, node_id)
        if src is None:
            return {"changed": False, "action": "absent"}
        old = tuple(str(p) for p in (archive_meta(src).get("parts") or parts))
        try:
            action, mapping = move_tree(src, dst)
        except OSError as exc:                       # 跨盘：留在归档里，不阻断节点恢复
            logger.warning("恢复附件目录失败（节点已恢复）：%s", exc)
            return {"changed": False, "action": "failed", "error": str(exc)}
        drop_archive_meta(dst)
        moved = self._realign(old, parts, mapping)
        # 白板可能也在这批归档里：它自己也搬了位置，卡里的旧路径同样要补
        # （重名被 unique 化的情况靠整条表，其余靠目录前缀）。
        cards = self._rewrite_canvases(old, parts, None,
                                       self._restore_mapping(old, parts, mapping))
        self._notify("restore", {"action": action, "moved": moved, "cards": cards,
                                 "old": "/".join(old), "new": "/".join(parts)})
        return {"changed": True, "action": action, "moved": moved, "cards": cards,
                "path": "/".join(parts)}

    def _restore_mapping(self, old: tuple[str, ...], new: tuple[str, ...],
                         mapping: dict[str, str] | None) -> dict[str, str]:
        """恢复时白板卡的整条对照：重名被 unique 化的文件走这张表，其余由前缀兜。"""
        head, target = "/".join(old), "/".join(new)
        return {f"{head}/{k}".lower(): f"{target}/{v}" for k, v in (mapping or {}).items()}

    def _realign(self, old: tuple[str, ...], new: tuple[str, ...],
                 mapping: dict[str, str] | None = None) -> int:
        """记录按实际搬家结果改路径（软件自己搬的，不需要对账猜）。

        mapping 来自合并搬移：目标目录已存在时重名文件会被加 `(2)`，
        没有这张表就会把记录指到一个不存在的名字上。
        """
        prefix = "/".join(old)
        target = "/".join(new)
        head = prefix + "/"
        moved = 0
        for entry in self.store.raw.get("attachments") or []:
            if not isinstance(entry, dict):
                continue
            rel = normalize_rel(entry.get("relative_path"))
            if not rel.startswith(head):
                continue
            tail = (mapping or {}).get(rel[len(head):], rel[len(head):])
            entry["relative_path"] = f"{target}/{tail}"
            moved += 1
        if moved:
            self.store.persist_nodes()
        return moved

    def _notify(self, action: str, detail: dict) -> None:
        """重扫投影（可选回调）并广播；重扫失败不阻断节点操作。"""
        if self.on_changed:
            try:
                self.on_changed()
            except Exception as exc:                 # noqa: BLE001 - 目录已动，失败只记日志
                logger.warning("附件重扫失败（不阻断节点操作）：%s", exc)
        emit("attachments:changed", {"action": action, **detail})
