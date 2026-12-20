"""音乐域的扁平 API 方法（给 Api 继承）。无状态，纯转发。"""

from __future__ import annotations


class MusicCalls:
    def music_settings(self, params: dict | None = None) -> dict:
        return self._music.settings(params or {})

    def music_settings_save(self, params: dict | None = None) -> dict:
        return self._music.settings_save(params or {})

    def music_history(self, params: dict | None = None) -> dict:
        return self._music.history(params or {})

    def music_history_save(self, params: dict | None = None) -> dict:
        return self._music.history_save(params or {})

    def music_pick_dir(self, params: dict | None = None) -> dict:
        return self._music.pick_dir(params or {})

    def music_online_search(self, params: dict | None = None) -> dict:
        return self._music.online_search(params or {})

    def music_online_import(self, params: dict | None = None) -> dict:
        return self._music.online_import(params or {})

    def music_online_playlist_search(self, params: dict | None = None) -> dict:
        return self._music.online_playlist_search(params or {})

    def music_online_playlist_detail(self, params: dict | None = None) -> dict:
        return self._music.online_playlist_detail(params or {})

    def music_online_playlist_pin(self, params: dict | None = None) -> dict:
        return self._music.online_playlist_pin(params or {})

    def music_online_playlist_unpin(self, params: dict | None = None) -> dict:
        return self._music.online_playlist_unpin(params or {})

    def music_online_playlist_rename(self, params: dict | None = None) -> dict:
        return self._music.online_playlist_rename(params or {})

    def music_online_playlist_refresh(self, params: dict | None = None) -> dict:
        return self._music.online_playlist_refresh(params or {})

    def music_dirs(self, params: dict | None = None) -> dict:
        return self._music.dirs(params or {})

    def music_add_dir(self, params: dict | None = None) -> dict:
        return self._music.add_dir(params or {})

    def music_remove_dir(self, params: dict | None = None) -> dict:
        return self._music.remove_dir(params or {})

    def music_rescan(self, params: dict | None = None) -> dict:
        return self._music.rescan(params or {})

    def music_scan_status(self, params: dict | None = None) -> dict:
        return self._music.scan_status()

    def music_tracks(self, params: dict | None = None) -> dict:
        return self._music.tracks(params or {})

    def music_folders(self, params: dict | None = None) -> dict:
        return self._music.folders(params or {})

    def music_track_rename(self, params: dict | None = None) -> dict:
        return self._music.track_rename(params or {})

    def music_track_delete(self, params: dict | None = None) -> dict:
        return self._music.track_delete(params or {})

    def music_track_reveal(self, params: dict | None = None) -> dict:
        return self._music.track_reveal(params or {})

    def music_favorites(self, params: dict | None = None) -> dict:
        return self._music.favorites(params or {})

    def music_favorite_set(self, params: dict | None = None) -> dict:
        return self._music.favorite_set(params or {})

    def music_playlists(self, params: dict | None = None) -> dict:
        return self._music.playlists(params or {})

    def music_playlist_create(self, params: dict | None = None) -> dict:
        return self._music.playlist_create(params or {})

    def music_playlist_rename(self, params: dict | None = None) -> dict:
        return self._music.playlist_rename(params or {})

    def music_playlist_delete(self, params: dict | None = None) -> dict:
        return self._music.playlist_delete(params or {})

    def music_playlist_add(self, params: dict | None = None) -> dict:
        return self._music.playlist_add(params or {})

    def music_playlist_import_folder(self, params: dict | None = None) -> dict:
        return self._music.playlist_import_folder(params or {})

    def music_playlist_remove(self, params: dict | None = None) -> dict:
        return self._music.playlist_remove(params or {})

    def music_playlist_reorder(self, params: dict | None = None) -> dict:
        return self._music.playlist_reorder(params or {})

    def music_playlist_detail(self, params: dict | None = None) -> dict:
        return self._music.playlist_detail(params or {})
