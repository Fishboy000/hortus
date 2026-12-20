"""曲目文件的磁盘侧：改名、删除、在文件管理器里定位、播放路径解析。

从 MusicService 拆出来（那边已贴 400 行红线）。本模块只管「碰文件」与随后的索引
同步，不碰歌单业务规则；所有路径都必须落在登记的扫描目录内，越界一律拒绝。

改名顺序固定：先校验全部前置 → 改磁盘名 → 写索引；写索引失败把文件改回去，
不留「索引指向旧名、磁盘是新名」的半截状态。
"""

from __future__ import annotations

from pathlib import Path

from app.core.music_rules import (MAX_NAME, remap_refs, rename_rel,
                                  stable_id)
from app.errors import AppError, NOT_FOUND, invalid_arg


class MusicFiles:
    def __init__(self, store, reveal=None):
        self.store = store
        self.reveal = reveal                     # platform.reveal(path) -> bool

    # ---------------- 路径安全 ----------------
    @staticmethod
    def safe_path(data: dict, track: dict) -> Path | None:
        """按曲目记录拼绝对路径，校验仍落在登记目录内（含符号链接越界）。"""
        root = track.get("dir") or ""
        if root not in data["dirs"]:
            return None
        try:
            base = Path(root).resolve()
            target = (Path(root) / track["rel"]).resolve()
            target.relative_to(base)
        except (ValueError, OSError):
            return None
        return target if target.is_file() else None

    def stream_path(self, ident: str) -> Path | None:
        """按曲目 id 找绝对路径，并校验仍落在登记的目录内。越界返回 None。"""
        data = self.store.read()
        track = next((t for t in data["tracks"] if t["id"] == ident), None)
        if track is None:
            return None
        return self.safe_path(data, track)

    # ---------------- 改名 ----------------
    def _plan_rename(self, ident: str, new_name: str):
        """校验并算出 (track, rel, source, target)；任一前置不成立就抛错。"""
        data = self.store.read()
        track = next((t for t in data["tracks"] if t["id"] == ident), None)
        if track is None:
            raise AppError(NOT_FOUND, f"曲目不存在：{ident}")
        rel = rename_rel(track["rel"], new_name)
        if rel is None:
            raise invalid_arg("文件名不合法（不能含 \\ / : * ? \" < > |）")
        source = self.safe_path(data, track)
        if source is None:
            raise AppError(NOT_FOUND, "曲目文件不在登记的目录内")
        target = source.with_name(rel.rsplit("/", 1)[-1])
        if target.exists():
            raise invalid_arg("同名文件已存在，换个名字")
        return track, rel, source, target

    @staticmethod
    def _move(source: Path, target: Path) -> None:
        try:
            source.rename(target)
        except OSError as exc:
            raise AppError(500, f"文件改名失败：{exc}") from exc

    def rename(self, params: dict) -> dict:
        """改曲目文件名：磁盘 rename + 曲库 rel/id/title + 歌单引用一起改。

        id 由 rel 派生，故改名必换 id；歌单里的旧引用必须同步重映射，否则断链。
        """
        ident = str(params.get("id") or "")
        new_name = str(params.get("name") or "")
        track, rel, source, target = self._plan_rename(ident, new_name)
        new_id = stable_id(rel)
        self._move(source, target)
        try:
            with self.store.transaction() as fresh:
                row = next((t for t in fresh["tracks"] if t["id"] == ident), None)
                if row is None:                  # 期间被删了：文件改回去，别留孤儿
                    raise AppError(NOT_FOUND, f"曲目不存在：{ident}")
                row.update({"id": new_id, "rel": rel,
                            "title": new_name.strip()[:MAX_NAME]})
                fresh["playlists"] = remap_refs(fresh["playlists"], ident, new_id)
                playlists = fresh["playlists"]
                updated = dict(row)
        except Exception:
            target.rename(source)                # 索引写失败，文件回滚
            raise
        return {"track": updated, "id": new_id, "playlists": playlists}

    # ---------------- 删除 ----------------
    @staticmethod
    def _remove_file(source: Path | None) -> bool:
        """删磁盘文件：不在登记目录里（None）不算失败，只返回 False。"""
        if source is None:
            return False
        try:
            source.unlink()
        except OSError as exc:
            raise AppError(500, f"文件删除失败：{exc}") from exc
        return True

    def delete(self, params: dict) -> dict:
        """删曲目：删磁盘文件 + 摘曲库 + 摘所有歌单引用。

        文件必须仍落在登记的目录内才删（越界一律不碰）；文件已不在（用户手动删过
        或目录已取消登记）不算失败，索引照样清理，返回 file_removed=False。
        文件删除失败直接抛错且不写索引，避免「索引没了、文件还在」的假成功，
        下次重扫会把文件重新收回来。
        """
        ident = str(params.get("id") or "")
        data = self.store.read()
        track = next((t for t in data["tracks"] if t["id"] == ident), None)
        if track is None:
            raise AppError(NOT_FOUND, f"曲目不存在：{ident}")
        removed = self._remove_file(self.safe_path(data, track))
        with self.store.transaction() as fresh:
            fresh["tracks"] = [t for t in fresh["tracks"] if t["id"] != ident]
            fresh["playlists"] = [
                {**p, "tracks": [x for x in p.get("tracks") or [] if x != ident]}
                for p in fresh["playlists"]
            ]
            playlists, count = fresh["playlists"], len(fresh["tracks"])
        return {"id": ident, "file_removed": removed,
                "playlists": playlists, "tracks": count}

    # ---------------- 定位 ----------------
    def show(self, params: dict) -> dict:
        """在文件管理器里选中曲目文件：越界与缺席一律拒绝。"""
        ident = str(params.get("id") or "")
        data = self.store.read()
        track = next((t for t in data["tracks"] if t["id"] == ident), None)
        if track is None:
            raise AppError(NOT_FOUND, f"曲目不存在：{ident}")
        source = self.safe_path(data, track)
        if source is None:
            raise AppError(NOT_FOUND, "文件已不在登记目录里，可能被手动删除或移走了")
        if self.reveal is None or not self.reveal(source):
            raise AppError(NOT_FOUND, "文件管理器没能打开这个位置")
        return {"id": ident, "name": source.name}
