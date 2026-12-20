"""外部 agent 的节点权限：纯函数，不碰 IO。

这是**外部入口自己的**范围，不读园丁的 `ai_config.json` 屏蔽名单，也不接受
`current / all` 这些对话级档位。空 `scopes` = 没有任何读写权限；`write` 必须
同时有 `read`。

为什么单独一套：园丁的范围是「本次对话看哪里」，有计划和撤销兜底；外部 agent
是直接落库，范围要持久、默认更保守。两者管理独立，但都按「根 + 整棵子树」算。
"""

from __future__ import annotations

from app.core.agent_tree import closure_ids
from app.core.tree import build_children_map, build_index
from app.errors import invalid_arg

AGENT_MAX_SCOPES = 200
AGENT_SCOPE_ID_RANGE = (1, 2**63 - 1)
AGENT_DEFAULTS = {
    "scopes": [],
    "allow_overwrite": False,
    "allow_delete": False,
}
AGENT_KEYS = frozenset(AGENT_DEFAULTS)
SCOPE_KEYS = frozenset({"id", "read", "write"})


def normalize_policy(raw) -> dict:
    """把设置里的 `agent` 对象收敛成可执行策略。

    校验失败一律 `INVALID_ARG`：这是写给前端的设置，宁可拒绝也不猜。
    读旧库 / 手改文件时由 `AgentScope` 兜底成空范围，不让一条脏数据把入口打挂。
    """
    if raw is None:
        raw = {}
    _check_keys(raw, AGENT_KEYS, "agent")
    scopes = _clean_scopes(raw.get("scopes", []))
    return {
        "scopes": scopes,
        "allow_overwrite": _bool(raw.get("allow_overwrite", False), "agent.allow_overwrite"),
        "allow_delete": _bool(raw.get("allow_delete", False), "agent.allow_delete"),
    }


def _clean_scopes(scopes) -> list[dict]:
    if not isinstance(scopes, list):
        raise invalid_arg("agent.scopes 必须是数组")
    if len(scopes) > AGENT_MAX_SCOPES:
        raise invalid_arg(f"agent.scopes 最多 {AGENT_MAX_SCOPES} 个")
    clean: list[dict] = []
    seen: set[int] = set()
    for item in scopes:
        row = _normalize_row(item, seen)
        if row is not None:
            clean.append(row)
            seen.add(row["id"])
    return clean


def _normalize_row(item, seen: set[int]) -> dict | None:
    _check_keys(item, SCOPE_KEYS, "agent.scopes")
    node_id = _scope_id(item, seen)
    read, write = _permissions(item)
    if not read and not write:
        return None                      # 两个都没开 = 这一行没有意义，丢掉
    return {"id": node_id, "read": read, "write": write}


def _check_keys(value, allowed: frozenset, where: str) -> None:
    if not isinstance(value, dict):
        raise invalid_arg(f"{where} 必须是对象")
    unknown = [key for key in value if key not in allowed]
    if unknown:
        raise invalid_arg(f"{where} 不支持这些子项：{'、'.join(unknown)}")


def _scope_id(item: dict, seen: set[int]) -> int:
    node_id = item.get("id")
    low, high = AGENT_SCOPE_ID_RANGE
    # bool 是 int 的子类，必须显式排除，否则 True 会存成 id=1
    bad = (isinstance(node_id, bool) or not isinstance(node_id, int)
           or not low <= node_id <= high)
    if bad:
        raise invalid_arg("agent.scopes.id 只能是正整数节点 id")
    if node_id in seen:
        raise invalid_arg(f"agent.scopes 里节点 {node_id} 重复")
    return node_id


def _permissions(item: dict) -> tuple[bool, bool]:
    read = _bool(item.get("read", True), "agent.scopes.read")
    write = _bool(item.get("write", False), "agent.scopes.write")
    if write and not read:
        # 写权限必须包含读：否则能写却读不回来，调用方无法回读确认
        read = True
    return read, write


def _bool(value, name: str) -> bool:
    if not isinstance(value, bool):
        raise invalid_arg(f"{name} 必须是 true / false")
    return value


def expand(scopes: list[dict], nodes) -> tuple[set[int], set[int]]:
    """按「根 + 整棵子树」展开成 (可读 id, 可写 id)。

    范围根不要求是文件夹：这个库里任何节点都可以有子项，所以展开口径与
    园丁 `resolve_scope` 一致——根自身 + 全部后代。子树沿「真实子节点 + 引用
    子节点」两条边走：右键的引用在语义上就是引用方的子节点（只是存的位置在
    别处），所以引用目标及它自己的子树一并进范围；多层引用、成环按闭包处理。
    """
    groups = build_children_map(nodes)
    index = build_index(nodes)
    read_ids: set[int] = set()
    write_ids: set[int] = set()
    for row in scopes:
        ids = set(closure_ids(groups, index, row["id"]))
        if row["read"]:
            read_ids |= ids
        if row["write"]:
            write_ids |= ids
    return read_ids, write_ids