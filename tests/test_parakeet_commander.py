import importlib.util
import os
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import Mock, patch
import wave

import numpy as np

ROOT = Path(__file__).resolve().parents[1]


def load_parakeet():
    spec = importlib.util.spec_from_file_location(
        "portable_commander_parakeet", ROOT / "parakeet-commander" / "portable_commander_parakeet.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


class ParakeetMemoryFallbackTests(unittest.TestCase):
    def setUp(self):
        self.module = load_parakeet()

    def test_memory_error_retries_bounded_gpu_without_silent_cpu(self):
        calls = [
            Mock(returncode=-11, stdout="", stderr="cudaMalloc failed: out of memory"),
            Mock(returncode=-11, stdout="", stderr="ggml_gallocr_alloc_graph failed"),
        ]
        with patch.object(self.module, "_run_parakeet", side_effect=calls) as run:
            result = self.module.transcribe_parakeet("clip.wav")
        self.assertIs(result, calls[-1])
        self.assertEqual(run.call_count, 2)
        self.assertEqual(run.call_args_list[0].args[1], {})
        self.assertEqual(run.call_args_list[1].args[1], {"PARAKEET_ATT_CONTEXT": "128"})

    def test_cpu_fallback_uses_bounded_attention_only_after_approval(self):
        success = Mock(returncode=0, stdout="recovered text", stderr="")
        with patch.object(self.module, "_run_parakeet", return_value=success) as run:
            result = self.module.transcribe_parakeet_cpu("clip.wav")
        self.assertIs(result, success)
        run.assert_called_once_with(
            "clip.wav", {"PARAKEET_DEVICE": "cpu", "PARAKEET_ATT_CONTEXT": "128"}, ["--threads", "4"])

    def test_memory_failure_uses_approved_cpu_fallback(self):
        failure = Mock(returncode=-11, stdout="", stderr="cudaMalloc failed: out of memory")
        success = Mock(returncode=0, stdout="recovered text", stderr="")
        with tempfile.TemporaryDirectory() as state:
            clip = os.path.join(state, "clip.wav")
            Path(clip).write_bytes(b"wav")
            with patch.object(self.module, "transcribe_parakeet", return_value=failure), \
                    patch.object(self.module, "choose_gpu_fallback", return_value="cpu"), \
                    patch.object(self.module, "transcribe_parakeet_cpu", return_value=success) as cpu, \
                    patch.object(self.module.pyperclip, "copy") as copy, \
                    patch.object(self.module.keyboard, "Controller"), \
                    patch.object(self.module, "send_paste"):
                self.module.Recorder()._process(clip)
        cpu.assert_called_once_with(clip)
        copy.assert_called_once_with("recovered text")

    def test_gpu_fallback_prompt_offers_cloud_only_in_auto_mode(self):
        answer = Mock(returncode=0, stdout="cloud\n", stderr="")
        env = {key: value for key, value in os.environ.items() if key not in {"WHISPERTYPE_GPU_FALLBACK"}}
        env["WHISPERTYPE_AUTO"] = "1"
        with patch.dict(os.environ, env, clear=True), \
                patch.object(self.module.subprocess, "run", return_value=answer) as run:
            self.assertEqual(self.module.choose_gpu_fallback(), "cloud")
        self.assertIn("cloud", run.call_args.args[0])

        env["WHISPERTYPE_AUTO"] = "0"
        with patch.dict(os.environ, env, clear=True), \
                patch.object(self.module.subprocess, "run", return_value=Mock(returncode=1, stdout="", stderr="")) as run:
            self.assertEqual(self.module.choose_gpu_fallback(), "none")
        self.assertNotIn("Codex/OpenRouter cloud fallback", run.call_args.args[0])

    def test_gpu_fallback_configuration_avoids_prompt(self):
        with patch.dict(os.environ, WHISPERTYPE_GPU_FALLBACK="cpu"), \
                patch.object(self.module.subprocess, "run") as run:
            self.assertEqual(self.module.choose_gpu_fallback(), "cpu")
        run.assert_not_called()

    def test_memory_failure_uses_approved_whisper_fallback(self):
        failure = Mock(returncode=-11, stdout="", stderr="cudaMalloc failed: out of memory")
        with tempfile.TemporaryDirectory() as state:
            clip = os.path.join(state, "clip.wav")
            Path(clip).write_bytes(b"wav")
            with patch.object(self.module, "transcribe_parakeet", return_value=failure), \
                    patch.object(self.module, "choose_gpu_fallback", return_value="whisper"), \
                    patch.object(self.module, "transcribe_whisper_fallback", return_value=("whisper text", "Whisper Medium GPU fallback")) as whisper, \
                    patch.object(self.module.pyperclip, "copy") as copy, \
                    patch.object(self.module.keyboard, "Controller"), \
                    patch.object(self.module, "send_paste"):
                self.module.Recorder()._process(clip)
        whisper.assert_called_once_with(clip)
        copy.assert_called_once_with("whisper text")

    def test_memory_failure_uses_approved_cloud_fallback(self):
        failure = Mock(returncode=-11, stdout="", stderr="cudaMalloc failed: out of memory")
        with tempfile.TemporaryDirectory() as state:
            clip = os.path.join(state, "clip.wav")
            Path(clip).write_bytes(b"wav")
            with patch.object(self.module, "transcribe_parakeet", return_value=failure), \
                    patch.object(self.module, "choose_gpu_fallback", return_value="cloud"), \
                    patch.object(self.module, "transcribe_cloud_fallback", return_value=("cloud text", "Codex")) as cloud, \
                    patch.object(self.module.pyperclip, "copy") as copy, \
                    patch.object(self.module.keyboard, "Controller"), \
                    patch.object(self.module, "send_paste"):
                self.module.Recorder()._process(clip)
        cloud.assert_called_once_with(clip)
        copy.assert_called_once_with("cloud text")

    def test_non_memory_error_does_not_retry(self):
        failure = Mock(returncode=2, stdout="", stderr="bad usage")
        with patch.object(self.module, "_run_parakeet", return_value=failure) as run:
            result = self.module.transcribe_parakeet("clip.wav")
        self.assertIs(result, failure)
        run.assert_called_once_with("clip.wav", {}, [])

    def test_long_clip_starts_with_bounded_gpu_attention(self):
        success = Mock(returncode=0, stdout="long transcript", stderr="")
        with patch.object(self.module, "_wav_seconds", return_value=301), \
                patch.object(self.module, "_run_parakeet", return_value=success) as run:
            result = self.module.transcribe_parakeet("clip.wav")
        self.assertIs(result, success)
        run.assert_called_once_with("clip.wav", {"PARAKEET_ATT_CONTEXT": "128"}, [])

    def test_failed_transcription_keeps_private_wav(self):
        failure = Mock(returncode=-11, stdout="", stderr="cudaMalloc failed: out of memory")
        with tempfile.TemporaryDirectory() as state:
            clip = os.path.join(state, "clip.wav")
            Path(clip).write_bytes(b"wav")
            with patch.object(self.module, "transcribe_parakeet", return_value=failure), \
                    patch.object(self.module, "choose_gpu_fallback", return_value="none"), \
                    patch.object(self.module.os, "remove") as remove, \
                    patch.object(self.module.pyperclip, "copy") as copy:
                self.module.Recorder()._process(clip)
        remove.assert_not_called()
        copy.assert_not_called()

    def test_successful_transcription_still_keeps_private_wav(self):
        success = Mock(returncode=0, stdout="hello world\n", stderr="")
        with tempfile.TemporaryDirectory() as state:
            clip = os.path.join(state, "clip.wav")
            Path(clip).write_bytes(b"wav")
            with patch.object(self.module, "transcribe_parakeet", return_value=success), \
                    patch.object(self.module.os, "remove") as remove, \
                    patch.object(self.module.pyperclip, "copy") as copy, \
                    patch.object(self.module.keyboard, "Controller"), \
                    patch.object(self.module, "send_paste"):
                self.module.Recorder()._process(clip)
        remove.assert_not_called()
        copy.assert_called_once_with("hello world")

    def test_recorder_streams_audio_before_transcription(self):
        class FakeStream:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self, size):
                time.sleep(0.005)
                return np.zeros((size, 1), dtype=np.int16), False

        transcribed = threading.Event()
        result = Mock(returncode=0, stdout="hello world\n", stderr="")
        transcribe = Mock(side_effect=lambda path: (transcribed.set(), result)[1])
        with tempfile.TemporaryDirectory() as state, \
                patch.dict(os.environ, WHISPERTYPE_RECORDINGS_DIR=state, WHISPERTYPE_PAUSE_GUARD="0"), \
                patch.object(self.module.sd, "InputStream", return_value=FakeStream()), \
                patch.object(self.module, "transcribe_parakeet", transcribe), \
                patch.object(self.module.keyboard, "Controller"), \
                patch.object(self.module, "send_paste"), \
                patch.object(self.module.pyperclip, "copy"):
            recorder = self.module.Recorder()
            recorder.start()
            time.sleep(0.025)
            recorder.stop_and_process()
            self.assertTrue(transcribed.wait(2), "transcription did not run")
            wav_path = transcribe.call_args.args[0]
            self.assertTrue(os.path.exists(wav_path), "successful recording was deleted")
            with wave.open(wav_path, "rb") as wav:
                self.assertGreater(wav.getnframes(), 0)
                self.assertEqual(wav.getframerate(), 16000)


if __name__ == "__main__":
    unittest.main()
