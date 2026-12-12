"""标签树与筛选。

多选语义：**同时满足**（AND）——选中多个标签是为了收窄范围，取并集反而越选越多。
"""

from __future__ import annotations

import logging

from app.core.tag_path import build_tag_tree, join_tag_path, match_prefix, parse_tag_path
from app.data.repository import NodeRepo
from app.errors import NOT_FOUND, TAG_EXISTS, AppError, invalid_arg

logger = logging.getLogger(__name__)


class TagService:
    def __init__(self, node_repo: NodeRepo, emotion_order: list[str] | None = None):
        self.nodes = node_repo
        self.emotion_order = emotion_order or []

    def all_tags(self) -> list[str]:
        """去重后的全部标签路径（含同级重复计数由 build_tag_tree 处理）。"""
        out: set[str] = set()
        for node in self.nodes.all():
            out.update(node.tags)
        return sorted(out)

    def tree(self) -> list[dict]:
        return build_tag_tree(self.all_tags(), self.emotion_order)

    def filter_ids(self, selected: list[str], excluded: list[str] | None = None) -> list[int]:
        """返回满足全部选中标签、且不在任何排除标签子树里的节点 id。

        `excluded` 按子树否定（与 `find_by_tag` 的 match_prefix 同口径）：
        排除 `情绪/负面` 时，`情绪/负面/愤怒` 的节点也一并排除。
        """
        wanted = [s for s in (selected or []) if s]
        if not wanted:
            return []
        blocked = [s for s in (excluded or []) if s]
        return [n.id for n in self.nodes.all()
                if _has_all(n.tags, wanted) and not _in_any(n.tags, blocked)]

    def counts(self, allowed: set | None = None) -> dict[str, int]:
        """每个标签路径命中的节点数（含父级前缀，供前端显示）。

        `allowed` 非空时只数范围内的节点——园丁的 list_tags 用它挡掉屏蔽
        节点，否则标签云会反推出「库里有个带这标签的东西」。
        """
        counter: dict[str, int] = {}
        for node in self.nodes.all():
            if allowed is not None and node.id not in allowed:
                continue
            for prefix in _prefixes_of(node.tags):
                counter[prefix] = counter.get(prefix, 0) + 1
        return counter

    def rename(self, old_path: str, new_path: str, merge: bool = False) -> dict:
        """把一棵标签子树整体改名/搬家；merge=True 时允许并入已存在的目标。

        目标与现有标签冲突且未要求合并时拒绝——批量改写不做静默覆盖。
        """
        old, new = self._rename_targets(old_path, new_path)
        if old == new:
            return {"tags": 0, "nodes": 0, "merged": False}

        # 旧数据可能带多余分隔符或段内空白，树里显示的是清洗后的路径，
        # 所以匹配一律按清洗形态做，否则界面上点到的标签会报「不存在」。
        canon = {t: _clean_path(t) for t in self.all_tags()}
        affected = sorted(t for t in canon if match_prefix(canon[t], old))
        if not affected:
            raise AppError(NOT_FOUND, f"标签不存在：{old}")

        mapping = {t: new + canon[t][len(old):] for t in affected}
        collisions = self._collisions(mapping, canon, affected)
        if collisions and not merge:
            raise AppError(TAG_EXISTS, f"目标标签已存在：{collisions[0]}，如需合并请确认")

        changed = self.nodes.rewrite_tags(mapping, set())
        logger.info("标签重命名 %s → %s：%d 条路径，%d 个节点", old, new, len(affected), changed)
        return {"tags": len(affected), "nodes": changed, "merged": bool(collisions)}

    @staticmethod
    def _rename_targets(old_path: str, new_path: str) -> tuple[str, str]:
        old = _clean_path(old_path)
        new = _clean_path(new_path)
        if not old:
            raise invalid_arg("原标签不能为空")
        if not new:
            raise invalid_arg("新标签不能为空")
        if new != old and match_prefix(new, old):
            raise invalid_arg("不能把标签移动到它自己或它的子标签下")
        return old, new

    @staticmethod
    def _collisions(mapping: dict[str, str], canon: dict[str, str],
                    affected: list[str]) -> list[str]:
        """映射目标里、落到了「被移走子树之外」的既有标签。"""
        others = set(canon.values()) - {canon[t] for t in affected}
        return sorted(t for t in mapping.values() if t in others)

    def delete(self, path: str) -> dict:
        """删除标签及其整棵子树，从所有节点上移除对应标签。"""
        target = _clean_path(path)
        if not target:
            raise invalid_arg("标签不能为空")

        affected = [t for t in self.all_tags()
                    if match_prefix(_clean_path(t), target)]
        if not affected:
            raise AppError(NOT_FOUND, f"标签不存在：{target}")

        changed = self.nodes.rewrite_tags({}, set(affected))
        logger.info("标签删除 %s：%d 条路径，%d 个节点", target, len(affected), changed)
        return {"tags": len(affected), "nodes": changed}

    def delete_many(self, paths: list[str]) -> dict:
        """批量删除多棵标签子树，只写一次盘；父子同时选中按根处理。

        任一目标不存在就整单拒绝——批量操作不做部分成功，避免留下半截状态。
        """
        targets = _delete_targets(paths)
        canon = {t: _clean_path(t) for t in self.all_tags()}
        _require_trees(targets, set(canon.values()))
        roots = _prune_nested(set(targets))
        drop = _subtree_tags(canon, roots)
        changed = self.nodes.rewrite_tags({}, drop)
        logger.info("标签批量删除 %s：%d 条路径，%d 个节点", roots, len(drop), changed)
        return {"tags": len(drop), "nodes": changed, "paths": roots}


def _has_all(tags: list[str], wanted: list[str]) -> bool:
    return all(any(match_prefix(t, w) for t in tags) for w in wanted)


def _in_any(tags: list[str], blocked: list[str]) -> bool:
    return any(any(match_prefix(t, b) for t in tags) for b in blocked)


def _delete_targets(paths: list[str]) -> list[str]:
    targets = [_clean_path(p) for p in (paths or [])]
    if not targets:
        raise invalid_arg("至少选择一个标签")
    if not all(targets):
        raise invalid_arg("标签不能为空")
    return targets


def _require_trees(targets: list[str], known: set[str]) -> None:
    """目标可以是没有同名标签的隐式父级（只有 x/y 时的 x），只要子树非空就成立。"""
    missing = [t for t in targets if not any(match_prefix(c, t) for c in known)]
    if missing:
        raise AppError(NOT_FOUND, f"标签不存在：{missing[0]}")


def _subtree_tags(canon: dict[str, str], roots: list[str]) -> set[str]:
    return {raw for raw, path in canon.items() if any(match_prefix(path, r) for r in roots)}


def _prune_nested(paths: set[str]) -> list[str]:
    """去掉被同批其它标签包含的路径：`a` 与 `a/b` 同选只删 `a`。"""
    out: list[str] = []
    for path in sorted(paths):
        if not any(match_prefix(path, kept) for kept in out):
            out.append(path)
    return out


def _clean_path(path: str) -> str:
    """统一标签路径：去空段、去首尾空白，`a//b/` → `a/b`。"""
    return join_tag_path([p.strip() for p in str(path or "").split("/") if p.strip()])


def _add_prefixes(out: list[str], parts: list[str]) -> None:
    """把一条标签的各层前缀补进 out（已在 out 里的不重复加）。"""
    for i in range(1, len(parts) + 1):
        prefix = "/".join(parts[:i])
        if prefix not in out:
            out.append(prefix)


def _prefixes_of(tags: list[str]) -> list[str]:
    """`情绪/正面/愉悦` → ['情绪', '情绪/正面', '情绪/正面/愉悦']，同一节点内去重。

    先按段的清洗规则解析，脏标签（`a//b`、段内空白）的计数键才和标签树一致。
    """
    out: list[str] = []
    for tag in tags:
        _add_prefixes(out, parse_tag_path(tag))
    return out
