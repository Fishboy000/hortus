"""附件、标签、回收站：API 方法按域拆在这里，Api 只负责拼装。

没有 import、没有状态——每个方法只把参数交给对应 handler，统一信封由 handler 返回。
"""

from __future__ import annotations


class LibraryCalls:
    # ---------------- 附件 ----------------
    def attachments_of(self, params: dict | None = None) -> dict:
        return self._att.of_node(params or {})

    def attachments_resolve(self, params: dict | None = None) -> dict:
        return self._att.resolve(params or {})

    def attachments_counts(self, params: dict | None = None) -> dict:
        return self._att.count_map(params or {})

    def attachments_list(self, params: dict | None = None) -> dict:
        return self._att.list_all(params or {})

    def attachments_audit(self, params: dict | None = None) -> dict:
        return self._att.audit(params or {})

    def attachments_rebuild(self, params: dict | None = None) -> dict:
        return self._att.rebuild(params or {})

    def attachments_apply(self, params: dict | None = None) -> dict:
        return self._att.apply(params or {})

    def attachments_open(self, params: dict | None = None) -> dict:
        return self._att.open(params or {})

    def open_path(self, params: dict | None = None) -> dict:
        return self._att.open_path(params or {})

    def attachments_reveal(self, params: dict | None = None) -> dict:
        return self._att.reveal(params or {})

    def attachments_move(self, params: dict | None = None) -> dict:
        return self._att.move(params or {})

    def attachments_move_many(self, params: dict | None = None) -> dict:
        return self._att.move_many(params or {})

    def attachments_rehang(self, params: dict | None = None) -> dict:
        return self._att.rehang(params or {})

    def attachments_add_ref(self, params: dict | None = None) -> dict:
        return self._att.add_ref(params or {})

    def attachments_remove_ref(self, params: dict | None = None) -> dict:
        return self._att.remove_ref(params or {})

    def attachments_references(self, params: dict | None = None) -> dict:
        return self._att.references(params or {})

    def attachments_delete(self, params: dict | None = None) -> dict:
        return self._att.delete(params or {})

    def attachments_canvas_read(self, params: dict | None = None) -> dict:
        return self._att.canvas_read(params or {})

    def attachments_canvas_write(self, params: dict | None = None) -> dict:
        return self._att.canvas_write(params or {})

    def attachments_canvas_create(self, params: dict | None = None) -> dict:
        return self._att.canvas_create(params or {})

    def attachments_import(self, params: dict | None = None) -> dict:
        return self._att.import_file(params or {})

    def attachments_import_upload(self, params: dict | None = None) -> dict:
        return self._att.import_upload(params or {})

    def attachments_rename(self, params: dict | None = None) -> dict:
        return self._att.rename(params or {})

    # 附件文字链接（[]()）三件套。handler 早就写好了，但这一层忘接——前端
    # call('attachments_resolve_many') 一直打到不存在的端点，水合静默失败，
    # 于是所有 []() 链接点击都提示「还没解析出来」，改名预览也拿不到清单。
    def attachments_resolve_many(self, params: dict | None = None) -> dict:
        return self._att.resolve_many(params or {})

    def attachments_text_refs(self, params: dict | None = None) -> dict:
        return self._att.text_refs(params or {})

    def attachments_rename_preview(self, params: dict | None = None) -> dict:
        return self._att.rename_preview(params or {})

    # ---------------- 媒体压缩（web/ext/compress 那一页） ----------------
    def media_scan(self, params: dict | None = None) -> dict:
        return self._media.scan(params or {})

    def media_detail(self, params: dict | None = None) -> dict:
        return self._media.detail(params or {})

    def media_compress(self, params: dict | None = None) -> dict:
        return self._media.run(params or {})

    # 后台两步式：发起任务只回 job_id，页面轮询 media_job 取进度与结果。
    def media_scan_start(self, params: dict | None = None) -> dict:
        return self._media.scan_start(params or {})

    def media_compress_start(self, params: dict | None = None) -> dict:
        return self._media.compress_start(params or {})

    def media_adopt_start(self, params: dict | None = None) -> dict:
        return self._media.adopt_start(params or {})

    def media_reveal_copy(self, params: dict | None = None) -> dict:
        return self._media.reveal_copy(params or {})

    def media_job(self, params: dict | None = None) -> dict:
        return self._media.job(params or {})

    # ---------------- 标签 ----------------
    def tags_tree(self, params: dict | None = None) -> dict:
        return self._tags.tree(params or {})

    def tags_filter(self, params: dict | None = None) -> dict:
        return self._tags.filter(params or {})

    def tags_counts(self, params: dict | None = None) -> dict:
        return self._tags.counts(params or {})

    def tags_rename(self, params: dict | None = None) -> dict:
        return self._tags.rename(params or {})

    def tags_delete(self, params: dict | None = None) -> dict:
        return self._tags.delete(params or {})

    def tags_delete_many(self, params: dict | None = None) -> dict:
        return self._tags.delete_many(params or {})

    # ---------------- 回收站 ----------------
    # 入参 index 是 list 返回的列表下标，不是节点 id（旧数据里 id 会重复）
    def trash_list(self, params: dict | None = None) -> dict:
        return self._trash.list(params or {})

    def trash_detail(self, params: dict | None = None) -> dict:
        return self._trash.detail(params or {})

    def trash_restore(self, params: dict | None = None) -> dict:
        return self._trash.restore(params or {})

    def trash_purge(self, params: dict | None = None) -> dict:
        return self._trash.purge(params or {})

    def trash_empty(self, params: dict | None = None) -> dict:
        return self._trash.empty(params or {})

    # 附件回收站：条目身份用系统回收站里 $I 的文件名（key），不用下标——
    # 两次点击之间回收站可能被资源管理器改动，下标会指到别的东西上。
    def trash_attachment_restore(self, params: dict | None = None) -> dict:
        return self._trash.attachment_restore(params or {})

    def trash_attachment_purge(self, params: dict | None = None) -> dict:
        return self._trash.attachment_purge(params or {})

    def trash_attachment_empty(self, params: dict | None = None) -> dict:
        return self._trash.attachment_empty(params or {})
