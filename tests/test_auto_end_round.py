"""Auto End Round checks with simulated game screens and keyboard input."""

from pathlib import Path
from types import SimpleNamespace
import queue
import threading
import unittest
from unittest.mock import Mock, call, patch

import cv2
import numpy as np
from PIL import Image

from auto_end_round import agent


class EndRoundTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        path = Path(agent.__file__).parent / "assets" / "fin_de_tour_reference.png"
        with Image.open(path) as reference:
            cls.green = reference.convert("RGB")
        cls.dull = cls.green.convert("L").convert("RGB")

    def test_optional_skip_turns_only_for_active_game(self):
        from skip_enutrosor import guest
        app = guest.GuestApp.__new__(guest.GuestApp)
        app.events = queue.Queue()
        app.turn_enabled = threading.Event()
        app.stop = threading.Event()
        box = (0, 0, *self.green.size)

        def run(hwnd, templates, stop, log, *, on_frame, turn_enabled):
            self.assertIs(turn_enabled, app.turn_enabled)
            green = np.asarray(self.green)
            self.assertFalse(on_frame(hwnd, box, green))
            app.turn_enabled.set()
            focus.return_value = 78
            process.return_value.name.return_value = "Dofus.exe"
            self.assertFalse(on_frame(hwnd, box, green, background=True))
            switch.assert_called_once_with(hwnd)
            press.assert_not_called()
            focus.return_value = hwnd
            process.return_value.name.return_value = "other.exe"
            self.assertFalse(on_frame(hwnd, box, green))
            process.return_value.name.return_value = "Dofus.exe"
            self.assertTrue(on_frame(hwnd, box, green))
            self.assertFalse(on_frame(hwnd, box, green))
            for _ in range(2):
                self.assertFalse(on_frame(hwnd, box, np.asarray(self.dull)))
            app.turn_enabled.clear()
            self.assertFalse(on_frame(hwnd, box, green))
            app.turn_enabled.set()
            self.assertTrue(on_frame(hwnd, box, green))

        with (
            patch.object(guest.cycle, "run", side_effect=run),
            patch.object(guest.cycle, "check"),
            patch.object(agent, "_owns_button", return_value=True),
            patch.object(agent.win32gui, "GetForegroundWindow") as focus,
            patch.object(agent.win32process, "GetWindowThreadProcessId", return_value=(1, 10)),
            patch.object(agent.psutil, "Process") as process,
            patch.object(agent, "_press_f1", return_value=None) as press,
            patch.object(agent.win32gui, "SetForegroundWindow") as switch,
        ):
            app._run(77, {})
            self.assertEqual(list(app.events.queue)[-1], ("done", "Cycle finished."))
            self.assertEqual(press.call_args_list, [call(77), call(77)])

    def test_long_skip_search_polls_only_when_enabled(self):
        from skip_enutrosor import cycle
        enabled = threading.Event()
        frame = np.zeros((20, 30), dtype=np.uint8)

        def scanning(*args, checkpoint, **kwargs):
            checkpoint()
            self.assertEqual(grab.call_count, 1)
            enabled.set()
            checkpoint()
            self.assertEqual(grab.call_count, 2)
            raise InterruptedError

        with (
            patch.object(cycle, "GAME", 77),
            patch.object(cycle, "check"),
            patch.object(cycle.u, "GetForegroundWindow", return_value=77),
            patch.object(cycle.time, "monotonic", side_effect=[0, 0.3, 0.4]),
            patch.object(cycle, "screenshot", return_value=(frame, (0, 0))) as grab,
            patch.object(cycle, "scan", side_effect=scanning),
            self.assertRaises(InterruptedError),
        ):
            cycle._watch({}, Mock(), Mock(), enabled)

    def test_automatic_detection_across_resolutions(self):
        watcher = agent.TurnWatcher()
        with patch.object(agent, "_ocr_label", return_value=False):
            for width, height in [(800, 600), (1280, 720), (1366, 768), (1920, 1080),
                                  (2560, 1440), (3440, 1440), (3840, 2160)]:
                for scale in (0.45, 1.0, height / 1080):
                    with self.subTest(width=width, height=height, scale=scale):
                        box = (-width, 55, 0, height+55)
                        frame = np.zeros((height, width, 3), np.uint8)
                        button = cv2.resize(np.asarray(self.green), None, fx=scale, fy=scale)
                        h, w = button.shape[:2]
                        x, y = (width-w)//3, height-h-1
                        frame[y:y+h, x:x+w] = button
                        result = watcher.observe(42, box, frame)
                        self.assertEqual(agent.find_button(frame, preview=True), result)
                        bx, by, bw, bh = result
                        self.assertLess(abs(bx+bw//2 - (x+w//2)), 5)
                        self.assertLess(abs(by+bh//2 - (y+h//2)), 12)

    def test_reject_duplicates_and_follow_moved_button(self):
        frame = np.zeros((300, 920, 3), np.uint8)
        h, w = self.green.height, self.green.width
        frame[40:40+h, 30:30+w] = self.green
        frame[40:40+h, 600:600+w] = self.green
        box = (-920, 0, 0, 300)
        watcher = agent.TurnWatcher()
        self.assertIsNone(watcher.observe(42, box, frame))
        frame[:, :500] = 0
        self.assertGreater(watcher.observe(42, box, frame)[0], 600)
        frame[:, 500:] = 0
        frame[40:40+h, 30:30+w] = self.green
        self.assertLess(watcher.observe(42, box, frame)[0], 200)

    def test_only_focused_game_when_multiple_windows(self):
        monitor = (-1920, 0, 0, 1080)
        def enumerate_windows(collect, arg):
            for hwnd in (21, 42):
                collect(hwnd, arg)
        with (
            patch.object(agent, "is_game", side_effect=lambda hwnd: hwnd in (21, 42)),
            patch.object(agent.win32gui, "IsWindowVisible", return_value=True),
            patch.object(agent.win32gui, "IsIconic", return_value=False),
            patch.object(agent.win32gui, "GetWindowRect", return_value=monitor),
            patch.object(agent.win32gui, "EnumWindows", side_effect=enumerate_windows),
            patch.object(agent.win32gui, "GetForegroundWindow", side_effect=[42, 21, 77]),
        ):
            self.assertEqual(agent._game_window(monitor), (42, monitor))
            self.assertEqual(agent._game_window(monitor), (21, monitor))
            self.assertIsNone(agent._game_window(monitor))

    def test_native_scan_recovers_after_preview_miss(self):
        frame = np.zeros((900, 1600, 3), np.uint8)
        box = (0, 0, 1600, 900)
        watcher = agent.TurnWatcher()
        with (patch.object(agent.time, "monotonic", side_effect=[1, 1.1, 1.6]),
              patch.object(agent, "_candidate_regions", return_value=[])):
            self.assertIsNone(watcher.observe(42, box, frame))
            frame[0:self.green.height, 0:self.green.width] = self.green
            self.assertIsNone(watcher.observe(42, box, frame))
            self.assertIsNotNone(watcher.observe(42, box, frame))

    def test_small_buttons_without_ocr(self):
        with patch.object(agent, "_ocr_label", return_value=False):
            for scale in (0.40, 0.45, 0.50, 0.60):
                rgb = cv2.resize(np.asarray(self.green), None, fx=scale, fy=scale)
                self.assertIsNotNone(agent.find_button(rgb))
                self.assertIsNone(agent.find_button(np.zeros_like(rgb)))

    def test_scaled_and_moved_button(self):
        for scale in (0.65, 1, 1.11, 1.55):
            with self.subTest(scale=scale):
                frame = np.zeros((240, 680, 3), np.uint8)
                button = cv2.resize(np.asarray(self.green), None, fx=scale, fy=scale)
                h, w = button.shape[:2]
                frame[20:20+h, 37:37+w] = button
                self.assertIsNotNone(agent.find_button(frame))
                frame[20:20+h, 360:360+w] = button
                self.assertIsNone(agent.find_button(frame))
        self.assertIsNone(agent.find_button(np.asarray(self.dull)))
        blank = np.full((44, 167, 3), (150, 185, 10), np.uint8)
        self.assertIsNone(agent.find_button(blank))

    def test_one_key_per_green_turn_in_both_modes(self):
        for local, initially_focused in ((True, True), (False, True), (True, False), (False, False)):
            with self.subTest(local=local, initially_focused=initially_focused):
                app = agent.AgentApp.__new__(agent.AgentApp)
                app.local_mode = local
                app.closed = Mock()
                app.closed.is_set.side_effect = lambda: app.closed.wait.call_count >= 5
                app.lock = threading.RLock()
                app.local_running = local
                app.local_stop = False
                app.queue = queue.Queue()
                app.config = {"device_id": "test"}
                app.network_config = {"name": "test"}
                app._post = Mock(return_value={"running": True})
                app.press_count = 0
                app.turns = SimpleNamespace(monitor_index=0)
                app._monitor_bounds = lambda: [(0, 0, 1920, 1080)]
                frames = [self.green, self.green, self.dull, self.dull, self.green]
                with (
                    patch.object(agent, "_game_window", return_value=(42, (0, 0, 192, 87))),
                    patch.object(agent, "_owns_button", return_value=True),
                    patch.object(agent, "_turn_frame", side_effect=[(np.asarray(f), False) for f in frames]) as grab,
                    patch.object(agent.win32gui, "GetForegroundWindow") as focus,
                    patch.object(agent.win32process, "GetWindowThreadProcessId", return_value=(1, -1)),
                    patch.object(agent.win32api, "GetAsyncKeyState", return_value=0),
                    patch.object(agent.win32gui, "SetForegroundWindow") as switch,
                    patch.object(agent, "_send_key") as send,
                    patch.object(agent.time, "sleep") as sleep,
                ):
                    focus.side_effect = lambda: 42 if initially_focused or grab.call_count > 1 else 99
                    sent_at = []
                    send.side_effect = lambda scan, release: sent_at.append((grab.call_count, release))
                    app._network_loop()
                    first = 1 if initially_focused else 2
                    self.assertEqual(sent_at, [(first, False), (first, True), (5, False), (5, True)])
                    self.assertEqual(app.press_count, 2)
                    self.assertEqual(switch.call_count, int(not initially_focused))
                    self.assertEqual(sleep.call_args_list, [call(0.08), call(0.08)])

    def test_alt_tab_requires_fresh_foreground_frame(self):
        watcher = agent.TurnWatcher()
        focus = [99]
        box = (0, 0, *self.green.size)
        with (
            patch.object(agent.win32gui, "GetForegroundWindow", side_effect=lambda: focus[0]),
            patch.object(agent.win32gui, "SetForegroundWindow",
                         side_effect=lambda hwnd: focus.__setitem__(0, hwnd)) as switch,
            patch.object(agent, "_owns_button", return_value=True),
            patch.object(agent, "_press_f1", return_value=None) as press,
        ):
            def feed(frame, bg):
                return watcher.process(42, box, np.asarray(frame), threading.Lock(),
                                       lambda: True, background=bg)
            feed(self.dull, True)
            switch.assert_not_called()
            self.assertTrue(feed(self.green, True)[3])
            switch.assert_called_once_with(42)
            feed(self.dull, False)
            press.assert_not_called()
            feed(self.green, False)
            press.assert_called_once_with(42)

    def test_skip_background_capture_uses_armed_game(self):
        from skip_enutrosor import cycle
        def rect(hwnd, pointer):
            r = pointer._obj
            r.left, r.top, r.right, r.bottom = -192, 10, 0, 97
            return True

        with (
            patch.object(cycle, "GAME", 77),
            patch.object(cycle, "check"),
            patch.object(cycle.u, "GetWindowRect", side_effect=rect),
            patch.object(cycle.u, "GetForegroundWindow", return_value=88),
            patch.object(cycle, "capture_background", return_value=np.asarray(self.green)) as grab,
        ):
            callback = Mock(return_value=True)
            with self.assertRaises(cycle.SceneChanged):
                cycle.screenshot(callback)
            grab.assert_called_once_with(77, 192, 87)
            self.assertEqual(callback.call_args.args[:2], (77, (-192, 10, 0, 97)))
            self.assertTrue(callback.call_args.kwargs["background"])

    def test_denied_focus_does_not_send_f1(self):
        watcher = agent.TurnWatcher()
        with (
            patch.object(agent.win32gui, "GetForegroundWindow", return_value=99),
            patch.object(agent.win32gui, "SetForegroundWindow", side_effect=agent.win32gui.error) as switch,
            patch.object(agent, "_press_f1") as press,
        ):
            for _ in range(2):
                watcher.process(42, (0, 0, *self.green.size), np.asarray(self.green),
                                threading.Lock(), lambda: True, background=True)
            switch.assert_called_once_with(42)
            press.assert_not_called()

    def test_background_crop_matches_selected_screen(self):
        with (
            patch.object(agent.win32gui, "GetForegroundWindow", return_value=55),
            patch.object(agent.win32gui, "GetWindowRect", return_value=(-100, 15, 92, 102)),
            patch.object(agent, "capture_background", return_value=np.asarray(self.green)) as grab,
        ):
            frame, background = agent._turn_frame(42, (0, 15, 92, 102))
            self.assertTrue(background)
            grab.assert_called_once_with(42, 192, 87)
            self.assertTrue(np.array_equal(frame, np.asarray(self.green)[:, 100:]))

    def test_focus_lost_or_modifier_held_before_keydown(self):
        with (
            patch.object(agent.win32gui, "GetForegroundWindow", side_effect=[42, 99, 42]),
            patch.object(agent.win32api, "GetAsyncKeyState", return_value=0) as key,
            patch.object(agent, "_send_key") as send,
        ):
            self.assertIn("Focus Dofus", agent._press_f1(42))
            key.return_value = 0x8000
            self.assertIn("Release", agent._press_f1(42))
            send.assert_not_called()

    def test_release_even_if_interrupted(self):
        with (
            patch.object(agent.win32gui, "GetForegroundWindow", return_value=42),
            patch.object(agent.win32api, "GetAsyncKeyState", return_value=0),
            patch.object(agent.time, "sleep", side_effect=InterruptedError),
            patch.object(agent, "_send_key") as send,
        ):
            with self.assertRaises(InterruptedError):
                agent._press_f1(42)
            self.assertEqual(send.call_args_list, [call(0x3B, release=False), call(0x3B, release=True)])

    def test_scan_code_and_release_flags_for_windows(self):
        inputs = []

        def collect(count, pointer, size):
            event = agent.ctypes.cast(pointer, agent.ctypes.POINTER(agent._Input)).contents
            key = event.data.key
            inputs.append((count, size, event.type, key.vk, key.scan, key.flags))
            return 1

        with patch.object(agent.ctypes.windll.user32, "SendInput", side_effect=collect):
            agent._send_key(0x3B, release=False)
            agent._send_key(0x3B, release=True)
        size = 40 if agent.ctypes.sizeof(agent.ctypes.c_void_p) == 8 else 28
        self.assertEqual(inputs, [(1, size, 1, 0, 0x3B, 8), (1, size, 1, 0, 0x3B, 10)])

    def test_windows_rejects_keyboard_input(self):
        with patch.object(agent.ctypes.windll.user32, "SendInput", return_value=0):
            with self.assertRaisesRegex(OSError, "blocked F1"):
                agent._send_key(0x3B, release=False)

    def test_retry_only_once_on_fresh_green_without_mouse(self):
        watcher = agent.TurnWatcher()
        with (
            patch.object(agent, "_owns_button", return_value=True),
            patch.object(agent.win32gui, "GetForegroundWindow", return_value=42),
            patch.object(agent, "_press_f1", return_value=None) as press,
            patch.object(agent.win32api, "SetCursorPos") as move,
            patch.object(agent.win32api, "mouse_event") as mouse,
            patch.object(agent.time, "monotonic") as clock,
        ):
            def feed(moment, frame):
                clock.return_value = moment
                return watcher.process(42, (0, 0, *frame.size), np.asarray(frame),
                                       threading.Lock(), lambda: True)[2]

            self.assertTrue(feed(0, self.green))
            self.assertFalse(feed(0.3, self.green))
            self.assertTrue(feed(0.36, self.green))
            self.assertFalse(feed(5, self.green))
            self.assertFalse(feed(6, self.dull))
            self.assertFalse(feed(7, self.dull))
            self.assertTrue(feed(8, self.green))
            self.assertFalse(feed(8.4, self.dull))
            self.assertEqual(press.call_count, 3)
            move.assert_not_called()
            mouse.assert_not_called()
