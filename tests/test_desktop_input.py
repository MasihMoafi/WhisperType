import importlib.util
import os
from pathlib import Path
import json
import sys
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
import wave

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "Linux"))

import desktop_input
from evdev import ecodes
from pynput import keyboard


class DesktopInputTests(unittest.TestCase):
    def test_streaming_wav_is_valid_before_clean_close(self):
        with tempfile.TemporaryDirectory() as state:
            path = os.path.join(state, "clip.wav")
            writer = desktop_input.StreamingWavWriter(path, 16000)
            chunk = np.arange(1600, dtype=np.int16).reshape(-1, 1)
            writer.write(chunk)
            with wave.open(path, "rb") as wav:
                self.assertEqual((wav.getnchannels(), wav.getframerate(), wav.getnframes()), (1, 16000, 1600))
                self.assertEqual(len(wav.readframes(1600)), 3200)
            writer.close()

    def test_new_recording_path_uses_private_persistent_recordings_dir(self):
        with tempfile.TemporaryDirectory() as state:
            recordings = os.path.join(state, "private-recordings")
            with patch.dict(os.environ, WHISPERTYPE_RECORDINGS_DIR=recordings):
                path = desktop_input.new_recording_path()
            self.assertEqual(os.path.dirname(path), recordings)
            self.assertEqual(os.stat(recordings).st_mode & 0o777, 0o700)
            self.assertEqual(os.stat(path).st_mode & 0o777, 0o600)

    def test_audio_input_device_defaults_to_pipewire_dynamic_choice(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertIsNone(desktop_input.audio_input_device())
        with patch.dict(os.environ, WHISPERTYPE_AUDIO_DEVICE="WhisperTypeTestMic"):
            self.assertEqual(desktop_input.audio_input_device(), "WhisperTypeTestMic")

    def test_pause_guard_is_scoped_and_restored_by_watchdog(self):
        class FakeStream:
            def __init__(self):
                self.closed = False

            def __enter__(self):
                return self

            def __exit__(self, *args):
                self.closed = True
                return False

        with tempfile.TemporaryDirectory() as state:
            log = os.path.join(state, "wpctl.log")
            wpctl = os.path.join(state, "wpctl")
            Path(wpctl).write_text(
                "#!/bin/sh\n"
                f"printf '%s\\n' \"$*\" >> '{log}'\n"
                "if [ \"$#\" -eq 2 ]; then echo 'Value: true'; fi\n"
            )
            os.chmod(wpctl, 0o755)
            import sounddevice as sd
            with patch.dict(os.environ, WHISPERTYPE_PAUSE_GUARD_SECONDS="0.05"), \
                    patch.object(desktop_input.shutil, "which", return_value=wpctl), \
                    patch.object(sd, "InputStream", side_effect=[FakeStream(), FakeStream(), FakeStream()]):
                first = desktop_input.open_audio_input(16000, 1, "int16")
                second = desktop_input.open_audio_input(16000, 1, "int16")
                with first, second:
                    pass
                third = desktop_input.open_audio_input(16000, 1, "int16")
                with third:
                    pass
                first_close = time.monotonic()
                deadline = first_close + 2
                lines = []
                while time.monotonic() < deadline:
                    if os.path.exists(log):
                        lines = Path(log).read_text().splitlines()
                        if any(line.endswith(" true") for line in lines):
                            break
                    time.sleep(0.02)
            self.assertEqual(lines[:3], [
                "settings linking.pause-playback",
                "settings linking.pause-playback false",
                "settings linking.pause-playback true",
            ])
            self.assertGreaterEqual(time.monotonic() - first_close, 0.04)

    def test_pause_guard_can_be_disabled(self):
        class FakeStream:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        import sounddevice as sd
        with patch.dict(os.environ, WHISPERTYPE_PAUSE_GUARD="0"), \
                patch.object(desktop_input.shutil, "which") as which, \
                patch.object(sd, "InputStream", return_value=FakeStream()):
            with desktop_input.open_audio_input(16000, 1, "int16"):
                pass
        which.assert_not_called()

    def test_wayland_uses_key_down_events_and_ignores_repeats_and_mouse(self):
        events = [
            (ecodes.EV_KEY, ecodes.KEY_RIGHTCTRL, 1),
            (ecodes.EV_KEY, ecodes.KEY_RIGHTCTRL, 2),
            (ecodes.EV_KEY, ecodes.KEY_RIGHTCTRL, 0),
            (ecodes.EV_KEY, ecodes.BTN_LEFT, 1),
            (ecodes.EV_REL, ecodes.KEY_F8, 1),
            (ecodes.EV_KEY, ecodes.KEY_LEFTCTRL, 1),
            (ecodes.EV_KEY, ecodes.KEY_F8, 1),
            (ecodes.EV_KEY, ecodes.KEY_F9, 1),
        ]
        device = Mock(path="keyboard", name="device")
        device.name = "Test keyboard"
        device.read.return_value = [SimpleNamespace(type=t, code=c, value=v) for t, c, v in events]
        callback = Mock()
        with patch.dict(os.environ, XDG_SESSION_TYPE="wayland"), \
                patch.object(desktop_input, "_keyboard_devices", return_value={device.path: device}), \
                patch.object(desktop_input.select, "select", side_effect=[([device], [], []), KeyboardInterrupt]), \
                patch.object(keyboard, "Listener") as x11_listener:
            with self.assertRaises(KeyboardInterrupt):
                desktop_input.listen_for_hotkeys(callback)
        self.assertEqual([c.args[0] for c in callback.call_args_list],
                         [keyboard.Key.ctrl_r, keyboard.Key.f8, keyboard.Key.f9])
        x11_listener.assert_not_called()
        device.close.assert_called_once()

    def test_mouse_and_own_virtual_keyboard_are_excluded(self):
        keys = [ecodes.KEY_A, ecodes.KEY_Z, ecodes.KEY_SPACE, ecodes.KEY_ENTER, ecodes.KEY_RIGHTCTRL]
        physical = Mock(path="physical")
        physical.name = "Keychron"
        physical.capabilities.return_value = {ecodes.EV_KEY: keys}
        mouse = Mock(path="mouse")
        mouse.name = "Mouse"
        mouse.capabilities.return_value = {ecodes.EV_KEY: [ecodes.BTN_LEFT, ecodes.BTN_RIGHT]}
        virtual = Mock(path="virtual")
        virtual.name = "whispertype-virtual-keyboard"
        virtual.capabilities.return_value = {ecodes.EV_KEY: keys}
        with patch("evdev.list_devices", return_value=["physical", "mouse", "virtual"]), \
                patch("evdev.InputDevice", side_effect=[physical, mouse, virtual]):
            self.assertEqual(desktop_input._keyboard_devices(), {"physical": physical})
        physical.close.assert_not_called()
        mouse.close.assert_called_once()
        virtual.close.assert_called_once()

    def test_wayland_permission_failure_is_visible(self):
        with patch.dict(os.environ, XDG_SESSION_TYPE="wayland"), \
                patch.object(desktop_input, "_keyboard_devices", return_value={}):
            with self.assertRaisesRegex(RuntimeError, "No readable keyboard"):
                desktop_input.listen_for_hotkeys(Mock())

    def test_x11_keeps_existing_listener(self):
        callback = Mock()
        with patch.dict(os.environ, XDG_SESSION_TYPE="x11"), \
                patch.object(keyboard, "Listener") as listener:
            desktop_input.listen_for_hotkeys(callback)
        listener.assert_called_once_with(on_press=callback)
        listener.return_value.__enter__.return_value.join.assert_called_once()

    def test_all_linux_engines_route_hotkeys_and_native_paste(self):
        paths = ["Linux/voice_transcribe_gpu.py", "Linux/portable_commander_gpu.py",
                 "parakeet-commander/portable_commander_parakeet.py"]
        for index, path in enumerate(paths):
            with self.subTest(path=path):
                spec = importlib.util.spec_from_file_location(f"engine_{index}", ROOT / path)
                module = importlib.util.module_from_spec(spec)
                with patch.dict(os.environ, WHISPERTYPE_BACKEND="local"):
                    spec.loader.exec_module(module)
                with patch.object(module, "listen_for_hotkeys") as listener, \
                        patch.object(module.subprocess, "run", return_value=SimpleNamespace(returncode=0)), \
                        patch.object(module.os.path, "exists", return_value=True):
                    module.main()
                listener.assert_called_once_with(module.on_press)
                with patch.object(module, "send_wayland_paste", return_value=True) as paste, \
                        patch.dict(os.environ, VC_PASTE_MODE="ctrl_shift_v", XDG_SESSION_TYPE="wayland"), \
                        patch.object(module.subprocess, "run") as fallback:
                    module.send_paste()
                paste.assert_called_once_with(True)
                fallback.assert_not_called()


def load_module(path, **env):
    spec = importlib.util.spec_from_file_location(Path(path).stem, ROOT / path)
    module = importlib.util.module_from_spec(spec)
    clean = {k: v for k, v in os.environ.items() if not k.startswith("WHISPERTYPE_")}
    with patch.dict(os.environ, {**clean, **env}, clear=True):
        spec.loader.exec_module(module)
    return module


def load_whisper(**env):
    return load_module("Linux/voice_transcribe_gpu.py", **env)


class BackendTests(unittest.TestCase):
    def test_default_backend_is_openrouter(self):
        self.assertEqual(load_whisper().BACKEND, "openrouter")

    def test_backend_is_selectable(self):
        self.assertEqual(load_whisper(WHISPERTYPE_BACKEND="local").BACKEND, "local")

    def test_cloud_uses_company_key_only(self):
        cloud = load_module("Linux/cloud_transcribe.py", WHISPERTYPE_CLOUD_MODEL="nvidia/parakeet-tdt-0.6b-v3")
        response = Mock(json=Mock(return_value={"text": " hi "}))
        with patch.dict(os.environ, OPENROUTER_API_KEY="other", OPENROUTER_API_KEY_COMPANY="company"), \
                patch.object(cloud.SESSION, "post", return_value=response) as post, \
                patch.object(cloud, "encode_audio", return_value=(b"flac", "flac")):
            self.assertEqual(cloud.transcribe("x.wav"), "hi")
        self.assertEqual(post.call_args.kwargs["headers"]["Authorization"], "Bearer company")
        self.assertEqual(post.call_args.kwargs["json"]["input_audio"]["format"], "flac")

    def test_openrouter_falls_back_to_rag_key_but_never_personal_key(self):
        cloud = load_module("Linux/cloud_transcribe.py", WHISPERTYPE_CLOUD_MODEL="nvidia/parakeet-tdt-0.6b-v3")
        with tempfile.TemporaryDirectory() as home:
            rag_config = Path(home) / ".config" / "rag"
            rag_config.mkdir(parents=True)
            (rag_config / "config.json").write_text(json.dumps({"embed_api_key": "rag-approved"}), encoding="utf-8")
            with patch.dict(os.environ, OPENROUTER_API_KEY="personal", OPENROUTER_API_KEY_COMPANY=""), \
                    patch.object(Path, "home", return_value=Path(home)):
                self.assertEqual(cloud.headers()["Authorization"], "Bearer rag-approved")

        with tempfile.TemporaryDirectory() as home:
            with patch.dict(os.environ, OPENROUTER_API_KEY="personal", OPENROUTER_API_KEY_COMPANY=""), \
                    patch.object(Path, "home", return_value=Path(home)):
                with self.assertRaisesRegex(RuntimeError, "rag's embed_api_key"):
                    cloud.headers()

    def test_audio_falls_back_to_original_without_ffmpeg(self):
        cloud = load_module("Linux/cloud_transcribe.py")
        with patch.object(cloud.subprocess, "run", side_effect=FileNotFoundError), \
                patch("builtins.open", unittest.mock.mock_open(read_data=b"wav")):
            self.assertEqual(cloud.encode_audio("x.wav"), (b"wav", "wav"))

    def test_audio_conversion_never_overwrites_a_sibling_flac(self):
        cloud = load_module("Linux/cloud_transcribe.py")
        with tempfile.TemporaryDirectory() as state:
            source = os.path.join(state, "clip.wav")
            sibling = source + ".flac"
            Path(source).write_bytes(b"wav")
            Path(sibling).write_bytes(b"keep me")
            output_paths = []

            def failed_conversion(command, **kwargs):
                output_paths.append(command[-1])
                raise cloud.subprocess.CalledProcessError(1, command)

            with patch.object(cloud.subprocess, "run", side_effect=failed_conversion):
                self.assertEqual(cloud.encode_audio(source), (b"wav", "wav"))
            self.assertEqual(Path(sibling).read_bytes(), b"keep me")
            self.assertNotEqual(output_paths, [sibling])
            self.assertFalse(os.path.exists(output_paths[0]))

    def test_recording_start_warms_cloud_connection(self):
        module = load_whisper()
        with patch.object(module.cloud, "warm") as warm, patch.object(module.Recorder, "_record"):
            module.Recorder().start()
            time.sleep(0.05)
        warm.assert_called_once()

    def test_engine_reports_its_model_for_status(self):
        module = load_whisper()
        with tempfile.TemporaryDirectory() as state, \
                patch.dict(os.environ, WHISPERTYPE_STATE_DIR=state, OPENROUTER_API_KEY_COMPANY="k"), \
                patch.object(module.cloud, "MODEL", "nvidia/parakeet-tdt-0.6b-v3"), \
                patch.object(module, "listen_for_hotkeys"):
            module.main()
            with open(os.path.join(state, "engine.json")) as f:
                self.assertEqual(json.load(f), {"backend": "openrouter", "model": "nvidia/parakeet-tdt-0.6b-v3"})

    def test_codex_starts_without_gpu_and_reports_selected_provider(self):
        module = load_whisper(WHISPERTYPE_BACKEND="codex")
        with tempfile.TemporaryDirectory() as state, \
                patch.dict(os.environ, WHISPERTYPE_STATE_DIR=state), \
                patch.object(module.cloud, "headers", return_value={}), \
                patch.object(module, "verify_gpu") as gpu, \
                patch.object(module, "listen_for_hotkeys") as listener:
            module.main()
            self.assertEqual(json.loads(Path(state, "engine.json").read_text()),
                             {"backend": "codex", "model": "gpt-transcribe"})
        gpu.assert_not_called()
        listener.assert_called_once_with(module.on_press)

    def test_codex_without_sign_in_refuses_to_start(self):
        module = load_whisper(WHISPERTYPE_BACKEND="codex")
        with patch.object(module.cloud, "headers", side_effect=RuntimeError("Run codex login.")), \
                patch.object(module, "listen_for_hotkeys") as listener:
            with self.assertRaises(SystemExit) as error:
                module.main()
        self.assertEqual(error.exception.code, 1)
        listener.assert_not_called()

    def test_codex_recording_routes_to_sign_in_provider_and_only_pastes_success(self):
        module = load_whisper(WHISPERTYPE_BACKEND="codex")
        for failed in (False, True):
            with tempfile.TemporaryDirectory() as state:
                clip = os.path.join(state, "clip.wav")
                Path(clip).write_bytes(b"wav")
                with self.subTest(failed=failed), \
                        patch.object(module.os, "remove") as remove, \
                        patch.object(module.cloud, "transcribe", **({"side_effect": RuntimeError("unavailable")} if failed else {"return_value": "English dictation."})) as transcribe, \
                        patch.object(module, "transcribe_local") as local, \
                        patch.object(module.pyperclip, "copy") as copy, \
                        patch.object(module.keyboard, "Controller"), patch.object(module, "send_paste") as paste:
                    recorder = module.Recorder()
                    recorder._transcribe(clip)
                    transcribe.assert_called_once_with(clip)
                    local.assert_not_called()
                    remove.assert_not_called()
                    if failed:
                        copy.assert_not_called()
                        paste.assert_not_called()
                    else:
                        copy.assert_called_once_with("English dictation.")
                        paste.assert_called_once()

    def test_recorder_streams_audio_to_persistent_wav_before_transcription(self):
        module = load_whisper(WHISPERTYPE_BACKEND="codex")

        class FakeStream:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self, size):
                time.sleep(0.005)
                return np.zeros((size, 1), dtype=np.int16), False

        transcribed = threading.Event()
        transcribe = Mock(side_effect=lambda path: (transcribed.set(), "ok")[1])
        with tempfile.TemporaryDirectory() as state, \
                patch.dict(os.environ, WHISPERTYPE_RECORDINGS_DIR=state, WHISPERTYPE_PAUSE_GUARD="0"), \
                patch.object(module.sd, "InputStream", return_value=FakeStream()), \
                patch.object(module.cloud, "warm"), \
                patch.object(module.cloud, "transcribe", transcribe), \
                patch.object(module.pyperclip, "copy"), \
                patch.object(module.keyboard, "Controller"), \
                patch.object(module, "send_paste"):
            recorder = module.Recorder()
            recorder.start()
            time.sleep(0.025)
            recorder.stop()
            self.assertTrue(transcribed.wait(2), "transcription did not run")
            wav_path = transcribe.call_args.args[0]
            self.assertTrue(os.path.exists(wav_path), "successful recording was deleted")
            with wave.open(wav_path, "rb") as wav:
                self.assertGreater(wav.getnframes(), 0)
                self.assertEqual(wav.getframerate(), 16000)

if __name__ == "__main__":
    unittest.main()
