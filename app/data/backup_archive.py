"""核心备份包的格式定义与只读校验。

写入侧在 BackupService._write_zip；读取侧在这里。manifest 自带 bytes + sha256，
任何一项对不上就整包拒绝，绝不部分写入。只按固定文件名读取，不按压缩包内的路径落盘，
天然没有 zip-slip 面。
"""

from __future__ import annotations

import hashlib
import json
import zipfile
from pathlib import Path

from app.core.models import Node
from app.errors import STORE_FAILED, AppError, invalid_arg

CORE_NAMES = ("garden.json", "node_contents.json")
# 可选核心文件：新备份会带上，旧备份没有也必须能恢复（否则手里已有的包全废）。
# 恢复时按包里的清单装回；包里没有就保持现有文件不动。
# startpage.json 是起始页的图标盘 / 收藏夹 / 壁纸参数——纯用户手写的入口数据，
# 丢了只能一个个重加，所以和正文同级备份。壁纸原件（data/wallpapers，单张几十 MB）
# 不进包，包里只留 wallpaper.file 这个文件名。
# browser_history.json 是内置浏览器的访问历史（含 30 天 / 200 条的裁剪口径）：
# 用户换机或回滚时，这正是「上次看到哪」的线索，所以跟起始页同级进包，原件不另存。
OPTIONAL_NAMES = ("wander_config.json", "startpage.json", "browser_history.json")
MANIFEST_NAME = "manifest.json"
MANIFEST_VERSION = 1
MAX_CHAIN = 100                             # 沿 base 最多走几跳；防成环 / 病态长链
RESTORE_MAX_BYTES = 256 * 1024 * 1024       # 核心 JSON 远小于此；挡住解压炸弹


def read_core_backup(target: Path) -> dict:
    """在内存里解出并校验核心备份，返回 {文件名: JSON 文档}。"""
    try:
        with zipfile.ZipFile(target) as zf:
            docs = _read_docs(zf)
    except AppError:
        raise
    except Exception as exc:                # noqa: BLE001 - 外部文件，任何解包异常都按损坏处理
        # 加密包抛 RuntimeError、Deflate64/ZSTD 等不支持的压缩法抛 NotImplementedError、
        # 截断数据还可能抛 zlib.error/EOFError。这些都不该变成 500「服务内部错误」。
        raise AppError(STORE_FAILED, "备份无法读取：文件已损坏或格式不受支持") from exc
    garden = docs["garden.json"]
    _check_garden(garden)
    if not isinstance(docs["node_contents.json"], dict):
        raise AppError(STORE_FAILED, "node_contents.json 结构不对")
    _check_optional(docs)
    return docs


def validate_core_docs(docs: dict) -> None:
    """核心两份 JSON 必须能直接喂给 Node.from_dict 与正文缓存。"""
    _check_garden(docs["garden.json"])
    if not isinstance(docs["node_contents.json"], dict):
        raise AppError(STORE_FAILED, "node_contents.json 结构不对")
    _check_optional(docs)


def _check_optional(docs: dict) -> None:
    """可选文件若在包里，形状必须能被读回；有问题就整包拒绝。"""
    for name in OPTIONAL_NAMES:
        if name in docs:
            problem = optional_problem(name, docs[name])
            if problem:
                raise AppError(STORE_FAILED, problem)


def optional_problem(name: str, doc: object) -> str:
    """可选文件的问题描述；空串表示可以进包、也可以装回。

    写包侧（backup_snapshot.optional_core_files）与恢复侧共用同一把尺：写的时候
    按它跳过坏文件，恢复时按它拒绝坏包。两边若各写一套，就会出现「备份成功、
    恢复永远失败」的包——比不备份更糟。
    """
    if not isinstance(doc, dict):
        return f"{name} 结构不对"
    if name == "browser_history.json":
        # 只挡「entries 写成对象 / inputs 写成字符串」这类装回去就读不了的情况；
        # 单条内容不在这里验（那是业务校验），裁剪在服务层每次写入时做。
        for key, kind in (("entries", list), ("inputs", list)):
            if key in doc and not isinstance(doc[key], kind):
                return f"{name} 的 {key} 结构不对"
        return ""
    if name != "startpage.json":
        return ""
    # 起始页三块的形状：挡住「apps 写成对象」「wallpaper 写成字符串」这类
    # 装回去就剩一片空白的情况。单条图标 / 收藏的内容不在这里验，那是业务校验。
    for key, kind in (("wallpaper", dict), ("apps", list), ("bookmarks", list)):
        if key in doc and not isinstance(doc[key], kind):
            return f"startpage.json 的 {key} 结构不对"
    return ""


def _check_garden(garden: object) -> None:
    """nodes 列表的形状必须能喂给 Node.from_dict，否则装上去树根本打不开。"""
    if not isinstance(garden, dict) or not isinstance(garden.get("nodes"), list):
        raise AppError(STORE_FAILED, "garden.json 结构不对，缺少 nodes 列表")
    for node in garden["nodes"]:
        if not isinstance(node, dict):
            raise AppError(STORE_FAILED, "garden.json 里有无法识别的节点条目")
        # 只验 id 不够：parent_id 写成字符串、attachment_ids 写成数字同样能过，
        # 但装进库后任何读树的请求都会 500。直接按真正消费方的构造器试一遍。
        try:
            Node.from_dict(node)
        except (KeyError, TypeError, ValueError, OverflowError) as exc:
            raise AppError(STORE_FAILED, "garden.json 里有节点无法解析") from exc


def _read_docs(zf: zipfile.ZipFile) -> dict:
    manifest = _load_manifest(zf)
    by_name = _manifest_files(manifest)
    names = set(zf.namelist())
    wanted = list(CORE_NAMES) + [n for n in OPTIONAL_NAMES if n in by_name]
    return {name: _read_member(zf, name, by_name[name], names) for name in wanted}


def _load_manifest(zf: zipfile.ZipFile) -> dict:
    if MANIFEST_NAME not in zf.namelist():
        raise AppError(STORE_FAILED, "备份缺少 manifest.json，无法校验")
    try:
        manifest = json.loads(zf.read(MANIFEST_NAME).decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise AppError(STORE_FAILED, f"manifest.json 无法解析：{exc}") from exc
    if not isinstance(manifest, dict) or manifest.get("version") != MANIFEST_VERSION:
        raise AppError(STORE_FAILED, "备份版本不受支持")
    if manifest.get("kind") != "core":
        raise invalid_arg("只有核心备份可以恢复到 v2")
    return manifest


def _manifest_files(manifest: dict) -> dict:
    entries = manifest.get("files")
    if not isinstance(entries, list):
        raise AppError(STORE_FAILED, "manifest.json 缺少文件清单")
    by_name = {}
    for entry in entries:
        if not isinstance(entry, dict) or not isinstance(entry.get("name"), str):
            raise AppError(STORE_FAILED, "manifest.json 文件清单格式不对")
        by_name[entry["name"]] = entry
    if not set(CORE_NAMES) <= set(by_name) <= set(CORE_NAMES) | set(OPTIONAL_NAMES):
        raise AppError(STORE_FAILED, "备份清单与核心文件不匹配")
    return by_name


def _read_member(zf: zipfile.ZipFile, name: str, entry: dict, names: set) -> object:
    if name not in names:
        raise AppError(STORE_FAILED, f"备份里缺少 {name}")
    info = zf.getinfo(name)
    expected = entry.get("bytes")
    if not isinstance(expected, int) or info.file_size != expected:
        raise AppError(STORE_FAILED, f"{name} 大小与清单不符")
    if info.file_size > RESTORE_MAX_BYTES:
        raise AppError(STORE_FAILED, f"{name} 体积异常，拒绝恢复")
    raw = zf.read(name)
    if hashlib.sha256(raw).hexdigest() != entry.get("sha256"):
        raise AppError(STORE_FAILED, f"{name} 校验失败，备份可能损坏")
    try:
        return json.loads(raw.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise AppError(STORE_FAILED, f"{name} 不是合法 JSON：{exc}") from exc
