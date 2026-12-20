"""外部 agent 域接口。只做校验 + 转发，不含业务规则（R4）。

只挂在 `/agent/*` 上（见 platform/http_agent.py），不进前端 `api.js` 的调用面：
这些方法对页面没有意义，却会把「写一篇 / 导一个」暴露给任何本机进程。
"""

from __future__ import annotations

from app.api.dto import as_bool, as_int, as_list, as_str, envelope
from app.services.ingest_service import IngestService, NoteSpec, TreeQuery


class IngestApi:
    def __init__(self, service: IngestService):
        self.service = service

    @envelope
    def ping(self, params: dict) -> dict:
        return self.service.ping()

    @envelope
    def tree(self, params: dict) -> dict:
        return self.service.tree(TreeQuery(
            under=as_int(params, "under", required=False),
            path=as_str(params, "path", ""),
            depth=as_int(params, "depth", required=False) or 2,
            folders_only=as_bool(params, "folders_only", True),
        ))

    @envelope
    def note_get(self, params: dict) -> dict:
        return self.service.note_get(as_int(params, "id"))

    @envelope
    def attachments_of(self, params: dict) -> dict:
        return self.service.attachments_of(as_int(params, "id"))

    @envelope
    def trash_list(self, params: dict) -> dict:
        return self.service.trash_list()

    @envelope
    def upsert(self, params: dict) -> dict:
        return self.service.upsert(NoteSpec(
            name=as_str(params, "name"),
            content=params.get("content"),
            parent_id=as_int(params, "parent_id", required=False),
            node_type=as_str(params, "type", "note"),
            tags=tuple(as_list(params, "tags")),
            reuse=as_bool(params, "reuse", False),
        ))

    @envelope
    def attachment_import(self, params: dict) -> dict:
        return self.service.import_attachment(
            node_id=as_int(params, "node_id"),
            source=as_str(params, "source"),
            name=as_str(params, "name", ""),
        )

    @envelope
    def delete(self, params: dict) -> dict:
        return self.service.delete_node(
            node_id=as_int(params, "id"),
            dry_run=as_bool(params, "dry_run", False),
        )

    @envelope
    def detach(self, params: dict) -> dict:
        return self.service.delete_attachment(
            att_id=as_str(params, "id"),
            dry_run=as_bool(params, "dry_run", False),
        )