from __future__ import annotations

import os
import tempfile
import unittest
from unittest import mock

from app.platform import webview_downloads as downloads
from app.platform import webview_save_as as save_as


class FakeRoot:
    def __init__(self):
        self.timers = []
        self.cancelled = []

    def after(self, delay, callback):
        self.timers.append((delay, callback))
        return len(self.timers)

    def after_cancel(self, timer):
        self.cancelled.append(timer)


class FakeHost:
    def __init__(self):
        self.posts = []

    def post(self, kind, value):
        self.posts.append((kind, value))
        return "ok"


class FakeNotice:
    def __init__(self):
        self.calls = []
        self.expirations = []

    def show(self, *args, **kwargs):
        self.calls.append((args, kwargs))

    def expire(self, key, delay):
        self.expirations.append((key, delay))

    def shutdown(self):
        pass


class TestHelpers(unittest.TestCase):
    def test_safe_filename_cleans_windows_names_and_urls(self):
        cases = {
            "https://example.com/a%20b.zip?x=1": "a b.zip",
            r"\fails\bad:name?.txt": "bad_name_.txt",
            "CON.txt": "_CON.txt",
            "lpt9.log": "_lpt9.log",
            "...": "download",
            "": "download",
        }
        for value, expected in cases.items():
            with self.subTest(value=value):
                self.assertEqual(downloads.safe_filename(value), expected)

    def test_format_size_and_initial_directory(self):
        self.assertEqual(downloads.format_size(0), "0 B")
        self.assertEqual(downloads.format_size(1024), "1.0 KB")
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(downloads.initial_directory(os.path.join(tmp, "file.zip")), tmp)
        with mock.patch.object(downloads.os.path, "isdir", return_value=False):
            self.assertEqual(downloads.initial_directory(""), os.path.expanduser("~"))


    def test_com_event_sink_keeps_all_callback_thunks(self):
        payload = object()

        def invoke(this, sender, args):
            return 0

        with mock.patch.object(downloads.com, "_KEEP", []):
            sink = downloads.com._sink(invoke, payload)
            kept = downloads.com._KEEP
        self.assertGreaterEqual(len(kept), 5)
        self.assertIsInstance(kept[0], downloads.com._H_QI)
        self.assertIsInstance(kept[1], downloads.com._H_REF)
        self.assertIsInstance(kept[2], downloads.com._H_INVOKE)
        self.assertIs(downloads.com._payload(sink), payload)

    def test_start_callback_retains_args_for_queued_handler(self):
        emitted = []

        def get_deferral(obj, out):
            out._obj.value = 444
            return 0

        with mock.patch.object(downloads.com, "_payload",
                               return_value=lambda args, deferral: emitted.append((args, deferral))), \
                mock.patch.object(downloads.com, "_vtbl",
                                  return_value=[None] * downloads.ARGS_GET_DEFERRAL + [object()]), \
                mock.patch.object(downloads, "_GET_DEFERRAL", return_value=get_deferral), \
                mock.patch.object(downloads.com, "_call", return_value=1) as call, \
                mock.patch.object(downloads, "_put_bool", return_value=True) as put_bool, \
                mock.patch.object(downloads, "_complete") as complete:
            downloads._h_start(1, None, 111)
        self.assertEqual(emitted, [(111, 444)])
        call.assert_called_once_with(downloads.com._H_REF, 111, 1)
        put_bool.assert_called_once_with(111, downloads.ARGS_PUT_HANDLED, True)
        complete.assert_not_called()

    def test_start_callback_failure_releases_args_and_completes(self):
        def get_deferral(obj, out):
            out._obj.value = 444
            return 0

        def fail(args, value):
            raise RuntimeError("queue failed")

        with mock.patch.object(downloads.com, "_payload", return_value=fail), \
                mock.patch.object(downloads.com, "_vtbl",
                                  return_value=[None] * downloads.ARGS_GET_DEFERRAL + [object()]), \
                mock.patch.object(downloads, "_GET_DEFERRAL", return_value=get_deferral), \
                mock.patch.object(downloads.com, "_call", return_value=1), \
                mock.patch.object(downloads, "_put_bool", return_value=True) as put_bool, \
                mock.patch.object(downloads.com, "_release") as release, \
                mock.patch.object(downloads, "_complete") as complete:
            downloads._h_start(1, None, 111)
        self.assertEqual(put_bool.call_args_list, [
            mock.call(111, downloads.ARGS_PUT_HANDLED, True),
            mock.call(111, downloads.ARGS_PUT_CANCEL, True),
        ])
        release.assert_called_once_with(111)
        complete.assert_called_once_with(444)

    def test_start_callback_handled_failure_keeps_default_behavior(self):
        emitted = []

        def get_deferral(obj, out):
            out._obj.value = 444
            return 0

        with mock.patch.object(downloads.com, "_payload",
                               return_value=lambda *args: emitted.append(args)), \
                mock.patch.object(downloads.com, "_vtbl",
                                  return_value=[None] * downloads.ARGS_GET_DEFERRAL + [object()]), \
                mock.patch.object(downloads, "_GET_DEFERRAL", return_value=get_deferral), \
                mock.patch.object(downloads.com, "_call", return_value=1), \
                mock.patch.object(downloads, "_put_bool", return_value=False), \
                mock.patch.object(downloads.com, "_release") as release, \
                mock.patch.object(downloads, "_complete") as complete:
            downloads._h_start(1, None, 111)
        self.assertEqual(emitted, [])
        release.assert_called_once_with(111)
        complete.assert_called_once_with(444)


class TestDownloadManager(unittest.TestCase):
    def setUp(self):
        self.root = FakeRoot()
        self.host = FakeHost()
        self.manager = downloads.DownloadManager(self.root, self.host)
        self.manager.notices = FakeNotice()
        self.manager.registrations[7] = mock.sentinel.registration

    def test_missing_registration_releases_args_and_completes(self):
        self.manager.registrations.clear()
        with mock.patch.object(downloads, "_complete") as complete, \
                mock.patch.object(downloads, "_get_out") as get_out, \
                mock.patch.object(downloads.com, "_release") as release:
            self.manager.handle(("start", 7, 111, 222))
        complete.assert_called_once_with(222)
        release.assert_called_once_with(111)
        get_out.assert_not_called()

    def test_missing_operation_releases_args_and_completes(self):
        with mock.patch.object(downloads, "_get_out", return_value=0), \
                mock.patch.object(downloads, "_complete") as complete, \
                mock.patch.object(downloads.com, "_release") as release:
            self.manager.handle(("start", 7, 111, 222))
        complete.assert_called_once_with(222)
        release.assert_called_once_with(111)

    def test_cancel_save_sets_handled_and_cancel(self):
        with mock.patch.object(downloads, "_get_out", return_value=333), \
                mock.patch.object(downloads.com, "_read_text", return_value="https://e/x.zip"), \
                mock.patch.object(downloads.filedialog, "asksaveasfilename", return_value=""), \
                mock.patch.object(downloads, "_put_bool") as put_bool, \
                mock.patch.object(downloads, "_complete") as complete, \
                mock.patch.object(downloads.com, "_release") as release:
            self.manager.handle(("start", 7, 111, 222))
        self.assertEqual(put_bool.call_args_list, [mock.call(111, 9, True),
                                                   mock.call(111, 5, True)])
        complete.assert_called_once_with(222)
        self.assertEqual(release.call_args_list, [mock.call(333), mock.call(111)])
        self.assertEqual(self.manager.active, {})

    def test_duplicate_operation_is_handled_without_second_dialog(self):
        self.manager._operations.add(333)
        with mock.patch.object(downloads, "_get_out", return_value=333), \
                mock.patch.object(downloads.filedialog, "asksaveasfilename") as choose, \
                mock.patch.object(downloads, "_put_bool", return_value=True) as put_bool, \
                mock.patch.object(downloads, "_complete") as complete, \
                mock.patch.object(downloads.com, "_release") as release:
            self.manager.handle(("start", 7, 111, 222))
        choose.assert_not_called()
        put_bool.assert_called_once_with(111, downloads.ARGS_PUT_HANDLED, True)
        complete.assert_called_once_with(222)
        self.assertEqual(release.call_args_list, [mock.call(333), mock.call(111)])
        self.assertIn(333, self.manager._operations)

    def test_accept_save_tracks_operation_and_sets_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = os.path.join(tmp, "chosen.zip")
            with mock.patch.object(downloads, "_get_out", return_value=333), \
                    mock.patch.object(downloads.com, "_read_text", return_value="https://e/x.zip"), \
                    mock.patch.object(downloads.filedialog, "asksaveasfilename", return_value=target), \
                    mock.patch.object(downloads.com, "_call", return_value=1) as call, \
                    mock.patch.object(downloads, "_put_path", return_value=True) as put_path, \
                    mock.patch.object(downloads, "_put_bool", return_value=True) as put_bool, \
                    mock.patch.object(downloads, "_complete") as complete, \
                    mock.patch.object(downloads.com, "_release") as release:
                self.manager.handle(("start", 7, 111, 222))
                active = self.manager.active[1]
                self.assertEqual((active.operation, active.path), (333, target))
                put_path.assert_called_once_with(111, target)
                put_bool.assert_called_once_with(111, 9, True)
                call.assert_any_call(downloads.com._H_REF, 333, 1)
                self.assertEqual(self.root.timers[0][0], downloads.POLL_MS)
                self.manager.registrations.clear()
                self.manager.shutdown()
        self.assertEqual(release.call_args_list, [mock.call(333), mock.call(111), mock.call(333)])
        complete.assert_called_once_with(222)
        self.assertIn(1, self.root.cancelled)

    def test_save_as_followup_reuses_path_without_second_dialog(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = os.path.join(tmp, "chosen.png")
            self.manager.save_as.remember_path(7, target)
            with mock.patch.object(downloads, "_get_out", return_value=333), \
                    mock.patch.object(downloads.com, "_read_text", return_value=target), \
                    mock.patch.object(downloads.filedialog, "asksaveasfilename") as choose, \
                    mock.patch.object(downloads.com, "_call", return_value=1), \
                    mock.patch.object(downloads, "_put_path", return_value=True) as put_path, \
                    mock.patch.object(downloads, "_put_bool", return_value=True), \
                    mock.patch.object(downloads, "_complete") as complete, \
                    mock.patch.object(downloads.com, "_release") as release:
                self.manager.handle(("start", 7, 111, 222))
                choose.assert_not_called()
                put_path.assert_called_once_with(111, target)
                self.assertEqual(self.manager.active[1].path, target)
                self.manager.registrations.clear()
                self.manager.shutdown()
        complete.assert_called_once_with(222)
        self.assertEqual(release.call_args_list, [mock.call(333), mock.call(111), mock.call(333)])

    def test_path_failure_cancels_instead_of_opening_default_dialog(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = os.path.join(tmp, "chosen.zip")
            with mock.patch.object(downloads, "_get_out", return_value=333), \
                    mock.patch.object(downloads.com, "_read_text", return_value="https://e/x.zip"), \
                    mock.patch.object(downloads.filedialog, "asksaveasfilename", return_value=target), \
                    mock.patch.object(downloads.com, "_call", return_value=1), \
                    mock.patch.object(downloads, "_put_path", return_value=False), \
                    mock.patch.object(downloads, "_put_bool", return_value=True) as put_bool, \
                    mock.patch.object(downloads, "_complete") as complete, \
                    mock.patch.object(downloads.com, "_release") as release:
                self.manager.handle(("start", 7, 111, 222))
                self.manager.registrations.clear()
                self.manager.shutdown()
        self.assertEqual(self.manager.active, {})
        self.assertNotIn(333, self.manager._operations)
        self.assertEqual(put_bool.call_args_list[-2:], [
            mock.call(111, downloads.ARGS_PUT_HANDLED, True),
            mock.call(111, downloads.ARGS_PUT_CANCEL, True),
        ])
        self.assertEqual(self.manager.notices.calls[-1][0][2], "保存路径设置失败，下载已取消")
        self.assertEqual(release.call_args_list, [mock.call(333), mock.call(111)])
        complete.assert_called_once_with(222)

    def test_handled_failure_cancels_instead_of_opening_default_dialog(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = os.path.join(tmp, "chosen.zip")
            with mock.patch.object(downloads, "_get_out", return_value=333), \
                    mock.patch.object(downloads.com, "_read_text", return_value="https://e/x.zip"), \
                    mock.patch.object(downloads.filedialog, "asksaveasfilename", return_value=target), \
                    mock.patch.object(downloads.com, "_call", return_value=1), \
                    mock.patch.object(downloads, "_put_path", return_value=True), \
                    mock.patch.object(downloads, "_put_bool", side_effect=[False, True, True]) as put_bool, \
                    mock.patch.object(downloads, "_complete") as complete, \
                    mock.patch.object(downloads.com, "_release") as release:
                self.manager.handle(("start", 7, 111, 222))
                self.manager.registrations.clear()
                self.manager.shutdown()
        self.assertEqual(self.manager.active, {})
        self.assertNotIn(333, self.manager._operations)
        self.assertEqual(put_bool.call_args_list, [
            mock.call(111, downloads.ARGS_PUT_HANDLED, True),
            mock.call(111, downloads.ARGS_PUT_HANDLED, True),
            mock.call(111, downloads.ARGS_PUT_CANCEL, True),
        ])
        self.assertEqual(release.call_args_list, [mock.call(333), mock.call(111)])
        complete.assert_called_once_with(222)

    def test_completed_download_releases_tracking_and_offers_open(self):
        active = downloads._Active(1, 7, 333, os.path.join("tmp", "x.zip"), "x.zip")
        self.manager.active[1] = active
        with mock.patch.object(downloads, "_get_number", side_effect=[2, 0]), \
                mock.patch.object(downloads.com, "_read_text", return_value=active.path), \
                mock.patch.object(downloads.com, "_release") as release:
            self.manager._state(1)
        self.assertEqual(self.manager.active, {})
        release.assert_called_once_with(333)
        args, _ = self.manager.notices.calls[-1]
        self.assertEqual(args[1:3], ("x.zip", "下载完成"))
        self.assertEqual(args[3][0], "打开文件")
        self.assertTrue(callable(args[3][1]))
        self.assertEqual(self.manager.notices.expirations[-1], (1, 7000))

    def test_user_cancel_and_failure_finish_download(self):
        for reason, detail in ((26, "已取消下载"), (3, "下载失败：磁盘空间不足")):
            with self.subTest(reason=reason):
                active = downloads._Active(1, 7, 333, os.path.join("tmp", "x.zip"), "x.zip")
                self.manager.active[1] = active
                with mock.patch.object(downloads, "_get_number", side_effect=[1, reason]), \
                        mock.patch.object(downloads.com, "_release") as release:
                    self.manager._state(1)
                self.assertEqual(self.manager.active, {})
                self.assertEqual(self.manager.notices.calls[-1][0][2], detail)
                release.assert_called_once_with(333)

    def test_automatic_resume_reason_keeps_operation(self):
        active = downloads._Active(1, 7, 333, os.path.join("tmp", "x.zip"), "x.zip")
        self.manager.active[1] = active
        with mock.patch.object(downloads, "_get_number", side_effect=[1, 18]), \
                mock.patch.object(downloads.com, "_release") as release:
            self.manager._state(1)
        self.assertIn(1, self.manager.active)
        release.assert_not_called()
        self.assertIn("自动续传", self.manager.notices.calls[-1][0][2])

    def test_poll_reads_each_active_download_once_and_stops_when_empty(self):
        active = downloads._Active(1, 7, 333, os.path.join("tmp", "x.zip"), "x.zip")
        self.manager.active[1] = active
        with mock.patch.object(self.manager, "_progress") as progress, \
                mock.patch.object(self.manager, "_state", side_effect=lambda key: self.manager.active.pop(key)):
            self.manager._poll()
        progress.assert_called_once_with(1)
        self.assertEqual(self.manager.active, {})
        self.assertEqual(len(self.root.timers), 0)

    def test_cancel_calls_operation_and_updates_notice(self):
        active = downloads._Active(1, 7, 333, os.path.join("tmp", "x.zip"), "x.zip")
        self.manager.active[1] = active
        with mock.patch.object(downloads.com, "_call", return_value=0) as call:
            self.manager.cancel(1)
        call.assert_called_once_with(downloads._NOARGS, 333, downloads.OP_CANCEL)
        self.assertEqual(self.manager.notices.calls[-1][0][2], "正在取消…")

    def test_unknown_event_is_ignored(self):
        with mock.patch.object(self.manager, "_start") as start:
            self.manager.handle(("bytes", 999, 333))
        start.assert_not_called()

    def test_save_as_event_is_routed_to_save_as_manager(self):
        value = ("saveas", 7, 111, 222)
        with mock.patch.object(self.manager.save_as, "handle") as handle:
            self.manager.handle(value)
        handle.assert_called_once_with(value)

    def test_repeated_install_waits_on_only_one_retry(self):
        web = mock.sentinel.web
        tab = mock.Mock(web=web, id=8)
        with mock.patch.object(downloads.com, "_core_handle", return_value=0), \
                mock.patch.object(downloads.com, "is_alive", return_value=True):
            self.manager.install(tab)
            self.manager.install(tab)
        self.assertEqual(len(self.root.timers), 1)
        self.assertIn(8, self.manager._installing)

    def test_install_queries_core4_and_detach_removes_handler(self):
        web = mock.sentinel.web
        tab = mock.Mock(web=web, id=7)
        self.manager.registrations.clear()
        with mock.patch.object(downloads.com, "_core_handle", return_value=99), \
                mock.patch.object(downloads.com, "_query", side_effect=[88, 0]) as query, \
                mock.patch.object(downloads.com, "_release") as release, \
                mock.patch.object(downloads.com, "_sink", return_value=77), \
                mock.patch.object(downloads, "_add_event", return_value=55) as add:
            self.manager.install(tab)
            self.assertEqual(query.call_args_list, [
                mock.call(99, downloads.IID_CORE_4),
                mock.call(88, save_as.IID_CORE_25),
            ])
            add.assert_called_once_with(88, downloads.ADD_DOWNLOAD_STARTING, 77)
            self.assertEqual(self.manager.registrations[7].token, 55)
            with mock.patch.object(downloads, "_remove_event") as remove_event:
                self.manager.detach(7)
            remove_event.assert_called_once_with(88, downloads.REMOVE_DOWNLOAD_STARTING, 55)
        self.assertEqual(self.manager.registrations, {})
        self.assertEqual(release.call_args_list, [mock.call(99), mock.call(88)])


if __name__ == "__main__":
    unittest.main()
