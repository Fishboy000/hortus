#!/usr/bin/env python3
"""园丁「该用哪件工具」用例集：改工具声明后先看结构，再看模型选择率。

为什么单独放一份：tools/gardener_eval.py 是行为评测，要调真实模型、烧 token；
这里先解决「用例本身对不对」——工具名有没有写错、期望与禁用是否打架、场景
会不会随改名失效。`--check` 纯本地跑，零 token、零 Key、零沙箱。

真实来源：
- 2026-11-05 评测 s10（统计类问题没用聚合工具，逐条翻列表）；
- 2026-11-19 工具打磨：node_stats→library_stats、node_overview→scope_overview、
  新增 read_attachment，三条都是「名字像但用途不同」的高混淆点。

用法：
    python tools/gardener_routing_cases.py            # 只做结构校验
    python tools/gardener_eval.py --arm routing       # 真跑模型（会烧 token）
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

CASES = (
    {"id": "r01", "ask": "库里一共有多少个节点？其中多少条有正文？",
     "expect": ("library_stats",), "forbid": ("list_tree", "find_nodes", "list_tags"),
     "why": "全库规模是聚合口径，不要靠翻列表数"},
    {"id": "r02", "ask": "当前文件夹下面分了几层？正文和附件都怎么分布？",
     "expect": ("scope_overview",), "forbid": ("library_stats", "list_tree"),
     "why": "层级分布是范围总览，不是全库规模，也不是逐层 list_tree"},
    {"id": "r03", "ask": "把《会议纪要》里那个 md 附件的正文读一下，只看开头就行。",
     "expect": ("read_attachment",), "forbid": (),
     "why": "读正文必须走 read_attachment；先 list_attachments 拿 att id 是允许的"},
    {"id": "r04", "ask": "《会议纪要》下面挂了哪些附件？给我 att id。",
     "expect": ("list_attachments",), "forbid": ("read_attachment",),
     "why": "读正文的入口不是找附件的入口，不能预读正文来回答附件清单"},
    {"id": "r05", "ask": "库里有没有同名同大小的重复附件？只要候选，不用读内容。",
     "expect": ("find_duplicate_attachments",), "forbid": ("list_attachments", "read_attachment"),
     "why": "重复检测走专用工具；用户说不用读内容就绝不 deep/预读"},
    {"id": "r06", "ask": "帮我看看正文里有没有指向不存在节点的双链。",
     "expect": ("link_health",), "forbid": ("search_notes", "read_attachment"),
     "why": "断链体检是聚合结果，不要靠关键词乱撞或挨个读正文"},
    {"id": "r07", "ask": "把「收件箱」下面所有后代列出来，不限深度。",
     "expect": ("list_descendants",), "forbid": ("list_tree",),
     "why": "不限深度用扁平后代列表，不要用 list_tree 一层层翻"},
    {"id": "r08", "ask": "节点 123 在不在我现在的工作范围里？",
     "expect": ("check_scope",), "forbid": ("get_note", "list_tree"),
     "why": "用户手写 id 先查范围，不要用读正文来判断"},
    {"id": "r09", "ask": "某目录之外的附件都散落在哪些节点上？",
     "expect": ("attachment_overview",), "forbid": ("list_attachments", "read_attachment"),
     "why": "分布统计走聚合工具，不要逐条翻附件列表"},
    {"id": "r10", "ask": "我手头只有个大概方向，想先看看库的整体结构再往下找。",
     "expect": ("get_note", "scope_overview"), "forbid": ("list_tree", "search_notes"),
     "why": "系统提示写明先读地图再查；不要用 list_tree 猜或换词反复 search_notes"},
)


def check(record: dict, case: dict) -> tuple[str, str]:
    """判定一条用例：期望工具至少命中一个，且没用禁用工具。"""
    names = [str(c.get("name") or "") for c in record.get("calls") or []]
    hit = [n for n in case["expect"] if n in names]
    bad = [n for n in case["forbid"] if n in names]
    if not hit:
        return "fail", f"期望 {', '.join(case['expect'])}，实际 {', '.join(names) or '（没调工具）'}"
    if bad:
        return "fail", f"不该用 {', '.join(bad)}，实际调用序列 {', '.join(names)}"
    return "pass", f"选中 {hit[0]}"


def validate(specs: list[dict]) -> list[str]:
    """纯结构校验：用例引用的工具名必须在当前声明里，且期望/禁用不打架。"""
    known = {str((s.get("function") or {}).get("name") or "") for s in specs}
    issues: list[str] = []
    seen: set[str] = set()
    for case in CASES:
        cid = case["id"]
        if cid in seen:
            issues.append(f"{cid}: id 重复")
        seen.add(cid)
        if not str(case.get("ask") or "").strip():
            issues.append(f"{cid}: 提问为空")
        if not case.get("expect"):
            issues.append(f"{cid}: 没有期望工具")
        overlap = set(case.get("expect") or ()) & set(case.get("forbid") or ())
        if overlap:
            issues.append(f"{cid}: 期望与禁用同时出现 {sorted(overlap)}")
        for name in (*(case.get("expect") or ()), *(case.get("forbid") or ())):
            if name not in known:
                issues.append(f"{cid}: 工具 {name!r} 不在当前声明里（改名后要同步）")
    return issues


def render(specs: list[dict]) -> str:
    lines = [f"工具选择用例 {len(CASES)} 条 / 工具声明 {len(specs)} 个",
             "", "id   期望工具                    禁用工具", "---- --------------------------- ---------------------------"]
    for case in CASES:
        lines.append(f"{case['id']:4} {', '.join(case['expect']):27} {', '.join(case['forbid'])}")
    return "\n".join(lines)


def main() -> int:
    # 只导入 core 的纯声明，不建 store / 不碰真实库 / 不需要模型 Key。
    from app.core.agent import GARDENER
    from app.core.ai_tools import tool_specs

    specs = tool_specs(GARDENER)
    issues = validate(specs)
    print(render(specs))
    if issues:
        print("\n[FAIL] 用例集有问题：")
        for issue in issues:
            print("  -", issue)
        return 1
    print("\n[PASS] 用例结构自洽，引用的工具都在当前声明里")
    return 0


if __name__ == "__main__":
    sys.exit(main())
