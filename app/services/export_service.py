"""节点 / 附件导出：一次只导用户选中的那几项，不递归子树。

口径（2026-12-09 用户调整）：
- 普通节点导出成 `目标目录/<节点名>.md`，内容就是该节点正文；
- 附件导出就是复制原件，文件名保持原文件名；
- 多选节点 / 附件时逐项写进同一个目标目录，重名追加 (2)/(3)；
- 不提供范围 / 正文 / 附件勾选，目录由系统选择器决定；
- 加密正文锁定态直接报错（单文件导出不能悄悄写一个空 .md），批量时该项跳过。
"""

from __future__ import annotations

import logging
import os
import uuid
from pathlib import Path

from app.config import CONFIG
from app.core.export_names import safe_name, unique_path
from app.data.filecopy import copy_any
from app.errors import AppError, invalid_arg

logger = logging.getLogger(__name__)


class ExportService:
    """只读导出：只往用户选的目标目录写字，不改库、不删附件。"""

    def __init__(self, nodes, contents, attachments, options=None):
        self.nodes = nodes
        self.contents = contents
        self.attachments = attachments
        opts = options or {}
        self.encryption = opts.get("encryption")
        self.default_dir = Path(opts.get("default_dir") or CONFIG["export_dir"])

    # ---------------- 普通节点 ----------------
    def export_nodes(self, node_ids, dest: str) -> dict:
        ids = [item for item in (node_ids or []) if item not in (None, "")]
        if not ids:
            raise invalid_arg("没有选中要导出的节点")
        target_dir = self._dest_dir(dest)
        files: list[dict] = []
        skipped: list[dict] = []
        for raw_id in ids:
            node = self._node(raw_id, skipped)
            if node is None:
                continue
            try:
                text = self._node_text(node)
            except AppError as exc:
                skipped.append({"id": raw_id, "name": node.name, "reason": exc.message})
                continue
            path = self._unique_file(target_dir, f"{safe_name(node.name, f'节点-{node.id}')}.md")
            try:
                self._write_text(path, text)
            except OSError as exc:
                skipped.append({"id": node.id, "name": node.name,
                                "reason": f"写文件失败：{exc}"})
                continue
            files.append({"id": node.id, "name": node.name, "path": str(path)})
        return self._result(target_dir, files, skipped)

    def _node(self, raw_id, skipped: list):
        try:
            return self.nodes.get(int(raw_id))
        except Exception as exc:                   # noqa: BLE001 - 单项失效不挡整批
            skipped.append({"id": raw_id, "name": "", "reason": str(exc)})
            return None

    def _node_text(self, node) -> str:
        text, cipher = self.contents.get_record(node.id)
        if cipher:
            if not self._can_decrypt():
                raise invalid_arg(f"「{node.name}」的正文已加密并锁定，请先解锁主密码")
            try:
                text = self.encryption.decrypt(text)
            except Exception as exc:               # noqa: BLE001 - 坏密文不能导出
                raise invalid_arg(f"「{node.name}」的正文解密失败") from exc
        if not text.strip():
            raise invalid_arg(f"「{node.name}」没有正文可导出")
        return text

    # ---------------- 附件 ----------------
    def export_attachments(self, attachment_ids, dest: str) -> dict:
        ids = [item for item in (attachment_ids or []) if item not in (None, "")]
        if not ids:
            raise invalid_arg("没有选中要导出的附件")
        target_dir = self._dest_dir(dest)
        files: list[dict] = []
        skipped: list[dict] = []
        for aid in ids:
            path, state = self.attachments.file_for(aid, strict=True)
            if path is None or not path.is_file():
                skipped.append({"id": aid, "name": "", "reason": f"附件不可用（{state}）"})
                continue
            target = self._unique_file(target_dir,
                                       safe_name(path.name, f"附件-{aid}"))
            try:
                copy_any(path, target)          # 共享存储上 copy2 的元数据会被拒，copy_any 退回只拷字节
            except OSError as exc:
                skipped.append({"id": aid, "name": path.name,
                                "reason": f"复制失败：{exc}"})
                continue
            files.append({"id": aid, "name": path.name, "path": str(target)})
        return self._result(target_dir, files, skipped)

    # ---------------- 公共 ----------------
    def _result(self, target_dir: Path, files: list, skipped: list) -> dict:
        return {
            "path": str(target_dir), "count": len(files),
            "files": files, "skipped": skipped,
            "files_text": [item["path"] for item in files],
        }

    def _dest_dir(self, dest: str) -> Path:
        raw = (dest or "").strip()
        if not raw:
            raise invalid_arg("请选择导出位置")
        target = Path(raw).expanduser()
        if not target.is_absolute():
            raise invalid_arg("导出位置必须是绝对路径")
        try:
            target = target.resolve()
            target.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise invalid_arg(f"导出位置不可用：{exc}") from exc
        if not target.is_dir():
            raise invalid_arg("导出位置不是文件夹")
        return target

    @staticmethod
    def _unique_file(target_dir: Path, name: str) -> Path:
        return unique_path(target_dir / name, lambda item: item.exists())

    @staticmethod
    def _write_text(path: Path, text: str) -> None:
        tmp = path.with_name(f".{path.name}.tmp-{uuid.uuid4().hex[:8]}")
        try:
            tmp.write_text(text, encoding="utf-8", newline="\n")
            os.replace(tmp, path)
        finally:
            if tmp.exists():
                tmp.unlink()

    def _can_decrypt(self) -> bool:
        return bool(self.encryption and self.encryption.unlocked())

    @staticmethod
    def open_dir(path: str) -> dict:
        target = Path(path).expanduser().resolve()
        if not target.is_dir():
            raise invalid_arg("导出目录不存在")
        if os.name == "nt":
            os.startfile(str(target))                 # noqa: S606 - 需求就是打开目录
        else:
            import subprocess
            opener = "open" if os.uname().sysname == "Darwin" else "xdg-open"
            subprocess.Popen([opener, str(target)])
        return {"path": str(target)}
