"""隐藏标签转省内存：谁该睡、谁该醒、关掉怎么收。

`MemoryUsageTargetLevel` 只改内存目标，脚本照跑、连接不断，所以这层只验排程和
档位表；真调 COM 的那一下在 `webview_power` 里，已用离屏探针验过（0→1→0）。
"""

import unittest
from unittest import mock

from app.platform.webview_power import SLEEP_MS
from tests.test_browser_tabs import make_tabs


class TestHiddenTabMemory(unittest.TestCase):
    """看的不排、藏的一分钟才降档、切回来立刻回升、降不了就记住别再问。"""

    def setUp(self):
        self.tabs, self.host, self.made = make_tabs()
        self.calls = []
        self.ok = True
        patcher = mock.patch(
            "app.platform.webview_power.set_level",
            side_effect=self._level,
        )
        patcher.start()
        self.addCleanup(patcher.stop)

    def _level(self, web, low):
        self.calls.append(bool(low))
        return self.ok

    def _sleep_job(self):
        for delay, fn in self.host.root.jobs:
            if delay == SLEEP_MS:
                return fn
        return None

    def test_open_a_second_tab_schedules_but_does_not_sleep_yet(self):
        self.tabs.ensure()
        self.tabs.open("https://a.b/", new=True)
        self.tabs.place()
        self.assertIsNotNone(self._sleep_job(), "藏起来的那块要排上")
        self.assertEqual(self.calls, [], "一分钟没到，别急着降档")

    def test_the_one_being_watched_is_never_scheduled(self):
        self.tabs.ensure()
        self.tabs.place()
        self.assertIsNone(self._sleep_job(), "正在看的那块不该排")

    def test_timer_fires_and_the_hidden_tab_falls_asleep(self):
        self.tabs.ensure()
        first = self.tabs.active
        self.tabs.open("https://a.b/", new=True)
        self.tabs.place()
        self._sleep_job()()
        self.assertEqual(self.calls, [True])
        self.assertEqual(self.tabs._levels[first], "low")

    def test_switching_back_wakes_it_right_away(self):
        self.tabs.ensure()
        first = self.tabs.active
        self.tabs.open("https://a.b/", new=True)
        self.tabs.place()
        self._sleep_job()()
        self.calls.clear()
        self.tabs.pick(first)
        self.assertEqual(self.calls, [False], "切回来的那块立刻回正常档")
        self.assertEqual(self.tabs._levels[first], "normal")

    def test_wake_leaves_a_tab_that_never_slept_alone(self):
        self.tabs.ensure()
        self.tabs.open("https://a.b/", new=True)
        self.tabs.pick(self.tabs.tabs[0].id)
        self.assertEqual(self.calls, [], "没睡过的再写一遍档位是白跑一趟 COM")

    def test_closing_drops_the_pending_timer(self):
        self.tabs.ensure()
        first = self.tabs.active
        self.tabs.open("https://a.b/", new=True)
        self.tabs.place()
        self.tabs.close(first)
        self.assertNotIn(first, self.tabs._levels)
        self.assertNotIn(first, self.tabs._sleep_jobs)

    def test_unsupported_runtime_is_not_asked_twice(self):
        self.ok = False
        self.tabs.ensure()
        first = self.tabs.active
        self.tabs.open("https://a.b/", new=True)
        self.tabs.place()
        self._sleep_job()()
        self.assertEqual(self.tabs._levels[first], "off")
        self.calls.clear()
        self.tabs.place()
        # 假定时器不会自己出队，所以看活表而不是 root.jobs
        self.assertNotIn(first, self.tabs._sleep_jobs, "降不了就记住，别每分钟再问一次")
        self.assertEqual(self.calls, [])


if __name__ == "__main__":
    unittest.main()
