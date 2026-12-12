"""快捷记录域接口。只做校验 + 转发，业务规则在 service（R4）。"""

from __future__ import annotations

from app.api.dto import as_int, as_str, envelope
from app.errors import invalid_arg
from app.services.quicknote_service import QuickNoteService


class QuickNoteApi:
    def __init__(self, service: QuickNoteService):
        self.service = service

    @envelope
    def open(self, params: dict) -> dict:
        return self.service.snapshot()

    @envelope
    def templates(self, params: dict) -> dict:
        return self.service.snapshot()

    @envelope
    def submit(self, params: dict) -> dict:
        return self.service.submit(
            template_id=as_str(params, "template_id"),
            title=as_str(params, "title"),
            body=as_str(params, "body"),
            parent_id=as_int(params, "parent_id", required=False),
        )

    @envelope
    def template_save(self, params: dict) -> dict:
        template = params.get("template")
        if not isinstance(template, dict):
            raise invalid_arg("缺少模板内容")
        return self.service.save_template(template)

    @envelope
    def template_set_target(self, params: dict) -> dict:
        template_id = as_str(params, "id").strip()
        if not template_id:
            raise invalid_arg("缺少模板 id")
        return self.service.set_target(template_id, params.get("target_node_id"))

    @envelope
    def template_delete(self, params: dict) -> dict:
        template_id = as_str(params, "id").strip()
        if not template_id:
            raise invalid_arg("缺少模板 id")
        return self.service.delete_template(template_id)
