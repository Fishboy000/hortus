"""备份与快照接口。只做转发（R4），盘点与写入规则全在 BackupService。"""

from __future__ import annotations

from app.api.dto import as_bool, as_str, envelope
from app.services.backup_service import BackupService


class BackupApi:
    def __init__(self, service: BackupService):
        self.service = service

    @envelope
    def stats(self, params: dict) -> dict:
        return self.service.stats()

    @envelope
    def records(self, params: dict) -> dict:
        return self.service.records()

    @envelope
    def open_dir(self, params: dict) -> dict:
        return self.service.open_dir()

    @envelope
    def create(self, params: dict) -> dict:
        return self.service.create(as_str(params, "kind", "core"))

    @envelope
    def delete(self, params: dict) -> dict:
        return self.service.delete(as_str(params, "name"),
                                   as_bool(params, "cascade"))

    @envelope
    def fold(self, params: dict) -> dict:
        return self.service.fold(as_str(params, "name"))

    @envelope
    def restore(self, params: dict) -> dict:
        return self.service.restore(as_str(params, "name"))

    @envelope
    def import_live(self, params: dict) -> dict:
        return self.service.import_live(as_str(params, "name"))

    @envelope
    def snapshots(self, params: dict) -> dict:
        return self.service.snapshots()

    @envelope
    def inspect_snapshot(self, params: dict) -> dict:
        return self.service.inspect_snapshot(as_str(params, "stamp"))

    @envelope
    def restore_snapshot(self, params: dict) -> dict:
        return self.service.restore_snapshot(as_str(params, "stamp"))
