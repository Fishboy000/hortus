"""搜索域与标签域接口。只做校验 + 转发。"""

from __future__ import annotations

from app.api.dto import as_list, as_str, envelope
from app.errors import invalid_arg
from app.services.search_service import SearchService
from app.services.tag_service import TagService


class SearchApi:
    def __init__(self, service: SearchService, snippet_len: int = 80):
        self.service = service
        self.snippet_len = snippet_len

    @envelope
    def query(self, params: dict) -> list[dict]:
        return self.service.query(
            as_str(params, "q"),
            limit=int(params.get("limit") or 50),
            snippet_len=self.snippet_len,
        )


class TagsApi:
    def __init__(self, service: TagService):
        self.service = service

    @envelope
    def tree(self, params: dict) -> list[dict]:
        return self.service.tree()

    @envelope
    def filter(self, params: dict) -> dict:
        selected = [str(t) for t in as_list(params, "tags")]
        ids = self.service.filter_ids(selected)
        return {"ids": ids, "count": len(ids)}

    @envelope
    def counts(self, params: dict) -> dict:
        return self.service.counts()

    @envelope
    def rename(self, params: dict) -> dict:
        return self.service.rename(
            as_str(params, "from"),
            as_str(params, "to"),
            merge=bool(params.get("merge")),
        )

    @envelope
    def delete(self, params: dict) -> dict:
        return self.service.delete(as_str(params, "path"))

    @envelope
    def delete_many(self, params: dict) -> dict:
        raw = as_list(params, "paths")
        if not all(isinstance(p, str) for p in raw):
            raise invalid_arg("paths 必须是字符串数组")
        return self.service.delete_many(raw)
