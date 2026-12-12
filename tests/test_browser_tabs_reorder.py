"""内置浏览器标签的拖拽调序：纯顺序运算 + 前端接线 + 宿主桥参数。

手势本身复用 `web/js/components/pet-quick-sort.js`（axis:'x'），不在这里重测
pointer 事件；这里钉的是「拖完交给宿主的落点怎么变成 tabs 顺序」以及
「三条接线（前端 / 桥 / 宿主）有没有接上」。经曲从 test_browser_tabs.make_tabs，
不另造假工厂、不起 GUI。
"""

import json
import unittest
from pathlib import Path
from types import SimpleNamespace

from app.platform.browser_order import move_to
from tests.test_browser_tabs import make_tabs

ROOT = Path(__file__).resolve().parent.parent


def ids(items):
    return [one.id for one in items]


class TestMoveTo(unittest.TestCase):
    """纯列表运算：落点是最终下标，越界夹取，认不出就原样返回。"""

    def setUp(self):
        self.items = [SimpleNamespace(id=i) for i in (1, 2, 3)]

    def test_forward_and_backward(self):
        self.assertEqual(ids(move_to(self.items, 1, 2)), [2, 3, 1])
        self.assertEqual(ids(move_to(self.items, 3, 0)), [3, 1, 2])

    def test_middle(self):
        self.assertEqual(ids(move_to(self.items, 1, 1)), [2, 1, 3])

    def test_unknown_and_same_are_noop(self):
        self.assertIs(move_to(self.items, 99, 0), self.items)
        self.assertIs(move_to(self.items, "x", 0), self.items)
        self.assertIs(move_to(self.items, 2, 1), self.items)

    def test_out_of_range_clamps(self):
        self.assertEqual(ids(move_to(self.items, 3, 99)), [1, 2, 3])
        self.assertEqual(ids(move_to(self.items, 3, -5)), [3, 1, 2])

    def test_bad_target_leaves_order_alone(self):
        for value in (None, "x", ""):
            self.assertIs(move_to(self.items, 1, value), self.items)

    def test_source_is_not_mutated(self):
        move_to(self.items, 1, 2)
        self.assertEqual(ids(self.items), [1, 2, 3])


class TestBrowserTabsReorder(unittest.TestCase):
    def setUp(self):
        self.tabs, self.host, self.made = make_tabs()
        self.tabs.ensure()
        self.tabs.open("https://a.b/1", new=True)
        self.tabs.open("https://a.b/2", new=True)

    def rendered_ids(self):
        call = self.host.app_web.calls[-1]
        state = json.loads(call.split("render(", 1)[1].rstrip(");"))
        return [row["id"] for row in state["tabs"]]

    def test_reorder_only_changes_order(self):
        before = ids(self.tabs.tabs)
        active = self.tabs.active
        self.tabs.reorder(before[2], 0)
        self.assertEqual(ids(self.tabs.tabs), [before[2], before[0], before[1]])
        self.assertEqual(self.tabs.active, active)
        self.assertEqual(len(self.made), 3)          # 一块 WebView2 都没重建
        for web in self.made:
            self.assertEqual(web.webview.destroyed, 0)

    def test_sync_pushes_the_new_order(self):
        before = ids(self.tabs.tabs)
        self.tabs.sync()
        self.tabs.reorder(before[0], 2)
        self.tabs.sync()
        self.assertEqual(self.rendered_ids(), [before[1], before[2], before[0]])

    def test_unknown_id_and_bad_index_are_quiet(self):
        before = ids(self.tabs.tabs)
        self.tabs.reorder(9999, 0)
        self.tabs.reorder(before[0], "x")
        self.assertEqual(ids(self.tabs.tabs), before)

    def test_command_dispatches_move_with_drop_index(self):
        before = ids(self.tabs.tabs)
        self.tabs.command(("move", before[0], 2))
        self.assertEqual(ids(self.tabs.tabs), [before[1], before[2], before[0]])

    def test_command_still_accepts_two_arguments(self):
        before = ids(self.tabs.tabs)
        self.tabs.command(("pick", before[0]))
        self.assertEqual(self.tabs.active, before[0])


class TestFrontendWiring(unittest.TestCase):
    def src(self, rel):
        return (ROOT / rel).read_text(encoding="utf-8")

    def test_reuses_shared_horizontal_sort(self):
        js = self.src("web/js/views/browser-tabs.js")
        self.assertIn("G.petQuickSort.attach", js)
        self.assertIn("axis: 'x'", js)
        self.assertIn("send('move', id, to)", js)
        self.assertIn("if (suppressClick) return;", js)  # 吞拖完补发的 click
        css = self.src("web/css/browser-tabs.css")
        self.assertIn(".btab.qn-lift", css)
        self.assertIn(".btab-list.qn-sorting", css)

    def test_add_button_follows_the_empty_tail_slot(self):
        js = self.src("web/js/views/browser-tabs.js")
        shared = self.src("web/js/components/pet-quick-sort.js")
        css = self.src("web/css/browser-tabs.css")
        self.assertIn("onShift: followAdd", js)
        self.assertIn("info.to >= info.count || (info.from === last && info.to === last)", js)
        self.assertIn("drag.opts.onShift({ from, to, step:", shared)
        self.assertIn("transition: transform", css)

    def test_shared_sort_loads_before_the_strip(self):
        html = self.src("web/index.html")
        self.assertLess(html.index("js/components/pet-quick-sort.js"),
                        html.index("js/views/browser-tabs.js"))

    def test_host_bridge_accepts_the_drop_index(self):
        host = self.src("app/platform/native_host.py")
        self.assertIn("lambda act, tid, to=0", host)

    def test_three_arg_call_is_guarded_in_the_frontend(self):
        js = self.src("web/js/views/browser-tabs.js")
        self.assertIn("if (at === undefined) window.hostTabs(action, id || 0);", js)
        self.assertIn("window.hostTabs(action, id || 0, at);", js)


if __name__ == "__main__":
    unittest.main()
