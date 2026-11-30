import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class ModelSelectionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="whispertype-model-test-")
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        engine = root / "engine"
        engine.write_text('#!/usr/bin/env python3\nimport json, os\nprint(json.dumps({"backend": os.environ.get("WHISPERTYPE_BACKEND"), "model": os.environ.get("WHISPERTYPE_CLOUD_MODEL"), "language": os.environ.get("WHISPERTYPE_LANGUAGE")}))\n')
        engine.chmod(0o700)
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("WHISPERTYPE_")}
        self.env.update(XDG_RUNTIME_DIR=str(root / "run"), WHISPERTYPE_ENGINE=str(engine), WHISPERTYPE_AUTO_BACKENDS="codex")

    def run_cli(self, *args, input=None):
        return subprocess.run([str(ROOT / "whispertype"), *args], input=input,
                              capture_output=True, text=True, env=self.env, timeout=5)

    def test_picker_has_cloud_and_local_profiles(self):
        result = self.run_cli("models", input="9\n")
        self.assertEqual(result.returncode, 0, result.stderr)
        output = result.stdout + result.stderr
        self.assertIn("Auto · fastest available backend", output)
        self.assertIn("Codex", output)
        self.assertIn("Codex Farsi", output)
        self.assertIn("Medium", output)
        self.assertIn("Whisper Large v3 Turbo · OpenRouter", output)
        self.assertNotIn('"backend"', result.stdout)

    def test_start_without_a_selection_uses_auto(self):
        result = self.run_cli("start")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["backend"], "codex")

    def test_menu_accepts_auto_without_renumbering_existing_profiles(self):
        result = self.run_cli("menu", input="A\n")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout.splitlines()[-1])["backend"], "codex")

    def test_named_auto_uses_configured_order(self):
        result = self.run_cli("model", "auto")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["backend"], "codex")

    def test_named_slash_and_numbered_selection_agree(self):
        for args, answer in [(("model", "codex"), None), (("/model", "codex"), None),
                             (("models",), "2\n"), (("2",), None)]:
            with self.subTest(args=args):
                result = self.run_cli(*args, input=answer)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(json.loads(result.stdout.splitlines()[-1])["backend"], "codex")

    def test_medium_selects_local_whisper(self):
        result = self.run_cli("model", "medium")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["backend"], "local")

    def test_farsi_named_slash_numbered_and_picker_selection(self):
        self.env["WHISPERTYPE_LANGUAGE"] = "en"
        for args, answer in [(("farsi",), None), (("codex-fa",), None),
                             (("model", "farsi"), None), (("/model", "codex-fa"), None),
                             (("4",), None), (("models",), "4\n")]:
            with self.subTest(args=args):
                result = self.run_cli(*args, input=answer)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(json.loads(result.stdout.splitlines()[-1]), {
                    "backend": "codex", "model": None, "language": "fa"})

    def test_english_codex_overrides_inherited_farsi_setting(self):
        self.env["WHISPERTYPE_LANGUAGE"] = "fa"
        result = self.run_cli("model", "codex")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["language"], "en")

    def test_background_start_fails_when_engine_exits_before_ready(self):
        engine = Path(self.temp.name) / "failing-engine"
        engine.write_text('#!/bin/sh\necho "sign-in unavailable" >&2\nexit 1\n')
        engine.chmod(0o700)
        self.env["WHISPERTYPE_ENGINE"] = str(engine)
        result = self.run_cli("start", "--background")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("sign-in unavailable", result.stderr)
        status = self.run_cli("status", "--json")
        self.assertFalse(json.loads(status.stdout)["running"])

    def test_menu_reopens_after_engine_startup_failure(self):
        engine = Path(self.temp.name) / "failing-engine"
        engine.write_text('#!/bin/sh\necho "sign-in unavailable" >&2\nexit 1\n')
        engine.chmod(0o700)
        self.env["WHISPERTYPE_ENGINE"] = str(engine)
        result = self.run_cli("menu", input="2\n9\n")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("sign-in unavailable", result.stderr)
        self.assertGreaterEqual(result.stderr.count("1) Parakeet · OpenRouter"), 2)

    def test_vc_opens_controls_even_with_backend_configured(self):
        alias = Path(self.temp.name) / "vc"
        alias.symlink_to(ROOT / "whispertype")
        self.env["WHISPERTYPE_BACKEND"] = "codex"
        result = subprocess.run([str(alias)], input="9\n", capture_output=True,
                                text=True, env=self.env, timeout=5)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Stop dictation", result.stderr)
        self.assertNotIn('"backend"', result.stdout)

    def test_vc_2_starts_codex(self):
        alias = Path(self.temp.name) / "vc"
        alias.symlink_to(ROOT / "whispertype")
        result = subprocess.run([str(alias), "2"], capture_output=True,
                                text=True, env=self.env, timeout=5)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["backend"], "codex")

    def test_numbered_profiles_match_menu_order(self):
        for number, backend, model in [("1", "openrouter", "nvidia/parakeet-tdt-0.6b-v3"),
                                       ("3", "openrouter", "openai/whisper-large-v3-turbo"),
                                       ("5", "local", None),
                                       ("6", "local", None)]:
            for args, answer in [((number,), None), (("menu",), number + "\n")]:
                with self.subTest(number=number, args=args):
                    result = self.run_cli(*args, input=answer)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    actual = json.loads(result.stdout.splitlines()[-1])
                    self.assertEqual(actual, {"backend": backend, "model": model, "language": None})

    def test_named_whisper_selects_openrouter_turbo(self):
        for name in ("whisper", "turbo"):
            result = self.run_cli("model", name)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(json.loads(result.stdout), {
                "backend": "openrouter", "model": "openai/whisper-large-v3-turbo", "language": None})

    def test_gpu_labels_follow_live_query(self):
        tools = Path(self.temp.name) / "bin"
        tools.mkdir()
        self.env["PATH"] = str(tools) + os.pathsep + self.env["PATH"]
        query = tools / "nvidia-smi"
        for body, label in [("echo Test-GPU", "GPU detected"),
                            ("exit 1", "GPU not detected"),
                            ("exit 0", "GPU not detected"),
                            ("sleep 5", "GPU not detected")]:
            with self.subTest(body=body):
                query.write_text("#!/bin/sh\n" + body + "\n")
                query.chmod(0o700)
                result = self.run_cli("menu", input="9\n")
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn("Whisper Medium.en · local GPU · " + label, result.stderr)
                self.assertIn("Parakeet · local GPU · " + label, result.stderr)

    def test_unknown_model_is_rejected_without_starting_an_engine(self):
        result = self.run_cli("model", "not-a-model")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("codex", result.stderr)
        self.assertNotIn('"backend"', result.stdout)


if __name__ == "__main__":
    unittest.main()
