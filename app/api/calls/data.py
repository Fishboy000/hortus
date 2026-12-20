"""备份、节点内容历史、漫游、加密：API 方法按域拆在这里，Api 只负责拼装。

没有 import、没有状态——每个方法只把参数交给对应 handler，统一信封由 handler 返回。
"""

from __future__ import annotations


class DataCalls:
    # ---------------- 备份与快照 ----------------
    def backup_stats(self, params: dict | None = None) -> dict:
        return self._backup.stats(params or {})

    def backup_records(self, params: dict | None = None) -> dict:
        return self._backup.records(params or {})

    def backup_open_dir(self, params: dict | None = None) -> dict:
        return self._backup.open_dir(params or {})

    def backup_create(self, params: dict | None = None) -> dict:
        return self._backup.create(params or {})

    def backup_delete(self, params: dict | None = None) -> dict:
        return self._backup.delete(params or {})

    def backup_fold(self, params: dict | None = None) -> dict:
        return self._backup.fold(params or {})

    def backup_restore(self, params: dict | None = None) -> dict:
        return self._backup.restore(params or {})

    def backup_import(self, params: dict | None = None) -> dict:
        return self._backup.import_live(params or {})

    def backup_snapshots(self, params: dict | None = None) -> dict:
        return self._backup.snapshots({})

    def backup_snapshot_inspect(self, params: dict | None = None) -> dict:
        return self._backup.inspect_snapshot(params or {})

    def backup_snapshot_restore(self, params: dict | None = None) -> dict:
        return self._backup.restore_snapshot(params or {})

    # ---------------- 节点内容历史 ----------------
    def history_stats(self, params: dict | None = None) -> dict:
        return self._history.stats(params or {})

    def history_nodes(self, params: dict | None = None) -> dict:
        return self._history.nodes(params or {})

    def history_versions(self, params: dict | None = None) -> dict:
        return self._history.versions(params or {})

    def history_content(self, params: dict | None = None) -> dict:
        return self._history.content(params or {})

    def history_flush(self, params: dict | None = None) -> dict:
        return self._history.flush(params or {})

    def history_restore(self, params: dict | None = None) -> dict:
        return self._history.restore(params or {})

    def history_delete(self, params: dict | None = None) -> dict:
        return self._history.delete(params or {})

    def history_clear(self, params: dict | None = None) -> dict:
        return self._history.clear(params or {})

    # ---------------- 随机漫游 ----------------
    # 候选与历史都在 Python 侧算：正文在 node_contents.json，前端拿不到也不需要拿
    def wander_next(self, params: dict | None = None) -> dict:
        return self._wander.next(params or {})

    def wander_scope(self, params: dict | None = None) -> dict:
        return self._wander.scope(params or {})

    def wander_scope_set(self, params: dict | None = None) -> dict:
        return self._wander.scope_set(params or {})

    # ---------------- 加密（整库主密码） ----------------
    # 主密码只在 Python 侧校验；前端只拿得到状态，拿不到密钥
    def encryption_status(self, params: dict | None = None) -> dict:
        return self._encryption.status(params or {})

    def encryption_setup(self, params: dict | None = None) -> dict:
        return self._encryption.setup(params or {})

    def encryption_unlock(self, params: dict | None = None) -> dict:
        return self._encryption.unlock(params or {})

    def encryption_unlock_recovery(self, params: dict | None = None) -> dict:
        return self._encryption.unlock_recovery(params or {})

    def encryption_reset(self, params: dict | None = None) -> dict:
        return self._encryption.reset(params or {})

    def encryption_new_recovery(self, params: dict | None = None) -> dict:
        return self._encryption.new_recovery(params or {})

    def encryption_discard_unused(self, params: dict | None = None) -> dict:
        return self._encryption.discard_unused(params or {})

    def encryption_set_hint(self, params: dict | None = None) -> dict:
        return self._encryption.set_hint(params or {})

    def encryption_lock(self, params: dict | None = None) -> dict:
        return self._encryption.lock(params or {})

    def encryption_change(self, params: dict | None = None) -> dict:
        return self._encryption.change(params or {})

    def encryption_encrypt_node(self, params: dict | None = None) -> dict:
        return self._encryption.encrypt_node(params or {})

    def encryption_decrypt_node(self, params: dict | None = None) -> dict:
        return self._encryption.decrypt_node(params or {})
