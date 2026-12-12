#!/usr/bin/env python3
"""data/ai_tools.jsonl 的只读统计（轮次数、档案分布、工具成功率与耗时）。

日志由 app/data/ai_tool_log.py 每轮工具调用后追加，字段为
ts / agent_id / session / job_id / tools[{name,ok,ms,keys}] / has_plan，
超过 2000 行滚动截断。本脚本只读，绝不写回或修改日志。

用法：
    python tools/ai_tools_stats.py
    python tools/ai_tools_stats.py --path data/ai_tools.jsonl --recent 20
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.config import CONFIG                             # noqa: E402


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="只读统计 data/ai_tools.jsonl")
    parser.add_argument("--path", default=None, help="日志路径，默认取应用中配置的 data/ai_tools.jsonl")
    parser.add_argument("--recent", type=int, default=10, help="最近 N 轮明细（默认 10）")
    return parser.parse_args()


def default_path() -> Path:
    return Path(CONFIG["data_dir"]) / CONFIG["ai_tools_jsonl"]


def _ms(value) -> float:
    """耗时字段容错：非数字一律按 0，避免坏行拖垮整份统计。"""
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def load_rounds(path: Path) -> tuple[list[dict], int]:
    """逐行读日志；坏行只计数跳过，不抛异常。"""
    rounds: list[dict] = []
    bad = 0
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            bad += 1
            continue
        if isinstance(record, dict):
            rounds.append(record)
        else:
            bad += 1
    return rounds, bad


def _agent_of(record: dict) -> str:
    return str(record.get("agent_id") or "未知")


def _tools_of(record: dict) -> list[dict]:
    tools = record.get("tools")
    return [t for t in tools if isinstance(t, dict)] if isinstance(tools, list) else []


def render(rounds: list[dict], bad: int, recent: int) -> str:
    total = len(rounds)
    lines = [f"轮次数：{total}" + (f"（另有 {bad} 行格式损坏，已跳过）" if bad else "")]
    if not total:
        return "\n".join(lines) + "\n日志里还没有可统计的轮次。"

    # ---- 按档案分组
    per_agent = Counter(_agent_of(r) for r in rounds)
    lines.append("")
    lines.append("按 agent_id 分组：")
    for agent, count in per_agent.most_common():
        tool_calls = sum(len(_tools_of(r)) for r in rounds if _agent_of(r) == agent)
        lines.append(f"  {agent:<12} 轮次 {count:<5} 工具调用 {tool_calls}")

    # ---- 各工具调用次数 / 成功率 / 耗时
    calls = Counter()
    ok_calls = Counter()
    total_ms = Counter()
    max_ms = Counter()
    for record in rounds:
        for tool in _tools_of(record):
            name = str(tool.get("name") or "未命名")
            calls[name] += 1
            ok_calls[name] += 1 if tool.get("ok") else 0
            ms = _ms(tool.get("ms"))
            total_ms[name] += ms
            max_ms[name] = max(max_ms[name], ms)

    lines.append("")
    lines.append(f"工具调用（{len(calls)} 种）：")
    lines.append(f"  {'工具':<26}{'次数':>6}{'成功率':>10}{'平均耗时':>12}{'最大耗时':>12}")
    for name, count in calls.most_common():
        rate = ok_calls[name] / count * 100
        avg = total_ms[name] / count
        lines.append(f"  {name:<26}{count:>6}{rate:>9.0f}%{avg:>11.1f}ms{max_ms[name]:>10.0f}ms")

    # ---- has_plan 占比
    planned = sum(1 for r in rounds if r.get("has_plan"))
    lines.append("")
    lines.append(f"has_plan 占比：{planned}/{total} = {planned / total * 100:.0f}%")

    # ---- 最近 N 轮明细
    lines.append("")
    lines.append(f"最近 {min(max(recent, 0), total)} 轮明细：")
    for record in rounds[-max(recent, 0):] if recent > 0 else []:
        tools = _tools_of(record)
        names = "、".join(str(t.get("name") or "未命名") for t in tools) or "（未调用工具）"
        spent = sum(_ms(t.get("ms")) for t in tools)
        lines.append(f"  {str(record.get('ts') or '-'):<20} {_agent_of(record):<10} "
                     f"job={str(record.get('job_id') or '-'):<16} "
                     f"工具 {len(tools)} 个/{spent:.0f}ms  "
                     f"has_plan={'是' if record.get('has_plan') else '否'}  {names}")
    return "\n".join(lines)


def main() -> int:
    args = parse_args()
    path = Path(args.path) if args.path else default_path()
    if not path.exists():
        print(f"日志文件不存在：{path}")
        print("还没有任何 AI 工具调用轮次被记录。"
              "该文件由 app/data/ai_tool_log.py 在每轮工具调用结束后自动生成，正常对话后即可统计。")
        return 0
    try:
        rounds, bad = load_rounds(path)
    except OSError as exc:
        print(f"日志文件无法读取：{path}（{exc.strerror or exc}）")
        return 0
    print(f"日志：{path}")
    print(render(rounds, bad, args.recent))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
