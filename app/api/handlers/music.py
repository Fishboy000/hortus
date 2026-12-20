"""音乐域接口：拓展页 music 的所有 POST /api/music_* 落点。

R4：只校验入参与转发，业务规则在 services/music_service.py。
"""

from __future__ import annotations

from app.api.dto import envelope
from app.errors import NOT_IMPLEMENTED, AppError


class MusicApi:
    def __init__(self, service, online=None, folder_picker=None):
        self._service = service
        self._online = online            # 在线源未装时为 None，接口直接报不可用
        self._folder_picker = folder_picker   # 系统「选择文件夹」，由 bootstrap 注入

    def _online_service(self):
        if self._online is None:
            raise AppError(NOT_IMPLEMENTED, "在线音源未启用")
        return self._online

    @envelope
    def settings(self, params: dict | None = None) -> dict:
        return self._service.settings()

    @envelope
    def settings_save(self, params: dict) -> dict:
        return self._service.save_settings(params)

    @envelope
    def history(self, params: dict | None = None) -> dict:
        return self._service.history()

    @envelope
    def history_save(self, params: dict) -> dict:
        return self._service.save_history(params)

    @envelope
    def pick_dir(self, params: dict) -> dict:
        """弹系统「选择文件夹」，起点优先在曲库所在的目录树。

        对话框会把这条请求挂到用户点完为止，所以 bridge 对这它不持整库锁。
        """
        if self._folder_picker is None:
            return {"path": "", "cancel": True}
        initial = self._service.pick_initial(str(params.get("initial") or ""))
        path = self._folder_picker(
            str(params.get("title") or "选择下载位置"), initial)
        return {"path": path or "", "cancel": not bool(path)}

    @envelope
    def online_search(self, params: dict) -> dict:
        return self._online_service().search(params)

    @envelope
    def online_import(self, params: dict) -> dict:
        return self._online_service().import_track(params)

    @envelope
    def online_playlist_search(self, params: dict) -> dict:
        return self._online_service().search_playlists(params)

    @envelope
    def online_playlist_detail(self, params: dict) -> dict:
        return self._online_service().playlist_detail(params)

    @envelope
    def online_playlist_pin(self, params: dict) -> dict:
        return self._online_service().pin_playlist(params)

    @envelope
    def online_playlist_unpin(self, params: dict) -> dict:
        return self._online_service().unpin_playlist(params)

    @envelope
    def online_playlist_rename(self, params: dict) -> dict:
        return self._online_service().rename_playlist(params)

    @envelope
    def online_playlist_refresh(self, params: dict) -> dict:
        return self._online_service().refresh_playlist(params)

    @envelope
    def dirs(self, params: dict | None = None) -> dict:
        return self._service.dirs()

    @envelope
    def add_dir(self, params: dict) -> dict:
        return self._service.add_dir(params)

    @envelope
    def remove_dir(self, params: dict) -> dict:
        return self._service.remove_dir(params)

    @envelope
    def rescan(self, params: dict | None = None) -> dict:
        return self._service.rescan(params)

    @envelope
    def scan_status(self, params: dict | None = None) -> dict:
        return self._service.scan_status()

    @envelope
    def tracks(self, params: dict | None = None) -> dict:
        return self._service.tracks(params)

    @envelope
    def folders(self, params: dict | None = None) -> dict:
        return self._service.music_folders(params)

    @envelope
    def track_rename(self, params: dict) -> dict:
        return self._service.track_rename(params)

    @envelope
    def track_delete(self, params: dict) -> dict:
        return self._service.track_delete(params)

    @envelope
    def track_reveal(self, params: dict) -> dict:
        return self._service.track_reveal(params)

    @envelope
    def favorites(self, params: dict | None = None) -> dict:
        return self._service.favorites(params)

    @envelope
    def favorite_set(self, params: dict) -> dict:
        return self._service.favorite_set(params)

    @envelope
    def playlists(self, params: dict | None = None) -> dict:
        return self._service.playlists()

    @envelope
    def playlist_create(self, params: dict) -> dict:
        return self._service.playlist_create(params)

    @envelope
    def playlist_rename(self, params: dict) -> dict:
        return self._service.playlist_rename(params)

    @envelope
    def playlist_delete(self, params: dict) -> dict:
        return self._service.playlist_delete(params)

    @envelope
    def playlist_add(self, params: dict) -> dict:
        return self._service.playlist_add(params)

    @envelope
    def playlist_import_folder(self, params: dict) -> dict:
        return self._service.playlist_import_folder(params)

    @envelope
    def playlist_remove(self, params: dict) -> dict:
        return self._service.playlist_remove(params)

    @envelope
    def playlist_reorder(self, params: dict) -> dict:
        return self._service.playlist_reorder(params)

    @envelope
    def playlist_detail(self, params: dict) -> dict:
        return self._service.playlist_detail(params)
