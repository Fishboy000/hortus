"""计划被拒条目的回话素材：给模型看的条数、按原因归并的人话提示。

纯数据整形，无 IO；从 ai_service 抽出，避免编排文件被这些分支撑过 300 行红线。
"""

from __future__ import annotations

from app.core import plan_text as pt

# 各类操作真正指向的对象字段：模型要能据此回到原始 ops 里定位那一条。
_TARGET_FIELD = {
    "move_node": "node_id",
    "add_tag": "node_id",
    "remove_tag": "node_id",
    "rename_node": "node_id",
    "append_content": "node_id",
    "delete_node": "node_id",
    "replace_content": "node_id",
    "patch_content": "node_id",
    "fix_link": "node_id",
    "add_link": "node_id",
    "remove_link": "node_id",
    "move_attachment": "attachment_id",
    "rename_attachment": "attachment_id",
    "add_att_ref": "attachment_id",
    "create_node": "parent_id",
    "add_node_ref": "source_id",
    "add_att_refs": "source_id",
}


def target_id(item: dict) -> int | str | None:
    """按 kind 取真实目标 id；取不到（缺字段 / 非法 / 名字型父节点）就省略。"""
    if not isinstance(item, dict):
        return None
    field = _TARGET_FIELD.get(item.get("kind"))
    if field is None:
        return None
    value = item.get(field)
    if field == "attachment_id":
        att = pt.text(value).strip()
        return att or None
    if field == "source_id":
        return pt.pos_int(value or item.get("node_id"))
    return pt.pos_int(value)


def locate(item, index=None) -> dict:
    """生成 reject 的定位字段：index（模型原始 ops 下标）+ sub（批量展开序号）+ target_id。"""
    if not isinstance(item, dict):
        item = {}
    out: dict = {}
    idx = item.get("_idx", index)
    if idx is not None:
        out["index"] = idx
    sub = item.get("_sub")
    if sub is not None:
        out["sub"] = sub
    tid = target_id(item)
    if tid is not None:
        out["target_id"] = tid
    return out


def reasons(rejects: list) -> list:
    return [item.get("reason") for item in rejects[:8]]


def brief(rejects: list) -> list:
    """给模型看的前几条完整形状：index / target_id / reason 都要在，便于回到原始 ops 定位。"""
    out = []
    for item in rejects[:5]:
        row = {"index": item.get("index")}
        if item.get("sub") is not None:
            row["sub"] = item["sub"]
        if item.get("target_id") is not None:
            row["target_id"] = item["target_id"]
        row["kind"] = item.get("kind")
        row["reason"] = item.get("reason")
        out.append(row)
    return out


def _bump(out: list[dict], reason) -> bool:
    """在已有分组里找同原因的计数 +1；找到返回 True，没找到返回 False。"""
    for group in out:
        if group["reason"] == reason:
            group["count"] += 1
            return True
    return False


def groups(rejects: list) -> list:
    """按原因归并计数：模型只需说清「另有 N 项，原因是什么」，不用逐条列举。"""
    out: list[dict] = []
    for item in rejects:
        reason = item.get("reason") or ""
        if not _bump(out, reason):
            out.append({"reason": reason, "count": 1})
    return out


def plan_note(rejected: int) -> str:
    """提交计划后的提示：有未纳入条目时强制模型把条数和原因说清楚。"""
    if rejected:
        return (f"计划已保存，等用户勾选确认；另有 {rejected} 条未纳入（原因见 "
                "reject_groups），回复用户时必须说明这个条数和原因。上次计划的执行回执见 previous_plan")
    return "计划已保存，等用户勾选确认；上次计划的执行回执见 previous_plan"


def retrieval_gate() -> dict:
    """先检索再提议的回执：本轮还没调过任何检索工具时写给模型看。"""
    return {"error": "本轮还没有调用任何检索工具，不能提交计划。"
                     "先调用 search_notes / find_nodes / get_note / list_tree 拿到真实 id；"
                     "禁止凭记忆或编造 id，也不要生成连续 id 区间。"
                     "纯新建（项目还没进库、父节点留空或写同批名字）不受此限。",
            "hint": "先检索，再提议"}
