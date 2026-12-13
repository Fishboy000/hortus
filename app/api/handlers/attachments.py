"""附件域接口。只做校验 + 转发，不含业务规则（R4）。

读侧在 AttachmentService，写操作在 AttachmentOps，索引维护在 AttachmentMaintenance。
"""

from __future__ import annotations

from app.api.dto import as_int, as_list, as_str, envelope
from app.api.handlers import attachment_batch
from app.core import attachment_kind
from app.core.attachment import STATE_MISSING
from app.errors import invalid_arg
from app.services.attachment_service import AttachmentService


class AttachmentsApi:
    def __init__(self, service: AttachmentService, ops=None, deps=None):
        self.service = service
        self.ops = ops
        self.maintenance = deps.get("maintenance") if deps else None
        self.refs = deps.get("refs") if deps else None
        self.linker = deps.get("linker") if deps else None
        self.undo = deps.get("undo") if deps else None

    @envelope
    def of_node(self, params: dict) -> dict:
        return {"items": self.service.node_attachments(as_int(params, "id"))}

    @envelope
    def resolve(self, params: dict) -> dict:
        ref = as_str(params, "ref")
        path, state = self.service.file_for(ref)
        if path is not None and not path.is_file():
            # 外部删/改名后缓存可能还记着它：这条是「点开前」的最后一道复核
            self.service.refresh()
            path, state = None, STATE_MISSING
        result = {"ref": ref, "state": state, "exists": path is not None,
                  "name": path.name if path else ""}
        # 附件文字链接（[]()）：补 id / suffix / candidates，供前端二次打开与水合
        if self.linker is not None:
            node_id = as_int(params, "node_id", required=False)
            detail = self.linker.resolve(ref, node_id, strict=False)
            result.update({
                "id": detail.get("id", ""),
                "suffix": (detail.get("name") or "").rsplit(".", 1)[-1].lower(),
                "candidates": detail.get("candidates", []),
                "ambiguous": detail.get("ambiguous", False),
            })
        return result

    @envelope
    def resolve_many(self, params: dict) -> dict:
        refs = as_list(params, "refs")
        node_id = as_int(params, "node_id", required=False)
        return self._need(self.linker, "附件链接解析").resolve_many(refs, node_id)

    @envelope
    def text_refs(self, params: dict) -> dict:
        return {"items": self._need(self.linker, "附件链接解析").text_refs(as_str(params, "id"))}

    @envelope
    def rename_preview(self, params: dict) -> dict:
        return self._need(self.linker, "附件链接解析").preview_rename(
            as_str(params, "id"), as_str(params, "name"))

    @envelope
    def count_map(self, params: dict) -> dict:
        """树徽标数据源：{node_id: 附件数}。total 是全库条数（含无归属记录）。"""
        return {"counts": self.service.count_map(), "total": self.service.total()}

    @envelope
    def list_all(self, params: dict) -> dict:
        node_id = as_int(params, "id", required=False)
        kind = as_str(params, "kind")
        if kind and kind not in (*attachment_kind.KINDS, attachment_kind.ALL):
            raise invalid_arg(f"未知的类型筛选：{kind}")
        return self.service.search_all(node_id, bool(params.get("recursive")),
                                       as_str(params, "keyword"), kind)

    @envelope
    def audit(self, params: dict) -> dict:
        return self.service.audit(only_problems=bool(params.get("only_problems", True)))

    @envelope
    def rebuild(self, params: dict) -> dict:
        return self._need(self.maintenance, "索引重建").rebuild()

    @envelope
    def apply(self, params: dict) -> dict:
        proposals = params.get("proposals") or []
        if not isinstance(proposals, list):
            raise invalid_arg("proposals 必须是数组")
        return self._need(self.maintenance, "提案应用").apply(proposals)

    @envelope
    def open(self, params: dict) -> dict:
        # in_app：调用方能不能自己渲染网页（窗口模式才有内置浏览器）。
        # 缺省 False = 老调用方 / 无窗口模式，网页仍交系统默认浏览器。
        return self._need(self.ops, "打开附件").open(
            as_str(params, "ref"), bool(params.get("in_app")))

    @envelope
    def open_path(self, params: dict) -> dict:
        # in_app 同 open：Markdown 在内置浏览器里过预览页渲染，其余交系统程序。
        return self._need(self.ops, "打开文件").open_path(
            as_str(params, "path"), bool(params.get("in_app")))

    @envelope
    def reveal(self, params: dict) -> dict:
        return self._need(self.ops, "定位附件").reveal(as_str(params, "ref"))

    @envelope
    def move(self, params: dict) -> dict:
        return attachment_batch.move_one(self, params)

    @envelope
    def move_many(self, params: dict) -> dict:
        return attachment_batch.move_many(self, params)

    @envelope
    def rehang(self, params: dict) -> dict:
        return attachment_batch.rehang_one(self, params)

    @envelope
    def add_ref(self, params: dict) -> dict:
        return self._need(self.refs, "添加附件引用").add(
            as_str(params, "id"), as_int(params, "node_id"))

    @envelope
    def remove_ref(self, params: dict) -> dict:
        return self._need(self.refs, "移除附件引用").remove(
            as_str(params, "id"), as_int(params, "node_id"))

    @envelope
    def references(self, params: dict) -> dict:
        return {"items": self._need(self.refs, "附件引用查询").locations_of(as_str(params, "id"))}

    @envelope
    def delete(self, params: dict) -> dict:
        return self._need(self.ops, "删除附件").delete(as_str(params, "id"))

    @envelope
    def canvas_read(self, params: dict) -> dict:
        return self._need(self.ops, "读取白板").canvas_read(as_str(params, "id"))

    @envelope
    def canvas_write(self, params: dict) -> dict:
        return self._need(self.ops, "保存白板").canvas_write(
            as_str(params, "id"), as_str(params, "content"))

    @envelope
    def canvas_create(self, params: dict) -> dict:
        return self._need(self.ops, "新建白板").canvas_create(
            as_int(params, "node_id"), as_str(params, "name"))

    @envelope
    def import_file(self, params: dict) -> dict:
        return self._need(self.ops, "导入附件").import_file(
            as_int(params, "node_id"), as_str(params, "source"))

    @envelope
    def import_upload(self, params: dict) -> dict:
        return self._need(self.ops, "导入附件").import_upload(
            as_int(params, "node_id"), as_str(params, "temp"), as_str(params, "name"))

    @envelope
    def rename(self, params: dict) -> dict:
        att_id = as_str(params, "id")
        new_name = as_str(params, "name")
        # 旧名由 service.index_by_id() 取（不动 attachment_ops 的改名逻辑）
        entry = self.service.index_by_id().get(att_id)
        old_name = entry.get("original_name", "") if entry else ""
        result = self._need(self.ops, "重命名附件").rename(att_id, new_name)
        # 同步正文引用（默认开）：改名成功后扫描 → 改写严格命中的引用。
        # 名字要用**落盘的那个**（ops 会消毒：`a:b.jpg` 存成 `a_b.jpg`、`x.jpg.` 去掉尾点），
        # 拿请求原文去改写会把正文写成磁盘上不存在的名字——改完就是一片「附件不存在」。
        final_name = result.get("name") or new_name.strip()
        if result.get("changed") and self.linker is not None and params.get("sync") is not False:
            sync = self.linker.apply_sync(att_id, old_name, final_name)
            result["sync"] = sync
        return result

    @staticmethod
    def _need(part, what: str):
        if part is None:
            raise invalid_arg(f"{what}未装配（附件写操作不可用）")
        return part
