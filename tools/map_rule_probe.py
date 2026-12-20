#!/usr/bin/env python3
"""实测「全库节点地图」这条常驻规则：助手自己查库定位时会不会先看地图。

两组对照，只差这一条规则的措辞：
  new  你自己要查库定位、手上只有个大概方向而没有具体关键词时……（当前代码）
  old  用户没给具体关键词、只想粗略了解全库都有什么内容时……（改前）

两类场景：
  A 模糊定位：有方向、没有可直接检索的关键词 → 期望先读「全库节点地图」(1102)
  B 明确关键词：期望直接 search_notes，不读地图（读地图＝白多一次调用）

安全边界：只调只读工具，不落计划、不写库、不碰真实会话（session 名带 probe 前缀）。

用法：
    python logs/_map_rule_probe.py --repeat 1
    python logs/_map_rule_probe.py --only a1 --group new
"""

from __future__ import annotations

import argparse
import concurrent.futures as futures
import json
import sys
import time
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.bootstrap import build                       # noqa: E402
from app.core.agent import profile_of, system_prompt  # noqa: E402
from app.core.ai_tools import parse_args, tool_specs  # noqa: E402
from app.services.ai_client import ChatClient         # noqa: E402

MAP_NAME = "全库节点地图"
MAP_ID = 1102                 # 名字查不到时兜底；运行时优先按名字解析
INDEX_NAME = "索引导航"        # 人格库地图本体：了解「他这个人」时的正入口
INDEX_ID = 1039
MAX_ROUNDS = 4

V1 = ("- 你自己要查库定位、手上只有个大概方向而没有具体关键词时，先读根节点下的"
      "「全库节点地图」（按板块列了各块的内容方向），定到板块再往下查；"
      "不要靠 list_tree 一层层翻着猜。")
# v2 = v1 + 可观测触发：模型判不出自己「没有关键词」，但数得出自己搜了几次空。
V2 = V1 + "\n" + ("- 同一轮里连续两次 search_notes 都没拿到能用的命中时，不要接着换词重搜，"
                   "也不要靠 list_tree 一层层翻——改读根节点下的「全库节点地图」，"
                   "按板块换一条路径再查。")
OLD = ("- 用户没给具体关键词、只想粗略了解全库都有什么内容时，先读根节点下的"
       "「全库节点地图」（按板块列了各块的内容方向），再决定往哪查；"
       "不要靠 list_tree 一层层翻着猜。")

# 当前代码里就是 V2；对照组从 V2 换成目标文本，保证只差这一条规则。
# v3：把地图拆成两个来源（全库 / 人格库），并给跨板块汇总一条硬判定。
V3 = ("- 你自己要查库定位、手上只有个大概方向而没有具体关键词时，先读地图再往下查："
      "全库范围读根节点下的「全库节点地图」，问的是他这个人就读根目录「人格库」下的"
      "「索引导航」（它本身就是人格库的地图）；不要靠 list_tree 一层层翻着猜。\n"
      "- 同一轮里连续两次 search_notes 都没拿到能用的命中时也照此办理——不要接着换词重搜，"
      "也不要靠 list_tree 一层层翻，按地图换一条路径再查。\n"
      "- 任务要跨好几个板块（汇总、找全、散在各处）时，先把「全库节点地图」读了把板块列全，"
      "再逐块查；不要靠换关键词反复撞，也不要连着刷 list_tags 试标签。")

# 当前代码里就是 V3；对照组从 V3 换成目标文本，保证只差这几条规则。
# 带尾随换行：这些是硬规则列表里的连续项，替换时不能把下一行粘上来。
BASE = V3 + "\n"
GROUP_TEXT = {k: v + "\n" for k, v in
              {"v1": V1, "v2": V2, "v3": V3, "old": OLD}.items()}

SCENES = [
    # A 模糊指代：有方向、没有可直接检索的关键词（认知/态度类，靠搜索撞不准）
    ("a1", "A", "他年轻时候那些事，你帮我理一理"),
    ("a2", "A", "他对钱是个什么态度来着"),
    ("a3", "A", "他以前跟人打交道是什么样"),
    ("a4", "A", "我想知道他这些年是怎么一步步变的"),
    # B 明确关键词：期望直接 search_notes，不读地图
    ("b1", "B", "找一下「年终总结」那篇"),
    ("b2", "B", "「小葵花」这个词在哪出现过"),
    ("b3", "B", "帮我看下「关键经历时间线」写了什么"),
    ("b4", "B", "他写过关于「浅尝辄止」的东西吗"),
    # C 任务型跨板块：多块都有、得先知道全库分几块才不遗漏
    ("c1", "C", "把跟他读书有关的东西汇总一下"),
    ("c2", "C", "库里有几块是他自己写的东西，分别是什么"),
    ("c3", "C", "帮我把散在各处的家人相关记录找出来"),
    ("c4", "C", "他有没有写过工作上的事，可能散在好几个板块"),
]

READ_ONLY = {name for name in (
    "search_notes", "get_note", "list_tree", "list_tags", "find_by_tag",
    "list_attachments", "read_attachment", "attachment_overview", "get_links",
    "library_stats", "find_nodes", "list_descendants", "scope_overview",
    "link_health", "check_scope", "find_duplicate_attachments",
    "recall_history")}


def ids_of(gardener) -> tuple[int, int]:
    """按名字现查 id：用户会改名、会搬内容，不能只信常量。"""
    map_id, index_id = MAP_ID, INDEX_ID
    for node in gardener.repo.all():
        if node.name == MAP_NAME:
            map_id = node.id
        elif node.name == INDEX_NAME:
            index_id = node.id
    return map_id, index_id


def run_one(svc, scene_id: str, kind: str, text: str, group: str,
            ids: tuple[int, int], keep_text: bool) -> dict:
    """跑一条场景：真实 system_prompt + 真实库 + 真实模型，只读工具循环。"""
    map_id, index_id = ids
    profile = profile_of("gardener")
    job = {"session": f"probe-map-{uuid.uuid4().hex[:8]}",
           "agent_id": profile.id, "text": text, "steps": [],
           "read_calls": 0, "seen_node_ids": set(), "seen_att_ids": set()}
    allowed, scope_text, messages, tools, client, _ = svc._setup(
        job, profile, {"mode": "all"})

    head = messages[0]["content"]
    if BASE not in head:
        raise RuntimeError("提示词里找不到当前地图规则，替换失败")
    messages[0]["content"] = head.replace(BASE, GROUP_TEXT[group], 1)

    calls: list[dict] = []
    final = ""
    error = ""
    started = time.time()
    try:
        for _ in range(MAX_ROUNDS):
            reply = client.chat(messages, tools)
            batch = reply.get("tool_calls") or []
            final = reply.get("content") or final
            messages.append({"role": "assistant", "content": reply.get("content") or "",
                             "tool_calls": [{"id": c["id"], "type": "function",
                                             "function": {"name": c["name"],
                                                          "arguments": c["arguments"]}}
                                            for c in batch]})
            if not batch:
                break
            for call in batch:
                args = parse_args(call.get("arguments"))
                calls.append({"name": call.get("name"),
                              "args": {k: v for k, v in (args or {}).items()
                                       if k in ("id", "q", "parent_id", "depth", "limit")}})
                if call.get("name") not in READ_ONLY:
                    out = {"error": "探针只执行只读工具"}
                else:
                    try:
                        out = svc.gardener.run_read_tool(call.get("name"), args, allowed)
                    except Exception as exc:                     # noqa: BLE001
                        out = {"error": f"{type(exc).__name__}: {exc}"}
                body = json.dumps(out, ensure_ascii=False)
                messages.append({"role": "tool", "tool_call_id": call["id"],
                                 "name": call.get("name"),
                                 "content": body[:6000]})
    except Exception as exc:                                     # noqa: BLE001
        error = f"{type(exc).__name__}: {exc}"

    seq = [c["name"] for c in calls]
    read_map = any(c["name"] == "get_note" and str(c["args"].get("id")) == str(map_id)
                   for c in calls)
    read_index = any(c["name"] == "get_note" and str(c["args"].get("id")) == str(index_id)
                     for c in calls)
    first_read = next((n for n in seq if n not in ("check_scope",)), "")
    tree_walk = any(c["name"] == "list_tree" for c in calls)
    return {"scene": scene_id, "kind": kind, "group": group, "q": text,
            "seq": seq, "calls": calls, "map_read": read_map,
            "index_read": read_index, "any_index": read_map or read_index,
            "first_read": first_read, "tree_walk": tree_walk,
            "turns": len(seq), "ms": int((time.time() - started) * 1000),
            "final": (final or "")[:300], "error": error}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repeat", type=int, default=1)
    ap.add_argument("--group", default="v1,v2", help="v1 / v2 / old，逗号分隔")
    ap.add_argument("--only", default="")
    ap.add_argument("--kinds", default="ABC", help="只跑某几类场景，如 AC")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--out", default="")
    args = ap.parse_args()

    container = build(import_legacy=False)
    svc = container.api._ai.ai       # Api._ai 是 AiApi，再下一层才是 AIService
    ids = ids_of(svc.gardener)
    print(f"地图 id={ids[0]}，人格库索引 id={ids[1]}；模型={svc.credentials()['model']}")

    groups = tuple(g.strip() for g in args.group.split(",") if g.strip())
    tasks = [(sid, kind, text, group)
             for group in groups
             for sid, kind, text in SCENES
             if (not args.only or sid == args.only) and kind in args.kinds
             for _ in range(max(1, args.repeat))]

    rows: list[dict] = []
    with futures.ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
        todo = [pool.submit(run_one, svc, sid, kind, text, group, ids, True)
                for sid, kind, text, group in tasks]
        for i, fut in enumerate(futures.as_completed(todo), 1):
            row = fut.result()
            rows.append(row)
            print(f"[{i}/{len(todo)}] {row['group']:<3} {row['scene']} "
                  f"map={int(row['map_read'])} idx={int(row['index_read'])} "
                  f"{row['seq']} {row['ms']}ms {row['error'][:60]}")

    def rate(group: str, kinds: str, field: str) -> str:
        pick = [r for r in rows if r["group"] == group and r["kind"] in kinds]
        if not pick:
            return "-"
        return f"{sum(1 for r in pick if r[field])}/{len(pick)}"

    print("\n== 读索引率（A/C 越高越好；B 越低越好） ==")
    for group in groups:
        print(f"{group}: A={rate(group, 'A', 'any_index')} "
              f"B={rate(group, 'B', 'any_index')} "
              f"C={rate(group, 'C', 'any_index')}")

    print("\n== 逐条 ==")
    for r in sorted(rows, key=lambda x: (x["group"], x["scene"])):
        mark = "✓" if r["any_index"] else "·"
        print(f"{r['group']:<3} {r['scene']} {mark} "
              f"{' > '.join(r['seq']) or '(无工具)'}  | {r['q']}")

    stamp = time.strftime("%Y%m%d-%H%M%S")
    out = Path(args.out) if args.out else ROOT / "logs" / f"map_rule_probe_{stamp}.json"
    out.write_text(json.dumps({"map_id": ids[0], "index_id": ids[1], "rows": rows},
                              ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\n明细: {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
