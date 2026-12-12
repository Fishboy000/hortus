"""附件改名时改写正文引用的纯函数（无 IO，可单测）。

从 `app/services/attachment_linker.py` 拆出来：那个文件已经贴着 300 行红线，
而这里全是「字符串进、字符串出」的活，放在 core 层更合适（与 lookup 同层）。

认四种可见写法（id 形式不动）：
    蝴蝶.jpg                 裸名
    <蝴蝶 (2).jpg>           尖括号（名字含 `)` 时用）
    attachments/日常/x.jpg   v1 老路径
    ./attachments/x.jpg      同上（normalize_ref 会去 ./）

两条「实际用法」口径：
  - **大小写**：Windows 文件系统不分大小写，正文里写 `华游蛇.JPEG`、记录是 `.jpeg`
    也要算同一条引用，否则改名后这条没人管、直接断。
  - **目录过期**：移动附件不改正文（靠读侧 basename 兜底），之后再改名时，路径写法
    的目录段与文件名**两段都旧了**。这里按文件名认出来，顺手把整条路径改成真实位置。
    同名歧义在 linker 的预览里已整体跳过，走到改写时文件名是唯一的。
"""

from __future__ import annotations

from app.core.attachment import base_name, normalize_rel
from app.core.attachment_lookup import (ATTACH_PREFIX, _FENCE_RE, _IMAGE_RE,
                                        _INLINE_RE, _LINK_RE, base_of, normalize_ref,
                                        ref_form)


def entry_name(entry: dict) -> str:
    """记录当前显示用的名字（original_name 优先，退回落盘文件名）。"""
    return (entry.get("original_name") or base_name(entry.get("relative_path")) or "").strip()


def id_is(ref: str, att_id: str) -> bool:
    """ref 是不是指向 att_id 的 id 形式（含 / 不含前缀）。"""
    r = ref or ""
    if r.startswith(ATTACH_PREFIX):
        return r[len(ATTACH_PREFIX):] == att_id
    return r == att_id


def ref_matches(ref: str, form: str, entry: dict, loose: bool = True) -> bool:
    """一条引用是否严格指向**这条记录**（entry 是改名前的快照）。

    loose：路径写法的目录段对不上时，是否再按文件名认一次（附件被移动过的老正文）。
    库里存在同名附件时不能松开——否则会把「另一个同名文件」的引用算到这条头上。
    """
    if form == "id":
        return id_is(ref, entry.get("id"))
    if form in ("name", "bracket"):
        return name_is(ref, form, entry_name(entry))
    if form == "path":
        rel = normalize_rel(entry.get("relative_path"))
        norm = normalize_ref(ref)
        if same_path(norm, rel):
            return True
        return loose and base_of(norm).casefold() == base_of(rel).casefold()
    return False


def same_path(norm: str, rel: str) -> bool:
    """归一后的路径是不是这条记录（可带 / 不带 attachments 前缀），大小写不敏感。"""
    low = norm.casefold()
    return low == rel.casefold() or low == f"attachments/{rel}".casefold()


def name_is(ref: str, form: str, old_name: str) -> bool:
    """ref 是不是恰好等于旧名（bracket 剥尖括号），大小写不敏感。"""
    name = ref[1:-1] if form == "bracket" else ref
    return (name or "").strip().casefold() == old_name.casefold()


def new_rel(rel: str, new_name: str) -> str:
    """换掉相对路径的最后一段。"""
    parent = rel.rsplit("/", 1)[0] if "/" in rel else ""
    return f"{parent}/{new_name}" if parent else new_name


def replace_visible(text: str, ctx: dict) -> str:
    """只在可见区（非围栏/行内代码）内替换引用，围栏与行内代码原样保留。

    ctx：old（旧名）/ new（新名）/ rel（旧相对路径）/ rel_new（新相对路径）/ pathify。
    用占位符把围栏代码块与行内代码摘出来，替换可见区后再恢复，保证代码块里的
    `[x](y)` 写法不被改写（与 scan_text_refs 的 strip_code 同口径）。
    """
    protected: list[str] = []
    marker = "\u0000"

    def shield(m):
        protected.append(m.group(0))
        return f"{marker}{len(protected) - 1}{marker}"

    src = _strip_for_rewrite(text, shield)
    result = _IMAGE_RE.sub(lambda m: _rewrite_media(m, ctx, "!"), src)
    result = _LINK_RE.sub(lambda m: _rewrite_media(m, ctx, ""), result)
    for i, seg in enumerate(protected):
        result = result.replace(f"{marker}{i}{marker}", seg)
    return result


def _strip_for_rewrite(src: str, shield) -> str:
    if "```" in src or "~~~" in src:
        src = _FENCE_RE.sub(shield, src)
    if "`" in src:
        src = _INLINE_RE.sub(shield, src)
    return src


def _rewrite_media(m, ctx: dict, bang: str) -> str:
    """改写单个链接 / 图片匹配：改得了返回新串，改不了返回原文。"""
    nxt = _rewrite_dest(m.group(2), ctx)
    if nxt is None:
        return m.group(0)
    return f"{bang}[{m.group(1)}]({nxt})"


def _rewrite_dest(dest: str, ctx: dict) -> str | None:
    """改写 destination；id 形式不动（返回 None 表示不碰）。"""
    form = ref_form(dest)
    if form == "id":
        return None
    if form in ("bracket", "name"):
        if not name_is(dest, form, ctx["old"]):
            return None
        # 新名字与库里另一条附件撞名时，裸名在**别的笔记**里会被判成歧义（prefer 帮不上），
        # 改写成路径形式才唯一——否则改完名链接点开就是「附件不存在」。
        if ctx.get("pathify"):
            return fmt_new("attachments/" + ctx["rel_new"])
        return fmt_new(ctx["new"])
    if form == "path":
        return rewrite_path(dest, ctx["rel"], ctx["rel_new"], ctx["new"])
    return None


def fmt_new(name: str) -> str:
    """名字里有 `)` 就必须包尖括号，否则 `![](x (2).jpg)` 只吃到 `x (2`。"""
    return f"<{name}>" if ")" in name else name


def rewrite_path(dest: str, rel: str, rel_new: str, new_name: str) -> str | None:
    """路径形式：改成真实位置（保留 attachments/ 前缀），目录段过期也一并纠正。"""
    norm = normalize_ref(dest)          # 老写法 `./attachments/…` 也要认
    prefixed = norm.startswith("attachments/")
    if not same_path(norm, rel) and base_of(norm).casefold() != base_of(rel).casefold():
        return None
    out = "attachments/" + rel_new if prefixed else new_name
    return fmt_new(out)          # 整条路径包尖括号，别只包最后一段
