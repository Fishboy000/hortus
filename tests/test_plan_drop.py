# -*- coding: utf-8 -*-
"""园丁计划的可丢弃性：服务守卫、工具接线、前端入口。

背景（2026-11-22）：一份 11-07 的 pending 计划谁都删不掉——
后端只有 detail / exec / undo 三个接口，计划卡上只有「全部取消」和「执行」，
「全部取消」只改内存勾选、不落盘；园丁也没有对应工具，只能嘴上说
「你在计划列表里取消」，而代码里根本没有计划列表。于是这份废案永久挂在
recent()（pending 一律保留）里，还被 plan_receipt 每轮注入上下文。
"""
import sys
import tempfile
import unittest
from pathlib import Path

base = sys.argv[1] if len(sys.argv) > 1 else ""
if base:
    sys.path.insert(0, base)

from app.core.agent import GARDENER, READ_TOOLS, public_profile, tool_allowed  # noqa: E402
from app.core.ai_tools import PLAN_SPEC, tool_specs                           # noqa: E402
from app.core.tool_guides import TOOL_USAGE                                   # noqa: E402
from app.data.ai_store import AiPlanStore                                     # noqa: E402
from app.errors import AppError                                               # noqa: E402
from app.services.ai_service import AIService                                 # noqa: E402
from app.services.gardener_service import GardenerService                     # noqa: E402

ROOT = Path(__file__).resolve().parent.parent


def _plan(pid, status="pending", agent="gardener", executed=(), ops=1):
    return {"id": pid, "agent_id": agent, "status": status,
            "title": f"计划 {pid}", "created_at": "2026-11-07T11:49:37",
            "ops": [{"id": f"op{i + 1}"} for i in range(ops)],
            "executed_op_ids": list(executed)}


class _StoreCase(unittest.TestCase):
    """隔离库：只碰临时目录里的 ai_plans.json。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = AiPlanStore(Path(self.tmp.name) / "ai_plans.json", keep=5)
        self.svc = GardenerService.__new__(GardenerService)
        self.svc.plans = self.store


class TestDiscardPlan(_StoreCase):
    def test_pending_plan_is_removed(self):
        self.store.add(_plan("gp-a"))
        self.store.add(_plan("gp-b"))
        out = self.svc.discard_plan("gp-a")
        self.assertTrue(out["dropped"])
        self.assertEqual(out["id"], "gp-a")
        self.assertEqual(out["ops"], 1)
        self.assertEqual([p["id"] for p in self.store.all()], ["gp-b"])

    def test_executed_plan_is_refused(self):
        self.store.add(_plan("gp-ok", status="executed", executed=["op1"]))
        with self.assertRaises(AppError) as ctx:
            self.svc.discard_plan("gp-ok")
        self.assertEqual(ctx.exception.code, "AI_PLAN_STALE")
        self.assertEqual([p["id"] for p in self.store.all()], ["gp-ok"],
                         "拒绝时不许顺手删掉")

    def test_undone_plan_is_refused(self):
        """已撤销的计划也不能丢：它是执行过的审计记录，删了等于抹掉历史。"""
        self.store.add(_plan("gp-u", status="undone", executed=["op1"]))
        with self.assertRaises(AppError) as ctx:
            self.svc.discard_plan("gp-u")
        self.assertEqual(ctx.exception.code, "AI_PLAN_STALE")

    def test_pending_with_executed_ops_is_refused(self):
        """执行中途全失败仍是 pending，但已经动过手的不算「没执行过」。"""
        self.store.add(_plan("gp-mid", status="pending", executed=["op1"]))
        with self.assertRaises(AppError) as ctx:
            self.svc.discard_plan("gp-mid")
        self.assertEqual(ctx.exception.code, "AI_PLAN_STALE")

    def test_failed_pending_can_be_dropped(self):
        plan = _plan("gp-try")
        plan["apply_errors"] = [{"op_id": "op1", "message": "x"}]
        self.store.add(plan)
        self.assertTrue(self.svc.discard_plan("gp-try")["dropped"])

    def test_missing_plan_reports_not_found(self):
        with self.assertRaises(AppError) as ctx:
            self.svc.discard_plan("gp-nope")
        self.assertEqual(ctx.exception.code, "AI_PLAN_NOT_FOUND")

    def test_other_agent_cannot_drop(self):
        self.store.add(_plan("gp-a", agent="gardener"))
        with self.assertRaises(AppError) as ctx:
            self.svc.discard_plan("gp-a", "someone-else")
        self.assertEqual(ctx.exception.code, "AI_PLAN_NOT_FOUND")
        self.assertEqual(len(self.store.all()), 1)


class TestDropFromChat(_StoreCase):
    def test_tool_path_returns_receipt(self):
        self.store.add(_plan("gp-a"))
        self.assertEqual(self.svc.drop_from_chat("gardener", {"plan_id": "gp-a"}),
                         {"id": "gp-a", "title": "计划 gp-a", "dropped": True, "ops": 1})

    def test_missing_id_is_an_error_not_an_exception(self):
        out = self.svc.drop_from_chat("gardener", {})
        self.assertIn("plan_id", out["error"])

    def test_refusal_is_folded_into_error(self):
        self.store.add(_plan("gp-ok", status="executed", executed=["op1"]))
        out = self.svc.drop_from_chat("gardener", {"plan_id": "gp-ok"})
        self.assertIn("撤销", out["error"])


class _DropSpy:
    def __init__(self):
        self.calls = []

    def drop_from_chat(self, agent_id, args):
        self.calls.append((agent_id, dict(args)))
        return {"dropped": True, "id": args.get("plan_id")}


class TestToolWiring(unittest.TestCase):
    def test_gardener_sees_discard_plan(self):
        self.assertTrue(tool_allowed(GARDENER, "discard_plan"))
        names = [s["function"]["name"] for s in tool_specs(GARDENER)]
        self.assertIn("discard_plan", names)
        spec = PLAN_SPEC["discard_plan"]
        self.assertEqual(spec["parameters"]["required"], ["plan_id"])
        self.assertIn("discard_plan", TOOL_USAGE)

    def test_readonly_profile_cannot_drop(self):
        self.assertNotIn("discard_plan", READ_TOOLS)

    def test_capability_panel_lists_it_as_write(self):
        write = [x["id"] for x in public_profile(GARDENER)["capabilities"]["write"]]
        self.assertIn("discard_plan", write)

    def test_dispatch_routes_to_service(self):
        spy = _DropSpy()
        service = AIService(None, None, spy, None)
        out = service._call_tool(
            {"job": {"agent_id": "gardener"}, "profile": GARDENER,
             "allowed": None, "scope": {}},
            {"name": "discard_plan", "arguments": '{"plan_id":"gp-abc"}'})
        self.assertTrue(out["dropped"])
        self.assertEqual(spy.calls, [("gardener", {"plan_id": "gp-abc"})])


class TestFrontendEntry(unittest.TestCase):
    """静态守卫：上一版「只揭示最新一条」的老路不许回来。"""

    def _read(self, rel):
        return (ROOT / rel).read_text(encoding="utf-8")

    def test_card_has_discard_button(self):
        parts = self._read("web/js/components/gardener-plan-parts.js")
        self.assertIn("gd-discard", parts)
        plan = self._read("web/js/components/gardener-plan.js")
        self.assertIn("K.pending.arm", plan)
        self.assertIn("K.pending.drop", plan)

    def test_pending_list_replaces_reveal_first_only(self):
        chat = self._read("web/js/components/gardener-chat.js")
        self.assertNotIn("revealPending", chat,
                         "开场卡直接揭示 pending[0] 的老路会让其余计划不可达")
        self.assertIn("K.pending.entry", chat)
        page = self._read("web/js/components/gardener-pending.js")
        self.assertIn("ai_plan_drop", page)
        self.assertIn("再点一次丢弃", page)

    def test_page_loads_component_and_style(self):
        html = self._read("web/index.html")
        self.assertIn("js/components/gardener-pending.js", html)
        self.assertIn("css/gardener-pending.css", html)
        self.assertTrue((ROOT / "web/css/gardener-pending.css").exists())

    def test_api_surface_is_exposed(self):
        handler = self._read("app/api/handlers/ai.py")
        calls = self._read("app/api/calls/ai.py")
        self.assertIn("def plan_drop", handler)
        self.assertIn("def ai_plan_drop", calls)


if __name__ == "__main__":
    unittest.main()
