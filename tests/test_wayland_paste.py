import contextlib
import importlib.util
import io
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, call, patch
from concurrent.futures import ThreadPoolExecutor
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "Linux"))
import desktop_input
from evdev import ecodes
from evdev.uinput import UInputError


class WaylandPasteTests(unittest.TestCase):
    def setUp(self):
        self.env = patch.dict(os.environ, XDG_SESSION_TYPE="wayland")
        self.env.start()
        self.addCleanup(self.env.stop)
        self.cached = patch.object(desktop_input, "_paste_keyboard", None, create=True)
        self.cached.start()
        self.addCleanup(self.cached.stop)
        self.processes = patch("subprocess.run", return_value=Mock(returncode=1, stderr="mocked"))
        self.processes.start()
        self.addCleanup(self.processes.stop)

    def test_paste_uses_local_keys_and_reuses_the_keyboard(self):
        device = Mock()
        with patch("evdev.UInput", return_value=device) as create, \
                patch.object(desktop_input.time, "sleep"), \
                patch("subprocess.run") as subprocess:
            self.assertTrue(desktop_input.send_wayland_paste(False))
            self.assertTrue(desktop_input.send_wayland_paste(False))
        create.assert_called_once()
        self.assertTrue(create.call_args.kwargs["name"].startswith("whispertype-"))
        expected = [call(ecodes.EV_KEY, ecodes.KEY_LEFTCTRL, 1), call(ecodes.EV_KEY, ecodes.KEY_V, 1),
                    call(ecodes.EV_KEY, ecodes.KEY_V, 0), call(ecodes.EV_KEY, ecodes.KEY_LEFTCTRL, 0)]
        self.assertEqual(device.write.call_args_list, expected * 2)
        subprocess.assert_not_called()
        device.close.assert_not_called()

    def test_terminal_paste_includes_shift_and_releases_in_reverse_order(self):
        device = Mock()
        with patch("evdev.UInput", return_value=device), patch.object(desktop_input.time, "sleep"):
            self.assertTrue(desktop_input.send_wayland_paste(True))
        self.assertEqual(device.write.call_args_list,
                         [call(ecodes.EV_KEY, key, state) for key, state in [
                             (ecodes.KEY_LEFTCTRL, 1), (ecodes.KEY_LEFTSHIFT, 1), (ecodes.KEY_V, 1),
                             (ecodes.KEY_V, 0), (ecodes.KEY_LEFTSHIFT, 0), (ecodes.KEY_LEFTCTRL, 0)]])

    def test_denied_device_access_never_opens_a_remote_session(self):
        for error in (PermissionError, UInputError):
            with self.subTest(error=error), patch("evdev.UInput", side_effect=error), \
                    patch("subprocess.run") as subprocess, \
                    contextlib.redirect_stdout(io.StringIO()) as output:
                self.assertFalse(desktop_input.send_wayland_paste(False))
            self.assertIn("setup-paste", output.getvalue())
            self.assertIn("Ctrl+V", output.getvalue())
            subprocess.assert_not_called()

    def test_failed_key_delivery_releases_modifiers_and_discards_device(self):
        device = Mock()
        device.write.side_effect = [None, OSError("disconnected"), None]
        with patch("evdev.UInput", return_value=device), patch.object(desktop_input.time, "sleep"):
            self.assertFalse(desktop_input.send_wayland_paste(False))
        self.assertEqual(device.write.call_args_list[-1], call(ecodes.EV_KEY, ecodes.KEY_LEFTCTRL, 0))
        device.close.assert_called_once()
        self.assertIsNone(desktop_input._paste_keyboard)

    def test_other_sessions_do_not_use_the_wayland_device(self):
        with patch.dict(os.environ, XDG_SESSION_TYPE="x11"), patch("evdev.UInput") as create:
            self.assertFalse(desktop_input.send_wayland_paste(False))
        create.assert_not_called()

    def test_concurrent_pastes_keep_modifier_sequences_together(self):
        device = Mock()
        def delay_control_press(event, key, value):
            if key == ecodes.KEY_LEFTCTRL and value == 1:
                time.sleep(0.01)
        device.write.side_effect = delay_control_press
        with patch("evdev.UInput", return_value=device) as create, ThreadPoolExecutor(max_workers=3) as pool:
            self.assertTrue(all(pool.map(desktop_input.send_wayland_paste, [False] * 3)))
        create.assert_called_once()
        expected = [call(ecodes.EV_KEY, ecodes.KEY_LEFTCTRL, 1), call(ecodes.EV_KEY, ecodes.KEY_V, 1),
                    call(ecodes.EV_KEY, ecodes.KEY_V, 0), call(ecodes.EV_KEY, ecodes.KEY_LEFTCTRL, 0)]
        self.assertEqual(device.write.call_args_list, expected * 3)

    def test_release_failure_still_releases_other_modifiers(self):
        device = Mock()
        device.write.side_effect = [None, None, OSError("failed release"), None]
        with patch("evdev.UInput", return_value=device), patch.object(desktop_input.time, "sleep"):
            self.assertFalse(desktop_input.send_wayland_paste(False))
        self.assertEqual(device.write.call_args_list[-1], call(ecodes.EV_KEY, ecodes.KEY_LEFTCTRL, 0))
        device.close.assert_called_once()

    def test_all_engines_stop_after_a_denied_wayland_paste(self):
        for number, filename in enumerate(["Linux/voice_transcribe_gpu.py", "Linux/portable_commander_gpu.py",
                                           "parakeet-commander/portable_commander_parakeet.py"]):
            spec = importlib.util.spec_from_file_location(f"paste_engine_{number}", ROOT / filename)
            module = importlib.util.module_from_spec(spec)
            with self.subTest(filename=filename), patch.dict(os.environ, WHISPERTYPE_BACKEND="local"):
                spec.loader.exec_module(module)
                with patch.object(module, "send_wayland_paste", return_value=False), \
                        patch.object(module.subprocess, "run") as fallback, \
                        patch("evdev.UInput") as device, \
                        patch.object(module.keyboard, "Controller") as controller:
                    self.assertFalse(module.send_paste())
                fallback.assert_not_called()
                device.assert_not_called()
                controller.assert_not_called()


if __name__ == "__main__":
    unittest.main()
