"""附件写操作：打开 / 定位 / 移动 / 删除 / 导入 / 改名。

安全边界（docs/08 §九）：只认 att_id 或引用串、落点必须在附件根内；后缀闸门拒
exe/bat/cmd/ps1；同文件 2 秒内重复 open 拒绝；打开前先探可读性（ACL 拒读时
startfile 会静默失败）。动盘后 persist → 重扫投影 → 广播事件。
"""
from __future__ import annotations

import logging
import os
import re
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import unquote, urlsplit

from app.core import attachment_kind, canvas_ref
from app.core.attachment import STATE_MISSING, node_folder_map, normalize_rel
from app.core.preview_link import preview_url
from app.core.tree import build_index
from app.data import attachment_canvas as canvas
from app.data.attachment_files import (move_file, place_unique, probe_readable,
                                       rewrite_canvas_cards, to_recycle_bin)
from app.data.attachment_paths import new_record, safe_name, upload_temp
from app.errors import (ATTACHMENT_NOT_FOUND, DENIED, NODE_NOT_FOUND, NOT_FOUND,
                        RATE_LIMITED, AppError, invalid_arg)
from app.events import emit

logger = logging.getLogger(__name__)


class AttachmentOps:
    def __init__(self, store, service, maintenance, options: dict | None = None):
        opts = options or {}
        self.store = store
        self.service = service
        self.maintenance = maintenance
        self.root = Path(service.root)
        self.deny = {s.lower().lstrip(".") for s in opts.get("deny_suffixes") or ()}
        self.dup = opts.get("dup") or "({n})"
        self.open_gap = float(opts.get("open_gap") or 2.0)
        # 删除落点：生产是系统回收站，测试可从 options 换成内存实现。
        # 定位钩子同理走 options 而不是加形参——这个构造函数已经贴着参数红线（self + 4）。
        self.to_bin = opts.get("to_bin") or to_recycle_bin
        self._reveal = opts.get("reveal")            # platform.reveal(path) -> bool；未注入时定位按失败处理
        self._opened: dict[str, float] = {}

    # ---------------- 打开 / 定位 ----------------
    def open(self, ref: str, in_app: bool = False) -> dict:
        """打开附件。`in_app=True` 表示调用方能自己渲染网页（内置浏览器）。

        网页 / Markdown 在软件里就地打开（file:// 与 /preview?p=），其余交系统默认程序。
        Markdown 必须过预览页：Chromium 没有 .md 渲染器；排版复用正文的 markdown.js，
        不能两套口径。判据由调用方传：后端不知道壳里有没有内置浏览器，前端一句
        typeof hostOpen 就知道，猜只会猜错一侧。
        """
        path = self._safe(ref)
        suffix = path.suffix.lower().lstrip(".")
        if suffix in self.deny:
            raise AppError(DENIED, f"出于安全考虑，不允许直接打开 .{suffix} 文件")
        if (bad := probe_readable(path)):           # ACL 拒读时 startfile 会静默失败
            raise AppError(DENIED, f"打不开这个附件：{bad}")
        self._throttle(path)
        if in_app and attachment_kind.is_page(suffix):
            return {"opened": True, "name": path.name, "web_url": _file_url(path)}
        if in_app and attachment_kind.is_markdown(suffix):
            return {"opened": True, "name": path.name, "web_url": preview_url(path)}
        _launch(path)
        return {"opened": True, "name": path.name}

    def reveal(self, ref: str) -> dict:
        path = self._safe(ref)
        if self._reveal is None or not self._reveal(path):
            raise AppError(NOT_FOUND, f"系统打不开定位窗口：{path}")
        return {"revealed": True, "name": path.name}

    def open_path(self, raw: str, in_app: bool = False) -> dict:
        """打开正文里写的本地文件（`[原文](C:\\...\\x.pdf)`）。

        **不经过附件库**：这类路径是手写在正文里的，可能在任何位置（例如
        `网络资讯/示例网页.html` 就在库根的另一个目录）。安全边界靠三条：
        必须是绝对路径、必须已存在且是文件、后缀过 deny 闸门（exe/bat/ps1 一律不碰）。

        `in_app` 的语义与 `open` 完全一致：网页给 `file://`、Markdown 给预览页地址，
        其余交系统程序。这条路径上没有 att_id，前端也无从知道后缀该谁渲染，
        所以判定仍然全部放在后端（前端只回一句「我这边有没有内置浏览器」）。
        """
        path = _abs_file(raw)
        suffix = path.suffix.lower().lstrip(".")
        if suffix in self.deny:
            raise AppError(DENIED, f"出于安全考虑，不允许直接打开 .{suffix} 文件")
        if (bad := probe_readable(path)):
            raise AppError(DENIED, f"打不开这个文件：{bad}")
        self._throttle(path)
        if in_app and attachment_kind.is_markdown(suffix):
            return {"opened": True, "name": path.name, "web_url": preview_url(path)}
        _launch(path)
        return {"opened": True, "name": path.name}

    # ---------------- 移动 / 删除 ----------------
    def move(self, att_id: str, node_id: int, mode: str = "relocate",
             from_node_id: int | None = None) -> dict:
        """relocate = 搬文件并改归属；repoint = 只改引用归属，文件原地不动。"""
        entry = self._entry(att_id)
        self._node(node_id)
        # 旧归属只认一处：node_id 优先，老记录（node_id 空）才回退 source_node_id。
        # 不能把两个都算进去——移动过的记录 source_node_id 还留着旧节点，会把旧节点上的引用误清。
        owner = entry.get("node_id") or entry.get("source_node_id")
        owners = (owner,) if owner is not None else ()
        moved = None
        if mode == "repoint":
            entry["node_id"] = node_id
        elif mode == "relocate":
            moved = self._relocate(entry, node_id)
        else:
            raise invalid_arg("mode 只能是 relocate 或 repoint")
        self._move_refs(att_id, node_id, owners, from_node_id)
        detail = {"old_rel": moved[0], "rel": moved[1]} if moved else None
        return {"id": att_id, "node_id": node_id, "mode": mode,
                **self._commit("move", detail)}

    def _move_refs(self, att_id: str, node_id: int, owners: tuple = (),
                   from_node_id: int | None = None) -> None:
        """只摘旧归属与发起层、补新归属；其它节点的引用原样保留（全清会误删别人的引用）。"""
        drop = {int(o) for o in (*owners, from_node_id) if o is not None}
        for node in self.store.nodes:
            if node.id in drop or node.id == node_id:
                refs = [a for a in (node.attachment_ids or []) if a != att_id]
                if node.id == node_id:
                    refs.append(att_id)
                node.attachment_ids = refs

    def delete(self, att_id: str) -> dict:
        """删除附件（主归属处）：文件进回收站、记录删除、其它节点的引用一并清理。

        引用处的「仅移除引用」不走到这里——前端据 is_ref 分流，直接调 attachments_remove_ref。
        返回 refs：受影响的其他节点（引用方）清单，供前端删除前确认「在哪些地方应用」。
        """
        entry = self._entry(att_id)
        old = normalize_rel(entry.get("relative_path"))
        shared = {e.get("id") for e in self.service.entries()
                  if normalize_rel(e.get("relative_path")) == old}
        shared.add(att_id)
        refs = self._reference_locations(shared)
        path = self._file(entry, required=False, skip=shared)
        if path is not None:
            try:
                self.to_bin(path)
            except OSError as exc:
                raise AppError(DENIED, f"系统回收站拒绝了该文件，没删成；原文件和记录都保留：{exc}") from exc
        self.store.raw["attachments"] = [
            e for e in self.service.entries() if e.get("id") not in shared]
        self._drop_refs(shared)
        return {"removed": sorted(shared), "recycled": path is not None,
                "refs": refs, **self._commit("delete")}

    def _reference_locations(self, ids: set) -> list[dict]:
        """收集引用了这些附件的引用方（主归属之外）：节点 `attachment_ids` + 白板画布。

        白板那一路以前漏着——画布里画了这张图，引用只写进 `.canvas` 的附件记录，
        删除时不会提示，删完白板里剩一张打不开的卡。口径与
        `AttachmentRefs.locations_of` 同源（`app/core/canvas_ref.py::ref_sources`）。
        """
        return canvas_ref.ref_sources(self.store.nodes, self.service.entries(), set(ids))

    # ---------------- 白板 .canvas ----------------
    # 实现在 attachment_canvas.py（主文件已贴 400 行红线）；这里只留同名的薄入口，
    # 调用方（handlers / 测试）不用改口径。
    def canvas_read(self, att_id: str) -> dict:
        return canvas.read(self, att_id)

    def canvas_write(self, att_id: str, content: str) -> dict:
        return canvas.write(self, att_id, content)

    def canvas_create(self, node_id: int, name: str = "") -> dict:
        return canvas.create(self, node_id, name)

    # ---------------- 导入 / 改名 ----------------
    def import_file(self, node_id: int, source: str, name: str = "",
                    move: bool = False) -> dict:
        src = Path(source).expanduser()
        if not src.is_file():
            raise invalid_arg(f"源文件不存在或不是文件：{source}")
        self._node(node_id)
        dst = place_unique(self._folder(node_id), safe_name(name or src.name),
                           src, move, self.dup)
        rel = dst.relative_to(self.root).as_posix()
        record = new_record(rel, dst.name, node_id)
        self.store.raw.setdefault("attachments", []).append(record)
        return {"id": record["id"], "name": dst.name, "rel": rel,
                **self._commit("import")}

    def import_upload(self, node_id: int, temp: str, name: str = "") -> dict:
        """浏览器拖入的文件只给字节：传输层先落临时文件，这里直接搬进节点目录。

        用 move 而不是 copy：临时文件本来就是这次上传的中间产物，再复制一遍等于
        大视频要写两次盘；跨盘时 `move_file` 自己降级成「复制 + 校验 + 删原」。
        """
        src = upload_temp(temp)
        return self.import_file(node_id, str(src), name or src.name, move=True)

    def rename(self, att_id: str, new_name: str) -> dict:
        entry = self._entry(att_id)
        clean = safe_name((new_name or "").strip())
        old = normalize_rel(entry.get("relative_path"))
        src = self._file(entry)
        if clean == src.name:
            return {"id": att_id, "name": clean, "rel": old, "old_rel": old, "changed": False}
        dst = src.parent / clean
        # Windows 不分大小写：只差大小写的「改名」原地就能改，别当「同名已存在」拒掉
        if dst.exists() and dst.resolve() != src.resolve():
            raise invalid_arg(f"同名文件已存在：{clean}")
        move_file(src, dst)
        new_rel = dst.relative_to(self.root).as_posix()
        self._rewrite(old, new_rel, clean)
        return {"id": att_id, "name": clean, "rel": new_rel, "old_rel": old,
                **self._commit("rename", {"old_rel": old, "rel": new_rel})}

    # ---------------- 内部 ----------------
    def _relocate(self, entry: dict, node_id: int) -> tuple[str, str] | None:
        """搬到新归属节点的目录；返回 (旧相对路径, 新相对路径)，原地只补归属时 None。"""
        old = normalize_rel(entry.get("relative_path"))
        src = self._file(entry)
        folder = self._folder(node_id)
        if src.parent == folder.resolve():    # 本来就在这节点的目录里：只补归属
            entry["node_id"] = node_id
            return None
        dst = folder / src.name
        # 撞名就拒绝，不静默改名：改名后 original_name 对不上，库里两条同名记录，
        # 正文裸名直接成歧义（读侧只能猜，猜错就打开别人的文件）。与 rename 同口径。
        if dst.exists() and dst.resolve() != src.resolve():
            raise invalid_arg(f"「{self._node(node_id).name}」里已有同名附件"
                              f"「{src.name}」，请先改名或换个节点")
        move_file(src, dst)
        new_rel = dst.relative_to(self.root).as_posix()
        self._rewrite(old, new_rel)
        entry["node_id"] = node_id
        return old, new_rel

    def _rewrite(self, old: str, new: str, name: str = "") -> int:
        """同一物理文件的全部记录 + 白板上指向它的卡，一起改路径。

        `file` 卡只记相对路径、不记 id（见 `docs/04-模块手册/附件系统.md` §14.3）：
        附件自己改名 / 移动后卡会悬空（缩略图空框、双击打不开、层级少一行）。
        卡这边**整条精确**换（`canvas_paths::rewrite_refs`），不改子串；
        改不进去只记日志——白板是用户内容，改不动不该挡改名本身。
        """
        changed = 0
        for entry in self.service.entries():
            if normalize_rel(entry.get("relative_path")) != old:
                continue
            entry["relative_path"] = new
            if name:
                entry["original_name"] = name
            changed += 1
        cards = rewrite_canvas_cards(self.root, self.service.entries(), {old: new})
        if cards:
            logger.info("白板附件卡补链：%s → %s，改 %d 张", old, new, cards)
        return changed

    def _drop_refs(self, ids: set) -> None:
        for node in self.store.nodes:
            node.attachment_ids = [a for a in (node.attachment_ids or []) if a not in ids]

    def _commit(self, action: str, detail: dict | None = None) -> dict:
        """落盘 → 重扫投影 → 广播；前端据 changed / audit_delta 刷新。

        `detail` 会并进事件：改名 / 移动时要带 `old_rel` / `rel`，
        **开着**的白板才能把内存里的卡一起换掉（否则下次存盘又把旧路径写回去）。
        """
        self.store.persist_nodes()
        self.maintenance.rebuild()
        emit("attachments:changed", {"action": action, **(detail or {})})
        return {"changed": True, "audit_delta": self.maintenance.summary()}

    def _entry(self, att_id: str) -> dict:
        entry = self.service.index_by_id().get((att_id or "").strip())
        if not entry:
            raise AppError(ATTACHMENT_NOT_FOUND, f"附件不存在：{att_id}")
        return entry

    def _node(self, node_id: int):
        node = build_index(self.store.nodes).get(int(node_id))
        if node is None:
            raise AppError(NODE_NOT_FOUND, f"节点不存在：{node_id}")
        return node

    def _folder(self, node_id: int) -> Path:
        parts = node_folder_map(self.store.nodes, self.dup).get(int(node_id))
        if not parts:
            raise AppError(NODE_NOT_FOUND, f"节点没有可用的附件目录：{node_id}")
        folder = self.root.joinpath(*parts)
        try:
            folder.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise AppError(DENIED, f"附件目录不可写：{folder}（{exc}）") from exc
        return folder

    def _file(self, entry: dict, required: bool = True,
              skip: set | None = None) -> Path | None:
        """动盘前的落点：按 att_id 严格解析（strict）。

        同名候选没定下来、或者那个文件已经是**另一条记录**（不在 skip 里）的正身时不给路径
        ——否则「删这条附件」会把兄弟节点的文件搬进回收站。预览/打开走 _safe，
        那里允许翻候选出来看。
        """
        path, _state = self.service.file_for(f'attachment://{entry.get("id")}', strict=True)
        if path is not None and not path.is_file():
            # 外部删/改名后缓存可能还记着它：动盘前复核，别把失效路径交给 move_file
            self.service.refresh()
            emit("attachments:changed", {"action": "missing"})
            path = None
        mine = {entry.get("id"), *(skip or ())}
        if path is not None and self._claimed_by_other(path, mine):
            path = None
        if path is None and required:
            raise AppError(ATTACHMENT_NOT_FOUND,
                           f"附件文件不可用：{entry.get('relative_path')}")
        return path

    def _claimed_by_other(self, path: Path, mine: set) -> bool:
        try:
            rel = normalize_rel(path.relative_to(self.root.resolve()).as_posix())
        except ValueError:
            return False
        return any(normalize_rel(e.get("relative_path")) == rel
                   for e in self.service.entries() if e.get("id") not in mine)

    def _safe(self, ref: str) -> Path:
        if not (ref or "").strip():
            raise invalid_arg("缺少附件引用")
        path, state = self.service.file_for(ref)
        if path is not None and not path.is_file():
            # 用户在系统里删/移了文件，服务端的存在性缓存还记着它：
            # 不清缓存就会把旧路径交给 startfile，得到 WinError 2「内部错误」。
            self.service.refresh()
            emit("attachments:changed", {"action": "missing"})
            path, state = None, STATE_MISSING
        if path is None:
            raise AppError(ATTACHMENT_NOT_FOUND, f"附件不可用（{state}）：{ref}")
        return path

    def _throttle(self, path: Path) -> None:
        key, now = str(path.resolve()).lower(), time.monotonic()
        if now - self._opened.get(key, 0.0) < self.open_gap:
            raise AppError(RATE_LIMITED, "操作太快了，请稍后再试")
        self._opened[key] = now


def _launch(path: Path) -> None:
    """交给系统默认程序。Windows 走 startfile，其他平台走系统 opener。"""
    try:
        if sys.platform == "win32":
            os.startfile(str(path))                      # noqa: S606 - 需求就是外部打开
            return
        subprocess.Popen([("open" if sys.platform == "darwin" else "xdg-open"), str(path)])
    except OSError as exc:
        raise AppError(ATTACHMENT_NOT_FOUND, f"系统打不开这个文件：{exc}") from exc


def _file_url(path: Path) -> str:
    """磁盘路径 → `file:///C:/...`，交前端喂给内置浏览器。

    自己拼字符串会在三处翻车：中文要百分号编码、空格会让地址截断、`#` 不编码
    就会被当成锚点（表现是「打开了但只显示半页」）。`as_uri()` 一次解决全部。
    """
    return path.resolve().as_uri()


_DRIVE_PATH = re.compile(r"^/[a-zA-Z]:")


def _abs_file(raw: str) -> Path:
    """正文链接里的路径 → 绝对路径 Path。

    认 `C:\\数字花园\\x.html` 与 `file:///C:/数字花园/x.html` 两种写法（正文里两种都有）。
    相对路径一律拒——不知道相对谁，猜错就是打开了另一个文件。
    """
    text = (raw or "").strip()
    if not text:
        raise invalid_arg("缺少文件路径")
    if text.lower().startswith("file://"):
        parts = urlsplit(text)
        text = unquote(parts.path)
        if parts.netloc:
            text = f"//{parts.netloc}{text}"          # file://server/share/x（UNC）
        elif _DRIVE_PATH.match(text):
            text = text[1:]                           # file:///C:/x 的 path 是 /C:/x
    path = Path(text).expanduser()
    if not path.is_absolute():
        raise invalid_arg(f"只支持绝对路径：{raw}")
    if not path.is_file():
        raise AppError(ATTACHMENT_NOT_FOUND, f"文件不存在：{raw}")
    return path.resolve()
