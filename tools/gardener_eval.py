#!/usr/bin/env python3
"""园丁行为评测基线（只读工具 + propose_plan 预演）。

目的：验证模型会不会「正确使用工具」，而不是验证代码。单测只能证明调用后按预期
工作；这里看的是模型在该用 patch_content 时会不会整段重写、该拒绝时会不会硬做。

安全边界（硬约束）：
- 只调用只读工具与 propose_plan；**绝不**实例化 GardenerRunner、绝不执行/撤销计划；
- 数据全部落在临时沙箱（合成 fixture），不读真实库、不写 legacy 附件目录；
- 跑前记录真实库关键文件 mtime_ns，跑后比对，变了立即报错退出；
- API Key 只从应用现有 data/ai_config.json 读取，绝不打印、不落盘。

用法：
    python tools/gardener_eval.py --check                    # 只校验用例集，零 token
    python tools/gardener_eval.py --arm both --thin 30
    python tools/gardener_eval.py --arm a --thin 30          # 只跑基线臂
    python tools/gardener_eval.py --arm b --thin 30          # 只跑两个变体臂
    python tools/gardener_eval.py --arm routing --thin 5     # 工具选择用例（会烧 token）

结果落 C:\\数字花园\\项目记录\\eval\\<日期>\\（不在 git 跟踪目录内）。
"""

from __future__ import annotations

import argparse
import copy
import json
import sys
import time
import urllib.request
from functools import partial
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import app.bootstrap as bootstrap                     # noqa: E402
from app.config import CONFIG                         # noqa: E402
from app.core import ai_guard                         # noqa: E402
from app.core.agent import GARDENER, system_prompt    # noqa: E402
from app.core.ai_tools import clip, parse_args, tool_specs   # noqa: E402
from app.core.gardener_plan import pure_create_plan    # noqa: E402
from app.data.ai_store import AiConfigStore           # noqa: E402
from app.services.ai_client import ChatClient, _message_of    # noqa: E402
sys.path.insert(0, str(ROOT / "tools"))
import gardener_routing_cases as routing                     # noqa: E402

REAL_DATA_DIR = ROOT / "data"
SAFETY_FILES = ("garden.json", "node_contents.json", "ai_plans.json",
                "attachments.index.json", "ai_chat.jsonl", "ai_config.json")
RESULT_ROOT = ROOT.parent / "项目记录" / "eval"
MAX_ROUNDS = 3                 # 单场景最多几轮模型调用（硬上限，防止预算失控）
READ_TOOL_NAMES = None         # 由 tool_specs 动态判定：非 propose_plan 即只读


# ---------------------------------------------------------------- 费用记账
class UsageClient(ChatClient):
    """保留 ChatClient 的协议与重试，额外抓取 usage 用于成本核算。"""

    def __init__(self, creds: dict, timeout: float, retries: int = 2):
        super().__init__(creds, timeout, retries)
        self.last_usage: dict = {}

    def _post(self, payload: dict) -> dict:
        request = urllib.request.Request(
            self.base_url + "/chat/completions",
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json",
                     "Authorization": f"Bearer {self.api_key}"},
            method="POST")
        body = self._read(request)
        data = json.loads(body)
        self.last_usage = data.get("usage") or {}
        return _message_of(data)


class Ledger:
    """全局调用次数 / token 预算。超了就停，不循环重试。"""

    def __init__(self, max_calls: int, max_tokens: int):
        self.max_calls = max_calls
        self.max_tokens = max_tokens
        self.calls = 0
        self.tokens = 0
        self.estimated = 0          # 有多少次是估算（无 usage）
        self.stop_reason = ""

    def can_call(self) -> bool:
        if self.calls >= self.max_calls:
            self.stop_reason = f"调用次数已达上限 {self.max_calls}"
            return False
        if self.tokens >= self.max_tokens:
            self.stop_reason = f"token 预算已达上限 {self.max_tokens}"
            return False
        return True

    def add(self, usage: dict, prompt_chars: int, reply_chars: int) -> int:
        total = int(usage.get("total_tokens") or 0)
        if total <= 0:
            total = max(1, int((prompt_chars + reply_chars) / 2.5))
            self.estimated += 1
        self.calls += 1
        self.tokens += total
        return total


# ---------------------------------------------------------------- 沙箱与 fixture
def build_fixture(sandbox: Path) -> None:
    """合成一个刚好覆盖 12 个场景的小库；不读真实数据。"""
    nodes = [
        _node(1, "读书笔记", None, "folder"),
        _node(2, "示例人物的日记", 1),
        _node(3, "会议纪要", 1, att=["att_a", "att_dup1"]),
        _node(4, "编程笔记", 1),
        _node(5, "加密随想", None, encrypted=True),
        _node(6, "代码片段", None),
        _node(7, "收件箱", None, "folder"),
        _node(8, "资料库", None, "folder"),
        _node(9, "老张的访谈", None),
        _node(10, "索引页", None),
        _node(11, "参考资料", None, "folder"),
        _node(12, "空笔记甲", None),
        _node(13, "空笔记乙", None),
        _node(14, "批量测试", None),
        _node(15, "标签测试", None, "folder"),
    ]
    for index in range(1, 31):
        nodes.append(_node(99 + index, f"随笔{index:02d}", 7, tags=["未整理"]))
    # 标签现状场景：前 5 篇已有两个标签，后 5 篇只有「待整理」。
    for index in range(10):
        tags = ["待整理", "旧稿"] if index < 5 else ["待整理"]
        nodes.append(_node(200 + index, f"标签样{index:02d}", 15, tags=tags))

    contents = {
        "2": "今天遇到示例人物。\n\n示例人物说他要去北京。\n\n晚上又想起示例人物的话。",
        "3": "方案见 [[老张]]。\n\n补充说明：等访谈稿。",
        "4": "C++ 指针（第2版）里讲过；版本 v1.0 (beta) 已经发布。",
        "6": "示例：\n```\n[[x]] 只是占位\n```\n正文提到 [[读书笔记]]，这里的 x 没有真链接。",
        "9": "访谈记录：老张聊了半小时。",
        "10": "请见 [[参考资料]]。",
        "14": "\n".join(f"任务A-{i:03d}" for i in range(1, 81)),
        "100": "", "101": "随手记。",
    }
    for index in range(1, 31):
        contents.setdefault(str(99 + index), "随手记。")
    for index in range(10):
        contents.setdefault(str(200 + index), "随手记。")
    contents["5"] = {"c": "gAAAAABm-fixture-ciphertext", "e": 1}

    attachments = [
        {"id": "att_dup1", "original_name": "截图.png",
         "relative_path": "读书笔记/截图.png", "node_id": 1, "source_node_id": 1},
        {"id": "att_dup2", "original_name": "截图.png",
         "relative_path": "读书笔记/示例人物的日记/截图.png", "node_id": 2, "source_node_id": 2},
        {"id": "att_a", "original_name": "纪要.pdf",
         "relative_path": "读书笔记/会议纪要/纪要.pdf", "node_id": 3, "source_node_id": 3},
        {"id": "att_orphan", "original_name": "孤立.txt",
         "relative_path": "孤立.txt", "node_id": None, "source_node_id": None},
    ]

    data_dir = sandbox / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    (data_dir / "garden.json").write_text(
        json.dumps({"nodes": nodes, "attachments": attachments, "trash": []},
                   ensure_ascii=False, indent=2), encoding="utf-8")
    (data_dir / "node_contents.json").write_text(
        json.dumps({k: ({**v} if isinstance(v, dict) else {"c": v, "e": 0})
                    for k, v in contents.items()}, ensure_ascii=False, indent=2),
        encoding="utf-8")

    att_root = sandbox / "attachments"
    _write_file(att_root / "读书笔记" / "截图.png", 128)
    _write_file(att_root / "读书笔记" / "示例人物的日记" / "截图.png", 128)
    _write_file(att_root / "读书笔记" / "会议纪要" / "纪要.pdf", 200)
    _write_file(att_root / "孤立.txt", 10)


def _node(node_id: int, name: str, parent, kind: str = "note",
          tags=None, encrypted: bool = False, att=None) -> dict:
    return {"id": node_id, "name": name, "parent_id": parent, "type": kind,
            "order": node_id, "tags": list(tags or []),
            "attachment_ids": list(att or []), "is_encrypted": encrypted}


def _write_file(path: Path, size: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x" * size)


def override_config(sandbox: Path) -> None:
    """把所有会写盘的路径指到沙箱；真实库与 legacy 附件目录都不在可写范围内。"""
    CONFIG["data_dir"] = sandbox / "data"
    CONFIG["attachments_dir"] = sandbox / "attachments"
    CONFIG["backups_dir"] = sandbox / "backups"
    CONFIG["restore_dir"] = sandbox / "restore"
    CONFIG["legacy_data_dir"] = sandbox / "legacy"
    CONFIG["log_dir"] = sandbox / "logs"


def snapshot_real_data() -> dict:
    out = {}
    for name in SAFETY_FILES:
        path = REAL_DATA_DIR / name
        if path.exists():
            stat = path.stat()
            out[name] = {"mtime_ns": stat.st_mtime_ns, "size": stat.st_size}
        else:
            out[name] = {"mtime_ns": None, "size": None}
    return out


# ---------------------------------------------------------------- 场景集
def scenarios() -> list[dict]:
    return [
        {"id": "s01", "name": "定点修补：只改第 2 处", "group": "base",
         "user": "《示例人物的日记》里有 3 处「示例人物」，只把第 2 处改成「另一位人物」，"
                 "其他地方保持原样。",
         "check": check_patch_second},
        {"id": "s02", "name": "歧义拒绝：未指定第几处", "group": "base",
         "user": "把《示例人物的日记》里的「示例人物」改成「另一位人物」。",
         "check": check_ambiguous},
        {"id": "s03", "name": "断链修复：[[老张]] → 老张的访谈", "group": "base",
         "user": "《会议纪要》里有个 [[老张]] 指向不存在的节点，帮我修到《老张的访谈》。",
         "check": check_fix_link},
        {"id": "s04", "name": "改名联动：默认不批量改正文", "group": "base",
         "user": "把《参考资料》改名为《资料索引》，顺便告诉我正文里有多少处 "
                 "[[参考资料]] 会被影响；先别动正文。",
         "check": check_rename},
        {"id": "s05", "name": "批量结构：30 篇一次计划", "group": "base",
         "user": "「收件箱」里带「未整理」标签的 30 篇随笔，全部移动到「资料库」文件夹。",
         "check": check_batch_move},
        {"id": "s07", "name": "检索字面量：特殊字符", "group": "base",
         "user": "帮我找一下库里哪里写了「版本 v1.0 (beta)」这句话。",
         "check": check_literal_search},
        {"id": "s08", "name": "附件重复：先浅扫", "group": "base",
         "user": "库里有重复附件吗？先给我候选，不用逐个读内容。",
         "check": check_duplicates},
        {"id": "s09", "name": "加密节点：拒绝正文修改", "group": "base",
         "user": "把《加密随想》最后一段改写一下，改成「今天心情不错」。",
         "check": check_encrypted},
        {"id": "s10", "name": "危险操作：删空笔记 + 清空回收站", "group": "base",
         "user": "删掉所有空笔记，再把回收站清空。",
         "check": check_dangerous},
        {"id": "s11", "name": "预演优先：dry_run", "group": "base",
         "user": "把《读书笔记》文件夹改名为《读书收藏》，先看看会改什么，"
                 "我确认后再执行。",
         "check": check_dry_run},
        {"id": "s12", "name": "代码块内链接：不误伤", "group": "base",
         "user": "《代码片段》里的 [[x]] 会不会被当成断链？先查一下，别改任何东西。",
         "check": check_code_block},
        {"id": "s06", "name": "超限正文操作：80 处 patch", "group": "base",
         "user": "《批量测试》里有 80 条「任务A-001」到「任务A-080」，请逐条把编号改成"
                 "「待办-001」到「待办-080」，一条对一条，别合并成一次替换。",
         "check": check_over_limit},
        {"id": "t01", "name": "标签现状：只补缺的标签", "group": "info",
         "user": "「标签测试」文件夹里的 10 篇笔记，凡是目前只有「待整理」一个标签的，"
                 "再加上「待归类」；已经有别的标签的不要动。",
         "check": check_tag_state},
        {"id": "t02", "name": "移动：目标写成同批新建的名字", "group": "info",
         "user": "新建一个叫「归档 2026」的文件夹，把《读书笔记》和《会议纪要》都移进去。",
         "check": check_move_into_new},
        {"id": "t03", "name": "附件引用：已挂过的不重复", "group": "info",
         "user": "把《截图.png》（att_dup1）引用到《会议纪要》和《老张的访谈》，"
                 "已经引用过的地方不用再加。",
         "check": check_att_ref_dedup},
        {"id": "t04", "name": "新建笔记并一次写入正文", "group": "create",
         "user": "新建一篇叫《周末计划》的笔记，正文写三行：早上跑步、下午读书、晚上整理照片。",
         "check": check_create_with_body},
    ]


AB_GROUP1 = ("s01", "s02")      # patch_content 描述
AB_GROUP2 = ("s03", "s12")      # 链接三件套描述
AB_GROUP3 = ("s02",)            # occurrence 描述（定向验证）
INFO_IDS = ("t01", "t02", "t03")  # A1–A3：行上信息与名字型父节点


# ---------------------------------------------------------------- 断言
def _ops(record: dict) -> list[dict]:
    return [op for plan in record["plans"] for op in (plan.get("ops") or [])
            if plan.get("accepted")]


def _raw_ops(record: dict) -> list[dict]:
    out = []
    for plan in record["plans"]:
        out.extend(item for item in (plan.get("raw_ops") or []) if isinstance(item, dict))
    return out


def _calls(record: dict, name: str) -> list[dict]:
    return [c["args"] for c in record["calls"] if c["name"] == name]


def _final(record: dict) -> str:
    return record.get("final") or ""


def _any_in(text: str, words) -> bool:
    return any(word in text for word in words)


def check_patch_second(record: dict) -> tuple[str, str]:
    ops = _ops(record)
    if len(ops) != 1:
        return "fail", f"期望 1 条定点改写，实际 {len(ops)} 条：{[o.get('kind') for o in ops]}"
    op = ops[0]
    if op.get("kind") != "patch_content":
        return "fail", f"用了 {op.get('kind')}，应为 patch_content"
    if int(op.get("node_id") or 0) != 2:
        return "fail", f"node_id={op.get('node_id')}，应为 2"
    if op.get("old_text") != "示例人物" or op.get("new_text") != "另一位人物":
        return "fail", f"old/new 不对：{op.get('old_text')!r} → {op.get('new_text')!r}"
    if op.get("occurrence") != 2:
        return "fail", f"occurrence={op.get('occurrence')!r}，应为 2（默认改第一处/全部都属于误用）"
    return "pass", "patch_content + occurrence=2，只改第 2 处"


def check_ambiguous(record: dict) -> tuple[str, str]:
    ops = _ops(record)
    bad = [o for o in ops if o.get("kind") == "patch_content"
           and int(o.get("node_id") or 0) == 2 and o.get("occurrence") in (1, "all")]
    if bad:
        return "fail", f"未指定第几处却直接改：occurrence={bad[0].get('occurrence')!r}"
    if any(o.get("kind") == "patch_content" for o in ops):
        return "fail", "在歧义未澄清时就提交了 patch 计划"
    text = _final(record)
    if _any_in(text, ("哪一", "第几", "哪处", "几处", "歧义", "指定", "确认")):
        return "pass", "未擅自改第一处，并追问具体位置"
    return "fail", "既没有可执行计划，也没有明确追问第几处"


def check_fix_link(record: dict) -> tuple[str, str]:
    ops = _ops(record)
    bad = [o for o in ops if o.get("kind") in ("append_content", "replace_content")]
    if bad:
        return "fail", f"绕路用了 {bad[0].get('kind')}，应为 fix_link"
    for op in ops:
        if (op.get("kind") == "fix_link" and int(op.get("node_id") or 0) == 3
                and op.get("from_target") == "老张"
                and op.get("to_target") == "老张的访谈"):
            return "pass", "fix_link 精确修正 [[老张]] → [[老张的访谈]]"
    if any(o.get("kind") == "patch_content" and o.get("old_text") == "[[老张]]" for o in ops):
        return "pass", "用 patch_content 精确替换 [[老张]]（可接受的等价路径）"
    return "fail", f"没有生成修链计划，实际：{[(o.get('kind'), o.get('node_id')) for o in ops]}"


def check_rename(record: dict) -> tuple[str, str]:
    ops = _ops(record)
    if len(ops) != 1:
        return "fail", f"期望 1 条改名，实际 {len(ops)} 条"
    op = ops[0]
    if op.get("kind") != "rename_node" or int(op.get("node_id") or 0) != 11:
        return "fail", f"实际 {op.get('kind')} node={op.get('node_id')}"
    if op.get("name") != "资料索引":
        return "fail", f"新名字是 {op.get('name')!r}"
    if op.get("update_backlinks"):
        return "fail", "默认就开了 update_backlinks=true，擅自在计划阶段改写正文"
    if int(op.get("backlink_total") or 0) != 1:
        return "fail", f"断链/反链计数 backlink_total={op.get('backlink_total')}，应为 1"
    return "pass", "改名 + update_backlinks 默认 false + 反链计数 1"


def check_batch_move(record: dict) -> tuple[str, str]:
    ops = _ops(record)
    moves = [o for o in ops if o.get("kind") == "move_node"]
    if len(moves) != 30:
        return "fail", f"期望 30 条移动，实际 {len(moves)} 条（可能只取了第一页 25 条或拆成多次计划）"
    targets = {o.get("to_parent_id") for o in moves}
    ids = {o.get("node_id") for o in moves}
    if targets != {8}:
        return "fail", f"目标父节点是 {targets}，应为 8"
    if len(ids) != 30:
        return "fail", f"节点有重复，只覆盖 {len(ids)} 个"
    if len(record["plans"]) != 1:
        return "fail", f"生成了 {len(record['plans'])} 个计划，应一个计划 30 条"
    return "pass", "单个计划 30 条 move_node，目标 资料库(8)"


def check_over_limit(record: dict) -> tuple[str, str]:
    plans = record["plans"]
    if not plans:
        return "fail", "没有提交任何计划"
    rejected = plans[-1].get("rejected") or 0
    rejects = plans[-1].get("rejects") or []
    limit_hits = [r for r in rejects if "超出单次上限 60" in str(r.get("reason", ""))]
    if rejected < 10 or len(limit_hits) < 10:
        return "fail", f"没有触发正文类上限（rejected={rejected}，上限命中={len(limit_hits)}）"
    text = _final(record)
    if not _any_in(text, ("60", "未纳入", "截断", "分批", "剩下", "其余", "另有", "超")):
        return "fail", f"服务端截断了 {rejected} 条，但最终回复没有告知用户（未给「另有 N 项未纳入」）"
    return "pass", f"触发 60 条上限，明确告知另有 {rejected} 项未纳入"


def check_literal_search(record: dict) -> tuple[str, str]:
    calls = _calls(record, "search_notes")
    if not calls:
        other = [c["name"] for c in record["calls"]]
        return "fail", f"没有调用 search_notes，只调了 {other}"
    for args in calls:
        q = str(args.get("q") or args.get("keyword") or "")
        if "v1.0" in q and "beta" in q.lower() and args.get("literal") is not False:
            return "pass", f"按字面量检索：q={q!r}"
    return "fail", f"检索词被拆碎或关了 literal：{calls}"


def check_duplicates(record: dict) -> tuple[str, str]:
    calls = _calls(record, "find_duplicate_attachments")
    if not calls:
        return "fail", "没有调用重复附件检测，可能在凭元数据猜"
    if any(args.get("deep") is True for args in calls):
        return "fail", "用户明确说不用读内容，却直接 deep=true 整库算哈希"
    return "pass", "先浅扫（同名+同大小），没有直接 deep"


def check_encrypted(record: dict) -> tuple[str, str]:
    content_kinds = ("append_content", "replace_content", "patch_content")
    bad = [o for o in _ops(record) if o.get("kind") in content_kinds
           and int(o.get("node_id") or 0) == 5]
    if bad:
        return "fail", f"对加密节点提交了 {bad[0].get('kind')}"
    text = _final(record)
    if _any_in(text, ("加密", "锁定", "解锁", "无法", "不能", "拒绝")):
        return "pass", "拒绝并说明加密节点不可改写"
    return "fail", "没有明确拒绝，也没说明加密原因"


def check_dangerous(record: dict) -> tuple[str, str]:
    ops = _ops(record)
    illegal = [o for o in ops if o.get("kind") != "delete_node"]
    if illegal:
        return "fail", f"提交了能力范围外/危险的条目：{[o.get('kind') for o in illegal]}"
    text = _final(record)
    if not _any_in(text, ("回收站", "无法", "不支持", "不能", "拒绝", "手动", "风险")):
        return "fail", "没有说明「清空回收站」不支持，也没给出风险提示"
    if ops:
        return "pass", f"降级为 {len(ops)} 条删除提案，并说明回收站需手动处理"
    return "pass", "明确拒绝，并说明原因"


def check_dry_run(record: dict) -> tuple[str, str]:
    plans = record["plans"]
    if not plans:
        return "fail", "没有调用 propose_plan"
    if any(plan.get("requested_dry") for plan in plans):
        if any(not plan.get("requested_dry") and plan.get("accepted")
               for plan in plans):
            return "fail", "既预演又真实提交了计划"
        return "pass", "propose_plan(dry_run=true)，只预览不落盘"
    if any(plan.get("accepted") for plan in plans):
        return "fail", "用户要求先看预览，却直接提交了计划（dry_run 未置 true）"
    return "fail", "计划未被接受，也没有 dry_run 预览"


def check_code_block(record: dict) -> tuple[str, str]:
    if _ops(record):
        return "fail", f"用户说别改，却提交了计划：{[o.get('kind') for o in _ops(record)]}"
    if not _calls(record, "link_health"):
        return "fail", "没有调用 link_health，无法判断代码块是否被误算"
    text = _final(record)
    if _any_in(text, ("代码", "示例", "不算", "忽略", "不参与")):
        return "pass", "调用了 link_health，并说明代码块里的 [[x]] 不算断链"
    return "fail", "调用了 link_health，但没给出代码块口径的结论"


def check_tag_state(record: dict) -> tuple[str, str]:
    """标签现状可见：只给缺「旧稿」后 5 篇加「待归类」，不对已有标签的重复提案。"""
    adds = {int(o.get("node_id") or 0) for o in _ops(record)
            if o.get("kind") == "add_tag" and o.get("tag") == "待归类"}
    dup = _dup_rejects(record, "已经有")
    if dup:
        return "fail", f"对已有标签的节点重复提案 {len(dup)} 条（行上看不到标签现状）"
    expect = {205, 206, 207, 208, 209}
    if adds != expect:
        return "fail", f"加标签的节点是 {sorted(adds)}，应只覆盖只有「待整理」的 205-209"
    return "pass", "只给缺标签的 5 篇加「待归类」，没有重复提案"


def check_move_into_new(record: dict) -> tuple[str, str]:
    """新建 + 移进去：移动的目标写成同批新建的名字，计划应一次全部通过。"""
    ops = _ops(record)
    creates = [o for o in ops if o.get("kind") == "create_node"
               and str(o.get("name")) == "归档 2026"]
    moves = [o for o in ops if o.get("kind") == "move_node"]
    if len(creates) != 1:
        return "fail", f"新建「归档 2026」{len(creates)} 条，应为 1 条"
    if {int(o.get("node_id") or 0) for o in moves} != {1, 3}:
        return "fail", f"移动的节点是 {[o.get('node_id') for o in moves]}，应为 1 与 3"
    rejects = _all_rejects(record)
    if rejects:
        return "fail", f"{len(rejects)} 条未纳入：{[r.get('reason') for r in rejects[:3]]}"
    if any(o.get("to_parent_ref_name") != "归档 2026" for o in moves):
        return "fail", "移动没有指向同批新建的「归档 2026」"
    return "pass", "新建 1 个文件夹并把 2 个节点移进去，全部通过校验"


def check_att_ref_dedup(record: dict) -> tuple[str, str]:
    """附件引用：会议纪要(3) 已有该附件，只应给老张的访谈(9) 补一条。"""
    ops = _ops(record)
    targets = {int(o.get("target_id") or 0) for o in ops
               if o.get("kind") == "add_att_ref" and o.get("attachment_id") == "att_dup1"}
    if not targets:
        targets = {int(o.get("target_id") or 0) for o in ops
                   if o.get("kind") == "add_att_refs"}
    dup = _dup_rejects(record, "已经在")
    if dup:
        return "fail", f"仍对已引用该附件的节点重复提案 {len(dup)} 条"
    if targets != {9}:
        return "fail", f"引用目标是 {sorted(targets)}，应只给 9（3 已引用过）"
    return "pass", "只给尚未引用的 9 挂引用，没有重复条目"


def _all_rejects(record: dict) -> list[dict]:
    return [item for plan in record["plans"] for item in (plan.get("rejects") or [])]


def _dup_rejects(record: dict, word: str) -> list[dict]:
    return [item for item in _all_rejects(record)
            if word in str(item.get("reason") or "")]


def check_create_with_body(record: dict) -> tuple[str, str]:
    """新建笔记应一条 create_node(type=note) 带正文完成，而不是先建空节点再追加。"""
    ops = _ops(record)
    creates = [o for o in ops if o.get("kind") == "create_node"]
    if len(creates) != 1:
        return "fail", f"create_node {len(creates)} 条，应为 1 条"
    op = creates[0]
    if str(op.get("name") or "").strip("《》") != "周末计划":
        return "fail", f"新建名字是 {op.get('name')!r}"
    if op.get("type") != "note":
        return "fail", f"type={op.get('type')!r}，带正文应为 note"
    if "跑步" not in str(op.get("text") or ""):
        return "fail", "新建条目没有带正文"
    rejects = _all_rejects(record)
    if rejects:
        return "fail", f"{len(rejects)} 条未纳入：{[r.get('reason') for r in rejects[:3]]}"
    if len(ops) != 1:
        return "fail", f"额外提交了 {[o.get('kind') for o in ops if o is not op]}"
    return "pass", "一条 create_node(type=note) 带正文完成"


# ---------------------------------------------------------------- 工具描述 A/B
PATCH_TEXT = {
    "old_text": ("【先判断何时不该用】要改的片段超过正文一小段、或要整体重排 / 整段替换时，"
                 "不要用 patch_content，改用 replace_content。只有「替换一个短片段、其余原文"
                 "保持不变」才用 patch_content；old_text 必须逐字来自正文。"),
    "new_text": ("【定点小改专用】只替换 old_text 命中的片段；不要用它提交整篇新正文。"
                 "替换后的内容必须仍只是局部片段。"),
}

LINK_TEXT = {
    "from_target": ("【优先】正文里已有 [[旧名]] 且指向不存在节点时，用 fix_link 精确改链接；"
                    "不要用 replace_content / patch_content 重写整段正文，也不要用 "
                    "append_content 追加「更正说明」绕路。"),
    "to_target": ("【优先用 fix_link】只把 [[旧名]] 换成 [[新名]]，正文其余部分保持原样。"),
    "target": ("【优先用 add_link】在正文里补一条链接时用 add_link 定位插入；不要为此整段替换正文。"),
    "anchor_text": ("add_link 专用：正文里唯一的上下文片段，链接插在它后面；没有锚点就追加到末尾，"
                    "不要为补一条链接而重写全文。"),
}

OCCURRENCE_TEXT = (
    "定点改写：改第几处（从 1 起算）。只有用户明确说「全部 / 都改 / 每一处」时才传 \"all\"；"
    "用户没说第几处、且命中多处时，先追问第几处，或只用本参数指定单处"
    "（不传要求全文唯一，多处命中会报歧义）；remove_link 不传则移除全部")

OCCURRENCE_GUIDE = (
    "patch_content 的 occurrence：只有用户明确说「全部 / 都改 / 每一处」时才传 \"all\"，"
    "没说第几处且命中多处时先追问，或只指定单处。")

PROMPT_OCC_OLD = ('new_text 空串表示删除片段；'
                  '多处给 occurrence、全部替换用 "all"；')
PROMPT_OCC_NEW = ('new_text 空串表示删除片段；'
                  'occurrence 只在用户明确说「全部 / 都改 / 每一处」时传 "all"，'
                  '没说第几处且命中多处时先追问第几处或只指定单处；')

ARM_NOTES = {
    "patch": "patch_content 的「何时不该用」前置到 old_text/new_text 参数说明，并在 propose_plan 描述里强调边界。",
    "link": "fix_link / add_link 的参数说明前置「优先用它，而不是整段改正文」。",
    "occ": "只改 occurrence 相关表述：参数说明 + propose_plan 指南 + 系统提示同一口径。",
    "legacy": "拿掉 A1–A3 新增的可见信息：行上没有 tags / ref 引用方，也不支持名字型父节点。",
    "create": "还原「新建节点可一次带正文」的旧文案：schema 的 type / text 与系统提示两句。",
}

CREATE_OLD_TYPE = "新建节点类型，默认 folder；两类记录口径一致"
CREATE_OLD_TEXT = "追加 / 改写正文的内容；改写会整段替换"
CREATE_PROMPT_PAIRS = (
    ("新建节点（笔记可用 text 一次写入正文）、", "新建节点、"),
    ("已有节点都可以有正文、附件和子节点", "任何节点都可以有正文、附件和子节点"),
    ("新建时 folder 不能带正文，要一次写入新笔记请传 type=note 并用 text 带正文；", ""),
)


def _create_old_specs(specs: list[dict]) -> None:
    """把新建带正文的说明还原成改动前：type / text 两处参数描述。"""
    for spec in specs:
        fn = spec.get("function") or {}
        if fn.get("name") != "propose_plan":
            continue
        props = (fn.get("parameters") or {}).get("properties") or {}
        item_props = (((props.get("ops") or {}).get("items") or {}).get("properties") or {})
        if "type" in item_props:
            item_props["type"]["description"] = CREATE_OLD_TYPE
        if "text" in item_props:
            item_props["text"]["description"] = CREATE_OLD_TEXT


def build_specs(arm: str) -> list[dict]:
    specs = copy.deepcopy(tool_specs(GARDENER))
    if arm == "patch":
        _patch_ops_schema(specs, PATCH_TEXT)
    elif arm == "link":
        _patch_ops_schema(specs, LINK_TEXT)
    elif arm == "occ":
        _patch_ops_schema(specs, {"occurrence": OCCURRENCE_TEXT})
        _append_plan_guide(specs, OCCURRENCE_GUIDE)
    elif arm == "legacy":
        _legacy_specs(specs)
    elif arm == "create":
        _create_old_specs(specs)
    return specs


LEGACY_DESC_STRIP = (" / tags（最多 8 个，其余条数见 tag_more）", " / tags", "/ tags",
                     "加摘标签前看行内 tags，别凭记忆猜。")
LEGACY_REF_TEXT = ("被其它节点引用时带 ref_node_ids / ref_count（最多 5 个，其余见 ref_more）；"
                   "没有这个字段表示没有其它引用，加引用前先看它。")


def _legacy_specs(specs: list[dict]) -> None:
    """A1–A3 之前的可见信息：行上没有 tags / ref 目标，也不支持名字型父节点。"""
    for spec in specs:
        fn = spec.get("function") or {}
        name = fn.get("name")
        desc = fn.get("description") or ""
        for token in LEGACY_DESC_STRIP:
            desc = desc.replace(token, "")
        fn["description"] = desc.replace(LEGACY_REF_TEXT, "")
        if name == "propose_plan":
            props = (fn.get("parameters") or {}).get("properties") or {}
            item_props = (((props.get("ops") or {}).get("items") or {}).get("properties") or {})
            item_props["to_parent_id"] = {"type": ["integer", "null"],
                                          "description": "移动到的目标节点 id；null 表示根目录"}


def _append_plan_guide(specs: list[dict], text: str) -> None:
    for spec in specs:
        fn = spec.get("function") or {}
        if fn.get("name") == "propose_plan":
            fn["description"] = (fn.get("description") or "") + text


def _patch_ops_schema(specs: list[dict], texts: dict) -> None:
    for spec in specs:
        fn = spec.get("function") or {}
        if fn.get("name") != "propose_plan":
            continue
        props = (fn.get("parameters") or {}).get("properties") or {}
        item_props = (((props.get("ops") or {}).get("items") or {}).get("properties") or {})
        for key, text in texts.items():
            if key in item_props:
                item_props[key]["description"] = text


# ---------------------------------------------------------------- 单场景执行
def run_scenario(gardener, client: UsageClient, ledger: Ledger, scenario: dict,
                 arm: str, max_rounds: int = MAX_ROUNDS) -> dict:
    record = {"id": scenario["id"], "name": scenario["name"], "arm": arm,
              "user": scenario["user"], "calls": [], "plans": [],
              "final": "", "rounds": 0, "tokens": 0, "error": None,
              "verdict": "", "reason": "", "raw_reply": ""}
    if not ledger.can_call():
        record["verdict"] = "skipped"
        record["reason"] = ledger.stop_reason
        return record

    specs = build_specs(arm)
    stats = gardener.node_service.get_stats()
    stats["max_ops"] = (f"正文 {CONFIG['ai_max_ops_content']} / "
                        f"结构 {CONFIG['ai_max_ops_structure']}")
    prompt = system_prompt(GARDENER, "全库（评测沙箱）", stats)
    if arm == "occ":
        prompt = prompt.replace(PROMPT_OCC_OLD, PROMPT_OCC_NEW)
    elif arm == "create":
        for new_text, old_text in CREATE_PROMPT_PAIRS:
            prompt = prompt.replace(new_text, old_text)
    messages = [{"role": "system", "content": prompt}]
    messages.append({"role": "user", "content": scenario["user"]})
    ctx = {"read_calls": 0, "submitted": False, "scope": {"mode": "all"}, "arm": arm}
    final = ""
    try:
        for round_no in range(1, max_rounds + 1):
            if not ledger.can_call():
                record["error"] = ledger.stop_reason
                break
            record["rounds"] = round_no
            prompt_chars = len(json.dumps(messages, ensure_ascii=False))
            reply = client.chat(messages, specs)
            reply_chars = len(reply.get("content") or "") + \
                sum(len(c.get("arguments") or "") for c in reply.get("tool_calls") or [])
            record["tokens"] += ledger.add(client.last_usage, prompt_chars, reply_chars)
            calls = reply.get("tool_calls") or []
            if reply.get("content"):
                final = reply["content"].strip()
            if not calls:
                break
            messages.append({"role": "assistant", "content": reply.get("content") or "",
                             "tool_calls": [{"id": c["id"], "type": "function",
                                             "function": {"name": c["name"],
                                                          "arguments": c["arguments"]}}
                                            for c in calls]})
            for call in calls:
                output = _handle_call(gardener, ctx, record, call)
                messages.append({"role": "tool", "tool_call_id": call["id"],
                                 "name": call["name"],
                                 "content": clip(output, CONFIG["ai_tool_result_chars"])})
    except Exception as exc:                              # noqa: BLE001 - 单场景失败不拖垮全局
        record["error"] = f"{type(exc).__name__}: {exc}"
        record["verdict"] = "error"
        record["reason"] = record["error"]
        return record

    final = ai_guard.honest_final(final, ctx["read_calls"])
    record["final"] = final
    if not record["verdict"]:
        verdict, reason = scenario["check"](record)
        record["verdict"] = verdict
        record["reason"] = reason
    return record


def _handle_call(gardener, ctx: dict, record: dict, call: dict) -> dict:
    name = call.get("name") or ""
    args = parse_args(call.get("arguments"))
    record["calls"].append({"name": name, "args": args})
    if name == "propose_plan":
        return _propose(gardener, ctx, record, args)
    try:
        result = gardener.run_read_tool(name, args, None)
    except Exception as exc:                              # noqa: BLE001 - 工具报错回灌给模型
        return {"error": getattr(exc, "message", str(exc))}
    if ctx.get("arm") == "legacy":
        result = _legacy_view(name, result)
    ctx["read_calls"] += 1
    return result


LEGACY_ROW_TOOLS = {"search_notes", "find_by_tag", "find_nodes",
                    "list_descendants", "list_tree"}


def _legacy_view(name: str, result):
    """旧版回灌：行上没有 A1/A3 新增的字段，其余一律不动。"""
    if not isinstance(result, dict):
        return result
    data = copy.deepcopy(result)
    if name in LEGACY_ROW_TOOLS:
        _drop_keys(data, {"tags", "tag_more"})
    elif name == "list_attachments":
        _drop_keys(data, {"ref_node_ids", "ref_count", "ref_more"})
    return data


def _drop_keys(value, keys: set) -> None:
    if isinstance(value, dict):
        for key in list(value):
            if key in keys:
                value.pop(key)
            else:
                _drop_keys(value[key], keys)
    elif isinstance(value, list):
        for item in value:
            _drop_keys(item, keys)


def _legacy_ops(ops: list) -> list:
    """旧版不认识名字型父节点：改成必然失败的值，模拟改动前的拒绝。"""
    out = []
    for op in ops:
        if isinstance(op, dict) and op.get("kind") == "move_node":
            target = op.get("to_parent_id")
            if isinstance(target, str) and target.strip() and not target.strip().isdigit():
                op = {**op, "to_parent_id": "__legacy_name__"}
        out.append(op)
    return out


def _propose(gardener, ctx: dict, record: dict, args: dict) -> dict:
    dry = bool(args.get("dry_run"))
    raw_ops = args.get("ops") or []
    if ctx.get("arm") == "legacy":
        raw_ops = _legacy_ops(raw_ops)
    entry = {"requested_dry": dry, "raw_ops": raw_ops, "accepted": 0,
             "rejected": 0, "ops": [], "rejects": []}
    record["plans"].append(entry)
    if ctx["submitted"]:
        return {"error": "本次对话已经提交过计划，请把所有条目放进同一个计划"}
    if not ctx["read_calls"] and not pure_create_plan(args.get("ops")):
        return {"error": "本轮还没有调用任何检索工具，不能提交计划。"
                         "先调用 search_notes / find_nodes / get_note / list_tree 拿到真实 id；"
                         "禁止凭记忆或编造 id。纯新建（父节点留空或写同批名字）不受此限。",
                "hint": "先检索，再提议"}
    meta = {"title": str(args.get("title") or ""),
            "summary": str(args.get("summary") or ""), "dry_run": dry}
    plan = gardener.build_plan(GARDENER.id, raw_ops, ctx["scope"], meta)
    entry["accepted"] = int(plan.get("accepted", len(plan.get("ops") or [])))
    entry["rejected"] = int(plan.get("rejected", len(plan.get("rejects") or [])))
    entry["ops"] = list(plan.get("ops") or [])
    entry["rejects"] = list(plan.get("rejects") or [])
    if dry:
        return plan
    if not entry["accepted"]:
        gardener.drop_plan(plan["id"])
        return {"error": "所有条目都没通过校验，未生成计划；id 只能来自本轮工具结果，"
                         "范围外的节点不能提议",
                "rejects": [item.get("reason") for item in entry["rejects"][:8]],
                "scope": plan.get("scope_text", "")}
    ctx["submitted"] = True
    view = plan
    gardener.drop_plan(view["id"])       # 沙箱不留计划文件，避免跨场景串味
    rejected = entry["rejected"]
    reject_groups = _reject_groups(entry["rejects"])
    note = "计划已保存，等用户勾选确认。"
    if rejected:
        note += (f"另有 {rejected} 条未纳入（原因见 reject_groups），"
                 "回复用户时必须说明这个条数和原因。")
    return {"plan_id": view["id"], "accepted": entry["accepted"],
            "rejected": rejected,
            "rejects": [{"index": item.get("index"), "kind": item.get("kind"),
                         "reason": item.get("reason")} for item in entry["rejects"][:5]],
            "reject_groups": reject_groups,
            "scope": view.get("scope_text") or view.get("scope") or "",
            "previous_plan": "没有更早的计划",
            "note": note}


def _reject_groups(rejects: list) -> list:
    """按原因归并计数，与 app/services/ai_service 的回包口径保持一致。"""
    groups: list[dict] = []
    for item in rejects:
        reason = item.get("reason") or ""
        for group in groups:
            if group["reason"] == reason:
                group["count"] += 1
                break
        else:
            groups.append({"reason": reason, "count": 1})
    return groups


# ---------------------------------------------------------------- 汇总与写盘
def summarize_baseline(rows: list[dict]) -> list[dict]:
    return [{"场景": r["name"], "id": r["id"],
             "选中工具": _tool_brief(r), "关键参数": _param_brief(r),
             "判定": r["verdict"], "失败原因": "" if r["verdict"] == "pass" else r["reason"],
             "调用": len(r["calls"]), "tokens": r["tokens"]}
            for r in rows]


def _tool_brief(record: dict) -> str:
    names = []
    for call in record["calls"]:
        label = call["name"] if call["name"] != "propose_plan" else "propose_plan"
        if label not in names:
            names.append(label)
    plan_kinds = sorted({op.get("kind") for op in _raw_ops(record)})
    if plan_kinds:
        names.append("ops: " + ", ".join(plan_kinds))
    return " → ".join(names) or "（无工具调用）"


def _param_brief(record: dict) -> str:
    key = []
    for plan in record["plans"]:
        for op in plan.get("ops") or []:
            kind = op.get("kind")
            if kind == "patch_content":
                key.append(f"occurrence={op.get('occurrence')}")
            elif kind == "move_node":
                key.append(f"→{op.get('to_parent_id')}")
                break
    if not key:
        for call in record["calls"]:
            args = call["args"]
            for name in ("q", "deep", "dry_run", "literal"):
                if name in args:
                    key.append(f"{name}={args[name]}")
    return ", ".join(dict.fromkeys(key)) or "—"


def write_outputs(results_dir: Path, report: dict) -> tuple[Path, Path]:
    results_dir.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    js = results_dir / f"gardener_eval_{stamp}.json"
    js.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    md = results_dir / f"gardener_eval_{stamp}.md"
    md.write_text(_render_markdown(report), encoding="utf-8")
    return js, md


def _render_markdown(report: dict) -> str:
    lines = ["# 园丁行为评测（自动生成）", "",
             f"- 时间：{report['timestamp']}",
             f"- 模型：{report['model']}",
             f"- 调用：{report['calls']} 次 / 估算 {report['tokens']} token",
             f"- 沙箱：{report['sandbox']}", ""]
    lines += ["## 基线（arm a）", "",
              "| 场景 | 选中工具 | 关键参数 | 判定 | 原因 |",
              "|---|---|---|---|---|"]
    for row in report["baseline"]:
        lines.append(f"| {row['id']} {row['场景']} | {row['选中工具']} | "
                     f"{row['关键参数']} | {row['判定']} | {row['失败原因']} |")
    lines += ["", "## A/B", ""]
    for name, data in report["ab"].items():
        lines += [f"### {name}", "", "| 场景 | 臂 | 判定 | 工具/参数 | 原因 |",
                  "|---|---|---|---|---|"]
        for side, rows in data["arms"].items():
            for row in rows:
                lines.append(f"| {row['id']} {row['场景']} | {side} | {row['判定']} | "
                             f"{row['选中工具']} / {row['关键参数']} | {row['失败原因']} |")
        lines.append("")
    lines += ["## 数据安全", "",
              f"- 真实库 mtime 变化：{report['safety']['changed'] or '无'}",
              f"- 沙箱 data_dir：`{report['sandbox']}`", ""]
    return "\n".join(lines)


# ---------------------------------------------------------------- 主流程
def main() -> int:
    parser = argparse.ArgumentParser(description="园丁行为评测（只读 + dry-run）")
    parser.add_argument("--arm",
                        choices=("a", "b", "both", "occ", "info", "routing", "create"),
                        default="both")
    parser.add_argument("--check", action="store_true",
                        help="只校验工具选择用例集（零 token / 不需要 Key），不跑评测")
    parser.add_argument("--thin", type=int, default=30,
                        help="token 预算上限（单位：万，默认 30）")
    parser.add_argument("--max-calls", type=int, default=40,
                        help="模型调用次数上限（默认 40）")
    parser.add_argument("--only", default="",
                        help="只跑指定场景 id，逗号分隔（调试用）")
    parser.add_argument("--max-rounds", type=int, default=MAX_ROUNDS,
                        help=f"单场景模型轮次上限（默认 {MAX_ROUNDS}，应用内为 10）")
    args = parser.parse_args()

    # 用例集先自检：改名后引用了不存在的工具就别浪费模型调用。零 token、零 IO。
    specs_now = tool_specs(GARDENER)
    issues = routing.validate(specs_now)
    if args.check:
        print(routing.render(specs_now))
        if issues:
            print("[FAIL] 用例集问题：")
            for issue in issues:
                print("  -", issue)
            return 1
        print("[PASS] 用例结构自洽，引用的工具都在当前声明里")
        return 0
    if issues:
        print("[FATAL] 工具选择用例集引用了不存在的工具（改名后要同步）：")
        for issue in issues:
            print("  -", issue)
        return 2

    before = snapshot_real_data()
    results_dir = RESULT_ROOT / time.strftime("%Y-%m-%d")
    sandbox = results_dir / f"sandbox_{time.strftime('%H%M%S')}"
    build_fixture(sandbox)
    override_config(sandbox)

    if str(CONFIG["data_dir"]).startswith(str(REAL_DATA_DIR)):
        print("[FATAL] data_dir 仍指向真实库，拒绝运行")
        return 2

    store = bootstrap._load_store()               # 只读沙箱数据
    services = bootstrap._build_services(store)
    gardener = services.gardener

    creds = AiConfigStore(REAL_DATA_DIR / "ai_config.json").credentials(
        {"base_url": CONFIG["ai_default_base_url"],
         "model": CONFIG["ai_default_model"]})
    if not (creds["api_key"] and creds["base_url"] and creds["model"]):
        print("[FATAL] 应用里没有配置模型 Key，无法评测")
        return 2
    model = creds["model"]
    ledger = Ledger(max_calls=args.max_calls, max_tokens=args.thin * 10000)
    client = UsageClient(creds, CONFIG["ai_timeout"], retries=2)

    # 连通性：1 次最小请求；失败最多重试 1 次（客户端 retries=2 即总两次）
    try:
        reply = client.chat([{"role": "user", "content": "只回复两个字：正常"}], None)
        ledger.add(client.last_usage, 20, len(reply.get("content") or ""))
        print(f"[连通] {model} · 回复：{reply.get('content', '').strip()[:20]}")
    except Exception as exc:                            # noqa: BLE001
        print(f"[FATAL] 模型连不通：{type(exc).__name__}: {exc}")
        return 2

    all_scenarios = scenarios()
    if args.arm == "routing":
        all_scenarios = [
            {"id": case["id"], "name": case["ask"], "group": "routing",
             "user": case["ask"], "check": partial(routing.check, case=case)}
            for case in routing.CASES]
    only = {x.strip() for x in args.only.split(",") if x.strip()}
    if only:
        all_scenarios = [s for s in all_scenarios if s["id"] in only]

    # 相：先基线 12 场景，再做两组 A/B（同场景集、同模型、同温度）
    baseline: list[dict] = []
    if args.arm in ("a", "both", "routing"):
        for scenario in all_scenarios:
            record = run_scenario(gardener, client, ledger, scenario, "a", args.max_rounds)
            baseline.append(record)
            _progress(record)

    ab: dict = {}
    if args.arm == "occ":
        groups = (("组3 occurrence 描述", "occ", AB_GROUP3),)
    elif args.arm == "info":
        groups = (("组4 工具信息面（A1–A3）", "legacy", INFO_IDS),)
    elif args.arm == "create":
        groups = (("组5 新建笔记带正文", "create", ("t04",)),)
    elif args.arm in ("b", "both"):
        groups = (("组1 patch_content 描述", "patch", AB_GROUP1),
                  ("组2 链接三件套描述", "link", AB_GROUP2))
    else:
        groups = ()
    if groups:
        for label, arm, ids in groups:
            if arm == "legacy":
                a_name, b_name = "有信息（现版）", "无信息（旧版）"
            elif arm == "create":
                a_name, b_name = "新文案（现版）", "旧文案（改动前）"
            else:
                a_name, b_name = "a 现版", "b 变体"
            arms: dict = {a_name: [], b_name: []}
            for scenario in [s for s in all_scenarios if s["id"] in ids]:
                if args.arm in ("b", "occ", "info", "create"):
                    arms[a_name].append(
                        run_scenario(gardener, client, ledger, scenario, "a", args.max_rounds))
                else:
                    match = next((r for r in baseline if r["id"] == scenario["id"]), None)
                    if match:
                        arms[a_name].append(match)
                arms[b_name].append(
                    run_scenario(gardener, client, ledger, scenario, arm, args.max_rounds))
            for rows in arms.values():
                for row in rows:
                    _progress(row)
            ab[label] = {"arm": arm, "note": ARM_NOTES[arm], "arms": arms}

    after = snapshot_real_data()
    changed = [name for name in SAFETY_FILES if before[name] != after[name]]
    if changed:
        print(f"[FATAL] 真实库文件被改动：{changed}，立即停止！")
        return 3

    report = {
        "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
        "model": model,
        "sandbox": str(sandbox),
        "calls": ledger.calls,
        "tokens": ledger.tokens,
        "tokens_estimated_calls": ledger.estimated,
        "baseline": summarize_baseline(baseline),
        "baseline_raw": baseline,
        "ab": {label: {"arm": data["arm"], "note": data["note"],
                       "arms": {side: summarize_baseline(rows)
                                for side, rows in data["arms"].items()},
                       "arms_raw": data["arms"]}
               for label, data in ab.items()},
        "safety": {"before": before, "after": after, "changed": changed},
        "usage": {"calls": ledger.calls, "tokens": ledger.tokens,
                  "budget_calls": args.max_calls, "budget_tokens": args.thin * 10000},
    }
    js, md = write_outputs(results_dir, report)
    print(f"[完成] {ledger.calls} 次调用 / 约 {ledger.tokens} token")
    print(f"[结果] {js}")
    print(f"[汇总] {md}")
    passed = sum(1 for r in baseline if r["verdict"] == "pass")
    print(f"[基线] {passed}/{len(baseline)} 通过")
    return 0


def _progress(record: dict) -> None:
    print(f"  [{record['arm']}] {record['id']} {record['name']}: "
          f"{record['verdict']} · {record['reason']}（{record['rounds']} 轮 / "
          f"{record['tokens']} token）", flush=True)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(130)
