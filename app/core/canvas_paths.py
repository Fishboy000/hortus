"""白板 `.canvas` 的路径改写（改名 / 移动后的补链，纯函数，无 IO）。

从 `canvas_ref` 里分出来：那边管「关系怎么读」（引用方、可搜文字、悬空清理），
这边只管「画布里记的路径怎么跟着节点走」。两件事只在 `AttachmentDirSync` 里汇合。

白板的 `file` 卡存的是路径而不是 id，所以节点一动就过期。改写有两类：

- **整条命中**：笔记卡 `<父目录链>/名字.md`，靠 `NodeService` 算出的新旧对照表；
- **目录前缀**：附件卡 `<节点目录链>/文件`，节点改名 / 移动时整段目录一起搬。

⛔ 不认子串包含：`开题报告.md` 不能被 `旧开题报告.md` 的映射顺手改掉，所以
整条要全等、前缀要带 `/` 边界。
"""
from __future__ import annotations

import json
import re

_FILE_FIELD = re.compile(r'"file"\s*:\s*"((?:[^"\\]|\\.)*)"')


def rewrite_refs(raw: str, mapping: dict[str, str],
                 prefixes: dict[str, str] | None = None) -> tuple[str, int]:
    """把画布 `file` 卡里的路径换掉，返回 (新文本, 改了几张卡)。

    `mapping` 的键是旧路径（**已小写**）、值是已经算好大小写的新路径；
    `prefixes` 是旧目录段（已小写）→ 新目录段。

    文本级替换而不是 `json.dumps` 整份重写：白板的约定是「原样写回、不重排」
    （Obsidian 那边还要能打开），缩进 / 键序 / 尾逗号都得留着，所以只动
    `"file": "..."` 这一处字符串值。解不出来的字面量原样放过。
    """
    if not mapping and not prefixes:
        return raw or "", 0
    # 调用方有的传已小写键（AttachmentDirSync），有的直接传原名（AttachmentOps
    # 的改名 / 移动）。这里统一折成小写再查，否则大写路径的卡片永远补不上链。
    lookup = {str(k).replace("\\", "/").lower(): v for k, v in mapping.items() if k}
    fixes = {k.replace("\\", "/").lower(): v for k, v in (prefixes or {}).items() if k}
    hits = [0]
    replacer = _replacer(lookup, fixes, hits)
    return _FILE_FIELD.sub(replacer, raw or ""), hits[0]


def _replacer(mapping: dict[str, str], fixes: dict[str, str], hits: list):
    """造一个「把 `"file"` 值按表换掉」的正则回调（`hits` 用列表当可变计数器）。"""
    def _sub(match: re.Match) -> str:
        literal = match.group(1)
        try:
            value = json.loads('"' + literal + '"')
        except ValueError:
            return match.group(0)
        target = _resolve(value, mapping, fixes) if isinstance(value, str) else None
        if not target or target == value:
            return match.group(0)
        hits[0] += 1
        return match.group(0).replace('"' + literal + '"',
                                      json.dumps(target, ensure_ascii=False))
    return _sub


def _resolve(ref: str, mapping: dict[str, str], fixes: dict[str, str]) -> str | None:
    """一张卡的旧路径该换成什么：先认整条，再认「目录段 + `/`」前缀。"""
    path = ref.replace("\\", "/")
    key = path.lower()
    if key in mapping:
        return mapping[key]
    for old, new in fixes.items():
        if key.startswith(old + "/"):
            return new + path[len(old):]
    return None
