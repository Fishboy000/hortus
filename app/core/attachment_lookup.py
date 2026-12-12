"""附件文字链接的引用解析（纯函数，无 IO，可 100% 单测）。

正文里的 `[描述](附件引用)` 链接与 `![描述](附件引用)` 嵌入共用同一套 destination
解析。本模块只做「字符串 → 解析结果」的纯计算，磁盘 / 记录 / 节点都在参数里由调用方
（attachment_service / attachment_linker）传进来，保证可独立验证。

附件引用认 5 种写法（见 docs/07-方案 §二）：
    attachment://att_x       标准 id（最稳，App 内 / 外部改名都不断）
    att_x                    裸 id
    attachments/日常/x.jpg   v1 老路径（改名时同步改写）
    蝴蝶.jpg                  裸文件名（手写主用）
    <蝴蝶 (2).jpg>            尖括号（名字含 `)` 时用）

渲染过滤：ref 含 `/` `\\` `:` 时只放行 attachment:// / att_ / attachments/ 前缀，
其余（Windows 绝对路径、file:// 等）保持 plain span，不变成红色死链接。
"""

from __future__ import annotations

import re

from app.core.attachment import classify, normalize_rel

ATTACH_PREFIX = "attachment://"
ATTACHMENTS_PREFIX = "attachments/"

# 裸 id：att_ + 十六进制（secrets.token_hex 生成的 12 位 hex）
ATT_ID_RE = re.compile(r"^att_[0-9a-fA-F]+$")

# 渲染过滤用：含这些字符时走白名单前缀
_REF_SPECIAL = "/\\:"


def normalize_ref(ref: str) -> str:
    """统一分隔符、去首尾空白与引号、去 ./ 前缀。与前端 markdown-media.js 对齐。"""
    out = (ref or "").strip().strip("\"'")
    out = out.replace("\\", "/")
    while out.startswith("./"):
        out = out[2:]
    return out


def is_att_id(ref: str) -> bool:
    """是不是裸 att_id（att_xxxx）。不含 attachment:// 前缀。"""
    return bool(ATT_ID_RE.match(ref or ""))


def strip_att_prefix(ref: str) -> str:
    """attachment://att_x → att_x；其余原样。"""
    r = ref or ""
    return r[len(ATTACH_PREFIX):] if r.startswith(ATTACH_PREFIX) else r


def ref_form(ref: str) -> str:
    """引用写法的归类，供解析与改名改写用。

    返回 id / path / name / bracket / plain 五类。
    """
    r = normalize_ref(ref)
    if not r:
        return "plain"
    if r.startswith(ATTACH_PREFIX) or is_att_id(r):
        return "id"
    if _is_bracket(r):
        return "bracket"
    if "/" in r or "\\" in r:
        return "path"
    return "name"


def _is_bracket(r: str) -> bool:
    return r.startswith("<") and r.endswith(">") and len(r) >= 3 and bool(normalize_ref(r[1:-1]))


def renderable_ref(ref: str) -> bool:
    """渲染口径过滤：ref 不含 / \\ : 时直接放行；含这些字符时只放行白名单前缀。

    依据（方案 §二）：实测正文 13 处非 http 文本链接里 7 处是绝对路径 / file://，
    不该变成红色死链接。
    """
    r = normalize_ref(ref)
    if not r:
        return False
    if r.startswith(ATTACH_PREFIX) and is_att_id(strip_att_prefix(r)):
        return True
    if is_att_id(r):
        return True
    has_special = any(ch in r for ch in _REF_SPECIAL)
    if not has_special:
        return True
    return r.startswith(ATTACHMENTS_PREFIX)


def ref_name_index(entries: list[dict]) -> dict[str, list[dict]]:
    """{当前名 casefold → 记录列表} 缓存表。键用 casefold，命中做大小写不敏感匹配。"""
    out: dict[str, list[dict]] = {}
    for entry in entries:
        name = (entry.get("original_name") or "").strip()
        if name:
            out.setdefault(name.casefold(), []).append(entry)
    return out


def base_of(rel: str) -> str:
    """相对路径 → 文件名（空串安全）。"""
    r = (rel or "").replace("\\", "/").strip().strip("/")
    return r.rsplit("/", 1)[-1] if r else ""


def missing_result(ref: str, form: str, aid: str = "", name: str = "",
                   path: str = "") -> dict:
    """统一的「解析不到」结果形状。"""
    return {"ref": ref, "form": form, "state": "missing", "id": aid,
            "name": name, "path": path, "candidates": [], "ambiguous": False}


def resolve_ref(entries: list[dict], lookups: dict, prev_index: dict | None,
                ref: str, prefer_ids: tuple = ()) -> dict:
    """解析一条附件引用 → 结果字典（state / id / name / path / candidates）。

    解析顺序（方案 §4.1）：id → 路径 → 裸名（prefer_ids → 记录名 → by_name → 候选）。
    """
    form = ref_form(ref)
    if form == "plain":
        return missing_result(ref, form)
    index = {e.get("id"): e for e in entries if e.get("id")}

    if form == "id":
        return _resolve_id(index, lookups, prev_index, ref)
    if form == "bracket":
        inner = normalize_ref(ref[1:-1])
        sub = resolve_ref(entries, lookups, prev_index, inner, prefer_ids)
        sub["form"] = "bracket"
        sub["ref"] = ref
        return sub
    if form == "path":
        hit = _resolve_path(entries, lookups, prev_index, ref)
        if hit.get("id"):
            return hit
        # 附件被移动过：原路径失配就按 basename 再认一次（与 service.file_for 同口径）。
        # 不带 prefer_ids——路径写法不该靠「当前笔记的附件」来认，否则会落到同名的兄弟上。
        sub = _resolve_name(entries, lookups, prev_index, base_of(normalize_ref(ref)), ())
        return {**sub, "form": "path", "ref": ref} if sub.get("id") else hit
    return _resolve_name(entries, lookups, prev_index, ref, prefer_ids)


def _resolve_id(index: dict, lookups: dict, prev_index: dict | None, ref: str) -> dict:
    aid = strip_att_prefix(normalize_ref(ref))
    entry = index.get(aid)
    if not entry:
        return missing_result(ref, "id", aid=aid)
    return _from_entry(entry, lookups, prev_index, "id", ref)


def _resolve_path(entries: list[dict], lookups: dict, prev_index: dict | None,
                  ref: str) -> dict:
    # 老正文里有 `attachments/甲\\乙\\x.jpg`（转义多了一层），归一后是 `甲//乙//x.jpg`，
    # 撞不上索引里的 `甲/乙/x.jpg` → 折叠重复斜杠；path 分支不会有 `attachment://` 协议头。
    rel = re.sub(r"/{2,}", "/", normalize_ref(ref))
    if rel.startswith(ATTACHMENTS_PREFIX):
        rel = rel[len(ATTACHMENTS_PREFIX):]
    entry = _entry_by_rel(entries, rel)
    if entry:
        return _from_entry(entry, lookups, prev_index, "path", ref)
    return {"ref": ref, "form": "path", "state": "path", "id": "",
            "name": base_of(rel), "path": rel, "candidates": [], "ambiguous": False}


def _resolve_name(entries: list[dict], lookups: dict, prev_index: dict | None,
                  ref: str, prefer_ids: tuple) -> dict:
    """裸名解析：优先当前笔记附件 → 记录当前名 → by_name 唯一 → 候选。"""
    name = normalize_ref(ref)
    key = name.casefold()

    hit = _prefer_hit(entries, prefer_ids, key)
    if hit is not None:
        return _from_entry(hit, lookups, prev_index, "name", ref)

    hits = ref_name_index(entries).get(key) or []
    if len(hits) == 1:
        return _from_entry(hits[0], lookups, prev_index, "name", ref)
    if len(hits) > 1:
        return _ambiguous(ref, "name", name, [_candidate(h) for h in hits])

    return _resolve_name_on_disk(ref, name, lookups)


def _prefer_hit(entries: list[dict], prefer_ids: tuple, key: str) -> dict | None:
    """prefer_ids 里名字对上的记录（当前笔记附件优先）。"""
    index = {e.get("id"): e for e in entries if e.get("id")}
    for aid in prefer_ids:
        entry = index.get(aid)
        if entry and _entry_name(entry).casefold() == key:
            return entry
    return None


def _resolve_name_on_disk(ref: str, name: str, lookups: dict) -> dict:
    """磁盘 by_name：唯一命中 relocated，多个给候选，没有则 missing。"""
    rels = (lookups.get("by_name") or {}).get(name) or []
    if len(rels) == 1:
        return {"ref": ref, "form": "name", "state": "relocated", "id": "",
                "name": name, "path": rels[0], "candidates": [], "ambiguous": False}
    if len(rels) > 1:
        return _ambiguous(ref, "name", name,
                          [{"id": "", "name": name, "path": p} for p in rels])
    return missing_result(ref, "name", name=name)


def _entry_name(entry: dict) -> str:
    return (entry.get("original_name") or base_of(entry.get("relative_path")) or "").strip()


def _from_entry(entry: dict, lookups: dict, prev_index: dict | None,
                form: str, ref: str) -> dict:
    """记录命中后，复用 classify 的指纹愈合得出 state 与实际路径。"""
    prev = (prev_index or {}).get(entry.get("id")) or {}
    item = classify(entry, lookups, prev.get("fingerprint"))
    return {
        "ref": ref, "form": form,
        "state": item.get("state", "missing"),
        "id": entry.get("id"),
        "name": _entry_name(entry),
        "path": normalize_rel(item.get("actual") or ""),
        "candidates": item.get("candidates") or [],
        "ambiguous": item.get("state") == "ambiguous",
    }


def _ambiguous(ref: str, form: str, name: str, candidates: list[dict]) -> dict:
    return {"ref": ref, "form": form, "state": "ambiguous", "id": "",
            "name": name, "path": "", "candidates": candidates, "ambiguous": True}


def _entry_by_rel(entries: list[dict], rel: str) -> dict | None:
    for entry in entries:
        if normalize_rel(entry.get("relative_path")) == rel:
            return entry
    return None


def _candidate(entry: dict) -> dict:
    return {"id": entry.get("id"), "name": _entry_name(entry),
            "path": normalize_rel(entry.get("relative_path"))}


# ---------------- 正文扫描（镜像 markdown.js 语法） ----------------
_FENCE_RE = re.compile(r"```.*?```|~~~.*?~~~", re.S)
_INLINE_RE = re.compile(r"`[^`\n]*`")
# 图片与链接都算引用（图片嵌入也要被改名同步改写）。dest 口径与前端 markdown.js
# 对齐：图片用 [^)\s][^)]*（首字符非 )/空格、后续可含空格），链接用 [^)]+。
_IMAGE_RE = re.compile(r"!\[([^\]]*)\]\((<[^>]+>|[^)\s][^)]*)\)")
_LINK_RE = re.compile(r"\[([^\]]+)\]\((<[^>]+>|[^)]+)\)")
# 单一交替正则：finditer 天然保序，图片分支在前吃掉 ![]() 里的 []()，不重复计。
_MEDIA_RE = re.compile(
    r"!\[([^\]]*)\]\((<[^>]+>|[^)\s][^)]*)\)"
    r"|\[([^\]]+)\]\((<[^>]+>|[^)]+)\)")


def strip_code(text: str) -> str:
    """去掉围栏代码块与行内代码，口径与 linktext.strip_code 一致。"""
    if not text:
        return ""
    if "```" in text or "~~~" in text:
        text = _FENCE_RE.sub(" ", text)
    if "`" in text:
        text = _INLINE_RE.sub(" ", text)
    return text


def _unwrap_dest(raw: str) -> str:
    """剥掉 destination 的尖括号（<x> → x），与前端 markdown.js 的 dest 对齐。"""
    d = (raw or "").strip()
    if len(d) >= 2 and d.startswith("<") and d.endswith(">"):
        return d[1:-1].strip()
    return d


def scan_text_refs(text: str) -> list[tuple[str, str]]:
    """扫一篇正文里的附件引用 → [(ref, form)]，按正文出现顺序保序。尖括号剥掉归一。"""
    if not text:
        return []
    src = strip_code(text)
    out: list[tuple[str, str]] = []
    for m in _MEDIA_RE.finditer(src):
        dest = _unwrap_dest(m.group(2) if m.group(1) is not None else m.group(4))
        out.append((dest, ref_form(dest)))
    return out


def scan_texts_refs(texts: dict[int, str]) -> dict[int, list[tuple[str, str]]]:
    """多篇正文 → {node_id: [(ref, form)]}。空结果不占键。"""
    out: dict[int, list[tuple[str, str]]] = {}
    for nid, text in texts.items():
        refs = scan_text_refs(text)
        if refs:
            out[nid] = refs
    return out
