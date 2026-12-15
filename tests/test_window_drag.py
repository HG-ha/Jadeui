"""Custom title bar behavior without a desktop or a JadeView DLL."""

import unittest
from unittest.mock import Mock, call, patch

from jadeui import Window
from jadeui._window_drag import DRAG_PRELOAD, handle_drag


class WindowDragTests(unittest.TestCase):
    def setUp(self):
        self.dll = Mock()
        self.dll.is_window_fullscreen.return_value = 0
        self.dll.is_window_maximized.return_value = 0
        self.dll.register_ipc_handler.return_value = 1
        self.dll.create_webview_window.side_effect = [1, 2, 3]
        for attr, value in (
            ("_windows", {}),
            ("_drag_ipc", None),
            ("_global_handlers_registered", True),
        ):
            patched = patch.object(Window, attr, value)
            patched.start()
            self.addCleanup(patched.stop)

    def create_window(self, **options):
        window = Window(dll_manager=self.dll, **options)
        window._create_window()
        return window

    def test_drag_is_opt_in_and_keeps_existing_preload(self):
        preload = "window.appReady = true"
        self.create_window(preload_js=preload)
        self.dll.register_ipc_handler.assert_not_called()
        self.create_window(preload_js=preload, drag_regions=True)
        self.create_window(drag_regions=True)
        self.dll.register_ipc_handler.assert_called_once()
        scripts = [
            args[3]._obj.preload_js.decode()
            for args, _ in self.dll.create_webview_window.call_args_list
        ]
        self.assertEqual(scripts[0], preload)
        self.assertTrue(scripts[1].startswith(preload))
        self.assertIn(DRAG_PRELOAD, scripts[1])
        self.assertIn(DRAG_PRELOAD, scripts[2])

    def test_offsets_use_each_windows_own_start_position(self):
        first = self.create_window(drag_regions=True)
        second = self.create_window(drag_regions=True)
        first.get_bounds = Mock(side_effect=[{"x": -200, "y": 40}, {"x": 60, "y": 80}])
        second.get_bounds = Mock(return_value={"x": 100, "y": 200})
        handle_drag(first.id, "[true,10,15]")
        handle_drag(second.id, "[true,-8,6]")
        handle_drag(first.id, "[false,25,10]")
        handle_drag(first.id, "[true,5,-12]")
        self.assertEqual(
            self.dll.set_window_position.call_args_list,
            [call(1, -190, 55), call(2, 92, 206), call(1, -175, 50), call(1, 65, 68)],
        )

    def test_ignored_messages_do_not_move_windows(self):
        plain = self.create_window()
        window = self.create_window(drag_regions=True)
        window.get_bounds = Mock(return_value={"x": 10, "y": 20})
        self.assertEqual(handle_drag(plain.id, "[true,5,8]"), 0)
        for message in (
            "",
            "[]",
            "[false,5,8]",
            "[true,1.5,0]",
            "[true,true,0]",
            "[true,2147483647,0]",
        ):
            self.assertEqual(handle_drag(window.id, message), 0)
        window._on_closed()
        self.assertEqual(handle_drag(2, "[true,5,8]"), 0)
        self.dll.set_window_position.assert_not_called()

    def test_maximized_and_fullscreen_windows_ignore_drag(self):
        window = self.create_window(drag_regions=True)
        window.get_bounds = Mock(return_value={"x": 10, "y": 20})
        self.assertEqual(handle_drag(window.id, "[true,10,10]"), 1)
        self.dll.is_window_maximized.return_value = 1
        self.assertEqual(handle_drag(window.id, "[true,5,5]"), 0)
        self.assertEqual(handle_drag(window.id, "[false,10,10]"), 0)
        self.dll.is_window_maximized.return_value = 0
        self.dll.is_window_fullscreen.return_value = 1
        self.assertEqual(handle_drag(window.id, "[true,5,5]"), 0)
        self.dll.set_window_position.assert_called_once_with(window.id, 20, 30)
