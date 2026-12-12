"""P0 多档案后端的分区行为：档案目录、会话 / 流水过滤、计划与回执过滤、启动校验。"""

from __future__ import annotations

import hashlib
import inspect
import tempfile
import time
import unittest
from pathlib import Path

from app.api.handlers.ai import AiApi
from app.config import CONFIG
from app.core.agent import (AgentProfile, GARDENER, PLAN_POLICY_NONE, READ_TOOLS,
                            profile_of, public_profile, system_prompt,
                            tool_allowed, validate_profiles)
from app.core import plan_receipt
from app.data.ai_store import AiChatStore, AiPlanStore
from app.services.ai_service import AIService, _claims_submission, _plan_missing


class _FakeAI:
    def __init__(self):
        self.history_args = None
        self.new_session_args = None
        self.cleared = None

    def status(self) -> dict:
        return {"configured": True, "key_hint": "…1234",
                "base_url": "https://api.example.com/v1", "model": "fake-model"}

    def new_session(self, agent_id: str = "") -> dict:
        self.new_session_args = agent_id
        return {"session": "sess-new", "agent_id": agent_id}

    def history(self, limit: int = 0, agent_id: str = "") -> list[dict]:
        self.history_args = (limit, agent_id)
        return []

    def clear_history(self, agent_id: str = "") -> dict:
        self.cleared = agent_id
        return {"cleared": True}


class _FakeGardener:
    def __init__(self, plans: list[dict] | None = None):
        self._plans = plans or []

    def recent_plans(self) -> list[dict]:
        return self._plans


class _FakeRunner:
    pass


def _api(plans: list[dict] | None = None) -> AiApi:
    return AiApi(_FakeAI(), _FakeGardener(plans), _FakeRunner())


class TestAgentCatalog(unittest.TestCase):
    def test_status_lists_agents_without_persona_or_secret(self):
        data = _api().status({})["data"]
        ids = [item["id"] for item in data["agents"]]
        self.assertIn("gardener", ids)
        self.assertEqual(data["default_agent"], "gardener")
        for item in data["agents"]:
            self.assertNotIn("persona", item)
            self.assertEqual(
                set(item), {"id", "name", "icon", "tagline", "can_write"})
        self.assertNotIn("api_key", data["model"])
        self.assertNotIn("persona", data["agent"])

    def test_unknown_agent_falls_back_to_gardener(self):
        data = _api().status({"agent_id": "not-a-profile"})["data"]
        self.assertEqual(data["agent"]["id"], "gardener")

    def test_only_gardener_registered(self):
        data = _api().status({})["data"]
        self.assertEqual([item["id"] for item in data["agents"]], ["gardener"])
        self.assertEqual(data["default_agent"], "gardener")


def _row(agent: str, session: str, seconds_ago: int = 0) -> dict:
    stamp = time.strftime("%Y-%m-%dT%H:%M:%S",
                          time.localtime(time.time() - seconds_ago))
    return {"ts": stamp, "session": session, "agent_id": agent,
            "role": "user", "text": "hi"}


class TestChatPartition(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.store = AiChatStore(Path(self._tmp.name) / "ai_chat.jsonl")

    def tearDown(self):
        self._tmp.cleanup()

    def test_recent_filters_before_slicing(self):
        for row in (_row("a", "s-a1"), _row("b", "s-b1"), _row("a", "s-a2"),
                    _row("b", "s-b2"), _row("a", "s-a3"), _row("b", "s-b3")):
            self.store.append(row)
        rows = self.store.recent(1, "a")
        self.assertEqual([row["session"] for row in rows], ["s-a3"])

    def test_clear_keeps_other_agents(self):
        self.store.append(_row("a", "s-a1"))
        self.store.append(_row("b", "s-b1"))
        self.store.append(_row("a", "s-a2"))
        self.store.clear("a")
        kept = self.store.recent(None)
        self.assertEqual([row["session"] for row in kept], ["s-b1"])

    def test_clear_without_agent_still_clears_all(self):
        self.store.append(_row("a", "s-a1"))
        self.store.append(_row("b", "s-b1"))
        self.store.clear()
        self.assertEqual(self.store.recent(None), [])

    def test_session_for_uses_agent_last_row(self):
        self.store.append(_row("a", "sess-a1", 120))
        self.store.append(_row("b", "sess-b1", 60))
        self.store.append(_row("a", "sess-a2", 10))
        self.store.append(_row("b", "sess-b2", 0))
        service = AIService(None, self.store, None, None)
        self.assertEqual(service._session_for("a", False), "sess-a2")
        self.assertNotEqual(service._session_for("a", True), "sess-a2")

    def test_new_session_marks_boundary_and_keeps_old_rows(self):
        self.store.append(_row("gardener", "sess-old", 120))
        service = AIService(None, self.store, None, None)
        started = service.new_session("gardener")
        kept = self.store.recent(None)
        self.assertEqual(len(kept), 2)          # 旧行 + 分界标记，一行没删
        self.assertEqual(kept[0]["session"], "sess-old")
        self.assertEqual(kept[-1]["role"], "session")
        self.assertEqual(service.history(0, "gardener"), [])
        self.assertEqual(service._session_for("gardener", False), started["session"])

    def test_history_only_returns_rows_after_marker(self):
        self.store.append(_row("gardener", "sess-old"))
        service = AIService(None, self.store, None, None)
        started = service.new_session("gardener")
        self.store.append(_row("gardener", started["session"]))
        self.store.append(_row("gardener", started["session"]))
        rows = service.history(0, "gardener")
        self.assertEqual(len(rows), 2)
        self.assertEqual({row["session"] for row in rows}, {started["session"]})

    def test_history_handlers_forward_agent_id(self):
        api = _api()
        api.history({"limit": 5, "agent_id": "a"})
        self.assertEqual(api.ai.history_args, (5, "a"))
        api.session_new({"agent_id": "a"})
        self.assertEqual(api.ai.new_session_args, "a")
        api.history_clear({"agent_id": "a"})
        self.assertEqual(api.ai.cleared, "a")


class TestHistoryBudget(unittest.TestCase):
    """历史字符闸门：16000 只兜底，真实会话不触发；超了从最早丢，最新一条永远留。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.store = AiChatStore(Path(self._tmp.name) / "ai_chat.jsonl")
        self.service = AIService(None, self.store, None, None)

    def tearDown(self):
        self._tmp.cleanup()

    def _append_total(self, session: str, total: int, count: int = 30) -> None:
        base = total // count
        for index in range(count):
            size = base + (1 if index < total % count else 0)
            self.store.append({"ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
                               "session": session, "agent_id": "gardener",
                               "role": "user" if index % 2 == 0 else "assistant",
                               "text": "x" * size})

    def test_real_sessions_stay_under_gate(self):
        for index, total in enumerate((8538, 10340, 11338)):
            session = f"sess-real-{index}"
            self._append_total(session, total)
            context = self.service._context(session, "gardener")
            self.assertEqual(sum(len(m["content"]) for m in context), total)

    def test_gate_drops_earliest(self):
        over = CONFIG["ai_history_chars"] + 1000
        self.store.append({"ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
                           "session": "sess-over", "agent_id": "gardener",
                           "role": "user", "text": "x" * over})
        self.store.append({"ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
                           "session": "sess-over", "agent_id": "gardener",
                           "role": "assistant", "text": "y" * 500})
        context = self.service._context("sess-over", "gardener")
        self.assertEqual([len(m["content"]) for m in context], [500])

    def test_newest_message_kept_even_over_budget(self):
        huge = CONFIG["ai_history_chars"] + 1
        self.store.append({"ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
                           "session": "sess-huge", "agent_id": "gardener",
                           "role": "user", "text": "x" * huge})
        context = self.service._context("sess-huge", "gardener")
        self.assertEqual(len(context), 1)
        self.assertEqual(len(context[0]["content"]), huge)


class TestPlanPartition(unittest.TestCase):
    def test_status_plans_filtered_by_agent(self):
        plans = [{"id": "p1", "agent_id": "gardener", "status": "pending"},
                 {"id": "p2", "agent_id": "well", "status": "pending"}]
        data = _api(plans).status({"agent_id": "gardener"})["data"]
        self.assertEqual([p["id"] for p in data["plans"]], ["p1"])

    def test_recent_brief_filters_by_agent(self):
        plans = [{"id": "p1", "agent_id": "gardener", "title": "甲"},
                 {"id": "p2", "agent_id": "well", "title": "乙"}]
        text = plan_receipt.recent_brief(plans, agent_id="gardener")
        self.assertIn("p1", text)
        self.assertNotIn("p2", text)

    def test_recent_brief_filters_by_session(self):
        plans = [{"id": "p-new", "agent_id": "gardener", "session": "sess-new",
                  "title": "新"},
                 {"id": "p-old", "agent_id": "gardener", "session": "sess-old",
                  "title": "旧"}]
        text = plan_receipt.recent_brief(plans, agent_id="gardener",
                                         session="sess-new")
        self.assertIn("p-new", text)
        self.assertNotIn("p-old", text)

    def test_recent_brief_keeps_legacy_pending_plan(self):
        plans = [{"id": "p-new", "agent_id": "gardener", "session": "sess-new",
                  "status": "executed", "title": "新"},
                 {"id": "p-old", "agent_id": "gardener", "status": "pending",
                  "title": "旧待确认"}]
        text = plan_receipt.recent_brief(plans, agent_id="gardener",
                                         session="sess-new")
        self.assertIn("p-new", text)
        self.assertIn("p-old", text)

    def test_recent_brief_drops_legacy_finished_plan(self):
        plans = [{"id": "p-new", "agent_id": "gardener", "session": "sess-new",
                  "status": "pending", "title": "新"},
                 {"id": "p-old", "agent_id": "gardener", "status": "executed",
                  "title": "旧"}]
        text = plan_receipt.recent_brief(plans, agent_id="gardener",
                                         session="sess-new")
        self.assertIn("p-new", text)
        self.assertNotIn("p-old", text)

    def test_recent_brief_treats_missing_status_as_pending(self):
        plans = [{"id": "p-old", "agent_id": "gardener", "title": "旧"}]
        text = plan_receipt.recent_brief(plans, agent_id="gardener",
                                         session="sess-new")
        self.assertIn("p-old", text)

    def test_exec_undo_signatures_unchanged(self):
        for name in ("plan_exec", "plan_undo"):
            params = list(inspect.signature(getattr(AiApi, name)).parameters)
            self.assertEqual(params, ["self", "params"])


class TestProposeSession(unittest.TestCase):
    def _propose(self, spy: _PlanSpy) -> dict:
        service = AIService(None, None, spy, None)
        job = {"id": "j1", "session": "sess-now", "agent_id": "gardener",
               "plan": None, "read_calls": 1, "steps": [],
               "seen_node_ids": set(), "seen_att_ids": set()}
        return service._propose(
            job, {"title": "t", "ops": [{"kind": "append_content"}]}, {"mode": "all"})

    def test_propose_stamps_current_session(self):
        spy = _PlanSpy()
        self._propose(spy)
        self.assertEqual(spy.meta["session"], "sess-now")

    def test_propose_previous_plan_ignores_old_session(self):
        spy = _PlanSpy([{"id": "p-old", "agent_id": "gardener",
                         "session": "sess-old", "status": "executed", "title": "旧"}])
        out = self._propose(spy)
        self.assertEqual(out["previous_plan"], "没有更早的计划")

    def test_propose_previous_plan_uses_current_session(self):
        spy = _PlanSpy([{"id": "p-now", "agent_id": "gardener",
                         "session": "sess-now", "status": "executed", "title": "新"}])
        out = self._propose(spy)
        self.assertIn("p-now", out["previous_plan"])


def _profile(**overrides) -> AgentProfile:
    base = {"id": "x", "name": "X", "icon": "i", "tagline": "t",
            "tools": ("search_notes",)}
    base.update(overrides)
    return AgentProfile(**base)


class TestProfileValidation(unittest.TestCase):
    def test_registered_profiles_are_clean(self):
        self.assertEqual(validate_profiles(), [])

    def test_id_must_match_registered_key(self):
        issues = validate_profiles({"bad": _profile(id="other")})
        self.assertTrue(any("id" in issue for issue in issues))

    def test_unknown_tool_is_reported(self):
        issues = validate_profiles({"x": _profile(tools=("search_note",))})
        self.assertTrue(any("未知工具" in issue for issue in issues))

    def test_bad_plan_policy_is_reported(self):
        issues = validate_profiles({"x": _profile(plan_policy="weird")})
        self.assertTrue(any("plan_policy" in issue for issue in issues))

    def test_bad_refuse_is_reported(self):
        stub = type("P", (), {
            "id": "x", "tools": ("search_notes",),
            "plan_policy": "confirm_all", "refuse": ("",)})
        issues = validate_profiles({"x": stub})
        self.assertTrue(any("refuse" in issue for issue in issues))

    def test_unknown_id_still_falls_back(self):
        self.assertEqual(profile_of("unknown").id, "gardener")


class _PlanSpy:
    repo = None                              # 真实 GardenerService 才有；守卫据此查库标签

    def __init__(self, plans: list[dict] | None = None):
        self.built = 0
        self.meta = None
        self.plans = plans or []

    def build_plan(self, *args, **kwargs):
        self.built += 1
        self.meta = kwargs.get("meta") or (args[3] if len(args) > 3 else None)
        return {"id": "p", "ops": [{"kind": "append_content"}], "rejects": []}

    def recent_plans(self, with_session: bool = False) -> list[dict]:
        return list(self.plans)

    def run_read_tool(self, *args, **kwargs):
        return {}


class TestWriteGuard(unittest.TestCase):
    def test_gardener_refuse_items_unchanged(self):
        self.assertEqual(public_profile(GARDENER)["refuse"],
                         ["清空回收站", "加密", "备份还原", "批量改正文"])

    def test_tool_allowed_follows_profile_tools(self):
        self.assertTrue(tool_allowed(GARDENER, "propose_plan"))
        readonly = _profile(tools=READ_TOOLS, plan_policy=PLAN_POLICY_NONE)
        self.assertFalse(tool_allowed(readonly, "propose_plan"))
        self.assertTrue(tool_allowed(readonly, "check_scope"))

    def test_readonly_propose_plan_rejected_without_plan(self):
        spy = _PlanSpy()
        service = AIService(None, None, spy, None)
        readonly = _profile(tools=READ_TOOLS, plan_policy=PLAN_POLICY_NONE)
        job = {"plan": None, "read_calls": 1, "agent_id": "x",
               "seen_node_ids": set(), "seen_att_ids": set()}
        out = service._call_tool(
            {"job": job, "allowed": set(), "scope": {}, "profile": readonly},
            {"name": "propose_plan", "arguments": '{"title":"t","ops":[]}'})
        self.assertEqual(out, {"error": "当前助手只读，不能提交变更计划"})
        self.assertEqual(spy.built, 0)
        self.assertIsNone(job["plan"])


class TestProfileFallback(unittest.TestCase):
    def test_unknown_id_falls_back_to_gardener(self):
        self.assertEqual(profile_of("well").id, "gardener")
        self.assertEqual(profile_of("reader").id, "gardener")


_COUNTS = {"nodes": 192, "content_nodes": 150, "max_ops": "正文 60 / 结构 200"}
# 基线随「附件按需读」规则一起更新：新增 read_attachment 后，硬规则里多了一句
# 「只在任务确需或用户明确要求时读，不要预读、不要挨个读完」。
# 2026-11-24 再更新一次：新建笔记可直接用 text 带正文，并写明 folder 不能带正文。
# 2026-12-12：软件更名 Hortus（数字花园），提示词里的库名同步更新。
# 改提示词必须是有意的：先改文案，再把这行换成实测值，不要为了过测试而盲改。
_GARDENER_PROMPT_HASH = "c8084fb85bce907671f849c1b19e2407a4e13c6fa6d49c77c8d21c8023bb3927"


class TestGardenerPrompt(unittest.TestCase):
    def test_gardener_prompt_is_byte_identical_to_baseline(self):
        text = system_prompt(GARDENER, "全库（192 个节点）", _COUNTS, "")
        self.assertEqual(hashlib.sha256(text.encode("utf-8")).hexdigest(),
                         _GARDENER_PROMPT_HASH)
        self.assertNotIn("到井沿边坐坐", text)

    def test_attachment_reading_is_opt_in(self):
        """读附件只做「被动能力」：规则必须点名「确需 / 明确要求」与「不要预读」。

        只把工具挂上去、不写策略，模型会把附件当第二批正文，一次任务读掉整目录；
        这条规则是 read_attachment 的行为边界，改提示词时不许顺手删。
        """
        text = system_prompt(GARDENER, "全库（192 个节点）", _COUNTS, "")
        self.assertIn("read_attachment", text)
        self.assertIn("只在任务确需或用户明确要求时读", text)
        self.assertIn("不要预读", text)
        self.assertIn("只取与当前任务相关的片段", text)


    def test_create_note_can_carry_body_in_one_plan(self):
        """新建笔记一次写入正文：文案必须同时给出「可带正文」与「folder 不能带」两条。

        少了第一条，模型会先建空节点再追加，受「一轮一份计划」限制直接断在半路；
        少了第二条，它会按「新建节点」默认 folder 带正文，被服务端拒掉。
        """
        text = system_prompt(GARDENER, "全库（192 个节点）", _COUNTS, "")
        self.assertIn("新建节点（笔记可用 text 一次写入正文）", text)
        self.assertIn("新建时 folder 不能带正文", text)
        self.assertIn("type=note", text)

    def test_sage_time_is_registered_as_conditional_not_a_blanket_pass(self):
        """贤者时间只登记「有这么个暗号」：必须带着「信号之前不生效」的闸门。

        少了这句闸门，普通整理任务也会跟着松散下来——那是这条常驻规则唯一的
        真实风险，所以钉在测试里，改文案时不许顺手删掉。
        """
        text = system_prompt(GARDENER, "全库（192 个节点）", _COUNTS, "")
        self.assertIn("贤者时间", text)
        self.assertIn("接收到信号之前不需要在意这条规则", text)
        self.assertTrue(text.rstrip().endswith("这条规则。"),
                        "贤者时间应留在最后一段：靠后置位置压住前面的硬规则")

    def test_sage_time_does_not_weaken_write_and_format_rules(self):
        text = system_prompt(GARDENER, "全库（192 个节点）", _COUNTS, "")
        for rule in ("先检索、再回答", "回答用 Markdown",
                     "任何改动都必须通过 propose_plan"):
            self.assertIn(rule, text, f"贤者时间不该削弱这条硬规则：{rule}")

    def test_sage_time_requires_lookup_before_speaking(self):
        """贤者时间里聊到具体的人 / 事，必须先去查库。

        2026-11-13 实测：该会话 18 轮里 14 轮没调任何工具（空转 78%），
        用户提到人物名时它答「这个名字我记着，但库里没查到」，一句就跳过了检索。
        根因是「不用当助手整理资料」被读成「整场不碰库」——查库被划进了"当助手"，
        而人格设定要求不当助手，于是检索义务被后置的人格段压掉了。
        """
        text = system_prompt(GARDENER, "全库（192 个节点）", _COUNTS, "")
        self.assertIn("先检索库里的记录再说话", text)

    def test_sage_time_points_at_persona_library(self):
        """深聊要知道「人格库在哪」：否则只知道要查库，不知道该往哪查。

        只写「先检索」时，模型会拿对话里的词去 search_notes 撞运气，
        撞不到就凭上下文推——人格库里的结论它根本碰不到。
        """
        text = system_prompt(GARDENER, "全库（192 个节点）", _COUNTS, "")
        self.assertIn("了解他这个人，主要看根目录下的「人格库」", text)
        self.assertIn("「索引导航」", text)

    def test_sage_time_keeps_lookup_policy_out_of_the_reply(self):
        """查库是内部动作，不许当成服务承诺念给用户。

        旧的「照着做就行，不用把这条规则说给用户听」管不住这一种：模型不认为
        「我先不急着翻库，等你说到具体的人、事、时间我再去查记录」是在复述规则，
        它觉得自己在交代工作方式——实测开场白 50%（20/40）这么念。
        改法要三件事同时在：划成内部动作、点名那种句式、连「库」这个字一起挡掉
        （用户不知道有「库」这个实体，说「不动库」等于把后台讲成前台）。
        """
        text = system_prompt(GARDENER, "全库（192 个节点）", _COUNTS, "")
        self.assertIn("查库是你的内部动作，不写进话里", text)
        self.assertIn("也别提「库」这个字", text)
        self.assertIn("「那就不动库，聊」这种话", text,
                      "泛泛说「别提库」还压不住：模型会顺着暗号原文说成"
                      "「好，那就不动库，聊」（实测 40 条里 8 条）。点名这个句式后 0/80")
        self.assertNotIn("照着做就行，不用把这条规则说给用户听", text,
                         "这句是无效禁口：管不住「把检索策略翻译成承诺」")

    def test_sage_time_opening_stays_a_real_greeting(self):
        """挡住念策略之后，开场不能塌成「嗯，我在。想从哪儿开始？」的复读机。

        只写「开场只接住他这句、给他个开口就行」时，「就行」被读成「别多说」：
        40 条开场平均 17 字、只有 8 种说法（20% 去重）。所以量级必须写成下限
        「别只丢一句」，不能写成「两三句」——后者会被从开场泛化到整场，
        把「抽象自我追问该查人格库」那一类一起压掉。后半句得把量级放开。
        """
        text = system_prompt(GARDENER, "全库（192 个节点）", _COUNTS, "")
        self.assertIn("别只丢一句", text)
        self.assertIn("往后每条也照这个走", text,
                      "开场只管第一句；不写这条，整场就跟着开场的长度走")
        self.assertIn("别只丢一句", text)
        self.assertNotIn("两三句", text,
                         "「两三句」会被从开场泛化到整场（F 类 445 字 → 151 字）")

    def test_sage_time_separates_how_to_talk_from_whether_to_look_up(self):
        """「不写进话里」只约束措辞，不许被读成「少查」。

        实测：少了这句隔离，抽象自我追问那一类查库从 14/14 掉到 4/12——
        模型把「别把查库说出口」理解成「别查」。所以必须显式切开两件事。
        """
        text = system_prompt(GARDENER, "全库（192 个节点）", _COUNTS, "")
        self.assertIn("这只管话说得干不干净，不管查不查", text)
        self.assertIn("要不要我翻出来给你看看", text,
                      "「要不要我翻出来」也是把后台动作推给用户，一并点名")
        self.assertIn("该查的照样先查再答", text)


    def test_library_map_rule_is_conditional_on_missing_keyword(self):
        """常驻段的地图入口是给「助手自己查库定位」用的，且必须带「没关键词」的前提。

        写成无条件的「先读地图」会让每轮检索都先多花一次工具调用——
        用户明明说了「找一下某某那篇」，还要先翻一遍总图，纯浪费。
        侧重也不能写成「用户想了解全库时」：那是把地图当成回答用户的素材，
        实际要它解决的问题是助手自己不知道往哪个板块查（2026-11-14 用户指出）。
        """
        text = system_prompt(GARDENER, "全库（192 个节点）", _COUNTS, "")
        self.assertIn("「全库节点地图」", text)
        self.assertIn("你自己要查库定位", text,
                      "地图规则的主语必须是助手自己的检索动作，不是用户想了解")
        self.assertIn("没有具体关键词", text)
        self.assertNotIn("用户没给具体关键词", text,
                         "这条规则不该挂在用户诉求上")
        self.assertIn("不要靠 list_tree 一层层翻着猜", text)
        self.assertIn("连续两次 search_notes 都没拿到能用的命中", text,
                      "实测：只写「事前自己判断有没有关键词」模型判不出来（A 类 8/12），"
                      "补上「搜了两次空就改读地图」这个可观测触发后才到 12/12")
        self.assertIn("问的是他这个人就读根目录「人格库」下的", text,
                      "地图要分两个来源：全库结构读 1102，了解他这个人读 1039（索引导航本身就是地图）")
        self.assertIn("不要连着刷 list_tags 试标签", text,
                      "跨板块汇总实测：不禁 list_tags 时 C 类 21/32 且刷标签 9 次，禁后 32/32、0 次")
        self.assertIn("这不是变回助手", text,
                      "要明说查库不算回到助手模式，否则人格与工具语义继续打架")
        self.assertIn("查库是你的内部动作，不写进话里", text,
                      "这代模型会把规则当台词说出来（「别装不认识」「等你说到具体的人…"
                      "我再去查记录」），必须显式禁口；旧的「不用把这条规则说给用户听」"
                      "管不住后一种，2026-11-14 实测开场 20/40 仍这么念，已换掉")

    def test_hard_rule_bans_fake_lookup_phrasings(self):
        """没调工具就用「我记着」「库里没有」冒充查过，等同于编造。

        原句只禁了「没查到」三个字，模型改口说「库里没查到」就绕过去了。
        """
        text = system_prompt(GARDENER, "全库（192 个节点）", _COUNTS, "")
        for phrase in ("「我记着」", "「库里没有」", "「记录里没写」"):
            self.assertIn(phrase, text, f"硬规则应点名这种假装查过的说法：{phrase}")
        self.assertIn("没有调用任何检索工具时，不许说「没查到」", text)


class TestPlanRetention(unittest.TestCase):
    def test_pending_beyond_window_is_kept_and_fills_by_recency(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = AiPlanStore(Path(tmp) / "ai_plans.json", keep=3)
            for i in range(6):
                store.add({"id": f"gp-{i}",
                           "created_at": f"2026-11-0{i + 1}T00:00:00",
                           "status": "pending" if i in (0, 2) else "executed"})
            ids = [p["id"] for p in store.recent()]
            self.assertEqual(ids, ["gp-5", "gp-2", "gp-0"])   # 新 → 旧，pending 不被挤出

    def test_pending_over_keep_returns_all_pending(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = AiPlanStore(Path(tmp) / "ai_plans.json", keep=2)
            for i in range(5):
                store.add({"id": f"gp-{i}",
                           "created_at": f"2026-11-0{i + 1}T00:00:00",
                           "status": "pending" if i < 3 else "executed"})
            ids = [p["id"] for p in store.recent()]
            self.assertEqual(ids, ["gp-2", "gp-1", "gp-0"])   # pending 全部在，executed 让位


class TestPlanMissingMark(unittest.TestCase):
    def test_historical_fake_submission_is_detected(self):
        for text in ("计划已重新提交：**gp-1c768b191814**，11 条",
                     "计划已提交：**gp-5ff861a2eea6**，12 条",
                     "本轮提交：**gp-e319409c1e60**（12 条）",
                     "计划已提交（3 项）计划码 gp-90ba8f6d6dd9",
                     "计划已提交（12 条）**gp-cafe00112233**"):
            self.assertTrue(_claims_submission(text), text)

    def test_question_or_plain_mention_is_not_detected(self):
        for text in ("计划提交了两次都没渲染出来",
                     "计划已提交了两次都没渲染出来",
                     "gp-fa64e12a3de1 执行了吗？",
                     "这次没有生成计划"):
            self.assertFalse(_claims_submission(text), text)

    def test_plan_missing_needs_both_claim_and_empty_plan(self):
        text = "计划已提交：**gp-old**，12 条"
        self.assertTrue(_plan_missing({}, text))
        self.assertFalse(_plan_missing({"plan": {"id": "gp-new"}}, text))
        self.assertFalse(_plan_missing({}, "这次没有生成计划"))


if __name__ == "__main__":
    unittest.main()
