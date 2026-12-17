"""JadeView 3.x regression tests. No native runtime or desktop is required."""

import ctypes
import unittest
from contextlib import ExitStack
from unittest.mock import Mock, call, patch

from jadeui import IPCManager, JadeUIApp, LocalServer, Window, on_app_event
from jadeui import webview as views
from jadeui.core import DLLManager
from jadeui.core.types import REQUEST_FAILED, REQUEST_SUCCEEDED, REQUEST_WAITING, IpcCallback


class JadeViewTests(unittest.TestCase):
    def setUp(self):
        self.manager = object.__new__(DLLManager)
        self.manager._init_instance("unused")
        self.native = self.manager.dll = Mock()
        self.manager._loaded = True
        self.manager._bind_object_functions()
        self.manager._available_functions.add("get_default_webview")
        for owner, instance in ((DLLManager, self.manager), (JadeUIApp, None)):
            singleton = patch.object(owner, "_instance", instance)
            singleton.start()
            self.addCleanup(singleton.stop)

    def test_unsubscribe_keeps_callback_until_native_completion(self):
        native = self.native
        self.assertIs(native.unsubscribe_event.restype, ctypes.c_uint64)
        native.on_app_event.return_value = 7
        native.unsubscribe_event.return_value = 2**33 + 1
        native.release_request.return_value = 0
        subscription = on_app_event(0, lambda event: None)
        self.addCleanup(views._ACTIVE_SUBSCRIPTIONS.pop, 7, None)
        states = iter((REQUEST_WAITING, REQUEST_SUCCEEDED))

        def read_result(request_id, out):
            out._obj.state = next(states)
            return 0

        native.get_request_result.side_effect = read_result
        with patch("jadeui.webview.threading.Thread") as worker:
            self.assertTrue(subscription.unsubscribe())
            self.assertFalse(subscription.unsubscribe())
            self.assertIs(views._ACTIVE_SUBSCRIPTIONS[7], subscription)
            self.assertIsNotNone(subscription._keepalive)
            worker.return_value.start.assert_called_once_with()
            kwargs = worker.call_args[1]
            kwargs["target"](*kwargs["args"])
        self.assertNotIn(7, views._ACTIVE_SUBSCRIPTIONS)
        self.assertIsNone(subscription._keepalive)
        native.release_request.assert_called_once_with(2**33 + 1)
        self.assertEqual(native.free_request_result.call_count, 2)

    def test_rejected_unsubscribe_can_be_retried(self):
        self.native.on_app_event.return_value = 8
        self.native.unsubscribe_event.side_effect = [0, 19]
        subscription = on_app_event(0, lambda event: None)
        self.addCleanup(views._ACTIVE_SUBSCRIPTIONS.pop, 8, None)
        self.assertFalse(subscription.unsubscribe())
        self.assertIsNotNone(subscription._keepalive)

        def read_result(request_id, out):
            out._obj.state = REQUEST_SUCCEEDED
            return 0

        self.native.get_request_result.side_effect = read_result
        self.assertTrue(subscription.unsubscribe())
        self.assertNotIn(8, views._ACTIVE_SUBSCRIPTIONS)
        self.native.release_request.assert_called_once_with(19)

    def test_failed_request_stays_failed_without_error_code(self):
        def read_result(request_id, out):
            out._obj.state = REQUEST_FAILED
            return 0

        self.native.get_request_result.side_effect = read_result
        request = views.Request(23)
        for _ in range(2):
            with self.assertRaises(RuntimeError):
                request.poll()
        self.native.release_request.assert_called_once_with(23)

    def _invoke_native_ipc(self, channel, source_id, message):
        (pointer,) = (
            arguments[1]
            for arguments, _ in self.native.register_ipc_handler.call_args_list
            if arguments[0] == channel
        )
        return ctypes.cast(pointer, IpcCallback)(source_id, message)

    def test_ipc_defaults_to_parent_window(self):
        self.native.get_webview_parent_window_id.side_effect = {6: 5, 9: 8}.__getitem__
        self.native.register_ipc_handler.return_value = 1
        ipc = IPCManager()
        handler = Mock(return_value=None)
        ipc.register_handler("windowAction", handler)
        ipc._ipc_callbacks["windowAction"](6, b"close")
        handler.assert_called_once_with(5, "close")

    def test_ipc_can_opt_in_to_distinct_webviews_of_the_same_window(self):
        self.native.get_webview_parent_window_id.side_effect = {6: 5, 7: 5}.__getitem__
        self.native.register_ipc_handler.return_value = 1
        ipc = IPCManager()
        by_window = Mock(return_value=None)
        by_view = Mock(return_value=None)
        ipc.register_handler("by-window", by_window)
        ipc.on("by-view", source_webview=True)(by_view)

        for webview_id in (6, 7):
            self._invoke_native_ipc(b"by-window", webview_id, b"source")
            self._invoke_native_ipc(b"by-view", webview_id, b"source")

        self.assertEqual(by_window.call_args_list, [call(5, "source"), call(5, "source")])
        self.assertEqual(by_view.call_args_list, [call(6, "source"), call(7, "source")])
        self.assertEqual(self.native.get_webview_parent_window_id.call_count, 2)

    def test_run_window_actions_use_parent_id_not_an_unrelated_window_id(self):
        self.native.get_webview_parent_window_id.return_value = 5
        self.native.register_ipc_handler.return_value = 1
        self.native.jade_text_create.return_value = 0
        window = Window()
        window.id = 5
        unrelated = Mock()
        app = Mock()
        app.is_ready.return_value = True

        def dispatch():
            self._invoke_native_ipc(b"windowAction", 6, b"minimize")
            self._invoke_native_ipc(b"windowAction:maximize", 6, b"")
            self._invoke_native_ipc(b"windowAction:close", 6, b"")

        app.run.side_effect = dispatch
        with ExitStack() as setup:
            setup.enter_context(patch.object(JadeUIApp, "get_instance", return_value=app))
            setup.enter_context(patch.object(Window, "_windows", {5: window, 6: unrelated}))
            actions = [
                setup.enter_context(patch.object(window, name))
                for name in ("minimize", "maximize", "close")
            ]
            window.run(url="about:blank")
        for action in actions:
            action.assert_called_once_with()
        self.assertEqual(unrelated.mock_calls, [])

    def test_drag_uses_parent_window_of_originating_webview(self):
        self.native.get_webview_parent_window_id.return_value = 5
        self.native.register_ipc_handler.return_value = 1
        self.native.create_webview_window.return_value = 5
        self.native.is_window_fullscreen.return_value = 0
        self.native.is_window_maximized.return_value = 0
        self.native.jade_text_create.return_value = 0
        window = Window(drag_regions=True)
        unrelated = Mock()
        with ExitStack() as setup:
            setup.enter_context(patch.object(Window, "_windows", {6: unrelated}))
            setup.enter_context(patch.object(Window, "_drag_ipc", None))
            setup.enter_context(patch.object(Window, "_global_handlers_registered", True))
            setup.enter_context(patch.object(window, "get_bounds", return_value={"x": 10, "y": 20}))
            window._create_window()
            self._invoke_native_ipc(b"__jadeui_drag_window__", 6, b"[true,3,8]")

        self.native.set_window_position.assert_called_once_with(5, 13, 28)
        self.assertEqual(unrelated.mock_calls, [])

    def test_page_events_use_parent_window(self):
        self.native.get_webview_parent_window_id.side_effect = {6: 5, 9: 8}.__getitem__
        window = Window()
        window.id = 5
        loaded = Mock(return_value=None)
        window.on_page_loaded(loaded)
        callback = window._callbacks[-1]
        callback(9, b'{"url":"other"}')
        callback(6, b'{"url":"local"}')
        loaded.assert_called_once_with("local")

    def test_resources_use_default_view_and_preserve_global_scope(self):
        self.native.get_default_webview.return_value = 6
        self.manager.register_resource(b"path", 5, 1, None, 0)
        self.native.register_resource.assert_called_once_with(b"path", 6, 1, None, 0)
        self.manager.clear_window_resources(5)
        self.native.clear_window_resources.assert_called_once_with(6)
        self.manager.get_file_icon(b"path", 48, 0, 1, None, 0)
        self.native.get_file_icon.assert_called_once_with(b"path", 48, 0, 1, None, 0)

    def test_ready_before_and_after_registration(self):
        app = JadeUIApp()
        early, late = Mock(), Mock()
        app.on_ready(early)
        app._on_app_ready(1, "success")
        app.on_ready(late)
        app._on_app_ready(1, "success")
        early.assert_called_once_with()
        late.assert_called_once_with()

    def test_stopped_server_does_not_register_on_ready(self):
        app = JadeUIApp()
        app._initialized = True
        app._app_signature = "Test_App"
        server = LocalServer()
        self.assertEqual(server._start_protocol(b"root"), "JADE://test-app.v")
        server.stop()
        app._on_app_ready(1, "success")
        self.native.set_protocol_service_path.assert_not_called()
        self.assertFalse(server.is_running)
