"""音乐模块纯口径：后缀白名单、稳定 id、曲库清洗。无 IO、无第三方库，便于单测。

稳定 id 用「相对路径」的 sha1 前 16 位：目录重扫不换 id，歌单引用不失效；
同一首歌挪进/挪出扫描目录后回来仍是同一个身份。绝对路径不进 id——换盘/搬库
会全变。排序统一在后端做，前端不重算同一份口径（与 stats 一致）。
"""

from __future__ import annotations

import hashlib
import re

# 扫描白名单：给 tinytag 面子，能读出标签的常见格式都收进来。
# 其中 .wma / .aiff 浏览器解不了，收进曲库但标 playable=False，前端不再假装能播。
AUDIO_SUFFIXES = (".mp3", ".flac", ".m4a", ".aac", ".ogg", ".oga",
                  ".opus", ".wav", ".wma", ".aiff", ".aif", ".mp4", ".webm")
# Chromium / WebView2 媒体栈真正能解码的容器（WMA、AIFF 不在内）。
BROWSER_PLAYABLE = (".mp3", ".flac", ".m4a", ".aac", ".ogg", ".oga",
                    ".opus", ".wav", ".mp4", ".webm")

VERSION = 1
MAX_TRACKS = 20000
MAX_PLAYLISTS = 500
MAX_NAME = 80
MAX_SEARCH_LIMIT = 50
# 在线页的搜索记录：一行胶囊刚好排得开，多存没用还占地方。
HISTORY_MAX = 8
# 入库文件名：歌在前还是歌手在前。两种都只影响新下载的文件名，不改已有文件。
NAME_FORMATS = ("artist-title", "title-artist")
# 设置项白名单：写接口只认这几个键，其余参数原样丢掉。
SETTING_KEYS = ("download_dir", "search_limit", "name_format")

# 收藏歌单是内置的默认歌单：固定 id/名字，永远置顶且不可改名/删除。
# 收藏歌曲＝把曲目 id 放进这个歌单，从而复用歌单的全部读写与引用重映射逻辑。
FAVORITE_ID = "favorites"
FAVORITE_NAME = "收藏"


def clean_settings(raw) -> dict:
    """音乐参数：下载位置 / 每页搜索条数 / 入库命名。坏值一律回落默认。

    下载位置为空表示「跟随第一个曲库目录」——老库没有这一项，行为不变。
    """
    src = raw if isinstance(raw, dict) else {}
    try:
        limit = int(src.get("search_limit") or 20)
    except (TypeError, ValueError):
        limit = 20
    fmt = str(src.get("name_format") or "")
    return {
        "download_dir": str(src.get("download_dir") or "").strip()[:400],
        "search_limit": max(5, min(limit, MAX_SEARCH_LIMIT)),
        "name_format": fmt if fmt in NAME_FORMATS else "artist-title",
    }


def suffix_ok(name: str) -> bool:
    return name.lower().endswith(AUDIO_SUFFIXES)


def playable(name: str) -> bool:
    """浏览器能不能直接解码。只影响播放与前端提示，不影响是否收录进曲库。"""
    return name.lower().endswith(BROWSER_PLAYABLE)


def stable_id(rel_path: str) -> str:
    r"""相对路径 → 稳定 16 位十六进制 id。统一正斜杠，避免 \ / 差异产生两个身份。"""
    norm = re.sub(r"\\", "/", rel_path).strip().lower()
    return hashlib.sha1(norm.encode("utf-8")).hexdigest()[:16]


def _text(value) -> str:
    return str(value or "")[:MAX_NAME]


def _num(value, cast) -> float | int:
    """坏值 / 空值归零，负数是非法时长或大小，一并夹到 0。"""
    try:
        return max(cast(value), 0)
    except (TypeError, ValueError):
        return 0


def clean_track(raw: dict) -> dict | None:
    """清洗一条曲目：id / dir / rel / title / artist / album / duration / size 只留安全类型。

    dir 是扫描根目录（绝对路径），rel 是相对它的路径；播放时 dir/rel 拼回真实文件，
    并校验拼出的路径仍落在登记的目录内。id 只由 rel 派生，换盘不失效。

    mtime 记文件修改时间，给增量扫描判断「这行还能不能复用」；playable 表示浏览器
    能不能直接解码（wma/aiff 能入库但不标可播）。
    """
    if not isinstance(raw, dict):
        return None
    rel = str(raw.get("rel") or "")             # 路径不截断
    ident = _text(raw.get("id"))
    directory = str(raw.get("dir") or "")
    if not rel or not ident or not directory:
        return None
    return {
        "id": ident,
        "dir": directory,
        "rel": rel,
        "title": _text(raw.get("title")),
        "artist": _text(raw.get("artist")),
        "album": _text(raw.get("album")),
        "duration": round(float(_num(raw.get("duration"), float)), 1),
        "size": int(_num(raw.get("size"), int)),
        "mtime": round(float(_num(raw.get("mtime"), float)), 3),
        # playable 是派生值，不采信存档里的旧值：白名单以后增减格式时，
        # 老索引必须跟着新口径走，否则「改了规则但老行永远不生效」。
        "playable": playable(rel),
    }


def dedup_ids(items, limit: int = MAX_TRACKS) -> list[str]:
    """曲目 id 去重保序，超上限截断。"""
    result: list[str] = []
    for item in items or []:
        value = str(item)
        if value and value not in result:
            result.append(value)
            if len(result) >= limit:
                break
    return result


def clean_playlist(raw: dict) -> dict | None:
    """歌单：id + name + 去重的曲目 id 列表，保序，最多 MAX_TRACKS 条。"""
    if not isinstance(raw, dict):
        return None
    ident = _text(raw.get("id"))
    name = str(raw.get("name") or "").strip()[:MAX_NAME]
    if not ident or not name:
        return None
    return {"id": ident, "name": name, "tracks": dedup_ids(raw.get("tracks"))}


def favorite_playlist(tracks=None) -> dict:
    """内置收藏歌单的空壳（id 固定、名字固定），曲目列表可指定。"""
    return {"id": FAVORITE_ID, "name": FAVORITE_NAME,
            "tracks": dedup_ids(tracks)}


def ensure_favorite(playlists: list[dict]) -> list[dict]:
    """收藏歌单置顶且必定存在：旧库没有就补一条空的，已有则规整名字、去重。

    只保留一条收藏歌单（同 id 的重复项丢弃）；其余歌单顺序保持不变。
    """
    favorite = None
    rest: list[dict] = []
    for item in playlists or []:
        if item.get("id") == FAVORITE_ID:
            if favorite is None:
                favorite = favorite_playlist(item.get("tracks"))
        else:
            rest.append(item)
    return [favorite or favorite_playlist()] + rest


def _bad_stem(stem: str) -> bool:
    """文件名本体是否非法：空/点目录/超长/斜杠与 Windows 保留字符/控制字符。"""
    if not stem or stem in (".", "..") or len(stem) > MAX_NAME:
        return True
    return (any(c in stem for c in '\\/:*?"<>|')
            or any(ord(c) < 32 for c in stem))


def rename_rel(rel: str, new_stem: str) -> str | None:
    """给曲目的相对路径换新文件名（同目录、保留原扩展名）。非法名返回 None。

    只允许改文件名本身：拒绝斜杠/反斜杠（防挪出扫描根）、盘符与 Windows 非法
    字符、控制字符、纯空白、点目录。这样改名不可能越界或覆盖目录结构。
    """
    stem = str(new_stem or "").strip()
    if _bad_stem(stem):
        return None
    old = str(rel or "").replace("\\", "/")
    name = old.rsplit("/", 1)[-1]
    dot = name.rfind(".")
    ext = name[dot:] if dot > 0 else ""
    parent = old[:len(old) - len(name)]
    return parent + stem + ext


def remap_refs(playlists: list[dict], old_id: str, new_id: str) -> list[dict]:
    """曲目改名后 id 变了：把所有歌单里指向旧 id 的引用换成新 id，去重保序。"""
    out: list[dict] = []
    for item in playlists or []:
        refs = [new_id if t == old_id else t for t in item.get("tracks") or []]
        updated = dict(item)
        updated["tracks"] = dedup_ids(refs)
        out.append(updated)
    return out


def clean_history(raw) -> list[str]:
    """搜索记录：去掉空白与重复（保留首次出现），最多 HISTORY_MAX 条。

    这条数据是可丢的，坏值一律当空——不能因为一个手改过的 history 让整个
    music.json 读不出来（那会连曲库一起丢）。
    """
    if not isinstance(raw, list):
        return []
    out: list[str] = []
    for item in raw:
        word = str(item or "").strip()[:MAX_NAME]
        if word and word not in out:
            out.append(word)
        if len(out) >= HISTORY_MAX:
            break
    return out


def default_data() -> dict:
    return {"version": VERSION, "dirs": [], "tracks": [],
            "playlists": [favorite_playlist()], "online_playlists": [],
            "online_tracks": {}, "settings": clean_settings({}), "history": []}


def sort_tracks(tracks: list[dict]) -> list[dict]:
    """按 歌手 / 专辑 / 标题 排，空值沉底，大小写不敏感。"""
    def key(t: dict):
        return ((t.get("artist") or "\uffff").lower(),
                (t.get("album") or "\uffff").lower(),
                (t.get("title") or t.get("rel") or "").lower())
    return sorted(tracks, key=key)


def folder_options(tracks: list[dict]) -> list[dict]:
    """从曲库推导可导入的文件夹：扫描根 + 每级相对子目录，各带曲目数。

    prefix 是相对扫描根的正斜杠目录前缀，空串表示该根目录本身；只统计真实
    存在的层级，不凭空造空文件夹。返回按 (根, 前缀) 排序，供前端直接列。
    """
    counts: dict[tuple[str, str], int] = {}
    for item in tracks:
        directory = str(item.get("dir") or "")
        rel = str(item.get("rel") or "").replace("\\", "/")
        parent = rel.rsplit("/", 1)[0] if "/" in rel else ""
        levels = [""]                       # 根目录本身
        prefix = ""
        for part in (p for p in parent.split("/") if p):
            prefix = prefix + "/" + part if prefix else part
            levels.append(prefix)
        for level in levels:
            key = (directory, level)
            counts[key] = counts.get(key, 0) + 1
    out = [{"dir": d, "prefix": p, "count": n}
           for (d, p), n in counts.items()]
    out.sort(key=lambda f: (f["dir"], f["prefix"]))
    return out


def _rel_in_folder(rel: str, prefix: str) -> bool:
    """相对路径是否落在 prefix 下（含自身与子目录）；prefix 空 = 全部。"""
    if not prefix:
        return True
    return rel == prefix or rel.startswith(prefix + "/")


def folder_track_ids(tracks: list[dict], directory: str, prefix: str) -> list[str]:
    """落在某文件夹下（含子目录）的曲目 id，保序去重；prefix 空 = 整个根。"""
    wanted = str(prefix or "").replace("\\", "/").strip("/")
    root = str(directory or "")
    found: list[str] = []
    for item in tracks:
        if (item.get("dir") or "") != root:
            continue
        rel = str(item.get("rel") or "").replace("\\", "/")
        if not _rel_in_folder(rel, wanted):
            continue
        ident = item.get("id")
        if ident and ident not in found:
            found.append(ident)
    return found
