from __future__ import annotations

import os
import tempfile
import unittest
from unittest import mock

from app.platform import webview_save_as as save_as


class FakeRoot:
    pass


class FakeHost:
    def __init__(self):
        self.posts = []

    def post(self, kind, value):
        self.posts.append((kind, value))
        return "ok"


def get_deferral(obj, out):
    out._obj.value = 444
    return 0


class TestSaveAsCallback(unittest.TestCase):
    def test_callback_suppresses_dialog_before_queueing(self):
        emitted = []

        def emit(args, deferral):
            emitted.append((args, deferral))

        with mock.patch.object(save_as.com, "_payload", return_value=emit), \
                mock.patch.object(save_as.com, "_vtbl",
                                  return_value=[None] * save_as.ARGS_GET_DEFERRAL + [object()]), \
                mock.patch.object(save_as, "_GET_DEFERRAL", return_value=get_deferral), \
                mock.patch.object(save_as.com, "_call", return_value=1) as call, \
                mock.patch.object(save_as, "_put_bool", return_value=True) as put_bool, \
                mock.patch.object(save_as, "_complete") as complete:
            save_as._h_save_as(1, None, 111)
        self.assertEqual(emitted, [(111, 444)])
        call.assert_called_once_with(save_as.com._H_REF, 111, 1)
        put_bool.assert_called_once_with(111, save_as.ARGS_PUT_SUPPRESS, True)
        complete.assert_not_called()

    def test_queue_failure_cancels_and_releases_args(self):
        def fail(args, deferral):
            raise RuntimeError("queue failed")

        with mock.patch.object(save_as.com, "_payload", return_value=fail), \
                mock.patch.object(save_as.com, "_vtbl",
                                  return_value=[None] * save_as.ARGS_GET_DEFERRAL + [object()]), \
                mock.patch.object(save_as, "_GET_DEFERRAL", return_value=get_deferral), \
                mock.patch.object(save_as.com, "_call", return_value=1), \
                mock.patch.object(save_as, "_put_bool", return_value=True) as put_bool, \
                mock.patch.object(save_as.com, "_release") as release, \
                mock.patch.object(save_as, "_complete") as complete:
            save_as._h_save_as(1, None, 111)
        self.assertEqual(put_bool.call_args_list, [
            mock.call(111, save_as.ARGS_PUT_SUPPRESS, True),
            mock.call(111, save_as.ARGS_PUT_CANCEL, True),
        ])
        release.assert_called_once_with(111)
        complete.assert_called_once_with(444)

    def test_suppress_failure_preserves_default_dialog(self):
        emitted = []
        with mock.patch.object(save_as.com, "_payload",
                               return_value=lambda *args: emitted.append(args)), \
                mock.patch.object(save_as.com, "_vtbl",
                                  return_value=[None] * save_as.ARGS_GET_DEFERRAL + [object()]), \
                mock.patch.object(save_as, "_GET_DEFERRAL", return_value=get_deferral), \
                mock.patch.object(save_as.com, "_call", return_value=1), \
                mock.patch.object(save_as, "_put_bool", return_value=False), \
                mock.patch.object(save_as.com, "_release") as release, \
                mock.patch.object(save_as, "_complete") as complete:
            save_as._h_save_as(1, None, 111)
        self.assertEqual(emitted, [])
        release.assert_called_once_with(111)
        complete.assert_called_once_with(444)

    def test_missing_deferral_does_not_take_over(self):
        with mock.patch.object(save_as.com, "_payload", return_value=lambda *args: None), \
                mock.patch.object(save_as.com, "_vtbl",
                                  return_value=[None] * save_as.ARGS_GET_DEFERRAL + [object()]), \
                mock.patch.object(save_as, "_GET_DEFERRAL", return_value=lambda obj, out: 1), \
                mock.patch.object(save_as.com, "_call") as call, \
                mock.patch.object(save_as, "_complete") as complete:
            save_as._h_save_as(1, None, 111)
        call.assert_not_called()
        complete.assert_not_called()


class TestSaveAsManager(unittest.TestCase):
    def setUp(self):
        self.root = FakeRoot()
        self.host = FakeHost()
        self.manager = save_as.SaveAsManager(
            self.root, self.host, lambda value: os.path.basename(value) or "download",
            lambda value: os.path.dirname(value) or os.path.expanduser("~"))
        self.manager.registrations[7] = mock.sentinel.registration

    def test_accept_sets_path_and_allows_confirmed_overwrite(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = os.path.join(tmp, "chosen.png")
            with mock.patch.object(save_as.com, "_read_text", side_effect=["", "image/png"]), \
                    mock.patch.object(save_as.filedialog, "asksaveasfilename",
                                      return_value=target) as choose, \
                    mock.patch.object(save_as, "_put_path", return_value=True) as put_path, \
                    mock.patch.object(save_as, "_put_bool", return_value=True) as put_bool, \
                    mock.patch.object(save_as.com, "_release") as release, \
                    mock.patch.object(save_as, "_complete") as complete:
                self.manager.handle(("saveas", 7, 111, 222))
        self.assertEqual(choose.call_args.kwargs["initialfile"], "image.png")
        self.assertEqual(choose.call_args.kwargs["title"], "保存图片")
        put_path.assert_called_once_with(111, target)
        self.assertEqual(put_bool.call_args_list, [
            mock.call(111, save_as.ARGS_PUT_ALLOW_REPLACE, True),
            mock.call(111, save_as.ARGS_PUT_SUPPRESS, True),
        ])
        release.assert_called_once_with(111)
        complete.assert_called_once_with(222)
        self.assertEqual(self.manager.take_path(7, target), target)
        self.assertEqual(self.manager.take_path(7, target), "")

    def test_followup_path_ignores_unrelated_download(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = os.path.join(tmp, "chosen.png")
            other = os.path.join(tmp, "other.zip")
            self.manager.remember_path(7, target)
            self.assertEqual(self.manager.take_path(7, other), "")
            self.assertEqual(self.manager.take_path(7, target), target)

    def test_expired_followup_path_is_not_reused(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = os.path.join(tmp, "chosen.png")
            with mock.patch.object(save_as.time, "monotonic", side_effect=[100, 116]):
                self.manager.remember_path(7, target)
                self.assertEqual(self.manager.take_path(7, target), "")
        self.assertEqual(self.manager._pending, {})

    def test_detach_discards_pending_followup_path(self):
        self.manager.registrations.clear()
        self.manager.remember_path(7, os.path.join("tmp", "chosen.png"))
        self.manager.detach(7)
        self.assertEqual(self.manager._pending, {})

    def test_default_path_supplies_filename_and_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            default = os.path.join(tmp, "original.jpg")
            target = os.path.join(tmp, "chosen.jpg")
            with mock.patch.object(save_as.com, "_read_text", return_value=default), \
                    mock.patch.object(save_as.filedialog, "asksaveasfilename",
                                      return_value=target) as choose, \
                    mock.patch.object(save_as, "_put_path", return_value=True), \
                    mock.patch.object(save_as, "_put_bool", return_value=True), \
                    mock.patch.object(save_as.com, "_release"), \
                    mock.patch.object(save_as, "_complete"):
                self.manager.handle(("saveas", 7, 111, 222))
        self.assertEqual(choose.call_args.kwargs["initialdir"], tmp)
        self.assertEqual(choose.call_args.kwargs["initialfile"], "original.jpg")

    def test_cancel_save_never_restores_native_dialog(self):
        with mock.patch.object(save_as.com, "_read_text", side_effect=["", "image/png"]), \
                mock.patch.object(save_as.filedialog, "asksaveasfilename", return_value=""), \
                mock.patch.object(save_as, "_put_path") as put_path, \
                mock.patch.object(save_as, "_put_bool", return_value=True) as put_bool, \
                mock.patch.object(save_as.com, "_release") as release, \
                mock.patch.object(save_as, "_complete") as complete:
            self.manager.handle(("saveas", 7, 111, 222))
        put_path.assert_not_called()
        put_bool.assert_called_once_with(111, save_as.ARGS_PUT_CANCEL, True)
        release.assert_called_once_with(111)
        complete.assert_called_once_with(222)

    def test_missing_registration_cancels_and_finishes(self):
        self.manager.registrations.clear()
        with mock.patch.object(save_as.com, "_read_text") as read_text, \
                mock.patch.object(save_as, "_put_bool", return_value=True) as put_bool, \
                mock.patch.object(save_as.com, "_release") as release, \
                mock.patch.object(save_as, "_complete") as complete:
            self.manager.handle(("saveas", 7, 111, 222))
        read_text.assert_not_called()
        put_bool.assert_called_once_with(111, save_as.ARGS_PUT_CANCEL, True)
        release.assert_called_once_with(111)
        complete.assert_called_once_with(222)

    def test_missing_directory_cancels_without_setting_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = os.path.join(tmp, "missing", "chosen.png")
            with mock.patch.object(save_as.com, "_read_text", return_value=""), \
                    mock.patch.object(save_as.filedialog, "asksaveasfilename", return_value=target), \
                    mock.patch.object(save_as, "_put_path") as put_path, \
                    mock.patch.object(save_as, "_put_bool", return_value=True) as put_bool, \
                    mock.patch.object(save_as.com, "_release"), \
                    mock.patch.object(save_as, "_complete"):
                self.manager.handle(("saveas", 7, 111, 222))
        put_path.assert_not_called()
        put_bool.assert_called_once_with(111, save_as.ARGS_PUT_CANCEL, True)

    def test_path_failure_cancels_instead_of_reopening_default_dialog(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = os.path.join(tmp, "chosen.png")
            with mock.patch.object(save_as.com, "_read_text", return_value=""), \
                    mock.patch.object(save_as.filedialog, "asksaveasfilename", return_value=target), \
                    mock.patch.object(save_as, "_put_path", return_value=False), \
                    mock.patch.object(save_as, "_put_bool", return_value=True) as put_bool, \
                    mock.patch.object(save_as.com, "_release") as release, \
                    mock.patch.object(save_as, "_complete") as complete:
                self.manager.handle(("saveas", 7, 111, 222))
        put_bool.assert_called_once_with(111, save_as.ARGS_PUT_CANCEL, True)
        release.assert_called_once_with(111)
        complete.assert_called_once_with(222)

    def test_dialog_exception_cancels_and_finishes(self):
        with mock.patch.object(save_as.com, "_read_text", return_value=""), \
                mock.patch.object(save_as.filedialog, "asksaveasfilename",
                                  side_effect=RuntimeError("dialog failed")), \
                mock.patch.object(save_as, "_put_bool", return_value=True) as put_bool, \
                mock.patch.object(save_as.com, "_release") as release, \
                mock.patch.object(save_as, "_complete") as complete:
            self.manager.handle(("saveas", 7, 111, 222))
        put_bool.assert_called_once_with(111, save_as.ARGS_PUT_CANCEL, True)
        release.assert_called_once_with(111)
        complete.assert_called_once_with(222)

    def test_install_registers_core25_and_detach_removes_handler(self):
        self.manager.registrations.clear()
        with mock.patch.object(save_as.com, "_query", return_value=88) as query, \
                mock.patch.object(save_as.com, "_sink", return_value=77), \
                mock.patch.object(save_as, "_add_event", return_value=55) as add, \
                mock.patch.object(save_as, "_remove_event") as remove, \
                mock.patch.object(save_as.com, "_release") as release:
            self.manager.install(99, 7)
            query.assert_called_once_with(99, save_as.IID_CORE_25)
            add.assert_called_once_with(88, 77)
            self.assertEqual(self.manager.registrations[7].token, 55)
            self.manager.detach(7)
            remove.assert_called_once_with(88, 55)
        self.assertEqual(self.manager.registrations, {})
        release.assert_called_once_with(88)

    def test_older_runtime_keeps_default_save_as_behavior(self):
        self.manager.registrations.clear()
        with mock.patch.object(save_as.com, "_query", return_value=0), \
                mock.patch.object(save_as.com, "_sink") as sink, \
                mock.patch.object(save_as, "_add_event") as add:
            self.manager.install(99, 7)
        sink.assert_not_called()
        add.assert_not_called()
        self.assertEqual(self.manager.registrations, {})

    def test_registration_failure_releases_core25(self):
        self.manager.registrations.clear()
        with mock.patch.object(save_as.com, "_query", return_value=88), \
                mock.patch.object(save_as.com, "_sink", return_value=77), \
                mock.patch.object(save_as, "_add_event", return_value=-1), \
                mock.patch.object(save_as.com, "_release") as release:
            self.manager.install(99, 7)
        release.assert_called_once_with(88)
        self.assertEqual(self.manager.registrations, {})


if __name__ == "__main__":
    unittest.main()
