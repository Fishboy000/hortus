"""园丁的对话编排：起一个后台任务跑「模型 → 工具 → 计划」，前端轮询任务状态。

为什么异步：一次检索 + 出计划常要 10–40 秒，而 v2 的 WS 调用有 15 秒超时。
`ai_chat_start` 只做登记并立刻返回 job_id，真正的模型调用在后台线程里跑，
前端用 `ai_job` 轮询进度（WS 断开也照常工作）。

模型客户端由 bootstrap 注入（client_factory），本文件不 import 其它 service。
"""

from __future__ import annotations

import logging
import threading
import time
import uuid

from app.config import CONFIG
from app.core import ai_guard, ai_recall, ai_state, board_edit, board_tools, plan_receipt, plan_rejects
from app.core.plan_receipt import claims_submission as _claims_submission, plan_missing as _plan_missing
from app.core.agent import plan_guard, profile_of, public_profile, step_hint, system_prompt, tool_allowed
from app.core.ai_session_manager import SESSION_GAP, SessionManager
from app.core.ai_tools import clip, parse_args, tool_specs
from app.core.ai_turn import TurnLoop
from app.core.gardener_plan import pure_create_plan
from app.core.tree import build_index, focus_text
from app.errors import AppError

logger = logging.getLogger(__name__)
# SESSION_GAP 由 ai_session_manager 导入后在此 re-export：旧代码/文档仍按
# `app/services/ai_service.py::SESSION_GAP` 引用，单一来源放在会话管理模块。
# `_claims_submission` / `_plan_missing`（假提交判定）自 plan_receipt 别名导入，
# 旧测试仍从本模块取这两个名字。

def _scope(scope: dict, deep: bool) -> dict:
    """深聊一律按全库查：人格库在根目录，跟着当前节点收窄，「了解他这个人」就无从查起。"""
    if deep and CONFIG["ai_deep_scope_all"]:
        return {"mode": "all", "ids": []}
    return scope


class AIService:
    def __init__(self, config_store, chat_store, gardener, client_factory):
        self.config = config_store
        self.chat = chat_store
        self.gardener = gardener
        self.client_factory = client_factory
        self.tool_log = None
        # 多对话分页：由 bootstrap 注入 AiConversationStore。为 None 时整条链路
        # 保持旧的「单一 ai_chat.jsonl + 分界标记」行为（测试与留档读取都靠它）。
        self.conversations = None
        # 会话内滚动梗概：同样由 bootstrap 注入；为 None 时退化成纯截断（旧行为）。
        self.compact = None
        self.sessions = SessionManager(self)
        self._jobs: dict[str, dict] = {}
        self._lock = threading.Lock()

    # ---------------- 配置 ----------------
    def credentials(self) -> dict:
        return self.config.credentials({
            "base_url": CONFIG["ai_default_base_url"],
            "model": CONFIG["ai_default_model"]})

    def status(self) -> dict:
        return self.config.public({"base_url": CONFIG["ai_default_base_url"],
                                   "model": CONFIG["ai_default_model"]})

    def set_config(self, patch: dict) -> dict:
        clean = {k: v for k, v in (patch or {}).items()
                 if k in ("api_key", "base_url", "model", "blocked_node_ids")}
        self.config.save(clean)
        return self.status()

    # ---------------- 任务 ----------------
    def start(self, *, agent_id: str, text: str, scope: dict,
              spot: dict | None = None) -> dict:
        """spot 是「这一轮在哪儿」：session_id / at / board，只描述位置、不参与检索范围。

        board 只在状态块里给一行摘要，细节由 board_read 按需取，不写库。
        """
        text = (text or "").strip()
        if not text:
            raise AppError("INVALID_ARG", "说点什么再发")
        if len(text) > 4000:
            raise AppError("INVALID_ARG", "一次说短一点（4000 字以内）")
        spot = spot or {}
        profile = profile_of(agent_id)
        job_id = uuid.uuid4().hex[:12]
        job = {"id": job_id, "status": "running", "steps": [], "result": None,
               "error": None, "session": self.sessions.pick(
                   agent_id, str(spot.get("session_id") or "")),
               "agent_id": profile.id, "text": text, "started_at": time.time(),
               "plan": None, "read_calls": 0, "at": spot.get("at"),
               "board": board_tools.sanitize(spot.get("board")), "seen_node_ids": set(),
               "seen_att_ids": set()}
        self._remember(job)
        threading.Thread(target=self._run, args=(job, profile, scope), daemon=True,
                         name=f"garden-ai-{job_id}").start()
        return {"job_id": job_id, "session": job["session"],
                "agent": public_profile(profile)}

    def job(self, job_id: str) -> dict:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                raise AppError("NOT_FOUND", "这个任务已经不在了")
            return {"id": job["id"], "status": job["status"], "steps": list(job["steps"]),
                    "result": job["result"], "error": job["error"],
                    "session": job["session"], "agent_id": job["agent_id"]}

    def _remember(self, job: dict) -> None:
        with self._lock:
            self._jobs[job["id"]] = job
            keep = CONFIG["ai_job_keep"]
            if len(self._jobs) > keep:
                for old in list(self._jobs)[: len(self._jobs) - keep]:
                    self._jobs.pop(old, None)

    def _step(self, job: dict, label: str, detail: str = "") -> None:
        with self._lock:
            job["steps"].append({"label": label, "detail": detail,
                                 "ts": time.strftime("%H:%M:%S")})

    # ---------------- 会话 ----------------
    # 会话的选择与生命周期整块在 app/core/ai_session_manager.py::SessionManager：
    # 这里只做转发，守住文件 400 行红线。两条链路（标签页 / 旧流水留档）由
    # conversations 是否为 None 决定，数据语义见该模块。
    def _session_for(self, agent_id: str, force_new: bool = False) -> str:
        """旧流水链路的会话判定（留档读取与既有测试仍按这个名字调用）。"""
        return self.sessions.legacy_session(agent_id, force_new)

    def session_list(self, keyword: str = "") -> dict:
        return self.sessions.list_sessions(keyword)

    def session_rename(self, session_id: str, title: str) -> dict:
        return self.sessions.rename(session_id, title)

    def session_archive(self, session_id: str) -> dict:
        return self.sessions.archive(session_id)

    def session_restore(self, session_id: str) -> dict:
        return self.sessions.restore(session_id)

    def session_delete(self, session_id: str, archived: bool = False) -> dict:
        return self.sessions.delete(session_id, archived)

    def new_session(self, agent_id: str = "") -> dict:
        return self.sessions.new_session(agent_id)

    def history(self, limit: int = 0, agent_id: str = "",
                session_id: str = "") -> list[dict]:
        return self.sessions.history(limit, agent_id, session_id)

    def clear_history(self, agent_id: str = "") -> dict:
        return self.sessions.clear_history(agent_id)

    # ---------------- 主流程 ----------------
    def _run(self, job: dict, profile, scope) -> None:
        try:
            self._think(job, profile, scope)
        except AppError as exc:
            logger.warning("园丁任务失败 [%s] %s", exc.code, exc.message)
            self._fail(job, exc.to_dict())
        except Exception as exc:                       # noqa: BLE001 - 兜底回报，不吞
            logger.exception("园丁任务未预期异常")
            self._fail(job, {"code": "INTERNAL", "message": "助手内部出错了",
                             "detail": str(exc)})
        # 流水先落盘、再置终态：归档/删除按「有没有 running 任务」挡人，
        # 若先把 status 改成 done，后台这几毫秒里文件可能已被搬走，_save
        # 又会把它写回活动区，留下一个不属于任何标签的幽灵文件。
        self._save(job)
        with self._lock:
            if job["status"] == "running":
                job["status"] = "done"
        # 终态已定之后再做梗概与起名：慢几秒不影响用户看到回复，失败也不改任何状态。
        try:
            if self.compact is not None:
                self.compact.after_turn(job["session"], job["agent_id"])
        except Exception:                       # noqa: BLE001 - 压缩/起名不该影响对话
            logger.exception("会话梗概或自动起名失败")

    def _fail(self, job: dict, error: dict) -> None:
        with self._lock:
            job["status"] = "error"
            job["error"] = error

    def _think(self, job: dict, profile, scope) -> None:
        allowed, scope_text, messages, tools, client, _ = self._setup(
            job, profile, scope)
        loop = TurnLoop(client, tools, messages, {
            "step": lambda label, detail="": self._step(job, label, detail),
            "run_calls": lambda rows, calls, info: self._run_calls(
                {"job": job, "allowed": allowed, "scope": scope,
                 "profile": profile, "log": info}, calls, rows),
            "log": lambda info: self._log_round(job, info),
            "claimed": lambda text: _plan_missing(job, text),
        })
        final, exhausted = loop.run()
        if exhausted:
            self._step(job, "收尾中", "工具轮数已用完")
            final = loop.finish(final)
        if not final:
            final = ("计划已经生成，请在上面逐条勾选后执行。"
                     if job.get("plan")
                     else "这轮工具轮数用完了，任务还没收口。请把任务拆小一点，"
                          "或回复「继续」让我接着做。")
        final = ai_guard.plain_quotes(ai_guard.honest_final(
            final, job.get("read_calls", 0), ai_guard.in_companion(messages)))
        plan = job.get("plan")
        # 正文宣称已提交、但这一轮并没有真正生成计划：明确标记，前端据此提示，
        # 不让一句假「已提交」静默地留在对话里。
        missing = _plan_missing(job, final)
        with self._lock:
            job["result"] = {"text": final, "plan": plan,
                             "scope_text": scope_text,
                             "board_proposal": job.get("board_proposal")}
            if missing:
                job["result"]["plan_missing"] = True

    def _setup(self, job: dict, profile, scope) -> tuple:
        """准备一轮对话的全部原料：范围、提示词、历史、状态块、工具清单、客户端。"""
        window = self.sessions.window(job["session"], job["agent_id"])
        history = ai_state.context_messages(window)
        deep = ai_guard.in_companion(history)
        allowed, scope_text = self.gardener.resolve_scope(_scope(scope, deep))
        stats = self.gardener.node_service.get_stats()
        stats["max_ops"] = (f"正文 {CONFIG['ai_max_ops_content']} / "
                            f"结构 {CONFIG['ai_max_ops_structure']}")
        messages = [{"role": "system",
                     "content": system_prompt(profile, scope_text, stats)}]
        messages += history
        # 状态块放在历史之后、用户这句之前：计划回执原先写在 system_prompt 里，
        # 位置太前被当成背景，用户点完「执行」它下一轮仍当没落地。
        messages.append({"role": "system",
                         "content": ai_state.state_block(
                             self._state_ctx(job, window, scope_text, deep))})
        messages.append({"role": "user", "content": job["text"]})
        creds = self.credentials()
        client = self.client_factory(creds, CONFIG["ai_timeout"])
        self._step(job, "连接模型", f"{creds['model']} · 范围 {scope_text}")
        return allowed, scope_text, messages, tool_specs(profile, bool(job.get("board"))), client, ""

    def _state_ctx(self, job: dict, window: dict, scope_text: str,
                   deep: bool) -> dict:
        """状态块的原料：范围、他在哪一页、深聊、最近计划与「变了没有」。"""
        recent = plan_receipt.pick_recent(
            self.gardener.recent_plans(with_session=True), limit=2,
            agent_id=job["agent_id"], session=job["session"])
        return {"scope": scope_text, "focus": self._focus(job.get("at")),
                "companion": deep, "plans": recent, "board": board_tools.brief(job.get("board")),
                "change": ai_state.plan_change(recent[0] if recent else None,
                                               window.get("last_assistant")),
                "folded": window.get("folded")}

    def _focus(self, node_id) -> str:
        """他在看哪一页。取不到就整行不出现，不猜。"""
        if not node_id:
            return ""
        return focus_text(build_index(self.gardener.repo.all()), node_id)

    def _run_calls(self, ctx: dict, calls: list, messages: list) -> None:
        for call in calls:
            output = self._call_tool(ctx, call)
            messages.append({"role": "tool", "tool_call_id": call["id"],
                             "name": call["name"],
                             "content": clip(output, CONFIG["ai_tool_result_chars"])})

    def _call_tool(self, ctx: dict, call: dict) -> dict:
        args = parse_args(call.get("arguments"))
        started = time.perf_counter()
        result = self._dispatch_tool(ctx, call, args)
        self._note_tool(ctx, call, args, (result, started))
        return result

    def _side_read(self, job: dict, ctx: dict, name: str, args: dict) -> dict:
        """白板快照 / 本会话回查：都不碰库文件，所以不计 read_calls——
        它们不能替代 propose_plan 的「先检索再提议」。"""
        if name == "board_read":
            return board_tools.run(job.get("board"), args, ctx["allowed"])
        if name == "board_propose":
            if job.get("board_proposal"):
                return {"error": "本轮已经提交过白板提案了，请把所有操作放进同一个 board_propose"}
            out = board_edit.build_proposal(args, job.get("board"), self.gardener.repo.all(),
                                            self.gardener.attachments.index_by_id(), ctx["allowed"])
            if not out.get("error"):
                job["board_proposal"] = out
            return out
        return ai_recall.recall(self.sessions.live_rows(
            job["session"], job["agent_id"]), args or {})

    def _dispatch_tool(self, ctx: dict, call: dict, args: dict) -> dict:
        name = call.get("name")
        job = ctx["job"]
        if name != "propose_plan" and not tool_allowed(ctx["profile"], name): return {"error": f"工具 {name} 不在当前助手的白名单里，未执行"}
        if name == "propose_plan":
            problem = plan_guard(ctx["profile"], args, self.gardener.repo)
            return {"error": problem} if problem else self._propose(job, args, ctx["scope"])
        if name == "discard_plan":
            return self.gardener.drop_from_chat(job["agent_id"], args)
        self._step(job, f"调用 {name}", step_hint(name, args))
        if name in ("board_read", "board_propose", "recall_history"):
            return self._side_read(job, ctx, name, args)
        try:
            result = self.gardener.run_read_tool(name, args, ctx["allowed"])
        except AppError as exc:
            return {"error": exc.message}
        except Exception:                       # noqa: BLE001 - 参数异常不该让整轮对话失败
            logger.exception("工具 %s 调用异常", name)
            return {"error": f"工具 {name} 执行出错，换个参数或换一种查法再试"}
        job["read_calls"] += 1
        ai_guard.collect_ids(result, job["seen_node_ids"], job["seen_att_ids"])
        return result

    def _note_tool(self, ctx: dict, call: dict, args: dict, outcome: tuple) -> None:
        """记一条工具调用：名称 / 成败 / 毫秒 / 参数键名；参数值不落盘。"""
        info = ctx.get("log")
        if info is None:
            return
        name = call.get("name")
        result, started = outcome
        entry = {"name": name,
                 "ok": not (isinstance(result, dict) and result.get("error")),
                 "ms": int(round((time.perf_counter() - started) * 1000))}
        if isinstance(args, dict) and args:
            entry["keys"] = sorted(str(key) for key in args.keys())
        info["tools"].append(entry)
        if name == "propose_plan" and entry["ok"]:
            info["has_plan"] = True

    def _log_round(self, job: dict, info: dict) -> None:
        if self.tool_log is None:
            return
        self.tool_log.write(job, info.get("tools"), info.get("has_plan"))

    def _retrieval_gate(self, job: dict, args: dict) -> dict | None:
        """先检索再提议：纯新建没有任何既有 id，检索也用不上，直接放行。"""
        if job.get("read_calls") or pure_create_plan(args.get("ops")):
            return None
        self._step(job, "计划被拒", "本轮还没调用任何检索工具")
        return plan_rejects.retrieval_gate()

    def _propose(self, job: dict, args: dict, scope) -> dict:
        dry = bool(args.get("dry_run"))
        with self._lock:
            already = job.get("plan")
        if already and not dry:
            return {"error": "本次对话已经提交过计划，请把所有条目放进同一个计划"}
        blocked = self._retrieval_gate(job, args)
        if blocked:
            return blocked
        meta = {"title": str(args.get("title") or ""),
                "summary": str(args.get("summary") or ""), "dry_run": dry,
                "session": job["session"]}
        before = plan_receipt.pick_recent(
            self.gardener.recent_plans(with_session=True), limit=1,
            agent_id=job["agent_id"], session=job["session"])
        plan = self.gardener.build_plan(job["agent_id"], args.get("ops") or [], scope, meta)
        if dry:
            self._step(job, "预览计划",
                       f"{len(plan['ops'])} 条可执行 · {len(plan['rejects'])} 条被拒（未落盘）")
            return plan
        if not plan["ops"]:
            # 一条都没通过校验：不留空计划，把拒绝原因回给模型让它改
            self.gardener.drop_plan(plan["id"])
            self._step(job, "计划被拒", f"{len(plan['rejects'])} 条都没通过校验")
            return {"error": "所有条目都没通过校验，未生成计划；"
                             "id 只能来自本轮工具结果，范围外的节点不能提议",
                    "rejects": plan_rejects.reasons(plan["rejects"]),
                    "seen_node_ids": sorted(job["seen_node_ids"])[:20],
                    "scope": plan.get("scope_text")}
        with self._lock:
            job["plan"] = plan
        self._step(job, "生成计划",
                   f"{len(plan['ops'])} 条可执行 · {len(plan['rejects'])} 条被拒")
        rejected = len(plan["rejects"])
        return {"plan_id": plan["id"], "accepted": len(plan["ops"]),
                "rejected": rejected,
                "state": "已提交。计划卡已经给他了，等他逐条勾选执行——"
                         "此刻还没有任何改动生效，别说得像已经改好",
                "rejects": plan_rejects.brief(plan["rejects"]),
                "reject_groups": plan_rejects.groups(plan["rejects"]),
                "scope": plan.get("scope_text", ""),
                "previous_plan": (plan_receipt.plan_brief(before[0])
                                  if before else "没有更早的计划"),
                "note": plan_rejects.plan_note(rejected)}

    def _context(self, session: str, agent_id: str) -> list[dict]:
        """带进模型的历史（梗概 + 尾部窗口）。窗口口径在 SessionManager.window。"""
        return ai_state.context_messages(self.sessions.window(session, agent_id))

    def _save(self, job: dict) -> None:
        self.sessions.append_turn(job, job.get("result") or {})
