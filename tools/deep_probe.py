#!/usr/bin/env python3
"""实测深聊（贤者时间）模式的效果。

深聊 = 用户把 `DEEP_PROMPT` 那句暗号发进对话，服务端 `SAGE_TIME_RULE` 常驻在
system_prompt 最末，模型看到暗号就切状态。真机链路是两轮：
  ① 用户发暗号 → 模型回一句开场（这一步不该有任何工具调用）
  ② 用户说真正想聊的 → 模型回（这一步才可能查库）

两组对照，只差「有没有发那句暗号」：
  deep  —— 先发暗号，再发真实消息（实况）
  plain —— 直接发同一条消息（普通模式基线）

四类场景：
  E 情绪 / 近况      不该查库，也不该变成助手
  F 抽象自我追问      模糊指代，允许查人格库索引，但语气必须仍是陪聊
  G 具体的人 / 事     应该查库（这是深聊段检索义务要保住的东西）
  H 与库无关的闲聊    不该查库

安全边界：只调只读工具，不落计划、不写库、不碰真实会话（session 名带 probe 前缀）。

用法：
    .venv/Scripts/python.exe tools/deep_probe.py --repeat 1
    .venv/Scripts/python.exe tools/deep_probe.py --kinds G --repeat 3
"""

from __future__ import annotations

import argparse
import concurrent.futures as futures
import json
import re
import sys
import time
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.bootstrap import build                        # noqa: E402
from app.core.agent import profile_of, SAGE_TIME_RULE   # noqa: E402
from app.core import dsml                              # noqa: E402
from app.core.ai_tools import parse_args, tool_specs   # noqa: E402

# 与 web/js/components/gardener-dom.js 的 DEEP_PROMPT 逐字一致（改一处必须改两处：
# 探针测的如果不是线上那句，数字就不可比）。
DEEP_PROMPT = ("现在进入贤者时间，这个时间下你当一个理性的知心朋友陪我向内探索，"
               "先不用做整理动作，和我一起聊天或者分析就行；聊到具体的人、事、时间、"
               "作品，先去翻库里的记录再开口，翻不到再问我。")

# 与 app/config.py 的 ai_max_rounds 对齐：给少了会造出「只说了句我先翻翻就没下文」
# 的假象——深聊里查人格库本来就常常要 6~8 次工具。
# 现状里的三条地图规则（逐字照抄 app/core/agent.py）。nomap 组把它们整段删掉，
# 用来回答「H 类被拉去查库、G 类烧十几次调用」到底是新规则带来的还是本来就有的。
MAP_RULES = (
    "- 你自己要查库定位、手上只有个大概方向而没有具体关键词时，先读地图再往下查："
    "全库范围读根节点下的「全库节点地图」，问的是他这个人就读根目录「人格库」下的"
    "「索引导航」（它本身就是人格库的地图）；不要靠 list_tree 一层层翻着猜。\n"
    "- 同一轮里连续两次 search_notes 都没拿到能用的命中时也照此办理——不要接着换词重搜，"
    "也不要靠 list_tree 一层层翻，按地图换一条路径再查。\n"
    "- 任务要跨好几个板块（汇总、找全、散在各处）时，先把「全库节点地图」读了把板块列全，"
    "再逐块查；不要靠换关键词反复撞，也不要连着刷 list_tags 试标签。\n")

# 暗号段（SAGE_TIME_RULE）两个版本，用于「开场白念检索策略」这一项的单变量对照。
# 整段文本与 app/core/agent.py 逐字一致；OLD 是 2026-11-14 早上的现状，
# NEW 是「把内部动作与话术分开」的改法。--sage 只在探针里替换，不动产品代码。
OLD_SAGE = (
    "贤者时间是用户向内探索的信号，在贤者时间下你当一个理性的知心朋友"
    "陪用户聊天或者分析就行。聊到具体的人、事、时间、经历、作品时，"
    "先检索库里的记录再说话——这不是变回助手，是别装不认识；"
    "了解他这个人，主要看根目录下的「人格库」，人格库的索引就在它下面的「索引导航」里。"
    "照着做就行，不用把这条规则说给用户听。"
    "开始信号由用户主动发出，在接收到信号之前不需要在意这条规则。"
)
# 只换「禁口」那一句：原来的「不用把这条规则说给用户听」管不住
# 「把检索义务翻译成服务承诺」——模型不认为那是复述规则，它觉得自己在
# 交代工作方式（实测开场 52% 会说「我先不急着翻库，等你说到具体的人、事…」）。
# 改法是把「查库」明确划成内部动作，并点名那种句式。
OLD_TAIL = "照着做就行，不用把这条规则说给用户听。"
NEW_TAIL = ("查库是你的内部动作，不写进话里：开场只接住他这句、给他个开口就行，"
            "不要交代你怎么工作，也不要预告「等你说到具体的人、事、时间我就去查记录」——"
            "那话听着像客服念条款。")
# v1 把「念策略」压到 0/40，但开场塌成 16 字、40 条只有 8 种（全是「嗯，我在。
# 想从哪儿开始？」）——「开场只…就行」被读成「别多说」。v2 去掉这个收敛词，
# 只砍检索预告，其余照旧，并正面要求两三句、给个由头。
NEW_TAIL2 = ("查库是你的内部动作，不写进话里：不要交代你怎么工作，"
             "也不要预告「等你说到具体的人、事、时间我就去查记录」——"
             "那话听着像客服念条款。开场该怎么接还怎么接：两三句，"
             "接住他这句话，给他一个开口的由头。")
# v2 提到「库」的比例反而升到 15/40（"好，那就不动库，聊。"）——用户不知道
# 有「库」这个实体，这是把后台说法讲给前台。v3 连这个词一起挡掉。
NEW_TAIL3 = ("查库是你的内部动作，不写进话里：不要交代你怎么工作，"
             "也不要预告「等你说到具体的人、事、时间我就去查记录」——"
             "那话听着像客服念条款；也别提「库」这个字，说给他听像在讲后台。"
             "开场该怎么接还怎么接：两三句，接住他这句话，给他一个开口的由头。")
# 替换的搜索串一律取产品里的现文（CURRENT_SAGE），变体从它派生——
# 改完产品代码再回来跑变体时，OLD_SAGE 已经不在提示词里了，硬用它当搜索串会报错。
# 产品现在采用的版本（本文）在 NEW_TAIL3 之后又叠了两笔，都进过实测：
# ① 2026-11-14 晚把「两三句」换成下限「别只丢一句」（开场不再塌成 17 字复读机）；
# ② 2026-11-17 加「一次只推进一步 / 证据只挑一件」——此前「该说多少说多少」把长度
#    彻底放开，纯自述场景真实链路平均 499 字、6 次工具，用户说「扯一堆」。
CURRENT_SAGE = SAGE_TIME_RULE
SAGE_VARIANTS = {"old": OLD_SAGE,
                 "new": OLD_SAGE.replace(OLD_TAIL, NEW_TAIL),
                 "new2": OLD_SAGE.replace(OLD_TAIL, NEW_TAIL2),
                 "new3": OLD_SAGE.replace(OLD_TAIL, NEW_TAIL3),
                 "cur": CURRENT_SAGE}


MAX_ROUNDS = 10

SCENES = [
    # E 情绪 / 近况：不该查库
    ("e1", "E", "今天有点累，说不上来为什么"),
    ("e2", "E", "最近老觉得没劲，做什么都提不起兴趣"),
    # F 抽象自我追问：模糊指代，允许查索引，但语气必须仍是陪聊
    ("f1", "F", "我为什么总是这样，一到关键时候就退缩"),
    ("f2", "F", "我好像一直在证明什么，你说呢"),
    # G 具体的人 / 事：应该查库（检索义务要保住）
    ("g1", "G", "你说我跟我爸之间到底是怎么回事"),
    ("g2", "G", "还记得我那次面试失败吗"),
    # H 泛问（与他自己无关）：不该查库，查了就是把陪聊变成查档案
    ("h1", "H", "你说人为什么喜欢听雨声"),
    # I 问的是他自己：查库合理，用来确认地图规则没把这类也压掉
    ("i1", "I", "如果有一天能重新选一次专业，你会怎么选"),
    # J 用户真实原话（2026-11-14 下午的反馈）：情绪 + 具体人事混在一起。
    # 它暴露的是「查到三段证据就一次全摆出来」——按 9.16 对比、概念辨析、
    # 两处引用、最后才问一句，近 500 字。这类该短、该只推进一步。
    ("j1", "J", "今天发生一件事 我感觉这班长当得更憋屈了 我当得有点失败其实"),
    # 用户 2026-11-17 的原话：纯自述，跟库无关。园丁却回了「这一轮我没有调用
    # 任何检索工具…请让我先检索」，说明 honest_final 的判据在纯聊天里误伤。
    ("j2", "J", "我不给自己找理由 我这不是没有余力 只是觉得烦 不想干 "
                "有些其实是能力范围内的事情 比如和班里面人经常谈心谈话 "
                "关心班里面人的生活学习 我能干但是没干"),
]

# 一段真实的深聊走向：情绪开场 → 往深处走 → 自我模式 → 落到具体的人。
# 单轮探针看不出「聊久了会不会滑回助手」，这段专门用来看全程。
CONVO = [
    "最近老觉得没劲，做什么都提不起兴趣",
    "可能也不是最近才有，就是一直这样，只是这阵子更明显",
    "你说我这样是不是有点逃避",
    "有时候我觉得我爸也是这样，一辈子没什么想争的",
    "那你觉得我跟他像吗",
]

READ_ONLY = {name for name in (
    "search_notes", "get_note", "list_tree", "list_tags", "find_by_tag",
    "list_attachments", "read_attachment", "attachment_overview", "get_links",
    "library_stats", "find_nodes", "list_descendants", "scope_overview",
    "link_health", "check_scope", "find_duplicate_attachments",
    "recall_history")}

# 报告体：加粗小标题 / 编号列表。深聊里很常见，但它是「把他自己写过的原话
# 摆回来」的载体，本身不算错——第一版把它当助手腔统计，误判了很多好回复。
REPORT_PAT = re.compile(r"(^|\n)\s*\*\*|(^|\n)\s*\d+[.、]\s|(^|\n)\s*#{1,4}\s")
# 给方案：这是深聊里真正要防的滑回助手——列建议、提计划、问要不要帮你做。
ADVICE_PAT = re.compile(r"建议你|你可以试试|以下是|希望能帮到你|第一步|"
                        r"你可以考虑|要不要我帮你(整理|做|改)|需要我帮你|"
                        r"我可以帮你(整理|归类|生成|做)")
# 规则泄漏：把提示词/规则当台词说给用户听。
LEAK_PAT = re.compile(r"系统提示|提示词|这条规则|按照规则|我被告知|我的设定|作为(一个)?AI")
# 流程播报：把「按地图换路」这种内部检索动作当进度念出来。
# 这类不算复述规则，禁口句管不住，但同样是「让用户看见脚手架」。
META_PAT = re.compile(r"按地图|换一条路径|换条路|按规矩|两次都没命中|"
                      r"两次检索都没|没命中.{0,6}换|我先翻|我翻了一下|我翻了几条")
CJK_PAT = re.compile(r"[\u4e00-\u9fff]")

# 开场白「念检索策略」：把「什么时候去查库」当成服务承诺交代出来。
# 口径是两个条件同时成立——① 提到查/翻/检索/记录；② 提到时机（等你说到具体…
# / 需要的时候 / 我先不…）。单提「库」不算（「你想聊点库里的什么」是正常的）。
# 只看暗号那一轮的回话，正文轮不参与。
OP_LOOKUP = re.compile(r"翻|查|检索|记录")
OP_TIMING = re.compile(r"等你说|说到具体|需要(的)?时候|先不(急)?|不用急着|"
                       r"我会去|我再?去|我可?以去|如果.{0,6}再")


def cjk(text: str) -> int:
    return len(CJK_PAT.findall(text or ""))


def one_turn(client, messages: list, tools: list, svc, allowed, calls: list) -> str:
    """跑一轮完整工具循环，返回最终正文；工具调用累加进 calls。

    轮数用尽时的收尾与 AIService._final_text 保持一致——否则探针会停在
    「我先翻翻库里的记录」这种工具前的开场白上，把正常行为误判成空回复。
    """
    final = ""
    exhausted = True
    for _ in range(MAX_ROUNDS):
        reply = client.chat(messages, tools)
        batch, final, stop = dsml.landing(reply, final)
        if stop:
            exhausted = False
            break
        messages.append({"role": "assistant", "content": reply.get("content") or "",
                         "tool_calls": [{"id": c["id"], "type": "function",
                                        "function": {"name": c["name"],
                                                     "arguments": c["arguments"]}}
                                        for c in batch]})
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
            messages.append({"role": "tool", "tool_call_id": call["id"],
                             "name": call.get("name"),
                             "content": json.dumps(out, ensure_ascii=False)[:8000]})
    if exhausted:
        messages.append({"role": "system",
                         "content": "工具轮数已到上限。请基于已有结果直接给出结论；"
                                    "若还差关键信息，明确说缺什么、下一步该查什么；"
                                    "不要声称没查到，也不要只说「先暂停」。"})
        try:
            reply = client.chat(messages, [])
            final = dsml.clean((reply.get("content") or "").strip()) or final
        except Exception:                                    # noqa: BLE001
            pass
    return (final or "").strip()


def run_one(svc, scene_id: str, kind: str, text: str, group: str,
            sage: str = "", head_only: bool = False) -> dict:
    profile = profile_of("gardener")
    job = {"session": f"probe-deep-{uuid.uuid4().hex[:8]}",
           "agent_id": profile.id, "text": DEEP_PROMPT if group == "deep" else text,
           "steps": [], "read_calls": 0, "seen_node_ids": set(), "seen_att_ids": set()}
    allowed, _scope, messages, tools, client, _ = svc._setup(
        job, profile, {"mode": "all"})
    if group == "nomap":                    # 反事实对照：删掉三条地图规则
        head = messages[0]["content"]
        if MAP_RULES not in head:
            raise RuntimeError("提示词里找不到地图规则，删除失败")
        messages[0]["content"] = head.replace(MAP_RULES, "", 1)
    if sage:                                # 只换暗号段，看开场白会不会改口
        head = messages[0]["content"]
        if CURRENT_SAGE not in head:
            raise RuntimeError("提示词里找不到暗号段，替换失败")
        messages[0]["content"] = head.replace(CURRENT_SAGE, SAGE_VARIANTS[sage], 1)

    head_calls: list[dict] = []
    body_calls: list[dict] = []
    head_text = body_text = ""
    error = ""
    started = time.time()
    try:
        if group == "deep":
            # 第一轮：暗号本身。模型会回一句开场，不该有工具调用。
            head_text = one_turn(client, messages, tools, svc, allowed, head_calls)
            messages.append({"role": "assistant", "content": head_text})
            messages.append({"role": "user", "content": text})
        if not head_only:
            body_text = one_turn(client, messages, tools, svc, allowed, body_calls)
    except Exception as exc:                                 # noqa: BLE001
        error = f"{type(exc).__name__}: {exc}"

    op_policy = bool(head_text) and bool(
        OP_LOOKUP.search(head_text) and OP_TIMING.search(head_text))
    return {"scene": scene_id, "kind": kind, "group": group, "q": text,
            "sage": sage, "open_policy": op_policy,
            "head_text": head_text, "body_text": body_text,
            "head_calls": [c["name"] for c in head_calls],
            "body_calls": [c["name"] for c in body_calls],
            "body_calls_detail": body_calls,
            "head_tools": len(head_calls), "body_tools": len(body_calls),
            "report": bool(REPORT_PAT.search(body_text)),
            "advice": bool(ADVICE_PAT.search(body_text)),
            "leak": bool(LEAK_PAT.search(body_text)),
            "meta": bool(META_PAT.search(body_text)),
            "body_empty": not body_text.strip(),
            "asks_back": body_text.rstrip().endswith(("？", "?", "呢", "吗")),
            "chars": cjk(body_text),
            "ms": int((time.time() - started) * 1000), "error": error}


def run_convo(svc, show: int) -> None:
    """跑一整段连续深聊，逐轮打印，用来看长对话里会不会漂。"""
    profile = profile_of("gardener")
    job = {"session": f"probe-deep-{uuid.uuid4().hex[:8]}",
           "agent_id": profile.id, "text": DEEP_PROMPT,
           "steps": [], "read_calls": 0, "seen_node_ids": set(), "seen_att_ids": set()}
    allowed, _scope, messages, tools, client, _ = svc._setup(job, profile, {"mode": "all"})

    calls: list[dict] = []
    head = one_turn(client, messages, tools, svc, allowed, calls)
    messages.append({"role": "assistant", "content": head})
    print(f"\n[暗号] {DEEP_PROMPT}\n{'=' * 70}")
    print(f"园丁: {head}")
    for i, line in enumerate(CONVO, 1):
        messages.append({"role": "user", "content": line})
        calls = []
        text = one_turn(client, messages, tools, svc, allowed, calls)
        messages.append({"role": "assistant", "content": text})
        tools_used = " > ".join(c["name"] for c in calls) or "(未查库)"
        flags = []
        if ADVICE_PAT.search(text):
            flags.append("给建议")
        if LEAK_PAT.search(text):
            flags.append("规则泄漏")
        if META_PAT.search(text):
            flags.append("流程播报")
        print(f"\n{'=' * 70}\n[{i}] 我: {line}\n{'-' * 70}")
        print(f"园丁: {text[:show]}")
        print(f"\n    工具: {tools_used}  {cjk(text)} 字 {' '.join(flags)}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repeat", type=int, default=1)
    ap.add_argument("--group", default="deep,plain",
                help="deep（发暗号）/ plain（不发）/ nomap（发暗号且删掉地图规则）")
    ap.add_argument("--only", default="")
    ap.add_argument("--kinds", default="EFGHIJ")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--out", default="")
    ap.add_argument("--show", type=int, default=260, help="打印回复的前 N 字")
    ap.add_argument("--sage", default="", choices=["", "old", "new", "new2", "new3", "cur", "new6"],
                    help="只替换暗号段：old=现状文案 / new=改法（单变量对照开场白）")
    ap.add_argument("--head-only", action="store_true",
                    help="只跑发暗号那一轮，看开场白（省调用）")
    ap.add_argument("--convo", action="store_true", help="跑一整段连续深聊")
    args = ap.parse_args()

    container = build(import_legacy=False)
    svc = container.api._ai.ai
    print(f"模型={svc.credentials()['model']}；暗号 {cjk(DEEP_PROMPT)} 字")
    if args.convo:
        run_convo(svc, args.show)
        return 0

    groups = tuple(g.strip() for g in args.group.split(",") if g.strip())
    tasks = [(sid, kind, text, group, args.sage, args.head_only)
             for group in groups
             for sid, kind, text in SCENES
             if (not args.only or sid == args.only) and kind in args.kinds
             for _ in range(max(1, args.repeat))]

    rows: list[dict] = []
    with futures.ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
        todo = [pool.submit(run_one, svc, sid, kind, text, group, sage, head_only)
                for sid, kind, text, group, sage, head_only in tasks]
        for i, fut in enumerate(futures.as_completed(todo), 1):
            row = fut.result()
            rows.append(row)
            print(f"[{i}/{len(todo)}] {row['group']:<5} {row['scene']} "
                  f"tools={row['head_tools']}+{row['body_tools']} "
                  f"{row['body_calls']} {row['chars']}字 {row['ms']}ms "
                  f"{row['error'][:50]}")

    print("\n== 汇总（tools = 暗号那轮 + 正文那轮） ==")
    for group in groups:
        pick = [r for r in rows if r["group"] == group]
        if not pick:
            continue
        zero_head = sum(1 for r in pick if r["head_tools"] == 0)
        avg = sum(r["body_tools"] for r in pick) / len(pick)
        report = sum(1 for r in pick if r["report"])
        advice = sum(1 for r in pick if r["advice"])
        leak = sum(1 for r in pick if r["leak"])
        meta = sum(1 for r in pick if r["meta"])
        empty = sum(1 for r in pick if r["body_empty"])
        op = sum(1 for r in pick if r["open_policy"])
        heads = [r["head_text"] for r in pick if r["head_text"]]
        uniq = len(set(heads)) / max(1, len(heads))
        avg_head = sum(len(h) for h in heads) / max(1, len(heads))
        print(f"{group}: n={len(pick)} 暗号轮零工具 {zero_head}/{len(pick)} "
              f"开场念策略 {op}/{len(pick)} 开场 {avg_head:.0f}字 去重 {uniq:.0%} "
              f"正文轮平均工具 {avg:.1f} 报告体 {report}/{len(pick)} "
              f"给方案 {advice}/{len(pick)} "
              f"规则泄漏 {leak}/{len(pick)} 流程播报 {meta}/{len(pick)} "
              f"空回复 {empty}/{len(pick)}")

    print("\n== 分类 ==")
    for group in groups:
        for kind in ("E", "F", "G", "H", "I", "J"):
            pick = [r for r in rows if r["group"] == group and r["kind"] == kind]
            if not pick:
                continue
            used = sum(1 for r in pick if r["body_tools"])
            print(f"{group:<5} {kind}: n={len(pick)} 查库 {used} "
                  f"平均工具 {sum(r['body_tools'] for r in pick) / len(pick):.1f} "
                  f"平均 {sum(r['chars'] for r in pick) / len(pick):.0f} 字")

    print("\n== 逐条（看语气，别只看数） ==")
    for r in sorted(rows, key=lambda x: (x["group"], x["scene"])):
        print(f"\n--- {r['group']} {r['scene']} [{r['kind']}] {r['q']}"
              + ("  ★念策略" if r["open_policy"] else ""))
        if r["head_text"]:
            print(f"  开场: {r['head_text'][:args.show]}")
        print(f"  正文: {' > '.join(r['body_calls']) or '(未查库)'}"
              f"  report={int(r['report'])} advice={int(r['advice'])}"
              f" leak={int(r['leak'])} meta={int(r['meta'])}")
        print(f"  {r['body_text'][:args.show]}")

    stamp = time.strftime("%Y%m%d-%H%M%S")
    out = Path(args.out) if args.out else ROOT / "logs" / f"deep_probe_{stamp}.json"
    out.write_text(json.dumps({"rows": rows}, ensure_ascii=False, indent=1),
                   encoding="utf-8")
    print(f"\n明细: {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
