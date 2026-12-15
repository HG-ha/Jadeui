"""JadeView 3.x regression tests. No native runtime or desktop is required."""

import ctypes
import unittest
from unittest.mock import Mock, patch

from jadeui import IPCManager, JadeUIApp, LocalServer, Window, on_app_event
from jadeui import webview as views
from jadeui.core import DLLManager
from jadeui.core.types import REQUEST_FAILED, REQUEST_SUCCEEDED, REQUEST_WAITING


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

    def test_ipc_and_page_events_use_parent_window(self):
        self.native.get_webview_parent_window_id.side_effect = {6: 5, 9: 8}.__getitem__
        self.native.register_ipc_handler.return_value = 1
        ipc = IPCManager()
        handler = Mock(return_value=None)
        ipc.register_handler("windowAction", handler)
        ipc._ipc_callbacks["windowAction"](6, b"close")
        handler.assert_called_once_with(5, "close")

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
